"""Shared pytest fixtures for the wowpack test suite."""

from pathlib import Path

import pytest

from wowpack.packager import Options, Packager

CI_ENV_VARS = (
    'GITHUB_ACTIONS',
    'GITHUB_EVENT_NAME',
    'GITHUB_REF',
    'TRAVIS',
    'TRAVIS_BRANCH',
    'TRAVIS_PULL_REQUEST',
    'TRAVIS_TAG',
)


@pytest.fixture(autouse=True)
def isolate_ci_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove CI detection variables that leak in when the suite runs inside CI.

    ``GITHUB_ACTIONS`` and friends make the packager skip packaging on tagged
    checkouts and force typer's terminal-styled help output, so they must not
    be visible to tests that do not set them explicitly.
    """
    for name in CI_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def packager(tmp_path: Path) -> Packager:
    """A packager configured with tokens, game versions and a changelog file."""
    changelog = tmp_path / 'CHANGELOG.md'
    changelog.write_text('Changelog body\n', encoding='utf-8')
    packager = Packager(Options())
    packager.cf_token = 'cf-token'
    packager.wowi_token = 'wowi-token'
    packager.wago_token = 'wago-token'
    packager.github_token = 'gh-token'
    packager.project = 'TestAddon'
    packager.changelog_markup = 'markdown'
    packager.changelog_path = str(changelog)
    packager.game_type_version = {'retail': '11.2.0'}
    packager.game_type_interface = {'retail': '110200'}
    return packager


@pytest.fixture
def archive(tmp_path: Path) -> str:
    """A real archive file for multipart uploads."""
    path = tmp_path / 'TestAddon.zip'
    path.write_bytes(b'PK\x03\x04')
    return str(path)
