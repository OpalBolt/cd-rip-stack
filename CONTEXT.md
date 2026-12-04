# cd-rip-stack

Rip CDs to AccurateRip-verified FLAC. Rip DVDs and Blu-rays to lossless MKV, then transcode to 1080p H.265 for Jellyfin. Machines share one NAS mount and each runs the skive box — rip, transcode, tag and sync all happen inside it. `rip/` stages lossless MKVs, `library/` holds the encodes.

## Language

**Movie**:
A single film. Stages as `<Movie (Year)>_tNN.mkv`; files under `library/movies/<Movie (Year)>/`.
_Avoid_: film, video

**TV show**:
A show with seasons and episodes. Stages as `<Show (Year)>_SNNENN.mkv`; files under `library/tv/<Show (Year)>/Season NN/`.
_Avoid_: series

**Declared type**:
The movie-or-TV intent, stated by invoking `rip-movie` or `rip-tv`. Authoritative over disc metadata, which never decides it — for a TV pick, metadata only prefills the search.
_Avoid_: detected type, pick type

**Volume label**:
The disc's label string from the MakeMKV DRV scan line (`ROGUE_ONE`). A prefilled search query at most — never an output name, never a type.
_Avoid_: disc title, disc name

**Disc title**:
One numbered video blob the disc scan reports (ADR 0021). A disc title is not an episode.
_Avoid_: track, chapter

**Disc scan**:
The one disc read for every video rip: `makemkvcon info` (ADR 0021, replacing the fast scan and its escalation ladder). Gives MakeMKV title numbers, sizes, durations, languages, and segment maps, so the selection table's size column is real and the rip runs per-title with no duration join.
_Avoid_: fast scan, full scan, quick scan, deep scan, pre-scan

**MakeMKV key**:
The `app_Key` activation string in `~/.MakeMKV/settings.conf` inside the skive box (`MAKEMKV_KEY` in `.env` is how it gets there). The free beta key rotates roughly monthly (forum.makemkv.com topic t=1053); a purchased key is permanent. An expired key blocks BD ripping only — DVDs stay free, CDs never touch MakeMKV.
_Avoid_: license, registration, serial

**Eligible title**:
A disc title that can become an episode by default: at or above the TV floor (`max(RIP_MINLENGTH, 600)`, default 600s), not sum-disqualified, and not a decoy-cluster member or scrambled map. Feeds the episode guess's matching pool and the position assignment; sub-floor titles still list in the table's bottom section, dropped by default and rescued only by a table row.
_Avoid_: candidate title

**Play-all title**:
A disc title whose duration equals the sum of a subset of other eligible titles — a compilation, never an episode, never ripped. A tight-window match (±120s) auto-skips; a wider soft-window match auto-skips too, shown with its evidence as `≈ sum of …` — both overridable: a table row assigning it an episode still rips it. The lone title of a play-all-only disc never matches this sum — it is not this term.
_Avoid_: compilation, sum title

**Decoy cluster**:
Three or more disc titles sharing one identical segment map — mass-duplicated playlist obfuscation (Flame & Citron: 82 copies; scrambled cell playback makes durations differ and flags lie). Every member row carries a loud note and the prefill skips them — overridable at the table, like any action.
_Avoid_: duplicate titles, fake titles

**Season**:
A TMDB-numbered season of a TV show. Season 0 is specials. Never inferred from disc structure.
_Avoid_: volume, part

**Episode**:
One aired unit of a TV show, numbered `S02E05` per TMDB. Numbers come from the accepted selection table — prefilled by the episode guess or stated at the cursor — never from disc title numbers, never from command-line flags.
_Avoid_: title

**Episode guess**:
The selection table's pre-filled TV actions, walked greedily from the first unstaged episode (discs are ripped in order, so staged episodes are a contiguous prefix): each episode claims the first remaining eligible title with a green disc÷TMDB ratio, and the walk stops at the first episode with no fitting title or no runtime. A suggestion only — the accepted table builds the map (ADR 0001). Without runtimes or matches, the prefill falls back to one episode per eligible title.
_Avoid_: auto-detect, count guess

