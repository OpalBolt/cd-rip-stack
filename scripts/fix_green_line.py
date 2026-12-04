#!/usr/bin/env python3
"""Repair the green bottom rows VCN padding baked into library encodes (ADR 0027).

Scans every library .mkv (one frame at 50%, bottom 16 rows; a row is green
when G > 40 and G > 1.8x R and B) and re-encodes the green ones with the
alignment crop. Source is the lossless rip when it resolves to one plain file
(movie main via validation.json's encode `src`, TV episode by staged name),
with the recorded bar crop; otherwise the encode itself minus its green rows
-- one extra generation of loss, logged as such. The new file is verified
(no green rows, duration within 2 s) before an atomic replace, same name, so
sidecars and validation.json travel untouched. Never touches the remote or
files that scan clean.

Usage:  python scripts/fix_green_line.py [--apply] [--all] [--root DIR] [FILE ...]
        dry-run by default; --all re-encodes every file that has a lossless
        source, not just green ones (non-green files without one are skipped).
        FILE limits the run to those library paths.
Needs ffmpeg + ffprobe and a VA-API HEVC encode device (the skive box).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from skive import transcode


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _probe(f: Path, entries: str) -> list[str]:
    r = subprocess.run(
        ["ffprobe", "-v", "error", *entries.split(), "-of", "csv=p=0", str(f)],
        capture_output=True,
        text=True,
        check=False,
    )
    return r.stdout.split()


def green_rows(f: Path) -> int:
    """Green rows counted up from the bottom of one mid-file frame; -1 when
    the file can't be probed or decoded."""
    w, dur = (
        _probe(f, "-select_streams v:0 -show_entries stream=width"),
        _probe(f, "-show_entries format=duration"),
    )
    if not w or not dur:
        return -1
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(int(float(dur[0]) / 2)),
         "-i", str(f), "-frames:v", "1", "-vf", "crop=iw:16:0:ih-16,format=rgb24",
         "-f", "rawvideo", "-"],
        capture_output=True,
        check=False,
    )  # fmt: skip
    row, count = int(w[0].strip(",")) * 3, 0
    if len(r.stdout) < 16 * row:
        return -1
    for y in range(15, -1, -1):
        px = r.stdout[y * row : (y + 1) * row]
        n = row // 3
        red, grn, blu = (sum(px[c::3]) / n for c in range(3))
        if not (grn > 40 and grn > 1.8 * max(red, 1) and grn > 1.8 * max(blu, 1)):
            break
        count += 1
    return count


def source_for(f: Path, root: Path) -> tuple[Path, tuple[int, int, int, int] | None] | None:
    """(lossless file, recorded bar crop) when one plain file is the encode's
    source, else None (extras, split .pN parts, missing folders)."""
    rel = f.relative_to(root / "library").parts
    kind, title = rel[0], rel[1]
    if kind == "movies" and len(rel) == 3:
        doc = json.loads((f.parent / "validation.json").read_text())
        enc = next((e for e in doc["encodes"] if e["file"] == f.name), None)
        if not enc or not re.fullmatch(r"t\d+", enc["src"]):
            return None
        src = root / "lossless" / kind / title / f"{title}_t{int(enc['src'][1:]):02d}.mkv"
        crop = tuple(int(v) for v in enc["crop"].split("/")) if enc["crop"] else None
        return (src, crop) if src.is_file() else None  # type: ignore[return-value]
    if kind == "tv" and len(rel) == 4:
        src = root / "lossless" / kind / title / f.name.replace(" - S", "_S", 1)
        return (src, None) if src.is_file() else None
    return None


def repair(f: Path, root: Path, green: int, ffprobe: str) -> bool:
    found = source_for(f, root)
    tmp = f.with_name(f".{f.stem}.greenfix.mkv")
    if found:
        src, crop = found
        _log(f"{f.name}: from lossless {src.name}")
        ok = transcode._encode_vaapi(
            str(src), str(tmp), no_subs=True, crop=crop, ffprobe_exe=ffprobe
        )
    else:
        _log(
            f"{f.name}: NO lossless source -- re-encoding the encode minus {green} rows (generation 2)"
        )
        ok = transcode._encode_vaapi(str(f), str(tmp), crop=(0, 0, 0, green), ffprobe_exe=ffprobe)
    want, got = (
        _probe(f, "-show_entries format=duration"),
        _probe(tmp, "-show_entries format=duration"),
    )
    if not (
        ok and want and got and abs(float(want[0]) - float(got[0])) < 2 and green_rows(tmp) == 0
    ):
        tmp.unlink(missing_ok=True)
        _log(f"{f.name}: FAIL -- output missing, wrong length or still green; original kept")
        return False
    os.replace(tmp, f)
    _log(f"{f.name}: repaired")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*", type=lambda s: Path(s).resolve())
    ap.add_argument("--apply", action="store_true", help="re-encode (default: dry-run)")
    ap.add_argument("--all", action="store_true", help="every file with a lossless source")
    ap.add_argument("--root", type=Path, default=Path(os.environ.get("VIDEOS", "/mnt/videos")))
    a = ap.parse_args()
    ffprobe = shutil.which("ffprobe")
    if not (ffprobe and shutil.which("ffmpeg")):
        print("need ffmpeg and ffprobe on PATH", file=sys.stderr)
        return 2
    files = a.files or sorted((a.root / "library").rglob("*.mkv"))
    todo = fixed = failed = 0
    for f in files:
        if f.name.startswith("."):
            continue
        green = green_rows(f)
        if green < 0:
            _log(f"{f}: probe failed -- skipped")
            failed += 1
        elif green or (a.all and source_for(f, a.root)):
            todo += 1
            _log(f"{f}: {green} green rows" + ("" if a.apply else " (dry-run)"))
            if a.apply:
                ok = repair(f, a.root, green, ffprobe)
                fixed += ok
                failed += not ok
    print(
        f"{fixed} repaired, {failed} failed"
        if a.apply
        else f"dry-run: {todo} to repair; add --apply"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
