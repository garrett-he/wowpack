"""Tests for external repository checkout handling."""

import io
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest

from wowpack.externals import (
    ExternalError,
    checkout_external,
    normalize_external_url,
    run_externals,
)
from wowpack.pkgmeta import External


@pytest.mark.parametrize(
    ('url', 'expected_url', 'expected_type', 'expected_slug', 'expected_path'),
    [
        (
            'https://git.curseforge.com/wow/libdothings-1-0/mainline.git',
            'https://repos.curseforge.com/wow/libdothings-1-0',
            'git',
            'libdothings-1-0',
            '',
        ),
        (
            'https://svn.wowace.com/wow/ace3/mainline/trunk',
            'https://repos.wowace.com/wow/ace3/trunk',
            'svn',
            'ace3',
            '',
        ),
        (
            'https://hg.curseforge.com/wow/lib/mainline',
            'https://repos.curseforge.com/wow/lib',
            'hg',
            'lib',
            '',
        ),
        ('svn://example.com/repo/trunk', 'svn://example.com/repo/trunk', 'svn', '', ''),
        ('https://example.com/lib.zip', 'https://example.com/lib.zip', 'zip', '', ''),
        ('https://example.com/lib.zip?dl=1', 'https://example.com/lib.zip?dl=1', 'zip', '', ''),
        ('https://example.com/repo.git', 'https://example.com/repo.git', 'git', '', ''),
        (
            'https://repos.curseforge.com/wow/libdothings-1-0/trunk/LibSub',
            'https://repos.curseforge.com/wow/libdothings-1-0/trunk/LibSub',
            'svn',
            'libdothings-1-0',
            '',
        ),
        (
            'https://repos.curseforge.com/wow/libdothings-1-0/tags/v1.0/LibSub',
            'https://repos.curseforge.com/wow/libdothings-1-0/trunk/LibSub',
            'svn',
            'libdothings-1-0',
            '',
        ),
        (
            'https://repos.curseforge.com/wow/libdothings-1-0/LibDoThings-1.0',
            'https://repos.curseforge.com/wow/libdothings-1-0',
            'git',
            'libdothings-1-0',
            'LibDoThings-1.0',
        ),
        (
            'https://github.com/nebularg/LibDoThings-1.0.git/LibDoThings-1.0',
            'https://github.com/nebularg/LibDoThings-1.0.git',
            'git',
            '',
            'LibDoThings-1.0',
        ),
    ],
)
def test_normalize_external_url(
    url: str, expected_url: str, expected_type: str, expected_slug: str, expected_path: str
) -> None:
    """External URLs are normalized to a type, slug and sub path."""
    assert normalize_external_url(url) == (expected_url, expected_type, expected_slug, expected_path)


def _make_lib_repo(tmp_path: Path, tag: str = 'v0.1.0') -> str:
    """Create a small library repository usable as a git external."""
    lib_repo = tmp_path / 'lib'
    lib_repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(lib_repo), *args], check=True, capture_output=True)

    subprocess.run(['git', 'init', '-q', str(lib_repo)], check=True)
    (lib_repo / 'Lib.lua').write_text('local lib = true\n', encoding='utf-8')
    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Library commit')
    git('tag', tag)
    return str(lib_repo)


def test_checkout_external_git(tmp_path: Path) -> None:
    """A git external is cloned and its files copied into the package directory."""
    pkgdir = tmp_path / 'pkg' / 'TestAddon'
    pkgdir.mkdir(parents=True)
    relations: dict[str, str] = {}
    external = External(dir='libs/Lib', url=_make_lib_repo(tmp_path), tag='v0.1.0', checkout_type='tag')
    lines, nolib_exclude = checkout_external(external, str(pkgdir), 'TestAddon', relations)
    assert (pkgdir / 'libs' / 'Lib' / 'Lib.lua').is_file()
    assert nolib_exclude.replace('\\', '/').endswith('/TestAddon/libs/Lib/*')
    assert any('Fetching' in line for line in lines)
    assert relations == {}