**Ratio audit**:
The per-title sanity check: disc duration ÷ TMDB runtime. Green when the ratio fits the PAL fingerprint (~0.92–1.04 — PAL discs run ~4–5% short); yellow otherwise. Durations grade assignments; they never make them.
_Avoid_: duration matching

**Selection table**:
The unified pre-rip TUI — one table component for movie titles, TV titles and CD tracks, rows carrying length, size, audit, action and notes. Prefilled by the audits; every action restatable in place; the accepted table states what rips.
_Avoid_: title menu, picker, confirm table

**Action**:
One row's verb in the selection table — rip, skip, an episode number (TV), main or extra (movie). Audits prefill it; the operator restates it at the cursor, and Space-marked rows fill in order from one typed number; Enter accepts the whole table.
_Avoid_: fix row, map entry

**Episode map**:
The disc-title → episode assignment behind a rip (`0=1, 1=2-3`). Built by the selection table — prefilled by the episode guess, restated per-row before the drive spins; a mistake before the rip never restarts the run.
_Avoid_: mapping string

**Season folder**:
The library folder holding one season's episodes: `Season 01` under the show's `library/tv/` dir. Season 0's folder is named `Specials`.

**Double episode**:
Two episodes on one disc title. Kept as one file, named `S01E01-E02` — never split, except by the Chapter split when the disc is a play-all-only disc.
_Avoid_: split episode

**Play-all-only disc**:
A disc whose only eligible title carries every episode as chapter ranges — no per-episode titles exist to sum, so play-all detection never flags it; the shape itself (one eligible title, assigned a range) is the signal. Ripped as one title, then divided by the Chapter split.
_Avoid_: one-title disc, chapter disc

**Chapter split**:
The post-rip divide of a play-all-only disc's combined file into per-episode files. Chapter starts graded against summed TMDB runtimes suggest each boundary; a table after the rip confirms them (`2=14` = episode 2 starts at chapter 14, 1-based); `ffmpeg -c copy` cuts losslessly at the keyframe-aligned chapters; the combined file is deleted once every piece exists. A declined table, a missing runtime, or any failure keeps the combined `_S01E01-E03` file — the split never loses bytes.
_Avoid_: episode split, cutting

**Main feature**:
The staged title chosen as the film itself — the candidate main nearest TMDB runtime when one clearly matches, or the pick recorded in the validation file when several do; biggest-bytes is only the fallback for legacy folders and shorts. Movies only — never computed for a TV show.
_Avoid_: main title

**Part**:
One disc's share of a movie split across discs, declared by `--part N` at rip — disc 1 of a declared set wears `.p1`, not the bare name. Staged `.pN`; a main feature's parts merge into one file at transcode (track sets must match first). Parts holding the same track set in a different order — the Two Towers discs staged their eng/dan subtitles differently — align by stream-copy remux into part 1's order before the merge, the guard re-running on the remuxed files; a different set, or one still mismatched after alignment, quarantines whole. Extras' parts stay split.
_Avoid_: side, disc file

**Rip-complete**:
The transcode eligibility gate: a staged main whose rip run has landed (no junk label left) and whose part set is whole. No flag means single disc, complete at rename; `--part 1` declares a set; the `--part N≥2` end-of-run prompt `More discs for <movie>? [y/N]` completes it — bare Enter means no, the count recorded in the validation file. An unconfirmed set, or a legacy `.pN` folder with no record, defers loudly (`! waiting for more discs: …`) — never encoded, never a session-cap slot, never disposed.
_Avoid_: done marker, rip-DONE, done indicator

**Extras**:
Bonus features staged `<Movie (Year)> - Extra NN[.pN].mkv`; filed under `extras/` beside the movie or show. The movie prefill rips only the main (ADR 0015) — extras stage only when the selection table sets their rows to extra. An aired special is not an extra — it is a Season 0 episode.
_Avoid_: bonus, featurette, special

**Extras marker**:
The validation.json `extras` key (`include`, `quality`) that decides a movie's extras at transcode. An accepted movie table with extra rows both rips them and marks them (ADR 0015) — unmarked extras reach staging only from legacy rips. Unmarked (`include: false`) they never encode: the source is disposed with the main (deleted, or `-k` parks it). Marked, they encode at `quality` — `superfast` (default) or `full` (the main's preset); a hand edit after `scripts/backlog-mark.py` marks older rips. `scripts/sync-marks.py` propagates the library copy's marker to rip and lossless.
_Avoid_: extras flag, keep flag

