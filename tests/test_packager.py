"""End-to-end tests for the packaging pipeline using real Git checkouts."""

import subprocess
import zipfile
from pathlib import Path

import pytest

from wowpack.packager import Options, Packager


@pytest.fixture
def addon_repo(tmp_path: Path) -> Path:
    """Create a git repository containing a minimal World of Warcraft addon."""

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(tmp_path), *args], check=True, capture_output=True)

    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / 'TestAddon.toc').write_text(
        '## Interface: 110200\n## Title: Test Addon\n## Author: Tester\nTestAddon.lua\n',
        encoding='utf-8',
    )
    (tmp_path / 'TestAddon.lua').write_text(
        'local version = @project-version@\n'
        '--@debug@\nprint("debug")\n--@end-debug@\n'
        '--@do-not-package@\nDROP ME\n--@end-do-not-package@\n',
        encoding='utf-8',
    )
    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Initial commit')
    git('tag', 'v1.0.0')
    return tmp_path


def _run_packager(topdir: str) -> tuple[Packager, str]:
    """Run a packaging pass with uploads skipped and return (packager, exit_code)."""
    options = Options(skip_upload=True, overwrite=True, topdir=topdir)
    packager = Packager(options)
    return packager, str(packager.run())


def test_packager_end_to_end(addon_repo: Path) -> None:
    """A full packaging run copies, filters, generates a changelog and creates a zip."""
    _packager, exit_code = _run_packager(str(addon_repo))
    assert exit_code == '0'
    releasedir = addon_repo / '.release'
    pkgdir = releasedir / 'TestAddon'
    assert pkgdir.is_dir()
    changelog = (pkgdir / 'CHANGELOG.md').read_text(encoding='utf-8')
    assert '## v1.0.0' in changelog
    assert '- Initial commit' in changelog
    lua = (pkgdir / 'TestAddon.lua').read_text(encoding='utf-8')
    assert 'local version = v1.0.0' in lua
    assert '--[==[@debug@' in lua
    assert 'DROP ME' not in lua
    archive = releasedir / 'TestAddon-v1.0.0.zip'
    assert archive.is_file()
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        assert 'TestAddon/TestAddon.toc' in names
        assert 'TestAddon/CHANGELOG.md' in names


def test_packager_pkgmeta_ignore(addon_repo: Path) -> None:
    """Paths listed under ``ignore`` in .pkgmeta are left out of the package."""
    (addon_repo / 'AGENTS.md').write_text('Agent guidance.\n', encoding='utf-8')
    (addon_repo / 'justfile').write_text('build:\n    echo built\n', encoding='utf-8')
    (addon_repo / 'docs').mkdir()
    (addon_repo / 'docs' / 'API.md').write_text('# API\n', encoding='utf-8')
    (addon_repo / 'spec').mkdir()
    (addon_repo / 'spec' / 'test_spec.lua').write_text('describe("t", function() end)\n', encoding='utf-8')
    (addon_repo / '.pkgmeta').write_text(
        'package-as: TestAddon\nignore:\n    - spec\n    - docs\n    - AGENTS.md\n    - justfile\n',
        encoding='utf-8',
    )

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(addon_repo), *args], check=True, capture_output=True)

    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Add dev files')
    git('tag', '-f', 'v1.0.0')

    _packager, exit_code = _run_packager(str(addon_repo))
    assert exit_code == '0'
    pkgdir = addon_repo / '.release' / 'TestAddon'
    assert (pkgdir / 'TestAddon.lua').is_file()
    assert not (pkgdir / 'AGENTS.md').exists()
    assert not (pkgdir / 'justfile').exists()
    assert not (pkgdir / 'docs').exists()
    assert not (pkgdir / 'spec').exists()


def test_packager_zipfile_root_dirs(addon_repo: Path) -> None:
    """Zip archives contain the package directory as their single root."""
    _packager, _exit_code = _run_packager(str(addon_repo))
    archive = addon_repo / '.release' / 'TestAddon-v1.0.0.zip'
    with zipfile.ZipFile(archive) as bundle:
        roots = {name.split('/')[0] for name in bundle.namelist()}
        assert roots == {'TestAddon'}