def test_checkout_external_git_commit(tmp_path: Path) -> None:
    """A commit checkout type clones the full history and checks out the revision."""
    pkgdir = tmp_path / 'pkg' / 'TestAddon'
    pkgdir.mkdir(parents=True)
    url = _make_lib_repo(tmp_path)
    head = subprocess.run(
        ['git', '-C', url, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True
    ).stdout.strip()
    external = External(dir='libs/Lib', url=url, tag=head, checkout_type='commit')
    lines, _exclude = checkout_external(external, str(pkgdir), 'TestAddon', {})
    assert (pkgdir / 'libs' / 'Lib' / 'Lib.lua').is_file()
    assert any('Fetching commit' in line for line in lines)


def test_checkout_external_zip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A zip external is downloaded, extracted and copied unchanged."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as bundle:
        bundle.writestr('Lib-1.0/Lib.lua', 'local lib = true\n')
        bundle.writestr('Lib-1.0/Lib.toc', '## Interface: 110200\nLib.lua\n')

    class FakeUrlopen:
        def __enter__(self) -> 'FakeUrlopen':
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return buffer.getvalue()

    def fake_urlopen(request: Any, timeout: float = 0) -> FakeUrlopen:
        return FakeUrlopen()

    monkeypatch.setattr('urllib.request.urlopen', fake_urlopen)
    pkgdir = tmp_path / 'pkg' / 'TestAddon'
    pkgdir.mkdir(parents=True)
    external = External(dir='libs/Lib', url='https://example.com/Lib-1.0.zip')
    _lines, nolib_exclude = checkout_external(external, str(pkgdir), 'TestAddon', {})
    assert (pkgdir / 'libs' / 'Lib' / 'Lib.lua').is_file()
    assert (pkgdir / 'libs' / 'Lib' / 'Lib.toc').is_file()
    assert nolib_exclude.replace('\\', '/').endswith('/libs/Lib/*')


def test_checkout_external_unknown_type(tmp_path: Path) -> None:
    """An unknown external type raises an ExternalError."""
    pkgdir = tmp_path / 'pkg' / 'TestAddon'
    pkgdir.mkdir(parents=True)
    external = External(dir='libs/Bad', url='https://example.com/x', type='weird')
    with pytest.raises(ExternalError, match='Unknown external'):
        checkout_external(external, str(pkgdir), 'TestAddon', {})


def test_checkout_external_git_missing_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A git external without a git binary raises an ExternalError."""
    pkgdir = tmp_path / 'pkg' / 'TestAddon'
    pkgdir.mkdir(parents=True)

    def fake_which(_name: str) -> None:
        return None

    monkeypatch.setattr('shutil.which', fake_which)
    external = External(dir='libs/Lib', url='https://example.com/repo.git')
    with pytest.raises(ExternalError, match='git is not available'):
        checkout_external(external, str(pkgdir), 'TestAddon', {})


def test_run_externals_success(tmp_path: Path) -> None:
    """All externals check out and report success through the callback."""
    pkgdir = tmp_path / 'pkg' / 'TestAddon'
    pkgdir.mkdir(parents=True)
    externals = [External(dir='libs/Lib', url=_make_lib_repo(tmp_path))]
    results: list[tuple[str, list[str], bool]] = []
    assert run_externals(externals, str(pkgdir), 'TestAddon', {}, [], lambda d, loc, ok: results.append((d, loc, ok)))
    assert results[0][0] == 'libs/Lib'
    assert results[0][2] is True


def test_run_externals_failure(tmp_path: Path) -> None:
    """A failing external reports failure and the run returns False."""
    pkgdir = tmp_path / 'pkg' / 'TestAddon'
    pkgdir.mkdir(parents=True)
    externals = [External(dir='libs/Bad', url='https://example.invalid/repo.git')]
    results: list[tuple[str, list[str], bool]] = []
    assert not run_externals(
        externals, str(pkgdir), 'TestAddon', {}, [], lambda d, loc, ok: results.append((d, loc, ok))
    )
    assert results[0][2] is False


def test_run_externals_empty() -> None:
    """Without externals the run succeeds immediately."""
    assert run_externals([], 'nowhere', 'TestAddon', {}, [], lambda d, loc, ok: None) is True
