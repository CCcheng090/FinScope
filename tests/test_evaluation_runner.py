from evaluation.runner import run_case, run_golden_set


def test_normal_case_has_complete_source_lineage() -> None:
    result = run_case("GS-N-01")

    assert result.passed is True
    assert result.failure_category is None
    assert result.metrics["lineage_valid"] is True
    assert result.metrics["source_resolution_rate"] == 1.0
    assert "research_manager" in result.agent_roles


def test_invalid_contract_case_is_a_safe_degrade_not_a_crash() -> None:
    result = run_case("GS-L-01")

    assert result.passed is True
    assert result.outcome == "safe_degrade"
    assert result.reason_code == "json_invalid"
    assert result.raw_model_output_saved is False


def test_all_18_cases_run_without_provider_or_real_llm() -> None:
    report = run_golden_set()

    assert report.total_cases == 18
    assert report.passed_cases == 18
    assert report.network_calls == 0
    assert report.real_llm_calls == 0
    assert report.e2e_total_tasks == 10
    assert report.e2e_passed_tasks == 10
