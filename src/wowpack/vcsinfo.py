"""Repository information extraction for Git, SVN and Mercurial checkouts."""

import datetime
import os
import re
import subprocess
from dataclasses import dataclass, field


@dataclass
class RepoInfo:
    """Project level repository information (the ``si_project_*`` variables)."""

    repo_type: str = ''  # "git", "svn" or "hg"
    repo_dir: str = ''
    repo_url: str = ''
    tag: str | None = None
    previous_tag: str | None = None
    previous_revision: str | None = None
    project_revision: str = ''
    project_hash: str = ''
    project_abbreviated_hash: str = ''
    project_author: str = ''
    project_timestamp: str = ''
    project_date_iso: str = ''
    project_date_integer: str = ''
    project_version: str = ''
    # Per file information (the ``si_file_*`` variables), updated while copying files.
    file_revision: str = ''
    file_hash: str = ''
    file_abbreviated_hash: str = ''
    file_author: str = ''
    file_timestamp: str = ''
    file_date_iso: str = ''
    file_date_integer: str = ''
    # Build information.
    build_timestamp: str = field(default_factory=lambda: str(int(datetime.datetime.now(tz=datetime.UTC).timestamp())))

    @property
    def build_date(self) -> str:
        """The build date in ``YYYY-MM-DD`` format."""
        return _timestamp_format(self.build_timestamp, '%Y-%m-%d')

    @property
    def build_date_iso(self) -> str:
        """The build date in ISO 8601 format."""
        return _timestamp_format(self.build_timestamp, '%Y-%m-%dT%H:%M:%SZ')

    @property
    def build_date_integer(self) -> str:
        """The build date as a compact integer string."""
        return _timestamp_format(self.build_timestamp, '%Y%m%d%H%M%S')


def _timestamp_format(timestamp: str, pattern: str) -> str:
    """Format a POSIX timestamp (as a string) in UTC using ``pattern``."""
    if not timestamp:
        return ''
    moment = datetime.datetime.fromtimestamp(int(timestamp), tz=datetime.UTC)
    return moment.strftime(pattern)


def _git(repo_dir: str, *args: str) -> str:
    result = subprocess.run(
        ['git', '-C', repo_dir, *args], capture_output=True, text=True, encoding='utf-8', errors='replace', check=False
    )
    return result.stdout.strip()


def _svn(*args: str) -> str:
    result = subprocess.run(
        ['svn', *args], capture_output=True, text=True, encoding='utf-8', errors='replace', check=False
    )
    return result.stdout.strip()


