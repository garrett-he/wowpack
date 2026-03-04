"""The main packaging pipeline."""

import fnmatch
import os
import re
import shutil
import subprocess
import sys
import zipfile as zipmodule
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import requests

from wowpack import changelog as changelog_module
from wowpack.filters import (
    do_not_package_filter,
    filename_filter,
    line_ending_filter,
    localization_filter,
    lua_filter,
    toc_filter,
    toc_interface_filter,
    vcs_filter,
    xml_filter,
)
from wowpack.flavors import interface_to_version, toc_to_type
from wowpack.pkgmeta import PkgMeta, build_vcs_patterns, parse_pkgmeta
from wowpack.toc import (
    find_package_name,
    parse_toc_interface,
    read_toc_text,
    toc_candidate_names,
    toc_title,
    toc_values_exact,
)
from wowpack.vcsinfo import RepoInfo, detect_repository_type, set_info_file, set_info_git, set_info_hg, set_info_svn

KEYWORD_EXTENSIONS = ('*.lua', '*.md', '*.toc', '*.txt', '*.xml')
VERSION_KEYWORD_RE = re.compile(r'@(non-)?version-(retail|classic|vanilla|bcc|wrath|cata|mists|titan|forever)@')
EMBEDDED_SLUG_RE = re.compile(r'@curseforge-project-slug[ \t]*:[ \t]*[^@]+@', re.IGNORECASE)

TOC_FILTER_KEYWORDS = (
    'retail',
    'version-retail',
    'version-classic',
    'version-vanilla',
    'version-bcc',
    'version-wrath',
    'version-cata',
    'version-mists',
    'version-titan',
    'version-forever',
)

SPLIT_SUFFIX = {
    'retail': '_Mainline',
    'classic': '_Vanilla',
    'bcc': '_TBC',
    'wrath': '_Wrath',
    'cata': '_Cata',
    'mists': '_Mists',
    'forever': '_Camelot',
}


class SkipPackaging(Exception):  # noqa: N818
    """Raised when CI conditions indicate the package should not be built."""


@dataclass
class Options:
    """Command line options for the packager."""

    skip_copying: bool = False
    skip_zipfile: bool = False
    skip_externals: bool = False
    skip_localization: bool = False
    skip_cf_upload: bool = False
    skip_upload: bool = False
    unix_line_endings: bool = False
    overwrite: bool = False
    nolib: bool = False
    split: bool = False
    topdir: str = ''
    releasedir: str = ''
    slug: str = ''
    addonid: str = ''
    wagoid: str = ''
    game_version: str = ''
    game_type: str = ''
    game_type_version: dict[str, str] = field(default_factory=dict)
    game_type_interface: dict[str, str] = field(default_factory=dict)
    pkgmeta_file: str = ''
    file_template: str = '{package-name}-{project-version}{nolib}{classic}'
    label_template: str = '{project-version}{classic}{nolib}'


@dataclass
class CopyContext:
    """Shared state used while copying files."""

    package: str = ''
    pkgdir: str = ''
    ending: str = 'dos'
    split: bool = False
    game_type: str = ''
    relations: dict[str, str] = field(default_factory=dict)
    toc_interfaces: dict[str, str] = field(default_factory=dict)
    toc_root_interface: dict[str, str] = field(default_factory=dict)
    toc_typed: dict[str, dict[str, str]] = field(default_factory=dict)
    localization_fetch: Callable[[str], str] | None = None


def match_pattern(name: str, patterns: list[str] | tuple[str, ...]) -> bool:
    """Check whether ``name`` matches one of the shell wildcard patterns."""
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def _version_sort_desc(versions: list[str]) -> list[str]:
    def key(version: str) -> tuple[int, ...]:
        parts = re.findall(r'\d+', version)
        return tuple(int(part) for part in parts) if parts else (0,)

    return sorted(set(versions), key=key, reverse=True)


def _walk_files(srcdir: str, destdir: str) -> Iterator[str]:
    """Yield relative posix file paths under ``srcdir``, pruning dot entries and the destination."""
    dest_rel = ''
    try:
        candidate = os.path.relpath(destdir, srcdir).replace(os.sep, '/')
    except ValueError:
        candidate = None
    if candidate and candidate != '..' and not candidate.startswith('../'):
        dest_rel = candidate
    for root, dirs, files in os.walk(srcdir):
        rel_root = os.path.relpath(root, srcdir).replace(os.sep, '/')
        if rel_root == '.':
            rel_root = ''
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        if dest_rel and (not rel_root or dest_rel == rel_root or dest_rel.startswith(f'{rel_root}/')):
            # Prune the destination directory if it is a subdirectory of the source directory.
            first = dest_rel.split('/', 1)[0]
            dirs[:] = [d for d in dirs if d != first]
        for name in sorted(files):
            if name.startswith('.'):
                continue
            yield f'{rel_root}/{name}' if rel_root else name


def _write_text(path: str, text: str) -> None:
    with open(path, 'w', encoding='utf-8', errors='surrogateescape', newline='') as handle:
        handle.write(text)


def _read_text(path: str) -> str:
    with open(path, encoding='utf-8', errors='surrogateescape') as handle:
        return handle.read()


def _apply_localization(ctx: CopyContext, text: str) -> str:
    def fetch(query: str) -> str:
        assert ctx.localization_fetch is not None
        return ctx.localization_fetch(query)

    return localization_filter(text, fetch, active=ctx.localization_fetch is not None)


