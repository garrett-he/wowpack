"""Text filters used while copying files into the package directory."""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from wowpack.vcsinfo import RepoInfo

# Keyword replacement patterns for simple repository keyword substitution.
KEYWORD_RE = re.compile(r'@([a-z][a-z-]*)@')


def vcs_filter(text: str, info: 'RepoInfo') -> str:
    """Replace repository keywords with project and file information."""
    replacements = {
        'project-revision': info.project_revision,
        'project-hash': info.project_hash,
        'project-abbreviated-hash': info.project_abbreviated_hash,
        'project-author': info.project_author,
        'project-date-iso': info.project_date_iso,
        'project-date-integer': info.project_date_integer,
        'project-timestamp': info.project_timestamp,
        'project-version': info.project_version,
        'file-revision': info.file_revision,
        'file-hash': info.file_hash,
        'file-abbreviated-hash': info.file_abbreviated_hash,
        'file-author': info.file_author,
        'file-date-iso': info.file_date_iso,
        'file-date-integer': info.file_date_integer,
        'file-timestamp': info.file_timestamp,
        'build-date': info.build_date,
        'build-date-iso': info.build_date_iso,
        'build-date-integer': info.build_date_integer,
        'build-timestamp': info.build_timestamp,
    }

    def replace(match: re.Match[str]) -> str:
        return replacements.get(match.group(1), match.group(0))

    return KEYWORD_RE.sub(replace, text)


def filename_filter(
    template: str,
    *,
    package: str,
    info: 'RepoInfo',
    game_type: str,
    file_type: str,
    nolib: bool,
    skip_invalid: bool = False,
) -> str:
    """Expand a zip file name or upload label template."""
    classic = ''
    if game_type and game_type != 'retail' and f'-{game_type}' not in info.project_version.lower():
        # Only append the game type if the tag doesn't include it.
        classic = f'-{game_type}'
    alpha = '-alpha' if file_type == 'alpha' else ''
    beta = '-beta' if file_type == 'beta' else ''
    replacements = {
        '{package-name}': package,
        '{project-revision}': info.project_revision,
        '{project-hash}': info.project_hash,
        '{project-abbreviated-hash}': info.project_abbreviated_hash,
        '{project-author}': info.project_author,
        '{project-date-iso}': info.project_date_iso,
        '{project-date-integer}': info.project_date_integer,
        '{project-timestamp}': info.project_timestamp,
        '{project-version}': info.project_version,
        '{game-type}': game_type,
        '{release-type}': file_type,
        '{alpha}': alpha,
        '{beta}': beta,
        '{nolib}': '-nolib' if nolib else '',
        '{classic}': classic,
    }
    for token, value in replacements.items():
        template = template.replace(token, value)
    invalid = '&' if skip_invalid else '_'
    return re.sub(r'[^A-Za-z0-9._!-]', invalid, template)


def _lua_width(keyword: str) -> str:
    if keyword == 'alpha':
        return '='
    if keyword == 'debug':
        return '=='
    if keyword == 'retail' or keyword.startswith('version-'):
        return '===='
    return '==='


def lua_filter(text: str, keyword: str) -> str:
    """Comment out ``@keyword@`` blocks and uncomment ``@non-keyword@`` blocks in Lua code."""
    width = _lua_width(keyword)
    text = text.replace(f'--@{keyword}@', f'--[{width}[@{keyword}@')
    text = text.replace(f'--@end-{keyword}@', f'--@end-{keyword}@]{width}]')
    # The shell packager always uses a fixed "===" width for non-keyword markers.
    text = text.replace(f'--[===[@non-{keyword}@', f'--@non-{keyword}@')
    text = text.replace(f'--@end-non-{keyword}@]===]', f'--@end-non-{keyword}@')
    return text


