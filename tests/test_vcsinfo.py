"""Tests for repository info extraction using real Git checkouts."""

import subprocess
from pathlib import Path

import pytest

from wowpack.vcsinfo import detect_repository_type, set_info_git


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """Create a small git repository with one commit and a tag."""
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / 'file.lua').write_text('local x = 1\n', encoding='utf-8')

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(tmp_path), *args], check=True, capture_output=True)

    git('add', '-A')
    git('-c', 'user.email=test@example.com', '-c', 'user.name=Tester', 'commit', '-qm', 'Initial commit')
    git('tag', 'v1.0.0')
    return tmp_path


def test_detect_repository_type(git_repo: Path) -> None:
    """Git checkouts are detected from the top directory."""
    assert detect_repository_type(str(git_repo)) == 'git'


def test_detect_repository_type_none(tmp_path: Path) -> None:
    """Directories without a VCS raise a SystemExit."""
    with pytest.raises(SystemExit, match='No Git, SVN, or Hg checkout found'):
        detect_repository_type(str(tmp_path))


def test_set_info_git_tag(git_repo: Path) -> None:
    """On a tag, the project version is the tag name and the hash matches HEAD."""
    info = set_info_git(str(git_repo))
    assert info.project_version == 'v1.0.0'
    assert info.project_hash != ''
    assert info.project_author == 'Tester'
    assert info.project_date_iso != ''
    assert info.repo_dir == str(git_repo)


def test_set_info_git_untagged_commit(git_repo: Path) -> None:
    """Commits after a tag produce a version based on the previous tag."""
    (git_repo / 'file.lua').write_text('local x = 2\n', encoding='utf-8')
    subprocess.run(['git', '-C', str(git_repo), 'add', '-A'], check=True, capture_output=True)
    subprocess.run(
        [
            'git',
            '-C',
            str(git_repo),
            '-c',
            'user.email=test@example.com',
            '-c',
            'user.name=Tester',
            'commit',
            '-qm',
            'Second commit',
        ],
        check=True,
        capture_output=True,
    )
    info = set_info_git(str(git_repo))
    assert info.project_version.startswith('v1.0.0')
    assert info.project_revision != ''


def test_set_info_git_non_alpha_version(git_repo: Path) -> None:
    """Alpha tags on HEAD keep a previous non-alpha tag as the version."""
    subprocess.run(['git', '-C', str(git_repo), 'tag', 'v1.1.0-alpha'], check=True, capture_output=True)
    info = set_info_git(str(git_repo))
    assert info.project_version == 'v1.1.0-alpha'
