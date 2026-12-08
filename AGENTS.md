# AGENTS.md

## Project overview

Python 3.13 CLI `skive` (rich/Textual console) plus operator scripts: a
hand-driven two-box pipeline that rips CDs/DVDs/Blu-rays to NFS staging and
transcodes into Jellyfin/beets libraries. uv + mise tooling, editable install.

## Commands

- Test: `.venv/bin/python -m pytest -q` — full suite, ~65 s, green before done
- Lint: `ruff check . && ruff format --check .` — both must pass clean
- Install (dev machine): `mise run install`
- User update: `mise run update` — the skive user rides `main`; never break it

## Artifacts

- Specs, tickets, planning maps: `.scratch/` (local, untracked)
- `.scratch/INDEX.md` lists every effort with a status (open, done, dropped). Add a
  line when you start one; when its PR merges, mark it done, move the folder to
  `.scratch/done/`, and delete its `orch/` working files
- PR texts: `.scratch/prs/<branch-with-dashes>.md`, title on the first line

## Boundaries

`main` takes no direct pushes: changes reach it only through a merged PR.

### ✅ Always

- Land every change through a PR: branch, verify (tests + lint), write the PR
  text to `.scratch/prs/`, then open the PR through a permint grant:
  `GH_TOKEN="$(permint token)" gh pr create` with the drafted text. The
  operator approves each grant and owns the merge.
- `feat`/`fix` PRs add a line under `## Unreleased` in `CHANGELOG.md` — the
  approver checks the entry exists before merging
- Conventional-commit subjects, scopes matching the history

### ⚠️ Ask first

- New runtime dependencies; toolchain changes (mise.toml, pyproject, uv.lock)

### 🚫 Never

- Touch the remote without a permint grant — `GH_TOKEN="$(permint token)" gh …`
  is the only door; a failed Fetch is one loud line to the operator, never a
  retry loop or a workaround. The operator approves each grant and owns the
  merge
- Commit `.env` or secrets
- Commit to `main` or force-push any branch

## Docs discipline

- New domain terms crystallise into `CONTEXT.md` (glossary only, no process);
  consequential trade-offs become ADRs in `docs/adr/`, following the existing
  numbering and style

## Code style

Self-documenting code, KISS above all. Ruff is the source of truth. Comments
only explain a non-obvious why, a workaround, or a hidden risk — never restate
what the code does.

Workflow: concurrent · tracker: github · main protected · details: .scratch/projectinfo.md
