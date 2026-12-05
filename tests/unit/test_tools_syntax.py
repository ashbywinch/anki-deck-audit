# lucidlint: ignore-file fakefs the subject is the checked-in tools/ scripts —
# faking the filesystem would hide the very files being parsed.
"""The tooling scripts must parse on the interpreter CI actually runs them with.

`tools/check_review_posted.py` is executed by the verify job as `python3 -I`
— the runner's system Python, not the pinned `.venv`. The package may use
3.14 syntax (`except A, B:` is legal from 3.14 via PEP 758); a tool that
does cannot be caught by running the gate locally, because nothing imports
`tools/`, and it only dies in CI on the runner's older interpreter.

`ast.parse(feature_version=...)` pins the floor the runner provides.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER_FLOOR = (3, 12)  # ubuntu-latest's system python3 (moves to 3.13 over time)


def test_the_tooling_scripts_parse_on_the_ci_runner() -> None:
    for path in sorted((ROOT / "tools").glob("*.py")):
        ast.parse(
            path.read_text(encoding="utf-8"),
            filename=str(path),
            feature_version=RUNNER_FLOOR,
        )


def test_the_tools_import_without_running_their_entry_point() -> None:
    """A `__main__` block indented into the class runs at import and dies with a
    NameError — the defect that broke check_review_posted.py after a refactor, and
    with it every pull request's verify job."""
    for module, expected in (
        ("tools.action_pins", "ActionPins"),
        ("tools.check_review_posted", "CheckReviewPosted"),
    ):
        assert isinstance(vars(importlib.import_module(module))[expected], type)
