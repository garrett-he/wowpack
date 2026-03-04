# wowpack

[![license](https://img.shields.io/badge/license-MIT-blue)](https://github.com/garrett-he/wowpack/blob/main/LICENSE)
[![ci](https://github.com/garrett-he/wowpack/actions/workflows/ci.yml/badge.svg)](https://github.com/garrett-he/wowpack/actions/workflows/ci.yml)

A CLI tool that helps World of Warcraft addon authors package and publish their addons.

wowpack generates an addon zip file from a Git, SVN, or Mercurial checkout and
optionally uploads it to CurseForge, WoWInterface, Wago Addons, and GitHub Releases.

## Features

- Filters addon files during copy: `@project-version@` style keyword replacement,
  `@debug@`/`@do-not-package@`/`@non-@` block filtering, and TOC `## Interface` handling
  (including split TOCs for multiple game types).
- Parses `.pkgmeta` for `package-as`, `externals`, `move-folders`, `ignore`,
  `manual-changelog`, `license-output`, `enable-nolib-creation`, and more.
- Generates a changelog from the commit history (Git, SVN, and Mercurial) and converts a
  manual Markdown changelog to WoWInterface BBCode via pandoc.
- Uploads packages to CurseForge, WoWInterface, Wago Addons, and GitHub Releases,
  including `release.json` for CurseForge external metadata.
- Can build a stripped-down "nolib" package without embedded libraries.

## Installation

Requires Python 3.12 or later.

```console
uv tool install git+https://github.com/garrett-he/wowpack
```

Or with pip:

```console
python -m pip install git+https://github.com/garrett-he/wowpack
```

## Usage

Run `wowpack` inside your addon checkout (it is a single command; the package is written
to `.release/<package-name>/` by default):

```console
wowpack -d
```

### Options

| Option                      | Description                                                                                            |
| --------------------------- | ------------------------------------------------------------------------------------------------------ |
| `-c`, `--skip-copying`      | Skip copying files into the package directory.                                                         |
| `-z`, `--skip-zipfile`      | Skip zip file creation.                                                                                |
| `-e`, `--skip-externals`    | Skip checkout of external repositories.                                                                |
| `-l`, `--skip-localization` | Skip `@localization@` keyword replacement.                                                             |
| `-L`, `--skip-cf-upload`    | Only do `@localization@` keyword replacement (skip upload to CurseForge).                              |
| `-d`, `--skip-upload`       | Skip uploading.                                                                                        |
| `-u`, `--unix-line-endings` | Use LF instead of CRLF as the line ending for all text files.                                          |
| `-o`, `--overwrite`         | Keep existing package directory, overwriting its contents.                                             |
| `-s`, `--nolib`             | Create a stripped-down "nolib" package without externals.                                              |
| `-S`, `--split`             | Create a package supporting multiple game types from a single TOC file.                                |
| `-t`, `--topdir`            | Set top-level directory of the checkout.                                                               |
| `-r`, `--releasedir`        | Set directory containing the package directory.                                                        |
| `-p`, `--curse-id`          | Set the project id used on CurseForge for localization and uploading (use `0` to unset the TOC value). |
| `-w`, `--wowi-id`           | Set the addon id used on WoWInterface for uploading (use `0` to unset the TOC value).                  |
| `-a`, `--wago-id`           | Set the project id used on Wago Addons for uploading (use `0` to unset the TOC value).                 |
| `-g`, `--game-version`      | Set the game version or game type to use for uploading.                                                |
| `-m`, `--pkgmeta`           | Set the pkgmeta file to use.                                                                           |
| `-n`, `--filename`          | Set the package zip file name and upload label (`{file template}:{label template}`).                   |

The `-g` option accepts `mainline`/`retail`, `camelot`/`forever`, a bare game type
(`classic`, `bcc`, `wrath`, `cata`, `titan`), or a comma-separated list of game versions
in `type:version` or plain `version` form.

### Credentials

Tokens are read from environment variables or from a `.env` file at the top of the
checkout:

- `CF_API_TOKEN` or `CF_API_KEY` for CurseForge.
- `WOWI_API_TOKEN` for WoWInterface.
- `WAGO_API_TOKEN` for Wago Addons.
- `GH_API_TOKEN`, `GITHUB_API_TOKEN`, or `GITHUB_OAUTH` for GitHub Releases.

### CI integration

wowpack honours the Travis CI and GitHub Actions environments: pull requests,
non-release branches, and future tags are skipped. On GitHub Actions it appends
`archive_path`, `nolib_archive_path`, and `release_notes` outputs to the file referenced
by `GITHUB_OUTPUT`.

### pkgmeta

wowpack supports the following `.pkgmeta` keys: `externals` (git/svn/hg/zip URLs, tags,
commits, and sub paths), `ignore`, `move-folders`, `plain-copy`, `manual-changelog`, and
`changelog-title`.

## Development

This project uses [uv](https://docs.astral.sh/uv/) to manage dependencies.

```console
uv sync
uv run pytest
uv run ruff format src tests
uv run ruff check src tests
uv run pyrefly check src tests
```

## License

Copyright (C) 2026 Garrett HE <garrett.he@outlook.com>

MIT License, see [LICENSE](./LICENSE).
