"""Tests for .pkgmeta parsing and VCS pattern building."""

from pathlib import Path

from wowpack.pkgmeta import build_vcs_patterns, parse_pkgmeta


def _write_pkgmeta(tmp_path: Path, content: str) -> str:
    """Write a .pkgmeta file and return its path."""
    path = tmp_path / '.pkgmeta'
    path.write_text(content, encoding='utf-8')
    return str(path)


def test_parse_pkgmeta_basics(tmp_path: Path) -> None:
    """Scalar and nested pkgmeta keys parse into the PkgMeta dataclass."""
    path = _write_pkgmeta(
        tmp_path,
        """package-as: MyAddon
changelog-title: My Addon Title
license-output: LICENSE.txt
enable-nolib-creation: yes
manual-changelog:
    filename: CHANGELOG.md
    markup-type: markdown
required-dependencies:
    - LibStub
embedded-libraries:
    - LibEmbargo-1.0
move-folders:
    MyAddon/Lib: MyAddon/libs/Lib
    MyAddon/Top: TopLib
""",
    )
    meta = parse_pkgmeta(path)
    assert meta.package == 'MyAddon'
    assert meta.project == 'My Addon Title'
    assert meta.license == 'LICENSE.txt'
    assert meta.enable_nolib_creation
    assert meta.changelog == 'CHANGELOG.md'
    assert meta.manual_changelog
    assert meta.changelog_markup == 'markdown'
    assert meta.relations == {'libstub': 'requiredDependency', 'libembargo-1.0': 'embeddedLibrary'}
    assert meta.move_folders == {'MyAddon/Lib': 'MyAddon/libs/Lib', 'MyAddon/Top': 'TopLib'}
    # Destinations without a slash move to the package root.
    assert meta.root_move_folders == {'Top': 'TopLib'}


def test_parse_pkgmeta_externals(tmp_path: Path) -> None:
    """Externals parse into External dataclasses keyed by directory."""
    path = _write_pkgmeta(
        tmp_path,
        """package-as: MyAddon
externals:
    libs/Ace3:
        url: https://www.wowace.com/projects/ace3
        tag: latest
        curse-slug: ace3
    libs/Simple: https://example.com/repo.git
""",
    )
    meta = parse_pkgmeta(path)
    assert set(meta.externals) == {'libs/Ace3', 'libs/Simple'}
    ace = meta.externals['libs/Ace3']
    assert ace.url == 'https://www.wowace.com/projects/ace3'
    assert ace.tag == 'latest'
    assert ace.checkout_type == 'tag'
    assert ace.slug == 'ace3'
    assert meta.externals['libs/Simple'].url == 'https://example.com/repo.git'


def test_parse_pkgmeta_leading_tab(tmp_path: Path) -> None:
    """A leading tab raises a SystemExit like the shell packager."""
    path = _write_pkgmeta(tmp_path, 'package-as: X\nignore:\n\t- some\n')
    try:
        parse_pkgmeta(path)
    except SystemExit as error:
        assert 'leading tab' in str(error)
    else:
        raise AssertionError('Expected SystemExit for leading tab')


def test_parse_pkgmeta_missing_file(tmp_path: Path) -> None:
    """A missing pkgmeta file yields an empty default meta."""
    meta = parse_pkgmeta(str(tmp_path / 'nope.pkgmeta'))
    assert meta.package == ''


def test_parse_pkgmeta_bool_variants(tmp_path: Path) -> None:
    """Boolean-like values are normalized and false disables WoWInterface options."""
    path = _write_pkgmeta(
        tmp_path,
        """package-as: MyAddon
enable-toc-creation: true
wowi-archive-previous: false
wowi-convert-changelog: no
""",
    )
    meta = parse_pkgmeta(path)
    assert meta.enable_toc_creation
    assert not meta.wowi_archive
    assert not meta.wowi_convert_changelog


def test_build_vcs_patterns(tmp_path: Path) -> None:
    """Existing directories, files and missing entries produce matching glob patterns."""
    (tmp_path / 'LibDir').mkdir()
    (tmp_path / 'LibDir' / 'file.lua').write_text('x', encoding='utf-8')
    (tmp_path / 'LibFile.lua').write_text('x', encoding='utf-8')
    meta = parse_pkgmeta(
        _write_pkgmeta(
            tmp_path,
            """package-as: MyAddon
ignore:
    - LibDir
    - Missing
plain-copy:
    - LibFile.lua
""",
        )
    )
    ignore, unchanged = build_vcs_patterns(meta, pkgmeta_dir=str(tmp_path))
    assert ignore == ['LibDir/*', 'Missing', 'Missing/*']
    assert unchanged == ['LibFile.lua']
