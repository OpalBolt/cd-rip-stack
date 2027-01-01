"""Tests for file_music.py — no NAS, fake readers, tiny non-audio files."""

import json
import zipfile
from datetime import date
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from mutagen.flac import error as FlacError

import skive.file_music as fm
from skive import musicbrainz as mb_mod
from skive.file_music import file_music as file_music_cmd


class FakeArgs:
    """Minimal argparse.Namespace for file-music."""


def _reader(tags_by_name):
    """Fake easy-mode mutagen reader: a plain dict per file, None unreadable."""

    def read(path, easy=True):
        return tags_by_name.get(Path(path).name)

    return read


def _stage_album(root: Path, source: str, folder: str, names: list[str]) -> Path:
    """Stage an album folder with placeholder track files."""
    album = root / "rip" / source / folder
    for name in names:
        path = album / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not really audio")
    return album


def _log_lines(root: Path) -> list[dict]:
    return [json.loads(line) for line in (root / "logs" / "rip.jsonl").read_text().splitlines()]


def _run(tmp_path, monkeypatch, capsys, args=None, run=None, gain_writes=None, art=None):
    """Run file-music over a temporary share; return (exit, stderr lines).

    Default fakes — the recorded ffmpeg output plus no-op tag writer and
    no-op art pass — keep the pre-ReplayGain/pre-art tests' exact stderr
    while the fill and the art resolution run; tests that care pass their
    own `run` / `gain_writes` / `art` (pass art=fm._resolve_art for the
    real priority order)."""
    monkeypatch.setenv("MUSIC_MOUNT", str(tmp_path))
    monkeypatch.setattr(fm, "_set_gain_tag", gain_writes or (lambda audio, key, value: True))
    monkeypatch.setattr(fm, "_resolve_art", art or (lambda folder, rid, group, note: None))
    code = 0
    with patch("skive.file_music.ensure_share"):
        try:
            file_music_cmd(args or FakeArgs(), run=run or _sample_run)
        except SystemExit as exc:
            code = exc.code
    return code, capsys.readouterr().err.splitlines()


BEATLES = {
    "artist": ["The Beatles"],
    "albumartist": ["The Beatles"],
    "album": ["Abbey Road"],
    "date": ["1969"],
    "tracknumber": ["1/12"],
    "title": ["Come Together"],
}


def test_the_aware_moves_articles():
    assert fm.the_aware("The Beatles") == "Beatles, The"
    assert fm.the_aware("a perfect circle") == "perfect circle, a"
    assert fm.the_aware("ABBA") == "ABBA"


def test_plain_album_files_by_its_own_tags(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - Come Together.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - Come Together.flac": BEATLES}))

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "01 - Come Together.flac").exists()
    assert not album.exists()
    assert err[0] == "ok    filed Abbey Road [FLAC]"
    assert err[-1].startswith("ok    1 filed \u00b7 ")
    notes = {
        line["name"]: line["status"]
        for line in _log_lines(tmp_path)
        if line["status"] in {"filed", "left"}
    }
    assert notes == {"Abbey Road [FLAC]": "filed"}


