"""Bounded research events. Never serialize arbitrary objects or exception messages."""
import contextvars
import json
import logging
import threading
import time


_logger = logging.getLogger("finscope.research.telemetry")
_current = contextvars.ContextVar("research", default=None)
_lock = threading.RLock()
_sinks = []
_FIELDS = {
    "job_claimed": "claim_result queue_wait_ms backend",
    "job_completed": "status error_code total_exec_ms publish_ms",
    "job_stale_recovered": "stale_minutes error_code",
    "context_built": "money_flow_ms context_ms source_count cache_state",
    "enrichment_summary": "domains recalc_ms total_ms",
    "workflow_branch_completed": "stage role debate_round duration_ms outcome",
    "workflow_stage_completed": "stage wall_duration_ms branch_count slowest_role",
    "archive_committed": "archive_ms notification_ms notification_ok outcome",
    "workflow_completed": "duration_ms outcome",
    "debate_moderator_decision": (
        "completed_round max_debate_rounds debate_continue stopped_reason bull_valid_count "
        "bear_valid_count stop_detail affected_roles debate_complete last_complete_round"
    ),
    "debate_adjudication_audited": "debate_complete restricted_issue_count stop_detail",
    "llm_call_completed": ("stage role model strategy_version attempt duration_ms input_tokens "
                           "output_tokens total_tokens finish_reason json_fallback_used error_category"),
    "llm_validation_outcome": (
        "role attempt passed error_category degraded_fields citation_check_passed debate_round "
        "debate_stage validation_code item_index required_count missing_count exhausted outcome"
    ),
}
_CONTEXT = "job_id sync_ref ts_code deployment_mode requested_debate_rounds strategy_version".split()
VALIDATION_CODES = frozenset("""
unknown_claim_alias missing_domain_claim missing_required_source unknown_source_alias source_not_visible
opening_target_forbidden wrong_target_role wrong_target_round empty_without_gap invalid_relation
projection_incomplete token_truncated json_invalid schema_invalid narrative_invalid structured_contract_invalid
""".split())
_SAFE_VALUES = {
    "validation_code": VALIDATION_CODES,
    "debate_stage": {"opening", "rebuttal", "adjudication"},
    "stop_detail": {"invalid_output", "missing_node", "no_upstream", "abstained",
                    "conceded", "no_new_evidence", "max_rounds"},
}
_LABELS = set("""
ok abstained no_upstream invalid_output
claimed skipped_duplicate celery thread sync succeeded failed aborted unavailable running queued
local cloud hit miss partial unknown max_rounds insufficient_upstream converged
analysts_stage debate_round_1 debate_round_2 debate_round_3 synthesis_stage audit_stage
assessment synthesis research_manager technical_analyst fundamental_analyst news_event_analyst
bull_researcher bear_researcher evidence_audit set_risk_level research_brief event_analysis
stop length content_filter tool_calls function_call token_truncated schema_invalid json_invalid
source_reference_invalid claim_reference_invalid narrative_invalid structured_contract_invalid
not_found watchlist_stock_not_found llm_timeout llm_unavailable llm_output_invalid llm_request_failed llm_not_configured
research_context_invalid research_failed research_job_inactive scorecard_missing scorecard_recalculation_failed
llm_rate_limited llm_auth_failed llm_connection_failed llm_bad_request llm_server_error
llm_insufficient_balance llm_model_not_found llm_provider_unavailable trial_quota_exhausted
""".split())


def elapsed(start):
    return (time.perf_counter() - start) * 1000


def _version_tag(value):
    # AgentStrategyPack.version_tag is pack_id@version:fingerprint.
    pack, _, rest = value.partition("@")
    version, _, fingerprint = rest.partition(":")
    return (pack and version and "@" not in rest and any(c.isdigit() for c in version)
            and len(fingerprint) == 8 and all(c in "0123456789abcdef" for c in fingerprint))


