"""External repository checkout handling (git, svn, hg and zip archives)."""

import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from wowpack.pkgmeta import External
from wowpack.vcsinfo import RepoInfo, set_info_git, set_info_hg, set_info_svn


class ExternalError(Exception):
    """Raised when an external checkout fails."""


def retry_command(args: list[str], *, attempts: int = 10, delay: int = 3) -> None:
    """Run a command, retrying up to ``attempts`` times like the shell packager."""
    result_code = 1
    for count in range(1, attempts + 1):
        result = subprocess.run(args, check=False)
        if result.returncode == 0:
            return
        result_code = result.returncode
        if count < attempts:
            print(f'\033[01;31mRetrying ({count}/{attempts})\033[0m', file=sys.stderr)
            time.sleep(delay)
    raise ExternalError(f'Command failed after {attempts} attempts: {" ".join(args)} (exit {result_code})')


def normalize_external_url(url: str) -> tuple[str, str, str, str]:
    """Clean an external URL and derive its type, slug and sub path.

    Returns ``(url, external_type, slug, path)``.
    """
    url = re.sub(r'#.*$', '', url).rstrip().rstrip('/')
    external_type = ''
    slug = ''
    path = ''
    # Convert old curse repo urls.
    if 'git.curseforge.com' in url or 'git.wowace.com' in url:
        external_type = 'git'
        url = re.sub(r'/mainline\.git$', '', url)
        url = 'https://repos' + re.sub(r'^.*://git', '', url)
    elif 'svn.curseforge.com' in url or 'svn.wowace.com' in url:
        external_type = 'svn'
        url = url.replace('/mainline', '')
        url = 'https://repos' + re.sub(r'^.*://svn', '', url)
    elif 'hg.curseforge.com' in url or 'hg.wowace.com' in url:
        external_type = 'hg'
        url = re.sub(r'/mainline$', '', url)
        url = 'https://repos' + re.sub(r'^.*://hg', '', url)
    elif url.startswith('svn:'):
        external_type = 'svn'
    elif re.search(r'\.zip(\?.*)?$', url):
        external_type = 'zip'
    else:
        external_type = 'git'

    if url.startswith(('https://repos.curseforge.com/wow/', 'https://repos.wowace.com/wow/')):
        slug = url.split('/wow/', 1)[1].split('/', 1)[0]
        svn_path = url.split(f'/wow/{slug}/', 1)[1] if f'/wow/{slug}/' in url else ''
        if svn_path.startswith('trunk'):
            external_type = 'svn'
        elif svn_path.startswith('tags/'):
            external_type = 'svn'
            tag = svn_path[len('tags/') :].split('/', 1)[0]
            rest = svn_path[len(f'tags/{tag}') :]
            url = re.sub(r'/tags.*$', '', url) + '/trunk' + rest

    if external_type == 'git' and slug and f'/{slug}/' in url:
        # CF: https://repos.curseforge.com/wow/libdothings-1-0/LibDoThings-1.0
        path = url.split(f'/{slug}/', 1)[1]
        url = url.rsplit(f'/{path}', 1)[0]
    elif external_type == 'git' and url.startswith('https://github.com/') and len(url.split('/')) > 5:
        # GitHub: https://github.com/nebularg/LibDoThings-1.0.git/LibDoThings-1.0
        parts = url.split('/')
        path = '/'.join(parts[5:])
        url = '/'.join(parts[:5])
    return url, external_type, slug, path


