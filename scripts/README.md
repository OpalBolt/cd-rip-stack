# scripts

Operator scripts that live outside the installed CLI. Run them from the repo
root unless a usage line says otherwise.

## Box probes

- **bench.sh** — encoder benchmark: cuts a 5-min sample from a staged title
  and times x265 medium/fast/superfast plus VCN hardware HEVC via ffmpeg
  VA-API. Run it on the skive box (`bash scripts/bench.sh
/path/to/staged-title_t00.mkv`) when choosing or revisiting a transcode
  preset. Read-only on the source; writes only to `/tmp`.

- **info-bundle.sh** — gathers one machine's encode-capability facts (CPU,
  GPU, render nodes, VA-API entrypoints, ffmpeg encoders) into
  `info-bundle.txt`. Run it on any box whose capabilities you need on the
  dev machine; probes are read-only.

## One-off sweeps

Each of these dies with its test once its sweep has run on the box and
verified — they exist to fix the existing library, not to stay.

- **audit_lossless_audio.py** — audits the video library for lossless audio
  tracks (the lossy-only rule) and with `--fix` remuxes offenders in place.
  Dry-run by default; `--fix` mutates. Run it when a rip path may have let
  lossless audio through.

- **backfill_art.py** — fetches cover art for library albums filed without
  any (tags, then Cover Art Archive). Dry-run by default; `--apply` writes.
  Run it once after adding albums whose art did not resolve at filing.

- **fix_green_line.py** — repairs the green bottom rows VCN padding baked
  into library encodes (ADR 0027), re-encoding from the lossless source
  where one resolves. Dry-run by default; `--apply` re-encodes, `--all`
  extends the run beyond files that scan green. Run it on the skive box
  over the video library; it needs a VA-API HEVC encode device.
