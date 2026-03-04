"""Tests for TOC file parsing."""

from pathlib import Path

import pytest

from wowpack.toc import (
    find_package_name,
    parse_toc_interface,
    read_toc_text,
    toc_candidate_names,
    toc_title,
    toc_value,
    toc_values_exact,
)


def _write(tmp_path: Path, name: str, content: str) -> str:
    """Write a file into ``tmp_path`` and return its path string."""
    path = tmp_path / name
    path.write_text(content, encoding='utf-8')
    return str(path)


def test_read_toc_text_strips_bom_and_cr(tmp_path: Path) -> None:
    """BOM and carriage returns are stripped from TOC contents."""
    path = tmp_path / 'A.toc'
    path.write_bytes('\ufeff## Title: X\r\n## Interface: 110000\r\n'.encode('utf-8'))
    assert read_toc_text(str(path)) == '## Title: X\n## Interface: 110000\n'


def test_toc_value() -> None:
    """TOC values are found case insensitively."""
    text = '## Interface: 110000\n## interface-classic: 11500\n'
    assert toc_value(text, 'Interface') == '110000'
    assert toc_value(text, 'interface-CLASSIC') == '11500'
    assert toc_value(text, 'Missing') == ''


def test_toc_values_exact() -> None:
    """Exact key matching strips all whitespace from the value."""
    text = '## Interface: 11500, 11404\n'
    assert toc_values_exact(text, 'Interface') == '11500,11404'
    assert toc_values_exact(text, 'interface') == ''


def test_toc_title_strips_codes() -> None:
    """Color and texture codes are stripped from titles."""
    text = '## Title: |cff1782d1My|r|TIcons\\\\Foo:0|tAddon\n'
    assert toc_title(text) == 'MyAddon'
    assert toc_title('## nothing') == ''


def test_toc_candidate_names() -> None:
    """Candidate names include the base name and every flavor suffix."""
    names = toc_candidate_names('Foo')
    assert 'Foo.toc' in names
    assert 'Foo-Classic.toc' in names
    assert 'Foo_Wrath.toc' in names


def test_find_package_name(tmp_path: Path) -> None:
    """The shortest TOC file determines the package name."""
    _write(tmp_path, 'Foo.toc', '')
    _write(tmp_path, 'Foo-Classic.toc', '')
    assert find_package_name(str(tmp_path)) == 'Foo'


def test_find_package_name_missing(tmp_path: Path) -> None:
    """A directory without TOC files raises a SystemExit."""
    with pytest.raises(SystemExit, match='Could not find an addon TOC file'):
        find_package_name(str(tmp_path))


def test_find_package_name_ambiguous_suffix(tmp_path: Path) -> None:
    """A flavored TOC without a fallback raises an ambiguity error."""
    _write(tmp_path, 'Foo-Classic.toc', '')
    with pytest.raises(SystemExit, match='Ambiguous addon name'):
        find_package_name(str(tmp_path))


def test_parse_toc_interface_retail(tmp_path: Path) -> None:
    """A plain retail TOC parses into the retail flavor."""
    path = _write(tmp_path, 'Foo.toc', '## Interface: 110200\n')
    info = parse_toc_interface(path, 'Foo', 'release', '', False)
    assert info.root_interface == '110200'
    assert info.game_type_interface_all == {'retail': '110200'}


def test_parse_toc_interface_typed_lines(tmp_path: Path) -> None:
    """Interface-<flavor> lines populate the per flavor interface mapping."""
    path = _write(tmp_path, 'Foo.toc', '## Interface: 110200\n## Interface-Classic: 11500\n')
    info = parse_toc_interface(path, 'Foo', 'release', '', False)
    assert info.game_type_interface['classic'] == '11500'
    assert info.game_type_interface_all['retail'] == '110200'
    assert info.game_type_interface_all['classic'] == '11500'


def test_parse_toc_interface_flavored_ok(tmp_path: Path) -> None:
    """Flavored TOC files validate their interface version."""
    path = _write(tmp_path, 'Foo_Classic.toc', '## Interface: 11503\n')
    info = parse_toc_interface(path, 'Foo', 'release', '', False)
    assert info.root_interface == '11503'


def test_parse_toc_interface_flavored_mismatch(tmp_path: Path) -> None:
    """A flavored TOC with an incompatible version raises a SystemExit."""
    path = _write(tmp_path, 'Foo_Classic.toc', '## Interface: 110200\n')
    with pytest.raises(SystemExit, match='not compatible'):
        parse_toc_interface(path, 'Foo', 'release', '', False)


def test_parse_toc_interface_missing(tmp_path: Path) -> None:
    """A TOC without any interface version raises a SystemExit."""
    path = _write(tmp_path, 'Foo.toc', '## Title: X\n')
    with pytest.raises(SystemExit, match='missing an interface version'):
        parse_toc_interface(path, 'Foo', 'release', '', False)
