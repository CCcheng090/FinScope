"""Offline regression cases from the December 24 production audit."""
from datetime import datetime
import json
from io import BytesIO
from time import perf_counter
from types import SimpleNamespace

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, SourceStatus, VerifiedEvent, ValuationSnapshot
from finscope.services import announcement_text as pdf
from finscope.services.actions import ActionService, _deadline_repository, _EnrichmentCommitFence
from finscope.services.financial_comparison import compare_series, earnings_state
from finscope.services.fundamental_research_facts import build_fundamental_research_evidence
from finscope.services.news_research_facts import build_news_research_evidence
from finscope.storage.sqlite import SQLiteRepository

NOW = datetime(2026, 12, 23, 16)
CODE = "002086.SZ"
URL = "http://www.cninfo.com.cn/new/disclosure/detail?stockCode=002086&announcementId=1234567890&announcementTime=2026-12-23"
DIRECT = "https://static.cninfo.com.cn/finalpage/2026-12-23/1234567890.PDF"


def source(url=URL):
    return SourceReference(source_id="ann-one", source_type="announcement",
                           published_at=NOW, title="诉讼公告", url=url)


def event():
    return VerifiedEvent(event_id="event-one", ts_code=CODE, kind="company_announcement",
                         source_id="ann-one", occurred_at=NOW, title="诉讼公告")


def status(endpoint="stock_zh_a_disclosure_report_cninfo", **overrides):
    fields = dict(ts_code=CODE, provider="AKShare", domain=FactDomain.EVENT, endpoint=endpoint,
                  checked_at=NOW, availability=FactAvailability.AVAILABLE, source_ids=("ann-one",))
    return SourceStatus(**{**fields, **overrides})


@pytest.mark.parametrize("provider,endpoint", [
    ("AKShare", "stock_zh_a_disclosure_report_cninfo"), ("AKShare", "stock_notice_report"),
    ("Tushare", "anns"), ("Tushare", "anns_d"),
])
def test_recognized_feeds_distinguish_empty_and_title_only(provider, endpoint):
    packet = build_news_research_evidence(
        ts_code=CODE, as_of=NOW, sources=[source()], events=[event()],
        statuses=[status(endpoint, provider=provider),
                  status("stock_yjyg_em", availability="empty", source_ids=())],
    )
    assert packet.snapshot.coverage.announcements.state == "可用"
    assert packet.snapshot.coverage.performance_forecasts.state == "查询为空"
    assert "报告期20261231" in packet.snapshot.coverage.performance_forecasts.reason
    assert "公告来源未覆盖" not in packet.data_gaps
    assert "附有摘录=0" in packet.source.excerpt


def test_peer_shortage_does_not_erase_raw_pb():
    s = source().model_copy(update={"source_type": "financial"})
    packet = build_fundamental_research_evidence(
        ts_code=CODE, as_of=NOW, financial=None, industry=None,
        valuation=ValuationSnapshot(ts_code=CODE, as_of=NOW, source_ids=(s.source_id,), pb=11.09),
        sources=[s], statuses=[
            status("daily_basic", domain="valuation", provider="Tushare"),
            status("daily_basic_industry_percentile", domain="valuation", provider="Tushare",
                   source_ids=(), availability="empty", error_code="insufficient_verified_peers"),
        ],
    )
    assert packet.snapshot.valuation.pb == 11.09
    assert packet.snapshot.coverage.valuation.state == "部分可用"
    assert any("有效样本不足" in gap for gap in packet.data_gaps)


def test_batch_is_atomic_and_late_writes_cannot_change_cache(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "db")
    def fail(*args):
        raise RuntimeError("simulated failure at final status")
    with monkeypatch.context() as m:
        m.setattr(repo, "_write_status", fail)
        with pytest.raises(RuntimeError):
            repo.save_event_batch([source()], [event()], status())
    assert not repo.list_verified_events(CODE) and not repo.get_sources_map(["ann-one"])
    fence = _EnrichmentCommitFence(perf_counter() + 10)
    bounded = _deadline_repository(repo, fence)
    bounded.save_event_batch([source()], [event()], status())
    fence.close()
    with pytest.raises(TimeoutError):
        bounded.save_event_batch([], [], status(source_ids=(), availability="empty"))
    assert repo.list_verified_events(CODE) == [event()]
    assert repo.list_source_statuses(CODE) == [status()]


