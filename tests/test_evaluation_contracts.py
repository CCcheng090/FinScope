from evaluation.contracts import GOLDEN_SET_VERSION, load_golden_set


def test_golden_set_has_frozen_version_and_exact_label_distribution() -> None:
    cases = load_golden_set()

    assert GOLDEN_SET_VERSION == "finscope-day8-golden-v1"
    assert len(cases) == 18
    assert {case.case_id for case in cases} == {
        "GS-N-01", "GS-N-02", "GS-N-03", "GS-N-04", "GS-N-05", "GS-N-06",
        "GS-D-01", "GS-D-02", "GS-D-03", "GS-D-04",
        "GS-R-01", "GS-R-02", "GS-R-03",
        "GS-L-01", "GS-L-02", "GS-L-03", "GS-S-01", "GS-S-02",
    }
    assert {label: sum(case.label == label for case in cases) for label in {
        "normal", "data_boundary", "risk", "llm_contract", "security",
    }} == {"normal": 6, "data_boundary": 4, "risk": 3, "llm_contract": 3, "security": 2}


def test_golden_cases_cannot_reference_real_provider_or_secret_fields() -> None:
    for case in load_golden_set():
        serialized = case.model_dump_json().lower()
        assert all(source.source_type == "demo" for source in case.sources)
        assert "api_key" not in serialized
        assert "http://" not in serialized
        assert "https://" not in serialized
