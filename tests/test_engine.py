"""Pure helpers in the engine: URL matching, plain projection, cookie mapping, script shape."""

from __future__ import annotations

from foxfetch.engine import _handoff_script, _plain, _same_url, to_playwright_cookie


def test_same_url_tolerates_the_trailing_slash_browsers_add() -> None:
    assert _same_url("https://x.test/", "https://x.test") is True
    assert _same_url("https://x.test/a/", "https://x.test/a") is True
    assert _same_url("https://x.test/a", "https://x.test/b") is False


def test_plain_projection_survives_non_json_scalars() -> None:
    assert _plain(float("nan")) == "nan"
    assert _plain(float("-inf")) == "-inf"
    assert _plain(-0.0) == 0
    assert _plain({"a": (1, 2)}) == {"a": [1, 2]}
    assert isinstance(_plain(object()), str)


def test_samesite_default_maps_to_lax() -> None:
    # Firefox reports "Default"; Playwright rejects anything but the three named values.
    cookie = to_playwright_cookie({"name": "n", "value": "v", "domain": ".x.test", "sameSite": "Default"})
    assert cookie["sameSite"] == "Lax"
    assert cookie["expires"] == -1
    assert cookie["path"] == "/"


def test_samesite_explicit_values_are_kept() -> None:
    for value in ("Strict", "Lax", "None"):
        assert to_playwright_cookie({"name": "n", "sameSite": value})["sameSite"] == value


def test_cookie_flags_are_coerced_to_bools() -> None:
    cookie = to_playwright_cookie({"name": "n", "httpOnly": 1, "secure": "yes", "expires": 1700000000})
    assert cookie["httpOnly"] is True
    assert cookie["secure"] is True
    assert cookie["expires"] == 1700000000.0


def test_handoff_script_installs_identity_then_screenshots() -> None:
    script = _handoff_script(
        [{"name": "sid", "value": "abc", "domain": ".x.test", "path": "/", "expires": -1, "httpOnly": True, "secure": True, "sameSite": "Lax"}],
        {"token": "t0k"},
        "Firefox/160.0",
        "https://x.test/page",
    )
    assert 'channel: "chromium-headless-shell"' in script
    assert "addCookies(" in script
    assert "localStorage.setItem" in script
    assert "await browser.close()" in script  # no path may leak a browser process
    assert "Firefox/160.0" in script