def test_track_names_come_from_tags_and_titles_sanitize(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "bandcamp", "Artist - Album", ["whatever name.mp3"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "whatever name.mp3": {
                    "artist": ["Artist"],
                    "album": ["Album: Special"],
                    "date": ["2020"],
                    "tracknumber": ["3"],
                    "title": ["Track/Title"],
                }
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2020 Album Special"
    assert (filed / "03 - Track-Title.mp3").exists()


def test_destination_folder_already_exists_defers_loudly(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - Come Together.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - Come Together.flac": BEATLES}))
    existing = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    existing.mkdir(parents=True)

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert (album / "01 - Come Together.flac").exists()  # untouched, never merged
    assert existing.is_dir() and list(existing.iterdir()) == []
    assert err[0].startswith("warn  left Abbey Road [FLAC]: ")
    assert "1969 Abbey Road" in err[0] and "already exists" in err[0]
    assert err[-1].startswith("warn  1 left \u00b7 ") or err[-1].startswith(
        "warn  0 filed \u00b7 1 left \u00b7 "
    )
    notes = [line for line in _log_lines(tmp_path) if line["status"] == "left"]
    assert notes and notes[0]["name"] == "Abbey Road [FLAC]"
    run = _log_lines(tmp_path)[0]["run"]
    assert (tmp_path / "logs" / "raw" / f"{run}.jsonl").exists()  # left albums keep raw


def test_nothing_to_file_exits_clean(tmp_path, monkeypatch, capsys):
    (tmp_path / "rip" / "cd").mkdir(parents=True)

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert err[-1] == "ok    nothing to file"


def test_no_readable_tags_album_is_left(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "other", "Mystery", ["a.wma"])
    monkeypatch.setattr(fm, "reader", _reader({}))

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert (album / "a.wma").exists()
    assert err[0].startswith("warn  left Mystery: no readable tags")


def test_interrupt_leaves_in_flight_album_whole(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Album One [FLAC]", ["01 - A.flac"])
    _stage_album(tmp_path, "cd", "Album Two [FLAC]", ["01 - B.flac"])
    tags = {"01 - A.flac": BEATLES, "01 - B.flac": BEATLES}
    real_reader = _reader(tags)

    def interrupting_reader(path, easy=True):
        if Path(path).name == "01 - B.flac":
            raise KeyboardInterrupt
        return real_reader(path, easy)

    monkeypatch.setattr(fm, "reader", interrupting_reader)

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 130
    assert (
        tmp_path / "library" / "Beatles, The" / "1969 Abbey Road" / "01 - Come Together.flac"
    ).exists()
    assert (tmp_path / "rip" / "cd" / "Album Two [FLAC]" / "01 - B.flac").exists()
    assert any("interrupted — still in rip/cd" in line for line in err)
    assert err[-1].startswith("fail  interrupted \u00b7 1 filed \u00b7 ")
    assert any(line["status"] == "interrupted" for line in _log_lines(tmp_path))
    run = _log_lines(tmp_path)[0]["run"]
    assert (tmp_path / "logs" / "raw" / f"{run}.jsonl").exists()


def test_folder_without_audio_is_neither_filed_nor_left(tmp_path, monkeypatch, capsys):
    (tmp_path / "rip" / "cd" / "Empty Album").mkdir(parents=True)
    (tmp_path / "rip" / "cd" / "Empty Album" / "cover.jpg").write_bytes(b"art")

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert not any("Empty Album" in line for line in err)


def test_staged_dir_mode_is_widened_not_carried(tmp_path, monkeypatch, capsys):
    """cyanrip stages album dirs 0700; the rename must not carry that mode
    into the library, where Navidrome reads the share as another user."""
    album = _stage_album(tmp_path, "cd", "Album [FLAC]", ["01 - Song.flac"])
    album.chmod(0o700)
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Song.flac": {
                    "artist": ["Artist"],
                    "album": ["Album"],
                    "date": ["2001"],
                    "tracknumber": ["1"],
                    "title": ["Song"],
                }
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2001 Album"
    assert (filed / "01 - Song.flac").exists()
    assert (filed.stat().st_mode & 0o777) == 0o755


def test_staged_folder_shape_is_preserved_not_flattened(tmp_path, monkeypatch, capsys):
    """Whatever shape cyanrip produced moves as-is: no flattening rule, and
    colliding track numbers never clobber (the second file keeps its name)."""
    album = _stage_album(
        tmp_path, "cd", "Greatest Hits [FLAC]", ["disc1/01 - Song.flac", "disc2/01 - Song.flac"]
    )
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Song.flac": {
                    "artist": ["Artist"],
                    "album": ["Greatest Hits"],
                    "date": ["2001"],
                    "tracknumber": ["1"],
                    "title": ["Song"],
                }
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2001 Greatest Hits"
    # Both discs moved with their subfolders; no name was clobbered.
    assert (filed / "disc1" / "01 - Song.flac").exists()
    assert (filed / "disc2" / "01 - Song.flac").exists()
    assert not (album / "disc1").exists()


def test_track_name_collision_keeps_the_staged_name(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "other", "Odd", ["a1.mp3", "a2.mp3"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "a1.mp3": {
                    "artist": ["Artist"],
                    "album": ["Odd"],
                    "date": ["2010"],
                    "tracknumber": ["1"],
                    "title": ["Same Title"],
                },
                "a2.mp3": {
                    "artist": ["Artist"],
                    "album": ["Odd"],
                    "date": ["2010"],
                    "tracknumber": ["1"],
                    "title": ["Same Title"],
                },
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2010 Odd"
    assert (filed / "01 - Same Title.mp3").exists()  # one renamed
    assert (filed / "a1.mp3").exists() or (filed / "a2.mp3").exists()  # one kept


def test_single_source_flag_files_only_that_source(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Album [FLAC]", ["01 - A.flac"])
    _stage_album(tmp_path, "bandcamp", "Band", ["b.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - A.flac": BEATLES,
                "b.flac": {
                    "artist": ["Band"],
                    "album": ["Band Album"],
                    "date": ["2011"],
                    "tracknumber": ["1"],
                    "title": ["B"],
                },
            }
        ),
    )
    args = FakeArgs()
    args.source = "bandcamp"

    code, _err = _run(tmp_path, monkeypatch, capsys, args=args)

    assert code == 0
    assert (tmp_path / "library" / "Band" / "2011 Band Album" / "01 - B.flac").exists()
    assert (tmp_path / "rip" / "cd" / "Album [FLAC]" / "01 - A.flac").exists()


class InfoAudio(dict):
    """A fake easy-tag dict that also carries mutagen's .info block."""

    def __init__(self, tags, length):
        super().__init__(tags)
        self.info = SimpleNamespace(length=length)


def test_carry_stamps_facts_and_rebuilds_tracks(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - Come Together.flac"])
    (album / "validation.json").write_text(
        json.dumps(
            {
                "kind": "album",
                "source": "cd",
                "release": "mb-xyz",
                "tracks": [],
                "discs": {"1": {"rip_run": "rip-1"}},
                "reconstructed": False,
            }
        )
    )
    (album / "cyanrip.log").write_text("log")
    (album / "disc.cue").write_text("cue")
    monkeypatch.setattr(fm, "reader", _reader({"01 - Come Together.flac": BEATLES}))

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    doc = json.loads((filed / "validation.json").read_text())
    run = _log_lines(tmp_path)[0]["run"]
    assert doc["discs"]["1"] == {
        "rip_run": "rip-1",
        "tag_run": run,
        "filed_at": date.today().isoformat(),
        "mode": "file-music",
    }
    assert doc["tracks"] == [{"file": "01 - Come Together.flac", "dur_s": None, "format": "FLAC"}]
    assert doc["release"] == "mb-xyz"
    assert (filed / "cyanrip.log").exists()
    assert (filed / "disc.cue").exists()
    assert err[0] == "ok    filed Abbey Road [FLAC]"


def test_corrupt_track_leaves_album_whole_and_run_alive(tmp_path, monkeypatch, capsys):
    """mutagen raises (rather than returning None) on a truncated FLAC —
    the run must survive, the album stays whole in staging, loudly."""
    _stage_album(tmp_path, "cd", "Broken Album [FLAC]", ["01 - Good.flac", "05 - Broken.flac"])
    _stage_album(tmp_path, "cd", "Fine Album [FLAC]", ["01 - Fine.flac"])

    def raising_reader(path, easy=True):
        if Path(path).name == "05 - Broken.flac":
            raise FlacError("file said 4 bytes, read 0 bytes")
        return {"01 - Good.flac": BEATLES, "01 - Fine.flac": BEATLES}[Path(path).name]

    monkeypatch.setattr(fm, "reader", raising_reader)

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    broken = tmp_path / "rip" / "cd" / "Broken Album [FLAC]"
    assert (broken / "01 - Good.flac").exists()
    assert (broken / "05 - Broken.flac").exists()
    assert any("unreadable 05 - Broken.flac" in line for line in err)
    # the run kept going: the album beside it still filed
    assert (
        tmp_path / "library" / "Beatles, The" / "1969 Abbey Road" / "01 - Come Together.flac"
    ).exists()


def test_bandcamp_zip_is_unpacked_and_filed(tmp_path, monkeypatch, capsys):
    source = tmp_path / "rip" / "bandcamp"
    source.mkdir(parents=True)
    with zipfile.ZipFile(source / "Artist - Album.zip", "w") as zf:
        zf.writestr("Artist - Album - 01 Song.flac", b"not really audio")
        zf.writestr("cover.jpg", b"not really art")
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "Artist - Album - 01 Song.flac": {
                    "artist": ["Artist"],
                    "album": ["Album"],
                    "date": ["2020"],
                    "tracknumber": ["1"],
                    "title": ["Song"],
                }
            }
        ),
    )

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2020 Album"
    assert (filed / "01 - Song.flac").exists()
    assert (filed / "cover.jpg").exists()
    assert not (source / "Artist - Album.zip").exists()
    assert not list(source.iterdir())
    assert any("unzipped" in line for line in err)


def test_bandcamp_zip_with_one_root_folder_files_flat(tmp_path, monkeypatch, capsys):
    source = tmp_path / "rip" / "bandcamp"
    source.mkdir(parents=True)
    with zipfile.ZipFile(source / "Artist - Album.zip", "w") as zf:
        zf.writestr("Artist - Album/01 Song.flac", b"not really audio")
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 Song.flac": {
                    "artist": ["Artist"],
                    "album": ["Album"],
                    "date": ["2020"],
                    "tracknumber": ["1"],
                    "title": ["Song"],
                }
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert (tmp_path / "library" / "Artist" / "2020 Album" / "01 - Song.flac").exists()
    assert not (source / "Artist - Album.zip").exists()
    assert not list(source.iterdir())


def test_unreadable_bandcamp_zip_is_left_whole(tmp_path, monkeypatch, capsys):
    source = tmp_path / "rip" / "bandcamp"
    source.mkdir(parents=True)
    (source / "Broken.zip").write_bytes(b"not a zip")

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert (source / "Broken.zip").exists()
    assert [entry.name for entry in source.iterdir()] == ["Broken.zip"]
    assert any("unreadable" in line for line in err)


def test_zip_whose_album_folder_exists_keeps_the_zip(tmp_path, monkeypatch, capsys):
    source = tmp_path / "rip" / "bandcamp"
    source.mkdir(parents=True)
    _stage_album(tmp_path, "bandcamp", "Artist - Album", ["01 Song.flac"])
    with zipfile.ZipFile(source / "Artist - Album.zip", "w") as zf:
        zf.writestr("Artist - Album - 01 Song.flac", b"not really audio")
    monkeypatch.setattr(fm, "reader", _reader({}))

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert (source / "Artist - Album.zip").exists()
    assert any("already in staging" in line for line in err)


def test_bandcamp_album_without_record_mints_one(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "bandcamp", "Artist - Album", ["01 - Song.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Song.flac": {
                    "artist": ["Artist"],
                    "album": ["Album"],
                    "date": ["2020"],
                    "tracknumber": ["1"],
                    "title": ["Song"],
                    "comment": ["Downloaded from https://artist.bandcamp.com/album/release"],
                }
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    doc = json.loads(
        (tmp_path / "library" / "Artist" / "2020 Album" / "validation.json").read_text()
    )
    run = _log_lines(tmp_path)[0]["run"]
    assert doc["source"] == "bandcamp"
    assert doc["release"] == "https://artist.bandcamp.com/album/release"
    assert doc["tracks"] == [{"file": "01 - Song.flac", "dur_s": None, "format": "FLAC"}]
    assert doc["discs"]["1"] == {
        "tag_run": run,
        "filed_at": date.today().isoformat(),
        "mode": "file-music",
    }


def test_multi_disc_album_gets_cd_marked_sidecars(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "cd", "Greatest Hits [FLAC]", ["01 - A.flac", "02 - B.flac"])
    (album / "validation.json").write_text(
        json.dumps(
            {
                "kind": "album",
                "source": "cd",
                "release": None,
                "tracks": [],
                "discs": {"1": {"rip_run": "rip-1"}, "2": {"rip_run": "rip-2"}},
                "reconstructed": False,
            }
        )
    )
    (album / "cyanrip.log").write_text("all")
    (album / "cyanrip CD2.log").write_text("two")
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - A.flac": {
                    **BEATLES,
                    "album": ["Greatest Hits"],
                    "tracknumber": ["1"],
                    "title": ["A"],
                },
                "02 - B.flac": {
                    **BEATLES,
                    "album": ["Greatest Hits"],
                    "tracknumber": ["2"],
                    "title": ["B"],
                },
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Greatest Hits"
    assert (filed / "cyanrip CD1.log").exists()
    assert (filed / "cyanrip CD2.log").exists()
    assert not (filed / "cyanrip.log").exists()
    doc = json.loads((filed / "validation.json").read_text())
    run = _log_lines(tmp_path)[0]["run"]
    assert set(doc["discs"]) == {"1", "2"}
    for number in ("1", "2"):
        assert doc["discs"][number]["tag_run"] == run
        assert doc["discs"][number]["mode"] == "file-music"
        assert doc["discs"][number]["filed_at"] == date.today().isoformat()


def test_carry_failure_never_kills_the_move(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - Come Together.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - Come Together.flac": BEATLES}))

    def failing_write(path, doc):
        raise RuntimeError("cannot write the record")

    monkeypatch.setattr(fm, "write_validation", failing_write)

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "01 - Come Together.flac").exists()
    assert not album.exists()
    assert err[0].startswith("warn  provenance carry failed: Abbey Road [FLAC]")
    assert err[1] == "ok    filed Abbey Road [FLAC]"
    run = _log_lines(tmp_path)[0]["run"]
    raw = (tmp_path / "logs" / "raw" / f"{run}.jsonl").read_text()
    assert "RuntimeError" in raw and "cannot write the record" in raw


def test_durations_read_through_the_tolerant_helper(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Album [FLAC]", ["01 - A.flac", "02 - B.flac"])
    tags = {"artist": ["Artist"], "album": ["Album"], "date": ["2020"]}
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - A.flac": InfoAudio({**tags, "tracknumber": ["1"], "title": ["A"]}, 199.4),
                "02 - B.flac": {**tags, "tracknumber": ["2"], "title": ["B"]},
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    doc = json.loads(
        (tmp_path / "library" / "Artist" / "2020 Album" / "validation.json").read_text()
    )
    assert doc["tracks"] == [
        {"file": "01 - A.flac", "dur_s": 199, "format": "FLAC"},
        {"file": "02 - B.flac", "dur_s": None, "format": "FLAC"},
    ]


def test_file_music_argparse_rejects_unknown_source():
    import pytest

    from skive.main import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["file-music", "--source", "vinyl"])


# --- slice 03: home routing (compilations, soundtracks, singles) ---


MATRIX_MBID = "07e0f4a5-2c8e-4f5d-9a1b-3c4d5e6f7a8b"
YESTERDAY_MBID = "1a2b3c4d-5e6f-4a4b-8c8d-9e0f1a2b3c4d"
BANDCAMP_URL = "https://artist.bandcamp.com/album/bandcamp-album"


def _mb_types(result):
    """Fake mb_release_types that records the release id it was asked about."""
    calls = []

    def fake(release_id, timeout=10):
        calls.append(release_id)
        return result

    fake.calls = calls
    return fake


def test_various_artists_routes_to_compilations(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Absolute Christmas [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Track Artist"],
                    "albumartist": ["Various Artists"],
                    "album": ["Absolute Christmas"],
                    "date": ["2013"],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "_Compilations" / "2013 Absolute Christmas"
    assert (filed / "01 - Track Artist - Title.flac").exists()
    assert not any("unproven" in line or "lookup failed" in line for line in err)


def test_compilation_flag_routes_to_compilations(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "White Album [FLAC]", ["01 - Track.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Track.flac": {
                    "artist": ["Performer"],
                    "albumartist": ["Band"],
                    "album": ["White Album"],
                    "date": ["1968"],
                    "compilation": ["1"],
                    "tracknumber": ["1"],
                    "title": ["Track"],
                }
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "_Compilations" / "1968 White Album"
    assert (filed / "01 - Performer - Track.flac").exists()


def test_soundtrack_release_type_routes_to_soundtracks(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "The Matrix [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Artist"],
                    "albumartist": ["Artist"],
                    "album": ["The Matrix"],
                    "date": ["1999"],
                    "musicbrainz_albumid": [MATRIX_MBID],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )
    types = _mb_types({"primary": "Album", "secondary": {"Soundtrack"}})
    monkeypatch.setattr(fm, "mb_release_types", types)

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert types.calls == [MATRIX_MBID]  # keyed by the exact id the tags carry
    filed = tmp_path / "library" / "_Soundtracks" / "1999 The Matrix"
    assert (filed / "01 - Artist - Title.flac").exists()


def test_single_release_type_routes_to_singles(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Yesterday [FLAC]", ["01 - Yesterday.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Yesterday.flac": {
                    "artist": ["The Beatles"],
                    "albumartist": ["The Beatles"],
                    "album": ["Yesterday"],
                    "date": ["1965"],
                    "musicbrainz_albumid": [YESTERDAY_MBID],
                    "tracknumber": ["1"],
                    "title": ["Yesterday"],
                }
            }
        ),
    )
    monkeypatch.setattr(
        fm, "mb_release_types", lambda *a, **k: {"primary": "Single", "secondary": set()}
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "_Singles" / "Beatles, The" / "1965 Yesterday"
    assert (filed / "01 - Yesterday.flac").exists()


def test_compilation_track_names_are_the_aware(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Absolute Christmas [FLAC]", ["02 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "02 - Title.flac": {
                    "artist": ["The Beatles"],
                    "albumartist": ["Various Artists"],
                    "album": ["Absolute Christmas"],
                    "date": ["2013"],
                    "tracknumber": ["2"],
                    "title": ["Title"],
                }
            }
        ),
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "_Compilations" / "2013 Absolute Christmas"
    assert (filed / "02 - Beatles, The - Title.flac").exists()


def test_plain_album_stays_on_artist_shelf_without_notes(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Absolute Christmas 2013 [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Artist"],
                    "albumartist": ["Artist"],
                    "album": ["Absolute Christmas 2013"],
                    "date": ["2013"],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2013 Absolute Christmas 2013"
    assert (filed / "01 - Title.flac").exists()
    assert not any("unproven" in line or "lookup failed" in line for line in err)


def test_soundtrack_plausible_without_release_id_warns_but_files_default(
    tmp_path, monkeypatch, capsys
):
    _stage_album(tmp_path, "cd", "The Matrix Soundtrack [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Artist"],
                    "albumartist": ["Artist"],
                    "album": ["The Matrix: Original Motion Picture Soundtrack"],
                    "date": ["1999"],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "1999 The Matrix Original Motion Picture Soundtrack"
    assert (filed / "01 - Title.flac").exists()
    assert err[0] == (
        "warn  soundtrack plausible but unproven (no release id): The Matrix Soundtrack [FLAC]"
    )
    notes = [line["status"] for line in _log_lines(tmp_path) if "unproven" in line["status"]]
    assert notes == ["soundtrack plausible but unproven (no release id)"]


def test_single_plausible_without_release_id_warns_but_files_default(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Yesterday - Single [FLAC]", ["01 - Yesterday.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Yesterday.flac": {
                    "artist": ["The Beatles"],
                    "albumartist": ["The Beatles"],
                    "album": ["Yesterday - Single"],
                    "date": ["1965"],
                    "tracknumber": ["1"],
                    "title": ["Yesterday"],
                }
            }
        ),
    )

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1965 Yesterday - Single"
    assert (filed / "01 - Yesterday.flac").exists()
    assert err[0] == (
        "warn  single plausible but unproven (no release id): Yesterday - Single [FLAC]"
    )
    notes = [line["status"] for line in _log_lines(tmp_path) if "unproven" in line["status"]]
    assert notes == ["single plausible but unproven (no release id)"]


def test_musicbrainz_offline_gates_without_side_effects(tmp_path, monkeypatch, capsys):
    """A release id the lookup cannot prove is transient — the album waits
    in staging for a run that can, untouched: no gain, no art, no move."""
    album = _stage_album(tmp_path, "cd", "Some Album [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Artist"],
                    "albumartist": ["Artist"],
                    "album": ["Some Album"],
                    "date": ["2013"],
                    "musicbrainz_albumid": [MATRIX_MBID],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )
    monkeypatch.setattr(fm, "mb_release_types", lambda *a, **k: None)
    art_calls = []
    gain_calls = []

    def gain(audio, key, value):
        gain_calls.append(key)
        return True

    code, err = _run(
        tmp_path,
        monkeypatch,
        capsys,
        gain_writes=gain,
        art=lambda *a: art_calls.append(a),
    )

    assert code == 0
    assert (album / "01 - Title.flac").exists()
    assert not (tmp_path / "library" / "Artist").exists()
    assert not art_calls
    assert not gain_calls
    assert err[0] == ("warn  left Some Album [FLAC]: musicbrainz lookup failed — still in staging")
    left = [line for line in _log_lines(tmp_path) if line["name"] == "Some Album [FLAC]"]
    assert "left" in [line["status"] for line in left]


