"""Tests for SVN and Mercurial repository info parsing with mocked commands."""

import pytest

from wowpack.vcsinfo import RepoInfo, set_info_file, set_info_hg, set_info_svn

SVN_INFO = (
    'Path: .\n'
    'URL: https://svn.example.com/repo/trunk\n'
    'Repository Root: https://svn.example.com/repo\n'
    'Revision: 100\n'
    'Last Changed Rev: 99\n'
    'Last Changed Author: Tester\n'
    'Last Changed Date: 2026-12-13 10:00:00 +0800 (Sun, 13 Dec 2026)\n'
)

SVN_TAG_INFO = (
    'Path: tags/v0.9.0\n'
    'URL: https://svn.example.com/repo/tags/v0.9.0\n'
    'Repository Root: https://svn.example.com/repo\n'
    'Last Changed Rev: 95\n'
    'Last Changed Author: Tester\n'
    'Last Changed Date: 2026-12-01 10:00:00 +0800 (Tue, 01 Dec 2026)\n'
)

SVN_FILE_INFO = (
    'Path: TestAddon.lua\n'
    'Last Changed Rev: 42\n'
    'Last Changed Author: Someone\n'
    'Last Changed Date: 2026-12-02 10:00:00 +0800 (Tue, 02 Dec 2026)\n'
    'Checksum: abcdef0123456789\n'
)


def test_set_info_svn_trunk(monkeypatch: pytest.MonkeyPatch) -> None:
    """A trunk checkout resolves the latest tag and the current revision."""

    def fake_svn(*args: str) -> str:
        if 'info' in args and '-r' in args and 'BASE' in args:
            return SVN_INFO
        if '--recursive' in args:
            return 'Last Changed Rev: 99\nLast Changed Rev: 101\nLast Changed Rev: 97\n'
        return ''

    monkeypatch.setattr('wowpack.vcsinfo._svn', fake_svn)
    info = set_info_svn('repo')
    assert info.repo_type == 'svn'
    assert info.project_revision == '101'
    assert info.tag is None
    assert info.project_version == 'r101'
    assert info.project_author == 'Tester'
    assert info.project_timestamp != ''


def test_set_info_svn_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tag URL sets the tag, version and previous tag information."""

    def fake_svn(*args: str) -> str:
        joined = ' '.join(args)
        if '-r' in args and 'BASE' in args:
            return SVN_INFO.replace('/trunk', '/tags/v1.0.0')
        if 'log' in args and 'v1.0.0' not in joined and '98:1' in joined:
            return '   A /tags/v0.9.0 (from /trunk:90)\n'
        if 'info' in args and 'tags/v0.9.0' in ' '.join(args):
            return SVN_TAG_INFO
        return ''

    monkeypatch.setattr('wowpack.vcsinfo._svn', fake_svn)
    info = set_info_svn('repo')
    assert info.tag == 'v1.0.0'
    assert info.project_version == 'v1.0.0'
    assert info.project_revision == '99'
    assert info.previous_tag == 'v0.9.0'
    assert info.previous_revision == '95'


def test_set_info_svn_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty svn info output raises a SystemExit."""

    def fake_svn(*args: str) -> str:
        return ''

    monkeypatch.setattr('wowpack.vcsinfo._svn', fake_svn)
    with pytest.raises(SystemExit, match='Unable to read svn repo'):
        set_info_svn('repo')


def test_set_info_file_svn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Per file info for SVN parses the revision, author and checksum."""

    def fake_svn(*args: str) -> str:
        return SVN_FILE_INFO if 'info' in args else ''

    monkeypatch.setattr('wowpack.vcsinfo._svn', fake_svn)
    info = RepoInfo(repo_type='svn')
    set_info_file(info, 'repo/TestAddon.lua')
    assert info.file_revision == '42'
    assert info.file_author == 'Someone'
    assert info.file_hash == 'abcdef0123456789'
    assert info.file_abbreviated_hash == 'abcdef0'
    assert info.file_date_iso != ''


def test_set_info_hg(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mercurial info is assembled from log templates."""

    def fake_hg(repo_dir: str, *args: str) -> str:
        joined = ' '.join(args)
        if joined.startswith('paths -q'):
            return 'https://hg.example.com/repo'
        if joined.startswith('paths'):
            return 'default = https://hg.example.com/repo'
        if '{node|short}' in joined:
            return '0123456'
        if '{node}' in joined:
            return '0123456789abcdef0123456789abcdef01234567'
        if '{author}' in joined:
            return 'Tester'
        if '{date}' in joined:
            return '1700000000.00'
        if 'ifeq' in joined:
            return 'r10'
        if 'filelog(.hgtags)' in joined:
            return ''
        if 'last(parents(.))' in joined:
            return '9'
        if 'last(parents(' in joined:
            return 'v0.9.0'
        if '{latesttag}' in joined:
            return 'v1.0.0'
        if '{rev}' in joined:
            return '10'
        return ''

    monkeypatch.setattr('wowpack.vcsinfo._hg', fake_hg)
    info = set_info_hg('repo')
    assert info.repo_type == 'hg'
    assert info.repo_url == 'https://hg.example.com/repo'
    assert info.project_hash == '0123456789abcdef0123456789abcdef01234567'
    assert info.project_author == 'Tester'
    assert info.project_timestamp == '1700000000'
    assert info.project_revision == '10'
    assert info.project_version == 'r10'
    assert info.previous_tag == 'v1.0.0'
    assert info.previous_revision != ''
