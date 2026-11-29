"""A deterministic, OpenAI-shaped LLM stub used only by the offline harness."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any


class OfflineRoleAwareClient:
    """Return controlled structured content without touching a network client."""

    def __init__(self, *, mode: str) -> None:
        self.mode = mode
        self.network_calls = 0
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        request = json.loads(kwargs["messages"][-1]["content"])
        role = request.get("role", "llm_synthesizer")
        aliases = request.get("allowed_source_ids") or ["S1"]
        source_alias = aliases[0]

        if self.mode == "invalid_json":
            content = "not-json"
        elif self.mode == "invalid_source":
            content = json.dumps({
                "summary": "离线错误来源。",
                "claims": ["离线结论。"],
                "claim_evidence": [{"claim": "离线结论。", "evidence_ids": ["fabricated-source"]}],
                "uncertainties": [],
                "confidence": 0.1,
            }, ensure_ascii=False)
        elif self.mode == "invalid_lineage":
            content = json.dumps({
                "summary": "离线血缘错误。",
                "findings": [{
                    "claim": "离线结论。",
                    "evidence_ids": [source_alias],
                    "upstream_claim_ids": ["unknown-claim"],
                }],
                "data_gaps": [],
                "uncertainties": [],
                "confidence": 0.1,
            }, ensure_ascii=False)
        elif role == "llm_synthesizer":
            content = json.dumps({
                "final_summary": "离线证据表明仍需持续核验，不构成交易建议。",
                "key_facts": [{
                    "claim": "离线事实已由来源记录确认。",
                    "evidence_ids": [source_alias],
                    "upstream_claim_ids": ["C1"],
                }],
                "disagreement": "正反论据对持续性存在分歧。",
                "data_gaps": [],
                "confidence": 0.7,
            }, ensure_ascii=False)
        else:
            claim = "离线来源支持继续研究，但不构成交易建议。"
            content = json.dumps({
                "summary": claim,
                "claims": [claim],
                "claim_evidence": [{"claim": claim, "evidence_ids": [source_alias]}],
                "uncertainties": [],
                "confidence": 0.7,
            }, ensure_ascii=False)

        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