def test_musicbrainz_offline_forced_files_with_note(tmp_path, monkeypatch, capsys):
    """-f files the album anyway — the loud unproven note rides along."""
    _stage_album(tmp_path, "cd", "Some Album [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Artist"],
                    "albumartist": ["Artist"],
                    "album": ["Some Album"],
                    "date": ["2013"],
                    "musicbrainz_albumid": [MATRIX_MBID],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )
    monkeypatch.setattr(fm, "mb_release_types", lambda *a, **k: None)

    class ForcedArgs:
        force = True

    code, err = _run(tmp_path, monkeypatch, capsys, args=ForcedArgs())

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2013 Some Album"
    assert (filed / "01 - Title.flac").exists()
    assert err[0] == ("warn  musicbrainz lookup failed — special homes unproven: Some Album [FLAC]")
    notes = [line["status"] for line in _log_lines(tmp_path) if "lookup failed" in line["status"]]
    assert notes == ["musicbrainz lookup failed — special homes unproven"]


def test_musicbrainz_offline_comp_gated_too(tmp_path, monkeypatch, capsys):
    """Comp tags alone do not prove the home — a VA soundtrack would move
    if the lookup could speak, so it waits with the rest."""
    _stage_album(tmp_path, "cd", "Absolute Christmas [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Track Artist"],
                    "albumartist": ["Various Artists"],
                    "album": ["Absolute Christmas"],
                    "date": ["2013"],
                    "musicbrainz_albumid": [MATRIX_MBID],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )
    monkeypatch.setattr(fm, "mb_release_types", lambda *a, **k: None)

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    assert (tmp_path / "rip" / "cd" / "Absolute Christmas [FLAC]" / "01 - Title.flac").exists()
    assert not (tmp_path / "library" / "_Compilations").exists()
    assert any("musicbrainz lookup failed — still in staging" in line for line in err)