def xml_filter(text: str, keyword: str) -> str:
    """Comment out ``@keyword@`` blocks and uncomment ``@non-keyword@`` blocks in XML."""
    text = text.replace(f'<!--@{keyword}@-->', f'<!--@{keyword}@')
    text = text.replace(f'<!--@end-{keyword}@-->', f'@end-{keyword}@-->')
    text = text.replace(f'<!--@non-{keyword}@', f'<!--@non-{keyword}@-->')
    text = text.replace(f'@end-non-{keyword}@-->', f'<!--@end-non-{keyword}@-->')
    return text


def toc_filter(text: str, keyword: str, remove: bool = False) -> str:
    """Process ``#@keyword@`` blocks in TOC files.

    With ``remove=False`` (active build) tag lines are dropped and ``non-keyword`` blocks
    are removed entirely while ``keyword`` block content is kept.  With ``remove=True``
    ``keyword`` blocks are removed entirely and ``non-keyword`` block content is uncommented.
    """
    out: list[str] = []
    main_active = False
    non_active = False
    for raw in text.splitlines(keepends=True):
        if not remove:
            if f'#@{keyword}@' in raw or f'#@end-{keyword}@' in raw:
                continue
            if f'#@non-{keyword}@' in raw:
                non_active = True
                continue
            if non_active:
                if f'#@end-non-{keyword}@' in raw:
                    non_active = False
                continue
            out.append(raw)
        else:
            if main_active:
                if f'#@end-{keyword}@' in raw:
                    main_active = False
                continue
            if f'#@{keyword}@' in raw:
                main_active = True
                continue
            if f'#@non-{keyword}@' in raw:
                non_active = True
                continue
            if non_active:
                if f'#@end-non-{keyword}@' in raw:
                    non_active = False
                    continue
                # Uncomment the line by stripping a leading "#" plus whitespace.
                out.append(re.sub(r'^#[ \t]+', '', raw, count=1))
                continue
            out.append(raw)
    return ''.join(out)


def do_not_package_filter(text: str, file_type: str) -> str:
    """Remove ``@do-not-package@`` blocks from a file."""
    if file_type == 'lua':
        start, end = '--@do-not-package@', '--@end-do-not-package@'
    elif file_type == 'toc':
        start, end = '#@do-not-package@', '#@end-do-not-package@'
    else:
        start, end = '<!--@do-not-package@-->', '<!--@end-do-not-package@-->'
    out: list[str] = []
    in_block = False
    for raw in text.splitlines(keepends=True):
        if in_block:
            if end in raw:
                in_block = False
            continue
        if start in raw:
            in_block = True
            continue
        out.append(raw)
    return ''.join(out)


def line_ending_filter(text: str, ending: str) -> str:
    """Normalize line endings, preserving a missing final newline."""
    had_final_newline = text.endswith('\n')
    lines = text.splitlines()
    terminator = '\r\n' if ending == 'dos' else '\n'
    body = terminator.join(lines)
    if had_final_newline and body:
        body += terminator
    return body


def toc_interface_filter(text: str, toc_version: str, current_toc_version: str, split: bool = False) -> str:
    """Rewrite the ``## Interface:`` line of a project TOC file, removing BOM and typed lines."""
    text = text.removeprefix('﻿')
    version = toc_version.replace(':', ', ') if toc_version else ''
    current = current_toc_version.replace(':', ', ') if current_toc_version else ''
    lines = text.splitlines(keepends=True)
    if version and current != version:
        out: list[str] = []
        for raw in lines:
            line = raw.rstrip('\r\n')
            if re.match(r'^## Interface:', line):
                out.append(f'## Interface: {version}\n')
            elif not re.match(r'^## Interface-', line):
                out.append(raw)
        if not current:
            # No existing Interface line: insert one at the top like the shell packager.
            out.insert(0, f'## Interface: {version}\n')
        if not split:
            print(f'    Set Interface to {version}')
        return ''.join(out)
    return ''.join(line for line in lines if not re.match(r'^## Interface-', line.rstrip('\r\n')))


UNLOCALIZED_VALUES = {
    'english': 'ShowPrimary',
    'comment': 'ShowPrimaryAsComment',
    'blank': 'ShowBlankAsComment',
    'ignore': 'Ignore',
}

LOCALIZATION_LINE_RE = re.compile(r'@localization\(.*\)@')


