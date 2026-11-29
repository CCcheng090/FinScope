import json

from evaluation.fixtures import build_case_state
from evaluation.mock_llm import OfflineRoleAwareClient


def test_valid_mock_returns_only_case_source_aliases() -> None:
    case, _state = build_case_state("GS-N-01")
    client = OfflineRoleAwareClient(mode=case.mock_mode)

    reply = client.chat.completions.create(
        messages=[{"role": "user", "content": json.dumps({"role": "technical_analyst", "allowed_source_ids": ["S1"]})}],
        model="offline-evaluator",
    )

    assert "S1" in reply.choices[0].message.content
    assert client.network_calls == 0


def test_invalid_json_mode_never_returns_raw_secret_or_network_error() -> None:
    client = OfflineRoleAwareClient(mode="invalid_json")

    reply = client.chat.completions.create(
        messages=[{"role": "user", "content": "{}"}], model="offline-evaluator"
    )

    assert reply.choices[0].message.content == "not-json"
    assert client.network_calls == 0
