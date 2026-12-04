# Align the frame, don't trust the conformance window

ADR 0010 left height padding to the HEVC conformance window: the encoder pads the frame to its alignment and a header field tells players to crop the padding. That bet failed. 29 of 293 library encodes (all ffmpeg `Lavf61.7.103`) show 8 green rows at the bottom. In those files `coded_height == height` — the padding is part of the visible frame, so every player shows it. The newer `Lavf62.3.102` encodes carry a real window and are clean. Which heights burn varies (1080, 804, 452, 436, …), so there is no height rule to code around.

The encode now crops to the hardware alignment itself, before upload: the HEVC rung to `floor(iw/64)*64 : floor(ih/16)*16`, the H.264 rung to `iw : floor(ih/16)*16`. Nothing is left for a player to crop. The cost is at most 15 rows, inside the bars and overscan the sources already carry.

`scripts/fix_green_line.py` repairs the existing library. A scan decides what is broken, never the encoder era. It re-encodes from the lossless rip where one plain file is the source, and otherwise re-encodes the encode minus its green rows — one extra generation of loss, logged loudly. `--all` reuses it for a full re-transcode from lossless.

Rejected: trusting the window and fixing players (we do not control them); padding-aware rules by height (the data shows none); leaving the old files (the line is visible on every player).