**Session cap**:
One `skive transcode` run by default encodes every staged main feature — unlimited is the default (`-n N` takes a deliberate slice; the rest stays in staging, deferred loudly with a count). Stated once with a deliberately vague estimate (2–10 min per main on the skive box) — never per title. A main already encoded in the library never counts against the cap.
_Avoid_: batch size, throttle

**Already-in-library skip**:
Transcode never re-encodes what the library holds: a staged main (or TV episode) whose library file already exists is skipped before any copy or encode — the staged sources park under `lossless/<type>/<Name (Year)>/`, and a source lossless already holds is a duplicate, deleted. Unmarked extras ride the skip's disposal as they ride a shipped main; the skip logs one note per unit naming every file's fate (parked/deleted) and never burns a session-cap slot. Extras (rolled `<Name (Year)> - Extra NN` names) and marked extras are not covered.
_Avoid_: dup skip, re-rip skip

**Junk label**:
A staged file still wearing a MakeMKV-chosen name — the bare drive pattern (`B1_t00.mkv`) or one derived from the disc's volume label (`X-Men- Apocalypse_t00.mkv`); neither carries a year. Real iff the base ends `(YYYY)` — the one rule both the rip's rename guard and transcode's skip use. Renamed away after the rip; transcode skips any file still wearing one.
_Avoid_: label, code

**Transcode box**:
Retired name for the skive box, from the era when one laptop ran `skive transcode` in a hand-built container of its own; the skive box replaced it, and run logs plus ADRs still say the old name. The laptop's VCN hardware still sets the encoder story (`-e auto` resolves to `hevc_vaapi` there; ADR 0010 records the path and its 2026-11 hardware revision). Say skive box.
_Avoid_: encoder box, GPU box, BC-250

**Prefetch**:
The transcode copy overlap: as soon as one unit's own copy finishes, the next unit's source starts pulling from the share into the workdir, overlapping the current unit's subs, crop and encode. One unit of lookahead only — one encode runs at a time, and the finished encode's ship (move to the library, sidecars, doc, source disposal) runs in one background thread, one deep, overlapping the next unit's encode. A failed ship fails that item, keeps the local encode and leaves the source in staging. The ship's time is its own `ship` phase in the run log and summary. Its start and its finish (`ready`, with size, rate and time) are event lines in the current item frame. Without workdir headroom for the next source, that item falls back to the sequential copy with a loud note.
_Avoid_: download, upload, double-buffering

**Crop gate**:
The rule that decides a title's black-bar crop at transcode: sampled detection (~6 probes spread over 10–90% of the file), per-side bar as the median across probes, at most one probe per side dissenting beyond ±4 px (a lone dissent is a credits or dark-scene outlier), sides under 16 px crop as nothing, per-axis totals capped at 30%. Unstable or over-cap detection means no crop plus a loud note; applied values are recorded in the run log and validation.json. Applies to everything encoded — mains, TV episodes, extras — on every encode path.
_Avoid_: autocrop, letterbox removal

**Misflagged anamorphic**:
A staged title whose aspect flag lies about its content — 16:9 anamorphic material flagged 4:3 (SAR 16:15), so players squeeze it thin. Diagnosed by ffprobe's flag against cropdetect's measured bars — the movie rip's post-rip validation runs this over every staged file and prints the exact remedy command as a loud warning; the remedy is a mkvpropedit display-dimension fix on the lossless file, never an encode-time override, and always the operator's one pasted command.
_Avoid_: aspect bug, wrong AR

**Keep-SAR encode**:
The encode aspect policy: an encode inherits its source's sample aspect ratio (a 720×452 crop of PAL 16:9 encodes at SAR 64:45, displaying ~2.35:1) — never baked to square pixels, never upscaled; players do the display math.
_Avoid_: square pixels, bake aspect