def test_mb_release_types_retries_then_succeeds(monkeypatch):
    """A 503-spiked lookup recovers within the retry budget."""
    responses = [
        OSError("503"),
        OSError("503"),
        {"release-group": {"id": MATRIX_MBID, "primary-type": "Album"}},
    ]

    def flaky_urlopen(request, timeout=None):
        result = responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return StringIO(json.dumps(result))

    sleeps = []
    monkeypatch.setattr("skive.musicbrainz.urllib.request.urlopen", flaky_urlopen)
    monkeypatch.setattr("skive.musicbrainz.time.sleep", sleeps.append)

    types = fm.mb_release_types(MATRIX_MBID)

    assert types == {"primary": "Album", "secondary": set(), "group": MATRIX_MBID}
    assert sleeps == [5, 15]


def test_mb_release_types_retries_a_5xx_http_error(monkeypatch):
    """A 503-shaped HTTPError is load, not the query — it retries like OSError."""
    responses = [
        HTTPError("https://musicbrainz.org", 503, "Service Unavailable", None, None),
        {"release-group": {"id": MATRIX_MBID, "primary-type": "Album"}},
    ]

    def flaky_urlopen(request, timeout=None):
        result = responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return StringIO(json.dumps(result))

    sleeps = []
    monkeypatch.setattr("skive.musicbrainz.urllib.request.urlopen", flaky_urlopen)
    monkeypatch.setattr("skive.musicbrainz.time.sleep", sleeps.append)

    assert fm.mb_release_types(MATRIX_MBID)["group"] == MATRIX_MBID
    assert sleeps == [5]