def test_announcement_is_committed_while_profile_still_blocked(tmp_path, monkeypatch):
    from threading import Event
    from finscope.services.akshare_market_facts import AKShareMarketFactsProvider, EventFacts
    repo = SQLiteRepository(tmp_path / "db")
    service = ActionService(repo, SimpleNamespace(auth_required=False, has_tushare_token=False))
    ready = Event()
    save = repo.save_event_batch
    def persist(*args):
        save(*args)
        if args[-1].endpoint == "stock_zh_a_disclosure_report_cninfo":
            ready.set()
    def profile(*args):
        assert ready.wait(3)
        assert repo.list_verified_events(CODE) == [event()]
        raise TimeoutError
    monkeypatch.setattr(repo, "save_event_batch", persist)
    monkeypatch.setattr(AKShareMarketFactsProvider, "fetch_profile", profile)
    monkeypatch.setattr(AKShareMarketFactsProvider, "fetch_announcements",
                        lambda *a: EventFacts((event(),), (source(),), status()))
    for endpoint, method in (("stock_yjyg_em", "fetch_performance_forecasts"), ("stock_news_em", "fetch_news")):
        monkeypatch.setattr(AKShareMarketFactsProvider, method, lambda *a, ep=endpoint: EventFacts(
            (), (), status(ep, source_ids=(), availability="empty")))
    with pytest.raises(TimeoutError):
        service._refresh_market_facts(CODE)
    assert repo.list_verified_events(CODE) == [event()]


@pytest.mark.parametrize("url", [
    URL.replace("002086", "000001"), URL.replace("www.", "evil."), URL + "&announcementId=12345678",
    DIRECT.replace("2026-12-23", "2026-12-22"), DIRECT.replace(".cn/", ".cn.attacker.example/"),
    "https://127.0.0.1/x.pdf", "https://static.cninfo.com.cn@untrusted.example/a.pdf",
])
def test_reject_nonmatching_url_without_request(url):
    assert pdf.pdf_url(source(url), CODE) is None


def test_pdf_guard_and_page_provenance(monkeypatch):
    assert pdf.pdf_url(source(), CODE) == pdf.pdf_url(source(DIRECT), CODE) == DIRECT
    pages = ["证券代码：002086 关于重大诉讼的公告。", "本案涉案金额为人民币 1200 万元，仍待审理。"]
    assert not pdf.excerpt_pages([], CODE)
    assert not pdf.excerpt_pages(pages, "600519.SH")
    assert pdf.select_documents(CODE, [event(), event()], [source()], NOW) == [(DIRECT, source())]
    monkeypatch.setattr(pdf, "_download", lambda *a: b"%PDF-example")
    monkeypatch.setattr(pdf, "extract_pages", lambda *a: pages)
    record = pdf.read_document(CODE, DIRECT, source(), perf_counter() + 3)
    assert "第2页" in record.excerpt and "1200 万元" in record.excerpt and "SHA256" in record.excerpt
    assert record.published_at == NOW and str(record.url) == DIRECT


def test_real_pdf_reader_isolated():
    writer = PdfWriter()
    page = writer.add_blank_page(width=500, height=500)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 30 400 Td (audit fixture) Tj ET")
    page[NameObject("/Contents")] = stream
    out = BytesIO()
    writer.write(out)
    pages = pdf.extract_pages(out.getvalue(), perf_counter() + 5)
    assert pages[0].strip() == "audit fixture"
    assert not pdf.extract_pages(b"%PDF-broken", perf_counter() + 5)


@pytest.mark.parametrize("curr,prev,expected", [
    (-12,-20,"减亏"), (-30,-20,"增亏"), (5,-20,"扭亏"), (-9,12,"由盈转亏"),
    (1,2,"持续盈利"), (0,1,"本期盈亏平衡"),
])
def test_financial_state(curr, prev, expected):
    assert earnings_state(curr, prev) == expected


