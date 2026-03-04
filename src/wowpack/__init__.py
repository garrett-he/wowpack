"""A CLI tool that helps World of Warcraft addon authors package and publish their addons."""

from importlib.metadata import PackageNotFoundError, version

__version__: str

try:
    __version__ = version('wowpack')
except PackageNotFoundError:
    __version__ = 'unknown'
