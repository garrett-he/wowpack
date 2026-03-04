"""Tests for text filters."""

import pytest

from wowpack.filters import (
    do_not_package_filter,
    filename_filter,
    line_ending_filter,
    localization_url_params,
    lua_filter,
    toc_filter,
    toc_interface_filter,
    vcs_filter,
    xml_filter,
)
from wowpack.vcsinfo import RepoInfo


def _make_info(**overrides: str) -> RepoInfo:
    """Create a fully populated fake RepoInfo for filter tests."""
    fields = {
        'project_revision': 'r123',
        'project_hash': 'abcdef1234567890',
        'project_abbreviated_hash': 'abc1234',
        'project_author': 'Author',
        'project_timestamp': '1700000000',
        'project_date_iso': '2026-01-01T00:00:00Z',
        'project_date_integer': '20260101000000',
        'project_version': 'v1.2.3',
        'file_revision': 'r124',
        'file_hash': 'ffff111122223333',
        'file_abbreviated_hash': 'fff1234',
        'file_author': 'FileAuthor',
        'file_timestamp': '1700000100',
        'file_date_iso': '2026-01-01T00:01:40Z',
        'file_date_integer': '20260101000140',
    }
    fields.update(overrides)
    return RepoInfo(**fields)


def test_vcs_filter_replaces_keywords() -> None:
    """Repository keywords are replaced with repo info values."""
    info = _make_info()
    text = 'v=@project-version@ h=@project-abbreviated-hash@ a=@project-author@ f=@file-hash@ d=@build-date@'
    result = vcs_filter(text, info)
    assert result == f'v=v1.2.3 h=abc1234 a=Author f=ffff111122223333 d={info.build_date}'


def test_vcs_filter_keeps_unknown_keywords() -> None:
    """Unknown keywords are left untouched."""
    assert vcs_filter('x=@not-a-keyword@', _make_info()) == 'x=@not-a-keyword@'


def test_filename_filter_tokens() -> None:
    """Filename templates expand package, version and flag tokens."""
    info = _make_info()
    kwargs = {'package': 'MyAddon', 'info': info, 'game_type': '', 'file_type': 'release', 'nolib': False}
    assert filename_filter('{package-name}-{project-version}', **kwargs) == 'MyAddon-v1.2.3'
    kwargs_nolib = {**kwargs, 'nolib': True}
    assert filename_filter('{package-name}-{project-version}{nolib}', **kwargs_nolib) == 'MyAddon-v1.2.3-nolib'


def test_filename_filter_game_type_suffix() -> None:
    """The game type is appended unless already part of the version."""
    info = _make_info()
    kwargs = {'package': 'MyAddon', 'info': info, 'game_type': 'classic', 'file_type': 'release', 'nolib': False}
    assert filename_filter('{package-name}-{project-version}{classic}', **kwargs) == 'MyAddon-v1.2.3-classic'
    info_classic = _make_info(project_version='v1.2.3-classic')
    assert filename_filter('{package-name}{classic}', **{**kwargs, 'info': info_classic}) == 'MyAddon'


def test_filename_filter_alpha_and_invalid_characters() -> None:
    """Alpha builds get an -alpha suffix and invalid characters are replaced."""
    info = _make_info()
    kwargs = {'package': 'MyAddon', 'info': info, 'game_type': '', 'file_type': 'alpha', 'nolib': False}
    assert filename_filter('{package-name}{alpha}', **kwargs) == 'MyAddon-alpha'
    assert filename_filter('a b&c', **kwargs) == 'a_b_c'
    assert filename_filter('a b&c', **{**kwargs, 'skip_invalid': True}) == 'a&b&c'


def test_lua_filter_debug() -> None:
    """Debug blocks get commented with a two equals sign long form."""
    text = '--@debug@\nhidden()\n--@end-debug@\n--@non-debug@\nshown()\n--@end-non-debug@\n'
    result = lua_filter(text, 'debug')
    assert result == '--[==[@debug@\nhidden()\n--@end-debug@]==]\n--@non-debug@\nshown()\n--@end-non-debug@\n'


def test_lua_filter_alpha() -> None:
    """Alpha blocks use a single equals sign long form."""
    text = '--@alpha@\ncode()\n--@end-alpha@\n'
    assert lua_filter(text, 'alpha') == '--[=[@alpha@\ncode()\n--@end-alpha@]=]\n'


def test_lua_filter_non_marker_fixed_width() -> None:
    """Non-keyword markers use a fixed three equals sign width."""
    text = '--[===[@non-debug@\ncode()\n--@end-non-debug@]===]\n'
    assert lua_filter(text, 'debug') == '--@non-debug@\ncode()\n--@end-non-debug@\n'


