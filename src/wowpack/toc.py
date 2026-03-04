"""TOC file parsing: interface versions, project information and flavored TOC validation."""

import os
import re
from dataclasses import dataclass, field

from wowpack.filters import toc_filter
from wowpack.flavors import GAME_FLAVOR, TOC_SUFFIXES, toc_to_file_type, toc_to_type

FLAVOR_SUFFIX_RE = re.compile(r'(?:[-_](Mainline|Classic|Vanilla|BCC|TBC|Wrath|WOTLKC|Cata|Mists|Camelot))\.toc$')


def read_toc_text(toc_path: str) -> str:
    """Read a TOC file stripping BOM and CR characters."""
    with open(toc_path, encoding='utf-8-sig', errors='surrogateescape') as handle:
        return handle.read().replace('\r\n', '\n').replace('\r', '\n')


def toc_value(toc_text: str, key: str) -> str:
    """Extract the value of a ``## Key:`` line."""
    for line in toc_text.splitlines():
        match = re.match(rf'^## {re.escape(key)}:[ \t]*(.*)$', line, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return ''


def toc_values_exact(toc_text: str, key: str) -> str:
    """Extract the value of a ``## Key:`` line (case sensitive key, whitespace stripped)."""
    for line in toc_text.splitlines():
        match = re.match(rf'^## {re.escape(key)}:[ \t]*(.*)$', line)
        if match:
            return re.sub(r'[ \t]', '', match.group(1))
    return ''


def toc_title(toc_text: str) -> str:
    """Extract the addon title with color and texture codes stripped."""
    for line in toc_text.splitlines():
        match = re.match(r'^## Title:[ \t]*(.*)$', line)
        if match:
            title = match.group(1)
            title = re.sub(r'\|c[0-9A-Fa-f]{8}', '', title)
            title = title.replace('|r', '')
            title = re.sub(r'\|T[^|]*\|t', '', title)
            return title.rstrip()
    return ''


@dataclass
class TocInterfaceInfo:
    """Interface version information parsed from a TOC file."""

    game_type_interface: dict[str, str] = field(default_factory=dict)  # flavor -> colon joined versions
    game_type_interface_all: dict[str, str] = field(default_factory=dict)  # flavor -> colon joined versions
    root_interface: str = ''


def toc_name_flavor(toc_name: str, package_name: str) -> str:
    """Return the game flavor of a flavored TOC file name, or '' for a fallback TOC."""
    match = re.search(
        rf'{re.escape(package_name)}[-_](Mainline|Classic|Vanilla|BCC|TBC|Wrath|WOTLKC|Cata|Mists|Camelot)\.toc$',
        toc_name,
    )
    if match:
        return GAME_FLAVOR[match.group(1).lower()]
    return ''


def parse_toc_interface(
    toc_path: str,
    package_name: str,
    file_type: str,
    game_type: str,
    split: bool,
) -> TocInterfaceInfo:
    """Parse interface versions from a TOC file (the ``set_info_toc_interface`` logic).

    ``game_type`` is the manually selected game type ('' when unset).  Raises
    :class:`SystemExit` on missing or incompatible interface versions.
    """
    result = TocInterfaceInfo()
    if not package_name:
        return result

    toc_name = os.path.basename(toc_path)
    toc_suffix_flavor = toc_name_flavor(toc_name, package_name)

    toc_text = read_toc_text(toc_path)
    toc_text = toc_filter(toc_text, 'alpha', remove=file_type != 'alpha')
    toc_text = toc_filter(toc_text, 'debug', remove=True)

    toc_version = toc_values_exact(toc_text, 'Interface')
    toc_game_type = ''
    if toc_version:
        toc_game_type = toc_to_file_type(toc_version.split(',')[0])
        for version in toc_version.split(','):
            version_type = toc_to_type(version)
            result.game_type_interface_all[version_type] = (
                f'{result.game_type_interface_all[version_type]}:{version}'
                if version_type in result.game_type_interface_all
                else version
            )
            # Are the interface values all for one game type (using the base game type)?
            if toc_game_type and toc_game_type != toc_to_file_type(version):
                toc_game_type = ''
        result.root_interface = ':'.join(toc_version.split(','))

    if toc_suffix_flavor:
        # Flavored, just validate the version.
        if not toc_version:
            raise SystemExit(f'{toc_name} is missing an interface version.')
        for version in toc_version.split(','):
            version_type = toc_to_type(version)
            if toc_suffix_flavor == 'classic':
                # Allow any classic version for the classic game family.
                if version_type in ('retail', 'forever'):
                    raise SystemExit(
                        f'{toc_name} has an interface version ({version}) '
                        'that is not compatible with the game type "Classic".'
                    )
            elif toc_suffix_flavor == 'retail':
                # Allow retail (standard) and forever versions for the mainline game family.
                if version_type not in ('retail', 'forever'):
                    raise SystemExit(
                        f'{toc_name} has an interface version ({version}) '
                        'that is not compatible with the game type "Mainline".'
                    )
            elif toc_suffix_flavor != toc_game_type:
                # Other suffixes are required to match the game type.
                raise SystemExit(
                    f'{toc_name} has an interface version ({toc_version.replace(":", ",")}) '
                    f'that is not compatible with the game version "{toc_suffix_flavor}".'
                )
        return result

    # Fallback TOC.
    for flavor_name, flavor in GAME_FLAVOR.items():
        value = toc_value(toc_text, f'interface-{flavor_name}')
        if value:
            value = re.sub(r'[ \t]', '', value)
            for version in value.split(','):
                if toc_to_type(version) != flavor:
                    raise SystemExit(
                        f'{toc_name} has an interface version ({version}) '
                        f'that is not compatible with "Interface-{flavor.title()}".'
                    )
            result.game_type_interface[flavor] = value
            result.game_type_interface_all[flavor] = value

    # Use the game type if set, otherwise default to retail.
    game_type_toc_version = result.game_type_interface_all.get(game_type or 'retail', '')
    if not toc_version or (game_type and game_type_toc_version and game_type_toc_version != toc_version):
        toc_version = game_type_toc_version
        toc_game_type = game_type or 'retail'

    # Check @non-@ blocks for an interface matching the game type (deprecated).
    if not toc_version or (
        game_type and toc_game_type != game_type and not result.game_type_interface_all.get(game_type)
    ):
        toc_game_type = game_type
        prefixes = {
            'classic': '11[345]',
            'bcc': '20',
            'wrath': '30',
            'cata': '40',
            'mists': '50',
            'titan': '380',
            'forever': '16[0-9]',
        }
        prefix = prefixes.get(game_type or '', '')
        if prefix:
            block_version = ''
            in_non = False
            for line in toc_text.splitlines():
                if re.search(r'@non-[-a-z]*@', line):
                    if re.search(r'@end-non-[-a-z]*@', line):
                        continue
                    in_non = not in_non
                    continue
                if not in_non:
                    continue
                match = re.match(r'#[ \t]*## Interface:[ \t]*(' + prefix + ')[0-9]*', line)
                if match:
                    block_version = re.sub(r'[ \t]', '', line.split(':', 1)[1])
                    break
            if block_version:
                for version in block_version.split(','):
                    if toc_to_type(version) != toc_game_type:
                        raise SystemExit(
                            f'{toc_name} has an interface version ({version}) '
                            f'that is not compatible with the game version "{GAME_FLAVOR[toc_game_type]}".'
                        )
                toc_version = ':'.join(block_version.split(','))
                # This becomes the actual interface version after replacements.
                result.root_interface = toc_version
                result.game_type_interface_all[toc_game_type] = toc_version

    # Only game type TOC files will be created, so a fallback interface version isn't needed.
    if not toc_version and split and not game_type and result.game_type_interface:
        return result

    # End of the line.
    if not toc_version:
        if not toc_game_type:
            raise SystemExit(f'{toc_name} is missing an interface version.')
        raise SystemExit(
            f'{toc_name} does not have an interface version that is compatible with the game version "{toc_game_type}".'
        )
    return result


def toc_candidate_names(package: str) -> list[str]:
    """Return the possible TOC file names for a package name."""
    names = [package]
    for suffix in TOC_SUFFIXES:
        names.extend([f'{package}-{suffix}', f'{package}_{suffix}'])
    return [f'{name}.toc' for name in names]


def find_package_name(topdir: str) -> str:
    """Find the package name from the shortest root level TOC file."""
    candidates = sorted(
        entry for entry in os.listdir(topdir) if entry.endswith('.toc') and os.path.isfile(os.path.join(topdir, entry))
    )
    if not candidates:
        raise SystemExit("Could not find an addon TOC file. In another directory? Set 'package-as' in .pkgmeta")
    package = min(candidates, key=len)[:-4]
    match = re.match(r'^(.*)([-_](Mainline|Classic|Vanilla|BCC|TBC|Wrath|WOTLKC|Cata|Mists|Camelot))$', package)
    if match:
        raise SystemExit(
            f'Ambiguous addon name. No fallback TOC file or addon name includes an expansion suffix '
            f"({match.group(2)}). Set 'package-as' in .pkgmeta"
        )
    return package