**Encoder backend**:
The encode path a transcode run resolves to per box — the tool and hardware behind the encode (`hevc_vaapi`, `h264_vaapi`, `x265`), distinct from the codec it emits (H.265/H.264) and its rate control (CQP level). `-e auto` walks the capability ladder once per run — HEVC entrypoints → `hevc_vaapi` CQP 28, H.264-only entrypoints → `h264_vaapi` QP 28, neither → CPU `x265` fast — and the resolved rung is recorded in the run opener. QP 28 is unified across hardware rungs: quality eyeballed as fine, ~40% smaller encodes than CQP 24.
_Avoid_: codec (for the backend), codex

**Lossy-only audio**:
The video library's audio rule, applied per track at transcode on every backend: a lossy track copies through; a lossless track drops when the title keeps at least one lossy track, and transcodes to ac3 when none does. The music library's FLAC is untouched — video only.
_Avoid_: no-PCM, audio passthrough

**Staging**:
Finished lossless rips waiting for their next step. Video stages under `/mnt/videos/rip/<type>/<Name (Year)>/d<disc>/` — one folder per title, `d<disc>` is the ripping drive so parallel drives never collide on junk labels; promotion moves finished files up into the `<Name (Year)>` folder. The `<type>` level (`movies` or `tv`) is what tells transcode a file is TV. Music stages under `/mnt/music/rip/<music source>/<album>/` — one folder per album, and `file-music` moves it into the library, so an album still in `rip/` is not yet filed. A mid-rip file still wears its junk label.

**Music source**:
Where an album came from: `cd` (a cyanrip rip), `bandcamp` (a download), or `other` (any other download). The first folder under `/mnt/music/rip/`; all three arrive fully tagged and file identically by their own tags — the source decides where an album waits, never how it files — with ReplayGain and art filled in only where the tags lack them.
_Avoid_: ingestion method, origin

**Filing**:
The step that moves a staged album into the library by its own tags (ADR 0026) — trusting what its source wrote, filling in only what is missing: ReplayGain when the tags lack it, art when no image rides with the album. One atomic folder rename per album, carrying the album's provenance record and sidecars with it; a destination that already exists defers loudly, never merges.
_Avoid_: tagging, import, autotag

**Lossless folder**:
Where `-Keep` parks lossless sources after transcode, until the encode is verified by eye and purged by hand: `lossless/<type>/<Name (Year)>/`. Never clobbered, never auto-deleted. Replaces the old flat `rip-DONE`.
_Avoid_: rip-DONE, done folder

**Issues folder**:
Quarantine for lossless sources whose transcode or subtitle pass failed: `issues/<type>/<Name (Year)>/` — the source plus that run's `rip.jsonl`/raw log lines, contained together. `transcode.py --retry` re-runs items from here. Nothing in the pipeline deletes a source until its sidecars are verified — a failed file waits here for retry, never in `lossless/` (which is verified-and-pending-purge).
_Avoid_: failed folder, retry queue

### Validation

**Validation file**:
`validation.json`, born in the title folder at rip: TMDB id/type/runtime, volume label, per-title durations and check results, plus the chosen main and part-set record. A TV show holds one document per show — every season with its episodes (the current actuals) and its disc index (volume label, run, the episodes each rip run staged). Travels staging → transcode → library (TV: into each Season folder beside the encodes); transcode appends its encode results to it. Pre-feature rips get theirs reconstructed by `scripts/backfill_validation.py` (dry-run default, `--apply` writes). An album holds a `kind: "album"` document: music source, release identity (MusicBrainz id or Bandcamp URL), per-track file/duration/format, and a disc index (run, drive offset, per-track AccurateRip status, confidence and CRC32 for `cd`). A CD rip's record is born complete in `rip/cd/<album>/` — cyanrip's report names the release, every track, and each checksum; downloads get theirs at filing. The filing step stamps each disc's filing facts, rebuilds the track list from the filed files, and carries the document into the library album folder together with cyanrip's `.log`/`.cue`. AccurateRip results are proof, never a gate: a disc missing from the database still rips and exits clean, with its not*found tracks named in the run log. Pre-feature albums get a `reconstructed` one (source `unknown`, no AccurateRip).
\_Avoid*: manifest, metadata file, verification.json