def test_xml_filter() -> None:
    """XML blocks comment out keyword content and keep non-keyword content."""
    text = '<!--@debug@-->\n<Ui/>\n<!--@end-debug@-->\n<!--@non-debug@-->\n<Frame/>\n<!--@end-non-debug@-->\n'
    result = xml_filter(text, 'debug')
    # The doubled arrows match the shell packager's sed output exactly.
    assert result == (
        '<!--@debug@\n<Ui/>\n@end-debug@-->\n<!--@non-debug@-->-->\n<Frame/>\n<!--<!--@end-non-debug@-->\n'
    )


def test_toc_filter_active() -> None:
    """Active builds drop tag lines and remove non-keyword blocks, keeping keyword content."""
    text = '#@debug@\nDebug line\n#@end-debug@\nkeep\n#@non-debug@\nHidden\n#@end-non-debug@\nmore\n'
    assert toc_filter(text, 'debug') == 'Debug line\nkeep\nmore\n'


def test_toc_filter_remove() -> None:
    """Stripped builds remove keyword blocks and uncomment non-keyword blocks."""
    text = '#@debug@\nDebug line\n#@end-debug@\nkeep\n# Non marker\n#@non-debug@\n# Shown\n#@end-non-debug@\n'
    result = toc_filter(text, 'debug', remove=True)
    assert result == 'keep\n# Non marker\nShown\n'


def test_do_not_package_filter_lua() -> None:
    """Lua do-not-package blocks are removed."""
    text = 'keep\n--@do-not-package@\ndrop\n--@end-do-not-package@\nend\n'
    assert do_not_package_filter(text, 'lua') == 'keep\nend\n'


def test_do_not_package_filter_toc() -> None:
    """TOC do-not-package blocks are removed."""
    text = 'keep\n#@do-not-package@\ndrop\n#@end-do-not-package@\nend\n'
    assert do_not_package_filter(text, 'toc') == 'keep\nend\n'


def test_do_not_package_filter_xml() -> None:
    """XML do-not-package blocks are removed."""
    text = 'keep\n<!--@do-not-package@-->\ndrop\n<!--@end-do-not-package@-->\nend\n'
    assert do_not_package_filter(text, 'xml') == 'keep\nend\n'


def test_line_ending_filter_dos() -> None:
    """Dos endings use CRLF and preserve the trailing newline."""
    assert line_ending_filter('a\nb\n', 'dos') == 'a\r\nb\r\n'
    assert line_ending_filter('a\nb', 'dos') == 'a\r\nb'


def test_line_ending_filter_unix() -> None:
    """Unix endings use LF."""
    assert line_ending_filter('a\r\nb\r\n', 'unix') == 'a\nb\n'


def test_toc_interface_filter_rewrite(capsys: pytest.CaptureFixture[str]) -> None:
    """An existing Interface line is rewritten and typed lines dropped."""
    text = '## Interface: 110000\n## Interface-Classic: 11500\n## Title: X\n'
    result = toc_interface_filter(text, '110200', '110000')
    assert result == '## Interface: 110200\n## Title: X\n'
    assert 'Set Interface to 110200' in capsys.readouterr().out


def test_toc_interface_filter_add(capsys: pytest.CaptureFixture[str]) -> None:
    """A missing Interface line is inserted at the top."""
    text = '## Title: X\n'
    result = toc_interface_filter(text, '110200', '')
    assert result == '## Interface: 110200\n## Title: X\n'


def test_toc_interface_filter_cleanup() -> None:
    """When the interface already matches, typed lines are still dropped."""
    text = '## Interface: 110200\n## Interface-Classic: 11500\n## Title: X\n'
    assert toc_interface_filter(text, '110200', '110200') == '## Interface: 110200\n## Title: X\n'


def test_localization_url_params_defaults() -> None:
    """Default parameters resolve to English and the L table."""
    lang, url_params, single_key, namespace, table_name = localization_url_params('locale="enUS"')
    assert lang == 'enUS'
    assert url_params == ''
    assert single_key is None
    assert namespace == ''
    assert table_name == 'L'


def test_localization_url_params_extended() -> None:
    """Extended parameters are translated into export URL parameters."""
    params = 'locale="deDE", namespace="BagBrotor", handle-unlocalized="comment", same-key-is-true="true"'
    lang, url_params, _single_key, namespace, table_name = localization_url_params(params)
    assert lang == 'deDE'
    assert '&namespaces=BagBrotor' in url_params
    assert '&unlocalized=ShowPrimaryAsComment' in url_params
    assert '&true-if-value-equals-key=true' in url_params
    assert namespace == '/BagBrotor'
    assert table_name == 'L'