def test_mb_release_types_malformed_200_resolves_to_none(monkeypatch):
    def garbage_urlopen(request, timeout=None):
        return StringIO("not json at all")

    monkeypatch.setattr("skive.musicbrainz.urllib.request.urlopen", garbage_urlopen)
    monkeypatch.setattr("skive.musicbrainz.time.sleep", lambda seconds: None)

    assert fm.mb_release_types(MATRIX_MBID) is None


def test_mb_release_types_client_error_fails_fast(monkeypatch):
    """A 4xx is the query's fault — no retries, no pacing waits."""

    def not_found_urlopen(request, timeout=None):
        raise HTTPError(request.full_url, 404, "Not Found", None, None)

    sleeps = []
    monkeypatch.setattr("skive.musicbrainz.urllib.request.urlopen", not_found_urlopen)
    monkeypatch.setattr("skive.musicbrainz.time.sleep", sleeps.append)

    assert fm.mb_release_types(MATRIX_MBID) is None
    assert sleeps == []


def test_mb_release_types_offline_returns_none(monkeypatch):
    def offline_urlopen(request, timeout=None):
        raise OSError("no network")

    monkeypatch.setattr("skive.musicbrainz.urllib.request.urlopen", offline_urlopen)
    monkeypatch.setattr("skive.musicbrainz.time.sleep", lambda seconds: None)
    assert fm.mb_release_types("12345678-1234-1234-1234-123456789abc") is None


def test_non_mbid_release_id_never_queries_musicbrainz(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Bandcamp Album [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Artist"],
                    "albumartist": ["Artist"],
                    "album": ["Bandcamp Album"],
                    "date": ["2021"],
                    "musicbrainz_albumid": [BANDCAMP_URL],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )

    def sentinel(release_id, timeout=10):
        raise AssertionError("a non-MBID release id must not reach MusicBrainz")

    monkeypatch.setattr(fm, "mb_release_types", sentinel)

    code, err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2021 Bandcamp Album"
    assert (filed / "01 - Title.flac").exists()
    assert not any("lookup failed" in line for line in err)


def test_mb_compilation_secondary_alone_stays_default(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Artist Album [FLAC]", ["01 - Title.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - Title.flac": {
                    "artist": ["Artist"],
                    "albumartist": ["Artist"],
                    "album": ["Artist Album"],
                    "date": ["2014"],
                    "musicbrainz_albumid": [MATRIX_MBID],
                    "tracknumber": ["1"],
                    "title": ["Title"],
                }
            }
        ),
    )
    monkeypatch.setattr(
        fm,
        "mb_release_types",
        lambda *a, **k: {"primary": "Album", "secondary": {"Compilation"}},
    )

    code, _err = _run(tmp_path, monkeypatch, capsys)

    assert code == 0
    filed = tmp_path / "library" / "Artist" / "2014 Artist Album"
    assert (filed / "01 - Title.flac").exists()
    assert not (tmp_path / "library" / "_Compilations").exists()


