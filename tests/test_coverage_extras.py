"""Additional uploader, changelog, filter, TOC and CLI coverage tests."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.test_uploaders import FakeResponse  # pyrefly: ignore[missing-import]
from wowpack.changelog import _sed_bbcode, convert_manual_changelog_to_wowi, generate_git_changelog
from wowpack.cli import app
from wowpack.filters import localization_filter
from wowpack.packager import Options, Packager
from wowpack.toc import parse_toc_interface
from wowpack.uploaders import upload_curseforge, upload_github, upload_wago, upload_wowinterface
from wowpack.vcsinfo import set_info_git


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


runner = CliRunner()


# -- Uploaders ---------------------------------------------------------------


def test_upload_curseforge_version_fallback(
    packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unmatched CurseForge version falls back to the next lower version."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith('/versions'):
            return FakeResponse(
                200,
                [
                    {'name': '11.2.0', 'id': 51, 'gameVersionTypeID': 517},
                    {'name': '11.1.0', 'id': 42, 'gameVersionTypeID': 517},
                ],
            )
        return FakeResponse(200)

    monkeypatch.setattr('requests.request', fake_request)
    packager.game_type_version = {'retail': '11.1.5'}
    assert upload_curseforge(packager, 'rel', archive, 'v1', 'release', 'https://wow.curseforge.com', 'test')
    assert 'No CurseForge game version match' in capsys.readouterr().err


def test_upload_wowinterface_failure(
    packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed WoWInterface upload reports failure."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith('compatible.json'):
            return FakeResponse(200, [{'id': '11.2.0', 'game': 'Retail'}])
        return FakeResponse(403)

    monkeypatch.setattr('requests.request', fake_request)
    assert not upload_wowinterface(packager, 'rel', archive, 'v1.0.0', 'v1.0.0', '1234', 'release', None)
    assert 'Incorrect api key' in capsys.readouterr().out


def test_upload_wowinterface_changelog_file(
    packager: Packager, archive: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dedicated WoWInterface changelog file is uploaded as the changelog part."""
    wowi_changelog = tmp_path / 'CHANGELOG-WoWI.md'
    wowi_changelog.write_text('WoWI changelog\n', encoding='utf-8')
    captured: dict[str, Any] = {}

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith('compatible.json'):
            return FakeResponse(200, [{'id': '11.2.0', 'game': 'Retail'}])
        captured['files'] = kwargs.get('files')
        return FakeResponse(202)

    monkeypatch.setattr('requests.request', fake_request)
    assert upload_wowinterface(packager, 'rel', archive, 'v1.0.0', 'v1.0.0', '1234', 'release', str(wowi_changelog))
    assert 'changelog' in captured['files']