def copy_directory_tree(
    ctx: CopyContext,
    info: RepoInfo,
    srcdir: str,
    destdir: str,
    *,
    alpha: bool = False,
    debug: bool = False,
    localization: bool = False,
    nolib: bool = False,
    do_not_package: bool = False,
    external: bool = False,
    split: bool = False,
    gametype: str = '',
    ignored_patterns: list[str] | tuple[str, ...] = (),
    unchanged_patterns: list[str] | tuple[str, ...] = (),
    print_fn: Callable[[str], None] = print,
) -> None:
    """Copy files from the source directory into the destination, applying all filters."""
    print_fn(f'Copying files into {destdir}:')
    os.makedirs(destdir, exist_ok=True)
    # Prefix external files with the relative pkgdir path for pattern matching.
    prefix = ''
    try:
        rel = os.path.relpath(destdir, ctx.pkgdir).replace(os.sep, '/') if ctx.pkgdir else ''
        if rel and rel not in ('.', '..') and not rel.startswith('../'):
            prefix = rel + '/'
    except ValueError:
        prefix = ''

    for file in _walk_files(srcdir, destdir):
        source_file = os.path.join(srcdir, *file.split('/'))
        if not os.path.isfile(source_file):
            continue
        check_file = prefix + file
        if match_pattern(check_file, ignored_patterns):
            print_fn(f'  Ignoring: {file}')
            continue
        only_copy = match_pattern(check_file, unchanged_patterns)
        subdir = os.path.dirname(file)
        if subdir:
            os.makedirs(os.path.join(destdir, *subdir.split('/')), exist_ok=True)

        external_slug = ''
        if not external and file.endswith('.lua'):
            # Check for marked hard embedded libraries.
            head = _read_text(source_file)
            slug_match = EMBEDDED_SLUG_RE.search(head)
            if slug_match:
                slug = re.sub(r'[ \t@]', '', slug_match.group(0)).rsplit(':', 1)[-1]
                if slug and slug.lower() != ctx.package.lower():
                    ctx.relations[slug.lower()] = 'embeddedLibrary'
                    external_slug = slug

        if only_copy or not match_pattern(file, KEYWORD_EXTENSIONS):
            note = f' (embedded: {external_slug})' if external_slug else ''
            print_fn(f'  Copying: {file} (unchanged){note}')
            shutil.copyfile(source_file, os.path.join(destdir, *file.split('/')))
            continue

        print_fn(f'  Copying: {file}' + (f' (embedded: {external_slug})' if external_slug else ''))
        text = _read_text(source_file)

        # Make sure we're not causing any surprises.
        if (
            not gametype
            and (file.endswith('.lua') or file.endswith('.xml') or (not external and file.endswith('.toc')))
            and VERSION_KEYWORD_RE.search(text)
        ):
            print('    Error! Build type version keywords are not allowed in a multi-version build.', file=sys.stderr)
            print(
                '           These should be replaced with lua conditional statements and/or TOC loading conditions:',
                file=sys.stderr,
            )
            for lineno, line in enumerate(text.splitlines(), start=1):
                if VERSION_KEYWORD_RE.search(line):
                    print(f'             {lineno}: {line}', file=sys.stderr)
            print('           See https://warcraft.wiki.gg/wiki/WOW_PROJECT_ID', file=sys.stderr)
            print('           See https://warcraft.wiki.gg/wiki/TOC_format', file=sys.stderr)
            raise SystemExit(1)

        # Set version control values for the file, then replace repository keywords.
        set_info_file(info, source_file)
        text = vcs_filter(text, info)

        is_project_toc = file.endswith('.toc') and source_file in ctx.toc_interfaces
        if file.endswith('.lua'):
            if do_not_package:
                text = do_not_package_filter(text, 'lua')
            if debug:
                text = lua_filter(text, 'debug')
            if alpha:
                text = lua_filter(text, 'alpha')
            if gametype:
                text = _apply_lua_version_filters(text, gametype)
            if localization and '@localization' in text:
                text = _apply_localization(ctx, text)
        elif file.endswith('.xml'):
            if do_not_package:
                text = do_not_package_filter(text, 'xml')
            if nolib:
                text = xml_filter(text, 'no-lib-strip')
            if debug:
                text = xml_filter(text, 'debug')
            if alpha:
                text = xml_filter(text, 'alpha')
            if gametype:
                text = _apply_xml_version_filters(text, gametype)
        elif file.endswith('.toc') and is_project_toc:
            text = _process_project_toc(
                ctx, text, source_file, alpha=alpha, nolib=nolib, gametype=gametype, split=split
            )
            if localization and '@localization' in text:
                text = _apply_localization(ctx, text)

        text = line_ending_filter(text, ctx.ending)
        _write_text(os.path.join(destdir, *file.split('/')), text)

        # Create game type specific TOCs.
        if split and is_project_toc:
            _create_split_tocs(ctx, info, source_file, file, destdir, alpha=alpha, nolib=nolib, print_fn=print_fn)


def _apply_lua_version_filters(text: str, gametype: str) -> str:
    if gametype != 'retail':
        text = lua_filter(text, 'version-retail')
        text = lua_filter(text, 'retail')
    if gametype != 'classic':
        text = lua_filter(text, 'version-classic')
        text = lua_filter(text, 'version-vanilla')
    for keyword in ('bcc', 'wrath', 'cata', 'mists', 'titan', 'forever'):
        if gametype != keyword:
            text = lua_filter(text, f'version-{keyword}')
    return text


