# Music

`rip music`, `file-music` and `sync-sd`: CD → staged album → filed library →
SD card in one flow. Staging is `/mnt/music/rip/<music source>/<album>/`, one
album folder each ([nas-layout](nas-layout.md)): `cd/` (a cyanrip rip),
`bandcamp/` and `other/` (downloads — no staging command yet, roadmap work:
unzip or copy them in by hand, then skip to `file-music`). All three sources
file identically, by their own tags. Nothing in this flow has run against real
hardware yet — written from the code and its tests.

## rip music

```bash
skive rip music 103            # rip with the drive's sample offset
skive rip music 6 -N           # skip the MusicBrainz lookup, the resolve and the table
skive rip music -d 1 6         # rip from drive 1 (same -d N as rip movie/tv)
```

The offset is your drive's CD sample offset and is required — the drive table
is on [setup](setup.md). Without it skive prints usage and exits 2, drive
untouched. Further arguments pass straight through to cyanrip; `-N` also
skips skive's online gate, so an offline rip still runs. With two drives
attached, `-d N` picks the drive — the same makemkv drive number `rip movie`
and `rip tv` use, so the same `-d 1` means the same physical drive. It works
before or after the offset (`skive rip music 6 -d 1` too).

### The pre-rip resolve

One `cyanrip -I` TOC pre-pass reads the track durations and arms the stall
guard's per-track budgets; the MusicBrainz lookup resolves against them
before the drive spins for the real rip. A disc MusicBrainz cannot name
fails here — the yellow miss box, before any table, the drive never spins:
several releases match → the box lists the candidates; re-run by hand with
the printed command (`skive rip music 6 -- -R <n>`). No release at all →
the box gives the attach link: attach the disc to its release, then re-run.
A failed resolve still rips: the table shows a blank audit (the pre-pass
arms no budgets, the run proceeds normally). A failed pre-pass rips with
no table at all — the table is gated on durations, and its rows need the
TOC lengths.

### The track table