# --- slice 04: replaygain fill-in ---

FFMPEG_STDERR = (
    "[Parsed_replaygain_0 @ 0x7f73b4001d00] track_gain = +6.28 dB\n"
    "[Parsed_replaygain_0 @ 0x7f73b4001d00] track_peak = 0.088367\n"
)


def _sample_run(cmd):
    """Fake ffmpeg run returning the recorded 9.x end-of-stream output."""
    return SimpleNamespace(returncode=0, stderr=FFMPEG_STDERR)


def test_replaygain_parse_pins_the_filter_output():
    """The exact recorded end-of-stream lines parse; a rewording (here the
    filter prefix dropped) must not parse — the format is pinned."""
    assert fm._parse_replaygain(FFMPEG_STDERR) == ("+6.28", "0.088367")
    assert fm._parse_replaygain("track gain = 6.28 dB") is None
    assert fm._parse_replaygain("") is None


def test_replaygain_fast_path_never_runs_ffmpeg(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac", "02 - B.flac"])
    tagged = {**BEATLES, "REPLAYGAIN_TRACK_GAIN": "-1.11 dB"}
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": tagged, "02 - B.flac": tagged}))
    calls = []

    def spying(cmd):
        calls.append(cmd)
        return _sample_run(cmd)

    code, err = _run(tmp_path, monkeypatch, capsys, run=spying)

    assert code == 0
    assert calls == []  # every cyanrip rip arrives pre-tagged: no ffmpeg, no notes
    assert err[0] == "ok    filed Abbey Road [FLAC]"
    assert not any("replaygain" in line for line in err)


def test_file_music_without_run_argument_still_files_pretagged(tmp_path, monkeypatch, capsys):
    """file_music(FakeArgs()) with no run argument works: the fast path
    never launches the real ffmpeg seam, so the default stays unexercised
    (a stray invocation would fail on the non-audio stand-ins and warn)."""
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])
    tagged = {**BEATLES, "REPLAYGAIN_TRACK_GAIN": "-1.11 dB"}
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": tagged}))
    # Art is its own seam (slice 05) exercised there; this test pins the
    # no-run-argument defaults only, so keep the art pass silent.
    monkeypatch.setattr(fm, "_resolve_art", lambda folder, rid, group, note: None)
    monkeypatch.setenv("MUSIC_MOUNT", str(tmp_path))

    with patch("skive.file_music.ensure_share"):
        file_music_cmd(FakeArgs())

    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "01 - Come Together.flac").exists()
    assert capsys.readouterr().err.splitlines()[0] == "ok    filed Abbey Road [FLAC]"


def test_replaygain_fill_writes_track_and_album_values(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac", "02 - B.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES, "02 - B.flac": BEATLES}))
    writes = []

    def recording(audio, key, value):
        writes.append((key, value))
        return True

    code, err = _run(tmp_path, monkeypatch, capsys, gain_writes=recording)

    assert code == 0
    assert err[0] == "ok    filed Abbey Road [FLAC]"
    # track pair once per file, album pair once per file
    assert writes.count(("REPLAYGAIN_TRACK_GAIN", "+6.28 dB")) == 2
    assert writes.count(("REPLAYGAIN_TRACK_PEAK", "0.088367")) == 2
    assert writes.count(("REPLAYGAIN_ALBUM_GAIN", "+6.28 dB")) == 2
    assert writes.count(("REPLAYGAIN_ALBUM_PEAK", "0.088367")) == 2
    run_id = _log_lines(tmp_path)[0]["run"]
    raw = (tmp_path / "logs" / "raw" / f"{run_id}.jsonl").read_text()
    assert '"tool": "ffmpeg"' in raw and "track_gain = +6.28 dB" in raw


def test_replaygain_single_file_album_runs_one_pass(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES}))
    calls = []
    writes = []

    def counting(cmd):
        calls.append(cmd)
        return _sample_run(cmd)

    def recording(audio, key, value):
        writes.append(key)
        return True

    code, _err = _run(tmp_path, monkeypatch, capsys, run=counting, gain_writes=recording)

    assert code == 0
    assert len(calls) == 1  # the track pass; a single file's track values are its album's
    assert len(writes) == 4
    assert "REPLAYGAIN_ALBUM_GAIN" in writes and "REPLAYGAIN_ALBUM_PEAK" in writes


def test_replaygain_album_pass_cmd_listfile_and_cleanup(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac", "02 - B.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES, "02 - B.flac": BEATLES}))
    cmds = []
    listfiles = []

    def spying(cmd):
        cmd = list(cmd)
        cmds.append(cmd)
        if "concat" in cmd:
            listfile = Path(cmd[cmd.index("-i") + 1])
            listfiles.append((listfile, listfile.read_text()))
        return _sample_run(cmd)

    code, _err = _run(tmp_path, monkeypatch, capsys, run=spying)

    assert code == 0
    concat = next(cmd for cmd in cmds if "concat" in cmd)
    assert concat == [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        concat[concat.index("-i") + 1],
        "-af",
        "replaygain",
        "-f",
        "null",
        "-",
    ]
    listfile, text = listfiles[0]
    assert text.splitlines() == [
        f"file '{album / '01 - A.flac'}'",
        f"file '{album / '02 - B.flac'}'",
    ]
    assert not listfile.exists()  # the temp listfile never outlives the fill


def test_replaygain_unparsed_output_notes_but_still_files(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES}))
    reworded = SimpleNamespace(returncode=0, stderr="track gain = 6.28 dB\n")

    code, err = _run(tmp_path, monkeypatch, capsys, run=lambda cmd: reworded)

    assert code == 0
    assert any("replaygain: ffmpeg output unparsed" in line for line in err)
    assert (
        tmp_path / "library" / "Beatles, The" / "1969 Abbey Road" / "01 - Come Together.flac"
    ).exists()
    assert err[-1].startswith("ok    1 filed")


def test_replaygain_missing_ffmpeg_notes_but_still_files(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES}))

    def missing(cmd):
        raise FileNotFoundError("ffmpeg")

    code, err = _run(tmp_path, monkeypatch, capsys, run=missing)

    assert code == 0
    assert any("replaygain: ffmpeg not found" in line for line in err)
    assert (
        tmp_path / "library" / "Beatles, The" / "1969 Abbey Road" / "01 - Come Together.flac"
    ).exists()
    assert err[-1].startswith("ok    1 filed")


