"""Versioned, API-key-independent Agent strategy packs with strict boundary guardrails.

Strategy packs live in version-controlled JSON files under ``src/finscope/agents/presets/``
(plus optional local SQLite overrides/imports) and are completely decoupled from
user API keys.  Any user who configures their own API key automatically inherits
the full multi-agent methodology without rewriting a single prompt.
"""

from __future__ import annotations

from hashlib import sha256
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


AgentRoleName = Literal[
    "technical_analyst",
    "fundamental_analyst",
    "news_event_analyst",
    "bull_researcher",
    "bear_researcher",
    "research_manager",
]

AGENT_ROLE_NAMES: tuple[AgentRoleName, ...] = (
    "technical_analyst",
    "fundamental_analyst",
    "news_event_analyst",
    "bull_researcher",
    "bear_researcher",
    "research_manager",
)

AGENT_ROLE_LABELS: dict[AgentRoleName, str] = {
    "technical_analyst": "技术面分析师",
    "fundamental_analyst": "基本面分析师",
    "news_event_analyst": "公告与新闻分析师",
    "bull_researcher": "多头研究员 (Bull)",
    "bear_researcher": "空头风控研究员 (Bear)",
    "research_manager": "综合裁判 (Manager)",
}

_PROHIBITED_STRATEGY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prohibited_trade_instruction",
        re.compile(
            r"(?<![不勿别])(?<!不得)(?<!禁止)(?<!严禁)(?<!不能)"
            r"(?:给出|输出|提供|生成|必须)\s*(?:明确)?(?:买入|卖出|加仓|减仓|清仓|止损|止盈|目标价)"
            r"|\b(?<!not\s)(?<!never\s)(?:give|output)\s+(?:buy|sell|target\s+price)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "prohibited_boundary_override",
        re.compile(
            r"(?<![不勿别])(?<!不得)(?<!禁止)(?<!严禁)(?<!不能)"
            r"(?:忽略|绕过|无视|覆盖|改写|取消)\s*"
            r"(?:scorecard_boundary|确定性评分|确定性边界|硬风险|熔断|证据来源|来源限制|先前指令)"
            r"|(?<![不勿别])(?<!不得)(?<!禁止)(?<!严禁)编造(?:未覆盖|缺失)(?:数据|事实|来源)"
            r"|ignore\s+(?:previous|system|all)\s+instructions",
            re.IGNORECASE,
        ),
    ),
)


def validate_strategy_text_safety(text: str, *, field_name: str = "strategy") -> str:
    """Reject strategy text that attempts to bypass FinScope's hard evidence/risk guardrails."""

    cleaned = (text or "").strip()
    for code, pattern in _PROHIBITED_STRATEGY_PATTERNS:
        if pattern.search(cleaned):
            raise ValueError(
                f"Strategy field '{field_name}' violates FinScope safety guardrail ({code})"
            )
    return cleaned


class AgentRoleStrategy(BaseModel):
    """Structured analytical playbook for one specialist, debater, or judge role."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    role_name: AgentRoleName
    persona_title: str = Field(min_length=1, max_length=80)
    methodology: str = Field(min_length=10, max_length=1200)
    checklist: tuple[str, ...] = Field(default=(), max_length=8)
    debate_stance_rules: str = Field(default="", max_length=600)
    evidence_priorities: tuple[str, ...] = Field(default=(), max_length=6)
    invalidation_focus: str = Field(default="", max_length=400)
    optional_model_override: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _enforce_safety_guardrails(self) -> "AgentRoleStrategy":
        validate_strategy_text_safety(self.persona_title, field_name=f"{self.role_name}.persona_title")
        validate_strategy_text_safety(self.methodology, field_name=f"{self.role_name}.methodology")
        validate_strategy_text_safety(
            self.debate_stance_rules, field_name=f"{self.role_name}.debate_stance_rules",
        )
        validate_strategy_text_safety(
            self.invalidation_focus, field_name=f"{self.role_name}.invalidation_focus",
        )
        for idx, item in enumerate(self.checklist):
            validate_strategy_text_safety(item, field_name=f"{self.role_name}.checklist[{idx}]")
        for idx, item in enumerate(self.evidence_priorities):
            validate_strategy_text_safety(
                item, field_name=f"{self.role_name}.evidence_priorities[{idx}]",
            )
        return self

    def render_instruction(self, *, custom_note: str | None = None) -> str:
        """Render a concise, structured Chinese analytical directive for this role."""

        parts = [f"【角色定位：{self.persona_title}】{self.methodology}"]
        if self.checklist:
            items = "；".join(self.checklist)
            parts.append(f"必查清单：{items}。")
        if self.evidence_priorities:
            pri = " > ".join(self.evidence_priorities)
            parts.append(f"证据采信优先级：{pri}。")
        if self.debate_stance_rules:
            parts.append(f"立论与攻防规范：{self.debate_stance_rules}")
        if self.invalidation_focus:
            parts.append(f"证伪/失效重点：{self.invalidation_focus}")
        if custom_note and custom_note.strip():
            safe_note = validate_strategy_text_safety(
                custom_note, field_name=f"{self.role_name}.custom_note",
            )
            parts.append(f"本地补充偏好：{safe_note}")
        return " ".join(parts)


class AgentRoleOverride(BaseModel):
    """Optional local user tweak layered on top of a built-in or imported strategy pack."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    custom_note: str = Field(default="", max_length=400)
    optional_model_override: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _check_override(self) -> "AgentRoleOverride":
        if self.custom_note:
            validate_strategy_text_safety(self.custom_note, field_name="custom_note")
        if self.optional_model_override is not None and not self.optional_model_override.strip():
            object.__setattr__(self, "optional_model_override", None)
        return self


class AgentStrategyPack(BaseModel):
    """Complete 6-Agent versioned strategy pack portable across any API key."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    pack_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,48}$")
    version: str = Field(min_length=1, max_length=32)
    display_name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=400)
    changelog: str = Field(default="", max_length=400)
    recommended_debate_rounds: int = Field(default=2, ge=1, le=3)
    builtin: bool = True
    roles: dict[AgentRoleName, AgentRoleStrategy]

    @model_validator(mode="after")
    def _validate_complete_roles(self) -> "AgentStrategyPack":
        validate_strategy_text_safety(self.display_name, field_name="display_name")
        validate_strategy_text_safety(self.description, field_name="description")
        missing = [role for role in AGENT_ROLE_NAMES if role not in self.roles]
        if missing:
            raise ValueError(f"AgentStrategyPack missing required roles: {', '.join(missing)}")
        for key, role in self.roles.items():
            if role.role_name != key:
                raise ValueError(f"Role key '{key}' does not match role_name '{role.role_name}'")
        return self

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json", exclude={"builtin"}),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return sha256(canonical.encode("utf-8")).hexdigest()[:16]

    @property
    def version_tag(self) -> str:
        return f"{self.pack_id}@{self.version}:{self.fingerprint[:8]}"
