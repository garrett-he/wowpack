"""Changelog generation: manual changelog handling and generated commit changelogs."""

import datetime
import re
import shutil
import subprocess
from collections.abc import Callable

from wowpack.vcsinfo import RepoInfo, _timestamp_format


def _git_log(repo_dir: str, args: list[str]) -> str:
    result = subprocess.run(
        ['git', '-C', repo_dir, *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    return result.stdout


def _sed_markdown(line: str) -> str | None:
    """Apply the markdown changelog line transformations (the git log sed chain)."""
    line = '    ' + line
    if re.fullmatch(r' *', line):
        line = ''
    if line.startswith('    ###'):
        line = '- ' + line[7:]
    line += '  '
    # Escape underscores outside of backtick segments.
    out: list[str] = []
    in_backtick = False
    for char in line:
        if char == '`':
            in_backtick = not in_backtick
            out.append(char)
        elif char == '_' and not in_backtick:
            out.append('\\_')
        else:
            out.append(char)
    line = ''.join(out)
    line = line.replace('[ci skip]', '').replace('[skip ci]', '')
    if 'git-svn-id:' in line:
        return None
    if re.fullmatch(r'\s*This reverts commit [0-9a-f]{40}\.\s*', line):
        return None
    if re.fullmatch(r'\s*', line):
        return None
    return line


def _sed_bbcode(line: str) -> str | None:
    """Apply the WoWInterface changelog line transformations."""
    line = '    ' + line
    if re.fullmatch(r' *', line):
        line = ''
    if line.startswith('    ###'):
        line = '[*]' + line[7:]
    line = line.replace('[ci skip]', '').replace('[skip ci]', '')
    if 'git-svn-id:' in line:
        return None
    if re.fullmatch(r'\s*This reverts commit [0-9a-f]{40}\.\s*', line):
        return None
    if re.fullmatch(r'\s*', line):
        return None
    return line


def _transform_commits(log_output: str, transform: Callable[[str], str | None]) -> list[str]:
    lines: list[str] = []
    for raw in log_output.splitlines():
        result = transform(raw.rstrip('\r\n'))
        if result is not None:
            lines.append(result)
    return lines


def generate_git_changelog(
    info: RepoInfo,
    *,
    project: str,
    project_github_url: str,
    github_token: str,
    tag: str | None,
    project_version: str,
    previous_version: str | None,
    ending: str = 'dos',
) -> tuple[str, str | None]:
    """Generate the commit changelog (markdown) and WoWInterface changelog (bbcode) for Git.

    Returns ``(changelog, wowi_changelog)`` where ``wowi_changelog`` may be ``None``.
    """
    from wowpack.filters import line_ending_filter

    changelog_url = ''
    changelog_version = ''
    changelog_previous = ''
    changelog_url_wowi = ''
    changelog_version_wowi = ''
    changelog_previous_wowi = ''
    if not previous_version and not tag:
        # No range, show all commits up to ours.
        changelog_url = f'[Full Changelog]({project_github_url}/commits/{info.project_hash})'
        changelog_version = f'[{project_version}]({project_github_url}/tree/{info.project_hash})'
        changelog_previous = f'[Previous Releases]({project_github_url}/releases)'
        changelog_url_wowi = f'[url={project_github_url}/commits/{info.project_hash}]Full Changelog[/url]'
        changelog_version_wowi = f'[url={project_github_url}/tree/{info.project_hash}]{project_version}[/url]'
        changelog_previous_wowi = f'[url={project_github_url}/releases]Previous Releases[/url]'
        changelog_range = info.project_hash
    elif not previous_version and tag:
        # First tag, show all commits up to it.
        changelog_url = f'[Full Changelog]({project_github_url}/commits/{tag})'
        changelog_version = f'[{project_version}]({project_github_url}/tree/{tag})'
        changelog_previous = f'[Previous Releases]({project_github_url}/releases)'
        changelog_url_wowi = f'[url={project_github_url}/commits/{tag}]Full Changelog[/url]'
        changelog_version_wowi = f'[url={project_github_url}/tree/{tag}]{project_version}[/url]'
        changelog_previous_wowi = f'[url={project_github_url}/releases]Previous Releases[/url]'
        changelog_range = tag
    elif previous_version and not tag:
        # Compare between last tag and our commit.
        changelog_url = f'[Full Changelog]({project_github_url}/compare/{previous_version}...{info.project_hash})'
        changelog_version = f'[{project_version}]({project_github_url}/tree/{info.project_hash})'
        changelog_previous = f'[Previous Releases]({project_github_url}/releases)'
        changelog_url_wowi = (
            f'[url={project_github_url}/compare/{previous_version}...{info.project_hash}]Full Changelog[/url]'
        )
        changelog_version_wowi = f'[url={project_github_url}/tree/{info.project_hash}]{project_version}[/url]'
        changelog_previous_wowi = f'[url={project_github_url}/releases]Previous Releases[/url]'
        changelog_range = f'{previous_version}..{info.project_hash}'
    else:
        # Compare between last tag and our tag.
        changelog_url = f'[Full Changelog]({project_github_url}/compare/{previous_version}...{tag})'
        changelog_version = f'[{project_version}]({project_github_url}/tree/{tag})'
        changelog_previous = f'[Previous Releases]({project_github_url}/releases)'
        changelog_url_wowi = f'[url={project_github_url}/compare/{previous_version}...{tag}]Full Changelog[/url]'
        changelog_version_wowi = f'[url={project_github_url}/tree/{tag}]{project_version}[/url]'
        changelog_previous_wowi = f'[url={project_github_url}/releases]Previous Releases[/url]'
        changelog_range = f'{previous_version}..{tag}'
    # Lazy way out.
    if not project_github_url:
        changelog_url = ''
        changelog_version = project_version
        changelog_previous = ''
        changelog_url_wowi = ''
        changelog_version_wowi = f'[color=orange]{project_version}[/color]'
        changelog_previous_wowi = ''
    elif not github_token:
        # Not creating releases.
        changelog_previous = ''
        changelog_previous_wowi = ''
    changelog_date = _timestamp_format(info.project_timestamp, '%Y-%m-%d')

    header = f'# {project}\n\n## {changelog_version} ({changelog_date})\n{changelog_url} {changelog_previous}\n\n'
    changelog = line_ending_filter(header, ending)
    log_output = _git_log(info.repo_dir, ['log', changelog_range, '--pretty=format:###%B'])
    for line in _transform_commits(log_output, _sed_markdown):
        changelog += line_ending_filter(line + '\n', ending)

    wowi_changelog = None
    if tag:
        wowi_header = (
            f'[size=5]{project}[/size]\n'
            f'[size=4]{changelog_version_wowi} ({changelog_date})[/size]\n'
            f'{changelog_url_wowi} {changelog_previous_wowi}\n'
            '[list]\n'
        )
        wowi = line_ending_filter(wowi_header, ending)
        for line in _transform_commits(log_output, _sed_bbcode):
            wowi += line_ending_filter(line + '\n', ending)
        wowi += line_ending_filter('[/list]\n', ending)
        wowi_changelog = wowi
    return changelog, wowi_changelog


def generate_svn_changelog(
    info: RepoInfo,
    *,
    project: str,
    project_version: str,
    ending: str = 'dos',
) -> str:
    """Generate the commit changelog for SVN."""
    from wowpack.filters import line_ending_filter

    changelog_date = _timestamp_format(info.project_timestamp, '%Y-%m-%d')
    header = f'# {project}\n\n## {project_version} ({changelog_date})\n\n'
    changelog = line_ending_filter(header, ending)
    if info.previous_revision:
        args = ['log', info.repo_dir, f'-r{info.project_revision}:{info.previous_revision}', '--xml']
    else:
        args = ['log', info.repo_dir, '-rHEAD:1', '--xml']
    result = subprocess.run(
        ['svn', *args], capture_output=True, text=True, encoding='utf-8', errors='replace', check=False
    )
    messages = re.findall(r'<msg>(.*?)</msg>', result.stdout, re.DOTALL)
    for message in messages:
        for raw in re.sub(r'<msg>|</msg>', '###', message).splitlines():
            line = '    ' + raw.rstrip('\r\n')
            if re.fullmatch(r' *', line):
                line = ''
            if line.startswith('    ###'):
                line = '- ' + line[7:]
            line += '  '
            out = []
            in_backtick = False
            for char in line:
                if char == '`':
                    in_backtick = not in_backtick
                if char == '_' and not in_backtick:
                    out.append('\\_')
                else:
                    out.append(char)
            line = ''.join(out)
            line = line.replace('[ci skip]', '').replace('[skip ci]', '')
            if re.fullmatch(r'\s*', line):
                continue
            changelog += line_ending_filter(line + '\n', ending)
    return changelog


def generate_hg_changelog(
    info: RepoInfo,
    *,
    project: str,
    project_version: str,
    ending: str = 'dos',
) -> str:
    """Generate the commit changelog for Mercurial."""
    from wowpack.filters import line_ending_filter

    changelog_date = _timestamp_format(info.project_timestamp, '%Y-%m-%d')
    header = f'# {project}\n\n## {project_version} ({changelog_date})\n\n'
    changelog = line_ending_filter(header, ending)
    if info.previous_revision:
        revset = f'::{info.project_revision} - ::{info.previous_revision} - filelog(.hgtags)'
    else:
        revset = '.'
    result = subprocess.run(
        ['hg', '--cwd', info.repo_dir, 'log', '-r', revset, '--template', '- {desc|strip}\n'],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    for raw in result.stdout.splitlines():
        changelog += line_ending_filter(raw + '\n', ending)
    return changelog


def markdown_to_bbcode(html_text: str, ending: str = 'dos') -> str:
    """Convert pandoc HTML output into WoWInterface BBCode (the pandoc sed chain)."""
    from wowpack.filters import line_ending_filter

    text = html_text
    text = re.sub(r'<(/)?(b|i|u)>', r'[\1\2]', text)
    text = re.sub(r'<(/)?em>', r'[\1i]', text)
    text = re.sub(r'<(/)?strong>', r'[\1b]', text)
    text = re.sub(r'<ul[^>]*>', '[list]', text)
    text = re.sub(r'<ol[^>]*>', '[list="1"]', text)
    text = re.sub(r'</[ou]l>', '[/list]\n', text)
    text = text.replace('<li><p>', '[*]')
    text = text.replace('<li>', '[*]')
    text = text.replace('</p></li>', '')
    text = text.replace('</li>', '')
    text = re.sub(r'\[\*\]\[ \] ', '[*]☐ ', text)
    text = re.sub(r'\[\*\]\[[xX]\] ', '[*]☒ ', text)
    for level, size in enumerate(['6', '5', '4', '3', '3', '3'], start=1):
        text = re.sub(rf'<h{level}[^>]*>', f'[size="{size}"]', text)
    text = re.sub(r'</h[1-6]>', '[/size]\n', text)
    text = text.replace('<blockquote>', '[quote]')
    text = text.replace('</blockquote>', '[/quote]\n')
    text = re.sub(
        r'<div class="sourceCode"[^>]*><pre class="sourceCode lua"><code class="sourceCode lua">',
        '[highlight="lua"]',
        text,
    )
    text = text.replace('</code></pre></div>', '[/highlight]\n')
    text = text.replace('<pre><code>', '[code]')
    text = text.replace('</code></pre>', '[/code]\n')
    text = text.replace('<code>', '[font="monospace"]')
    text = text.replace('</code>', '[/font]')
    text = re.sub(r'<a href="([^"]+)"[^>]*>', r'[url="\1"]', text)
    text = text.replace('</a>', '[/url]')
    text = re.sub(r'<img src="([^"]+)"[^>]*>', r'[img]\1[/img]', text)
    text = text.replace('<hr />', '_' * 77 + '\n')
    text = text.replace('</p>', '\n')
    text = re.sub(r'^<[^>]+>$', '', text, flags=re.MULTILINE)
    text = re.sub(r'<[^>]+>', '', text)
    for entity, char in (('&quot;', '"'), ('&amp;', '&'), ('&lt;', '<'), ('&gt;', '>'), ('&#39;', "'")):
        text = text.replace(entity, char)
    return line_ending_filter(text, ending)


def convert_manual_changelog_to_wowi(changelog_path: str, ending: str = 'dos') -> str | None:
    """Convert a Markdown changelog to BBCode using pandoc, if available."""
    if not shutil.which('pandoc'):
        return None
    result = subprocess.run(
        ['pandoc', '--wrap=none', '-f', 'commonmark', '-t', 'html', changelog_path],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    if result.returncode != 0:
        return None
    return markdown_to_bbcode(result.stdout, ending)


def build_date(timestamp: str) -> str:
    """Format a POSIX timestamp as ``YYYY-MM-DD`` in UTC."""
    return datetime.datetime.fromtimestamp(int(timestamp), tz=datetime.UTC).strftime('%Y-%m-%d')
