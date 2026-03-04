"""Tests for game flavor mappings."""

import pytest

from wowpack.flavors import (
    interface_to_version,
    parse_game_version,
    toc_to_file_type,
    toc_to_type,
    version_to_interface,
)


@pytest.mark.parametrize(
    ('toc_version', 'expected'),
    [
        ('110200', 'retail'),
        ('11503', 'classic'),
        ('16050', 'forever'),
        ('20504', 'bcc'),
        ('30403', 'wrath'),
        ('40404', 'cata'),
        ('50500', 'mists'),
        ('38001', 'titan'),
        ('90700', 'retail'),
    ],
)
def test_toc_to_type(toc_version: str, expected: str) -> None:
    """TOC interface versions map to their base game type."""
    assert toc_to_type(toc_version) == expected


def test_toc_to_file_type_titan() -> None:
    """Titan interface versions count as wrath for file types."""
    assert toc_to_file_type('38001') == 'wrath'


def test_version_to_interface() -> None:
    """Dotted versions convert to a compact interface number."""
    assert version_to_interface('11', '2', '0') == '110200'
    assert version_to_interface('1', '15', '3') == '11503'


def test_interface_to_version() -> None:
    """Interface numbers convert back to dotted versions."""
    assert interface_to_version('110200') == '11.2.0'
    assert interface_to_version('11503') == '1.15.3'


@pytest.mark.parametrize(
    ('game_version', 'expected_type', 'expected_version'),
    [
        ('11.2.0', 'retail', '11.2.0'),
        ('1.15.3', 'classic', '1.15.3'),
        ('1.65.0', 'forever', '1.65.0'),
        ('2.5.4', 'bcc', '2.5.4'),
        ('3.4.3', 'wrath', '3.4.3'),
        ('3.80.0', 'titan', '3.80.0'),
        ('4.4.1', 'cata', '4.4.1'),
        ('5.5.0', 'mists', '5.5.0'),
    ],
)
def test_parse_game_version(game_version: str, expected_type: str, expected_version: str) -> None:
    """Single versions parse into a one-entry mapping."""
    versions, interfaces = parse_game_version(game_version)
    assert versions == {expected_type: expected_version}
    assert interfaces == {expected_type: version_to_interface(*expected_version.split('.'))}


def test_parse_game_version_multiple() -> None:
    """Multiple versions group by game type and keep their order."""
    versions, interfaces = parse_game_version('11.2.0,1.15.3,1.14.4')
    assert versions == {'retail': '11.2.0', 'classic': '1.15.3:1.14.4'}
    assert interfaces == {'retail': '110200', 'classic': '11503:11404'}


def test_parse_game_version_invalid() -> None:
    """Invalid versions raise a ValueError."""
    with pytest.raises(ValueError, match='Invalid game version'):
        parse_game_version('not-a-version')
