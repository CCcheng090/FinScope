"""CNINFO official-announcement URL matcher for explicit refreshes."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CNINFO_QUERY = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_STATIC = "https://static.cninfo.com.cn/"


def normalize_title(value: str, security_name: str = "") -> str:
    text = value.replace(security_name, "") if security_name else value
    return re.sub(r"[\s\W_]+", "", text).lower()


def unique_cninfo_url(ts_code: str, security_name: str, occurred_at: datetime, title: str) -> str | None:
    """Return one official PDF URL only for a unique same-code/date/title match."""
    day = occurred_at.strftime("%Y-%m-%d")
    body = urlencode({"stock": f"{ts_code[:6]},{security_name}", "tabName": "fulltext", "column": "szse" if ts_code.endswith(".SZ") else "sse", "seDate": f"{day}~{day}", "isHLtitle": "true"}).encode()
    request = Request(CNINFO_QUERY, data=body, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.cninfo.com.cn/"})
    try:
        import json
        with urlopen(request, timeout=12) as response:
            items = json.loads(response.read().decode()).get("announcements", [])
    except Exception:
        return None
    wanted = normalize_title(title, security_name)
    matches = [item for item in items if str(item.get("secCode")) == ts_code[:6] and normalize_title(str(item.get("announcementTitle") or ""), security_name) == wanted and item.get("adjunctUrl")]
    return CNINFO_STATIC + matches[0]["adjunctUrl"] if len(matches) == 1 else None
