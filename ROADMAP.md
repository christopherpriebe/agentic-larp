# Roadmap to 0.2.0

What agentic-larp builds next, agreed on 2026-12-03. Each milestone below is
one reviewed branch. A step names an outcome and how it is checked; the
design inside a step is decided while building it, within the rules at the
bottom. Nothing here is a commitment unless it is under "Decided".

## Direction and decisions

The owner's calls, newest first. Agents read this section before planning:
build what is decided, never reopen what is settled, and put anything that
needs the owner's OK under "Waiting for the owner" instead of building it.
The owner edits this section. Agents change it only to record a call the
owner made in conversation, to move an item to "Decided and built" when it
lands, and to add to "Waiting for the owner".

### Decided, being built

- M6 release prep: docs cover M1–M5, a dated 0.2.0 changelog section, and
  the version bumped to 0.2.0. No tag and no publish (2026-12-03).

### Decided and built

On `dev-v0.2`, one reviewed squash commit per milestone; not yet merged into
`dev`.

- M1, even more convincing agents (d677bb7).
- M2, `--repo` fakes work on a real repo (f203367).
- M3, receipt, `--record` and `--screensaver` (0a7aeb5).
- M4, scaffolders, the example plugin, and the `agi` and `microservices`
  scenarios (6132f5c).
- M5, manager mode, opt-in with `--manager` and `--budget` (47d2971).

### Settled: not planned

- Real model calls, a web UI, and Windows-only features.
- Tagging and publishing 0.2.0: left to the owner.
- The game is opt-in only. A plain `larp` run never becomes a game.

### Waiting for the owner

- Open a pull request from `dev-v0.2` into `dev`.

## M1. Even more convincing

The agents should pass a closer look from someone who uses Claude Code.

1. **Auto-compaction.** Over a long run, an agent's context fills up. Its panel
   shows `Context left until auto-compact: N%` going down, then
   `✻ Compacting conversation…` and a one-line summary, and the agent carries
   on with a fresh context.
2. **Nested subagents.** A lead agent's `Task(...)` call shows an indented
   sub-transcript of a few tool calls that ends
   `Done (12 tool uses · 48.2k tokens · 1m 3s)`, the way Claude Code prints
   a subagent.
3. **Hooks, plan mode and MCP.** The base grammar gains hook output
   (`PostToolUse:Edit hook … ruff format`, Stop hook feedback that sends the
   agent back to a failing test), the occasional plan-mode exit
   (`⏺ User approved Claude's plan`), and MCP tool calls
   (`github - create_pull_request (MCP)`).
4. **Permission prompts, auto-approved.** Now and then an agent asks
   `Allow Bash(rm -rf node_modules)?` with the usual three choices, and the
   prompt resolves to `2. Yes, and don't ask again` after a beat. M5 makes
   these block in manager mode.
5. **A status line.** A Claude Code-style status line under the wall shows the
   model, the context left, the session cost and the elapsed time. It is
   computed from the sim's own totals and stays consistent with the header.

## M2. Your repo, faked

`larp --repo [PATH]` (PATH defaults to the current directory) fakes work on a
real project, so the screen survives a coworker who knows the codebase.
Without the flag nothing changes.

1. **Probe.** The probe reads a git work tree without changing it: tracked file
   paths, languages by extension, the branch name and recent commit subjects.
   Outside a git repo it falls back to walking the directory and skipping the
   usual ignores. Large repos are sampled with a fixed cap, so startup
   stays fast.
2. **Generated pack.** From the probe, larp builds a pack at runtime. Areas come
   from the top-level directories, files are real paths, `extends` is the
   detected toolchain (`python`, `rust`, `typescript`, `cpp`, else `base`),
   and the task comes from the branch name or the last commit. `-s` and
   `--pack` still mix with it.
3. **Real lines in diffs.** Edits show actual lines from the real files as
   context, with plausible fake changes around them, and the ship stage pushes
   the real branch name. A test shows that a run never writes to the repo.

## M3. Shareable

1. **Receipt.** When a run ends, a card is printed to normal scrollback where it
   can be screenshotted: task, agents, tokens, cost, todos, lines "changed",
   wall time and a fake PR number. `--no-receipt` turns it off. Piped output
   gets a plain-text version.
2. **Recorder.** `--record FILE.cast` writes an asciinema v2 cast of the whole
   run, natively, with no vhs, ffmpeg or asciinema needed. A test plays a
   seeded run and validates the cast's header and frames.
3. **Screensaver.** `--screensaver` cycles random scenarios forever: work, auto
   ship, play the app for a while, next. Any key leaves it.

## M4. More content and modding

1. **Scaffolders.** `larp --new-pack NAME` writes a pack TOML that loads, runs
   and passes validation. `larp --new-app NAME` writes a plugin package (a
   `pyproject.toml` with the entry point, an `APP` module and a test) that
   installs and plays. These are flags rather than subcommands so they cannot
   clash with free-text tasks.
2. **Example plugin.** `examples/` holds one plugin package that the gate
   installs and tests, so the extension docs cannot rot.
3. **Two scenarios.** `agi` ("build AGI": `consciousness.py`, `alignment.md`,
   `scaling_law.ipynb`), whose payoff is an eval leaderboard where your model
   scores 104% on everything. `microservices` ("split the monolith"), whose
   payoff is a service graph that grows to 400 services serving one user.

## M5. Manager mode (opt-in)

`--manager` turns the show into a light game. Without it, everything behaves
as before.

1. **Blocking approvals.** M1's permission prompts block until you answer. A
   blocked agent idles with `Waiting for permission…` while its bill keeps
   running.
2. **Budget.** `--budget DOLLARS`: once the burn passes it, agents are laid off
   one by one and their panels grey out with a severance note.
3. **Manager pings.** A sidebar of messages from your manager ("can we get an
   ETA?") that you answer by number. Ignored pings escalate.
4. **Score.** A 10x rating built from approvals, response times, budget and
   shipping, printed on the receipt.

## M6. Release prep

README, `docs/usage.md`, `docs/packs.md` and `docs/extending.md` cover
everything above. The changelog gets a dated 0.2.0 section and the version is
bumped to 0.2.0. Tagging and publishing are left to the maintainer.

## Rules for all milestones

- No network, no API keys, no telemetry. larp never writes outside its own
  output files (`--record`, the scaffolders), and never into a `--repo`.
- Defaults stay as they are. Every new behavior that changes what a plain
  `larp` run looks like (compaction, nested subagents, hooks, permission
  prompts, the status line, the receipt) must keep startup and frame time
  where they are now, and stay reproducible under `--seed`.
- New public names follow the stable-surface rules in `docs/extending.md`.
- Visual changes are checked in a real terminal (`tmux new-session -d -x 160
  -y 48`, then `tmux capture-pane -p`), not only in tests.
- Out of scope: real model calls, a web UI, Windows-only features, and
  re-recording the demo GIF (vhs and ffmpeg are not installed here).

## Known issues

- `apps/_call.py:409` checks keys with `str.isdigit`, so a `²` key in the
  video-call app crashes `int()`. M5 fixed the same bug in manager mode.
- The docs contradict the code in a few places. The list is in
  `.claude/runs/m6-docs-audit.md`; M6 fixes them.
- None of M1–M5 has been checked by eye in a real terminal yet. The runs that
  built them could not use tmux.
- The demo GIF still shows 0.1.

## Ideas

None yet.