def test_same_period_no_lookahead_no_conflicting_revisions():
    common = dict(ts_code=CODE, report_type="1", end_date="20260930", ann_date="20261028",
                  n_income_attr_p=-100)
    rows = [common, dict(common, end_date="20250930", ann_date="20251028", n_income_attr_p=-200),
            dict(common, ann_date="20261224", n_income_attr_p=500),
            dict(common, report_type="2", n_income_attr_p=600),
            dict(common, ts_code="000001.SZ", n_income_attr_p=400)]
    def get(values):
        return compare_series("income", values, CODE, datetime(2026,9,30), NOW)
    result = get(rows)
    assert "减亏" in result.excerpt and "变动=+100.00" in result.excerpt
    assert get(rows[:1]) is None
    assert get([*rows,dict(common,n_income_attr_p=900)]) is None

@pytest.mark.parametrize("status_code,headers,body", [
    (302, {}, b"%PDF-file"),
    (200, {"Content-Type": "text/html"}, b"%PDF-file"),
    (200, {"Content-Length": str(pdf._MAX_BYTES + 1)}, b"%PDF-file"),
    (200, {"Content-Encoding": "gzip"}, b"%PDF-file"),
    (200, {}, b"<html>"),
    (200, {}, b"%PDF-" + b"x" * pdf._MAX_BYTES),
])
def test_pdf_reject_unsafe_response(monkeypatch, status_code, headers, body):
    from contextlib import nullcontext

    def get(url, **opts):
        assert url == DIRECT and opts["allow_redirects"] is False and opts["stream"]
        return nullcontext(SimpleNamespace(
            status_code=status_code, headers={"Content-Type": "application/pdf", **headers},
            iter_content=lambda size: iter([body])))
    monkeypatch.setattr(pdf.requests, "get", get)
    assert not pdf._download(DIRECT, perf_counter() + 2)


def test_packet_supplement_time_boundary_and_provenance(monkeypatch, tmp_path):
    import tushare
    from finscope.research.scoring import FinancialSnapshot

    calls = []
    def endpoint(**kwargs):
        calls.append(kwargs)
        rows = [dict(ts_code=CODE, end_date=end, ann_date=ann, report_type="1",
                     n_income_attr_p=v, profit_dedt=v, n_cashflow_act=v)
                for end, ann, v in [("20260930", "20261028", -100), ("20250930", "20251028", -200)]]
        return SimpleNamespace(to_dict=lambda kind: rows)

    monkeypatch.setattr(tushare, "pro_api", lambda token: SimpleNamespace(
        income=endpoint, fina_indicator=endpoint, cashflow=endpoint))
    monkeypatch.setattr(pdf, "_download", lambda *a: b"%PDF-rows")
    monkeypatch.setattr(pdf, "extract_pages", lambda *a: ["证券代码：002086 本案涉案金额为人民币 1200 万元。"])
    service = ActionService(SQLiteRepository(tmp_path / "audit.db"),
                            SimpleNamespace(auth_required=False, has_tushare_token=True, tushare_token="offline"))
    financial = FinancialSnapshot(report_period_end=datetime(2026, 9, 30),
                                  published_at=datetime(2026, 10, 28), source_id="financial-01")
    fin = build_fundamental_research_evidence(
        ts_code=CODE, as_of=NOW, financial=financial, industry=None, valuation=None, statuses=[],
        sources=[source().model_copy(update={"source_type": "financial", "source_id": "financial-01",
                                            "published_at": financial.published_at})])
    news = build_news_research_evidence(
        ts_code=CODE, as_of=NOW, sources=[source()], events=[event()], statuses=[status()])
    def run(budget):
        return service._supplement_packets(CODE, NOW, budget, [event()], [source()], fin, news)

    expired, skipped = run((perf_counter() - 1, True))
    assert not calls and "缺少同口径" in expired.source.excerpt and "超时" in skipped.source.excerpt
    enriched, with_body = run((perf_counter() + 5, False))
    assert len(calls) == 3 and all(c["end_date"] == "20261223" for c in calls)
    assert len([s for s in enriched.raw_sources if s.source_id.startswith("financial-comparison-")]) == 3
    assert any("减亏" in s.excerpt for s in enriched.raw_sources)
    body = next(s for s in with_body.raw_sources if s.source_id.startswith("cninfo-body-"))
    assert "第1页" in body.excerpt and str(body.url) == DIRECT
    assert "缺少同口径" not in enriched.source.excerpt and len(news.raw_sources) == 1


