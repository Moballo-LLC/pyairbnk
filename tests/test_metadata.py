"""Project metadata tests."""

from __future__ import annotations

import tomllib
from pathlib import Path
from re import escape

import pytest
import yaml

import pytest

from pyairbnk import (
    MODEL_PROFILE_BY_KEY,
    MODEL_PROFILES,
    SUPPORTED_MODELS,
    AirbnkCloudSession,
    BootstrapData,
    __version__,
)
from scripts.release_changelog import release_notes

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_runtime_version_matches_project_metadata() -> None:
    """The package metadata and runtime version should stay in sync."""

    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text())
    version = pyproject["project"]["version"]

    assert __version__ == version


def test_changelog_has_release_notes() -> None:
    """The current version should pass the same check as a release build."""
    release_notes((PROJECT_ROOT / "CHANGELOG.md").read_text(), __version__)


def test_release_notes_reject_longer_version_heading() -> None:
    with pytest.raises(ValueError, match=r"missing a ## 1\.2\.1 section"):
        release_notes("## 1.2.10\n\n- A different release\n", "1.2.1")


def test_release_notes_reject_whitespace_only_body() -> None:
    with pytest.raises(ValueError, match=r"section ## 1\.2\.1 is empty"):
        release_notes("## 1.2.1\n \t\n\n## 1.2.0\n\n- Older notes\n", "1.2.1")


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


def _contents_permission(permissions: dict[str, str] | str) -> str:
    if isinstance(permissions, str):
        return {"read-all": "read", "write-all": "write"}[permissions]
    return permissions.get("contents", "none")


def _assert_release_contents_permissions(text: str) -> None:
    # Keep job IDs such as `on` and `yes` from collapsing into a boolean key.
    workflow = yaml.load(text, Loader=yaml.BaseLoader)
    default_permissions = workflow["permissions"]
    contents_by_job = {
        name: _contents_permission(job.get("permissions", default_permissions))
        for name, job in workflow["jobs"].items()
    }
    writers = {name for name, access in contents_by_job.items() if access == "write"}

    assert writers == {"github-release"}, (
        f"Unexpected contents writers: {sorted(writers)}"
    )
    assert _contents_permission(default_permissions) == "read"
    assert contents_by_job["build"] == "read"


def test_release_workflow_grants_write_only_to_the_release_job() -> None:
    """Build tools run with a read token; only the GitHub release job can write."""

    text = (PROJECT_ROOT / ".github/workflows/release.yml").read_text()
    _assert_release_contents_permissions(text)


@pytest.mark.parametrize(
    ("default_permissions", "extra_job", "writer"),
    [
        ("{contents: read}", "announce: {permissions: {contents: write}}", "announce"),
        ("read-all", "publish-pypi: {permissions: write-all}", "publish-pypi"),
        ("write-all", "announce: {}", "announce"),
        ("read-all", "on: {permissions: write-all}\n  yes: {}", "on"),
    ],
)
def test_release_workflow_rejects_unexpected_contents_writers(
    default_permissions: str, extra_job: str, writer: str
) -> None:
    text = f"""\
permissions: {default_permissions}
jobs:
  build: {{permissions: read-all}}
  github-release: {{permissions: {{contents: write}}}}
  report: {{permissions: {{}}}}
  {extra_job}
"""
    writers = sorted(["github-release", writer])
    message = escape(f"Unexpected contents writers: {writers}")
    with pytest.raises(AssertionError, match=message):
        _assert_release_contents_permissions(text)
