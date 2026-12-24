"""Additional point-in-time research evidence, never a scoring input."""
from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite

from finscope.models import SourceReference


_SERIES = {
    "income": ("n_income_attr_p", "归母净利润"),
    "fina_indicator": ("profit_dedt", "扣非净利润"),
    "cashflow": ("n_cashflow_act", "经营活动现金流量净额"),
}


def earnings_state(current: float, previous: float) -> str:
    if current == 0:
        return "本期盈亏平衡"
    if previous == 0:
        return "由盈亏平衡转盈" if current > 0 else "由盈亏平衡转亏"
    if current > 0:
        return "扭亏" if previous < 0 else "持续盈利"
    if previous > 0:
        return "由盈转亏"
    return "减亏" if current > previous else "增亏" if current < previous else "亏损持平"


def compare_series(endpoint, rows, code, period, cutoff):
    field, label = _SERIES[endpoint]
    dates = [period.strftime("%Y%m%d"), f"{period.year - 1}{period:%m%d}"]
    series = {}
    for row in rows:
        end = str(row.get("end_date"))
        if row.get("ts_code") != code or end not in dates:
            continue
        if endpoint != "fina_indicator" and str(row.get("report_type")) != "1":
            continue
        try:
            ann = datetime.strptime(str(row["ann_date"]), "%Y%m%d")
            actual = str(row.get("f_ann_date") or "")
            if actual and actual not in {"nan", "NaT"}:
                ann = max(ann, datetime.strptime(actual, "%Y%m%d"))
            value = float(row[field])
        except (KeyError, TypeError, ValueError):
            continue
        # Date-only publications become eligible the next day.
        if not isfinite(value) or not datetime.strptime(end, "%Y%m%d") <= ann < cutoff.replace(
            hour=0, minute=0, second=0, microsecond=0
        ):
            continue
        series.setdefault(end, {}).setdefault(ann, set()).add(value)
    if any(day not in series for day in dates):
        return None
    times = [max(series[day]) for day in dates]
    values = [series[day][t] for day, t in zip(dates, times)]
    if any(len(v) != 1 for v in values):
        return None
    curr, prior = [next(iter(v)) for v in values]
    state = f"，盈利状态={earnings_state(curr, prior)}" if endpoint != "cashflow" else ""
    detail = (
        f"{label}（累计，元）{dates[0]}={curr:.2f}，上年同期{dates[1]}={prior:.2f}，"
        f"变动={curr-prior:+.2f}{state}。披露日分别为{times[0]:%Y%m%d}和{times[1]:%Y%m%d}。"
        f"Tushare {endpoint}.{field}，证券={code}，截止={cutoff.isoformat()}"
    )
    return SourceReference(
        source_id=f"financial-comparison-{code}-{endpoint}-{sha256(detail.encode()).hexdigest()[:20]}",
        source_type="financial", title=f"{label}同期对照 · {code} · {dates[0]}",
        published_at=max(times), excerpt=detail,
    )


def fetch_series(client, endpoint, code, period, cutoff):
    field, _ = _SERIES[endpoint]
    fields = "ts_code,end_date,ann_date," + field
    if endpoint != "fina_indicator":
        fields += ",report_type,f_ann_date"
    rows = getattr(client, endpoint)(
        ts_code=code, start_date=(period - timedelta(days=370)).strftime("%Y%m%d"),
        end_date=cutoff.strftime("%Y%m%d"), fields=fields,
    )
    return compare_series(endpoint, rows.to_dict("records"), code, period, cutoff)
