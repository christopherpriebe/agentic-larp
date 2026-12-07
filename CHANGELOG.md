# Changelog

All notable changes to agentic-larp. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0, a minor release may
change the public API; the "Stable surface" section of the README says what
plugins can rely on.

## [Unreleased]

### Added

- Manager mode, `larp --manager`: permission prompts wait for you (keys `1`-`3`)
  while the blocked agent stops working and only its bill runs, your manager
  pings you for an ETA and escalates when ignored (keys `1`-`4`; a digit `1`-`9`
  on an empty message line is never typed), and the receipt shows a `10x
  rating` (at most 7.0 with `--forever`). After "ship it" prompts approve
  themselves and your manager goes quiet; demo mode answers prompts and pings.
  `larp --budget DOLLARS` lays agents off one by one, biggest spender first,
  once the bill passes it. New public names: `Sim.approve`, `Sim.pings`,
  `Sim.answer_ping`, `Sim.score`, `Sim.is_manager`, `Sim.budget`,
  `Sim.waiting_for_permission`, `ManagerPing`, the `AgentLaidOff` event,
  `ManagerWidget` and the `manager` wall region, `AgentView.is_laid_off`, and
  the `manager` and `budget` fields of `SwarmSettings`. `--screensaver`
  refuses both flags.
- Two scenarios and their payoff apps: `agi` ("build AGI") launches
  `leaderboard`, an eval leaderboard where your model scores 104% on everything,
  and `microservices` ("split the monolith") launches `servicemesh`, a monolith
  that splits into 400 services serving 1 user. Play them with `--play`.
- `larp --new-pack NAME` writes a commented starter pack to `./NAME.toml`, and
  `larp --new-app NAME` a plugin package for a payoff app to `./NAME/` (entry
  point, a small screen, a test). Neither overwrites anything. The result of
  `--new-app hello` is checked in as `examples/hello`, and `nox -s examples`
  installs it offline, tests it and checks that `larp --list` shows it.
- A receipt after shipping: a card of tool calls, tokens, cost, todos, lines
  added and removed, compactions, wall time and a fake `PR #` (plain text when
  piped; `--no-receipt` turns it off). `Sim` gained `lines_added`,
  `lines_removed` and `compactions`, and `Session` a `receipt` field.
- `larp --record FILE.cast` records the run as an asciinema v2 cast, for a show
  or `--play`. It never overwrites a file and refuses a path inside `--repo`.
- `larp --screensaver` cycles random shows and their apps until a key is
  pressed (`agentic_larp.stages.run_screensaver`). It refuses a task, `--then`,
  `--app`, `--repo`, `--grid`, `--auto`, `--forever`, `--no-receipt` and
  `--record`, which it would ignore; `-s` and `--pack` choose its scenarios.
- `larp --repo [PATH]` fakes work on a real project: a read-only probe (git or a
  directory walk) feeds a generated pack with real file paths, real lines in
  diffs, a task from the branch or last commit, and a ship stage that pushes
  the real branch (`agentic_larp.repo`).
- A Claude Code-style status line under the prompt: lead model, context left,
  cost and run time.
- Agents sometimes stop to ask permission before a shell command, and the
  prompt approves itself after a beat (`AgentView.permission`, a `PermissionPrompt`).
- Agents show hook output (`PostToolUse:Edit` after edits, Stop hook feedback
  that sends them back to a failing test), plan-mode approvals, and MCP tool
  calls (`mcp__server__tool` renders as `server - tool (MCP)`).
- Agents have a context window that fills as they spend tokens. Near the top
  the panel warns "Context left until auto-compact", then the agent pauses to
  compact its conversation and carries on with a summary. `AgentView` gained
  `context_left` and `is_compacting`, and `LogLine` a `"note"` kind.
- A lead agent's `Task(...)` call now looks like a Claude Code subagent: nested
  tool calls stream in one at a time, then a `Done (N tool uses · tokens ·
  time)` line. Activity scripts gain `sub:` and `more:` tags.

### Changed

- Agent panels read like Claude Code transcripts: `Update(...)` summaries with
  renumbered diffs, `Error: Exit code` failures, collapsed long output,
  `Update Todos` blocks, and blank lines between turns. `as_transcript` in
  `agentic_larp.packs` does the reshaping; `render_entry` gained keyword-only
  `continued` and `failed`.
- New base rules `investigate`, `fix_loop`, `red_green`, `edit_and_commit`,
  `commit`, `push`, `vcs`, and `shell` give agents real workflows; packs can
  override them.

### Fixed

- The opening plan no longer looks frozen: agents are dispatched one by one
  with spinners, and the header clock runs, instead of a still screen for two
  seconds.
- Startup is about 0.1 s faster: the built-in packs are no longer
  smoke-checked on every launch (the test suite checks them instead).

## [0.1.0] - 2026-11-09

The first release. Everything below is new.

### The show

- `larp`: a terminal UI where a swarm of fake lead agents and interns "build"
  your app from a todo plan, then ship it. Runs converge on their own or, with
  the endless mode, creep in scope forever.
- Agents stop mid-run to ask questions; your answers add todos, spawn agents,
  or set the ending.
- A configurable grid of agent panels with a rotating spotlight that brings the least recently shown agent in.
- Eleven payoff apps launch after shipping: deploy, call, hacker, stonks,
  dropship, memecoin, wrapper, nft, thoughtleader, clipfarm and matchmaker.
  Any of them can fail on purpose and end in a shared meltdown.

### Content

- Grammar-driven scenario packs in TOML, with inheritance and toolchain packs
  for C++, Python, Rust and TypeScript.
- Random, varied and phased choice policies for grammar expansion.

### Extending (the 0.1 API)

- Public submodules, each with an explicit `__all__`: `cli`, `sim`, `events`,
  `stages`, `widgets`, `packs`, `policies`, `apps`, `meltdown`, `keys`,
  `questions` and `plugins`. The root exports only `main`, the errors and
  `__version__`.
- One entry-point plugin registry for stages, widgets, policies and apps.
- An event bus on every sim, and pluggable wall widgets.
- Plugins see agents and interns through the read-only `AgentView` and
  `InternView` protocols. `SwarmSettings.log_length` sets how many lines each
  panel log keeps.

### Notes

- `Wall.handle_key("esc")` returns `None`; escape and quit go through
  `ScreenStage.on_escape`/`on_quit`.

### Project

- CI runs the nox gate (lint, type check, tests on Python 3.11 to 3.15,
  coverage) on release pull requests into `main` and before publishing; the
  release workflow publishes to PyPI only after that gate passes.