def test_projection_keeps_full_archive_and_rejects_misleading_summary():
    from finscope.agents.llm_nodes import _check_evidence_terms, _OutputViolation, _prompt_excerpt
    raw = json.dumps({"schema": "finscope.valuation-peer-evidence.v1",
                      "peers": [{"code": i} for i in range(200)], "pb_peer_count": 164})
    original = source().model_copy(update={"source_type": "financial", "excerpt": raw})
    compact = json.loads(_prompt_excerpt(original))
    assert compact["omitted_peers_count"] == 200 and compact["pb_peer_count"] == 164
    assert "peers" not in compact and original.excerpt == raw
    visible = [{"excerpt": "资金流来源=Tushare；缺少同口径两期归母金额"}]
    for text in ("近5日主力净流出5.56亿元", "股票已盈利", "已确认无风险"):
        with pytest.raises(_OutputViolation):
            _check_evidence_terms(text, visible)
    _check_evidence_terms("净流出5.56亿元。不能判断是否已盈利。", visible)
    _check_evidence_terms("主力净流出5万元。", [{"excerpt": "字段口径=主力净流入-净额"}])


@pytest.mark.parametrize("size", [0, 8, 40, 57])
def test_directory_size_preserves_coverage_and_cited_entries(size):
    from finscope.agents.llm_nodes import _prompt_sources
    sources = [source().model_copy(update={"source_id": f"doc-{i}", "title": f"公告{i}"}) for i in range(size)]
    events = [event().model_copy(update={"event_id": f"event-{i}", "source_id": s.source_id})
              for i, s in enumerate(sources)]
    ids = {s.source_id: s for s in sources}
    packet = build_news_research_evidence(ts_code=CODE, as_of=NOW, sources=sources, events=events,
        statuses=[status(source_ids=tuple(ids), availability="available" if size else "empty")])
    assert packet.snapshot.coverage.announcements.state == ("可用" if size else "查询为空")
    rows = _prompt_sources({"assessments": []}, ids, {k:k for k in ids}, focus=True,
                           protected_source_ids=frozenset({"doc-39"}))
    assert len(rows) <= 13 and len(packet.raw_sources) == size
    if size >= 40:
        assert "doc-39" in [r["source_id"] for r in rows]


def test_feed_conflict_ignores_future_status_or_unverified_event():
    from datetime import timedelta

    denied = status("stock_notice_report", availability="permission_denied", source_ids=())
    future = denied.model_copy(update={"checked_at": NOW + timedelta(days=1)})
    def packet(statuses, verified=True):
        return build_news_research_evidence(
            ts_code=CODE, as_of=NOW, sources=[source()],
            events=[event().model_copy(update={"verified": verified})], statuses=statuses)
    assert packet([denied, status(), future]).snapshot.coverage.announcements.state == "可用"
    assert "权限不足" in packet([denied]).snapshot.coverage.announcements.reason
    assert not packet([status()], False).raw_sources


def test_pdf_timeout_returns_no_excerpt_and_releases_slot(monkeypatch):
    timeouts = []
    def stall(*args, **kwargs):
        timeouts.append(kwargs["timeout"])
        raise pdf.subprocess.TimeoutExpired("pdf-reader", kwargs["timeout"])

    monkeypatch.setattr(pdf.subprocess, "run", stall)
    for _ in range(3):
        assert pdf.extract_pages(b"%PDF-stalled", perf_counter() + 10) == []
    assert timeouts == [4.0] * 3