**Candidate main**:
A movie-rip title at or above the main floor (2400 s). One candidate near the TMDB runtime names the main outright; several near it prefill the biggest as main with the ambiguity named in the notes — restated at the table with `m`.
_Avoid_: main title, feature-length title

**Library checker**:
The consistency pass over `library/` (`skive validate`): durations vs TMDB, duplicate ids, stray staging names (`_tNN` and old `_eNN` labels), missing episodes. Ratio rows carry a severity — red once the deviation exceeds what a PAL-vs-NTSC conversion explains — and a Δ-from-norm value. `--json` emits the report as data; `--issues` shows only the problems plus a per-folder action plan. Report-only except `--fix`, the one mutation: it renames staging-labelled `extras/` files to the `<Name (Year)> - Extra NN` form.
_Avoid_: lint, audit (that name belongs to the ratio audit)

### Search

**Ripped search**:
The `skive search <scope> QUERY` answer to "have I already ripped this?" — scope is required: `movie`, `tv`, `video` (both), `music`, or `all`. A case-insensitive name match across every on-disk root of the scoped shares (`library/`, `rip/`, `lossless/`, `issues/`), each hit reported with its state (staging, library, lossless, issues); TV hits list their seasons, album hits match artist or album folder names and staging hits name their music source. Zero hits answer with a did-you-mean suggestion. Always exit 0, never a database — the directory walk is the index.
_Avoid_: library search, catalog, index

**Rip preflight**:
The duplicate gate fired once the run's name is settled — after the movie pick (inside the identity gates) and after the TV season prompt: an exact-name title folder on disk escalates the confirm to default-No (bare Enter refuses, explicit `y` rips anyway). TV staging never escalates — staged episodes are the interrupted-re-rip path; a TV show on disk with other seasons only informs; adding extras to an owned title is the normal case and takes the explicit `y`.
_Avoid_: duplicate check, pre-scan

### Languages

**Keep set**:
Danish and English — the languages this library is built around. The subtitle pass filters to exactly this; audio selection starts here and only widens.
_Avoid_: language list, wanted langs

**Original language**:
The pick's `original_language` from TMDB, widened into the audio selection as a three-letter MakeMKV code. `-` or an unmapped code contributes nothing.
_Avoid_: source language, origlang

**Selection string**:
MakeMKV's track picker at rip time, injected per run: audio limited to the keep set plus the title's own languages, subtitles unfiltered.
_Avoid_: selection rule, sel string

**Scan-driven selection**:
A selection string built from the scan's reported track languages, not TMDB alone. Guarantees the rip keeps a title's audio when none of it matches the keep set or the original language.
_Avoid_: smart selection

**Audio gate**:
The post-rip check that a staged main or episode holds at least one audio stream. A trip fails the item loudly; the remedy is a keep-all re-rip. Extras are unchecked — galleries and menu videos legitimately carry no audio.
_Avoid_: audio check, silent-rip guard

**Keep-all re-rip**:
The remedy rip for a tripped audio gate: `rip movie`/`rip tv` run with `-K/--keep-all` so every audio language stages, that run only. Subtitles are unfiltered by then regardless.
_Avoid_: force rip

**Subtitle shortfall**:
A staged title missing keep-set subtitle languages its scan promised. A warning in the run log, never a failure.
_Avoid_: sub gap, missing subs

### Subtitles

**Sidecar**:
A subtitle file next to a library video, named `<base>.<lang>[.<flag>].srt`. The subtitle form on main features and TV episodes; extras keep their subs embedded.
_Avoid_: external subtitle, extracted sub

**Bitmap track**:
An image-based subtitle track (PGS from Blu-ray, VobSub from DVD). Reaches a sidecar only through OCR.
_Avoid_: image sub, PGS track

**Text track**:
A character-coded subtitle track (SRT, ASS/SSA, WebVTT). Converts to a sidecar directly.

**Forced track**:
Subtitle events covering foreign-audio dialogue only, flagged by disposition at rip time. Sidecar suffix `.forced`.

**Full track**:
One language's complete dialogue track. At most one per language per video; duplicates resolve by policy, not by suffixing.

