"""Shaping rules that used to be wrong.

The byte-sliced clip is the regression this file exists for: slicing the encoded bytes
and decoding the fragment produced a trailing U+FFFD on every truncated Chinese string.
"""

from __future__ import annotations

import json

import pytest

from foxfetch.shapes import as_text, clip_text, dumps, failure, tail


@pytest.mark.parametrize("limit", [1, 2, 3, 4, 5, 7, 10, 13, 20, 41])
def test_clip_never_splits_a_character(limit: int) -> None:
    text = "中文测试内容重复中文测试内容"
    clipped, truncated, total = clip_text(text, limit)
    assert truncated is True
    assert total == len(text.encode("utf-8"))
    assert "\ufffd" not in clipped, f"replacement character leaked into {clipped!r}"
    assert text.startswith(clipped)


def test_clip_keeps_the_original_when_it_fits() -> None:
    text = "短文本"
    clipped, truncated, total = clip_text(text, 1024)
    assert (clipped, truncated, total) == (text, False, len(text.encode("utf-8")))


def test_clip_of_pure_ascii_is_exact() -> None:
    clipped, truncated, _ = clip_text("abcdef", 3)
    assert (clipped, truncated) == ("abc", True)


def test_as_text_and_dumps_are_json_safe() -> None:
    assert as_text("plain") == "plain"
    assert json.loads(as_text({"a": 1})) == {"a": 1}
    assert "object" in dumps(object())


def test_tail_keeps_the_newest_items_and_tolerates_garbage() -> None:
    assert tail([1, 2, 3, 4], 2) == [3, 4]
    assert tail(None, 5) == []
    assert tail("not a list", 5) == []
    assert tail([1, 2], 0) == []


def test_failure_always_carries_a_known_kind() -> None:
    assert failure("boom", kind="js")["error_kind"] == "js"
    assert failure("boom", kind="nonsense")["error_kind"] == "internal"
    assert failure("boom")["ok"] is False


def test_purge_deletes_fresh_artifacts_but_spares_the_kept_one(tmp_path, monkeypatch) -> None:
    from foxfetch import shapes

    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    keep = artifacts / "keep.txt"
    drop = artifacts / "drop.txt"
    keep.write_text("user still needs this", encoding="utf-8")
    drop.write_text("throwaway", encoding="utf-8")

    class Settings:
        home = tmp_path
        artifact_ttl_seconds = 86400
        artifact_max_bytes = 10**9

        @property
        def artifacts(self):
            return artifacts

    monkeypatch.setattr(shapes, "SETTINGS", Settings())
    result = shapes.purge_artifacts(protect=[str(keep)])
    assert result["removed"] == 1
    assert keep.exists() and not drop.exists()
