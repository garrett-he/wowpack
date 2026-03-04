"""CLI for wowpack."""

import typer

from wowpack.packager import Options, Packager, SkipPackaging

app = typer.Typer(
    context_settings={'help_option_names': ['-h', '--help']},
    add_completion=False,
    help='Package and publish World of Warcraft addons.',
)


def _parse_file_template(value: str) -> tuple[str, str]:
    """Split a ``file template:label template`` option value."""
    file_template, _, label_template = value.partition(':')
    if not file_template:
        file_template = '{package-name}-{project-version}{nolib}{classic}'
    if not label_template:
        label_template = '{project-version}{classic}{nolib}'
    return file_template, label_template


@app.command()
def release(
    skip_copying: bool = typer.Option(
        False, '-c', '--skip-copying', help='Skip copying files into the package directory.'
    ),
    skip_zipfile: bool = typer.Option(False, '-z', '--skip-zipfile', help='Skip zip file creation.'),
    skip_externals: bool = typer.Option(
        False, '-e', '--skip-externals', help='Skip checkout of external repositories.'
    ),
    skip_localization: bool = typer.Option(
        False, '-l', '--skip-localization', help='Skip @localization@ keyword replacement.'
    ),
    skip_cf_upload: bool = typer.Option(
        False, '-L', '--skip-cf-upload', help='Only do @localization@ keyword replacement (skip upload to CurseForge).'
    ),
    skip_upload: bool = typer.Option(False, '-d', '--skip-upload', help='Skip uploading.'),
    unix_line_endings: bool = typer.Option(
        False, '-u', '--unix-line-endings', help='Use LF instead of CRLF as the line ending for all text files.'
    ),
    overwrite: bool = typer.Option(
        False, '-o', '--overwrite', help='Keep existing package directory, overwriting its contents.'
    ),
    nolib: bool = typer.Option(
        False, '-s', '--nolib', help='Create a stripped-down "nolib" package without externals.'
    ),
    split: bool = typer.Option(
        False, '-S', '--split', help='Create a package supporting multiple game types from a single TOC file.'
    ),
    topdir: str = typer.Option('', '-t', '--topdir', help='Set top-level directory of the checkout.'),
    releasedir: str = typer.Option('', '-r', '--releasedir', help='Set directory containing the package directory.'),
    curse_id: str = typer.Option(
        '',
        '-p',
        '--curse-id',
        help='Set the project id used on CurseForge for localization and uploading. (Use 0 to unset the TOC value)',
    ),
    wowi_id: str = typer.Option(
        '',
        '-w',
        '--wowi-id',
        help='Set the addon id used on WoWInterface for uploading. (Use 0 to unset the TOC value)',
    ),
    wago_id: str = typer.Option(
        '',
        '-a',
        '--wago-id',
        help='Set the project id used on Wago Addons for uploading. (Use 0 to unset the TOC value)',
    ),
    game_version: str = typer.Option(
        '', '-g', '--game-version', help='Set the game version or game type to use for uploading.'
    ),
    pkgmeta: str = typer.Option('', '-m', '--pkgmeta', help='Set the pkgmeta file to use.'),
    filename: str = typer.Option(
        '',
        '-n',
        '--filename',
        help='Set the package zip file name and upload label ("{file template}:{label template}").',
    ),
) -> None:
    """Generate an addon zip file from a Git, SVN, or Mercurial checkout."""
    options_game_type = ''
    options_game_version = ''
    options_game_type_version: dict[str, str] = {}
    options_game_type_interface: dict[str, str] = {}
    if game_version:
        lowered = game_version.lower()
        aliases = {'mainline': 'retail', 'camelot': 'forever'}
        if lowered in aliases:
            options_game_type = aliases[lowered]
        elif lowered in ('retail', 'classic', 'bcc', 'wrath', 'cata', 'titan', 'forever'):
            options_game_type = lowered
        else:
            from wowpack.flavors import parse_game_version

            try:
                parsed_versions, parsed_interfaces = parse_game_version(lowered)
            except ValueError as error:
                typer.echo(f'Invalid argument for option "-g" ({error})', err=True)
                raise typer.Exit(code=1) from error
            options_game_type = '' if len(parsed_versions) > 1 else next(iter(parsed_versions))
            options_game_version = lowered
            options_game_type_version = parsed_versions
            options_game_type_interface = parsed_interfaces

    file_template, label_template = (
        _parse_file_template(filename)
        if filename
        else (
            '{package-name}-{project-version}{nolib}{classic}',
            '{project-version}{classic}{nolib}',
        )
    )

    options = Options(
        skip_copying=skip_copying,
        skip_zipfile=skip_zipfile,
        skip_externals=skip_externals,
        skip_localization=skip_localization,
        skip_cf_upload=skip_cf_upload,
        skip_upload=skip_upload,
        unix_line_endings=unix_line_endings,
        overwrite=overwrite,
        nolib=nolib,
        split=split,
        topdir=topdir,
        releasedir=releasedir,
        slug=curse_id,
        addonid=wowi_id,
        wagoid=wago_id,
        game_version=options_game_version,
        game_type=options_game_type,
        game_type_version=options_game_type_version,
        game_type_interface=options_game_type_interface,
        pkgmeta_file=pkgmeta,
        file_template=file_template,
        label_template=label_template,
    )
    if nolib:
        options.skip_externals = True
    packager = Packager(options)
    try:
        exit_code = packager.run()
    except SkipPackaging as skip:
        typer.echo(skip)
        raise typer.Exit(code=0) from skip
    raise typer.Exit(code=exit_code)


if __name__ == '__main__':
    app()
