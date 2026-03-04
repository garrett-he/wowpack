"""Tests for the uploaders using a mocked HTTP layer."""

import json
from typing import Any

import pytest
import requests

from wowpack.packager import Packager
from wowpack.uploaders import (
    _dedupe,
    _handle_response,
    _sort_versions_desc,
    _unique_by_filename,
    upload_curseforge,
    upload_github,
    upload_wago,
    upload_wowinterface,
)


class FakeResponse:
    """A minimal stand-in for requests.Response."""

    def __init__(self, status_code: int, payload: Any = None, text: str = '') -> None:
        """Store the status code, JSON payload and text body."""
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> Any:
        """Return the stored JSON payload."""
        return self._payload

    def raise_for_status(self) -> None:
        """Raise when the status code indicates an error."""
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code}')


def test_sort_versions_desc() -> None:
    """Versions sort numerically in descending order and deduplicate."""
    assert _sort_versions_desc(['11.2.0', '11.0.5', '11.2.0']) == ['11.2.0', '11.0.5']
    assert _sort_versions_desc(['1.9.0', '1.10.0']) == ['1.10.0', '1.9.0']


def test_dedupe() -> None:
    """Comma joined version lists are checked without false substring hits."""
    assert _dedupe('11.0.0,11.1.0', '11.1.0') is False
    assert _dedupe('11.0.0,11.1.0', '11.2.0') is True


def test_unique_by_filename() -> None:
    """Release metadata entries deduplicate by filename keeping the first."""
    releases = [
        {'filename': 'a.zip', 'version': '1'},
        {'filename': 'a.zip', 'version': '2'},
        {'filename': 'b.zip', 'version': '2'},
    ]
    expected = [{'filename': 'a.zip', 'version': '1'}, {'filename': 'b.zip', 'version': '2'}]
    assert _unique_by_filename(releases) == expected


def test_handle_response_none(capsys: pytest.CaptureFixture[str]) -> None:
    """A failed request reports failure."""
    assert _handle_response(None, {200: 'ok'}, {}) is False


def test_handle_response_ok(capsys: pytest.CaptureFixture[str]) -> None:
    """Expected status codes report success."""
    assert _handle_response(FakeResponse(200), {200: 'Success!'}, {}) is True
    assert 'Success!' in capsys.readouterr().out


def test_handle_response_error(capsys: pytest.CaptureFixture[str]) -> None:
    """Unexpected status codes print the body and report failure."""
    assert _handle_response(FakeResponse(500, text='boom'), {}, {}) is False
    assert 'boom' in capsys.readouterr().out


def test_upload_curseforge_success(packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A CurseForge upload matches versions and posts the file."""
    calls: list[tuple[str, str]] = []

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        calls.append((method, url))
        if url.endswith('/versions'):
            return FakeResponse(200, [{'name': '11.2.0', 'id': 51, 'gameVersionTypeID': 517}])
        return FakeResponse(200)

    monkeypatch.setattr('requests.request', fake_request)
    assert upload_curseforge(packager, 'rel', archive, 'v1.0.0', 'release', 'https://wow.curseforge.com', 'test')
    assert calls[0] == ('GET', 'https://wow.curseforge.com/api/game/wow/versions')
    assert calls[1] == ('POST', 'https://wow.curseforge.com/api/projects/test/upload-file')


def test_upload_curseforge_no_token(packager: Packager) -> None:
    """Without a project slug or token the upload is silently skipped."""
    assert upload_curseforge(packager, 'rel', 'a.zip', 'v1', 'release', '', '') is True


def test_upload_curseforge_version_fetch_failure(
    packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed versions fetch skips the upload."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(500)

    monkeypatch.setattr('requests.request', fake_request)
    assert not upload_curseforge(packager, 'rel', archive, 'v1', 'release', 'https://wow.curseforge.com', 'test')
    assert 'Skipping upload to CurseForge' in capsys.readouterr().out


def test_upload_wowinterface_success(packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A WoWInterface upload maps compatible versions and posts the archive."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith('compatible.json'):
            return FakeResponse(200, [{'id': '11.2.0', 'game': 'Retail'}])
        return FakeResponse(202)

    monkeypatch.setattr('requests.request', fake_request)
    assert upload_wowinterface(packager, 'rel', archive, 'v1.0.0', 'v1.0.0', '1234', 'release', None)


def test_upload_wowinterface_requires_token(packager: Packager) -> None:
    """Without an addon id the upload is skipped."""
    assert upload_wowinterface(packager, 'rel', 'a.zip', 'v1', None, '', 'release', None) is True


def test_upload_wago_success(packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Wago upload resolves supported patches and posts the archive."""

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if url.endswith('/api/data/game'):
            return FakeResponse(200, {'patches': {'retail': ['11.2.0', '11.2.5']}})
        return FakeResponse(200)

    monkeypatch.setattr('requests.request', fake_request)
    assert upload_wago(packager, 'rel', archive, 'v1.0.0', '42', 'release')


def test_upload_wago_requires_token(packager: Packager) -> None:
    """Without a Wago id the upload is skipped."""
    assert upload_wago(packager, 'rel', 'a.zip', 'v1', '', 'release') is True


def test_upload_github_creates_release(packager: Packager, archive: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A GitHub release is created and the archive plus release.json uploaded."""
    created: dict[str, Any] = {}

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        if method == 'GET':
            return FakeResponse(404)
        if method == 'POST' and url.endswith('/releases'):
            created['payload'] = kwargs.get('json')
            return FakeResponse(201, {'id': 7})
        if 'uploads.github.com' in url:
            created.setdefault('assets', []).append(kwargs.get('data'))
            return FakeResponse(201)
        return FakeResponse(200)

    monkeypatch.setattr('requests.request', fake_request)
    assert upload_github(packager, 'rel', archive, '', 'v1.0.0', 'v1.0.0', 'release', 'example/test', 'v1.0.0')
    assert created['payload']['tag_name'] == 'v1.0.0'
    assert created['payload']['prerelease'] is False
    assert len(created['assets']) == 2
    release_json = json.loads(created['assets'][-1])
    assert release_json['releases'][0]['filename'] == 'TestAddon.zip'
    assert release_json['releases'][0]['metadata'] == [{'flavor': 'mainline', 'interface': 110200}]


def test_upload_github_no_token(packager: Packager) -> None:
    """Without a GitHub token the upload is skipped."""
    packager.github_token = ''
    assert upload_github(packager, 'rel', 'a.zip', '', 'v1', None, 'release', 'example/test', 'v1') is True
