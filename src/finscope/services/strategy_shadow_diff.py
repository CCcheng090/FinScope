"""Scoring strategy management and 3-strategy server cache materialization.

All operations run strictly against local SQLite/PostgreSQL cached facts — zero
external data providers and zero LLM calls.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import json
from typing import Any

from finscope.research.factors import (
    DEFAULT_FACTOR_REGISTRY,
    FactorContext,
    calc_liquidity_position_v1,
    calc_risk_lowvol_v1,
)
from finscope.research.scoring import (
    IndustryKind,
    RATING_LABELS,
    compute_score_with_spec,
)
from finscope.research.strategy_registry import (
    DEFAULT_SCORING_STRATEGY_ID,
    ScoringStrategySpec,
    get_builtin_strategy_for_style,
    load_builtin_scoring_strategies,
)
from finscope.storage import DEFAULT_LOCAL_USER_ID


_KEY_ACTIVE_SCORING = "scoring_strategy_id"
_KEY_CUSTOM_SCORING = "scoring_custom_strategies_json"


class ScoringStrategyService:
    """Manage the 3 built-in backtested v4 scoring strategies and per-user selection."""

    def __init__(
        self,
        repository: Any | None = None,
        *,
        user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> None:
        self.repository = repository
        self.user_id = user_id or DEFAULT_LOCAL_USER_ID
        self._builtin = load_builtin_scoring_strategies()

    @property
    def _is_multi_tenant_user(self) -> bool:
        return self.user_id != DEFAULT_LOCAL_USER_ID

    def _read_global_overrides(self) -> dict[str, str]:
        if self.repository is None:
            return {}
        getter = getattr(self.repository, "get_runtime_settings", None)
        if not callable(getter):
            return {}
        try:
            overrides, _ = getter()
            return dict(overrides)
        except Exception:
            return {}

    def _read_user_overrides(self) -> dict[str, str]:
        if self.repository is None:
            return {}
        if self._is_multi_tenant_user:
            getter = getattr(self.repository, "get_user_settings", None)
            if callable(getter):
                try:
                    overrides, _ = getter(self.user_id)
                    return dict(overrides)
                except Exception:
                    return {}
            return {}
        return self._read_global_overrides()

    def _save_user_active_strategy(self, strategy_id: str) -> None:
        if self.repository is None:
            raise RuntimeError("Repository is required to save scoring strategy selection")
        if self._is_multi_tenant_user:
            self.repository.set_user_settings(self.user_id, {_KEY_ACTIVE_SCORING: strategy_id})
        else:
            self.repository.set_runtime_settings({_KEY_ACTIVE_SCORING: strategy_id})

    def _load_custom(self, overrides: dict[str, str]) -> dict[str, ScoringStrategySpec]:
        raw_text = overrides.get(_KEY_CUSTOM_SCORING, "").strip()
        if not raw_text:
            return {}
        try:
            decoded = json.loads(raw_text)
        except json.JSONDecodeError:
            return {}
        if not isinstance(decoded, list):
            return {}
        custom: dict[str, ScoringStrategySpec] = {}
        for item in decoded:
            if not isinstance(item, dict):
                continue
            try:
                candidate = dict(item)
                candidate["builtin"] = False
                spec = ScoringStrategySpec.model_validate(candidate)
                if spec.strategy_id not in self._builtin:
                    custom[spec.strategy_id] = spec
            except Exception:
                continue
        return custom

    def list_strategies(self) -> list[ScoringStrategySpec]:
        global_overrides = self._read_global_overrides()
        custom = self._load_custom(global_overrides)
        merged = {**self._builtin, **custom}
        preferred = (
            "attention_v4_short_momentum",
            DEFAULT_SCORING_STRATEGY_ID,
            "attention_v4_value_lowvol",
        )
        ordered = [
            *(sid for sid in preferred if sid in merged),
            *(sorted(sid for sid in merged if sid not in preferred)),
        ]
        return [merged[sid] for sid in ordered]

    def is_builtin(self, strategy_id: str) -> bool:
        return strategy_id.strip() in self._builtin

    def resolve_active(
        self, *, fallback_strategy_id: str | None = None,
    ) -> ScoringStrategySpec:
        global_overrides = self._read_global_overrides()
        user_overrides = self._read_user_overrides()
        all_specs = {**self._builtin, **self._load_custom(global_overrides)}
        requested = (
            user_overrides.get(_KEY_ACTIVE_SCORING, "").strip()
            or (fallback_strategy_id or "").strip()
            or DEFAULT_SCORING_STRATEGY_ID
        )
        return (
            all_specs.get(requested)
            or all_specs.get(DEFAULT_SCORING_STRATEGY_ID)
            or next(iter(all_specs.values()))
        )

    def _spec_dto(self, spec: ScoringStrategySpec) -> dict[str, Any]:
        return {
            **spec.model_dump(mode="json"),
            "weights": spec.weight_map(),
            "fingerprint": spec.fingerprint,
        }

    def build_projection(self, *, fallback_strategy_id: str | None = None, allow_custom: bool = True) -> dict[str, Any]:
        strategies = self.list_strategies()
        active = self.resolve_active(fallback_strategy_id=fallback_strategy_id)
        if not allow_custom:
            strategies = [spec for spec in strategies if spec.builtin]
            if not active.builtin:
                active = self._builtin[DEFAULT_SCORING_STRATEGY_ID]
        data = {
            "active_strategy_id": active.strategy_id,
            "active_policy_version": active.policy_version,
            "active_fingerprint": active.fingerprint,
            "registered_calculators": list(DEFAULT_FACTOR_REGISTRY.list_ids()),
            "strategies": [self._spec_dto(spec) for spec in strategies],
        }

        if not allow_custom:
            data.update(can_customize=False, can_export=False, ota_managed=True, registered_calculators=[])
            for spec in data["strategies"]:
                spec.update(factors=[], event_modifier={}, rating_thresholds={}, coverage_caps={},
                            neutral_anchor=50.0, deep_research_threshold=0.0, risk_penalty_max=0.0,
                            hard_risk_policy_version="")
        return data

    def import_strategy(
        self, raw_spec: dict[str, Any], *, activate: bool = False,
    ) -> dict[str, Any]:
        if self.repository is None:
            raise RuntimeError("Repository is required to import a scoring strategy")
        candidate = dict(raw_spec)
        candidate.pop("fingerprint", None)
        candidate.pop("weights", None)
        candidate["builtin"] = False
        spec = ScoringStrategySpec.model_validate(candidate)
        if spec.strategy_id in self._builtin:
            raise ValueError(
                f"Cannot overwrite built-in scoring strategy '{spec.strategy_id}'; use a distinct strategy_id"
            )
        global_overrides = self._read_global_overrides()
        custom = self._load_custom(global_overrides)
        custom[spec.strategy_id] = spec
        serialized = json.dumps(
            [item.model_dump(mode="json") for item in custom.values()],
            ensure_ascii=False,
        )
        self.repository.set_runtime_settings({_KEY_CUSTOM_SCORING: serialized})
        if activate:
            return self.activate_strategy(spec.strategy_id, allow_custom=True)
        return self.build_projection()

    def _load_screener_rows(self) -> list[Any]:
        if self.repository is None:
            return []
        loader = getattr(self.repository, "list_all_screener_snapshots", None)
        if callable(loader):
            return list(loader())
        page = self.repository.query_screener(scope="all", page=1, page_size=200)
        rows = list(page.items)
        total = int(page.total)
        p = 2
        while len(rows) < total:
            nxt = self.repository.query_screener(scope="all", page=p, page_size=200)
            if not nxt.items:
                break
            rows.extend(nxt.items)
            p += 1
        return rows

    def _get_cached_bars(
        self, ts_code: str, *, bars_cache: dict[str, list[Any]],
    ) -> list[Any]:
        if ts_code in bars_cache:
            return bars_cache[ts_code]
        bars: list[Any] = []
        if self.repository is not None:
            getter = getattr(self.repository, "get_daily_bars", None)
            if callable(getter):
                try:
                    bars = list(getter(ts_code))
                except Exception:
                    bars = []
        bars_cache[ts_code] = bars
        return bars

    def _evaluate_row(
        self,
        row: Any,
        spec: ScoringStrategySpec,
        *,
        bars_cache: dict[str, list[Any]] | None = None,
    ) -> tuple[float, str, float]:
        extra_slots = [
            slot for slot in spec.factors
            if slot.factor_name not in {"technical", "fundamental", "valuation"}
        ]
        extra_scores: dict[str, float | None] | None = None
        if extra_slots:
            extra_scores = {}
            missing_slots = []
            for slot in extra_slots:
                cached_val = None
                if slot.factor_name == "liquidity_position":
                    cached_val = getattr(row, "liquidity_position_score", None)
                elif slot.factor_name == "risk_lowvol":
                    cached_val = getattr(row, "risk_lowvol_score", None)
                if cached_val is not None:
                    extra_scores[slot.factor_name] = float(cached_val)
                else:
                    missing_slots.append(slot)
            if missing_slots:
                cache = bars_cache if bars_cache is not None else {}
                bars = self._get_cached_bars(row.ts_code, bars_cache=cache)
                eval_as_of = row.as_of or (max(b.traded_at for b in bars) if bars else datetime.now())
                for slot in missing_slots:
                    calc = DEFAULT_FACTOR_REGISTRY.get(slot.calculator_id)
                    out = calc(
                        FactorContext(
                            ts_code=row.ts_code,
                            as_of=eval_as_of,
                            industry_kind=IndustryKind.UNKNOWN,
                            bars=bars,
                            financial_snapshot=None,
                            valuation_snapshot=None,
                            verified_events=(),
                            max_age_days=slot.max_age_days,
                            params=dict(slot.params),
                        )
                    )
                    extra_scores[slot.factor_name] = out.score

        _base, score, coverage, rating_enum, _elig = compute_score_with_spec(
            spec=spec,
            technical_score=row.technical_score,
            fundamental_score=row.fundamental_score,
            valuation_score=row.valuation_score,
            extra_factor_scores=extra_scores,
            event_delta=float(getattr(row, "event_delta", 0.0) or 0.0),
            risk_penalty=float(row.risk_penalty or 0.0),
            hard_risk_triggered=bool(row.hard_risk_triggered),
        )
        return score, RATING_LABELS[rating_enum], coverage

    def materialize_three_strategy_caches(self) -> int:
        """Compute and persist all 3 backtested v4 strategy scores across cached snapshots."""

        if self.repository is None:
            raise RuntimeError("Repository is required to materialize strategy caches")
        rows = self._load_screener_rows()
        if not rows or not hasattr(self.repository, "bulk_upsert_screener_snapshots"):
            return 0

        mom_spec = get_builtin_strategy_for_style("momentum")
        bal_spec = get_builtin_strategy_for_style("balanced")
        val_spec = get_builtin_strategy_for_style("value")

        now = datetime.now()
        bars_cache: dict[str, list[Any]] = {}
        needs_bars = any(
            (
                getattr(row, "liquidity_position_score", None) is None
                or getattr(row, "risk_lowvol_score", None) is None
            )
            and (
                row.technical_score is not None
                or row.fundamental_score is not None
                or row.valuation_score is not None
            )
            for row in rows
        )
        bulk_loader = getattr(self.repository, "get_recent_daily_bars_bulk", None)
        if needs_bars and callable(bulk_loader):
            latest_as_of = max((r.as_of for r in rows if r.as_of is not None), default=now)
            try:
                bars_cache = dict(bulk_loader(latest_as_of - timedelta(days=380)))
            except Exception:
                bars_cache = {}

        updated_rows = []
        for row in rows:
            if (
                row.technical_score is None
                and row.fundamental_score is None
                and row.valuation_score is None
            ):
                continue
            liq_score = getattr(row, "liquidity_position_score", None)
            lowvol_score = getattr(row, "risk_lowvol_score", None)
            if liq_score is None or lowvol_score is None:
                bars = self._get_cached_bars(row.ts_code, bars_cache=bars_cache)
                if bars:
                    eval_as_of = row.as_of or max(b.traded_at for b in bars)
                    ctx = FactorContext(
                        ts_code=row.ts_code,
                        as_of=eval_as_of,
                        industry_kind=IndustryKind.UNKNOWN,
                        bars=bars,
                        financial_snapshot=None,
                        valuation_snapshot=None,
                        verified_events=(),
                        max_age_days=10,
                        params={},
                    )
                    if liq_score is None:
                        liq_score = calc_liquidity_position_v1(ctx).score
                    if lowvol_score is None:
                        lowvol_score = calc_risk_lowvol_v1(ctx).score
            enriched = replace(
                row,
                liquidity_position_score=liq_score,
                risk_lowvol_score=lowvol_score,
            )
            mom_s, mom_r, mom_c = self._evaluate_row(enriched, mom_spec, bars_cache=bars_cache)
            bal_s, bal_r, bal_c = self._evaluate_row(enriched, bal_spec, bars_cache=bars_cache)
            val_s, val_r, val_c = self._evaluate_row(enriched, val_spec, bars_cache=bars_cache)
            updated_rows.append(
                replace(
                    enriched,
                    score=bal_s,
                    rating=bal_r,
                    coverage_rate=bal_c,
                    momentum_score=mom_s,
                    momentum_rating=mom_r,
                    momentum_coverage=mom_c,
                    balanced_score=bal_s,
                    balanced_rating=bal_r,
                    balanced_coverage=bal_c,
                    value_score=val_s,
                    value_rating=val_r,
                    value_coverage=val_c,
                    updated_at=now,
                )
            )
        if updated_rows:
            self.repository.bulk_upsert_screener_snapshots(updated_rows)
        return len(updated_rows)

    def activate_strategy(
        self,
        strategy_id: str,
        *,
        allow_custom: bool = True,
    ) -> dict[str, Any]:
        """Select a scoring strategy for the current user.

        Built-in strategies (short/mid/long v4) are served directly from precomputed
        server cache with zero recompute delay. Custom imported strategies remain
        admin-only and recompute cached snapshots when activated.
        """

        if self.repository is None:
            raise RuntimeError("Repository is required to activate a scoring strategy")
        all_specs = {spec.strategy_id: spec for spec in self.list_strategies()}
        cleaned = strategy_id.strip()
        if cleaned not in all_specs:
            raise ValueError(f"Unknown scoring strategy: {cleaned}")
        spec = all_specs[cleaned]
        if not spec.builtin and not allow_custom:
            raise PermissionError("admin_required")

        self._save_user_active_strategy(cleaned)

        recomputed: int | None = None
        if not spec.builtin:
            rows = self._load_screener_rows()
            recomputed = 0
            if rows and hasattr(self.repository, "bulk_upsert_screener_snapshots"):
                now = datetime.now()
                updated_rows = []
                bars_cache: dict[str, list[Any]] = {}
                for row in rows:
                    if (
                        row.technical_score is None
                        and row.fundamental_score is None
                        and row.valuation_score is None
                    ):
                        continue
                    score, rating_label, coverage = self._evaluate_row(
                        row, spec, bars_cache=bars_cache,
                    )
                    updated_rows.append(
                        replace(
                            row,
                            score=score,
                            rating=rating_label,
                            coverage_rate=coverage,
                            updated_at=now,
                        )
                    )
                if updated_rows:
                    self.repository.bulk_upsert_screener_snapshots(updated_rows)
                    recomputed = len(updated_rows)

        projection = self.build_projection(fallback_strategy_id=cleaned, allow_custom=allow_custom)
        if recomputed is not None:
            projection["recomputed_count"] = recomputed
        return projection