**SDH track**:
A full track carrying sound-effect descriptions, unflagged on disc. Identified by OCR output, sidecar suffix `.sdh`.
_Avoid_: HI track, captions

**Barren track**:
A kept bitmap track whose OCR yields zero cues — every image dropped as unreadable, seconv reporting no matching tracks. Drops from the pass with a loud note and the encode ships without that sidecar; only a tool failure (seconv/tesseract crash) quarantines. A deterministic re-failure must never sit in `issues/` forever.
_Avoid_: empty track, blank track

**Subtitle pass**:
Extraction + OCR + naming that turns a main feature's or TV episode's tracks into sidecars. Runs inline at transcode for new rips; a one-off backfill covers the existing library.
_Avoid_: subtitle extraction, sub rip

### Logging

**Event line**:
skive's own line about what a run is doing — four kinds, each a symbol on a TTY and a word when plain: `ok` (`✓`, an item finished), `info` (`·`, routine events, skips, deferrals), `warn` (`!`, the loud note: something off, run continues), `fail` (`✗`, something failed). Always stderr and always kept in scrollback; `ok`, `warn` and `fail` also land in the run log, so screen and record never disagree. stdout carries only data answers (`search` hits, `--json`). skive has no bare `print` — every line is an event line, a console table or prompt, or a data answer.
_Avoid_: log message, print

**Run view**:
The console the long-running commands draw while they work — `rip movie`, `rip tv`, `rip music`, `transcode` — as framed scrollback: a run opener box, then one item frame per item streaming its event and tool lines into ordinary scrollback, and a closed live box redrawing beneath them (the situation: current item, progress bar, ETA, background activity such as the prefetch copy, the perf line). Interactive moments — pick prompts, the selection table — suspend the live box; the run's end removes it and prints the run summary. Piped, `NO_COLOR` or `TERM=dumb`, the same event stream renders as plain tagged lines with no box characters. Never gates the durable logs — run log and raw log are always written.
_Avoid_: TUI, dashboard, progress screen

**Run opener**:
The closed box a run view prints when its work is settled, stating the run's scope — for transcode the session count against the queue (`4 of 63 this session (cap 4, ~8–40 min) · 59 deferred`), the encoder choice and the scan-skip count, with each skipped path as a `!` line right under the box; for rips `Andor (2022) S01 · disc 2 · /dev/sr0`. Nothing of the run prints above it. Rips print it after their interactive phase (search, picks, selection table), since the scope is unknown before.
_Avoid_: banner, header

**Item frame**:
The frame a run view draws in scrollback around one item: a header rule `╭─ 1/4  Bad Boys (1995) ───╮` when the item starts (position counts this session's items, not the whole queue — a rip's disc title, a music track), its event lines between `│ … │` sides, and a closing rule `╰─ ✓ done 7m56s ───╯` carrying the item's result. Every line is drawn whole at the shared width, so it streams line by line.
_Avoid_: item heading, section, separator

**Run summary**:
What prints when a run view's live box clears: warn/fail event lines replayed, then one rounded box titled `summary` holding a table of the run's items — transcode: item × copy/merge/subs/encode timings × total × result (a prefetched copy shows its real time marked `⇢`); rip movie/tv: title × duration × size × result; rip music: track × duration × result — columns empty for every item dropped, the result column a symbol plus word. The box's bottom title is the closing result line: counts, total time, and after a failure where to look next (`✗ 1 failed · 3 ok · 2h41m — see logs/run/….log`). The `--keep` banner prints under the box. The one-glance outcome of a run; the full story stays in the run log.
_Avoid_: final report, recap

**Perf line**:
The transcode run view's live-box lane: whole-system CPU % (a /proc/stat delta) plus the CPU and GPU package temperatures (hwmon), whichever sensors are readable — `CPU 62% · cpu 78°C · gpu 61°C` — red at ≥ 95 °C (thermal-throttle territory on the encode box). Transcode only. Never prints in the plain-line fallback; an unreadable sensor is omitted, never warned — a missing number is not a failure.
_Avoid_: system monitor, sensor readout

