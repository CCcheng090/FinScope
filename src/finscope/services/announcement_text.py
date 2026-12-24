"""CNINFO excerpts for explicit brief generation. Never interpret document instructions."""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore
from time import perf_counter
from urllib.parse import parse_qs, urlsplit

import requests

from finscope.models import SourceReference

_PDF_SLOTS = BoundedSemaphore(2)
_MAX_BYTES = 6 * 1024**2
_PRIORITY = ("诉讼", "仲裁", "立案", "处罚", "退市", "风险提示", "业绩预告", "业绩修正",
             "减持", "质押", "担保", "重大合同", "异常波动", "回购", "分红", "权益分派")
_FACT = re.compile(r"涉案|诉讼|仲裁|原告|被告|预计负债|案由|裁判|判决|执行情况|"
                   r"未披露|异常波动|重大事项|净利润|扣除非经常|处罚|退市|担保|分红|派发|"
                   r"减持|质押|合同金额|回购|风险提示|影响")


def pdf_url(source: SourceReference, code: str) -> str | None:
    """Resolve a known detail URL to a single HTTPS host. Never follow arbitrary URLs."""
    url = urlsplit(str(source.url or ""))
    if url.scheme not in {"http", "https"}:
        return None
    day = source.published_at.date().isoformat()
    if url.netloc == "static.cninfo.com.cn" and re.fullmatch(
        rf"/finalpage/{day}/[0-9]{{6,16}}\.PDF", url.path, re.I
    ):
        return "https://static.cninfo.com.cn" + url.path
    if url.netloc != "www.cninfo.com.cn" or url.path != "/new/disclosure/detail":
        return None
    query = parse_qs(url.query)
    ids = query.get("announcementId", [])
    if query.get("stockCode") != [code[:6]] or len(ids) != 1 or not re.fullmatch(r"[0-9]{6,16}", ids[0]):
        return None
    if "announcementTime" in query and query["announcementTime"][0][:10] != day:
        return None
    return f"https://static.cninfo.com.cn/finalpage/{day}/{ids[0]}.PDF"


def select_documents(code, events, sources, as_of):
    by_id = {s.source_id: s for s in sources}
    candidates = {}
    for event in events:
        if (event.ts_code != code or not event.verified or event.occurred_at > as_of
                or event.kind not in {"official_announcement", "company_announcement", "regulatory_announcement"}):
            continue
        s = by_id.get(event.source_id)
        if not s or s.source_type != "announcement" or s.published_at > as_of:
            continue
        url = pdf_url(s, code)
        if url:
            candidates[url] = s

    def order(pair):
        title = pair[1].title
        rank = next((i for i, key in enumerate(_PRIORITY) if key in title), len(_PRIORITY))
        return rank, -pair[1].published_at.timestamp(), pair[0]

    selected = []
    seen = set()
    for url, s in sorted(candidates.items(), key=order):
        if s.title in seen:
            continue
        seen.add(s.title)
        selected.append((url, s))
        if len(selected) == 3:
            break
    return selected


def _download(url: str, deadline: float) -> bytes:
    data = bytearray()
    with requests.get(url, stream=True, timeout=(1.5, 2), allow_redirects=False,
                      headers={"Accept-Encoding": "identity"}) as response:
        mime = response.headers.get("Content-Type", "").split(";")[0].lower().strip()
        if (response.status_code != 200 or mime not in {"application/pdf", "application/octet-stream"}
                or response.headers.get("Content-Encoding", "identity").lower() != "identity"
                or int(response.headers.get("Content-Length", 0)) > _MAX_BYTES):
            return b""
        for chunk in response.iter_content(65536):
            if perf_counter() >= deadline or len(data) + len(chunk) > _MAX_BYTES:
                return b""
            data.extend(chunk)
    return bytes(data) if data.startswith(b"%PDF-") else b""


def extract_pages(data: bytes, deadline: float) -> list[str]:
    remaining = min(4.0, deadline - perf_counter())
    if not data or len(data) > _MAX_BYTES or remaining <= 0:
        return []
    if not _PDF_SLOTS.acquire(timeout=remaining):
        return []
    try:
        remaining = min(4.0, deadline - perf_counter())
        if remaining <= 0:
            return []
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).with_name("_extract_pdf.py"))],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=remaining, check=False, env={k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return json.loads(proc.stdout) if proc.returncode == 0 and proc.stdout else []
    except (subprocess.TimeoutExpired, OSError, ValueError):
        # No usable text from a stalled, unavailable or malformed parser.
        return []
    finally:
        _PDF_SLOTS.release()


def excerpt_pages(pages: list[str], code: str) -> str:
    """Keep verbatim page-local passages. Do not infer liabilities from an amount."""
    if not pages:
        return ""
    header = re.sub(r"\s+", "", pages[0][:2500])
    codes = re.findall(r"(?:股票|证券|A股)代码[:：]?([0-9]{6})(?!\d)", header)
    if not codes or set(codes) != {code[:6]}:
        return ""
    excerpts = []
    for number, page in enumerate(pages, 1):
        text = re.sub(r"\s+", " ", page).strip()
        for sentence in re.split(r"(?<=[。！？])", text):
            if not _FACT.search(sentence) or not 12 <= len(sentence) <= 320:
                continue
            excerpts.append((bool(re.search(r"\d[\d,.]*\s*(万|亿)?元", sentence)), number, sentence))
    ranked = sorted(excerpts, key=lambda r: (not r[0], r[1]))
    return "\n".join(f"第{n}页 · {line}" for _, n, line in ranked[:4])


def read_document(code: str, url: str, source: SourceReference, deadline: float) -> SourceReference | None:
    if pdf_url(source, code) != url or perf_counter() >= deadline:
        return None
    data = _download(url, deadline)
    fetched = datetime.now()
    excerpt = excerpt_pages(extract_pages(data, deadline), code)
    if not excerpt or perf_counter() >= deadline:
        return None
    digest = sha256(data).hexdigest()
    return SourceReference(
        source_id=f"cninfo-body-{code}-{digest}",
        source_type="announcement", published_at=source.published_at, url=url,
        title=f"公告原文摘录 · {source.title}",
        excerpt=f"{excerpt}\n来源={source.source_id}，抓取={fetched.isoformat()}，"
                f"方式=PDF文字层前10页内摘录，SHA256={digest}",
    )
