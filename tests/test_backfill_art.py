"""Tests for scripts/backfill_art.py — synthetic trees on tmp_path only,
no network: the reader, the MusicBrainz lookup and the archive fetch are
faked at the module seams."""

import importlib.util
import pathlib
import sys
from types import SimpleNamespace

_REPO = pathlib.Path(__file__).parent.parent

_spec = importlib.util.spec_from_file_location(
    "backfill_art", _REPO / "scripts" / "backfill_art.py"
)
backfill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backfill)

JPEG = b"\xff\xd8\xff" + b"fake-jpeg-body"
MBID = "07e0f4a5-2c8e-4f5d-9a1b-3c4d5e6f7a8b"


def stage_album(root: pathlib.Path) -> pathlib.Path:
    folder = root / "Artist" / "2001 Album"
    folder.mkdir(parents=True)
    (folder / "01 - Song.flac").write_bytes(b"not audio")
    return folder


def reader_tags_only(path, easy=False):
    return {"artist": ["Artist"], "album": ["Album"], "release_id": [MBID]}


def reader_with_embedded(path, easy=False):
    if easy:
        return {"artist": ["Artist"], "album": ["Album"], "release_id": [MBID]}
    return SimpleNamespace(pictures=[SimpleNamespace(mime="image/jpeg", data=JPEG)])


def no_sleep(monkeypatch):
    # resolve() waits 1.1 s per MusicBrainz lookup; tests make many.
    monkeypatch.setattr(backfill.time, "sleep", lambda seconds: None)


def test_only_artless_flat_albums_match(tmp_path):
    album = stage_album(tmp_path)
    assert backfill._is_artless_album(album)
    (album / "cover.jpg").write_bytes(JPEG)
    assert not backfill._is_artless_album(album)  # ships art now
    assert not backfill._is_artless_album(tmp_path / "Artist")  # a shelf: subfolders only


def test_embedded_picture_beats_the_archive(tmp_path, monkeypatch):
    album = stage_album(tmp_path)
    monkeypatch.setattr(backfill, "reader", reader_with_embedded)
    monkeypatch.setattr(
        backfill, "mb_release_types", lambda *a, **k: (_ for _ in ()).throw(AssertionError())
    )
    monkeypatch.setattr(
        backfill, "_caa_front", lambda *a, **k: (_ for _ in ()).throw(AssertionError())
    )

    source, data, ext = backfill.resolve(album)

    assert (source, ext) == ("embedded picture", ".jpg")
    assert data == JPEG


def test_archive_fallback_and_the_hand_scan_reason(tmp_path, monkeypatch):
    album = stage_album(tmp_path)
    monkeypatch.setattr(backfill, "reader", reader_tags_only)
    monkeypatch.setattr(
        backfill,
        "mb_release_types",
        lambda *a, **k: {"primary": "Album", "secondary": set(), "group": "the-group"},
    )
    monkeypatch.setattr(
        backfill, "_caa_front", lambda rid, gid, timeout=15: JPEG if gid == "the-group" else None
    )
    no_sleep(monkeypatch)

    source, data, _ext = backfill.resolve(album)
    assert (source, data) == ("Cover Art Archive", JPEG)  # the group front answered

    monkeypatch.setattr(backfill, "_caa_front", lambda *a, **k: None)
    source, data, _ext = backfill.resolve(album)
    assert (source, data) == ("nothing in the Cover Art Archive", None)


def test_main_dry_run_reports_then_apply_writes(tmp_path, monkeypatch, capsys):
    album = stage_album(tmp_path)
    monkeypatch.setattr(backfill, "reader", reader_tags_only)
    monkeypatch.setattr(
        backfill,
        "mb_release_types",
        lambda *a, **k: {"primary": "Album", "secondary": set(), "group": "the-group"},
    )
    monkeypatch.setattr(backfill, "_caa_front", lambda rid, gid, timeout=15: JPEG)
    no_sleep(monkeypatch)

    monkeypatch.setattr(sys, "argv", ["backfill_art.py", "--root", str(tmp_path)])
    assert backfill.main() == 0
    assert not (album / "cover.jpg").exists()
    assert "would write" in capsys.readouterr().out

    monkeypatch.setattr(sys, "argv", ["backfill_art.py", "--root", str(tmp_path), "--apply"])
    assert backfill.main() == 0
    assert (album / "cover.jpg").read_bytes() == JPEG
    out = capsys.readouterr().out
    assert "1 covers found · 0 need a hand scan" in out
