#!/usr/bin/env python3
"""One-off backfill: cover art for library albums filed without any.

Seventeen albums (as of this backfill) carry no folder image — beets-era
imports that never got art, and the Nov 29 rips whose Cover Art Archive
fetch was silently skipped because cyanrip's `release_id` tag was never
read. The filing step now resolves all of that at move time; this gives
the already-filed albums the same pass through the same priority: art
embedded in the tags, then the archive's release front, then the release
group's front.

Albums no fetch can fix are reported — those need a scan dropped in as
cover.jpg (Navidrome reads it on its next scan).

Dry-run by default: prints each album and the cover it would write;
--apply writes. MusicBrainz lookups sleep to respect ~1 req/s.

Usage:  .venv/bin/python scripts/backfill_art.py [--apply] [--root PATH]
        (default root: $MUSIC_MOUNT/library)
"""

import argparse
import os
import sys
import time
from pathlib import Path

_repo = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_repo))  # the skive package

from skive.file_music import (
    AUDIO_EXTENSIONS,
    IMAGE_EXTENSIONS,
    _album_meta,
    _audio_files,
    _caa_front,
    _image_ext,
    _mb_release_id,
    _tag_pictures,
    mb_release_types,
    reader,
)


def _is_artless_album(folder: Path) -> bool:
    """A flat folder with audio files and no image at all — an artist
    shelf (only subfolders) and a folder that already ships art never
    match; the walk reaches disc subfolders as their own albums."""
    if not folder.is_dir():
        return False
    entries = list(folder.iterdir())
    if any(entry.is_dir() for entry in entries):
        return False
    files = [entry for entry in entries if entry.is_file()]
    has_audio = any(entry.suffix.lower() in AUDIO_EXTENSIONS for entry in files)
    has_image = any(entry.suffix.lower() in IMAGE_EXTENSIONS for entry in files)
    return has_audio and not has_image


def resolve(folder: Path) -> tuple[str, bytes | None, str | None]:
    """(source, cover bytes, ext), or (reason, None, None) — never a
    guess: the tags' release id keys the fetch, junk never reaches
    MusicBrainz, and a failed fetch is reported, not papered over."""
    easy = []
    for path in _audio_files(folder):
        try:
            audio = reader(path, easy=True)
        except Exception:  # noqa: BLE001 — one unreadable file never stops the album
            audio = None
        if audio is not None:
            easy.append((path, audio))
    if not easy:
        return "no readable tags", None, None

    for path, _audio in easy:
        try:
            full = reader(path)  # easy mode strips pictures; the real read keeps them
        except Exception:  # noqa: BLE001 — try the next file's tags
            full = None
        if full is None:
            continue
        picture = next(_tag_pictures(full), None)
        if picture is None:
            continue
        mime, data = picture
        ext = {"image/jpeg": ".jpg", "image/png": ".png"}.get(mime) or _image_ext(data)
        if ext:
            return "embedded picture", data, ext

    release_id = _mb_release_id(_album_meta(easy) or {})
    if not release_id:
        return "no MB release id in tags", None, None
    types = mb_release_types(release_id)
    time.sleep(1.1)  # MusicBrainz etiquette: ~1 anonymous request per second
    body = _caa_front(release_id, (types or {}).get("group"))
    ext = _image_ext(body) if body else None
    if ext is None:
        return "nothing in the Cover Art Archive", None, None
    return "Cover Art Archive", body, ext


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Backfill cover art for artless library albums (dry-run by default)"
    )
    parser.add_argument("--apply", action="store_true", help="write the covers (default: dry run)")
    default_root = Path(os.environ.get("MUSIC_MOUNT", "/mnt/music")) / "library"
    parser.add_argument("--root", type=Path, default=default_root)
    args = parser.parse_args()

    found = missing = 0
    for folder in sorted(args.root.rglob("*")):
        if not _is_artless_album(folder):
            continue
        source, data, ext = resolve(folder)
        where = folder.relative_to(args.root)
        if data is None:
            missing += 1
            print(f"{where} — {source}: drop a scan in as cover.jpg", file=sys.stderr)
            continue
        found += 1
        if args.apply:
            (folder / f"cover{ext}").write_bytes(data)
        verb = "wrote" if args.apply else "would write"
        print(f"{where} — {source} → {verb} cover{ext} ({len(data)} B)")
    tail = "" if args.apply else " — dry run, pass --apply"
    print(f"{found} covers found · {missing} need a hand scan{tail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