On resolve, the selection table (ADR 0020) lists one row per track, all
prefilled rip: track number, TOC length, blank size, and the audit column —
TOC ÷ MusicBrainz duration per track, green within 2%, yellow off. A wrong
release match shows every row uniformly off before the disc spins. `s`
skips a track you know misrips, `r` restores it (the CD verbs of [the
selection table](video.md#the-selection-table)); Enter accepts and the
table echoes into scrollback. Manual skips leave the main cyanrip pass
through its `-l` exclusion list and merge with the stall guard's — a
continuation pass never re-rips them either.

The music share must exist (mounted NAS share, or a local path — skive
warns) and cyanrip runs inside `$MUSIC_MOUNT/rip/cd/`,
writing each album as final-named FLACs into its own `<album>/` subfolder.
On a terminal the console opens with one line (`skive rip music · <album> · offset 6`), then a
`▸ 7/12  <title>` heading per track with its events indented beneath.
A footer redraws under the scroll with the track counter, title, offset and a
progress bar:

```text
 track 7/12  Paranoid Android · offset 6  ━━━━━━━━━━━━          61%
```

cyanrip prints a track's title only after the track finishes. A track that
cyanrip reported progress for already has its heading by then, so the heading
reads `▸ 7/12  track 7` and the title shows only in the footer. The heading
carries the title (`▸ 7/12  Paranoid Android`) when no progress line came
first. Piped, the same two forms print as plain tagged lines:

```text
info  7/12  Paranoid Android
info  7/12  track 7
```

`-v` adds cyanrip tool lines and `-vv` passes cyanrip raw. The run ends with a per-track
summary table (track, duration, result) and one result line — manually
skipped tracks are named here with result `skipped`, on holed runs too. A
clean rip just finishes — eject and swap discs by hand. Ctrl-C stops the child
cleanly, logs `interrupted`, exits 130.

### The album record

A successful rip writes `validation.json` into the staged album folder — born
complete: the cyanrip run, the drive offset used, each track's AccurateRip
status (`accurate`, `partial`, `not_found`) with its confidence, and the
disc index's skip lists — manually skipped tracks beside the stall guard's
stalled ones, so the record tells the disc's whole story and a holed re-rip
honors both universes. If cyanrip's report cannot be parsed, the record is
still written without the AccurateRip results and the run log calls it out.
`file-music` carries the record into the library folder when it files: the
filing facts get stamped and the track list rebuilt from the filed files.

## file-music

```bash
skive file-music               # files all sources in order: cd, other, bandcamp
skive file-music --source cd   # files only cd (or bandcamp / other)
skive file-music -f            # files even when the MusicBrainz lookup fails
```

The share must exist (mounted NAS share, or a local path — skive warns), empty
sources are skipped, and filing trusts the tags each source wrote: mutagen
reads them, nothing is re-guessed or rewritten. From the tags it builds the
library path — The-aware artist folder, `YYYY Album` album folder, tracks
named `NN - Title`; compilation and soundtrack tracks keep their own artist
in the name. Routing: albumartist "Various Artists" or a COMPILATION flag
files the album to `_Compilations/`; a MusicBrainz-proven soundtrack or
single files to `_Soundtracks/` or `_Singles/<Artist>/`. That lookup retries
three times; when MusicBrainz still answers nothing, an album whose tags carry
a release id stays in staging with `musicbrainz lookup failed — still in staging`
and the next run retries routing and art together — `-f/--force` files it
anyway, unproven, with a loud note (an album with no release id in its tags
files on the tags alone, with an advisory note; a release MusicBrainz genuinely
does not know reads the same — file it with `-f` if the tags are right).
ReplayGain is
computed via ffmpeg only when the tags lack it — CD rips arrive pre-tagged
and file fast. Art resolves by priority: an image already in the album
folder, then art embedded in the tags, then one Cover Art Archive fetch,
saved as `cover.jpg`. Each filed album carries its `validation.json` —
filing facts stamped, track list rebuilt — plus cyanrip's `.log`/`.cue`
sidecars, suffixed `<Album> CD<n>` for multi-disc albums.

skive prints one line per album (`✓ filed <album>`, `! left <album>:
<reason>`) and ends on one result line, for example `✓ 3 filed · 12s` or
`! 3 filed · 1 left · 12s — see /mnt/music/logs/rip.jsonl (run <id>)`. Piped,
the symbols become `ok` and `warn`. A destination folder that already exists
defers loudly — the album stays in `rip/`, never merged, never deleted. The
move is one atomic folder rename, so Ctrl+C between albums loses nothing (the
in-flight album stays whole in `rip/` too). An empty share exits clean with a
`nothing to file` result line.

## sync-sd

```bash
skive sync-sd                  # auto-detect the card
skive sync-sd /media/USER/CARD # skip detection, use this mountpoint
```

Finds one mounted removable card (auto-mounts under `/media` or `/run/media`
count); none mounted → lists the `sdx`/`mmcblk` disks and mounts your pick
(sudo). The library copies with `rsync -r --size-only` — size-only because
FAT/exFAT reject `-a`'s timestamps; re-runs skip files already on the card.
`validation.json`, `*.log` and `*.cue` are excluded: the card holds only
playable music. A card this run mounted is unmounted on exit — success,
Ctrl-C, or failure; one already mounted stays mounted.

If you pass no mountpoint and no card is mounted, skive lists the disks and asks
`Pick one` on a `›` line. On a terminal, a one-line footer shows the rsync
progress bar, rate and ETA. The run ends on one result line: `✓ synced 4.1 GB ·
2m10s`, or `✗ interrupted · 2m10s — re-run to resume`.

## search music

`skive search music <term>` walks the three staging sources plus
`library/<Artist>/<Year Album>/`: staging hits show `staging (source)`,
album hits `Artist / Album`, matching is a case-insensitive substring. No
hits still exits 0 (did-you-mean when one is near); an unmountable share is
noted and skipped. Scopes and semantics: [tools](tools.md).

## Existing library

One-time steps for a library that predates this pipeline. Run from the repo.
Backfill validation records for albums filed back then without one (dry run
by default — prints every planned write, never replaces an existing record):

```bash
uv run python scripts/backfill_albums.py          # dry run: prints every planned write
uv run python scripts/backfill_albums.py --apply  # write the missing records
uv run python scripts/backfill_albums.py --root /mnt/music
```

Reconstructed records carry `source: unknown`, the release identity found in
tags, and per-track file/duration/format — no AccurateRip data.

The old import database and its log still sit on the share, orphaned —
nothing reads or writes them; delete them whenever.

Record shape and run-log mechanics live in CONTEXT.md — internals stay there.

Related: [setup](setup.md) · [nas-layout](nas-layout.md) · [tools](tools.md)