def test_upload_wago_version_fallback(
    packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unmatched Wago version falls back to the closest available patch."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith('/api/data/game'):
            return FakeResponse(200, {'patches': {'retail': ['11.2.0']}})
        return FakeResponse(200)

    monkeypatch.setattr('requests.request', fake_request)
    packager.game_type_version = {'retail': '11.2.5'}
    assert upload_wago(packager, 'rel', archive, 'v1', '42', 'release')
    assert 'No Wago game version match' in capsys.readouterr().err


def test_upload_wago_fetch_failure(
    packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed patches fetch skips the Wago upload."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(500)

    monkeypatch.setattr('requests.request', fake_request)
    assert not upload_wago(packager, 'rel', archive, 'v1', '42', 'release')
    assert 'Skipping upload to Wago' in capsys.readouterr().out


def test_upload_github_updates_existing_release(
    packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An existing GitHub release is updated and release.json merged."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if method == 'GET' and url.endswith('/releases/tags/v1.0.0'):
            return FakeResponse(200, {'id': 9})
        if method == 'GET' and url.endswith('/assets'):
            return FakeResponse(200, [{'name': 'release.json', 'id': 1, 'url': 'https://api.example/asset/1'}])
        if method == 'GET' and url.endswith('/asset/1'):
            return FakeResponse(200, {'releases': [{'filename': 'old.zip', 'nolib': False}]})
        if method == 'PATCH':
            return FakeResponse(200, {'id': 9})
        if 'uploads.github.com' in url:
            return FakeResponse(201)
        return FakeResponse(200)

    monkeypatch.setattr('requests.request', fake_request)
    assert upload_github(packager, 'rel', archive, '', 'v1.0.0', 'v1.0.0', 'release', 'example/test', 'v1.0.0')
    assert 'Updating GitHub release' in capsys.readouterr().out


def test_upload_github_asset_failure(packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed asset upload reports failure."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if method == 'GET':
            return FakeResponse(404)
        if method == 'POST' and url.endswith('/releases'):
            return FakeResponse(201, {'id': 7})
        return FakeResponse(500, text='asset error')

    monkeypatch.setattr('requests.request', fake_request)
    assert not upload_github(packager, 'rel', archive, '', 'v1.0.0', 'v1.0.0', 'release', 'example/test', 'v1.0.0')


# -- Changelog ----------------------------------------------------------------


def test_sed_bbcode_transformations() -> None:
    """BBCode changelog lines get [*] prefixes and filtered content."""
    assert _sed_bbcode('###Commit') == '[*]Commit'
    assert _sed_bbcode('plain_line') == '    plain_line'
    assert _sed_bbcode('This reverts commit 0123abcd0123abcd0123abcd0123abcd0123abcd.') is None


def test_generate_git_changelog_no_tag_no_previous(tmp_path: Path) -> None:
    """Without tag or previous version the changelog uses the full hash range."""

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(tmp_path), *args], check=True, capture_output=True)

    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / 'file.lua').write_text('x\n', encoding='utf-8')
    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Initial commit')

    info = set_info_git(str(tmp_path))
    changelog, wowi_changelog = generate_git_changelog(
        info,
        project='TestAddon',
        project_github_url='https://github.com/example/test',
        github_token='token',
        tag=None,
        project_version='v1.0.0',
        previous_version=None,
    )
    assert f'commits/{info.project_hash}' in changelog
    assert '- Initial commit' in changelog
    assert wowi_changelog is None  # no tag, no WoWInterface changelog


def test_convert_manual_changelog_without_pandoc(tmp_path: Path) -> None:
    """Without pandoc the manual WoWInterface changelog stays unchanged."""
    source = tmp_path / 'CHANGELOG.md'
    source.write_text('# Heading\n\nSome **bold** text.\n', encoding='utf-8')
    assert convert_manual_changelog_to_wowi(str(source)) is None


# -- Filters ------------------------------------------------------------------


def test_localization_filter_active_full_table() -> None:
    """Active localization replacement inserts the fetched table content."""

    def fetch(query: str) -> str:
        assert 'lang=enUS' in query
        return 'L = L or {}\nL["Hello"] = "Hi"\n'

    text = 'local L = @localization(locale="enUS")@\n'
    result = localization_filter(text, fetch, active=True)
    assert result == 'L["Hello"] = "Hi"\n\n'


def test_localization_filter_active_single_key() -> None:
    """Single key replacement extracts the value for the requested key."""

    def fetch(query: str) -> str:
        return 'L = L or {}\nL["Hello"] = "Hi"\n'

    text = 'local value = @localization(locale="enUS", key="Hello")@\n'
    assert localization_filter(text, fetch, active=True) == 'local value = Hi\n'


def test_localization_filter_inactive() -> None:
    """Inactive localization replacement drops the line for plain code."""
    text = '@localization(locale="enUS")@\n'
    assert localization_filter(text, lambda query: '', active=False) == '\n'


# -- TOC ----------------------------------------------------------------------


def test_parse_toc_interface_non_block(tmp_path: Path) -> None:
    """A deprecated interface version inside a @non-@ block is detected."""
    path = tmp_path / 'Foo.toc'
    path.write_text(
        '## Interface: 110200\n#@non-retail@\n# ## Interface: 11503\n#@end-non-retail@\n',
        encoding='utf-8',
    )
    info = parse_toc_interface(str(path), 'Foo', 'release', 'classic', False)
    assert info.root_interface == '11503'
    assert info.game_type_interface_all['classic'] == '11503'


# -- CLI ----------------------------------------------------------------------


def test_cli_release_filename_template(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The -n option overrides the zip name and upload label templates."""
    monkeypatch.chdir(addon_repo)
    result = runner.invoke(app, ['-d', '-o', '-n', '{package-name}-x{project-version}:{project-version}'])
    assert result.exit_code == 0, result.output
    assert 'Creating archive: TestAddon-xv1.0.0.zip (v1.0.0)' in result.output
    assert (addon_repo / '.release' / 'TestAddon-xv1.0.0.zip').is_file()


def test_cli_release_game_version_list(addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The -g option with explicit versions overrides the TOC interfaces."""
    monkeypatch.chdir(addon_repo)
    result = runner.invoke(app, ['-d', '-o', '-g', '11.2.0'])
    assert result.exit_code == 0, result.output
    assert 'Game version: 11.2.0' in result.output


def test_packager_license_output(tmp_path: Path, addon_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """license-output triggers a license file fetch into the package."""
    license_page = '\n'.join(
        [
            '<html>',
            '<body>',
            '<pre>',
            '',
            'MIT License',
            '',
            'Copyright (c) 2026 Garrett HE',
            '',
            'Permission is hereby granted, free of charge.',
            '',
            '</pre>',
            '</body>',
            '</html>',
        ]
    )

    def fake_get(url: str, timeout: float = 0) -> FakeResponse:
        assert 'wowace.com/project/test/license' in url
        return FakeResponse(200, text=license_page)

    (addon_repo / '.pkgmeta').write_text(
        'package-as: TestAddon\nlicense-output: LICENSE.txt\n',
        encoding='utf-8',
    )

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(addon_repo), *args], check=True, capture_output=True)

    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Add license output')
    git('tag', '-f', 'v1.0.0')
    monkeypatch.chdir(addon_repo)
    monkeypatch.setattr('requests.get', fake_get)
    pkg = Packager(Options(skip_upload=True, overwrite=True))
    pkg.opts.slug = 'test'
    assert str(pkg.run()) == '0'
    license_file = addon_repo / '.release' / 'TestAddon' / 'LICENSE.txt'
    assert license_file.is_file()
    assert 'MIT License' in license_file.read_text(encoding='utf-8')
