"""FinScope local desktop control portal (GUI + CLI) for one-click start/stop.

Usage:
  Double-click ``FinScope控制门户.bat`` in the project root (launches GUI via pythonw), or:
    .venv\\Scripts\\python scripts\\control_portal.py             # Open desktop control portal
    .venv\\Scripts\\python scripts\\control_portal.py --status    # Show live status
    .venv\\Scripts\\python scripts\\control_portal.py --start     # Start backend & frontend
    .venv\\Scripts\\python scripts\\control_portal.py --stop      # Stop backend & frontend
    .venv\\Scripts\\python scripts\\control_portal.py --restart   # Restart both services
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.request import urlopen
import webbrowser


BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8000
FRONTEND_HOST = "127.0.0.1"
FRONTEND_PORT = 5173
BACKEND_HEALTH_URL = f"http://{BACKEND_HOST}:{BACKEND_PORT}/api/v1/operations/health"
FRONTEND_URL = f"http://{FRONTEND_HOST}:{FRONTEND_PORT}/"
SETTINGS_URL = f"http://{FRONTEND_HOST}:{FRONTEND_PORT}/settings"

_ALLOWED_KILL_IMAGE_NAMES = {
    "python.exe",
    "pythonw.exe",
    "node.exe",
    "uvicorn.exe",
    "cmd.exe",
}
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def parse_listening_pids(netstat_output: str, port: int) -> list[int]:
    """Extract unique TCP LISTENING PIDs bound to ``port`` from Windows netstat output."""

    pids: list[int] = []
    seen: set[int] = set()
    port_suffix = f":{port}"
    for line in netstat_output.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        local_addr = parts[1]
        state = parts[3].upper()
        pid_text = parts[4]
        if state != "LISTENING":
            continue
        if not local_addr.endswith(port_suffix):
            continue
        # Ensure exact port boundary (avoid matching :18000 when searching :8000)
        prefix = local_addr[: -len(port_suffix)]
        if not prefix or not (prefix in {"0.0.0.0", "127.0.0.1", "[::]", "[::1]"} or re.fullmatch(r"\d+\.\d+\.\d+\.\d+", prefix)):
            continue
        if pid_text.isdigit():
            pid = int(pid_text)
            if pid > 0 and pid not in seen:
                seen.add(pid)
                pids.append(pid)
    return pids


@dataclass(frozen=True, slots=True)
class ServiceStatus:
    name: str
    running: bool
    healthy: bool
    port: int
    pids: tuple[int, ...]
    detail: str


@dataclass(frozen=True, slots=True)
class SystemStatus:
    backend: ServiceStatus
    frontend: ServiceStatus
    checked_at: str

    @property
    def overall(self) -> str:
        if self.backend.running and self.frontend.running:
            return "running"
        if self.backend.running or self.frontend.running:
            return "partial"
        return "stopped"


@dataclass(frozen=True, slots=True)
class ActionResult:
    ok: bool
    message: str


class ServiceManager:
    """Process and health controller for FinScope FastAPI + React/Vite."""

    def __init__(
        self,
        project_root: Path | None = None,
        *,
        backend_port: int = BACKEND_PORT,
        frontend_port: int = FRONTEND_PORT,
        runner: Callable[..., Any] = subprocess.run,
        spawner: Callable[..., Any] = subprocess.Popen,
        http_getter: Callable[[str, float], tuple[int, str]] | None = None,
    ) -> None:
        self.project_root = (project_root or Path(__file__).resolve().parents[1]).resolve()
        self.runtime_dir = self.project_root / "data" / "runtime"
        self.backend_pid_file = self.runtime_dir / "backend.pid"
        self.frontend_pid_file = self.runtime_dir / "frontend.pid"
        self.backend_log_file = self.runtime_dir / "backend.log"
        self.frontend_log_file = self.runtime_dir / "frontend.log"
        self.backend_port = backend_port
        self.frontend_port = frontend_port
        self._runner = runner
        self._spawner = spawner
        self._http_getter = http_getter or self._default_http_get

    @staticmethod
    def _default_http_get(url: str, timeout: float) -> tuple[int, str]:
        with urlopen(url, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
            body = response.read().decode("utf-8", errors="replace")
            return status, body

    def _ensure_runtime_dir(self) -> None:
        self.runtime_dir.mkdir(parents=True, exist_ok=True)

    def _read_pid_file(self, path: Path) -> int | None:
        try:
            text = path.read_text(encoding="utf-8").strip()
            return int(text) if text.isdigit() and int(text) > 0 else None
        except OSError:
            return None

    def _write_pid_file(self, path: Path, pid: int) -> None:
        self._ensure_runtime_dir()
        path.write_text(str(pid), encoding="utf-8")

    def _remove_pid_file(self, path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def find_listening_pids(self, port: int) -> list[int]:
        try:
            completed = self._runner(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=_CREATE_NO_WINDOW,
            )
            return parse_listening_pids(completed.stdout or "", port)
        except Exception:
            return []

    def _process_image_name(self, pid: int) -> str | None:
        try:
            completed = self._runner(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=_CREATE_NO_WINDOW,
            )
            output = (completed.stdout or "").strip()
            if not output or not output.startswith('"'):
                return None
            first_field = output.split('","', maxsplit=1)[0].strip('"')
            return first_field.lower() if first_field else None
        except Exception:
            return None

    def _kill_pid_tree(self, pid: int) -> bool:
        try:
            completed = self._runner(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=_CREATE_NO_WINDOW,
            )
            return getattr(completed, "returncode", 1) == 0
        except Exception:
            return False

    def _probe_backend(self) -> tuple[bool, str]:
        url = f"http://{BACKEND_HOST}:{self.backend_port}/api/v1/operations/health"
        try:
            status, body = self._http_getter(url, 1.5)
            if status != 200:
                return False, f"HTTP {status}"
            payload = json.loads(body).get("data") or {}
            state = payload.get("state") or "ready"
            bars = payload.get("daily_bar_count")
            if isinstance(bars, int):
                return True, f"正常 ({state} · {bars:,} 条日线)"
            return True, f"正常 ({state})"
        except Exception:
            return False, "健康检查未响应"

    def _probe_frontend(self) -> tuple[bool, str]:
        url = f"http://{FRONTEND_HOST}:{self.frontend_port}/"
        try:
            status, _ = self._http_getter(url, 1.5)
            if 200 <= status < 400:
                return True, f"正常 ({url})"
            return False, f"HTTP {status}"
        except Exception:
            return False, "页面服务未响应"

    def status(self) -> SystemStatus:
        backend_pids = tuple(self.find_listening_pids(self.backend_port))
        backend_ok, backend_detail = self._probe_backend() if backend_pids else (False, "未运行")
        backend_status = ServiceStatus(
            name="FastAPI 后端",
            running=bool(backend_pids),
            healthy=backend_ok,
            port=self.backend_port,
            pids=backend_pids,
            detail=backend_detail if backend_pids else "未运行",
        )

        frontend_pids = tuple(self.find_listening_pids(self.frontend_port))
        frontend_ok, frontend_detail = self._probe_frontend() if frontend_pids else (False, "未运行")
        frontend_status = ServiceStatus(
            name="React 前端",
            running=bool(frontend_pids),
            healthy=frontend_ok,
            port=self.frontend_port,
            pids=frontend_pids,
            detail=frontend_detail if frontend_pids else "未运行",
        )
        return SystemStatus(
            backend=backend_status,
            frontend=frontend_status,
            checked_at=datetime.now().strftime("%H:%M:%S"),
        )

    def _backend_command(self) -> list[str]:
        venv_python = self.project_root / ".venv" / "Scripts" / "python.exe"
        if not venv_python.is_file():
            raise FileNotFoundError(f"未找到虚拟环境解释器：{venv_python}")
        return [
            str(venv_python),
            "-m",
            "uvicorn",
            "finscope.api.main:create_app",
            "--factory",
            "--host",
            BACKEND_HOST,
            "--port",
            str(self.backend_port),
        ]

    def _frontend_command(self) -> tuple[list[str], Path]:
        web_dir = self.project_root / "web"
        if not web_dir.is_dir():
            raise FileNotFoundError(f"未找到前端目录：{web_dir}")
        vite_js = web_dir / "node_modules" / "vite" / "bin" / "vite.js"
        node_exe = shutil.which("node")
        if vite_js.is_file() and node_exe:
            return [
                node_exe,
                str(vite_js),
                "--host",
                FRONTEND_HOST,
                "--port",
                str(self.frontend_port),
            ], web_dir
        npm_cmd = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm_cmd:
            raise FileNotFoundError("未找到 node 或 npm，请确认 Node.js 已加入 PATH。")
        return [
            npm_cmd,
            "run",
            "dev",
            "--",
            "--host",
            FRONTEND_HOST,
            "--port",
            str(self.frontend_port),
        ], web_dir

    def _spawn_logged(self, cmd: list[str], *, cwd: Path, log_path: Path) -> Any:
        self._ensure_runtime_dir()
        header = f"\n===== [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 启动: {' '.join(cmd)} =====\n"
        log_handle = open(log_path, "a", encoding="utf-8", errors="replace")
        try:
            log_handle.write(header)
            log_handle.flush()
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            return self._spawner(
                cmd,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=_CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP,
            )
        finally:
            log_handle.close()

    def start_backend(self, *, wait_seconds: float = 25.0) -> ActionResult:
        if self.find_listening_pids(self.backend_port):
            ok, detail = self._probe_backend()
            if ok:
                return ActionResult(True, f"后端已在运行（{detail}）。")
            return ActionResult(False, f"端口 {self.backend_port} 已被占用但健康检查未通过。")
        try:
            cmd = self._backend_command()
            proc = self._spawn_logged(cmd, cwd=self.project_root, log_path=self.backend_log_file)
            self._write_pid_file(self.backend_pid_file, int(proc.pid))
        except Exception as exc:
            return ActionResult(False, f"启动后端失败：{exc}")

        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return ActionResult(False, f"后端进程提前退出（代码 {proc.returncode}），请查看后端日志。")
            ok, detail = self._probe_backend()
            if ok:
                return ActionResult(True, f"后端启动成功（PID {proc.pid} · {detail}）。")
            time.sleep(0.35)
        return ActionResult(False, f"后端启动超时（{int(wait_seconds)}s），请查看后端日志。")

    def start_frontend(self, *, wait_seconds: float = 20.0) -> ActionResult:
        if self.find_listening_pids(self.frontend_port):
            ok, _ = self._probe_frontend()
            if ok:
                return ActionResult(True, f"前端已在运行（http://{FRONTEND_HOST}:{self.frontend_port}/）。")
            return ActionResult(False, f"端口 {self.frontend_port} 已被占用但页面未响应。")
        try:
            cmd, cwd = self._frontend_command()
            proc = self._spawn_logged(cmd, cwd=cwd, log_path=self.frontend_log_file)
            self._write_pid_file(self.frontend_pid_file, int(proc.pid))
        except Exception as exc:
            return ActionResult(False, f"启动前端失败：{exc}")

        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return ActionResult(False, f"前端进程提前退出（代码 {proc.returncode}），请查看前端日志。")
            ok, _ = self._probe_frontend()
            if ok:
                return ActionResult(True, f"前端启动成功（PID {proc.pid}）。")
            time.sleep(0.35)
        return ActionResult(False, f"前端启动超时（{int(wait_seconds)}s），请查看前端日志。")

    def start_all(self, *, open_browser: bool = False) -> ActionResult:
        results: dict[str, ActionResult] = {}

        def _run(key: str, fn: Callable[[], ActionResult]) -> None:
            results[key] = fn()

        t_be = threading.Thread(target=_run, args=("backend", self.start_backend), daemon=True)
        t_fe = threading.Thread(target=_run, args=("frontend", self.start_frontend), daemon=True)
        t_be.start()
        t_fe.start()
        t_be.join()
        t_fe.join()

        be = results["backend"]
        fe = results["frontend"]
        if be.ok and fe.ok:
            if open_browser:
                webbrowser.open(f"http://{FRONTEND_HOST}:{self.frontend_port}/")
            return ActionResult(True, f"系统已就绪！{be.message} {fe.message}")
        parts = [r.message for r in (be, fe) if not r.ok]
        return ActionResult(False, "；".join(parts))

    def _stop_service(self, *, label: str, port: int, pid_file: Path) -> ActionResult:
        saved_pid = self._read_pid_file(pid_file)
        listening_pids = self.find_listening_pids(port)
        targets: list[int] = []
        seen: set[int] = set()

        if saved_pid is not None:
            image = self._process_image_name(saved_pid)
            if image in _ALLOWED_KILL_IMAGE_NAMES:
                seen.add(saved_pid)
                targets.append(saved_pid)

        for pid in listening_pids:
            if pid in seen:
                continue
            image = self._process_image_name(pid)
            if image in _ALLOWED_KILL_IMAGE_NAMES:
                seen.add(pid)
                targets.append(pid)

        if not targets and not listening_pids:
            self._remove_pid_file(pid_file)
            return ActionResult(True, f"{label}本就处于停止状态。")

        if not targets and listening_pids:
            return ActionResult(
                False,
                f"{label}端口 {port} 被非 Python/Node 进程占用（PID {listening_pids}），已安全跳过以免误杀。",
            )

        for pid in targets:
            self._kill_pid_tree(pid)

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if not self.find_listening_pids(port):
                break
            time.sleep(0.25)

        self._remove_pid_file(pid_file)
        still_listening = self.find_listening_pids(port)
        if still_listening:
            return ActionResult(False, f"{label}停止未完全释放端口 {port}（剩余 PID {still_listening}）。")
        return ActionResult(True, f"{label}已关闭（已终止 PID {', '.join(map(str, targets))}）。")

    def stop_backend(self) -> ActionResult:
        return self._stop_service(label="后端服务", port=self.backend_port, pid_file=self.backend_pid_file)

    def stop_frontend(self) -> ActionResult:
        return self._stop_service(label="前端工作台", port=self.frontend_port, pid_file=self.frontend_pid_file)

    def stop_all(self) -> ActionResult:
        fe = self.stop_frontend()
        be = self.stop_backend()
        ok = fe.ok and be.ok
        return ActionResult(ok, f"{be.message} {fe.message}")

    def restart_all(self, *, open_browser: bool = False) -> ActionResult:
        stop_res = self.stop_all()
        if not stop_res.ok:
            return ActionResult(False, f"重启中止（关闭阶段失败）：{stop_res.message}")
        return self.start_all(open_browser=open_browser)

    def read_log_tail(self, which: str, max_lines: int = 120) -> str:
        path = self.backend_log_file if which == "backend" else self.frontend_log_file
        if not path.is_file():
            return f"暂无日志（文件尚未创建：{path}）"
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(lines[-max_lines:]) if lines else "日志文件为空。"
        except OSError as exc:
            return f"读取日志失败：{exc}"


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


class ControlPortalApp:
    """Native Tkinter desktop control portal for one-click start/stop."""

    def __init__(self, manager: ServiceManager) -> None:
        import tkinter as tk
        from tkinter import messagebox, ttk

        self._tk = tk
        self._ttk = ttk
        self._messagebox = messagebox
        self.manager = manager
        self._busy = False
        self._portal_events: list[str] = []

        _enable_windows_dpi_awareness()
        self.root = tk.Tk()
        self.root.title("FinScope 控制门户")
        self.root.geometry("820x620")
        self.root.minsize(720, 540)
        self.root.configure(bg="#f4f6fb")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.auto_open_var = tk.BooleanVar(value=True)
        self.stop_on_exit_var = tk.BooleanVar(value=False)
        self.active_log_tab = tk.StringVar(value="portal")

        self._build_ui()
        self._append_portal_event("控制门户已打开，正在检测前后端服务状态…")
        self._refresh_status_async()
        self.root.after(2000, self._schedule_poll)

    def _build_ui(self) -> None:
        tk = self._tk
        font_title = ("Microsoft YaHei UI", 16, "bold")
        font_sub = ("Microsoft YaHei UI", 9)
        font_card_title = ("Microsoft YaHei UI", 11, "bold")
        font_body = ("Microsoft YaHei UI", 10)
        font_btn = ("Microsoft YaHei UI", 10, "bold")
        font_mono = ("Consolas", 9)

        container = tk.Frame(self.root, bg="#f4f6fb", padx=20, pady=18)
        container.pack(fill=tk.BOTH, expand=True)

        # ---- Header ----
        header = tk.Frame(container, bg="#f4f6fb")
        header.pack(fill=tk.X, pady=(0, 14))

        brand_box = tk.Frame(header, bg="#355cf5", width=38, height=38)
        brand_box.pack_propagate(False)
        brand_box.pack(side=tk.LEFT, padx=(0, 12))
        tk.Label(brand_box, text="F", bg="#355cf5", fg="#ffffff", font=("Segoe UI", 16, "bold")).pack(expand=True)

        title_col = tk.Frame(header, bg="#f4f6fb")
        title_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(title_col, text="FinScope 控制门户", bg="#f4f6fb", fg="#14294a", font=font_title, anchor="w").pack(fill=tk.X)
        tk.Label(
            title_col,
            text=f"工作目录：{self.manager.project_root}",
            bg="#f4f6fb",
            fg="#64748b",
            font=font_sub,
            anchor="w",
        ).pack(fill=tk.X)

        self.overall_badge = tk.Label(
            header,
            text="检测中…",
            bg="#e2e8f0",
            fg="#334155",
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=12,
            pady=5,
        )
        self.overall_badge.pack(side=tk.RIGHT, anchor="center")

        # ---- Status Cards ----
        cards_row = tk.Frame(container, bg="#f4f6fb")
        cards_row.pack(fill=tk.X, pady=(0, 14))
        cards_row.columnconfigure(0, weight=1)
        cards_row.columnconfigure(1, weight=1)

        self.backend_card = self._make_service_card(
            cards_row,
            col=0,
            title="后端服务 · FastAPI",
            endpoint=f"http://{BACKEND_HOST}:{self.manager.backend_port}",
            font_card_title=font_card_title,
            font_body=font_body,
            font_sub=font_sub,
            pad=(0, 7),
        )
        self.frontend_card = self._make_service_card(
            cards_row,
            col=1,
            title="前端工作台 · React / Vite",
            endpoint=f"http://{FRONTEND_HOST}:{self.manager.frontend_port}",
            font_card_title=font_card_title,
            font_body=font_body,
            font_sub=font_sub,
            pad=(7, 0),
        )

        # ---- Action Panel ----
        action_card = tk.Frame(container, bg="#ffffff", highlightbackground="#dfe6f0", highlightthickness=1, padx=16, pady=14)
        action_card.pack(fill=tk.X, pady=(0, 14))

        primary_row = tk.Frame(action_card, bg="#ffffff")
        primary_row.pack(fill=tk.X)

        self.btn_start = tk.Button(
            primary_row,
            text="▶  一键启动系统",
            bg="#355cf5",
            fg="#ffffff",
            activebackground="#2647d4",
            activeforeground="#ffffff",
            disabledforeground="#dbeafe",
            relief=tk.FLAT,
            font=font_btn,
            padx=18,
            pady=9,
            cursor="hand2",
            command=self._on_start_all,
        )
        self.btn_start.pack(side=tk.LEFT, padx=(0, 10))

        self.btn_stop = tk.Button(
            primary_row,
            text="■  一键关闭系统",
            bg="#dc2626",
            fg="#ffffff",
            activebackground="#b91c1c",
            activeforeground="#ffffff",
            disabledforeground="#fee2e2",
            relief=tk.FLAT,
            font=font_btn,
            padx=18,
            pady=9,
            cursor="hand2",
            command=self._on_stop_all,
        )
        self.btn_stop.pack(side=tk.LEFT, padx=(0, 10))

        self.btn_restart = tk.Button(
            primary_row,
            text="↻  重启系统",
            bg="#f1f5f9",
            fg="#1e293b",
            activebackground="#e2e8f0",
            relief=tk.FLAT,
            font=font_btn,
            padx=14,
            pady=9,
            cursor="hand2",
            command=self._on_restart_all,
        )
        self.btn_restart.pack(side=tk.LEFT, padx=(0, 10))

        self.btn_open_web = tk.Button(
            primary_row,
            text="打开工作台",
            bg="#eef2ff",
            fg="#355cf5",
            activebackground="#dbe4ff",
            relief=tk.FLAT,
            font=font_body,
            padx=12,
            pady=9,
            cursor="hand2",
            command=lambda: webbrowser.open(f"http://{FRONTEND_HOST}:{self.manager.frontend_port}/"),
        )
        self.btn_open_web.pack(side=tk.RIGHT)

        self.btn_open_settings = tk.Button(
            primary_row,
            text="系统设置",
            bg="#f8fafc",
            fg="#334155",
            activebackground="#e2e8f0",
            relief=tk.FLAT,
            font=font_body,
            padx=12,
            pady=9,
            cursor="hand2",
            command=lambda: webbrowser.open(f"http://{FRONTEND_HOST}:{self.manager.frontend_port}/settings"),
        )
        self.btn_open_settings.pack(side=tk.RIGHT, padx=(0, 8))

        options_row = tk.Frame(action_card, bg="#ffffff")
        options_row.pack(fill=tk.X, pady=(10, 0))
        tk.Checkbutton(
            options_row,
            text="启动完成后自动打开浏览器",
            variable=self.auto_open_var,
            bg="#ffffff",
            activebackground="#ffffff",
            fg="#475569",
            font=font_sub,
        ).pack(side=tk.LEFT, padx=(0, 18))
        tk.Checkbutton(
            options_row,
            text="关闭本门户窗口时同时停止服务",
            variable=self.stop_on_exit_var,
            bg="#ffffff",
            activebackground="#ffffff",
            fg="#475569",
            font=font_sub,
        ).pack(side=tk.LEFT)

        self.status_line = tk.Label(
            options_row,
            text="",
            bg="#ffffff",
            fg="#64748b",
            font=font_sub,
            anchor="e",
        )
        self.status_line.pack(side=tk.RIGHT)

        # ---- Log Viewer ----
        log_card = tk.Frame(container, bg="#ffffff", highlightbackground="#dfe6f0", highlightthickness=1, padx=14, pady=12)
        log_card.pack(fill=tk.BOTH, expand=True)

        log_header = tk.Frame(log_card, bg="#ffffff")
        log_header.pack(fill=tk.X, pady=(0, 8))
        tk.Label(log_header, text="运行日志", bg="#ffffff", fg="#14294a", font=font_card_title).pack(side=tk.LEFT, padx=(0, 12))

        self.tab_buttons: dict[str, Any] = {}
        for tab_key, label in (("portal", "操作记录"), ("backend", "后端日志"), ("frontend", "前端日志")):
            btn = tk.Button(
                log_header,
                text=label,
                relief=tk.FLAT,
                font=font_sub,
                padx=10,
                pady=4,
                cursor="hand2",
                command=lambda k=tab_key: self._select_log_tab(k),
            )
            btn.pack(side=tk.LEFT, padx=(0, 6))
            self.tab_buttons[tab_key] = btn

        tk.Button(
            log_header,
            text="打开日志目录",
            bg="#f8fafc",
            fg="#475569",
            relief=tk.FLAT,
            font=font_sub,
            padx=9,
            pady=4,
            cursor="hand2",
            command=self._open_log_dir,
        ).pack(side=tk.RIGHT)

        tk.Button(
            log_header,
            text="刷新状态",
            bg="#f8fafc",
            fg="#475569",
            relief=tk.FLAT,
            font=font_sub,
            padx=9,
            pady=4,
            cursor="hand2",
            command=self._refresh_status_async,
        ).pack(side=tk.RIGHT, padx=(0, 6))

        text_wrap = tk.Frame(log_card, bg="#0f172a")
        text_wrap.pack(fill=tk.BOTH, expand=True)
        scrollbar = tk.Scrollbar(text_wrap)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text = tk.Text(
            text_wrap,
            bg="#0f172a",
            fg="#e2e8f0",
            insertbackground="#e2e8f0",
            font=font_mono,
            relief=tk.FLAT,
            wrap=tk.WORD,
            padx=10,
            pady=8,
            state=tk.DISABLED,
            yscrollcommand=scrollbar.set,
        )
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.log_text.yview)
        self._style_log_tabs()

    def _make_service_card(
        self,
        parent: Any,
        *,
        col: int,
        title: str,
        endpoint: str,
        font_card_title: tuple[str, int, str],
        font_body: tuple[str, int],
        font_sub: tuple[str, int],
        pad: tuple[int, int],
    ) -> dict[str, Any]:
        tk = self._tk
        card = tk.Frame(parent, bg="#ffffff", highlightbackground="#dfe6f0", highlightthickness=1, padx=16, pady=12)
        card.grid(row=0, column=col, sticky="nsew", padx=pad)

        top = tk.Frame(card, bg="#ffffff")
        top.pack(fill=tk.X)
        tk.Label(top, text=title, bg="#ffffff", fg="#14294a", font=font_card_title).pack(side=tk.LEFT)
        pill = tk.Label(top, text="检测中", bg="#e2e8f0", fg="#475569", font=("Microsoft YaHei UI", 8, "bold"), padx=8, pady=2)
        pill.pack(side=tk.RIGHT)

        tk.Label(card, text=endpoint, bg="#ffffff", fg="#64748b", font=font_sub, anchor="w").pack(fill=tk.X, pady=(4, 6))
        detail = tk.Label(card, text="正在检测…", bg="#ffffff", fg="#334155", font=font_body, anchor="w", justify="left")
        detail.pack(fill=tk.X)
        pid_lbl = tk.Label(card, text="PID：—", bg="#ffffff", fg="#94a3b8", font=font_sub, anchor="w")
        pid_lbl.pack(fill=tk.X, pady=(4, 0))
        return {"pill": pill, "detail": detail, "pid": pid_lbl}

    def _style_log_tabs(self) -> None:
        active = self.active_log_tab.get()
        for key, btn in self.tab_buttons.items():
            if key == active:
                btn.configure(bg="#eef2ff", fg="#355cf5")
            else:
                btn.configure(bg="#f8fafc", fg="#475569")

    def _select_log_tab(self, tab_key: str) -> None:
        self.active_log_tab.set(tab_key)
        self._style_log_tabs()
        self._render_log_pane()

    def _append_portal_event(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self._portal_events.append(f"[{stamp}] {text}")
        if len(self._portal_events) > 200:
            self._portal_events = self._portal_events[-200:]
        if self.active_log_tab.get() == "portal":
            self._render_log_pane()

    def _render_log_pane(self) -> None:
        tk = self._tk
        tab = self.active_log_tab.get()
        if tab == "portal":
            content = "\n".join(self._portal_events) if self._portal_events else "暂无操作记录。"
        else:
            content = self.manager.read_log_tail(tab)
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.insert(tk.END, content)
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _set_busy(self, busy: bool, note: str = "") -> None:
        tk = self._tk
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for btn in (self.btn_start, self.btn_stop, self.btn_restart):
            btn.configure(state=state)
        self.status_line.configure(text=note)

    def _apply_status(self, status: SystemStatus) -> None:
        if status.overall == "running":
            self.overall_badge.configure(text="● 系统运行中", bg="#dcfce7", fg="#15803d")
        elif status.overall == "partial":
            self.overall_badge.configure(text="◐ 部分服务运行", bg="#fef3c7", fg="#b45309")
        else:
            self.overall_badge.configure(text="○ 系统已停止", bg="#f1f5f9", fg="#64748b")

        self._update_card(self.backend_card, status.backend)
        self._update_card(self.frontend_card, status.frontend)
        if not self._busy:
            self.status_line.configure(text=f"上次状态检测：{status.checked_at}")
        if self.active_log_tab.get() in {"backend", "frontend"}:
            self._render_log_pane()

    @staticmethod
    def _update_card(card: dict[str, Any], svc: ServiceStatus) -> None:
        if svc.running and svc.healthy:
            card["pill"].configure(text="运行中", bg="#dcfce7", fg="#15803d")
        elif svc.running:
            card["pill"].configure(text="启动中/异常", bg="#fef3c7", fg="#b45309")
        else:
            card["pill"].configure(text="已停止", bg="#f1f5f9", fg="#64748b")
        card["detail"].configure(text=svc.detail)
        card["pid"].configure(text=f"PID：{', '.join(map(str, svc.pids)) if svc.pids else '—'}")

    def _refresh_status_async(self) -> None:
        def _worker() -> None:
            st = self.manager.status()
            self.root.after(0, lambda: self._apply_status(st))

        threading.Thread(target=_worker, daemon=True).start()

    def _schedule_poll(self) -> None:
        self._refresh_status_async()
        self.root.after(2500, self._schedule_poll)

    def _run_action(self, label: str, fn: Callable[[], ActionResult]) -> None:
        if self._busy:
            return
        self._set_busy(True, f"正在{label}…")
        self._append_portal_event(f"开始{label}…")

        def _worker() -> None:
            result = fn()
            st = self.manager.status()

            def _finish() -> None:
                self._set_busy(False, f"{label}{'完成' if result.ok else '失败'}")
                self._append_portal_event(f"{'✔' if result.ok else '✘'} {result.message}")
                self._apply_status(st)
                if not result.ok:
                    self._messagebox.showwarning("FinScope 控制门户", result.message)

            self.root.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_start_all(self) -> None:
        self._run_action(
            "一键启动系统",
            lambda: self.manager.start_all(open_browser=self.auto_open_var.get()),
        )

    def _on_stop_all(self) -> None:
        self._run_action("一键关闭系统", self.manager.stop_all)

    def _on_restart_all(self) -> None:
        self._run_action(
            "重启系统",
            lambda: self.manager.restart_all(open_browser=self.auto_open_var.get()),
        )

    def _open_log_dir(self) -> None:
        self.manager._ensure_runtime_dir()
        if sys.platform == "win32":
            os.startfile(str(self.manager.runtime_dir))

    def _on_close(self) -> None:
        if self.stop_on_exit_var.get():
            self.manager.stop_all()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FinScope 本地控制门户（一键启停与状态管理）")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--start", action="store_true", help="启动后端与前端服务")
    group.add_argument("--stop", action="store_true", help="关闭后端与前端服务")
    group.add_argument("--restart", action="store_true", help="重启后端与前端服务")
    group.add_argument("--status", action="store_true", help="查看当前服务状态")
    parser.add_argument("--open-browser", action="store_true", help="启动后自动打开浏览器")
    args = parser.parse_args(argv)

    manager = ServiceManager()
    if args.status:
        st = manager.status()
        print(f"总体状态: {st.overall} ({st.checked_at})")
        print(f"后端 ({st.backend.port}): {'运行中' if st.backend.running else '已停止'} | {st.backend.detail} | PID={list(st.backend.pids)}")
        print(f"前端 ({st.frontend.port}): {'运行中' if st.frontend.running else '已停止'} | {st.frontend.detail} | PID={list(st.frontend.pids)}")
        return 0
    if args.start:
        res = manager.start_all(open_browser=args.open_browser)
        print(res.message)
        return 0 if res.ok else 1
    if args.stop:
        res = manager.stop_all()
        print(res.message)
        return 0 if res.ok else 1
    if args.restart:
        res = manager.restart_all(open_browser=args.open_browser)
        print(res.message)
        return 0 if res.ok else 1

    ControlPortalApp(manager).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
