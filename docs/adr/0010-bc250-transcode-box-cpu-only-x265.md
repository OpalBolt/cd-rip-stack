# Transcode moves to the BC-250 box: CPU-only x265, HandBrake in a distrobox

The Windows transcode machine retires. Its replacement is an AMD BC-250 — the
PS5-derived Cyan Skillfish board (Zen 2, 8 cores unlocked, 16 GB GDDR6) already
running Bazzite. That silicon has no usable video engine: the VCN block is
factory-unprovisioned and eFused off, and Sony blocks the firmware, so hardware
encode/decode cannot exist on this machine under any tool. It would not help
anyway: HandBrake on Linux has no VAAPI encoder at all (the VAAPI branch is a
long-running unmerged PR; the VCN/AMF path needs proprietary amdgpu-pro, which
an immutable OS cannot host). The community `bc250-vaapi` shim was evaluated
and rejected for this pipeline: its H.264 path is libx264 on the CPU behind a
VAAPI costume, and its HEVC path is a slice-parallel, CBR-oriented streaming
encoder built for Sunshine/Moonlight — the wrong shape for quality-based
archival encodes.

So the encoder stays what the library was built with: HandBrake, x265, CPU
only, the GPU idle during transcode. The transcode becomes `skive transcode` —
the standalone-by-design `windows/transcode.py` (which stays in the repo,
untouched, for the retired box) gets ported into skive so policy code (run log,
interrupt, validation.json) is shared instead of duplicated. On the box, skive
runs inside one distrobox carrying the system tools HandBrake (RPM Fusion),
mkvmerge and tesseract with eng/dan; mise already provides python, uv, seconv
and ffmpeg from the repo. The NAS videos share mounts at `/mnt/videos`, same
as the rip box; runs are invoked by hand, same operational shape as before.

The switch is gated by a benchmark on real discs: quality identical to the
naked eye and output size within ~10% of the Windows box encoding the same
disc, with the BC-250 allowed to be a little slower. Overnight-per-title is
explicitly not acceptable — the staged backlog must drain in reasonable time,
not weeks. What happens if the benchmark misses the bar is deliberately
unplanned; that bridge gets built when reached.

## Consequences

- No hardware encode path exists on this box, ever. A future hardware-encode
  requirement means different hardware, not different software.
- HandBrake's GPU encoder flags (`nvenc`/`qsv`/`vce`) are dead weight on this
  machine; only `x265` can run there.
- The vaapi shim remains uninstalled for the transcode path; if the box ever
  serves as a Sunshine/Moonlight game streamer, that is its home turf — a
  separate concern from this pipeline.
- `windows/transcode.py` and its tests stay as the retired box's frozen
  artifact; new transcode work happens only in skive.

## Revision (2026-11-04)

The "mise already provides python, uv, seconv and ffmpeg from the repo"
consequence above is superseded: the transcode box is now self-contained —
a plain `distrobox create -n transcode --image fedora:41` plus the repo's
`scripts/setup-transcode.sh` (run once, idempotent) installs everything:
HandBrake, mkvtoolnix, ffmpeg, tesseract, seconv (pinned v5.3.0) and skive
itself, inside the container. Mise stays a rip-box tool; nothing on the
transcode box comes from mise. Updating skive on the box is `git pull` in
`~/git/cd-rip-stack`.

## Revision (2026-11-05): hardware encode joins as `-e auto`

The Ryzen AI 7 350 laptop benchmarked its live VCN against the BC-250's
CPU x265 (scripts/bench.sh): ~1618 fps on a DVD sample, ~181 fps at
1080p — a feature-length Blu-ray encodes in roughly 16 minutes — and the
operator's eyeball passed CQP 24 on both a DVD and a Blu-ray title. So
the ADR's own escape hatch fires — "a future hardware-encode requirement
means different hardware" — and the laptop is that hardware.

`skive transcode` gains `-e auto` (the new default): a vainfo-probed VCN
resolves to ffmpeg `hevc_vaapi` CQP 24 (HandBrake still cannot VAAPI on
Linux), else the run falls back to x265 at the fast preset — the BC-250's
behavior is unchanged by construction. `-e x265` keeps the archival
baseline untouched. The dead `nvenc/qsv/vce` choices are gone.

Decisions baked into the hardware path, each paid for on the bench:

- width is cropped to VCN's 64-pixel alignment before upload (720→704 on
  DVDs, inside the ITU overscan); the hardware's own padding bleeds a
  stretched right edge; height is aligned too since ADR 0027 (the
  conformance window left green rows in the frame)
- bwdif with deint=interlaced replaces detelecine+decomb — progressive
  frames pass untouched; NTSC telecine loses inverse-telecine (PAL
  library)
- audio and subtitles stream-copy through ffmpeg — no HandBrake copy-mask
  or ac3 fallback; MKV muxes every codec the rips carry
- the freeworld VA-API driver and `--display drm` probing are required;
  the host's mise shims must not shadow the box's ffmpeg (skive prefers
  /usr/bin, bench.sh pins PATH)

## Amendment (2026-11): the BC-250 retires from the transcode path

With the laptop's VCN carrying `-e auto`, the BC-250 no longer transcodes:
the Ryzen AI 7 350 laptop's `transcode` distrobox is the only transcode box
(`hevc_vaapi`, `-e auto`; the box story lives in docs/transcode.md). This
ADR's original decision text above stays as history. The crop policy that
now rides every encode is ADR 0011 (black-bar crop gate).

## Amendment (2026-11-23): the encoder ladder — three rungs, QP 28, lossy-only audio

A third transcode box joins the laptop: a ThinkPad W530 (Ivy Bridge i7,
HD 4000 iGPU) probes as H.264-only VA-API hardware, so `-e auto` widens
from an HEVC-or-nothing switch into a three-rung capability ladder. The
W530's K1000M stays out — dead on the 470 legacy driver; the info-bundle
data rejects it, not opinion. The box image carries the i965 VA driver
because the modern Intel driver never loads on Gen7; on that silicon i965
is the only route to an encode entrypoint.

`-e auto` resolves once per run from a per-profile vainfo probe: HEVC
entrypoints → `hevc_vaapi`; H.264-only → `h264_vaapi`; neither → CPU
x265 fast, unchanged. `-e vaapi` demands either hardware rung and refuses
the x265 fallback. The H.264 rung keeps the crop gate (ADR 0011) and
bwdif but not the 64-px alignment crop — that padding quirk is VCN's.

Decisions:

- QP 28 on both hardware rungs is a per-rung calibration that happens to
  be unified — explicitly not an equivalence claim; QP numbers do not
  transfer between encoders. The CQP 24 era ends.
- The 2026-11-05 bullet "MKV muxes every codec the rips carry" is
  reversed: video-library audio is lossy-only on every backend. Lossy
  tracks copy; lossless tracks drop when a lossy track survives; an
  all-lossless title transcodes every track to ac3, channels kept. The
  HandBrake paths approximate the rule with a lossy-only copy-mask plus
  the ac3 fallback. `scripts/audit_lossless_audio.py` brings the existing
  library into compliance by audio-only remux. The music library's FLAC
  is by design and untouched.
