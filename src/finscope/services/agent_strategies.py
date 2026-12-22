"""Agent preset strategy loader, SQLite override merger, and safe JSON import/export.

Built-in presets live in git-tracked JSON files under ``src/finscope/agents/presets/``.
Optional user customizations (active pack, per-role notes/model overrides, and imported
custom packs) persist in local SQLite ``runtime_settings`` without ever storing or
exporting API keys or provider credentials.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from finscope.agents.strategy_models import (
    AGENT_ROLE_LABELS,
    AGENT_ROLE_NAMES,
    AgentRoleName,
    AgentRoleOverride,
    AgentStrategyPack,
)


PRESETS_DIR = Path(__file__).resolve().parents[1] / "agents" / "presets"
DEFAULT_AGENT_STRATEGY_PACK_ID = "institutional_balanced"
DEFAULT_LOCAL_USER_ID = "local-owner"

_KEY_ACTIVE_PACK = "agent_strategy_pack_id"
_KEY_ROLE_OVERRIDES = "agent_role_overrides_json"
_KEY_CUSTOM_PACKS = "agent_custom_strategy_packs_json"


@dataclass(frozen=True, slots=True)
class EffectiveAgentStrategy:
    """Resolved strategy ready to inject into LiveResearchWorkflow."""

    pack: AgentStrategyPack
    role_instructions: dict[str, str]
    role_model_overrides: dict[str, str]
    role_overrides: dict[str, AgentRoleOverride]
    version_tag: str


def load_builtin_agent_strategy_packs() -> dict[str, AgentStrategyPack]:
    """Load and validate all repository-shipped built-in Agent strategy packs."""

    packs: dict[str, AgentStrategyPack] = {}
    if not PRESETS_DIR.exists():
        return packs
    for path in sorted(PRESETS_DIR.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["builtin"] = True
        pack = AgentStrategyPack.model_validate(raw)
        packs[pack.pack_id] = pack
    return packs


class AgentStrategyService:
    """Manage built-in & custom Agent strategy packs independently of API keys."""

    def __init__(
        self, repository: Any | None = None, *, user_id: str = DEFAULT_LOCAL_USER_ID,
        allow_custom: bool = True,
    ) -> None:
        self.repository = repository
        self.user_id = user_id or DEFAULT_LOCAL_USER_ID
        self.allow_custom = allow_custom
        self._builtin_packs = load_builtin_agent_strategy_packs()

    def _read_runtime_overrides(self) -> dict[str, str]:
        if self.repository is None:
            return {}
        if self.user_id != DEFAULT_LOCAL_USER_ID:
            user_getter = getattr(self.repository, "get_user_settings", None)
            if callable(user_getter):
                try:
                    overrides, _ = user_getter(self.user_id)
                    if not self.allow_custom:
                        return {_KEY_ACTIVE_PACK: overrides.get(_KEY_ACTIVE_PACK, "")}
                    return dict(overrides)
                except Exception:
                    return {}
            return {}
        merged: dict[str, str] = {}
        getter = getattr(self.repository, "get_runtime_settings", None)
        if callable(getter):
            try:
                overrides, _ = getter()
                merged.update(overrides)
            except Exception:
                pass
        user_getter = getattr(self.repository, "get_user_settings", None)
        if callable(user_getter):
            try:
                user_overrides, _ = user_getter(self.user_id)
                merged.update(user_overrides)
            except Exception:
                pass
        return merged

    def _write_overrides(self, updates: dict[str, str | None]) -> None:
        if self.repository is None:
            raise RuntimeError("Repository is required to persist agent strategies")
        if self.user_id != DEFAULT_LOCAL_USER_ID:
            self.repository.set_user_settings(self.user_id, updates)
            return
        self.repository.set_runtime_settings(updates)

    def _load_custom_packs(self, overrides: dict[str, str]) -> dict[str, AgentStrategyPack]:
        raw_text = overrides.get(_KEY_CUSTOM_PACKS, "").strip()
        if not raw_text:
            return {}
        try:
            decoded = json.loads(raw_text)
        except json.JSONDecodeError:
            return {}
        if not isinstance(decoded, list):
            return {}
        custom: dict[str, AgentStrategyPack] = {}
        for entry in decoded:
            if not isinstance(entry, dict):
                continue
            try:
                candidate = dict(entry)
                candidate["builtin"] = False
                pack = AgentStrategyPack.model_validate(candidate)
                if pack.pack_id not in self._builtin_packs:
                    custom[pack.pack_id] = pack
            except Exception:
                continue
        return custom

    def _load_role_overrides(self, overrides: dict[str, str]) -> dict[str, AgentRoleOverride]:
        raw_text = overrides.get(_KEY_ROLE_OVERRIDES, "").strip()
        if not raw_text:
            return {}
        try:
            decoded = json.loads(raw_text)
        except json.JSONDecodeError:
            return {}
        if not isinstance(decoded, dict):
            return {}
        parsed: dict[str, AgentRoleOverride] = {}
        for role_name, entry in decoded.items():
            if role_name not in AGENT_ROLE_NAMES or not isinstance(entry, dict):
                continue
            try:
                parsed[role_name] = AgentRoleOverride.model_validate(entry)
            except Exception:
                continue
        return parsed

    def list_packs(self) -> list[AgentStrategyPack]:
        overrides = self._read_runtime_overrides()
        custom = self._load_custom_packs(overrides)
        merged = {**self._builtin_packs, **custom}
        ordered_ids = [
            *(pid for pid in (DEFAULT_AGENT_STRATEGY_PACK_ID, "momentum_catalyst", "strict_risk_defense") if pid in merged),
            *(sorted(pid for pid in merged if pid not in {DEFAULT_AGENT_STRATEGY_PACK_ID, "momentum_catalyst", "strict_risk_defense"})),
        ]
        return [merged[pid] for pid in ordered_ids]

    def resolve_effective(
        self, *, fallback_pack_id: str | None = None,
    ) -> EffectiveAgentStrategy:
        """Merge built-in/custom pack with optional local per-role overrides."""

        overrides = self._read_runtime_overrides()
        custom = self._load_custom_packs(overrides)
        all_packs = {**self._builtin_packs, **custom}
        requested_id = (
            overrides.get(_KEY_ACTIVE_PACK, "").strip()
            or (fallback_pack_id or "").strip()
            or DEFAULT_AGENT_STRATEGY_PACK_ID
        )
        pack = (
            all_packs.get(requested_id)
            or all_packs.get(DEFAULT_AGENT_STRATEGY_PACK_ID)
            or next(iter(all_packs.values()))
        )
        role_overrides = self._load_role_overrides(overrides)
        role_instructions: dict[str, str] = {}
        role_model_overrides: dict[str, str] = {}
        for role_name in AGENT_ROLE_NAMES:
            role_spec = pack.roles[role_name]
            override = role_overrides.get(role_name)
            custom_note = override.custom_note if override else ""
            role_instructions[role_name] = role_spec.render_instruction(
                custom_note=custom_note or None,
            )
            model_override = (
                override.optional_model_override
                if override and override.optional_model_override
                else role_spec.optional_model_override
            )
            if model_override:
                role_model_overrides[role_name] = model_override
        return EffectiveAgentStrategy(
            pack=pack,
            role_instructions=role_instructions,
            role_model_overrides=role_model_overrides,
            role_overrides=role_overrides,
            version_tag=pack.version_tag,
        )

    def build_projection(self, *, fallback_pack_id: str | None = None) -> dict[str, Any]:
        """Build a browser-safe DTO projection (never includes any API keys or secrets)."""

        packs = self.list_packs()
        effective = self.resolve_effective(fallback_pack_id=fallback_pack_id)
        data = {
            "active_pack_id": effective.pack.pack_id,
            "active_version_tag": effective.version_tag,
            "role_labels": dict(AGENT_ROLE_LABELS),
            "role_overrides": {
                role: override.model_dump(mode="json")
                for role, override in effective.role_overrides.items()
            },
            "packs": [
                {
                    **pack.model_dump(mode="json"),
                    "fingerprint": pack.fingerprint,
                    "version_tag": pack.version_tag,
                }
                for pack in packs
            ],
        }

        if not self.allow_custom:
            data.update(can_customize=False, can_export=False, ota_managed=True, role_overrides={})
            for pack in data["packs"]:
                pack["roles"] = {
                    name: dict(role_name=role["role_name"], persona_title=role["persona_title"],
                               methodology="")
                    for name, role in pack["roles"].items()
                }
        return data

    def save_active_selection(
        self,
        *,
        pack_id: str | None = None,
        role_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Persist active strategy pack selection and optional per-role overrides."""

        if self.repository is None:
            raise RuntimeError("Repository is required to persist agent strategies")
        overrides = self._read_runtime_overrides()
        all_packs = {**self._builtin_packs, **self._load_custom_packs(overrides)}
        updates: dict[str, str | None] = {}

        if pack_id is not None:
            cleaned = pack_id.strip()
            if not self.allow_custom and cleaned not in self._builtin_packs:
                for settings, _ in (self.repository.get_user_settings(self.user_id),
                                    self.repository.get_runtime_settings()):
                    if cleaned in self._load_custom_packs(settings):
                        raise PermissionError("admin_required")
            if cleaned not in all_packs:
                raise ValueError(f"Unknown agent strategy pack: {cleaned}")
            updates[_KEY_ACTIVE_PACK] = cleaned

        if role_overrides is not None:
            validated: dict[str, dict[str, Any]] = {}
            for role_name, raw_entry in role_overrides.items():
                if role_name not in AGENT_ROLE_NAMES:
                    raise ValueError(f"Unknown agent role: {role_name}")
                parsed = AgentRoleOverride.model_validate(raw_entry)
                if parsed.custom_note or parsed.optional_model_override:
                    validated[role_name] = parsed.model_dump(mode="json")
            updates[_KEY_ROLE_OVERRIDES] = json.dumps(validated, ensure_ascii=False)

        if updates:
            self._write_overrides(updates)
        return self.build_projection(fallback_pack_id=pack_id)

    def import_pack(
        self, raw_pack: dict[str, Any], *, activate: bool = True,
    ) -> dict[str, Any]:
        """Validate and store a portable JSON AgentStrategyPack in local SQLite."""

        if self.repository is None:
            raise RuntimeError("Repository is required to import an agent strategy pack")
        candidate = dict(raw_pack)
        # Strip derived metadata fields that export includes
        candidate.pop("fingerprint", None)
        candidate.pop("version_tag", None)
        candidate["builtin"] = False
        pack = AgentStrategyPack.model_validate(candidate)
        if pack.pack_id in self._builtin_packs:
            raise ValueError(
                f"Cannot overwrite built-in pack '{pack.pack_id}'; use a distinct custom pack_id"
            )

        overrides = self._read_runtime_overrides()
        custom = self._load_custom_packs(overrides)
        custom[pack.pack_id] = pack
        serialized = json.dumps(
            [item.model_dump(mode="json") for item in custom.values()],
            ensure_ascii=False,
        )
        updates: dict[str, str | None] = {_KEY_CUSTOM_PACKS: serialized}
        if activate:
            updates[_KEY_ACTIVE_PACK] = pack.pack_id
        self._write_overrides(updates)
        return self.build_projection()

    def export_pack(self, pack_id: str | None = None) -> dict[str, Any]:
        """Export one strategy pack as pure credential-free JSON."""

        effective = self.resolve_effective()
        if pack_id:
            all_packs = {p.pack_id: p for p in self.list_packs()}
            if pack_id not in all_packs:
                raise KeyError(pack_id)
            pack = all_packs[pack_id]
        else:
            pack = effective.pack
        return {
            **pack.model_dump(mode="json", exclude={"builtin"}),
            "fingerprint": pack.fingerprint,
            "version_tag": pack.version_tag,
        }

    def reset_to_default(self) -> dict[str, Any]:
        """Reset active pack to repository default and clear local role overrides."""

        if self.repository is None:
            raise RuntimeError("Repository is required to reset agent strategies")
        self._write_overrides({
            _KEY_ACTIVE_PACK: DEFAULT_AGENT_STRATEGY_PACK_ID,
            _KEY_ROLE_OVERRIDES: None,
        })
        return self.build_projection()