def test_replaygain_unreadable_file_noted_and_others_filled(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac", "02 - B.flac"])

    def sparse_reader(path, easy=False):
        # easy=False mirrors mutagen.File's own default: the fill calls
        # reader(path) with no easy kwarg, filing calls with easy=True
        if not easy and Path(path).name == "02 - B.flac":
            return None  # mutagen does not recognize the format
        return BEATLES

    monkeypatch.setattr(fm, "reader", sparse_reader)
    writes = []

    def recording(audio, key, value):
        writes.append(key)
        return True

    code, err = _run(tmp_path, monkeypatch, capsys, gain_writes=recording)

    assert code == 0
    assert any("no replaygain: 02 - B.flac untaggable" in line for line in err)
    # the readable file still gets its track pair and the album pair
    assert len(writes) == 4
    assert "REPLAYGAIN_TRACK_GAIN" in writes and "REPLAYGAIN_ALBUM_GAIN" in writes
    assert err[-1].startswith("ok    1 filed")


def test_replaygain_writes_real_flac_and_mp3_tags(tmp_path):
    """The family write seam and the three-candidate read against real
    mutagen objects, on tiny committed sine-wave fixtures (copied out so
    the committed files stay untouched)."""
    fixtures = Path(__file__).parent / "fixtures" / "music"
    for name in ("01 - Signal.flac", "02 - Signal.mp3"):
        path = tmp_path / name
        path.write_bytes((fixtures / name).read_bytes())
        audio = fm.reader(path)
        assert fm._set_gain_tag(audio, "REPLAYGAIN_TRACK_GAIN", "-1.25 dB") is True
        reread = fm.reader(path)
        value = fm._gain_value(reread, "REPLAYGAIN_TRACK_GAIN")
        if path.suffix == ".flac":
            assert value == "-1.25 dB"
        else:
            assert value is not None  # the TXXX frame; str() is the frame, not the text
        assert fm._set_gain_tag(reread, "REPLAYGAIN_TRACK_GAIN", "-2.50 dB") is True
        final = fm.reader(path)
        if path.suffix == ".flac":
            assert final.get("REPLAYGAIN_TRACK_GAIN") == ["-2.50 dB"]  # replaced, no duplicate
        else:
            frames = final.tags.getall("TXXX:REPLAYGAIN_TRACK_GAIN")
            assert len(frames) == 1 and frames[0].text == ["-2.50 dB"]


# --- slice 05: art resolution (folder image, embedded, Cover Art Archive) ---

JPEG = b"\xff\xd8\xff" + b"fake-jpeg-body"
PNG = b"\x89PNG" + b"fake-png-body"


def test_folder_image_wins_over_embedded_and_caa(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "bandcamp", "Artist - Album", ["01 - Song.flac", "front.png"])
    (album / "front.png").write_bytes(PNG)

    def no_easy_reader(path, easy=False):
        if not easy:
            raise RuntimeError("embedded tags must never be read when the folder ships art")
        return BEATLES

    monkeypatch.setattr(fm, "reader", no_easy_reader)
    caa_calls = []

    def sentinel(release_id, group_id=None, timeout=15):
        caa_calls.append(release_id)
        raise AssertionError("a folder that ships art must never reach Cover Art Archive")

    monkeypatch.setattr(fm, "_caa_front", sentinel)

    code, err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "cover.png").read_bytes() == PNG
    assert not (filed / "cover.jpg").exists()
    assert caa_calls == []  # folder art won: the fetch was never made
    assert not any("no art" in line for line in err)


def test_folder_image_name_preference(tmp_path, monkeypatch, capsys):
    album = _stage_album(
        tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac", "back.jpg", "art.jpg"]
    )
    (album / "back.jpg").write_bytes(JPEG)
    (album / "art.jpg").write_bytes(JPEG)
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES}))

    code, _err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "cover.jpg").read_bytes() == JPEG  # art.jpg preferred over back.jpg
    assert (filed / "back.jpg").exists()


def test_folder_cover_jpeg_normalized_to_jpg(tmp_path, monkeypatch, capsys):
    album = _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac", "cover.jpeg"])
    (album / "cover.jpeg").write_bytes(JPEG)
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES}))

    code, _err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "cover.jpg").read_bytes() == JPEG
    assert not (filed / "cover.jpeg").exists()


def test_folder_cover_rename_never_clobbers(tmp_path, monkeypatch, capsys):
    album = _stage_album(
        tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac", "cover.jpg", "front.jpg"]
    )
    (album / "cover.jpg").write_bytes(PNG)
    (album / "front.jpg").write_bytes(JPEG)
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES}))

    code, _err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "cover.jpg").read_bytes() == PNG  # the existing cover keeps its bytes
    assert (filed / "front.jpg").read_bytes() == JPEG  # the runner-up is never clobbered onto it


def test_embedded_flac_picture_becomes_cover(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])

    def fake_reader(path, easy=False):
        if easy:
            return BEATLES
        return SimpleNamespace(pictures=[SimpleNamespace(mime="image/jpeg", data=JPEG)])

    monkeypatch.setattr(fm, "reader", fake_reader)

    code, _err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "cover.jpg").read_bytes() == JPEG


def test_embedded_mp3_apic_becomes_cover(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])

    def fake_reader(path, easy=False):
        if easy:
            return BEATLES
        return SimpleNamespace(
            tags=SimpleNamespace(
                getall=lambda key: (
                    [SimpleNamespace(mime="image/png", data=PNG)] if key == "APIC" else []
                )
            )
        )

    monkeypatch.setattr(fm, "reader", fake_reader)

    code, _err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    filed = tmp_path / "library" / "Beatles, The" / "1969 Abbey Road"
    assert (filed / "cover.png").read_bytes() == PNG


