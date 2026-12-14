"""Unit tests for the local FinScope desktop/CLI control portal."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from scripts.control_portal import ServiceManager, parse_listening_pids


def test_parse_listening_pids_matches_exact_port_only() -> None:
    sample = "\n".join([
        "  TCP    127.0.0.1:8000         0.0.0.0:0              LISTENING       12345",
        "  TCP    127.0.0.1:18000        0.0.0.0:0              LISTENING       99999",
        "  TCP    127.0.0.1:8000         127.0.0.1:54321        ESTABLISHED     12345",
        "  TCP    [::1]:8000             [::]:0                 LISTENING       23456",
        "  TCP    0.0.0.0:5173           0.0.0.0:0              LISTENING       34567",
    ])
    assert parse_listening_pids(sample, 8000) == [12345, 23456]
    assert parse_listening_pids(sample, 5173) == [34567]
    assert parse_listening_pids(sample, 9000) == []


def test_service_manager_start_status_stop_and_safety_filter(tmp_path: Path) -> None:
    # Prepare minimal fake .venv and web/node_modules/vite layout
    venv_py = tmp_path / ".venv" / "Scripts" / "python.exe"
    venv_py.parent.mkdir(parents=True)
    venv_py.write_text("", encoding="utf-8")
    vite_js = tmp_path / "web" / "node_modules" / "vite" / "bin" / "vite.js"
    vite_js.parent.mkdir(parents=True)
    vite_js.write_text("", encoding="utf-8")

    listening: dict[int, list[int]] = {8000: [], 5173: []}
    images: dict[int, str] = {}
    killed: list[int] = []
    next_pid = [4000]

    def fake_spawner(cmd, **_kwargs):
        next_pid[0] += 1
        pid = next_pid[0]
        if "uvicorn" in cmd:
            listening[8000] = [pid]
            images[pid] = "python.exe"
        else:
            listening[5173] = [pid]
            images[pid] = "node.exe"
        return SimpleNamespace(pid=pid, returncode=None, poll=lambda: None)

    def fake_runner(cmd, **_kwargs):
        exe = cmd[0].lower()
        if exe == "netstat":
            lines = []
            for port, pids in listening.items():
                for pid in pids:
                    lines.append(f"  TCP    127.0.0.1:{port}   0.0.0.0:0   LISTENING   {pid}")
            return SimpleNamespace(returncode=0, stdout="\n".join(lines), stderr="")
        if exe == "tasklist":
            pid = int(cmd[2].split()[-1])
            img = images.get(pid)
            out = f'"{img}","{pid}","Console","1","10,000 K"' if img else "INFO: No tasks"
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        if exe == "taskkill":
            pid = int(cmd[2])
            killed.append(pid)
            for port in listening:
                listening[port] = [p for p in listening[port] if p != pid]
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"unexpected cmd: {cmd}")

    def fake_http(url: str, _timeout: float) -> tuple[int, str]:
        if ":8000/" in url and listening[8000]:
            return 200, '{"data":{"state":"cache_ready","daily_bar_count":517906},"error":null}'
        if ":5173/" in url and listening[5173]:
            return 200, "<html>FinScope</html>"
        raise ConnectionError("not listening")

    manager = ServiceManager(
        tmp_path,
        runner=fake_runner,
        spawner=fake_spawner,
        http_getter=fake_http,
    )

    assert manager.status().overall == "stopped"

    start_res = manager.start_all(open_browser=False)
    assert start_res.ok is True
    st = manager.status()
    assert st.overall == "running"
    assert st.backend.healthy is True
    assert "517,906" in st.backend.detail
    assert st.frontend.healthy is True
    assert manager.backend_pid_file.is_file()
    assert manager.frontend_pid_file.is_file()
    assert "启动:" in manager.read_log_tail("backend")

    stop_res = manager.stop_all()
    assert stop_res.ok is True
    assert len(killed) == 2
    assert manager.status().overall == "stopped"
    assert not manager.backend_pid_file.exists()
    assert not manager.frontend_pid_file.exists()

    # Safety check: never kill an unrelated non-Python/Node process holding port 8000
    listening[8000] = [7777]
    images[7777] = "sqlservr.exe"
    safe_stop = manager.stop_backend()
    assert safe_stop.ok is False
    assert 7777 not in killed
    assert "安全跳过" in safe_stop.message
