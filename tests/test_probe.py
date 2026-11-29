"""Classification rules for `probe`, driven by synthetic responses (no network)."""

from __future__ import annotations

import io
from typing import Any

import pytest

from foxfetch import probe as probe_module


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, *, status: int = 200, url: str = "https://x.test/", content_type: str = "text/html") -> None:
        super().__init__(body)
        self.status = status
        self._url = url
        self.headers = {"Content-Type": content_type}
        self.headers_obj = None

    def geturl(self) -> str:
        return self._url

    def getcode(self) -> int:
        return self.status


class _Headers(dict):
    def get_content_charset(self) -> str:
        return "utf-8"


@pytest.fixture()
def fake_fetch(monkeypatch: pytest.MonkeyPatch):
    def install(body: str, *, status: int = 200) -> None:
        response = FakeResponse(body.encode("utf-8"), status=status)
        response.headers = _Headers({"Content-Type": "text/html"})  # type: ignore[assignment]

        def urlopen(request: Any, timeout: float = 0, context: Any = None) -> FakeResponse:
            return response

        monkeypatch.setattr(probe_module.urllib.request, "urlopen", urlopen)

    return install


DOCUMENT = "<html><body><h1>Example</h1><p>" + ("word " * 60) + "</p></body></html>"


def test_plain_document_needs_no_engine(fake_fetch) -> None:
    fake_fetch(DOCUMENT)
    result = probe_module.probe("https://x.test/")
    assert result["verdict"] == "plain_http"
    assert result["status"] == 200


def test_cloudflare_marker_is_blocked(fake_fetch) -> None:
    fake_fetch("<html><body><script>window.cf_chl_opt={}</script><div id='cf-chl'>checking</div></body></html>")
    result = probe_module.probe("https://x.test/")
    assert result["verdict"] == "blocked"
    assert any("Cloudflare" in item["detail"] for item in result["evidence"])


def test_forbidden_status_is_blocked(fake_fetch) -> None:
    fake_fetch(DOCUMENT, status=403)
    result = probe_module.probe("https://x.test/")
    assert result["verdict"] == "blocked"
    assert any(item["kind"] == "status" and "403" in item["detail"] for item in result["evidence"])


def test_empty_mount_point_needs_engine(fake_fetch) -> None:
    fake_fetch("<html><body><div id=\"root\"></div><script src=\"/app.js\"></script></body></html>")
    result = probe_module.probe("https://x.test/")
    assert result["verdict"] == "needs_engine"
    assert any(item["kind"] == "skeleton" for item in result["evidence"])


def test_thin_text_needs_engine(fake_fetch) -> None:
    fake_fetch("<html><body><div>loading</div></body></html>")
    assert probe_module.probe("https://x.test/")["verdict"] == "needs_engine"


def test_noscript_hint_is_reported(fake_fetch) -> None:
    hint = "x" * 60
    fake_fetch(f"<html><body><noscript>{hint}</noscript><p>hi</p></body></html>")
    result = probe_module.probe("https://x.test/")
    assert result["verdict"] == "needs_engine"
    assert any(item["kind"] == "noscript" for item in result["evidence"])


def test_transport_error_is_reported_as_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(request: Any, timeout: float = 0, context: Any = None) -> None:
        raise OSError("no route to host")

    monkeypatch.setattr(probe_module.urllib.request, "urlopen", boom)
    result = probe_module.probe("https://x.test/")
    assert result["verdict"] == "blocked"
    assert any(item["kind"] == "transport" for item in result["evidence"])
    assert result["ok"] is True  # the probe succeeded; the site did not answer
