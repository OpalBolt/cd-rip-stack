"""File staged music into the library by the tags its sources wrote.

Rips and downloads arrive fully tagged — a raw Bandcamp zip is unpacked in
staging first — so filing trusts the tags (mutagen), builds the library path
from them, and moves each staged album in with one folder rename — art
resolved in place first: a folder image, else embedded tags, else one Cover
Art Archive fetch, saved as cover.jpg beside the tracks. The move is atomic
per album, so an interrupt never leaves a half-moved album, and a
destination that already exists defers loudly instead of merging. Filing carries
provenance natively: the staged validation.json is stamped per disc and its
track list rebuilt before the rename, so the record and the .log/.cue sidecars
ride the move.

Routing: an album files under its The-aware albumartist unless the tags or
MusicBrainz say otherwise — Various Artists or a COMPILATION flag to
`_Compilations/`, a MusicBrainz soundtrack release group to `_Soundtracks/`,
a Single/EP to `_Singles/` — and a lookup that keeps failing leaves the
album in staging for a retrying run, `-f/--force` filing it unproven. Singles keep the artist/album-folder shape under
`_Singles/` so the whole-folder atomic rename, the provenance record and the
.log/.cue sidecars stay uniform.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from mutagen import File as mutagen_file
from mutagen.id3 import TXXX
from mutagen.mp4 import MP4FreeForm

from skive import ui
from skive.common import RipLog, ensure_share, sanitize
from skive.validation import (
    VALIDATION_FILENAME,
    album_document,
    load_validation,
    merge_album_document,
    write_validation,
)

SOURCES = ("cd", "other", "bandcamp")
AUDIO_EXTENSIONS = frozenset(
    {
        ".flac",
        ".mp3",
        ".m4a",
        ".ogg",
        ".opus",
        ".wav",
        ".aiff",
        ".alac",
        ".wma",
    }
)
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})

# MusicBrainz throttles anonymous clients; identify skive with a contact.
_MB_UA = "skive (https://github.com/OpalBolt/cd-rip-stack)"
# One lookup tries this many times, pausing between: the 503 "server
# busy" MusicBrainz serves under load is usually gone by the next try.
_MB_RETRIES = 3
_MB_PAUSE = 1.1

# Tests replace this callable; tiny non-audio files stand in for tracks.
reader = mutagen_file

_ARTICLE_RE = re.compile(r"^(the|a)\s+(.+)$", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s<>\"']+")
_DISC_SIDECAR_RE = re.compile(r"\s+CD\d+(?:\s+\(\d+\))?$", re.IGNORECASE)
_MBID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_SOUNDTRACK_HINT_RE = re.compile(
    r"(?i)\bsoundtrack\b|\bost\b|original motion picture|original series"
)
_SINGLE_HINT_RE = re.compile(r"(?i) - (single|ep)$")


def the_aware(name: str) -> str:
    """`The Beatles` -> `Beatles, The` — the folder the library already
    uses, so articles sort under the next word."""
    match = _ARTICLE_RE.match(name.strip())
    if match:
        return f"{match.group(2)}, {match.group(1)}"
    return name.strip()


def _first(audio, *names: str) -> str | None:
    """First tag value present, as text — mutagen returns lists, tests
    return fakes; both collapse to one string here."""
    for name in names:
        try:
            value = audio.get(name)
        except (KeyError, TypeError, AttributeError):
            value = None
        if value:
            item = value[0] if isinstance(value, (list, tuple)) else value
            if item not in (None, ""):
                return str(item)
    return None


def _number(value) -> int | None:
    match = re.search(r"\d+", str(value)) if value is not None else None
    return int(match.group()) if match else None


def _is_empty_dir(path: Path) -> bool:
    """Return True if path doesn't exist or contains no entries."""
    if not path.is_dir():
        return True
    try:
        next(path.iterdir())
        return False
    except StopIteration:
        return True


def _album_folders(source_dir: Path) -> list[Path]:
    """List the album directories present immediately below a source."""
    if not source_dir.is_dir():
        return []
    return sorted(
        (entry for entry in source_dir.iterdir() if entry.is_dir()), key=lambda entry: entry.name
    )


