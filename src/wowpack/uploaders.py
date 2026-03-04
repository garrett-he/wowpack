"""Deployment of the addon zipfile to CurseForge, WoWInterface, Wago and GitHub."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from typing import TYPE_CHECKING, Any, Protocol

import requests

from wowpack.flavors import (
    CURSE_DEFAULT_GAME_ID,
    CURSE_GAME_IDS,
    GAME_FLAVOR,
    WAGO_TYPES,
    WOWI_DEFAULT_TYPE,
    WOWI_TYPES,
)

if TYPE_CHECKING:
    from wowpack.packager import Packager

RETRY_ATTEMPTS = 3
RETRY_DELAY = 10


class _ResponseLike(Protocol):
    """The subset of response attributes the upload helpers rely on."""

    @property
    def status_code(self) -> int:
        """HTTP status code of the response."""
        ...

    @property
    def text(self) -> str:
        """Decoded text body of the response."""
        ...


def _request(method: str, url: str, **kwargs: Any) -> requests.Response | None:
    """Perform a request with retries, returning None when all attempts fail."""
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            return requests.request(method, url, timeout=120, **kwargs)
        except requests.RequestException as error:
            if attempt == RETRY_ATTEMPTS:
                print(f'Error! {error}', file=sys.stderr)
                return None
            time.sleep(RETRY_DELAY)
    return None


def _sort_versions_desc(versions: list[str]) -> list[str]:
    def key(version: str) -> tuple[int, ...]:
        parts = re.findall(r'\d+', version)
        return tuple(int(part) for part in parts) if parts else (0,)

    return sorted(set(versions), key=key, reverse=True)


def _dedupe(current: str, version: str) -> bool:
    return f',{version},' not in f',{current},'


def _read_changelog(packager: Packager) -> str:
    if packager.changelog_path and os.path.isfile(packager.changelog_path):
        with open(packager.changelog_path, encoding='utf-8', errors='surrogateescape') as handle:
            return handle.read()
    return ''


def _read_file_bytes(path: str) -> bytes:
    """Read a file as bytes for multipart uploads."""
    with open(path, 'rb') as handle:
        return handle.read()


def _handle_response(response: _ResponseLike | None, ok_codes: dict[int, str], errors: dict[int, str]) -> bool:
    if response is None:
        print()
        return False
    code = response.status_code
    if code in ok_codes:
        print(ok_codes[code])
        print()
        return True
    if code in errors:
        print(errors[code])
    else:
        print(f'Error! ({code})')
        if response.text:
            print(response.text)
    print()
    return False


def upload_curseforge(
    packager: Packager, releasedir: str, archive: str, archive_label: str, file_type: str, project_site: str, slug: str
) -> bool:
    """Upload the archive to CurseForge; returns ``True`` on success."""
    del releasedir
    if packager.opts.skip_cf_upload or not slug or not packager.cf_token or not project_site:
        return True

    versions_response = _request(
        'GET', f'{project_site}/api/game/wow/versions', headers={'x-api-token': packager.cf_token}
    )
    try:
        cf_versions: list[dict[str, Any]] = versions_response.json() if versions_response else []
    except ValueError:
        cf_versions = []
    game_versions: list[str] = []
    version_ids: list[int] = []
    if isinstance(cf_versions, list) and cf_versions and 'errorMessage' not in str(cf_versions):
        seen: set[str] = set()
        for game_type, type_versions in packager.game_type_version.items():
            game_id = CURSE_GAME_IDS.get(game_type, CURSE_DEFAULT_GAME_ID)
            typed = [v for v in cf_versions if v.get('gameVersionTypeID') == game_id]
            for version in type_versions.split(':'):
                if not version:
                    continue
                exact = [v for v in typed if v.get('name') == version]
                if exact:
                    match = exact[0]
                else:
                    invalid_version = version
                    # Grab the next highest version (try to avoid testing versions).
                    lower = [v for v in typed if str(v.get('name', '')) < version]
                    pool = [max(lower, key=lambda v: v.get('id', 0))] if lower else typed
                    match = max(pool, key=lambda v: v.get('id', 0)) if pool else None
                    if match:
                        print(
                            f'WARNING: No CurseForge game version match for "{invalid_version}", '
                            f'using "{match["name"]}"',
                            file=sys.stderr,
                        )
                    else:
                        print(
                            f'WARNING: No CurseForge game version match for "{invalid_version}", ignoring',
                            file=sys.stderr,
                        )
                if match and match['name'] not in seen:
                    seen.add(match['name'])
                    game_versions.append(match['name'])
                    version_ids.append(match['id'])
    if not version_ids:
        print('Error fetching game version info from CurseForge.')
        print()
        print('Skipping upload to CurseForge.')
        print()
        return False

    payload: dict[str, Any] = {
        'displayName': archive_label,
        'gameVersions': version_ids,
        'releaseType': file_type,
        'changelog': _read_changelog(packager),
        'changelogType': packager.changelog_markup,
    }
    if packager.relations:
        payload['relations'] = {
            'projects': [{'slug': name, 'type': relation_type} for name, relation_type in packager.relations.items()]
        }

    print(
        f'Uploading {os.path.basename(archive)} ({",".join(_sort_versions_desc(game_versions))} {file_type}) '
        f'to https://wow.curseforge.com/projects/{slug}'
    )
    with open(archive, 'rb') as file_handle:
        response = _request(
            'POST',
            f'{project_site}/api/projects/{slug}/upload-file',
            headers={'x-api-token': packager.cf_token},
            data={'metadata': json.dumps(payload)},
            files={'file': (os.path.basename(archive), file_handle, 'application/zip')},
        )
    return _handle_response(response, {200: 'Success!'}, {302: 'Error!', 404: f'Error! No project for "{slug}" found.'})


def upload_wowinterface(
    packager: Packager,
    releasedir: str,
    archive: str,
    archive_version: str,
    tag: str | None,
    addonid: str,
    file_type: str,
    wowi_changelog_path: str | None,
) -> bool:
    """Upload the archive to WoWInterface; returns ``True`` on success."""
    del releasedir, file_type
    if not tag or not addonid or not packager.wowi_token:
        return True

    versions_response = _request('GET', 'https://api.wowinterface.com/addons/compatible.json')
    try:
        wowi_versions: list[dict[str, Any]] = versions_response.json() if versions_response else []
    except ValueError:
        wowi_versions = []
    compatible: list[str] = []
    if isinstance(wowi_versions, list) and wowi_versions:
        for game_type, type_versions in packager.game_type_version.items():
            wowi_type = WOWI_TYPES.get(game_type, WOWI_DEFAULT_TYPE)
            typed = [v for v in wowi_versions if v.get('game') == wowi_type]
            for version in type_versions.split(':'):
                if not version:
                    continue
                exact = [v for v in wowi_versions if v.get('id') == version]
                if exact:
                    match = exact[0]
                else:
                    invalid_version = version
                    lower = [v for v in typed if str(v.get('id', '')) < version]
                    pool = [max(lower, key=lambda v: v['id'])] if lower else typed
                    match = max(pool, key=lambda v: v['id']) if pool else None
                    if match:
                        print(
                            f'WARNING: No WoWInterface game version match for "{invalid_version}", '
                            f'using "{match["id"]}"',
                            file=sys.stderr,
                        )
                    else:
                        print(
                            f'WARNING: No WoWInterface game version match for "{invalid_version}", '
                            f'"{wowi_type}" is not supported, ignoring',
                            file=sys.stderr,
                        )
                if match and _dedupe(','.join(compatible), match['id']):
                    compatible.append(match['id'])
        compatible = _sort_versions_desc(compatible)
    if not compatible:
        print('Error fetching game version info from https://api.wowinterface.com/addons/compatible.json')
        print()
        print('Skipping upload to WoWInterface.')
        print()
        return False

    data: dict[str, str] = {
        'id': addonid,
        'version': archive_version,
        'compatible': ','.join(compatible),
    }
    files: dict[str, tuple[Any, ...]] = {}
    changelog_content = None
    if wowi_changelog_path and os.path.isfile(wowi_changelog_path):
        changelog_content = _read_file_bytes(wowi_changelog_path)
    elif packager.manual_changelog or packager.changelog_markup == 'markdown':
        changelog_content = _read_file_bytes(packager.changelog_path)
    if changelog_content is not None:
        files['changelog'] = (None, changelog_content)
    if not packager.meta.wowi_archive:
        data['archive'] = 'No'
    files['updatefile'] = (os.path.basename(archive), _read_file_bytes(archive), 'application/zip')

    print(
        f'Uploading {os.path.basename(archive)} ({",".join(compatible)}) to https://www.wowinterface.com/downloads/info{addonid}'
    )
    response = _request(
        'POST',
        'https://api.wowinterface.com/addons/update',
        headers={'x-api-token': packager.wowi_token},
        data=data,
        files=files,
    )
    return _handle_response(
        response,
        {202: 'Success!'},
        {
            401: f'Error! No addon for id "{addonid}" found or you do not have permission to upload files.',
            403: 'Error! Incorrect api key or you do not have permission to upload files.',
        },
    )


def upload_wago(
    packager: Packager, releasedir: str, archive: str, archive_label: str, wagoid: str, file_type: str
) -> bool:
    """Upload the archive to Wago Addons; returns ``True`` on success."""
    del releasedir
    if not wagoid or not packager.wago_token:
        return True

    versions_response = _request('GET', 'https://addons.wago.io/api/data/game')
    try:
        patches: dict[str, Any] = (versions_response.json() or {}).get('patches', {}) if versions_response else {}
    except ValueError:
        patches = {}
    game_versions: list[str] = []
    support_properties: list[str] = []
    if isinstance(patches, dict) and patches:
        for game_type, type_versions in packager.game_type_version.items():
            wago_type = WAGO_TYPES.get(game_type, game_type)
            available = patches.get(wago_type, [])
            matched: list[str] = []
            for version in type_versions.split(':'):
                if not version:
                    continue
                if version not in available:
                    invalid_version = version
                    lower = [v for v in available if v < version]
                    if lower:
                        version = max(lower)
                    elif available:
                        version = max(available)
                    if version in available:
                        print(
                            f'WARNING: No Wago game version match for "{invalid_version}", using "{version}"',
                            file=sys.stderr,
                        )
                    else:
                        print(f'WARNING: No Wago game version match for "{invalid_version}", ignoring', file=sys.stderr)
                if version and _dedupe(','.join(game_versions), version):
                    matched.append(version)
                    game_versions.append(version)
            if matched:
                support_properties.append(
                    f'"supported_{wago_type}_patches": [{", ".join(json.dumps(v) for v in matched)}]'
                )
        game_versions = _sort_versions_desc(game_versions)
    if not support_properties:
        print('Error fetching game version info from https://addons.wago.io/api/data/game')
        print()
        print('Skipping upload to Wago.')
        print()
        return False

    stability = 'stable' if file_type == 'release' else file_type
    metadata = (
        '{\n  "label": '
        + json.dumps(archive_label)
        + ',\n  '
        + ',\n  '.join(support_properties)
        + ',\n  "stability": '
        + json.dumps(stability)
        + ',\n  "changelog": '
        + json.dumps(_read_changelog(packager))
        + '\n}'
    )
    print(
        f'Uploading {os.path.basename(archive)} ({",".join(game_versions)} {file_type}) to https://addons.wago.io/addons/{wagoid}'
    )
    with open(archive, 'rb') as file_handle:
        response = _request(
            'POST',
            f'https://addons.wago.io/api/projects/{wagoid}/version',
            headers={'authorization': f'Bearer {packager.wago_token}', 'accept': 'application/json'},
            data={'metadata': metadata},
            files={'file': (os.path.basename(archive), file_handle, 'application/zip')},
        )
    return _handle_response(
        response,
        {200: 'Success!', 201: 'Success!'},
        {302: 'Error!', 403: 'Error!', 404: f'Error! No Wago project for id "{wagoid}" found.'},
    )


def _github_headers(packager: Packager) -> dict[str, str]:
    return {'Accept': 'application/vnd.github.v3+json', 'Authorization': f'token {packager.github_token}'}


def _build_release_metadata(packager: Packager, project_version: str) -> list[dict[str, Any]]:
    """Build the release.json entries for the game flavors of this build."""
    del project_version
    metadata_list: list[dict[str, Any]] = []
    for game_type, interfaces in packager.game_type_interface.items():
        flavor = GAME_FLAVOR.get(game_type, game_type)
        if flavor == 'retail':
            flavor = 'mainline'
        for interface in filter(None, interfaces.split(':')):
            metadata_list.append({'flavor': flavor, 'interface': int(interface)})
    return metadata_list


def upload_github(
    packager: Packager,
    releasedir: str,
    archive: str,
    nolib_archive: str,
    archive_label: str,
    tag: str | None,
    file_type: str,
    project_github_slug: str,
    project_version: str,
) -> bool:
    """Create or update a GitHub release and upload the zipfile as an asset."""
    del releasedir, archive_label
    if not tag or not project_github_slug or not packager.github_token:
        return True

    archive_name = os.path.basename(archive)
    nolib_archive_name = os.path.basename(nolib_archive) if nolib_archive else ''
    metadata = _build_release_metadata(packager, project_version)
    releases_metadata: list[dict[str, Any]] = [
        {
            'name': packager.project,
            'version': project_version,
            'filename': archive_name,
            'nolib': False,
            'metadata': metadata,
        }
    ]
    if nolib_archive and os.path.isfile(nolib_archive):
        releases_metadata.append(
            {
                'name': packager.project,
                'version': project_version,
                'filename': nolib_archive_name,
                'nolib': True,
                'metadata': metadata,
            }
        )

    headers = _github_headers(packager)
    # Fetch or create the release.
    existing = _request(
        'GET', f'https://api.github.com/repos/{project_github_slug}/releases/tags/{tag}', headers=headers
    )
    release_id = ''
    metadata_url = ''
    if existing is not None and existing.status_code == 200:
        release_id = str(existing.json().get('id', ''))
    if release_id:
        print(f'Updating GitHub release: https://github.com/{project_github_slug}/releases/tag/{tag}')
        release_url = f'https://api.github.com/repos/{project_github_slug}/releases/{release_id}'
        method = 'PATCH'
        # Combine version info from an existing release.json asset.
        assets = _request(
            'GET', f'https://api.github.com/repos/{project_github_slug}/releases/{release_id}/assets', headers=headers
        )
        if assets is not None and assets.status_code == 200:
            asset = next((a for a in assets.json() if a.get('name') == 'release.json'), None)
            if asset:
                metadata_url = asset.get('url', '')
    else:
        print(f'Creating GitHub release: https://github.com/{project_github_slug}/releases/tag/{tag}')
        release_url = f'https://api.github.com/repos/{project_github_slug}/releases'
        method = 'POST'

    payload = {
        'tag_name': tag,
        'name': tag,
        'body': _read_changelog(packager),
        'draft': False,
        'prerelease': file_type != 'release',
    }
    response = _request(method, release_url, headers=headers, json=payload)
    if response is None or response.status_code not in (200, 201):
        return _handle_response(response, {}, {})

    if not release_id:
        release_id = str(response.json().get('id', ''))

    ok = _upload_github_asset(
        packager, project_github_slug, release_id, archive_name, archive, metadata_url, releases_metadata
    )
    if nolib_archive and os.path.isfile(nolib_archive):
        ok = ok and _upload_github_asset(
            packager,
            project_github_slug,
            release_id,
            nolib_archive_name,
            nolib_archive,
            metadata_url,
            releases_metadata,
        )
    ok = ok and _upload_github_asset(
        packager, project_github_slug, release_id, 'release.json', '', metadata_url, releases_metadata
    )
    print()
    return ok


def _upload_github_asset(
    packager: Packager,
    project_github_slug: str,
    release_id: str,
    file_name: str,
    file_path: str,
    metadata_url: str,
    releases_metadata: list[dict[str, Any]],
) -> bool:
    """Upload one release asset, handling release.json metadata merging."""
    headers = _github_headers(packager)
    if file_name == 'release.json':
        releases = list(releases_metadata)
        if metadata_url:
            previous = _request('GET', metadata_url, headers={**headers, 'Accept': 'application/octet-stream'})
            if previous is not None and previous.status_code == 200:
                try:
                    releases = _unique_by_filename(releases + previous.json().get('releases', []))
                except (ValueError, AttributeError):
                    print('Warning: Unable to update release.json', file=sys.stderr)
            else:
                print('Warning: Unable to update release.json', file=sys.stderr)
        content = json.dumps({'releases': releases}, separators=(',', ':')).encode()
    else:
        with open(file_path, 'rb') as handle:
            content = handle.read()

    # Delete an existing asset with the same name (editing a release).
    assets = _request(
        'GET', f'https://api.github.com/repos/{project_github_slug}/releases/{release_id}/assets', headers=headers
    )
    if assets is not None and assets.status_code == 200:
        for asset in assets.json():
            if asset.get('name') == file_name:
                _request(
                    'DELETE',
                    f'https://api.github.com/repos/{project_github_slug}/releases/assets/{asset["id"]}',
                    headers=headers,
                )

    content_type = 'application/json' if file_name == 'release.json' else 'application/zip'
    print(f'Uploading {file_name}... ', end='')
    response = _request(
        'POST',
        f'https://uploads.github.com/repos/{project_github_slug}/releases/{release_id}/assets?name={file_name}',
        headers={**headers, 'Content-Type': content_type},
        data=content,
    )
    if response is not None and response.status_code == 201:
        print('Success!')
        return True
    if response is not None:
        print(f'Error ({response.status_code})')
        if response.text:
            print(response.text)
    else:
        print('Error')
    return False


def _unique_by_filename(releases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for release in releases:
        filename = release.get('filename')
        if not isinstance(filename, str) or filename in seen:
            continue
        seen.add(filename)
        unique.append(release)
    return unique
