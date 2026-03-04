"""Additional tests for token loading, CI checks and pipeline features."""

import os
import subprocess
from pathlib import Path

import pytest

from wowpack.packager import Options, Packager, SkipPackaging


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


def test_load_tokens_from_env_file(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tokens are read from the checkout .env file."""
    for name in (
        'CF_API_TOKEN',
        'CF_API_KEY',
        'GH_API_TOKEN',
        'GITHUB_API_TOKEN',
        'GITHUB_OAUTH',
        'WOWI_API_TOKEN',
        'WAGO_API_TOKEN',
    ):
        monkeypatch.delenv(name, raising=False)
    (addon_repo / '.env').write_text(
        'export cf_token="cf-env"\ngithub_token=gh-env\nwowi_token=wowi-env\nwago_token=wago-env\n',
        encoding='utf-8',
    )
    packager = Packager(Options())
    packager._load_tokens(str(addon_repo))
    assert packager.cf_token == 'cf-env'
    assert packager.github_token == 'gh-env'
    assert packager.wowi_token == 'wowi-env'
    assert packager.wago_token == 'wago-env'


def test_load_tokens_from_environment(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Environment variables are used when no .env file exists."""
    monkeypatch.setenv('CF_API_TOKEN', 'cf-env-var')
    monkeypatch.setenv('GITHUB_OAUTH', 'gh-env-var')
    monkeypatch.setenv('WOWI_API_TOKEN', 'wowi-env-var')
    monkeypatch.setenv('WAGO_API_TOKEN', 'wago-env-var')
    packager = Packager(Options())
    packager._load_tokens(str(addon_repo))
    assert packager.cf_token == 'cf-env-var'
    assert packager.github_token == 'gh-env-var'
    assert packager.wowi_token == 'wowi-env-var'
    assert packager.wago_token == 'wago-env-var'


def test_ci_checks_travis_pull_request(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Travis pull requests are skipped."""
    monkeypatch.setenv('TRAVIS', 'true')
    monkeypatch.setenv('TRAVIS_PULL_REQUEST', '42')
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    packager = Packager(Options())
    with pytest.raises(SkipPackaging, match='Not packaging pull request'):
        packager._ci_checks(str(addon_repo))


def test_ci_checks_travis_branch(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unwanted Travis branches are skipped."""
    monkeypatch.setenv('TRAVIS', 'true')
    monkeypatch.setenv('TRAVIS_PULL_REQUEST', 'false')
    monkeypatch.setenv('TRAVIS_TAG', 'v1.0.0')
    monkeypatch.setenv('TRAVIS_BRANCH', 'feature')
    packager = Packager(Options())
    with pytest.raises(SkipPackaging, match='Not packaging "feature"'):
        packager._ci_checks(str(addon_repo))


def test_ci_checks_github_future_tag(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tagged push on GitHub Actions is skipped."""
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'push')
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/main')
    monkeypatch.delenv('TRAVIS', raising=False)
    packager = Packager(Options())
    with pytest.raises(SkipPackaging, match='future tag'):
        packager._ci_checks(str(addon_repo))


def test_ci_checks_local_run(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain local run passes the CI checks."""
    monkeypatch.delenv('TRAVIS', raising=False)
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    packager = Packager(Options())
    packager._ci_checks(str(addon_repo))


def test_write_github_outputs(addon_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """GitHub outputs are appended to GITHUB_OUTPUT when set."""
    output_file = tmp_path / 'github-output.txt'
    monkeypatch.setenv('GITHUB_OUTPUT', str(output_file))
    Packager._write_github_outputs({'archive_path': 'x.zip'})
    assert output_file.read_text(encoding='utf-8') == 'archive_path=x.zip\n'


def test_write_github_outputs_disabled(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without GITHUB_OUTPUT nothing is written."""
    monkeypatch.delenv('GITHUB_OUTPUT', raising=False)
    Packager._write_github_outputs({'archive_path': 'x.zip'})


def test_packager_split_tocs(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Typed Interface lines are split into flavored TOC files and the base TOC removed."""
    (addon_repo / 'TestAddon.toc').write_text(
        '## Interface-Retail: 110200\n## Interface-Classic: 11500\n## Title: Test Addon\nTestAddon.lua\n',
        encoding='utf-8',
    )

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(addon_repo), *args], check=True, capture_output=True)

    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Multi version TOC')
    git('tag', '-f', 'v1.0.0')
    monkeypatch.chdir(addon_repo)
    options = Options(skip_upload=True, overwrite=True, split=True)
    packager = Packager(options)
    assert str(packager.run()) == '0'
    pkgdir = addon_repo / '.release' / 'TestAddon'
    assert (pkgdir / 'TestAddon_Mainline.toc').is_file()
    assert (pkgdir / 'TestAddon_Vanilla.toc').is_file()
    assert not (pkgdir / 'TestAddon.toc').exists()  # no base interface line
    assert '## Interface: 110200' in (pkgdir / 'TestAddon_Mainline.toc').read_text(encoding='utf-8')
    assert '## Interface: 11500' in (pkgdir / 'TestAddon_Vanilla.toc').read_text(encoding='utf-8')


def test_packager_move_folders(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """move-folders entries relocate directories inside the package."""
    extra = addon_repo / 'Extra'
    extra.mkdir()
    (extra / 'File.txt').write_text('data\n', encoding='utf-8')
    (addon_repo / '.pkgmeta').write_text(
        'package-as: TestAddon\nmove-folders:\n    TestAddon/Extra: TestAddon/moved/Extra\n',
        encoding='utf-8',
    )

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(addon_repo), *args], check=True, capture_output=True)

    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Add move folder')
    git('tag', '-f', 'v1.0.0')
    monkeypatch.chdir(addon_repo)
    options = Options(skip_upload=True, overwrite=True)
    packager = Packager(options)
    assert str(packager.run()) == '0'
    pkgdir = addon_repo / '.release' / 'TestAddon'
    assert (pkgdir / 'moved' / 'Extra' / 'File.txt').is_file()
    assert not (pkgdir / 'Extra').exists()


def test_packager_localization_skipped(
    addon_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without a CurseForge token localization lines are replaced with their prefix."""
    (addon_repo / 'TestAddon.lua').write_text(
        'local L = @localization(locale="enUS", namespace="X")@\n',
        encoding='utf-8',
    )

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(addon_repo), *args], check=True, capture_output=True)

    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Add localization')
    git('tag', '-f', 'v1.0.0')
    monkeypatch.chdir(addon_repo)
    monkeypatch.delenv('CF_API_TOKEN', raising=False)
    monkeypatch.delenv('CF_API_KEY', raising=False)
    for env_file in (addon_repo / '.env', os.path.join(os.getcwd(), '.env')):
        assert not os.path.isfile(env_file)
    options = Options(skip_upload=True, overwrite=True)
    packager = Packager(options)
    assert str(packager.run()) == '0'
    output = capsys.readouterr().out
    assert 'Skipping localization' in output
    lua = (addon_repo / '.release' / 'TestAddon' / 'TestAddon.lua').read_text(encoding='utf-8')
    assert '@localization' not in lua