def _checkout_git(
    checkout_dir: str,
    url: str,
    tag: str | None,
    checkout_type: str,
    print_fn: Callable[[str], None],
) -> RepoInfo:
    if not tag:
        print_fn(f'Fetching latest version of external {url}')
        retry_command(['git', 'clone', '-q', '--depth', '1', url, checkout_dir])
    elif tag != 'latest' and checkout_type == 'commit':
        print_fn(f'Fetching commit "{tag}" from external {url}')
        retry_command(['git', 'clone', '-q', url, checkout_dir])
        retry_command(['git', '-C', checkout_dir, 'checkout', '-q', tag], attempts=1)
    elif tag != 'latest':
        print_fn(f'Fetching {checkout_type} "{tag}" from external {url}')
        retry_command(
            [
                'git',
                '-c',
                'advice.detachedHead=false',
                'clone',
                '-q',
                '--depth',
                '1',
                '--branch',
                tag,
                url,
                checkout_dir,
            ]
        )
    else:
        retry_command(['git', 'clone', '-q', '--depth', '50', url, checkout_dir])
        result = subprocess.run(
            [
                'git',
                '-C',
                checkout_dir,
                'for-each-ref',
                'refs/tags',
                '--sort=-creatordate',
                '--format=%(refname:short)',
                '--count=1',
            ],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            check=False,
        )
        latest = result.stdout.strip()
        if latest:
            print_fn(f'Fetching tag "{latest}" from external {url}')
            retry_command(['git', '-C', checkout_dir, 'checkout', '-q', latest], attempts=1)
        else:
            print_fn(f'Fetching latest version of external {url}')
    retry_command(['git', '-C', checkout_dir, 'submodule', '-q', 'update', '--init', '--recursive'], attempts=1)
    info = set_info_git(checkout_dir)
    describe = subprocess.run(
        ['git', '-C', checkout_dir, 'describe', '--always', '--tags', '--abbrev=7', '--long'],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    print_fn(f'Checked out {describe.stdout.strip() or info.project_abbreviated_hash}')
    return info


def _svn_checkout_with_retry(target_url: str, checkout_dir: str, print_fn: Callable[[str], None]) -> None:
    result_code = 1
    for count in range(1, 6):
        result = subprocess.run(['svn', 'checkout', '-q', target_url, checkout_dir, '--force'], check=False)
        if result.returncode == 0:
            result_code = 0
            break
        if count < 5:
            # An aborted checkout can leave a .svn directory with a locked state.
            print_fn(f'\033[01;31mRetrying ({count}/5)\033[0m')
            shutil.rmtree(checkout_dir, ignore_errors=True)
            time.sleep(3)
    if result_code != 0:
        raise ExternalError(f'svn checkout failed: {target_url}')


def _svn_latest_tag(tag_url: str) -> str:
    result = subprocess.run(
        ['svn', 'log', '--verbose', '--limit', '1', tag_url],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    match = re.search(r'^   A /tags/([^/\s]+)', result.stdout, re.MULTILINE)
    return match.group(1) if match else ''


def _checkout_svn(
    checkout_dir: str,
    url: str,
    tag: str | None,
    print_fn: Callable[[str], None],
) -> tuple[RepoInfo, str, str]:
    """Checkout an SVN external; returns ``(info, svn_root_url, svn_subdir)``."""
    if url.endswith('/trunk'):
        trunk_url = url
        subdir = ''
    else:
        trunk_url = re.sub(r'/trunk/.*$', '/trunk', url)
        subdir = url[len(trunk_url) + 1 :]
    root_url = trunk_url

    if not tag:
        print_fn(f'Fetching latest version of external {url}')
        _svn_checkout_with_retry(url, checkout_dir, print_fn)
    else:
        tag_url = trunk_url.removesuffix('/trunk') + '/tags'
        if tag == 'latest':
            tag = _svn_latest_tag(tag_url)
            if not tag:
                print_fn(f'No tags found in {tag_url}')
                print_fn(f'Fetching latest version of external {url}')
                _svn_checkout_with_retry(url, checkout_dir, print_fn)
                info = set_info_svn(checkout_dir)
                print_fn(f'Checked out r{info.project_revision}')
                return info, root_url, subdir
        fetch_url = f'{tag_url}/{tag}'
        root_url = fetch_url
        if subdir:
            fetch_url = f'{fetch_url}/{subdir}'
        print_fn(f'Fetching tag "{tag}" from external {fetch_url}')
        _svn_checkout_with_retry(fetch_url, checkout_dir, print_fn)

    info = set_info_svn(checkout_dir)
    print_fn(f'Checked out r{info.project_revision}')
    return info, root_url, subdir


def _svn_cat_optional(url: str, path: str) -> None:
    """Fetch a file from SVN; a missing file is not an error."""
    result = subprocess.run(
        ['svn', 'cat', url],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    if result.returncode != 0:
        # 160013 is "path not found".
        if '160013' not in result.stderr:
            print(result.stderr, file=sys.stderr)
            raise ExternalError(f'svn cat failed: {url}')
        return
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(result.stdout)


def _checkout_hg(
    checkout_dir: str,
    url: str,
    tag: str | None,
    print_fn: Callable[[str], None],
) -> RepoInfo:
    if not tag:
        print_fn(f'Fetching latest version of external {url}')
        retry_command(['hg', 'clone', '-q', url, checkout_dir])
    elif tag != 'latest':
        print_fn(f'Fetching {tag} from external {url}')
        retry_command(['hg', 'clone', '-q', '--updaterev', tag, url, checkout_dir])
    else:
        retry_command(['hg', 'clone', '-q', url, checkout_dir])
        result = subprocess.run(
            ['hg', '--cwd', checkout_dir, 'log', '-r', '.', '--template', '{latesttag}'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            check=False,
        )
        latest = result.stdout.strip()
        if latest:
            print_fn(f'Fetching tag "{latest}" from external {url}')
            retry_command(['hg', '--cwd', checkout_dir, 'update', '-q', latest], attempts=1)
        else:
            print_fn(f'Fetching latest version of external {url}')
    info = set_info_hg(checkout_dir)
    print_fn(f'Checked out r{info.project_revision}')
    return info


def _checkout_zip(checkout_dir: str, url: str, print_fn: Callable[[str], None]) -> str:
    """Download and extract a zip external; returns the lone top level directory name."""
    print_fn(f'Fetching archive {url}')
    zip_file = checkout_dir + '.zip'
    request = urllib.request.Request(url, headers={'User-Agent': 'wowpack'})
    with urllib.request.urlopen(request) as response, open(zip_file, 'wb') as handle:
        handle.write(response.read())
    try:
        with zipfile.ZipFile(zip_file) as archive:
            archive.extractall(checkout_dir)
    finally:
        os.remove(zip_file)
    entries = os.listdir(checkout_dir)
    zip_root = ''
    if len(entries) == 1 and os.path.isdir(os.path.join(checkout_dir, entries[0])):
        zip_root = entries[0]
    file_count = sum(len(files) for _, _, files in os.walk(checkout_dir))
    print_fn(f'Extracted {file_count} files')
    return zip_root


def checkout_external(
    external: External,
    pkgdir: str,
    package: str,
    relations: dict[str, str],
    ending: str = 'dos',
) -> tuple[list[str], str]:
    """Checkout one external into ``pkgdir`` and copy its files.

    Returns ``(log_lines, nolib_exclude)``; raises on failure.
    """
    # Imported here to avoid a circular import with the packager pipeline.
    from wowpack.packager import CopyContext, copy_directory_tree
    from wowpack.pkgmeta import build_vcs_patterns, parse_pkgmeta

    external_dir = external.dir
    url, external_type, slug, external_path = normalize_external_url(external.url)
    if external.type:
        external_type = external.type
    tag = external.tag
    checkout_type = external.checkout_type

    lines: list[str] = []

    def print_fn(message: str) -> None:
        lines.append(message)

    print_fn(f'Fetching external: {external_dir}')
    if external_type == 'git' and not shutil.which('git'):
        raise ExternalError(f'"{url}" is a git repository, but git is not available.')
    if external_type == 'svn' and not shutil.which('svn'):
        raise ExternalError(f'"{url}" is a subversion repository, but svn is not available.')
    if external_type == 'hg' and not shutil.which('hg'):
        raise ExternalError(f'"{url}" is a mercurial repository, but hg is not available.')

    if slug:
        relations[slug.lower()] = 'embeddedLibrary'

    checkout_dir = os.path.join(pkgdir, *external_dir.split('/'), '.checkout')
    shutil.rmtree(checkout_dir, ignore_errors=True)
    os.makedirs(checkout_dir)
    external_pkgmeta = os.path.join(checkout_dir, '.pkgmeta')
    pkgmeta_path_in_checkout = external_path
    unchanged_extra: list[str] = []

    if external_type == 'git':
        ext_info = _checkout_git(checkout_dir, url, tag, checkout_type, print_fn)
    elif external_type == 'svn':
        ext_info, svn_root_url, svn_subdir = _checkout_svn(checkout_dir, url, tag, print_fn)
        # A checkout of a subdirectory leaves the .pkgmeta in the root behind, so fetch it.
        if '/trunk/' in url and not os.path.isfile(external_pkgmeta):
            _svn_cat_optional(f'{svn_root_url}/.pkgmeta', external_pkgmeta)
            pkgmeta_path_in_checkout = f'{svn_subdir}/{external_path}' if external_path else svn_subdir
    elif external_type == 'hg':
        ext_info = _checkout_hg(checkout_dir, url, tag, print_fn)
    elif external_type == 'zip':
        zip_root = _checkout_zip(checkout_dir, url, print_fn)
        if zip_root:
            external_path = f'{zip_root}/{external_path}' if external_path else zip_root
        # An archive is used as it is, so copy all of its files without processing them.
        unchanged_extra.append(f'{external_dir}/*')
        ext_info = RepoInfo(repo_dir=checkout_dir)
    else:
        raise ExternalError(f'Unknown external: {url}')

    ignore: list[str] = []
    unchanged: list[str] = []
    if external_type != 'zip' and os.path.isfile(external_pkgmeta):
        external_meta = parse_pkgmeta(external_pkgmeta)
        ignore, unchanged = build_vcs_patterns(
            external_meta,
            pkgmeta_dir=checkout_dir,
            copy_path=external_dir,
            sub_path=pkgmeta_path_in_checkout,
        )
    if unchanged_extra:
        unchanged = unchanged + unchanged_extra

    source_dir = checkout_dir
    if external_path:
        print_fn(f'Changing to /{external_path}')
        source_dir = os.path.join(checkout_dir, *external_path.split('/'))
        if not os.path.isdir(source_dir):
            raise ExternalError('ERROR! Root directory set by "path" does not exist.')

    copy_directory_tree(
        CopyContext(package=package, pkgdir=pkgdir, ending=ending),
        ext_info,
        source_dir,
        os.path.join(pkgdir, *external_dir.split('/')),
        debug=True,
        nolib=True,
        do_not_package=True,
        external=True,
        ignored_patterns=ignore,
        unchanged_patterns=unchanged,
        print_fn=print_fn,
    )
    shutil.rmtree(checkout_dir, ignore_errors=True)
    return lines, f'{pkgdir}/{external_dir}/*'


def run_externals(
    externals: list[External],
    pkgdir: str,
    package: str,
    relations: dict[str, str],
    nolib_exclude: list[str],
    on_output: Callable[[str, list[str], bool], None],
    ending: str = 'dos',
) -> bool:
    """Checkout all externals in parallel; returns ``True`` when all succeeded."""
    if not externals:
        return True

    def worker(external: External) -> tuple[str, list[str], bool]:
        try:
            lines, exclude = checkout_external(external, pkgdir, package, relations, ending)
            nolib_exclude.append(exclude)
            return external.dir, lines, True
        except Exception as error:
            lines = [str(error)]
            return external.dir, lines, False

    all_ok = True
    with ThreadPoolExecutor(max_workers=max(1, len(externals))) as executor:
        futures = [executor.submit(worker, external) for external in externals]
        for future in futures:
            name, lines, ok = future.result()
            on_output(name, lines, ok)
            if not ok:
                all_ok = False
    return all_ok