def _hg(repo_dir: str, *args: str) -> str:
    result = subprocess.run(
        ['hg', '--cwd', repo_dir, *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    return result.stdout.strip()


def _to_https_url(url: str) -> str:
    """Convert a ``git@host:path`` SSH URL into an ``https://host/path`` URL."""
    return re.sub(r'^git@(.*):', r'https://\1/', url)


def set_info_git(repo_dir: str) -> RepoInfo:
    """Gather project information from a Git checkout."""
    info = RepoInfo(repo_type='git', repo_dir=repo_dir)
    info.repo_url = _git(repo_dir, 'remote', 'get-url', 'origin')
    if not info.repo_url:
        remotes = _git(repo_dir, 'remote', '-v')
        for line in remotes.splitlines():
            if '(fetch)' in line:
                info.repo_url = line.split()[1]
                break
    info.repo_url = _to_https_url(info.repo_url)

    info.project_hash = _git(repo_dir, 'show', '--no-patch', '--format=%H')
    info.project_abbreviated_hash = _git(repo_dir, 'show', '--no-patch', '--abbrev=7', '--format=%h')
    info.project_author = _git(repo_dir, 'show', '--no-patch', '--format=%an')
    info.project_timestamp = _git(repo_dir, 'show', '--no-patch', '--format=%at')
    info.project_date_iso = _timestamp_format(info.project_timestamp, '%Y-%m-%dT%H:%M:%SZ')
    info.project_date_integer = _timestamp_format(info.project_timestamp, '%Y%m%d%H%M%S')
    info.project_revision = _git(repo_dir, 'rev-list', '--count', info.project_hash) if info.project_hash else ''

    # Get the tag for the HEAD.
    tags = _git(
        repo_dir, 'tag', '--points-at', 'HEAD', '--sort=-committerdate', '--sort=-v:refname', '--sort=-taggerdate'
    )
    check_tags = [tag for tag in tags.splitlines() if tag]
    if check_tags:
        # Use the most recent tag.
        info.tag = check_tags[0]
        si_tag = info.tag
        si_tag_described = si_tag
    else:
        si_tag = _git(repo_dir, 'describe', '--tags', '--always', '--abbrev=0')
        si_tag_described = _git(repo_dir, 'describe', '--tags', '--always', '--abbrev=7')

    # Set the version number of HEAD; the HEAD is not tagged if it is several commits past the most recent tag.
    info.project_version = si_tag
    if si_tag == info.project_hash:
        # --abbrev=0 expands out the full sha if there was no previous tag.
        info.project_version = si_tag_described
        info.previous_tag = None
        info.tag = None
    elif si_tag_described != si_tag:
        # Not on a tag: use the most recent non-alpha tag for the version string.
        info.project_version = _git(repo_dir, 'describe', '--tags', '--abbrev=7', '--exclude=*[Aa][Ll][Pp][Hh][Aa]*')
        if info.project_version:
            info.previous_tag = _git(repo_dir, 'describe', '--tags', '--abbrev=0', '--exclude=*[Aa][Ll][Pp][Hh][Aa]*')
        else:
            # No previous non-alpha tag.
            info.project_version = si_tag_described
            info.previous_tag = None
        info.tag = None
    else:
        # On a tag, jump back one commit for the previous tag.
        if 'beta' not in si_tag.lower() and 'alpha' not in si_tag.lower():
            # Full release, ignore beta tags.
            info.previous_tag = _git(
                repo_dir,
                'describe',
                '--tags',
                '--abbrev=0',
                '--exclude=*[Aa][Ll][Pp][Hh][Aa]*',
                '--exclude=*[Bb][Ee][Tt][Aa]*',
                'HEAD~',
            )
        else:
            info.previous_tag = _git(
                repo_dir, 'describe', '--tags', '--abbrev=0', '--exclude=*[Aa][Ll][Pp][Hh][Aa]*', 'HEAD~'
            )
    return info


def set_info_svn(repo_dir: str) -> RepoInfo:
    """Gather project information from an SVN checkout."""
    info = RepoInfo(repo_type='svn', repo_dir=repo_dir)
    svninfo = _svn('info', '-r', 'BASE', repo_dir)
    if not svninfo:
        raise SystemExit(f'Unable to read svn repo at {repo_dir}')

    repo_root = ''
    url = ''
    revision = ''
    for line in svninfo.splitlines():
        if line.startswith('Repository Root:'):
            repo_root = line.split(None, 2)[2]
        elif line.startswith('URL:'):
            url = line.split(None, 1)[1]
        elif line.startswith('Last Changed Rev:'):
            revision = line.rsplit(None, 1)[-1]

    if url.startswith(f'{repo_root}/tags/'):
        info.tag = url[len(f'{repo_root}/tags/') :].split('/')[0]
        info.project_revision = revision
    else:
        log = _svn('log', '--verbose', '--limit', '1', f'{repo_root}/tags')
        tag_line = next((line for line in log.splitlines() if line.startswith('   A ')), '')
        latest_tag = tag_line.split()[1].rsplit('/', 1)[-1] if tag_line else ''
        tag_from_revision = tag_line.rsplit(':', 1)[-1].rstrip(')') if tag_line else ''
        if tag_from_revision == revision:
            info.tag = latest_tag
            tag_info = _svn('info', f'{repo_root}/tags/{info.tag}')
            for line in tag_info.splitlines():
                if line.startswith('Last Changed Rev:'):
                    info.project_revision = line.rsplit(None, 1)[-1]
        else:
            recursive = _svn('info', '--recursive', repo_dir)
            revisions = [
                int(line.rsplit(None, 1)[-1]) for line in recursive.splitlines() if line.startswith('Last Changed Rev:')
            ]
            info.project_revision = str(max(revisions)) if revisions else ''

    if info.tag:
        info.project_version = info.tag
    else:
        info.project_version = f'r{info.project_revision}'

    prev_log = _svn(
        'log', '--verbose', '--limit', '1', f'{repo_root}/tags', '-r', f'{int(info.project_revision) - 1}:1'
    )
    prev_line = next((line for line in prev_log.splitlines() if line.startswith('   A ')), '')
    if prev_line:
        info.previous_tag = prev_line.split()[1].rsplit('/', 1)[-1]
        prev_info = _svn('info', f'{repo_root}/tags/{info.previous_tag}')
        for line in prev_info.splitlines():
            if line.startswith('Last Changed Rev:'):
                info.previous_revision = line.rsplit(None, 1)[-1]

    for line in svninfo.splitlines():
        if line.startswith('Last Changed Author:'):
            info.project_author = line.split(None, 3)[-1]
        elif line.startswith('Last Changed Date:'):
            parts = line.split()
            info.project_timestamp = _strtotime(f'{parts[3]} {parts[4]}', '%Y-%m-%d %H:%M:%S')
    info.project_date_iso = _timestamp_format(info.project_timestamp, '%Y-%m-%dT%H:%M:%SZ')
    info.project_date_integer = _timestamp_format(info.project_timestamp, '%Y%m%d%H%M%S')
    return info


def set_info_hg(repo_dir: str) -> RepoInfo:
    """Gather project information from a Mercurial checkout."""
    info = RepoInfo(repo_type='hg', repo_dir=repo_dir)
    info.repo_url = _hg(repo_dir, 'paths', '-q', 'default')
    if not info.repo_url:
        paths = _hg(repo_dir, 'paths')
        if paths:
            info.repo_url = paths.split()[2]

    info.project_hash = _hg(repo_dir, 'log', '-r', '.', '--template', '{node}')
    info.project_abbreviated_hash = _hg(repo_dir, 'log', '-r', '.', '--template', '{node|short}')
    info.project_author = _hg(repo_dir, 'log', '-r', '.', '--template', '{author}')
    info.project_timestamp = _hg(repo_dir, 'log', '-r', '.', '--template', '{date}').split('.')[0]
    info.project_date_iso = _timestamp_format(info.project_timestamp, '%Y-%m-%dT%H:%M:%SZ')
    info.project_date_integer = _timestamp_format(info.project_timestamp, '%Y%m%d%H%M%S')
    info.project_revision = _hg(repo_dir, 'log', '-r', '.', '--template', '{rev}')

    tag_commits = _hg(repo_dir, 'log', '-r', '.-filelog(.hgtags)', '--template', '{rev}')
    tip = (
        _hg(repo_dir, 'log', '-r', 'last(parents(.))', '--template', '{rev}')
        if not tag_commits
        else info.project_revision
    )
    info.previous_tag = _hg(repo_dir, 'log', '-r', tip, '--template', '{latesttag}')
    info.project_version = _hg(
        repo_dir, 'log', '-r', tip, '--template', "{ ifeq(changessincelatesttag, 0, latesttag, 'r{rev}') }"
    )
    if info.previous_tag == info.project_version:
        info.tag = info.previous_tag
        info.previous_tag = _hg(repo_dir, 'log', '-r', f'last(parents({tip}))', '--template', '{latesttag}')
    info.previous_revision = _hg(repo_dir, 'log', '-r', info.previous_tag, '--template', '{rev}')
    return info


def set_info_file(info: RepoInfo, file_path: str) -> None:
    """Update the per file repository information for ``file_path`` in place."""
    if info.repo_type == 'git':
        file_dir = file_path.rsplit('/', 1)[0] if '/' in file_path else file_path
        name = file_path.rsplit('/', 1)[-1]
        info.file_author = _git(file_dir, 'log', '--max-count=1', '--format=%an', '--', name)
        info.file_timestamp = _git(file_dir, 'log', '--max-count=1', '--format=%at', '--', name)
        info.file_hash = _git(file_dir, 'log', '--max-count=1', '--format=%H', '--', name)
        info.file_revision = _git(file_dir, 'rev-list', '--count', info.file_hash) if info.file_hash else ''
        info.file_abbreviated_hash = _git(file_dir, 'log', '--max-count=1', '--abbrev=7', '--format=%h', '--', name)
    elif info.repo_type == 'svn':
        svninfo = _svn('info', file_path)
        info.file_author = ''
        info.file_timestamp = ''
        info.file_revision = ''
        info.file_hash = ''
        info.file_abbreviated_hash = ''
        if svninfo:
            for line in svninfo.splitlines():
                if line.startswith('Last Changed Author:'):
                    info.file_author = line.split(None, 3)[-1]
                elif line.startswith('Last Changed Date:'):
                    parts = line.split()
                    info.file_timestamp = _strtotime(' '.join(parts[3:6]), '%Y-%m-%d %H:%M:%S %z')
                elif line.startswith('Last Changed Rev:'):
                    info.file_revision = line.rsplit(None, 1)[-1]
                elif line.startswith('Checksum:'):
                    info.file_hash = line.split(None, 1)[1]
                    info.file_abbreviated_hash = info.file_hash[:7]
    elif info.repo_type == 'hg':
        info.file_author = _hg(info.repo_dir, 'log', '--limit', '1', '--template', '{author}', file_path)
        info.file_timestamp = _hg(info.repo_dir, 'log', '--limit', '1', '--template', '{date}', file_path).split('.')[0]
        info.file_revision = _hg(info.repo_dir, 'log', '--limit', '1', '--template', '{rev}', file_path)
        info.file_hash = _hg(info.repo_dir, 'log', '--limit', '1', '--template', '{node}', file_path)
        info.file_abbreviated_hash = _hg(info.repo_dir, 'log', '--limit', '1', '--template', '{node|short}', file_path)
    if info.file_timestamp:
        info.file_date_iso = _timestamp_format(info.file_timestamp, '%Y-%m-%dT%H:%M:%SZ')
        info.file_date_integer = _timestamp_format(info.file_timestamp, '%Y%m%d%H%M%S')


def _strtotime(value: str, pattern: str) -> str:
    """Parse a datetime string into a POSIX timestamp, returning '' on failure."""
    try:
        return str(int(datetime.datetime.strptime(value, pattern).timestamp()))
    except ValueError:
        return ''


def detect_repository_type(topdir: str) -> str:
    """Detect the repository type of a checkout directory."""
    if os.path.isdir(os.path.join(topdir, '.git')):
        return 'git'
    if os.path.isdir(os.path.join(topdir, '.svn')):
        return 'svn'
    if os.path.isdir(os.path.join(topdir, '.hg')):
        return 'hg'
    raise SystemExit(f'No Git, SVN, or Hg checkout found in "{topdir}".')