def _unzip_albums(source_dir: Path, log: RipLog) -> None:
    """Unpack the raw Bandcamp zips an owner drops into staging, each
    into the album folder filing then moves. Bandcamp ships both shapes
    — flat, and one root folder — so a lone root folder is hoisted. The
    zip is deleted only once its folder stands; a broken zip stays
    whole, and a half-unpacked folder never survives the step, so
    filing can never move a partial album."""
    for archive in sorted(p for p in source_dir.iterdir() if p.suffix.lower() == ".zip"):
        note = _note(log, "bandcamp", archive.name)
        pending = source_dir / f".unzip-{archive.stem}"
        # An interrupted earlier run left this half-unpacked — start clean.
        shutil.rmtree(pending, ignore_errors=True)
        try:
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(pending)
            children = list(pending.iterdir())
            inner = children[0] if len(children) == 1 and children[0].is_dir() else None
            target = source_dir / (inner.name if inner else archive.stem)
            if target.exists():
                note(f"{target.name} already in staging — zip kept")
                continue
            os.rename(inner or pending, target)
            archive.unlink()
            note("unzipped")
        except Exception:  # noqa: BLE001 — a bad zip never blocks the others or the filing
            note("zip unreadable — left whole in staging")
            log.keep_raw()
            for line in traceback.format_exc().splitlines():
                log.raw("file-music", line)
        finally:
            shutil.rmtree(pending, ignore_errors=True)


def _has_audio(folder: Path) -> bool:
    """Whether *folder* contains a supported audio file anywhere below it."""
    if not folder.is_dir():
        return False
    return any(
        path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS for path in folder.rglob("*")
    )


def _audio_files(folder: Path) -> list[Path]:
    return sorted(
        path
        for path in folder.rglob("*")
        if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    )


def _album_meta(audios: list[tuple[Path, object]]) -> dict[str, str | None] | None:
    """Album-level fields from the first file that carries each one. None
    when no file is readable — the album has no tags to file by."""
    meta: dict[str, str | None] = {}
    fields = (
        "albumartist",
        "artist",
        "album",
        "date",
        "compilation",
        "musicbrainz_albumid",
        "release_id",
    )
    for _path, audio in audios:
        for field in fields:
            if meta.get(field) is None:
                meta[field] = _first(audio, field)
        if all(meta.get(field) for field in fields):
            break
    return meta if audios else None


def _mb_release_id(meta: dict[str, str | None]) -> str | None:
    """The tags' MusicBrainz release id, only when MBID-shaped — a Bandcamp
    URL or other junk in musicbrainz_albumid must never reach MusicBrainz.
    cyanrip writes the id as `release_id`; beets and other taggers write
    the standard `musicbrainz_albumid`."""
    for field in ("musicbrainz_albumid", "release_id"):
        value = meta.get(field)
        if value and _MBID_RE.fullmatch(value):
            return value
    return None


def mb_release_types(release_id: str, timeout: int = 10) -> dict | None:
    """The release's release-group types (primary + secondary) and the
    group's id, from one ws/2 query keyed by the exact ID the tags carry
    — never autotag guessing. Up to _MB_RETRIES attempts, _MB_PAUSE
    apart; None on any failure — offline or unknown is then the
    filing gate's call, not a silent default-path file."""
    url = f"https://musicbrainz.org/ws/2/release/{release_id}?inc=release-groups&fmt=json"
    for attempt in range(_MB_RETRIES):
        if attempt:
            time.sleep(_MB_PAUSE)
        request = urllib.request.Request(url, headers={"User-Agent": _MB_UA})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                doc = json.load(response)
            group = doc.get("release-group") if isinstance(doc, dict) else None
            types = group if isinstance(group, dict) else {}
            return {
                "primary": types.get("primary-type"),
                "secondary": set(types.get("secondary-types") or []),
                "group": types.get("id"),
            }
        except urllib.error.HTTPError as err:
            # 4xx is the query's fault, not load — retrying cannot fix it.
            if 400 <= err.code < 500:
                return None
            continue
        except Exception:  # noqa: BLE001, S112 — urllib/JSON/OS failure resolves to None, never fatal
            continue
    return None