def _safe(key, value):
    if key in _SAFE_VALUES:
        return value if type(value) is str and value in _SAFE_VALUES[key] else None
    if key == "affected_roles":
        return [role for role in ("bull_researcher", "bear_researcher")
                if isinstance(value, (list, tuple)) and role in value]
    if key in ("exhausted", "debate_complete"):
        return value if type(value) is bool else None
    if key in ("item_index", "required_count", "missing_count", "bull_valid_count",
               "bear_valid_count", "last_complete_round", "restricted_issue_count"):
        return value if type(value) is int and value >= 0 else None
    if key == "domains":
        return {name: {k: v if type(v) in (bool, float, int) else None
                       for k, v in value[name].items()
                       if k in ("cache_hit", "duration_ms", "timed_out", "ok")}
                for name in ("daily", "financial", "market", "soft_risk")}
    if key == "degraded_fields":
        return [k for k in ("executive_brief", "debate_verdict", "synthesis", "assessment")
                if k in (value or ())]
    if key.endswith(("_tokens", "_ms")):
        return value if type(value) in (int, float) and value >= 0 else None
    if key in ("requested_debate_rounds", "debate_round", "completed_round", "max_debate_rounds",
               "attempt", "source_count", "branch_count", "stale_minutes"):
        return value if type(value) is int else None
    if key in ("notification_ok", "debate_continue", "json_fallback_used", "passed", "citation_check_passed"):
        return value if type(value) is bool else None
    if type(value) is not str:
        return None
    if key == "ts_code":
        return value if len(value) == 9 and value[:6].isdigit() and value[6:] in (".SH", ".SZ", ".BJ") else None
    if key in ("job_id", "sync_ref", "model", "strategy_version"):
        if (len(value) <= 96 and value.isascii()
                and all(c.isalnum() or c in "-._:/@" for c in value)
                and ("@" not in value or (key == "strategy_version" and _version_tag(value)))
                and "://" not in value
                and not any(x in value.lower() for x in
                            ("sk-", "bearer", "password", "api_key", "authorization", "token"))):
            return value
        return None
    return value if value in _LABELS else None


class _SinkRegistration:
    def __init__(self, sink):
        self.sink = sink

    def __enter__(self):
        with _lock:
            _sinks.append(self.sink)
        return self.sink

    def __exit__(self, *args):
        with _lock:
            _sinks.remove(self.sink)


def register_telemetry_sink(sink):
    """Collect a copy of each sanitized event until the with block exits."""
    return _SinkRegistration(sink)


def emit_research_timing(event_type, **fields):
    try:
        ctx = _current.get()
        event = {"event_type": event_type, "elapsed_ms": elapsed(ctx.start) if ctx else None}
        for key in _CONTEXT + _FIELDS[event_type].split():
            event[key] = _safe(key, fields.get(key, ctx.fields.get(key) if ctx else None))
        payload = json.dumps(event, allow_nan=False)
        with _lock:
            for sink in tuple(_sinks):
                try:
                    sink(json.loads(payload))
                except Exception:
                    pass
        _logger.info(payload)
    except Exception:
        pass


class ResearchTelemetryContext:
    def __init__(self, settings=None, **fields):
        self.start = time.perf_counter()
        self.fields = {k: v for k, v in fields.items() if k in _CONTEXT}
        self.publish_ms = 0.0
        self.claimed = False
        self.job_reader = None
        self.outcome = None
        self.configure(settings)

    def configure(self, settings):
        if settings is not None:
            self.fields.update(deployment_mode="cloud" if getattr(settings, "auth_required", False) else "local",
                               requested_debate_rounds=getattr(settings, "llm_debate_rounds", None))

    def __enter__(self):
        self.token = _current.set(self)
        return self

    def claim(self, backend, claimed=True, reader=None):
        self.claimed = claimed
        self.job_reader = reader
        wait = None if reader else 0
        try:
            if reader:
                job = reader()
                wait = max(0, (job.started_at - job.created_at).total_seconds() * 1000)
        except Exception:
            pass
        emit_research_timing("job_claimed", backend=backend, queue_wait_ms=wait,
                             claim_result="claimed" if claimed else "skipped_duplicate")

    def __exit__(self, *args):
        try:
            if self.claimed:
                result = self.job_reader() if self.job_reader else self.outcome
                emit_research_timing("job_completed", status=getattr(result, "status", "failed"),
                                     error_code=getattr(result, "error_code", "research_failed"),
                                     total_exec_ms=elapsed(self.start), publish_ms=self.publish_ms)
        except Exception:
            pass
        finally:
            _current.reset(self.token)


def research_telemetry_scope(context=None, **fields):
    return context or ResearchTelemetryContext(**fields)


def update_research_context(**fields):
    ctx = _current.get()
    if ctx:
        ctx.fields.update(fields)
