"""Game flavor and version mappings for World of Warcraft addon packaging."""

import re

GAME_FLAVOR: dict[str, str] = {
    'retail': 'retail',
    'classic': 'classic',
    'bcc': 'bcc',
    'mainline': 'retail',
    'tbc': 'bcc',
    'vanilla': 'classic',
    'wrath': 'wrath',
    'wotlkc': 'wrath',
    'cata': 'cata',
    'mists': 'mists',
    'titan': 'titan',
    'forever': 'forever',
    'camelot': 'forever',
}

CURSE_GAME_IDS: dict[str, int] = {
    'classic': 67408,
    'bcc': 73246,
    'wrath': 73713,
    'cata': 77522,
    'mists': 79434,
    'titan': 81212,
    'forever': 88568,
}
CURSE_DEFAULT_GAME_ID = 517

WOWI_TYPES: dict[str, str] = {
    'classic': 'Classic',
    'bcc': 'TBC-Classic',
    'wrath': 'WOTLK-Classic',
    'cata': 'Cata-Classic',
    'mists': 'Mists-Classic',
    'titan': 'Titan-Classic',
    'forever': 'Forever',
}
WOWI_DEFAULT_TYPE = 'Retail'

WAGO_TYPES: dict[str, str] = {
    'bcc': 'bc',
    'wrath': 'wotlk',
    'mists': 'mop',
}

# TOC file name suffixes that select a game flavor, e.g. "MyAddon_Classic.toc".
TOC_SUFFIXES: list[str] = [
    'Mainline',
    'Classic',
    'Vanilla',
    'BCC',
    'TBC',
    'Wrath',
    'WOTLKC',
    'Cata',
    'Mists',
    'Camelot',
]

# Suffix appended to the base TOC name when creating game type specific TOC files.
SPLIT_SUFFIX: dict[str, str] = {
    'retail': '_Mainline',
    'classic': '_Vanilla',
    'bcc': '_TBC',
    'wrath': '_Wrath',
    'cata': '_Cata',
    'mists': '_Mists',
    'forever': '_Camelot',
}


def toc_to_type(toc_version: str) -> str:
    """Map a TOC interface version to its base game type."""
    if len(toc_version) == 5:
        if toc_version.startswith('11'):
            return 'classic'
        if toc_version.startswith('16'):
            return 'forever'
        if toc_version.startswith('20'):
            return 'bcc'
        if toc_version.startswith('30'):
            return 'wrath'
        if toc_version.startswith('40'):
            return 'cata'
        if toc_version.startswith('50'):
            return 'mists'
    if len(toc_version) == 5 and toc_version.startswith('380'):
        return 'titan'
    return 'retail'


def toc_to_file_type(toc_version: str) -> str:
    """Map a TOC interface version to its file game type (titan versions count as wrath)."""
    if len(toc_version) == 5 and toc_version.startswith('380'):
        return 'wrath'
    return toc_to_type(toc_version)


def version_to_interface(major: str, minor: str, patch: str) -> str:
    """Convert a dotted game version into a TOC interface version."""
    return f'{int(major)}{int(minor):02d}{int(patch):02d}'


def interface_to_version(interface: str) -> str:
    """Convert a TOC interface version into a dotted game version string."""
    major = int(interface[:-4])
    minor = int(interface[-4:-2])
    patch = int(interface[-2:])
    return f'{major}.{minor}.{patch}'


def parse_game_version(game_version: str) -> tuple[dict[str, str], dict[str, str]]:
    """Parse a comma separated game version list into per type versions and interfaces.

    Returns a tuple of ``(game_type_version, game_type_interface)`` where each element
    maps a game type to a colon joined string of versions or TOC interface versions.
    """
    versions_by_type: dict[str, list[str]] = {}
    interfaces_by_type: dict[str, list[str]] = {}
    for item in game_version.split(','):
        match = re.fullmatch(r'([0-9]+)\.([0-9]+)\.([0-9]+)[a-z]?', item)
        if match is None:
            raise ValueError(f'Invalid game version: {item}')
        major, minor, patch = match.group(1), match.group(2), match.group(3)
        if major == '1':
            game_type = 'forever' if re.fullmatch(r'6[0-9]', minor) else 'classic'
        elif major == '2':
            game_type = 'bcc'
        elif major == '3':
            game_type = 'titan' if minor == '80' else 'wrath'
        elif major == '4':
            game_type = 'cata'
        elif major == '5':
            game_type = 'mists'
        else:
            game_type = 'retail'
        versions = versions_by_type.setdefault(game_type, [])
        interfaces = interfaces_by_type.setdefault(game_type, [])
        if item not in versions:
            versions.append(item)
            interfaces.append(version_to_interface(major, minor, patch))
    return (
        {key: ':'.join(value) for key, value in versions_by_type.items()},
        {key: ':'.join(value) for key, value in interfaces_by_type.items()},
    )