def _make_lib_repo(tmp_path: Path) -> str:
    """Create a small library repository usable as a git external."""
    lib_repo = tmp_path / 'lib'
    lib_repo.mkdir()

    def lib_git(*args: str) -> None:
        subprocess.run(['git', '-C', str(lib_repo), *args], check=True, capture_output=True)

    subprocess.run(['git', 'init', '-q', str(lib_repo)], check=True)
    (lib_repo / 'Lib.toc').write_text('## Interface: 110200\nLib.lua\n', encoding='utf-8')
    (lib_repo / 'Lib.lua').write_text('local lib = true\n', encoding='utf-8')
    lib_git('add', '-A')
    lib_git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Library commit')
    lib_git('tag', 'v0.1.0')
    return str(lib_repo)


def _add_external(addon_repo: Path, lib_url: str) -> None:
    """Reference a library checkout as an external in the addon repository."""
    (addon_repo / '.pkgmeta').write_text(
        f'package-as: TestAddon\nenable-nolib-creation: yes\nexternals:\n    libs/Lib: {lib_url}\n',
        encoding='utf-8',
    )
    (addon_repo / 'TestAddon.toc').write_text(
        '## Interface: 110200\n## Title: Test Addon\nTestAddon.lua\nlibs/Lib/Lib.toc\n',
        encoding='utf-8',
    )

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(addon_repo), *args], check=True, capture_output=True)

    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Add external')
    git('tag', '-f', 'v1.0.0')


def test_packager_nolib_archive_with_external(tmp_path: Path, addon_repo: Path) -> None:
    """A regular build with nolib creation enabled produces both zips."""
    _add_external(addon_repo, _make_lib_repo(tmp_path))
    options = Options(skip_upload=True, overwrite=True, topdir=str(addon_repo))
    packager = Packager(options)
    assert str(packager.run()) == '0'
    releasedir = addon_repo / '.release'
    assert (releasedir / 'TestAddon-v1.0.0.zip').is_file()
    assert (releasedir / 'TestAddon-v1.0.0-nolib.zip').is_file()
    with zipfile.ZipFile(releasedir / 'TestAddon-v1.0.0.zip') as bundle:
        assert 'TestAddon/libs/Lib/Lib.lua' in bundle.namelist()
    with zipfile.ZipFile(releasedir / 'TestAddon-v1.0.0-nolib.zip') as bundle:
        assert 'TestAddon/TestAddon.lua' in bundle.namelist()
        assert not any(name.startswith('TestAddon/libs/') for name in bundle.namelist())


def test_packager_nolib_option_skips_externals(tmp_path: Path, addon_repo: Path) -> None:
    """The nolib option skips external checkouts and only creates the stripped zip."""
    _add_external(addon_repo, _make_lib_repo(tmp_path))
    options = Options(skip_upload=True, overwrite=True, nolib=True, skip_externals=True, topdir=str(addon_repo))
    packager = Packager(options)
    assert str(packager.run()) == '0'
    pkgdir = addon_repo / '.release' / 'TestAddon'
    assert (pkgdir / 'TestAddon.lua').is_file()
    assert not (pkgdir / 'libs').exists()
    assert (addon_repo / '.release' / 'TestAddon-v1.0.0-nolib.zip').is_file()


def test_packager_no_toc(tmp_path: Path) -> None:
    """A checkout without a TOC file aborts with an error."""
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    options = Options(skip_upload=True, overwrite=True, topdir=str(tmp_path))
    packager = Packager(options)
    with pytest.raises(SystemExit, match='Could not find an addon TOC file'):
        packager.run()


def test_packager_releasedir_outside_topdir(addon_repo: Path) -> None:
    """An absolute releasedir outside the checkout is accepted."""
    options = Options(
        skip_upload=True, overwrite=True, releasedir=str(addon_repo / 'elsewhere'), topdir=str(addon_repo)
    )
    packager = Packager(options)
    assert str(packager.run()) == '0'
    assert (addon_repo / 'elsewhere' / 'TestAddon' / 'TestAddon.toc').is_file()
