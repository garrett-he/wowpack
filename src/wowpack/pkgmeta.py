"""Simple .pkgmeta YAML processing, mirroring the semantics of the BigWigs packager."""

import os
import re
from dataclasses import dataclass, field

import yaml  # pyrefly: ignore[untyped-import]

BOOL_VALUES = {'yes': 'yes', 'true': 'yes', 'on': 'yes', 'false': 'no', 'off': 'no', 'no': 'no'}

RELATION_SECTIONS = {
    'tools-used': 'tool',
    'required-dependencies': 'requiredDependency',
    'optional-dependencies': 'optionalDependency',
    'embedded-libraries': 'embeddedLibrary',
}


@dataclass
class External:
    """A single ``externals`` entry from .pkgmeta."""

    dir: str
    url: str = ''
    tag: str | None = None
    checkout_type: str = ''  # "tag", "branch" or "commit"
    type: str = ''  # forced type ("git", "svn", "hg", "zip")
    slug: str = ''  # curse-slug
    path: str = ''  # subdirectory inside the external


@dataclass
class PkgMeta:
    """Parsed .pkgmeta contents."""

    package: str = ''
    project: str = ''
    changelog: str = ''
    manual_changelog: bool = False
    changelog_markup: str = 'text'
    enable_nolib_creation: bool = False
    enable_toc_creation: bool = False
    license: str = ''
    ignore: list[str] = field(default_factory=list)
    plain_copy: list[str] = field(default_factory=list)
    externals: dict[str, External] = field(default_factory=dict)
    move_folders: dict[str, str] = field(default_factory=dict)
    root_move_folders: dict[str, str] = field(default_factory=dict)  # source dir -> destination package name
    relations: dict[str, str] = field(default_factory=dict)
    wowi_gen_changelog: bool = True
    wowi_convert_changelog: bool = True
    wowi_archive: bool = True


def _normalize_bool(value: object) -> object:
    """Normalize YAML boolean-ish scalars the way the shell packager does."""
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, str) and value.lower() in BOOL_VALUES:
        return BOOL_VALUES[value.lower()]
    return value


def _as_str(value: object) -> str:
    return '' if value is None else str(value)


def parse_pkgmeta(path: str) -> PkgMeta:
    """Parse a .pkgmeta file into a :class:`PkgMeta`."""
    meta = PkgMeta()
    if not os.path.isfile(path):
        return meta
    with open(path, encoding='utf-8-sig') as handle:
        content = handle.read()
    if re.search(r'^[ ]*\t+[ \t]*[^\s]', content, re.MULTILINE):
        raise SystemExit(
            'ERROR! Your pkgmeta file contains a leading tab. Only spaces are allowed for indentation in YAML files.'
        )
    data = yaml.safe_load(content)
    if not isinstance(data, dict):
        return meta

    meta.package = _as_str(data.get('package-as'))
    meta.project = _as_str(data.get('changelog-title'))
    meta.license = _as_str(data.get('license-output'))
    if _normalize_bool(data.get('enable-nolib-creation')) == 'yes':
        meta.enable_nolib_creation = True
    if _normalize_bool(data.get('enable-toc-creation')) == 'yes':
        meta.enable_toc_creation = True

    manual = data.get('manual-changelog')
    if isinstance(manual, dict):
        meta.changelog = _as_str(manual.get('filename'))
        meta.manual_changelog = bool(meta.changelog)
        markup = _as_str(manual.get('markup-type'))
        meta.changelog_markup = markup if markup in ('markdown', 'html') else 'text'
    elif manual:
        meta.changelog = _as_str(manual)
        meta.manual_changelog = True

    if _normalize_bool(data.get('wowi-create-changelog')) == 'no':
        meta.wowi_gen_changelog = False
    if _normalize_bool(data.get('wowi-convert-changelog')) == 'no':
        meta.wowi_convert_changelog = False
    if _normalize_bool(data.get('wowi-archive-previous')) == 'no':
        meta.wowi_archive = False

    for section, relation_type in RELATION_SECTIONS.items():
        items = data.get(section)
        if isinstance(items, list):
            for item in items:
                meta.relations[_as_str(item).lower()] = relation_type

    move_folders = data.get('move-folders')
    if isinstance(move_folders, dict):
        for source, destination in move_folders.items():
            source = _as_str(source)
            destination = _as_str(destination)
            meta.move_folders[source] = destination
            if '/' not in destination:
                meta.root_move_folders[source.split('/', 1)[-1]] = destination

    externals_data = data.get('externals')
    for name, value in (externals_data or {}).items() if isinstance(externals_data, dict) else []:
        external = External(dir=_as_str(name))
        if isinstance(value, dict):
            external.url = _as_str(value.get('url'))
            for key in ('tag', 'branch', 'commit'):
                if value.get(key) is not None:
                    external.tag = _as_str(value.get(key))
                    external.checkout_type = key
                    break
            external.type = _as_str(value.get('type'))
            external.slug = _as_str(value.get('curse-slug'))
            external.path = _as_str(value.get('path'))
        else:
            external.url = _as_str(value)
        meta.externals[external.dir] = external

    for section in ('ignore', 'plain-copy'):
        items = data.get(section)
        if isinstance(items, list):
            for item in items:
                if section == 'ignore':
                    meta.ignore.append(_as_str(item))
                else:
                    meta.plain_copy.append(_as_str(item))
    return meta


def build_vcs_patterns(
    meta: PkgMeta,
    *,
    pkgmeta_dir: str,
    copy_path: str = '',
    sub_path: str = '',
) -> tuple[list[str], list[str]]:
    """Build colon separated ignore/unchanged shell glob pattern lists from a .pkgmeta.

    ``pkgmeta_dir`` is the directory containing the .pkgmeta (patterns are checked against
    the filesystem relative to it), ``copy_path`` is the post-copy base path to match and
    ``sub_path`` restricts matches to a subdirectory (used for external .pkgmeta files).
    """
    ignore: list[str] = []
    unchanged: list[str] = []
    if copy_path:
        copy_path += '/'
    if sub_path and not sub_path.endswith('/'):
        sub_path += '/'
    for section, section_items in (('ignore', meta.ignore), ('plain-copy', meta.plain_copy)):
        for item in section_items:
            if not item.startswith(sub_path):
                continue
            item = item.removesuffix('/*')
            pattern = item[len(sub_path) :]
            target = os.path.join(pkgmeta_dir, item.replace('/', os.sep))
            if os.path.isdir(target):
                patterns = [f'{copy_path}{pattern}/*']
            elif not os.path.isfile(target):
                # Doesn't exist so match both a file and a path.
                patterns = [f'{copy_path}{pattern}', f'{copy_path}{pattern}/*']
            else:
                patterns = [f'{copy_path}{pattern}']
            if section == 'ignore':
                ignore.extend(patterns)
            else:
                unchanged.extend(patterns)
    return ignore, unchanged
