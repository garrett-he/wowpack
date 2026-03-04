"""Tests for the wowpack command line interface."""

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wowpack.cli import app

runner = CliRunner()


@pytest.fixture
def addon_repo(tmp_path: Path) -> Path:
    """Create a git repository containing a minimal World of Warcraft addon."""

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(tmp_path), *args], check=True, capture_output=True)

    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / 'TestAddon.toc').write_text(
        '## Interface: 110200\n## Title: Test Addon\nTestAddon.lua\n',
        encoding='utf-8',
    )
    (tmp_path / 'TestAddon.lua').write_text('local version = @project-version@\n', encoding='utf-8')
    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Initial commit')
    git('tag', 'v1.0.0')
    return tmp_path


def test_cli_help() -> None:
    """The CLI help lists the packaged release options."""
    result = runner.invoke(app, ['--help'])
    assert result.exit_code == 0
    assert '--skip-upload' in result.output


def test_cli_short_help() -> None:
    """The short -h flag also shows the help."""
    result = runner.invoke(app, ['-h'])
    assert result.exit_code == 0


def test_cli_invalid_game_version() -> None:
    """An invalid -g value aborts with exit code 1."""
    result = runner.invoke(app, ['-g', 'not-a-version'])
    assert result.exit_code == 1
    assert 'Invalid argument' in result.output


def test_cli_release_end_to_end(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The release command packages the checkout end to end."""
    monkeypatch.chdir(addon_repo)
    result = runner.invoke(app, ['-d', '-o'])
    assert result.exit_code == 0, result.output
    assert 'Packaging complete.' in result.output
    assert (addon_repo / '.release' / 'TestAddon-v1.0.0.zip').is_file()


def test_cli_release_nolib(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The -s flag creates a nolib package and skips externals."""
    monkeypatch.chdir(addon_repo)
    result = runner.invoke(app, ['-d', '-o', '-s'])
    assert result.exit_code == 0, result.output
    assert (addon_repo / '.release' / 'TestAddon-v1.0.0-nolib.zip').is_file()


def test_cli_release_game_type(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The -g mainline alias sets the game type and overrides the interface."""
    monkeypatch.chdir(addon_repo)
    result = runner.invoke(app, ['-d', '-o', '-g', 'mainline'])
    assert result.exit_code == 0, result.output
    assert 'Build type: retail' in result.output