**MusicBrainz miss**:
A `rip music` run that stops before ripping because cyanrip can't resolve the disc's DiscID to one release. There are three cases. **Not found**: the DiscID is on no release. **Stub**: it matches only a CD stub. **Multiple releases**: it is attached to several releases. skive never prompts. It fails the run with a yellow box naming the case, the DiscID, and the way forward: the attach URL (attach the disc to its release on MusicBrainz, then re-run), or for multiple releases, the candidates, the disc's MusicBrainz page to detach wrong releases, and the `-R <n>` re-run command. Once MusicBrainz is fixed, later rips of that disc resolve on their own.
_Avoid_: lookup error, metadata failure

**Stall guard**:
The per-track rip budget in `rip music`: a track may not rip and encode longer than `max(10 min, 3× its audio duration)` — durations from a TOC-only pre-pass (`cyanrip -I`), so a legitimately long track never trips. A tripped track kills the cyanrip pass; nothing of a killed pass survives (cyanrip buffers the audio in RAM — its staged files are 0-byte stubs, purged on the spot), so the continuation pass re-rips the disc without that track (`cyanrip -l`), healthy prefix included. The skipped track leaves a hole: the run fails, the summary names the track stalled, the run log carries the hand re-rip command, and the disc index records the stalled numbers. Three stalled tracks end the run — wipe or replace the disc. Never a retry — cd-paranoia already retried; a human wipes the disc and re-rips by hand. Not an Interrupt (no operator, the run continues), and never armed alongside `-Z` (rip-until-checksums-match is slow by design).
_Avoid_: timeout, watchdog, kill counter

**Run log**:
The durable event record every run appends over NFS: `logs/rip.jsonl` on the videos share for video runs, on the music share for music runs (`rip music`, `file-music` — a `file-music` run also logs one `filed`/`left` line per album) — one JSON object per line (`ts, run, script, software, name, phase, status, elapsed_s`). A `rip music` run logs `name` as `-` until cyanrip reports the disc's identity, then carries `Album artist - Album` from cyanrip's header on every later line; a failed run keeps `-`. A transcode run logs one timed line per part — `copy`, `merge`, `subs`, `encode` — each with its own `elapsed_s` and the part's numbers in `status` (`5744 MB at 64 MB/s`), so copy slippage and encode slippage are separable trends; a phase that dies mid-run closes with `FAIL` and its elapsed. Replaces the old 8-column text `rip.log`.
_Avoid_: verification log, event log

**Raw log**:
Verbatim tool output for one run, captured while it runs: `logs/raw/<run>.jsonl`. Deleted on a clean exit; kept when a run fails or is interrupted. A rip that stages nothing fails even at makemkvcon rc 0 — MakeMKV reports aborted title saves (BD read/hash errors) as messages, not exit codes — so the raw log naming the error survives. Verbosity (`-v`, `-vv`) only gates the console — both logs are always written.

**Scan dump**:
The disc scan's verbatim `makemkvcon info` output, persisted the moment the scan runs: `logs/scan/<run>_<volume label>.txt`. Never deleted — a disc's structure is in hand exactly once, while questions about it surface later at a table or a stuck prompt, when the disc may already be out of the drive. Replays through the scanner with `MAKEMKV_INFO="cat <dump>"`, so a questioned table is reproducible without the disc.
_Avoid_: scan log, issue log

**Interrupt**:
What Ctrl+C means everywhere: the child tool is signalled (up to 5 s, then killed), the in-flight partial file is deleted — no partial rip is ever left hanging — completed renamed titles are kept, `rip.jsonl` records `status=interrupted`, and the process exits 130. A second Ctrl+C exits instantly without cleanup; the next run's junk purge sweeps what's left.
_Avoid_: cancel, abort

**Alignment crop**:
The crop the hardware encode rungs apply before upload so the frame already matches the encoder's alignment: height to 16 on both rungs, width to 64 on the HEVC rung (ADR 0027). Distinct from the bar crop, which removes black bars and runs first.
_Avoid_: padding crop, green-line fix

### The box

**Skive box**:
The one podman/docker container every machine runs: a Fedora image carrying every tool and a baked skive, configured entirely by `compose.yaml` + `.env`, entered through a small wrapper script. Shares and drives arrive from the host — the box never mounts.
_Avoid_: transcode box, universal box, environment
