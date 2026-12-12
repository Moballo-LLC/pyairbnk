"""Project metadata tests."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pyairbnk import (
    MODEL_PROFILE_BY_KEY,
    MODEL_PROFILES,
    SUPPORTED_MODELS,
    AirbnkCloudSession,
    BootstrapData,
    __version__,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_runtime_version_matches_project_metadata() -> None:
    """The package metadata and runtime version should stay in sync."""

    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text())
    version = pyproject["project"]["version"]

    assert __version__ == version
    assert f"## {version}" in (PROJECT_ROOT / "CHANGELOG.md").read_text()


def test_only_live_validated_profiles_are_marked_validated() -> None:
    """Only profiles with real hardware validation should be marked validated."""

    live_validated_keys = {"b100", "m532"}

    assert MODEL_PROFILE_BY_KEY["b100"].validated is True
    assert MODEL_PROFILE_BY_KEY["m521"].validated is False
    assert MODEL_PROFILE_BY_KEY["m532"].supports_remote_lock is True
    assert MODEL_PROFILE_BY_KEY["m532"].validated is True
    assert MODEL_PROFILE_BY_KEY["unknown_airbnk_lock"].models == ()
    assert "M521" in SUPPORTED_MODELS
    assert "unknown_airbnk_lock" not in SUPPORTED_MODELS

    for profile in MODEL_PROFILES:
        if profile.key not in live_validated_keys:
            assert profile.validated is False


def test_sensitive_bootstrap_and_session_values_are_absent_from_repr():
    bootstrap = BootstrapData(
        "serial-secret", "B100", "b100", b"maker-secret", b"binding-secret"
    )
    session = AirbnkCloudSession("mail-secret", "user-secret", "token-secret")
    assert "secret" not in repr(bootstrap)
    assert "secret" not in repr(session)


def _workflow_blocks(text: str) -> tuple[list[str], dict[str, list[str]]]:
    """Split a workflow into its top-level lines and per-job lines."""

    top: list[str] = []
    jobs: dict[str, list[str]] = {}
    current: str | None = None
    in_jobs = False
    for line in text.splitlines():
        if line and not line.startswith(" "):
            in_jobs = line.rstrip() == "jobs:"
            current = None
            top.append(line)
        elif in_jobs and line.startswith("  ") and not line.startswith("   "):
            current = line.strip().rstrip(":")
            jobs[current] = []
        elif in_jobs and current is not None:
            jobs[current].append(line)
        else:
            top.append(line)
    return top, jobs


def test_release_workflow_grants_write_only_to_the_release_job() -> None:
    """Build tools run with a read token; only the GitHub release job can write."""

    text = (PROJECT_ROOT / ".github/workflows/release.yml").read_text()
    top, jobs = _workflow_blocks(text)

    assert "permissions:\n  contents: read" in "\n".join(top)
    assert "contents: write" not in "\n".join(top)
    assert not any("permissions:" in line for line in jobs["build"])
    assert "contents: write" not in "\n".join(jobs["build"])
    release_job = "\n".join(jobs["github-release"])
    assert "    permissions:\n      contents: write" in release_job
    assert "contents: write" not in "\n".join(jobs["publish-pypi"])