def _wants_comp_home(meta: dict[str, str | None]) -> bool:
    """The tags' say-so: Various Artists albumartist or a set COMPILATION
    flag. MusicBrainz types alone never route comp — the tags are the
    owner's filing decision, the lookup is only evidence."""
    albumartist = meta.get("albumartist") or ""
    if albumartist.strip().lower() == "various artists":
        return True
    value = meta.get("compilation")
    return value is not None and str(value).strip().lower() in {"1", "true", "yes"}


def _artist_shelf(meta: dict[str, str | None]) -> str:
    return the_aware(sanitize(meta.get("albumartist") or meta.get("artist") or ""))


def _route(meta: dict[str, str | None], release_types: dict | None) -> tuple[str, bool]:
    """The album's home relative to the library root, and whether track
    names carry their own artist. Precedence: MusicBrainz routes soundtrack
    then single, the comp tags route compilations, else the artist's own
    shelf. Notes never change this — only these inputs do."""
    if release_types:
        secondary = release_types.get("secondary") or ()
        if "Soundtrack" in secondary:
            return "_Soundtracks", True
        if release_types.get("primary") in ("Single", "EP"):
            return f"_Singles/{_artist_shelf(meta)}", False
    if _wants_comp_home(meta):
        return "_Compilations", True
    return _artist_shelf(meta), False


def _destination(library: Path, meta: dict[str, str | None], folder: Path, home: str) -> Path:
    album = sanitize(meta.get("album") or folder.name)
    year = _number(meta.get("date"))
    name = f"{year} {album}" if year else album
    return library / home / name


def _rename_tracks(
    audios: list[tuple[Path, object]], with_artist: bool, meta: dict[str, str | None]
) -> None:
    """Rename each track to `NN - Title` by its own tags, in place. In the
    compilation and soundtrack homes the name carries the track's own
    artist, The-aware, falling back to the album's; no artist tag at all
    keeps the plain shape. A file with no title and no track number keeps
    its staged name; a target that already exists is never clobbered
    (multi-disc folders can hold two `01 - ` names — whatever cyanrip
    produced stays)."""
    album_artist = meta.get("albumartist") or meta.get("artist")
    for path, audio in audios:
        title = sanitize(_first(audio, "title") or "") or path.stem
        number = _number(_first(audio, "tracknumber"))
        artist = (_first(audio, "artist") or album_artist) if with_artist else None
        parts = [f"{number:02d}"] if number is not None else []
        if artist:
            parts.append(the_aware(sanitize(artist)))
        parts.append(title)
        target = path.with_name(f"{' - '.join(parts)}{path.suffix}")
        if target == path or target.exists():
            continue
        path.rename(target)


_GAIN_RE = re.compile(r"\] track_gain = ([+-]?\d+\.\d+) dB")
_PEAK_RE = re.compile(r"\] track_peak = (\d+\.\d+)")


def _parse_replaygain(stderr: str) -> tuple[str, str] | None:
    """The replaygain filter's end-of-stream values, or None when ffmpeg
    reworded them — the pinning test fails loudly on a rewording, so a
    silent format drift can never file albums with no gain computed."""
    gain = _GAIN_RE.search(stderr)
    peak = _PEAK_RE.search(stderr)
    if not (gain and peak):
        return None
    return gain.group(1), peak.group(1)


def _gain_value(audio, key: str) -> str | None:
    """Presence of *key* in any family shape — the plain key (FLAC/Vorbis),
    the ID3 TXXX frame, the MP4 freeform atom — decoded to text. Presence
    is all the fast path decides on; the first hit wins."""
    for name in (key, f"TXXX:{key}", f"----:com.apple.iTunes:{key}"):
        try:
            value = audio.get(name)
        except (KeyError, TypeError, AttributeError):
            value = None
        if value:
            item = value[0] if isinstance(value, (list, tuple)) else value
            if item not in (None, ""):
                return item.decode("utf-8", "replace") if isinstance(item, bytes) else str(item)
    return None


