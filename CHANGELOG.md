# Changelog

Notable user-visible changes to skive. Entries are added by the AI under
`## Unreleased` as part of every `feat`/`fix` PR; the approver verifies the
entry exists before merging. At release time, Unreleased entries move under a
dated heading.

## Unreleased

- feat(music): MusicBrainz traffic goes through one identified door
  (`User-Agent: skive/<version> (<contact>)` — `MB_CONTACT_EMAIL`, else the
  repo URL; ADR 0029): ws/2 lookups retry load-shaped failures (5xx,
  network errors) at 5/15/30 s with a visible warn line per retry, 4xx fails
  fast, exhaustion keeps the no-lookup outcome; cyanrip's own internal
  MusicBrainz query aborts on a 5xx at disc identification too, and skive
  re-runs the invocation at the same pacing (warn line per retry); the
  online probe and the
  Cover Art Archive fetch stay single-shot, both now identified too. doctor
  reports the contact in use in its environment table (warn when
  `MB_CONTACT_EMAIL` is unset and the repo URL stands in).
- the retired one-off scripts (`scripts/backfill*.py`, `sync-marks.py`,
  `backlog-mark.py` and friends) are deleted — they live on in git history
  if ever needed again
- fix(music): a MusicBrainz outage no longer files albums unproven — the
  release-type lookup retries 3x (1.1 s apart, a 4xx fails fast), and when the
  tags carry a release id MB still cannot answer for, file-music leaves the
  album in staging for a run that can prove its home; `-f/--force` opts back
  in to file unproven with the loud note (the old behavior — comp-tagged
  albums used to file unproven silently, a VA soundtrack landing in
  `_Compilations/` instead of `_Soundtracks/`). A 503-day (2026-12-08)
  proved the stakes: cyanrip aborted a rip at disc identification, and
  `Sikken en Julefest` filed unproven, its CAA group-art fallback silently
  skipped.
- fix: share checks read `/proc/self/mountinfo` and classify by fstype, so
  a bind of a local directory no longer passes as the NAS share — a stray
  `MUSIC_MOUNT` once quietly filed a day's CD rips into `/tmp`. rip, file-music,
  transcode and sync-sd refuse a local target unless `SKIVE_ALLOW_LOCAL=1`
  is exported (the dev-box opt-in).
- fix: the VAAPI rungs crop the height to 16 as well (`floor(ih/16)*16`), so
  VCN's padding no longer shows as 8 green rows at the bottom of encodes
  (ADR 0027). `scripts/fix_green_line.py` scan-finds the green files in the
  library and re-encodes them (dry-run default, `--apply`; `--all` for a
  full re-transcode from lossless).
- feat: `-e auto` resolves a three-rung encoder ladder from a per-profile
  vainfo probe (once per run): HEVC entrypoints → `ffmpeg hevc_vaapi` CQP
  28, H.264-only → `ffmpeg h264_vaapi` QP 28 — a new rung that keeps the
  crop gate and bwdif but drops VCN's 64-px alignment crop — and neither →
  CPU x265 fast unchanged; `-e vaapi` accepts either hardware rung and
  fails fast on a box with none. QP 28 replaces CQP 24 on every hardware
  rung: a per-rung calibration that happens to be unified, not an
  equivalence claim (QP numbers do not transfer between encoders).
- feat: `skive doctor`'s VA-API row reports encode profiles — HEVC +
  H.264, HEVC only, H.264 only, or none, with decode-only (VLD)
  entrypoints never counted — so a box's rung in the `-e auto` ladder
  reads straight off the table.
- build: the box image installs the i965 VA driver (`libva-intel-driver`)
  beside the freeworld Mesa swap — the modern Intel driver never loads on
  Ivy Bridge (Gen7), so the W530's HD 4000 iGPU gets its H.264 encode
  entrypoint from i965.
- feat: video-library audio is lossy-only on every backend — lossy tracks
  copy, lossless tracks (PCM, FLAC, ALAC, TrueHD, DTS-HD MA) drop when a
  lossy track survives, and an all-lossless title transcodes every track
  to ac3 with channels kept; the hardware rungs ffprobe-classify each
  track before encoding and refuse the item on an unreadable probe, while
  the HandBrake paths approximate the rule with a lossy-only
  `--audio-copy-mask` plus the ac3 fallback.
- feat: `scripts/audit_lossless_audio.py` audits the existing library
  against the lossy-only audio rule — a dry run by default, `--fix`
  remuxes each offending file audio-only through a verified temp (video
  and subtitles stream-copied, lossless audio transcoded to ac3; any
  failure leaves the original untouched); the music library's FLAC is by
  design and never in scope.
