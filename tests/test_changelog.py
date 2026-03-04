"""Tests for changelog generation."""

import subprocess
from pathlib import Path

import pytest

from wowpack.changelog import _sed_markdown, generate_git_changelog, markdown_to_bbcode
from wowpack.vcsinfo import set_info_git


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """Create a git repository with two tagged commits."""

    def git(*args: str) -> None:
        subprocess.run(['git', '-C', str(tmp_path), *args], check=True, capture_output=True)

    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / 'file.lua').write_text('x\n', encoding='utf-8')
    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'First commit')
    git('tag', 'v1.0.0')
    (tmp_path / 'file.lua').write_text('y\n', encoding='utf-8')
    git('add', '-A')
    git('-c', 'user.email=t@e.com', '-c', 'user.name=T', 'commit', '-qm', 'Second commit')
    git('tag', 'v1.1.0')
    return tmp_path


def test_sed_markdown_transformations() -> None:
    """Markdown changelog lines are indented, emphasized and filtered."""
    assert _sed_markdown('###Commit') == '- Commit  '
    assert _sed_markdown('plain_line') == '    plain\\_line  '
    assert _sed_markdown('revert_line with `code_here`') == '    revert\\_line with `code_here`  '
    assert _sed_markdown('[ci skip]') is None
    assert _sed_markdown('This reverts commit 0123abcd0123abcd0123abcd0123abcd0123abcd.') is None
    assert _sed_markdown('dropped [ci skip] line') == '    dropped  line  '


def test_markdown_to_bbcode() -> None:
    """Pandoc HTML output converts into WoWInterface BBCode."""
    html = '<h1>Head</h1><ul><li>Item</li></ul><p><strong>bold</strong> and <em>italic</em></p>'
    result = markdown_to_bbcode(html)
    assert '[size="6"]Head[/size]' in result
    assert '[list][*]Item[/list]' in result
    assert '[b]bold[/b]' in result
    assert '[i]italic[/i]' in result


def test_generate_git_changelog_first_tag(git_repo: Path) -> None:
    """The first tag shows all commits and includes links when a GitHub URL exists."""
    info = set_info_git(str(git_repo))
    changelog, wowi_changelog = generate_git_changelog(
        info,
        project='TestAddon',
        project_github_url='https://github.com/example/test',
        github_token='',
        tag='v1.1.0',
        project_version='v1.1.0',
        previous_version='v1.0.0',
    )
    assert changelog.startswith('# TestAddon')
    assert '## [v1.1.0](https://github.com/example/test/tree/v1.1.0)' in changelog
    assert '- Second commit' in changelog
    assert 'Previous Releases' not in changelog  # no token, no release links
    assert wowi_changelog is not None
    assert '[size=5]TestAddon[/size]' in wowi_changelog
    assert '[*]Second commit' in wowi_changelog


def test_generate_git_changelog_no_github(git_repo: Path) -> None:
    """Without a GitHub URL the markdown falls back to a plain version string."""
    info = set_info_git(str(git_repo))
    changelog, wowi_changelog = generate_git_changelog(
        info,
        project='TestAddon',
        project_github_url='',
        github_token='',
        tag='v1.1.0',
        project_version='v1.1.0',
        previous_version='v1.0.0',
    )
    assert '## v1.1.0' in changelog
    assert wowi_changelog is not None
    assert '[color=orange]v1.1.0[/color]' in wowi_changelog