def test_caa_front_fetched_by_the_tags_mbid(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Alpha [FLAC]", ["01 - A.flac"])
    _stage_album(tmp_path, "cd", "Beta [FLAC]", ["01 - B.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader(
            {
                "01 - A.flac": {
                    **BEATLES,
                    "album": ["Alpha"],
                    "musicbrainz_albumid": [MATRIX_MBID],
                },
                "01 - B.flac": {
                    **BEATLES,
                    "album": ["Beta"],
                    "musicbrainz_albumid": [YESTERDAY_MBID],
                },
            }
        ),
    )
    monkeypatch.setattr(
        fm, "mb_release_types", lambda *a, **k: {"primary": "Album", "secondary": set()}
    )
    calls = []

    def fake_caa(release_id, group_id=None, timeout=15):
        calls.append(release_id)
        return JPEG if release_id == MATRIX_MBID else PNG

    monkeypatch.setattr(fm, "_caa_front", fake_caa)

    code, err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    assert calls == [MATRIX_MBID, YESTERDAY_MBID]  # the exact ids the tags carry
    alpha = tmp_path / "library" / "Beatles, The" / "1969 Alpha"
    beta = tmp_path / "library" / "Beatles, The" / "1969 Beta"
    assert (alpha / "cover.jpg").read_bytes() == JPEG
    assert (beta / "cover.png").read_bytes() == PNG
    assert not any("no art" in line for line in err)


def test_no_art_anywhere_warns_but_still_files(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])
    monkeypatch.setattr(fm, "reader", _reader({"01 - A.flac": BEATLES}))

    code, err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    assert err[0] == "warn  no art: Abbey Road [FLAC]"
    assert (
        tmp_path / "library" / "Beatles, The" / "1969 Abbey Road" / "01 - Come Together.flac"
    ).exists()
    assert err[1] == "ok    filed Abbey Road [FLAC]"


def test_caa_offline_notes_no_art_but_still_files(tmp_path, monkeypatch, capsys):
    _stage_album(tmp_path, "cd", "Abbey Road [FLAC]", ["01 - A.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader({"01 - A.flac": {**BEATLES, "musicbrainz_albumid": [MATRIX_MBID]}}),
    )
    monkeypatch.setattr(
        fm, "mb_release_types", lambda *a, **k: {"primary": "Album", "secondary": set()}
    )
    monkeypatch.setattr(fm, "_caa_front", lambda *a, **k: None)

    code, err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    assert err[0] == "warn  no art: Abbey Road [FLAC]"
    assert (
        tmp_path / "library" / "Beatles, The" / "1969 Abbey Road" / "01 - Come Together.flac"
    ).exists()
    assert err[1] == "ok    filed Abbey Road [FLAC]"


# --- slice 12: cyanrip's release_id tag and the release-group front ---


def test_mb_release_id_reads_cyanrip_and_standard_tag_names():
    assert fm._mb_release_id({"release_id": MATRIX_MBID}) == MATRIX_MBID
    assert fm._mb_release_id({"musicbrainz_albumid": MATRIX_MBID}) == MATRIX_MBID
    # The standard name wins when both tags carry an id.
    assert (
        fm._mb_release_id({"musicbrainz_albumid": MATRIX_MBID, "release_id": YESTERDAY_MBID})
        == MATRIX_MBID
    )
    # Junk in the cyanrip tag never reaches MusicBrainz either.
    assert fm._mb_release_id({"release_id": BANDCAMP_URL}) is None


def test_cyanrip_release_id_tag_drives_the_fetch(tmp_path, monkeypatch, capsys):
    """cyanrip writes the MB release id as `release_id` — that tag alone
    must key the Cover Art Archive visit, with the group id riding along."""
    _stage_album(tmp_path, "cd", "Alpha [FLAC]", ["01 - A.flac"])
    monkeypatch.setattr(
        fm,
        "reader",
        _reader({"01 - A.flac": {**BEATLES, "album": ["Alpha"], "release_id": [MATRIX_MBID]}}),
    )
    monkeypatch.setattr(
        fm,
        "mb_release_types",
        lambda *a, **k: {"primary": "Album", "secondary": set(), "group": "1af5182c-d3df-3f7b"},
    )
    calls = []

    def fake_caa(release_id, group_id=None, timeout=15):
        calls.append((release_id, group_id))
        return JPEG

    monkeypatch.setattr(fm, "_caa_front", fake_caa)

    code, _err = _run(tmp_path, monkeypatch, capsys, art=fm._resolve_art)

    assert code == 0
    assert calls == [(MATRIX_MBID, "1af5182c-d3df-3f7b")]
    alpha = tmp_path / "library" / "Beatles, The" / "1969 Alpha"
    assert (alpha / "cover.jpg").read_bytes() == JPEG


class _FakeResponse:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_caa_front_falls_back_to_the_release_group_front(tmp_path, monkeypatch):
    """A 404 on the release front falls through to the release group's
    front — the pressing had no scan of its own."""
    urls = []

    def fake_urlopen(request, timeout=None):
        urls.append(request.full_url)
        if "/release-group/" not in request.full_url:
            raise HTTPError(request.full_url, 404, "Not Found", None, None)
        return _FakeResponse(JPEG)

    monkeypatch.setattr(fm.urllib.request, "urlopen", fake_urlopen)

    assert fm._caa_cover(tmp_path, "release-mbid", "group-mbid") is True
    assert (tmp_path / "cover.jpg").read_bytes() == JPEG
    assert urls == [
        "https://coverartarchive.org/release/release-mbid/front",
        "https://coverartarchive.org/release-group/group-mbid/front",
    ]


def test_caa_front_with_release_art_never_visits_the_group(tmp_path, monkeypatch):
    urls = []

    def fake_urlopen(request, timeout=None):
        urls.append(request.full_url)
        return _FakeResponse(JPEG)

    monkeypatch.setattr(fm.urllib.request, "urlopen", fake_urlopen)

    assert fm._caa_cover(tmp_path, "release-mbid", "group-mbid") is True
    assert urls == ["https://coverartarchive.org/release/release-mbid/front"]


def test_mb_release_types_carries_the_group_id_and_identifies_itself(monkeypatch):
    doc = json.dumps(
        {"release-group": {"id": "the-group", "primary-type": "Album", "secondary-types": []}}
    )
    seen = {}

    def fake_urlopen(request, timeout=None):
        seen["ua"] = request.get_header("User-agent")
        return _FakeResponse(doc.encode())

    monkeypatch.setattr("skive.musicbrainz.urllib.request.urlopen", fake_urlopen)

    types = fm.mb_release_types("whatever")

    assert types["group"] == "the-group"
    assert types["primary"] == "Album"
    assert types["secondary"] == set()
    # MusicBrainz throttles anonymous clients; the request must identify skive.
    assert seen["ua"] == mb_mod.user_agent()
