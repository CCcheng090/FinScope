"""Scoring strategy management, read-only full-market Shadow Diff, and safe local activation.

All operations run strictly against local SQLite cached facts — zero external data
providers and zero LLM calls.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import json
from statistics import fmean
from typing import Any

from finscope.research.factors import DEFAULT_FACTOR_REGISTRY, FactorContext
from finscope.research.scoring import (
    IndustryKind,
    RATING_LABELS,
    compute_score_with_spec,
)
from finscope.research.strategy_registry import (
    DEFAULT_SCORING_STRATEGY_ID,
    ScoringStrategySpec,
    load_builtin_scoring_strategies,
)


_KEY_ACTIVE_SCORING = "scoring_strategy_id"
_KEY_CUSTOM_SCORING = "scoring_custom_strategies_json"
_RATING_ORDER = ("强烈看多", "看多", "中立", "看空", "强烈看空")


class ScoringStrategyService:
    """Manage built-in & custom deterministic scoring strategies and shadow previews."""

    def __init__(self, repository: Any | None = None) -> None:
        self.repository = repository
        self._builtin = load_builtin_scoring_strategies()

    def _read_overrides(self) -> dict[str, str]:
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
        overrides = self._read_overrides()
        custom = self._load_custom(overrides)
        merged = {**self._builtin, **custom}
        preferred = (
            DEFAULT_SCORING_STRATEGY_ID,
            "attention_v4_a_share_balanced",
            "attention_v4_value_lowvol",
            "attention_v3_trend_enhanced",
            "attention_v3_tv_momentum",
            "attention_v3_tv_value",
        )
        ordered = [
            *(sid for sid in preferred if sid in merged),
            *(sorted(sid for sid in merged if sid not in preferred)),
        ]
        return [merged[sid] for sid in ordered]

    def resolve_active(
        self, *, fallback_strategy_id: str | None = None,
    ) -> ScoringStrategySpec:
        overrides = self._read_overrides()
        all_specs = {**self._builtin, **self._load_custom(overrides)}
        requested = (
            overrides.get(_KEY_ACTIVE_SCORING, "").strip()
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

    def build_projection(self, *, fallback_strategy_id: str | None = None) -> dict[str, Any]:
        strategies = self.list_strategies()
        active = self.resolve_active(fallback_strategy_id=fallback_strategy_id)
        return {
            "active_strategy_id": active.strategy_id,
            "active_policy_version": active.policy_version,
            "active_fingerprint": active.fingerprint,
            "registered_calculators": list(DEFAULT_FACTOR_REGISTRY.list_ids()),
            "strategies": [self._spec_dto(spec) for spec in strategies],
        }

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
        overrides = self._read_overrides()
        custom = self._load_custom(overrides)
        custom[spec.strategy_id] = spec
        serialized = json.dumps(
            [item.model_dump(mode="json") for item in custom.values()],
            ensure_ascii=False,
        )
        self.repository.set_runtime_settings({_KEY_CUSTOM_SCORING: serialized})
        if activate:
            return self.activate_strategy(spec.strategy_id)
        return self.build_projection()

    def _load_screener_rows(self) -> list[Any]:
        if self.repository is None:
            return []
        loader = getattr(self.repository, "list_all_screener_snapshots", None)
        if callable(loader):
            return list(loader())
        # Fallback: paginated read via query_screener if repository lacks bulk reader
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
            cache = bars_cache if bars_cache is not None else {}
            bars = self._get_cached_bars(row.ts_code, bars_cache=cache)
            eval_as_of = row.as_of or (max(b.traded_at for b in bars) if bars else datetime.now())
            extra_scores = {}
            for slot in extra_slots:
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

    def preview_shadow_diff(
        self,
        *,
        candidate_strategy_id: str | None = None,
        candidate_spec_payload: dict[str, Any] | None = None,
        baseline_strategy_id: str | None = None,
    ) -> dict[str, Any]:
        """Read-only comparison of a candidate scoring strategy vs baseline across cached stocks."""

        all_specs = {spec.strategy_id: spec for spec in self.list_strategies()}
        baseline = (
            all_specs[baseline_strategy_id]
            if baseline_strategy_id and baseline_strategy_id in all_specs
            else self.resolve_active()
        )
        if candidate_spec_payload is not None:
            cleaned = dict(candidate_spec_payload)
            cleaned.pop("fingerprint", None)
            cleaned.pop("weights", None)
            cleaned["builtin"] = False
            candidate = ScoringStrategySpec.model_validate(cleaned)
        elif candidate_strategy_id:
            if candidate_strategy_id not in all_specs:
                raise ValueError(f"Unknown candidate scoring strategy: {candidate_strategy_id}")
            candidate = all_specs[candidate_strategy_id]
        else:
            raise ValueError("Provide either candidate_strategy_id or candidate_spec")

        rows = [
            row for row in self._load_screener_rows()
            if (
                row.technical_score is not None
                or row.fundamental_score is not None
                or row.valuation_score is not None
            )
        ]

        baseline_eval: list[tuple[Any, float, str]] = []
        candidate_eval: list[tuple[Any, float, str]] = []
        base_dist = {label: 0 for label in _RATING_ORDER}
        cand_dist = {label: 0 for label in _RATING_ORDER}

        bars_cache: dict[str, list[Any]] = {}
        for row in rows:
            b_score, b_rating, _ = self._evaluate_row(row, baseline, bars_cache=bars_cache)
            c_score, c_rating, _ = self._evaluate_row(row, candidate, bars_cache=bars_cache)
            baseline_eval.append((row, b_score, b_rating))
            candidate_eval.append((row, c_score, c_rating))
            if b_rating in base_dist:
                base_dist[b_rating] += 1
            if c_rating in cand_dist:
                cand_dist[c_rating] += 1

        baseline_ranked = sorted(baseline_eval, key=lambda item: (-item[1], item[0].ts_code))
        candidate_ranked = sorted(candidate_eval, key=lambda item: (-item[1], item[0].ts_code))
        base_rank_map = {item[0].ts_code: (idx + 1, item[1], item[2]) for idx, item in enumerate(baseline_ranked)}
        cand_rank_map = {item[0].ts_code: (idx + 1, item[1], item[2]) for idx, item in enumerate(candidate_ranked)}

        base_top30 = {item[0].ts_code for item in baseline_ranked[:30]}
        cand_top30 = {item[0].ts_code for item in candidate_ranked[:30]}

        def _mover_entry(row: Any) -> dict[str, Any]:
            b_rank, b_score, b_rating = base_rank_map[row.ts_code]
            c_rank, c_score, c_rating = cand_rank_map[row.ts_code]
            return {
                "ts_code": row.ts_code,
                "name": row.name,
                "industry_name": row.industry_name,
                "baseline_score": b_score,
                "candidate_score": c_score,
                "score_delta": round(c_score - b_score, 2),
                "baseline_rank": b_rank,
                "candidate_rank": c_rank,
                "rank_delta": b_rank - c_rank,
                "baseline_rating": b_rating,
                "candidate_rating": c_rating,
            }

        row_by_code = {row.ts_code: row for row in rows}
        top30_entered = [
            _mover_entry(row_by_code[code])
            for code in sorted(cand_top30 - base_top30, key=lambda c: cand_rank_map[c][0])
        ]
        top30_exited = [
            _mover_entry(row_by_code[code])
            for code in sorted(base_top30 - cand_top30, key=lambda c: base_rank_map[c][0])
        ]
        all_movers = [_mover_entry(row) for row in rows]
        biggest_movers = sorted(
            all_movers,
            key=lambda item: (-abs(item["score_delta"]), item["candidate_rank"]),
        )[:10]

        base_scores = [item[1] for item in baseline_eval]
        cand_scores = [item[1] for item in candidate_eval]
        deltas = [c - b for b, c in zip(base_scores, cand_scores)]

        return {
            "baseline_strategy_id": baseline.strategy_id,
            "baseline_display_name": baseline.display_name,
            "candidate_strategy_id": candidate.strategy_id,
            "candidate_display_name": candidate.display_name,
            "total_evaluated": len(rows),
            "rating_distribution": [
                {
                    "rating": label,
                    "baseline_count": base_dist[label],
                    "candidate_count": cand_dist[label],
                    "delta": cand_dist[label] - base_dist[label],
                }
                for label in _RATING_ORDER
            ],
            "score_stats": {
                "baseline_mean": round(fmean(base_scores), 2) if base_scores else 0.0,
                "candidate_mean": round(fmean(cand_scores), 2) if cand_scores else 0.0,
                "mean_delta": round(fmean(deltas), 2) if deltas else 0.0,
                "max_up_delta": round(max(deltas), 2) if deltas else 0.0,
                "max_down_delta": round(min(deltas), 2) if deltas else 0.0,
            },
            "top30_overlap_count": len(base_top30 & cand_top30),
            "top30_entered": top30_entered,
            "top30_exited": top30_exited,
            "biggest_movers": biggest_movers,
        }

    def activate_strategy(self, strategy_id: str) -> dict[str, Any]:
        """Activate a validated strategy and recompute cached screener snapshots locally."""

        if self.repository is None:
            raise RuntimeError("Repository is required to activate a scoring strategy")
        all_specs = {spec.strategy_id: spec for spec in self.list_strategies()}
        cleaned = strategy_id.strip()
        if cleaned not in all_specs:
            raise ValueError(f"Unknown scoring strategy: {cleaned}")
        spec = all_specs[cleaned]
        self.repository.set_runtime_settings({_KEY_ACTIVE_SCORING: cleaned})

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
                score, rating_label, coverage = self._evaluate_row(row, spec, bars_cache=bars_cache)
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

        projection = self.build_projection(fallback_strategy_id=cleaned)
        projection["recomputed_count"] = recomputed
        return projection
