"""Runtime dependency bounds exclude releases the code can't import.

`uv tool install` and `uvx` ignore uv.lock and resolve the newest versions the
bounds in pyproject.toml allow, so a bound that is too loose only shows in an
install from git, not in development or CI.
"""

from pathlib import Path

import pytest
from packaging.requirements import Requirement

tomllib = pytest.importorskip("tomllib")

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def runtime_requirements() -> dict[str, Requirement]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    requirements = (Requirement(r) for r in data["project"]["dependencies"])
    return {r.name: r for r in requirements}


def test_strands_agents_includes_vended_file_tools():
    # strands.vended_tools.read and write first shipped in 1.63.0.
    specifier = runtime_requirements()["strands-agents"].specifier
    assert specifier.contains("1.63.0")
    assert not specifier.contains("1.62.0")


def test_strands_agents_tools_is_not_a_runtime_dependency():
    # The file tools no longer import strands_tools.
    assert "strands-agents-tools" not in runtime_requirements()