- build: `FEDORA_VERSION` build arg (default 43) picks the box image's Fedora
  release, so a box whose hardware the newest ffmpeg/libva no longer serves
  builds an older stack: `FEDORA_VERSION=41 podman compose build`.
- feat: `scripts/backfill_art.py` — one-off sweep that backfills cover
  art for library albums filed without any, through the filing step's
  own priority (embedded picture, Cover Art Archive release front,
  release-group front); dry-run by default, `--apply` writes, and the
  unfixable are reported for a hand scan

- fix: `skive file-music` fetches Cover Art Archive art for CD rips —
  cyanrip writes the MusicBrainz release id as `release_id`, a tag the
  art lookup never read, so the fetch was silently skipped for every
  CD rip; the fetch now also falls back to the release group's front
  when the pressing itself has no scan

- fix: `skive file-music` widens a staged album folder's permissions
  before the move — cyanrip stages dirs 0700 and the atomic rename
  carried that into the library, where Navidrome (not the ripping
  user) could not read the album; filed folders are now 0755

- fix: `skive file-music` no longer crashes on a truncated track —
  mutagen raises where it returns None for unreadable files, so the
  reader now treats a raising file as a loud left: the album stays
  whole in staging with the file named, the run carries on
- feat: `skive file-music` unpacks the raw Bandcamp zips an owner drops
  into `rip/bandcamp/` — each album lands beside its zip, the zip deleted
  only once the folder stands, a broken zip kept whole with a loud note —
  so a Bandcamp purchase reaches the library by dropping the zip in
- feat: `skive tag` is replaced by a native `skive file-music` that files
  staged music by the tags its sources already wrote — mutagen reads,
  nothing is re-guessed or rewritten, ReplayGain and art fill in only where
  tags lack them — so beets, beetcamp, pylast and pillow leave the box
- build: `scripts/info-bundle.sh` — run on any box to gather its encode
  capability into `info-bundle.txt`: VA-API entrypoints, drivers, ffmpeg
  encoders and a 10 s 1080p bench per candidate backend, so the encoder
  choice for a box rests on measurements
- feat: `skive doctor` validates the TMDB key against the API's
  validate-key endpoint — a rejected key (401) fails the table while an
  unreachable API only warns; `require_online` now says "rejected"
  instead of "unreachable" on a 401, so a bad `TMDB_API_KEY` no longer
  reads as a network problem
- fix: the box starts on single-drive machines (the rip box) — the optical
  device override is now generated by the `./skive` wrapper from the
  `/dev/sr*` and `/dev/sg*` nodes the host actually has, replacing the
  checked-in `compose.rip.yaml` that hardcoded a two-drive layout and died
  on `stat /dev/sr1` wherever the second drive does not exist
- fix: real-looking disc labels without a year ("X-Men- Apocalypse") no
  longer dodge the staged-file rename — `rename_staged` now skips only
  promoted names (this display or any `(YYYY)` tail, the shape transcode's
  junk guard accepts) instead of the old looks-real heuristic, so such
  discs land in transcode's queue instead of its junk-skip lines
- fix: the box starts on drive-less machines (the transcode box) — optical
  device nodes moved to `compose.rip.yaml`, which the `./skive` wrapper adds
  only when `/dev/sr*` exists on the host (a device compose lists must exist
  at container create), and `skive doctor` skips the drive, makemkvcon, and
  key checks as warns on a box with no optical nodes instead of failing them
- feat: the skive box — one Fedora container (Containerfile + compose)
  driven through a `./skive` wrapper replaces the distrobox setup script
  and the Arch host install path; clone, build, `./skive doctor` is now the
  one setup path on any machine.
- feat: a `MAKEMKV_KEY` declared in the environment self-heals at startup —
  skive writes it into MakeMKV's settings.conf (idempotently; the env key
  always wins), so key rotation is a one-line `.env` edit. With no env key,
  the remind-only behavior stands.
- feat: `skive doctor` checks the machine in one green table — drives, share
  mounts, MakeMKV key, tesseract languages, encode capability — and exits
  nonzero when a prerequisite is missing; it checks, never fixes.
- fix: a disc with several forced subtitle tracks in one language (e.g. two
  English forced tracks) shipped duplicate sidecars with the same name; now
  the track with the most cues wins and only one sidecar is written.
- backfill: OCR now runs on a local copy of each MKV instead of reading the
  NFS file many times, and a new `-j N` option processes N files in parallel;
  an unexpected error on one file no longer aborts the whole library run.