def _set_gain_tag(audio, key: str, value: str) -> bool:
    """Write one ReplayGain tag through the first tag family the object
    accepts — FLAC/Vorbis plain key, ID3 TXXX, MP4 freeform, probed in
    that order (a rejected write is how the family says no) — and save.
    False when no family accepted: the file is untaggable for gain, which
    the caller notes instead of failing the album."""
    try:
        audio[key] = value
        audio.save()
        return True
    except Exception:  # noqa: BLE001, S110 — rejected write means: wrong family, try the next
        pass
    try:
        tags = audio.tags
        tags.delall(f"TXXX:{key}")
        tags.add(TXXX(encoding=3, desc=key, text=[value]))
        audio.save()
        return True
    except Exception:  # noqa: BLE001, S110 — see above
        pass
    try:
        audio[f"----:com.apple.iTunes:{key}"] = [MP4FreeForm(value.encode())]
        audio.save()
        return True
    except Exception:  # noqa: BLE001 — no family accepted: untaggable
        return False


def _run_ffmpeg(cmd: list[str]):
    """The default ffmpeg runner: stderr captured for parsing and the log."""
    return subprocess.run(cmd, check=False, capture_output=True, text=True)


def _parsed_stderr(result, log: RipLog) -> tuple[str, str] | None:
    """Tee the filter's stderr verbatim into the raw log (kept even on a
    clean exit — the transcript is the only record of computed values),
    then parse; None on a bad exit or reworded output."""
    log.keep_raw()
    for line in (result.stderr or "").splitlines():
        log.raw("ffmpeg", line)
    if result.returncode != 0:
        return None
    return _parse_replaygain(result.stderr)


def _album_pass(
    paths: list[Path], note: Callable[[str], None], log: RipLog, run
) -> tuple[str, str] | None:
    """One replaygain pass over the album's files concatenated — the
    concatenated stream's track values are the album's. None (with a note)
    on a missing ffmpeg, a bad exit, or reworded output. The temp listfile
    rides the whole call and is deleted whatever happens."""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".ffcat", encoding="utf-8", delete=False
    ) as handle:
        for path in paths:
            escaped = str(path).replace("'", r"\'")
            handle.write(f"file '{escaped}'\n")
        name = handle.name
    try:
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            name,
            "-af",
            "replaygain",
            "-f",
            "null",
            "-",
        ]
        try:
            result = run(cmd)
        except FileNotFoundError:
            note("replaygain: ffmpeg not found")
            return None
        parsed = _parsed_stderr(result, log)
        if parsed is None:
            note("replaygain: ffmpeg output unparsed")
        return parsed
    finally:
        Path(name).unlink(missing_ok=True)


