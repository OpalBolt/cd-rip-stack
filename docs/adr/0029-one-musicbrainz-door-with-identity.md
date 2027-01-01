# One MusicBrainz door, identified

MusicBrainz throttles anonymous clients, and skive hit that throttle on a
503-day (2026-12-08): cyanrip aborted a rip at disc identification and
file-music filed an album unproven. Until then every HTTP call to
musicbrainz.org built its own client — some anonymous, some identified —
with its own retry policy. Citizenship on a shared service starts with one
thing: every request says who it is from, and every request belongs to one
door.

**Decision:** all skive traffic to MusicBrainz goes through one identified
door (`skive/musicbrainz.py`). The door's external contract has three
parts:

- **Identify.** Every request sends `User-Agent: skive/<version>
(<contact>)`, contact being `MB_CONTACT_EMAIL` or, unset, the repo URL.
  MusicBrainz asks for a reachable contact so they can reach you before
  banning the address; the repo URL is a valid stand-in, a personal email
  is better.
- **Pace.** A load-shaped failure (5xx, network error) retries after 5, 15,
  then 30 seconds — four attempts total. One warn line per retry so the run
  log shows the pacing. A 4xx fails fast: the query's fault, retrying
  cannot fix it.
- **Retry.** Exhaustion resolves to `None` — the caller keeps its
  no-lookup outcome. It never reports a MusicBrainz miss (a cyanrip DiscID
  failure, per CONTEXT.md — a different thing), and never turns a rate
  limit into a data error.

**Single-shot exceptions.** Two doors stay outside the pacing, on purpose:

- the online probe (`rip_music.require_online`) — its semantics are "any
  HTTP answer means online"; retrying a probe answers a different question;
- the Cover Art Archive fetch — one-shot; a failed fetch keeps the existing
  no-art note. The CAA is a separate service; it borrows the door's
  User-Agent only.

**Rejected:** per-caller clients with per-caller policies (that is the
problem, not a solution); retrying the probe (changes its meaning);
reporting exhaustion as a MusicBrainz miss (confuses a service outage with
a disc the server cannot identify). cyanrip's own internal MusicBrainz
query is outside the door — it is a C process's HTTP, not skive's — so when
it aborts on a 5xx at disc identification, skive re-runs the cyanrip
invocation with the door's pacing (`ATTEMPTS`/`GAPS`, shared).
