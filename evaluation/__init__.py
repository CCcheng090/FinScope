"""Offline, reproducible Day 8 evaluation harness for FinScope."""

from pathlib import Path
import sys

# The application uses a ``src/`` layout while the standalone evaluation
# harness intentionally lives at the project root for its frozen artifacts.
# Make `python -m evaluation.run_evaluation` usable without a shell-specific
# PYTHONPATH setting; no provider, settings or LLM client is imported here.
_SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from .contracts import GOLDEN_SET_VERSION

__all__ = ["GOLDEN_SET_VERSION"]