def localization_url_params(params: str) -> tuple[str, str, str | None, str, str]:
    """Build the CurseForge localization export URL parameters from ``@localization@`` arguments.

    Returns ``(lang, url_params, single_key, namespace, table_name)``.
    """
    lang = 'enUS'
    namespace = ''
    single_key = None
    table_name = 'L'
    url_params = ''
    params = params.replace(' ', '').replace(',', ', ')
    locale_match = re.search(r'locale="([^"]*)"', params)
    if locale_match:
        lang = locale_match.group(1)
    for param in params.split(' '):
        if '=' not in param:
            continue
        key, value = param.split('=', 1)
        value = value.rstrip(',').strip('"')
        if key == 'escape-non-ascii':
            if value == 'true':
                url_params += '&escape-non-ascii-characters=true'
        elif key == 'format':
            if value == 'lua_table':
                url_params += '&export-type=Table'
        elif key == 'handle-unlocalized':
            if value != 'english' and value in UNLOCALIZED_VALUES:
                url_params += f'&unlocalized={UNLOCALIZED_VALUES[value]}'
        elif key == 'handle-subnamespaces':
            if value == 'subtable':
                print(
                    f'    ({lang}) Warning! handle-subnamespaces="subtable" is not supported. '
                    'Include each full subnamespace, comma delimited.'
                )
        elif key == 'key':
            key_match = re.search(r'key="([^"]*)"', params)
            if key_match:
                single_key = key_match.group(1)
        elif key == 'locale':
            lang = value
        elif key == 'namespace':
            namespace_match = re.search(r'namespace="([^"]*)"', params)
            if namespace_match:
                namespace = namespace_match.group(1)
                url_params += f'&namespaces={namespace}'
                namespace = f'/{namespace}'
        elif key == 'namespace-delimiter':
            if value != '/':
                print(f'    ({lang}) Warning! {key}="{value}" is not supported.')
        elif key == 'prefix-values':
            print(f'    ({lang}) Warning! "{key}" is not supported.')
        elif key == 'same-key-is-true':
            if value == 'true':
                url_params += '&true-if-value-equals-key=true'
        elif key == 'table-name' and value != 'L':
            table_name = value
            url_params += f'&table-name={value}'
    return lang, url_params, single_key, namespace, table_name


def localization_filter(text: str, fetch: Callable[[str], str], active: bool) -> str:
    """Handle ``@localization@`` keyword replacement using ``fetch`` to retrieve translations.

    ``fetch`` receives the localization export URL query (``?lang=...``) and returns the
    Lua table text.  Errors abort the build like the shell packager does.
    """
    out: list[str] = []
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip('\r\n')
        eol = '\n' if raw.endswith('\n') else ''
        match = LOCALIZATION_LINE_RE.search(line)
        if not match:
            out.append(raw)
            continue
        prefix = re.split(r'--', line[: match.start()])[0]
        params = line[match.start() + len('@localization(') : line.rfind(')@')]
        lang, url_params, single_key, namespace, table_name = localization_url_params(params)
        if not active:
            print(f'    Skipping localization ({lang}{namespace})')
            if not line.startswith('## '):
                out.append(f'{prefix}{eol}')
            continue
        print(f'    Adding {lang}{namespace}')
        content = fetch(f'?lang={lang}{url_params}')
        if single_key:
            value = ''
            line_match = re.search(rf'{re.escape(table_name)}\["{re.escape(single_key)}"\].*', content)
            if line_match:
                value_match = re.search(r'= "(.*)"', line_match.group(0))
                if value_match:
                    value = value_match.group(1)
            if value and value != single_key:
                out.append(f'{prefix}{value}{line[match.end() :]}{eol}')
        else:
            for content_line in content.splitlines():
                if re.fullmatch(rf'{re.escape(table_name)} = {re.escape(table_name)} or \{{\}}', content_line):
                    continue
                out.append(f'{content_line}\n')
            if eol:
                # Insert a trailing blank line to match the CF packager.
                out.append('\n')
    return ''.join(out)
