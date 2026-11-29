from evaluation.e2e import run_e2e_contract_tasks


def test_offline_e2e_runner_records_ten_user_tasks_without_external_calls(tmp_path) -> None:
    report = run_e2e_contract_tasks(tmp_path)

    assert report.total_tasks == 10
    assert report.passed_tasks == 10
    assert report.provider_calls == 0
    assert report.llm_calls == 0