def _apply_xml_version_filters(text: str, gametype: str) -> str:
    if gametype != 'retail':
        text = xml_filter(text, 'version-retail')
        text = xml_filter(text, 'retail')
    if gametype != 'classic':
        text = xml_filter(text, 'version-classic')
        text = xml_filter(text, 'version-vanilla')
    for keyword in ('bcc', 'wrath', 'cata', 'mists', 'titan', 'forever'):
        if gametype != keyword:
            text = xml_filter(text, f'version-{keyword}')
    return text


def _is_toc_multiple_types(toc_version: str) -> bool:
    return len({toc_to_type(version) for version in toc_version.split(',')}) > 1


def _process_project_toc(
    ctx: CopyContext,
    text: str,
    source_file: str,
    *,
    alpha: bool,
    nolib: bool,
    gametype: str,
    split: bool,
) -> str:
    text = do_not_package_filter(text, 'toc')
    if nolib:
        # Leave the tokens in the file normally.
        text = toc_filter(text, 'no-lib-strip', remove=True)
    text = toc_filter(text, 'debug', remove=True)
    text = toc_filter(text, 'alpha', remove=alpha)
    file_gametype = gametype
    root_interface = ctx.toc_root_interface.get(source_file, '')
    if not file_gametype and split and root_interface and not _is_toc_multiple_types(root_interface):
        file_gametype = toc_to_type(root_interface.split(':')[0])
    if file_gametype:
        for keyword in TOC_FILTER_KEYWORDS:
            base = keyword.replace('version-', '')
            if base == 'vanilla':
                base = 'classic'
            text = toc_filter(text, keyword, remove=file_gametype != base)
        toc_version = ctx.toc_typed.get(source_file, {}).get(file_gametype, '')
    else:
        toc_version = ''
    text = toc_interface_filter(text, toc_version, root_interface, split=split)
    return text


def _create_split_tocs(
    ctx: CopyContext,
    info: RepoInfo,
    source_file: str,
    file: str,
    destdir: str,
    *,
    alpha: bool,
    nolib: bool,
    print_fn: Callable[[str], None],
) -> None:
    typed = ctx.toc_typed.get(source_file, {})
    root_toc_version = ctx.toc_root_interface.get(source_file, '')
    for game_type, toc_version in typed.items():
        new_file = file[:-4]
        suffix = SPLIT_SUFFIX.get(game_type)
        if suffix is not None:
            new_file += suffix + '.toc'
        print_fn(f'    Creating {new_file} [{toc_version.replace(":", ", ")}]')
        text = _read_text(source_file)
        text = vcs_filter(text, info)
        text = do_not_package_filter(text, 'toc')
        if nolib:
            text = toc_filter(text, 'no-lib-strip', remove=True)
        text = toc_filter(text, 'debug', remove=True)
        text = toc_filter(text, 'alpha', remove=alpha)
        for keyword in TOC_FILTER_KEYWORDS:
            base = keyword.replace('version-', '')
            if base == 'vanilla':
                base = 'classic'
            text = toc_filter(text, keyword, remove=game_type != base)
        text = toc_interface_filter(text, toc_version, root_toc_version, split=True)
        text = line_ending_filter(text, ctx.ending)
        _write_text(os.path.join(destdir, *new_file.split('/')), text)

    if not root_toc_version:
        print_fn(f'    Removing {file} (no base interface)')
        os.remove(os.path.join(destdir, *file.split('/')))