def _replaygain_fill(folder: Path, note: Callable[[str], None], log: RipLog, run=None) -> None:
    """Compute and write ReplayGain in place for albums the rip left
    without it: one ffmpeg pass per file missing track gain, one pass over
    the album concatenated for the album values, mutagen writes per family.
    Cyanrip rips arrive pre-tagged and take the fast path — no ffmpeg, no
    writes — so filing stays fast. Every failure is loud (a note) and never
    fatal: the album still files, because a missing gain must not keep a
    whole rip out of the library."""
    try:
        pairs: list[tuple[Path, object]] = []
        for path in _audio_files(folder):
            try:
                audio = reader(path)
            except Exception:  # noqa: BLE001 — unrecognized format means untaggable
                audio = None
            if audio is None:
                note(f"no replaygain: {path.name} untaggable")
                continue
            pairs.append((path, audio))
        if not pairs or all(_gain_value(audio, "REPLAYGAIN_TRACK_GAIN") for _path, audio in pairs):
            return
        runner = run or _run_ffmpeg
        tracks: dict[Path, tuple[str, str]] = {}
        for path, audio in pairs:
            if _gain_value(audio, "REPLAYGAIN_TRACK_GAIN"):
                continue
            try:
                result = runner(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-hide_banner",
                        "-i",
                        str(path),
                        "-af",
                        "replaygain",
                        "-f",
                        "null",
                        "-",
                    ]
                )
            except FileNotFoundError:
                note("replaygain: ffmpeg not found")
                return
            parsed = _parsed_stderr(result, log)
            if parsed is None:
                note("replaygain: ffmpeg output unparsed")
                continue
            gain, peak = parsed
            gain_text = f"{float(gain):+.2f} dB"  # keep the + sign as ffmpeg printed it
            peak_text = f"{float(peak):.6f}"
            wrote = _set_gain_tag(audio, "REPLAYGAIN_TRACK_GAIN", gain_text)
            wrote &= _set_gain_tag(audio, "REPLAYGAIN_TRACK_PEAK", peak_text)
            if wrote:
                tracks[path] = parsed  # raw values; the album stage formats both paths alike
            else:
                note(f"no replaygain: {path.name} untaggable")
        if len(pairs) == 1:
            # A single-file album's track values are its album values — no
            # second pass. None when that one pass never parsed.
            album = tracks.get(pairs[0][0])
        else:
            album = _album_pass([path for path, _audio in pairs], note, log, runner)
        if album is None:
            return
        album_gain = f"{float(album[0]):+.2f} dB"
        album_peak = f"{float(album[1]):.6f}"
        for _path, audio in pairs:
            _set_gain_tag(audio, "REPLAYGAIN_ALBUM_GAIN", album_gain)
            _set_gain_tag(audio, "REPLAYGAIN_ALBUM_PEAK", album_peak)
    except Exception:  # noqa: BLE001 — a fill failure never keeps the album from filing
        note("replaygain fill failed")
        log.keep_raw()
        for line in traceback.format_exc().splitlines():
            log.raw("file-music", line)


