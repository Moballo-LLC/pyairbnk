"""Project metadata tests."""

from __future__ import annotations

import tomllib
from pathlib import Path
from re import escape

import pytest
import yaml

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


class _WorkflowLoader(yaml.BaseLoader):
    """Preserve string job IDs and reject ambiguous duplicate keys."""

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise ValueError("Duplicate workflow key")
        return mapping


def _contents_permission(permissions: dict[str, str] | str) -> str:
    if isinstance(permissions, str):
        return {"read-all": "read", "write-all": "write"}[permissions]
    return permissions.get("contents", "none")


def _assert_release_contents_permissions(text: str) -> None:
    workflow = yaml.load(text, Loader=_WorkflowLoader)
    default_permissions = workflow["permissions"]
    effective = {
        name: job.get("permissions", default_permissions)
        for name, job in workflow["jobs"].items()
    }
    contents_by_job = {
        name: _contents_permission(permissions)
        for name, permissions in effective.items()
    }
    writers = {name for name, access in contents_by_job.items() if access == "write"}

    assert writers == {"github-release"}, (
        f"Unexpected contents writers: {sorted(writers)}"
    )
    assert _contents_permission(default_permissions) == "read"
    assert contents_by_job.get("build") == "read"
    assert contents_by_job.get("publish-pypi") == "none"
    assert effective["publish-pypi"] == {"id-token": "write"}
    assert effective["github-release"] == {"contents": "write"}

    # Only the two publishing jobs may request a write scope.
    for name, permissions in [("default", default_permissions), *effective.items()]:
        if name not in {"github-release", "publish-pypi"} and isinstance(
            permissions, dict
        ):
            assert set(permissions.values()) <= {"read", "none"}, name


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


_VALID_RELEASE = """\
permissions: read-all
jobs:
  build: {permissions: {contents: read}}
  github-release: {permissions: {contents: write}}
  publish-pypi: {permissions: {id-token: write}}
  report: {permissions: {}}
  yes: {}
  on: {}
"""


def test_release_accepts_scoped_overrides_and_inherited_read() -> None:
    _assert_release_contents_permissions(_VALID_RELEASE)


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("read-all", "{contents: read, packages: write}"),
        ("contents: read", "contents: read, id-token: write"),
        ("contents: read", "contents: none"),
        ("{contents: write}", "write-all"),
        ("publish-pypi:", "renamed:"),
        ("id-token: write", "id-token: none"),
        ("id-token: write", "id-token: write, contents: read"),
        ("report: {permissions: {}}", "report: {permissions: {actions: write}}"),
        ("read-all", "{}"),
    ],
)
def test_release_rejects_permission_regressions(
    original: str, replacement: str
) -> None:
    assert _VALID_RELEASE.count(original) == 1
    with pytest.raises(AssertionError):
        _assert_release_contents_permissions(
            _VALID_RELEASE.replace(original, replacement)
        )


def test_release_rejects_duplicate_permissions() -> None:
    ambiguous = _VALID_RELEASE.replace(
        "contents: read", "contents: write, contents: read"
    )
    with pytest.raises(ValueError, match="Duplicate workflow key"):
        _assert_release_contents_permissions(ambiguous)
