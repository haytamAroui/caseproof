"""Keep critical disposable CI gates active on protected main pushes.

GitHub displays check counts per event: a passing pull request is not proof
that the squash/merge commit on main ran the same safeguards.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

MAIN_PUSH_GATES = (
    "page-worker-postgres-hosted-mcp.yml",
    "page-worker-resume.yml",
    "representation-fidelity.yml",
    "phase3-ocr-geometry-ci.yml",
    "retention-disposable.yml",
    "dossier-ci.yml",
)

PATH_FILTERED_GATES = (
    "page-worker-postgres-hosted-mcp.yml",
    "page-worker-resume.yml",
)


def _event_section(workflow: str, event: str) -> str:
    lines = (WORKFLOWS / workflow).read_text(encoding="utf-8").splitlines()
    assert "on:" in lines, f"{workflow}: expected YAML on: triggers"
    trigger_line = f"  {event}:"
    assert trigger_line in lines, f"{workflow}: missing {event} trigger"
    start = lines.index(trigger_line) + 1
    section = []
    for line in lines[start:]:
        if line and not line.startswith(("    ", "      ")) and not line.lstrip().startswith("#"):
            break
        section.append(line)
    return "\n".join(section)


@pytest.mark.parametrize("workflow", MAIN_PUSH_GATES)
def test_critical_disposable_gates_run_on_main(workflow: str) -> None:
    push = _event_section(workflow, "push")
    assert re.search(r"(?m)^    branches: \[[^\]\n]*\bmain\b", push), (
        f"{workflow}: critical gate must run after merge on main"
    )


@pytest.mark.parametrize("workflow", PATH_FILTERED_GATES)
def test_heavy_gates_keep_pr_and_main_paths_identical(workflow: str) -> None:
    def paths(event: str) -> list[str]:
        section = _event_section(workflow, event)
        return re.findall(r"(?m)^      - ['\"]?([^'\"]+?)['\"]?$", section)

    main_paths = paths("push")
    assert main_paths, f"{workflow}: no main paths selected"
    assert main_paths == paths("pull_request"), (
        f"{workflow}: push and pull_request path filters drifted"
    )
    assert "uv.lock" in main_paths
    assert "pyproject.toml" in main_paths
    assert f".github/workflows/{workflow}" in main_paths


def test_required_checks_do_not_use_path_filters() -> None:
    workflow = "kernel-boundary.yml"
    for event in ("pull_request", "push"):
        assert "paths" not in _event_section(workflow, event)
    source = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    assert "  architecture:" in source
    assert "Disposable PostgreSQL concurrency and audit regression" in source


def test_smart_ci_ignores_only_reviewed_low_impact_paths() -> None:
    # Existing positive allowlists have their own contracts. Keep broad gates
    # conservative for dependencies, SQL, shared Python, CI and unclassified paths.
    docs = {"docs/**/*.md", "README.md"}
    reviewed = docs | {"frontend/src/**", "frontend/tests/**", "frontend/src/**/*.css"}
    optional = set()
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        if "  pull_request:\n" not in text:
            continue
        for event in ("pull_request", "push"):
            if f"  {event}:\n" not in text:
                continue
            section = _event_section(path.name, event)
            if "paths-ignore:" not in section:
                continue
            ignored = set(re.findall(r"(?m)^      - '([^']+)'$", section))
            assert docs <= ignored <= reviewed, path.name
            assert len(ignored) == section.count("      - "), path.name
            if event == "pull_request":
                optional.add(path.name)
    assert {"frontend-foundation.yml", "representation-fidelity.yml", "dossier-ci.yml"} <= optional
    assert "frontend/src/" not in _event_section("frontend-foundation.yml", "pull_request")


def test_pr_cancellation_keeps_non_pr_runs_independent() -> None:
    for name in ("kernel-boundary.yml", "frontend-foundation.yml", "dossier-ci.yml"):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "github.event.pull_request.number || github.run_id" in text
        assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in text
        assert "cache-dependency-glob: uv.lock" in text