def _image_ext(data: bytes) -> str | None:
    """Magic-byte sniff of the two formats worth naming: JPEG and PNG."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG"):
        return ".png"
    return None


_COVER_STEMS = ("cover", "front", "folder", "art")


def _folder_cover(folder: Path) -> bool:
    """Promote an image the folder already ships (a Bandcamp zip carries
    one) to the canonical cover name, preferring a cover-ish name over any
    other image. The rename never clobbers: a colliding cover name means
    the folder already has its art. True whenever the folder ships an
    image — the winner or an existing cover-named file is the cover."""
    images = sorted(
        path
        for path in folder.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    if not images:
        return False
    preferred = [path for path in images if path.stem.lower().startswith(_COVER_STEMS)]
    winner = (preferred or images)[0]
    ext = ".png" if winner.suffix.lower() == ".png" else ".jpg"
    target = winner.with_name(f"cover{ext}")
    if winner.name != target.name and not target.exists():
        winner.rename(target)
    return True


def _tag_pictures(audio):
    """Yield (mime, data) from any picture family the tags carry — FLAC's
    pictures list, ID3 APIC frames, MP4's covr atoms (mime via the
    imageformat code, else sniffed later). Each family says no by being
    absent or empty, so the shapes probe safely on fakes and on every
    mutagen dialect."""
    for picture in getattr(audio, "pictures", None) or ():
        yield getattr(picture, "mime", None), bytes(picture.data)
    getall = getattr(getattr(audio, "tags", None), "getall", None)
    if getall:
        for frame in getall("APIC"):
            yield getattr(frame, "mime", None), bytes(frame.data)
    try:
        covers = audio.get("covr")
    except (KeyError, TypeError, AttributeError):
        covers = None
    for cover in covers or ():
        fmt = getattr(cover, "imageformat", None)
        mime = "image/jpeg" if fmt == 13 else "image/png" if fmt == 14 else None
        yield mime, bytes(cover)


def _embedded_cover(folder: Path) -> bool:
    """Write the first picture embedded in any track's tags as cover.jpg
    or cover.png beside the tracks — cyanrip embeds front covers. The
    first picture found (first file, first picture) decides; a mime we
    cannot name means no embedded art. True when a cover was written."""
    for path in _audio_files(folder):
        try:
            audio = reader(path)
        except Exception:  # noqa: BLE001 — unreadable tags: try the next file
            audio = None
        if audio is None:
            continue
        picture = next(_tag_pictures(audio), None)
        if picture is None:
            continue
        mime, data = picture
        ext = {"image/jpeg": ".jpg", "image/png": ".png"}.get(mime) or _image_ext(data)
        if ext is None:
            return False
        (folder / f"cover{ext}").write_bytes(data)
        return True
    return False


def _fetch(url: str, timeout: int) -> bytes | None:
    """One GET, identified as skive; None on any urllib/OS failure."""
    request = urllib.request.Request(url, headers={"User-Agent": _MB_UA})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except Exception:  # noqa: BLE001 — a failed fetch resolves to None, never fatal
        return None


def _caa_front(release_id: str, group_id: str | None, timeout: int = 15) -> bytes | None:
    """The front image bytes from one Cover Art Archive visit: the
    release's own art first, then the release group's — a pressing with
    no scan of its own still gets the group's front. None on any failure
    — offline or unknown falls to the no-art note, never fatal."""
    urls = [f"https://coverartarchive.org/release/{release_id}/front"]
    if group_id:
        urls.append(f"https://coverartarchive.org/release-group/{group_id}/front")
    for url in urls:
        body = _fetch(url, timeout)
        if body:
            return body
    return None


def _caa_cover(folder: Path, release_id: str, group_id: str | None) -> bool:
    """Fetch the release front once and write it as cover.jpg/cover.png;
    False on a failed fetch or bytes we cannot name."""
    body = _caa_front(release_id, group_id)
    if not body:
        return False
    ext = _image_ext(body)
    if ext is None:
        return False
    (folder / f"cover{ext}").write_bytes(body)
    return True


def _resolve_art(
    folder: Path, release_id: str | None, group_id: str | None, note: Callable[[str], None]
) -> None:
    """Resolve album art by priority: an image the folder ships, then art
    embedded in the tags, then one Cover Art Archive visit keyed by the
    tags' release id, falling back to the release group's front. A step's
    failure falls through to the next; none producing a cover is a loud
    note — the album still files."""

    def produced(resolve) -> bool:
        try:
            return resolve()
        except Exception:  # noqa: BLE001 — broken art never keeps the album from filing
            return False

    if produced(lambda: _folder_cover(folder)):
        return
    if produced(lambda: _embedded_cover(folder)):
        return
    if release_id and produced(lambda: _caa_cover(folder, release_id, group_id)):
        return
    note("no art")


def _note(log: RipLog, source: str, album_name: str) -> Callable[[str], None]:
    """One loud line per album: a run-log note plus a stderr warning, both
    naming the album. Later filing slices reuse this for their warnings."""

    def note(text: str) -> None:
        log.name = album_name
        log.note(source, text, echo=False)
        ui.warn(f"{text}: {album_name}")

    return note


def _duration(audio: object) -> int | None:
    """Track seconds from mutagen's info block, None-safe: test fakes are
    plain dicts without .info, and an unreadable length stays unknown."""
    length = getattr(getattr(audio, "info", None), "length", None)
    if length is None:
        return None
    try:
        return round(float(length))
    except (TypeError, ValueError):
        return None


def _release_id(old: dict | None, audios: list[tuple[Path, object]], source: str) -> str | None:
    """The release id for the record: the staged document's, else a
    MusicBrainz album id from the tags, else — Bandcamp only, which has no
    MBID — the release URL from the tags. None is fine; no guessing."""
    if old and old.get("release"):
        return old["release"]
    for _path, audio in audios:
        mbid = _first(audio, "musicbrainz_albumid") or _first(audio, "release_id")
        if mbid:
            return mbid
    if source == "bandcamp":
        for _path, audio in audios:
            for field in ("comment", "comments", "url", "website"):
                value = _first(audio, field)
                match = _URL_RE.search(value) if value else None
                if match and "bandcamp.com" in urlparse(match.group(0)).netloc:
                    return match.group(0).rstrip(".,)")
    return None


def _has_disc_marker(stem: str) -> bool:
    return _DISC_SIDECAR_RE.search(stem) is not None


def _unique_sidecar_target(folder: Path, name: str) -> Path:
    """Return a non-existing target, retaining both files on a collision."""
    target = folder / name
    if not target.exists():
        return target
    base, suffix = target.stem, target.suffix
    number = 2
    while True:
        candidate = folder / f"{base} ({number}){suffix}"
        if not candidate.exists():
            return candidate
        number += 1


def _rename_unmarked_sidecars(folder: Path) -> None:
    """Bring old single-disc sidecars into the multi-disc naming form, in
    place before the move — a two-disc album never files with an unmarked
    log."""
    for suffix in (".log", ".cue"):
        for sidecar in list(folder.glob(f"*{suffix}")):
            if _has_disc_marker(sidecar.stem):
                continue
            target_name = f"{sidecar.stem} CD1{sidecar.suffix}"
            sidecar.replace(_unique_sidecar_target(folder, target_name))


def _carry(folder: Path, source: str, log: RipLog) -> None:
    """Stamp filing provenance onto the staged album in place, before the
    folder rename: per-disc filing
    facts into validation.json, the track list rebuilt from the final file
    names, multi-disc sidecars given their CD<n> names. The finished record
    and the sidecars then ride the one rename into the library. A failure
    here is loud but never fatal: the album still files."""
    note = _note(log, source, folder.name)
    try:
        path = folder / VALIDATION_FILENAME
        old = load_validation(path)
        audios = [
            (path, audio)
            for path, audio in ((p, reader(p, easy=True)) for p in _audio_files(folder))
            if audio is not None
        ]
        today = date.today().isoformat()
        staged_discs = old.get("discs") if old else None
        discs = None
        if isinstance(staged_discs, dict) and staged_discs:
            discs = {}
            for number, entry in staged_discs.items():
                if isinstance(entry, dict):
                    entry = dict(entry)
                    entry.update({"tag_run": log.run, "filed_at": today, "mode": "file-music"})
                    discs[str(number)] = entry
        tracks = [
            {
                "file": path.name,
                "dur_s": _duration(audio),
                "format": path.suffix.lstrip(".").upper(),
            }
            for path, audio in audios
        ]
        doc = album_document(
            source,
            _release_id(old, audios, source),
            tracks,
            tag_run=log.run,
            filing_date=today,
            mode="file-music",
            reconstructed=False,
            discs=discs,
        )
        merged = merge_album_document(old or {}, doc)
        write_validation(path, merged)
        if len(merged["discs"]) > 1:
            _rename_unmarked_sidecars(folder)
    except Exception:  # noqa: BLE001 — one bad record never kills the move
        note("provenance carry failed")
        log.keep_raw()
        for line in traceback.format_exc().splitlines():
            log.raw("file-music", line)


def _file_album(
    folder: Path, source: str, library: Path, log: RipLog, run=None, force: bool = False
) -> tuple[str, str | None]:
    """File one staged album folder. Returns ("filed", None) or
    ("left", reason) — the album is never merged or half-moved."""
    audios: list[tuple[Path, object]] = []
    for path in _audio_files(folder):
        try:
            audio = reader(path, easy=True)
        except Exception:  # noqa: BLE001 — mutagen raises on a corrupt file; the album stays whole
            return "left", f"unreadable {path.name} — still in staging"
        if audio is not None:
            audios.append((path, audio))
    meta = _album_meta(audios)
    if meta is None or not (meta.get("albumartist") or meta.get("artist")):
        return "left", "no readable tags — still in staging"
    note = _note(log, source, folder.name)
    release_id = _mb_release_id(meta)
    release_types = mb_release_types(release_id) if release_id else None
    if release_id is None:
        # Advisory only: a special home that smells plausible but is
        # unprovable files on the default path with a loud note.
        album_name = meta.get("album") or folder.name
        titles = [album_name, *(_first(audio, "title") for _, audio in audios)]
        if _SOUNDTRACK_HINT_RE.search(album_name):
            note("soundtrack plausible but unproven (no release id)")
        if any(title and _SINGLE_HINT_RE.search(title) for title in titles):
            note("single plausible but unproven (no release id)")
    elif release_types is None:
        # Comp or not, the home the lookup would prove — soundtrack,
        # single — is a guess without it; the album waits in staging so a
        # later run routes it right, never revisited once filed.
        if not force:
            return "left", "musicbrainz lookup failed — still in staging"
        note("musicbrainz lookup failed — special homes unproven")
    home, with_artist = _route(meta, release_types)
    destination = _destination(library, meta, folder, home)
    if destination.exists():
        return (
            "left",
            f"{destination} already exists — never merged, still in staging",
        )
    _replaygain_fill(folder, note, log, run)
    _resolve_art(folder, release_id, (release_types or {}).get("group"), note)
    _rename_tracks(audios, with_artist, meta)
    _carry(folder, source, log)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # cyanrip stages album dirs 0700 and the rename carries the mode into
    # the library, where Navidrome — not the ripping user — has to read them.
    folder.chmod(0o755)
    # One rename for the whole folder: the move is atomic, sidecars and
    # validation.json ride along, and cyanrip's folder shape is preserved
    # as it was staged (no flattening rule invented here).
    os.rename(folder, destination)
    return "filed", None


def file_music(args, run=None) -> None:
    """File staged music sources into the library and record each album's
    outcome in the run log.

    Args:
        args: The parsed CLI arguments
        run: ffmpeg runner seam for tests (default: the real subprocess)
    """
    music_mnt = os.environ.get("MUSIC_MOUNT", "/mnt/music")
    ensure_share(music_mnt, "MUSIC_MOUNT", require_share=True)

    sources = [args.source] if getattr(args, "source", None) else list(SOURCES)
    rip_dir = Path(music_mnt) / "rip"
    library = Path(music_mnt) / "library"
    active_sources = [source for source in sources if not _is_empty_dir(rip_dir / source)]

    if not active_sources:
        ui.result_line("ok", "nothing to file")
        # An empty but mounted share is still a filing run and gets a marker.
        if Path(music_mnt).is_dir():
            empty_log = RipLog("skive file-music", "skive", root=music_mnt)
            empty_log.start()
            empty_log.finish(0)
        return

    log = RipLog("skive file-music", "skive", root=music_mnt)
    log.start()
    rc = 0
    n_filed = n_left = 0
    started = time.monotonic()
    try:
        for source in active_sources:
            log.phase(source)
            if source == "bandcamp":
                _unzip_albums(rip_dir / source, log)
            folders = [folder for folder in _album_folders(rip_dir / source) if _has_audio(folder)]
            for folder in folders:
                try:
                    status, reason = _file_album(
                        folder, source, library, log, run, force=bool(getattr(args, "force", False))
                    )
                except KeyboardInterrupt:
                    # The in-flight album was never moved — it stays whole
                    # in staging, so it counts as left, then the run ends.
                    log.name = folder.name
                    log.note(source, "left", echo=False)
                    ui.warn(f"left {folder.name}: interrupted — still in rip/{source}")
                    n_left += 1
                    raise
                log.name = folder.name
                log.note(source, status, echo=False)
                if status == "filed":
                    n_filed += 1
                    ui.ok(f"filed {folder.name}")
                else:
                    n_left += 1
                    ui.warn(f"left {folder.name}: {reason}")
            log.phase_end()
    except KeyboardInterrupt:
        rc = 130
        log.interrupted()
    finally:
        if n_left:
            log.keep_raw()
        log.finish(rc)

    _result_line(
        rc,
        n_filed,
        n_left,
        int(time.monotonic() - started),
        f"see {Path(music_mnt) / 'logs' / 'rip.jsonl'} (run {log.run})",
    )
    if rc != 0:
        sys.exit(rc)


def _result_line(rc: int, filed: int, left: int, elapsed: int, see: str) -> None:
    """The run's closing line: `✓ 3 filed · 12s`, `! 3 filed · 1 left ·
    12s — see …`, or the interrupted variant naming where to look."""
    counts = [f"{filed} filed", *([f"{left} left"] if left else [])]
    if rc == 130:
        ui.result_line("fail", "interrupted", *counts, elapsed=elapsed, note=see)
    elif left:
        ui.result_line("warn", *counts, elapsed=elapsed, note=see)
    else:
        ui.result_line("ok", *counts, elapsed=elapsed)
