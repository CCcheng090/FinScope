"""Command-line entrypoint for FinScope's offline Day 8 evaluation."""

from __future__ import annotations

import argparse
from pathlib import Path

from .reporting import write_reports
from .runner import run_golden_set


VALID_LABELS = {"normal", "data_boundary", "risk", "llm_contract", "security"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FinScope Day 8 离线正式评估")
    parser.add_argument("--labels", default="", help="逗号分隔：normal,data_boundary,risk,llm_contract,security")
    parser.add_argument("--output-dir", type=Path, default=Path("evaluation/reports"))
    args = parser.parse_args(argv)
    labels = {item.strip() for item in args.labels.split(",") if item.strip()} or None
    if labels is not None and not labels <= VALID_LABELS:
        parser.error("--labels 含有未定义标签")
    report = run_golden_set(labels=labels)
    write_reports(report, output_dir=args.output_dir)
    return 0 if report.failed_cases == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
