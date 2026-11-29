import pytest
from pydantic import ValidationError

from finscope.models import ClaimEvidence


def test_legacy_claim_evidence_json_uses_lineage_defaults() -> None:
    item = ClaimEvidence.model_validate_json(
        '{"claim":"Legacy conclusion","evidence_ids":["source-1"]}'
    )

    assert item.claim_id is None
    assert item.upstream_claim_ids == []


def test_claim_evidence_accepts_valid_lineage() -> None:
    item = ClaimEvidence(
        claim_id="claim_003",
        claim="Derived conclusion",
        evidence_ids=["source-3"],
        upstream_claim_ids=["claim_001", "claim-002"],
    )

    assert item.claim_id == "claim_003"
    assert item.upstream_claim_ids == ["claim_001", "claim-002"]


@pytest.mark.parametrize(
    "claim_id",
    ["Claim_001", "1claim", "ab", "claim.001", "a" + "0" * 64],
)
def test_claim_evidence_rejects_invalid_claim_id(claim_id: str) -> None:
    with pytest.raises(ValidationError):
        ClaimEvidence(claim_id=claim_id, claim="Conclusion")


@pytest.mark.parametrize(
    "upstream_claim_id",
    ["", "   ", "Claim_001", "1claim", "ab", "claim.001", "a" + "0" * 64],
)
def test_claim_evidence_rejects_invalid_upstream_claim_id(upstream_claim_id: str) -> None:
    with pytest.raises(ValidationError):
        ClaimEvidence(
            claim_id="claim_003",
            claim="Derived conclusion",
            upstream_claim_ids=[upstream_claim_id],
        )


def test_claim_evidence_rejects_duplicate_upstream_claim_ids() -> None:
    with pytest.raises(ValidationError, match="duplicate upstream claim IDs"):
        ClaimEvidence(
            claim_id="claim_003",
            claim="Derived conclusion",
            upstream_claim_ids=["claim_001", "claim_001"],
        )


def test_claim_evidence_rejects_self_reference() -> None:
    with pytest.raises(ValidationError, match="cannot reference itself"):
        ClaimEvidence(
            claim_id="claim_003",
            claim="Derived conclusion",
            upstream_claim_ids=["claim_001", "claim_003"],
        )