class Packager:
    """The packaging pipeline."""

    def __init__(self, options: Options) -> None:
        """Prepare pipeline state from the command line options."""
        self.opts = options
        self.ending = 'unix' if options.unix_line_endings else 'dos'
        self.cf_token = ''
        self.github_token = ''
        self.wowi_token = ''
        self.wago_token = ''
        self.info: RepoInfo | None = None
        self.meta = PkgMeta()
        self.package = ''
        self.project = ''
        self.changelog = ''
        self.manual_changelog = False
        self.changelog_markup = 'text'
        self.changelog_path = ''
        self.wowi_markup = 'bbcode'
        self.relations: dict[str, str] = {}
        self.ignore: list[str] = []
        self.unchanged: list[str] = []
        self.nolib_exclude: list[str] = []
        self.toc_paths: list[str] = []
        self.toc_interfaces: dict[str, str] = {}
        self.toc_root_interface: dict[str, str] = {}
        self.toc_typed: dict[str, dict[str, str]] = {}
        self.game_type_version: dict[str, str] = {}
        self.game_type_interface: dict[str, str] = {}
        self.game_version = ''
        self.zip_root_dirs: list[str] = []

    # -- Environment helpers -------------------------------------------------

    def _ci_checks(self, topdir: str) -> None:
        """Replicate the Travis and GitHub Actions skip logic."""
        if os.environ.get('TRAVIS'):
            if os.environ.get('TRAVIS_PULL_REQUEST') != 'false':
                raise SkipPackaging('Not packaging pull request.')
            if not os.environ.get('TRAVIS_TAG'):
                check_tag = _git(topdir, 'tag', '--points-at', 'HEAD')
                if check_tag:
                    raise SkipPackaging(f'Found future tag "{check_tag}", not packaging.')
            branch = os.environ.get('TRAVIS_BRANCH', '')
            if branch not in ('master', 'classic', 'develop'):
                raise SkipPackaging(f'Not packaging "{branch}".')
        if (
            os.environ.get('GITHUB_ACTIONS')
            and os.environ.get('GITHUB_EVENT_NAME') == 'push'
            and os.environ.get('GITHUB_REF', '').startswith('refs/heads')
        ):
            check_tag = _git(topdir, 'tag', '--points-at', 'HEAD')
            if check_tag:
                raise SkipPackaging(f'Found future tag "{check_tag}", not packaging.')

    def _load_tokens(self, topdir: str) -> None:
        """Load upload secrets from .env files and environment variables."""
        env: dict[str, str] = {}
        for env_file in (os.path.join(topdir, '.env'), '.env'):
            if os.path.isfile(env_file):
                with open(env_file, encoding='utf-8', errors='replace') as handle:
                    for line in handle:
                        match = re.match(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line.rstrip('\n'))
                        if match:
                            env[match.group(1)] = match.group(2).strip().strip('\'"')
                break
        self.cf_token = env.get('cf_token') or os.environ.get('CF_API_TOKEN') or os.environ.get('CF_API_KEY', '')
        self.github_token = (
            env.get('github_token')
            or os.environ.get('GH_API_TOKEN')
            or os.environ.get('GITHUB_API_TOKEN')
            or os.environ.get('GITHUB_OAUTH', '')
        )
        self.wowi_token = env.get('wowi_token') or os.environ.get('WOWI_API_TOKEN', '')
        self.wago_token = env.get('wago_token') or os.environ.get('WAGO_API_TOKEN', '')

    @staticmethod
    def _write_github_outputs(outputs: dict[str, str]) -> None:
        output_file = os.environ.get('GITHUB_OUTPUT')
        if output_file:
            with open(output_file, 'a', encoding='utf-8') as handle:
                for key, value in outputs.items():
                    handle.write(f'{key}={value}\n')

    # -- Pipeline ------------------------------------------------------------

    def run(self) -> int:
        """Run the full packaging pipeline; returns the exit code."""
        opts = self.opts
        topdir = self._resolve_topdir()
        self._ci_checks(topdir)
        self._load_tokens(topdir)

        releasedir = opts.releasedir or os.path.join(topdir, '.release')
        if os.path.isabs(releasedir) or releasedir == topdir or releasedir.startswith(topdir + os.sep):
            pass
        else:
            raise SystemExit(f'The release directory "{releasedir}" must be an absolute path or inside "{topdir}".')
        os.makedirs(releasedir, exist_ok=True)
        topdir = os.path.realpath(topdir)
        releasedir = os.path.realpath(releasedir)

        repo_type = detect_repository_type(topdir)
        print('Reading project repository...')
        if repo_type == 'git':
            info = set_info_git(topdir)
        elif repo_type == 'svn':
            info = set_info_svn(topdir)
        else:
            info = set_info_hg(topdir)
        self.info = info
        print('done\n')

        tag = info.tag
        project_version = info.project_version
        previous_version = info.previous_tag
        project_github_url = ''
        project_github_slug = ''
        if info.repo_url.startswith('https://github.com'):
            project_github_url = info.repo_url.removesuffix('.git')
            project_github_slug = project_github_url.removeprefix('https://github.com/')

        # Automatic file type detection based on CurseForge rules.
        if tag:
            if 'alpha' in tag.lower():
                file_type = 'alpha'
            elif 'beta' in tag.lower():
                file_type = 'beta'
            else:
                file_type = 'release'
        else:
            file_type = 'alpha'

        self._write_github_outputs(
            {
                'project_version': project_version,
                'previous_version': previous_version or '',
                'project_hash': info.project_hash,
                'project_timestamp': info.project_timestamp,
                'release_type': file_type,
            }
        )

        # Process .pkgmeta.
        pkgmeta_file = opts.pkgmeta_file
        if not pkgmeta_file:
            pkgmeta_file = os.path.join(topdir, '.pkgmeta')
            if not os.path.isfile(pkgmeta_file) and os.path.isfile(os.path.join(topdir, 'pkgmeta.yaml')):
                pkgmeta_file = os.path.join(topdir, 'pkgmeta.yaml')
        self.meta = parse_pkgmeta(pkgmeta_file)
        meta = self.meta
        self.package = meta.package or find_package_name(topdir)
        self.project = meta.project
        self.changelog = meta.changelog
        self.manual_changelog = meta.manual_changelog
        self.changelog_markup = meta.changelog_markup
        self.relations = dict(meta.relations)
        split = opts.split or meta.enable_toc_creation
        license_output = meta.license

        # Add untracked/ignored files to the ignore list.
        for path in self._untracked_paths(topdir, repo_type):
            self._vcs_addignore(topdir, path)
        # Add .pkgmeta ignored files to the ignore list.
        ignore, unchanged = build_vcs_patterns(meta, pkgmeta_dir=topdir)
        self.ignore = ignore
        self.unchanged = unchanged

        # Process TOC files.
        self._process_tocs(topdir, file_type, split)
        self._set_build_version()
        if not self.game_version:
            raise SystemExit(
                'There was a problem setting the build version. '
                'Do you have a base "# Interface:" line in your TOC files?'
            )
        if opts.slug == '0':
            opts.slug = ''
        if opts.addonid == '0':
            opts.addonid = ''
        if opts.wagoid == '0':
            opts.wagoid = ''
        slug = opts.slug
        addonid = opts.addonid
        wagoid = opts.wagoid

        project_site = ''
        if re.fullmatch(r'[0-9]+', slug):
            project_site = 'https://wow.curseforge.com'
        self._print_summary(
            package=self.package,
            project_version=project_version,
            previous_version=previous_version,
            file_type=file_type,
            slug=slug,
            addonid=addonid,
            wagoid=wagoid,
            project_github_slug=project_github_slug,
            project_site=project_site,
            topdir=topdir,
            releasedir=releasedir,
        )

        pkgdir = os.path.join(releasedir, self.package)
        if os.path.isdir(pkgdir) and not opts.overwrite:
            shutil.rmtree(pkgdir)
        os.makedirs(pkgdir, exist_ok=True)
        self.zip_root_dirs = [self.package]

        ctx = CopyContext(
            package=self.package,
            pkgdir=pkgdir,
            ending=self.ending,
            split=split,
            game_type=opts.game_type,
            relations=self.relations,
            toc_interfaces=self.toc_interfaces,
            toc_root_interface=self.toc_root_interface,
            toc_typed=self.toc_typed,
        )
        if slug and self.cf_token and project_site:
            ctx.localization_fetch = self._make_localization_fetcher(slug, project_site)
        elif not opts.skip_localization and self._source_has_localization(topdir):
            print('Skipping localization! Missing CurseForge API token and/or project id is invalid.')
            print()

        # Copy files into the package directory.
        if not opts.skip_copying:
            copy_directory_tree(
                ctx,
                info,
                topdir,
                pkgdir,
                alpha=file_type != 'alpha',
                debug=True,
                localization=not opts.skip_localization,
                nolib=opts.nolib,
                do_not_package=True,
                split=split,
                gametype=opts.game_type,
                ignored_patterns=self.ignore,
                unchanged_patterns=self.unchanged,
            )
        # Reset ignore and plain-copy patterns to handle ignoring external paths.
        self.ignore, self.unchanged = build_vcs_patterns(meta, pkgmeta_dir=topdir)

        # Checkout externals.
        if not opts.skip_externals and meta.externals:
            from wowpack.externals import run_externals

            externals = list(meta.externals.values())
            self.nolib_exclude.extend(f'{pkgdir}/{external.dir}/*' for external in externals)

            def on_output(name: str, lines: list[str], ok: bool) -> None:
                if ok:
                    for line in lines:
                        print(line)
                else:
                    for line in lines:
                        print(f'\033[01;31m{line}\033[0m', file=sys.stderr)
                    print(file=sys.stderr)

            if not run_externals(
                externals, pkgdir, self.package, self.relations, self.nolib_exclude, on_output, ending=self.ending
            ):
                print('There was an error fetching externals :(', file=sys.stderr)
                raise SystemExit(1)
            print()

        # Create the changelog.
        wowi_changelog_path = self._create_changelog(
            topdir, pkgdir, releasedir, info, tag, project_version, previous_version, project_github_url, addonid
        )

        # Create a license if not present and .pkgmeta requests one.
        if license_output and not os.path.isfile(os.path.join(topdir, license_output)) and slug:
            print(f'Saving license as {license_output}')
            self._save_license(pkgdir, license_output, slug)

        # Process move-folders actions.
        self._move_folders(releasedir, pkgdir, license_output, opts.overwrite)

        # Create the final zipfile(s).
        archive = ''
        nolib_archive = ''
        archive_version = project_version
        archive_label = ''
        if not opts.skip_zipfile:
            archive, nolib_archive, archive_label, archive_version = self._create_archives(
                releasedir, pkgdir, info, file_type, project_version
            )
            self._write_github_outputs({'archive_path': archive}) if archive else None

        # Deploy the zipfile(s).
        exit_code = 0
        if not opts.skip_upload and archive and os.path.isfile(archive) and os.path.getsize(archive) > 0:
            from wowpack.uploaders import upload_curseforge, upload_github, upload_wago, upload_wowinterface

            if not upload_curseforge(self, releasedir, archive, archive_label, file_type, project_site, slug):
                print('Uploading to CurseForge failed, aborting uploads.', file=sys.stderr)
                raise SystemExit(1)
            if not upload_wowinterface(
                self, releasedir, archive, archive_version, tag, addonid, file_type, wowi_changelog_path
            ):
                exit_code = 1
            if not upload_wago(self, releasedir, archive, archive_label, wagoid, file_type):
                exit_code = 1
            if not upload_github(
                self,
                releasedir,
                archive,
                nolib_archive,
                archive_label,
                tag,
                file_type,
                project_github_slug,
                project_version,
            ):
                exit_code = 1

        print()
        print('Packaging complete.')
        print()
        return exit_code

    # -- Steps ---------------------------------------------------------------

    def _resolve_topdir(self) -> str:
        topdir = self.opts.topdir
        if topdir:
            if not os.path.isdir(topdir):
                raise SystemExit(f'Invalid argument for option "-t" - Directory "{topdir}" does not exist.')
            return topdir
        current = os.getcwd()
        probe = current
        marker = ('.git', '.svn', '.hg')
        while True:
            if any(os.path.isdir(os.path.join(probe, name)) for name in marker):
                return probe
            parent = os.path.dirname(probe)
            if parent == probe:
                raise SystemExit('No Git, SVN, or Hg checkout found.')
            probe = parent

    @staticmethod
    def _untracked_paths(topdir: str, repo_type: str) -> list[str]:
        paths: list[str] = []
        if repo_type == 'git':
            result = subprocess.run(
                ['git', '-C', topdir, 'ls-files', '--others', '--directory'],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                check=False,
            )
            paths = result.stdout.splitlines()
        elif repo_type == 'svn':
            result = subprocess.run(
                ['svn', 'status', '--no-ignore', '--ignore-externals'],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                check=False,
                cwd=topdir,
            )
            for line in result.stdout.splitlines():
                if line and line[0] in '?IX':
                    fields = line.split(None, 1)
                    if len(fields) > 1:
                        paths.append(fields[1].replace('\\', '/'))
        elif repo_type == 'hg':
            result = subprocess.run(
                ['hg', '--cwd', topdir, 'status', '--ignored', '--unknown', '--no-status'],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                check=False,
            )
            paths = result.stdout.splitlines()
        return [path.replace('\\', '/') for path in paths if path]

    def _vcs_addignore(self, topdir: str, path: str) -> None:
        if os.path.isdir(os.path.join(topdir, path.replace('/', os.sep))):
            path += '*'
        # Don't ignore a manual changelog generated for the build.
        if self.changelog and path == self.changelog:
            return
        self.ignore.append(path)

    def _process_tocs(self, topdir: str, file_type: str, split: bool) -> None:
        package = self.package
        game_type = self.opts.game_type
        # Parse the project root TOC files for info first.
        toc_root_paths: dict[str, str] = {}
        for candidate in toc_candidate_names(package):
            toc_path = os.path.join(topdir, candidate)
            if os.path.isfile(toc_path):
                self._set_toc_project_info(toc_path)
                self.toc_paths.append(toc_path)
                toc_root_paths[topdir] = package
        # Try parsing the project addon in move-folders for info next.
        for source, destination in self.meta.root_move_folders.items():
            path = os.path.join(topdir, source)
            if destination == package and path != topdir:
                for candidate in toc_candidate_names(package):
                    toc_path = os.path.join(path, candidate)
                    if os.path.isfile(toc_path):
                        self._set_toc_project_info(toc_path)
        # Parse project TOC files.
        for path, name in toc_root_paths.items():
            for candidate in toc_candidate_names(name):
                toc_path = os.path.join(path, candidate)
                if os.path.isfile(toc_path):
                    self._set_toc_project_info(toc_path)
                    toc_info = parse_toc_interface(toc_path, name, file_type, game_type, split)
                    self.toc_root_interface[toc_path] = toc_info.root_interface
                    self.toc_interfaces[toc_path] = ':'.join(toc_info.game_type_interface_all.values())
                    self.toc_typed[toc_path] = dict(toc_info.game_type_interface)
                    if toc_path not in self.toc_paths:
                        self.toc_paths.append(toc_path)

        if not self.toc_interfaces:
            raise SystemExit(
                'Could not find an addon TOC file. In another directory? '
                "Make sure it matches the 'package-as' in .pkgmeta"
            )
        if split and ':' not in ''.join(self.toc_interfaces.values()):
            print(
                'Creating TOC files is enabled but there is only one TOC interface version per file?', file=sys.stderr
            )
            for path in self.toc_paths:
                if path in self.toc_interfaces:
                    print(f'  {os.path.relpath(path, topdir)} [{self.toc_interfaces[path]}]', file=sys.stderr)
            raise SystemExit(1)

    def _set_toc_project_info(self, toc_path: str) -> None:
        toc_text = read_toc_text(toc_path)
        if not self.project:
            self.project = toc_title(toc_text)
        if not self.opts.slug:
            self.opts.slug = toc_values_exact(toc_text, 'X-Curse-Project-ID')
        if not self.opts.addonid:
            self.opts.addonid = toc_values_exact(toc_text, 'X-WoWI-ID')
        if not self.opts.wagoid:
            self.opts.wagoid = toc_values_exact(toc_text, 'X-Wago-ID')

    def _set_build_version(self) -> None:
        if self.opts.game_type_version:
            # Game versions were set explicitly via the command line.
            self.game_type_version = dict(self.opts.game_type_version)
            self.game_type_interface = dict(self.opts.game_type_interface)
        if not self.opts.game_version:
            for path in self.toc_paths:
                if not self.opts.split and not self.opts.game_type:
                    toc_version = self.toc_root_interface.get(path, '')
                else:
                    toc_version = self.toc_interfaces.get(path, '')
                for interface in filter(None, toc_version.split(':')):
                    toc_game_type = toc_to_type(interface)
                    if not self.opts.game_type or self.opts.game_type == toc_game_type:
                        interfaces = self.game_type_interface.setdefault(toc_game_type, '')
                        versions = self.game_type_version.setdefault(toc_game_type, '')
                        if f':{interface}:' not in f':{interfaces}:':
                            version = interface_to_version(interface)
                            self.game_type_interface[toc_game_type] = (
                                f'{interfaces}:{interface}' if interfaces else interface
                            )
                            self.game_type_version[toc_game_type] = f'{versions}:{version}' if versions else version
        versions = []
        if self.opts.game_type:
            versions = self.game_type_version.get(self.opts.game_type, '').split(':')
        else:
            for value in self.game_type_version.values():
                versions.extend(value.split(':'))
        self.game_version = ','.join(_version_sort_desc([v for v in versions if v]))
        # Set the game type when we only have one game version.
        if not self.opts.game_type and len(self.game_type_version) == 1:
            self.opts.game_type = next(iter(self.game_type_version))

    def _print_summary(
        self,
        *,
        package: str,
        project_version: str,
        previous_version: str | None,
        file_type: str,
        slug: str,
        addonid: str,
        wagoid: str,
        project_github_slug: str,
        project_site: str,
        topdir: str,
        releasedir: str,
    ) -> None:
        opts = self.opts
        print(f'Packaging {package}')
        if project_version:
            print(f'Current version: {project_version}')
        if previous_version:
            print(f'Previous version: {previous_version}')
        version_label = ''
        if opts.game_type:
            version_label = 'retail ' if opts.game_type == 'retail' else f'non-retail version-{opts.game_type} '
        elif len(self.game_type_version) > 1:
            version_label = 'multi-version '
        alpha_label = 'alpha' if file_type == 'alpha' else 'non-alpha'
        nolib_label = ' nolib' if opts.nolib else ''
        print(f'Build type: {version_label}{alpha_label} non-debug{nolib_label}')
        print(f'Game version: {self.game_version.replace(",", ", ")}')
        print()
        if re.fullmatch(r'[0-9]+', slug):
            print(f'CurseForge ID: {slug}{" [token set]" if self.cf_token else ""}')
        if addonid:
            print(f'WoWInterface ID: {addonid}{" [token set]" if self.wowi_token else ""}')
        if wagoid:
            print(f'Wago ID: {wagoid}{" [token set]" if self.wago_token else ""}')
        if project_github_slug:
            print(f'GitHub: {project_github_slug}{" [token set]" if self.github_token else ""}')
        if project_site or addonid or wagoid or project_github_slug:
            print()
        print(f'Checkout directory: {topdir}')
        print(f'Release directory: {releasedir}')
        print()

    def _source_has_localization(self, topdir: str) -> bool:
        for root, dirs, files in os.walk(topdir):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for name in files:
                if name.endswith('.lua'):
                    with open(os.path.join(root, name), encoding='utf-8', errors='ignore') as handle:
                        if '@localization' in handle.read():
                            return True
        return False

    def _make_localization_fetcher(self, slug: str, project_site: str) -> Callable[[str], str]:
        base_url = f'{project_site}/api/projects/{slug}/localization/export'

        def fetch(query: str) -> str:
            url = f'{base_url}{query}'
            response = requests.get(url, headers={'x-api-token': self.cf_token}, timeout=60)
            content = response.text
            stripped = content.lstrip().lower()
            if content.startswith('{"error') or stripped.startswith('<!doctype') or stripped.startswith('<html>'):
                print(f'    \033[01;31mError! Invalid output\033[0m\n           {url}', file=sys.stderr)
                raise SystemExit(1)
            return content

        return fetch

    def _create_changelog(
        self,
        topdir: str,
        pkgdir: str,
        releasedir: str,
        info: RepoInfo,
        tag: str | None,
        project_version: str,
        previous_version: str | None,
        project_github_url: str,
        addonid: str,
    ) -> str | None:
        """Create the changelog; returns the WoWInterface changelog path if generated."""
        if not self.project:
            self.project = self.package
        wowi_changelog_path = None
        manual_path = os.path.join(topdir, self.changelog.replace('/', os.sep)) if self.changelog else ''
        if self.manual_changelog and self.changelog and os.path.isfile(manual_path):
            processed = os.path.join(pkgdir, *self.changelog.split('/'))
            self.changelog_path = processed if os.path.isfile(processed) else manual_path
            print(f'Using manual changelog {self.changelog}')
            with open(self.changelog_path, encoding='utf-8', errors='surrogateescape') as handle:
                lines = handle.read().splitlines()
            for line in lines[:7]:
                print(line)
            if len(lines) > 7:
                print('...')
            print()
            if self.changelog_markup == 'markdown' and self.meta.wowi_convert_changelog:
                converted = changelog_module.convert_manual_changelog_to_wowi(self.changelog_path, self.ending)
                if converted:
                    wowi_changelog_path = os.path.join(releasedir, f'WOWI-{project_version}-CHANGELOG.txt')
                    _write_text(wowi_changelog_path, converted)
        else:
            if self.manual_changelog:
                print(f'Warning! Could not find a manual changelog at {manual_path}')
                self.manual_changelog = False
            self.changelog = 'CHANGELOG.md'
            self.changelog_markup = 'markdown'
            self.changelog_path = os.path.join(pkgdir, 'CHANGELOG.md')
            if self.meta.wowi_gen_changelog and not self.meta.wowi_convert_changelog:
                self.wowi_markup = 'markdown'
            print(f'Generating changelog of commits into {self.changelog}')
            if info.repo_type == 'git':
                wowi_text = None
                changelog_text, wowi_text = changelog_module.generate_git_changelog(
                    info,
                    project=self.project,
                    project_github_url=project_github_url,
                    github_token=self.github_token,
                    tag=tag,
                    project_version=project_version,
                    previous_version=previous_version,
                    ending=self.ending,
                )
                changelog_text_final = changelog_text
                if addonid and tag and self.meta.wowi_gen_changelog and self.wowi_markup == 'bbcode' and wowi_text:
                    wowi_changelog_path = os.path.join(releasedir, f'WOWI-{project_version}-CHANGELOG.txt')
                    _write_text(wowi_changelog_path, wowi_text)
            elif info.repo_type == 'svn':
                changelog_text_final = changelog_module.generate_svn_changelog(
                    info, project=self.project, project_version=project_version, ending=self.ending
                )
            else:
                changelog_text_final = changelog_module.generate_hg_changelog(
                    info, project=self.project, project_version=project_version, ending=self.ending
                )
            _write_text(self.changelog_path, changelog_text_final)
            print(changelog_text_final)
        return wowi_changelog_path

    def _save_license(self, pkgdir: str, license_output: str, slug: str) -> None:
        try:
            response = requests.get(f'https://www.wowace.com/project/{slug}/license', timeout=60)
            response.raise_for_status()
            lines = response.text.splitlines()
            if len(lines) > 6:
                text_lines = lines[4:-2]
                text_lines[0] = text_lines[0].lstrip()
                license_text = '\n'.join(text_lines)
                _write_text(os.path.join(pkgdir, *license_output.split('/')), license_text)
                shown = license_text.splitlines()
                for line in shown[:10]:
                    print(line)
                if len(shown) > 10:
                    print('...')
            else:
                print('There was an error saving the license.')
        except requests.RequestException:
            print('There was an error saving the license.')

    def _move_folders(self, releasedir: str, pkgdir: str, license_output: str, overwrite: bool) -> None:
        moved = False
        for source, destination in self.meta.move_folders.items():
            srcdir = os.path.join(releasedir, *source.split('/'))
            destdir = os.path.join(releasedir, *destination.split('/'))
            if os.path.isdir(destdir) and not overwrite and not destdir.startswith(srcdir + os.sep):
                shutil.rmtree(destdir)
            if not os.path.isdir(srcdir):
                continue
            os.makedirs(destdir, exist_ok=True)
            print(f'Moving {source} to {destination}')
            for entry in os.listdir(srcdir):
                shutil.move(os.path.join(srcdir, entry), os.path.join(destdir, entry))
            shutil.rmtree(srcdir, ignore_errors=True)
            self.zip_root_dirs.append(destination)
            license_path = os.path.join(pkgdir, *license_output.split('/')) if license_output else ''
            if license_output and os.path.isfile(license_path):
                dest_license = os.path.join(destdir, *license_output.split('/'))
                if not os.path.isfile(dest_license):
                    shutil.copyfile(license_path, dest_license)
            # Remove empty source parent directories.
            basedir = '/' + source.rsplit('/', 1)[0]
            while basedir:
                full = releasedir + basedir.replace('/', os.sep)
                if os.path.isdir(full) and not os.listdir(full):
                    print(f'Removing empty directory {basedir.lstrip("/")}')
                    shutil.rmtree(full)
                parent = basedir.rsplit('/', 1)[0]
                basedir = parent if parent else ''
            moved = True
            # Update external exclude paths and the changelog path.
            self.nolib_exclude = [pattern.replace(srcdir, destdir) for pattern in self.nolib_exclude]
            if self.changelog_path and self.changelog_path.startswith(srcdir + os.sep):
                new_path = os.path.join(destdir, os.path.relpath(self.changelog_path, srcdir))
                if os.path.isfile(new_path):
                    self.changelog_path = new_path
        if moved:
            print()

    def _create_archives(
        self,
        releasedir: str,
        pkgdir: str,
        info: RepoInfo,
        file_type: str,
        project_version: str,
    ) -> tuple[str, str, str, str]:
        opts = self.opts
        kwargs = {
            'package': self.package,
            'info': info,
            'game_type': opts.game_type,
            'file_type': file_type,
            'nolib': False,
        }
        archive_label = filename_filter(opts.label_template, **kwargs)
        archive_name = filename_filter(opts.file_template, **kwargs) + '.zip'
        nolib_archive_label = filename_filter(opts.label_template, **{**kwargs, 'nolib': True})
        nolib_archive_name = filename_filter(opts.file_template, **{**kwargs, 'nolib': True}) + '.zip'
        # Someone didn't include {nolib} and they're forcing nolib creation.
        if archive_label == nolib_archive_label:
            nolib_archive_label += '-nolib'
        if archive_name == nolib_archive_name:
            nolib_archive_name = nolib_archive_name[:-4] + '-nolib.zip'
        archive = os.path.join(releasedir, archive_name)
        nolib_archive = os.path.join(releasedir, nolib_archive_name)
        archive_version = project_version

        if opts.nolib:
            archive, nolib_archive = nolib_archive, ''
            archive_label, archive_name = nolib_archive_label, nolib_archive_name
            archive_version = f'{project_version}-nolib'

        print(f'Creating archive: {archive_name} ({archive_label})')
        if os.path.isfile(archive):
            os.remove(archive)
        self._zip_directory(releasedir, archive, self.zip_root_dirs, ())
        if not os.path.isfile(archive):
            raise SystemExit(1)

        # Create the nolib version of the zipfile.
        if self.meta.enable_nolib_creation and not opts.nolib and self.nolib_exclude:
            for root, _dirs, files in os.walk(pkgdir):
                for name in files:
                    if name.endswith(('.toc', '.xml')):
                        path = os.path.join(root, name)
                        text = _read_text(path)
                        if name.endswith('.toc'):
                            text = toc_filter(text, 'no-lib-strip', remove=True)
                        else:
                            text = xml_filter(text, 'no-lib-strip')
                        _write_text(path, text)
            excludes = tuple(
                pattern.removeprefix(releasedir + os.sep).replace(os.sep, '/') for pattern in self.nolib_exclude
            )
            print(f'Creating no-lib archive: {nolib_archive_name} ({nolib_archive_label})')
            if os.path.isfile(nolib_archive):
                os.remove(nolib_archive)
            self._zip_directory(releasedir, nolib_archive, self.zip_root_dirs, excludes)
            if not os.path.isfile(nolib_archive):
                raise SystemExit(1)
        return archive, nolib_archive, archive_label, archive_version

    def _zip_directory(self, basedir: str, archive_path: str, root_dirs: list[str], exclude: tuple[str, ...]) -> None:
        with zipmodule.ZipFile(archive_path, 'w', zipmodule.ZIP_DEFLATED) as archive:
            for root_dir in root_dirs:
                start = os.path.join(basedir, *root_dir.split('/'))
                for dirpath, _dirs, files in os.walk(start):
                    for name in files:
                        path = os.path.join(dirpath, name)
                        arcname = os.path.relpath(path, basedir).replace(os.sep, '/')
                        if exclude and match_pattern(arcname, exclude):
                            continue
                        archive.write(path, arcname)


def _git(topdir: str, *args: str) -> str:
    result = subprocess.run(
        ['git', '-C', topdir, *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=False,
    )
    return result.stdout.strip()
