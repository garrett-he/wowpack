"""Shared pytest fixtures for the wowpack test suite."""

from pathlib import Path

import pytest

from wowpack.packager import Options, Packager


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
