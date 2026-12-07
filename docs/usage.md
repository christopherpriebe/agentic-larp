# Running the show

How a run behaves in detail: the keys, the plan, timing, the payoff apps,
failing on purpose and the grid. Back to the [README](../README.md).

## Keys

| You do | It does |
| --- | --- |
| type `ship it` ⏎ | every agent wraps up and reports done |
| type `ship it` again (or ⏎) | `git push --force`, then the payoff app launches |
| type anything else ⏎ | the orchestrator "routes" it; the agents are on it |
| type `spawn` ⏎ | one more agent joins (only while the agents are still running) |
| esc | dismiss the agents |

While an agent is asking a question (see [Questions](packs.md#questions)), the keys
are the question's: `1` to `4` answer, `↑`/`↓` and ⏎ pick, and esc takes the
recommendation, like everyone does. Typing, `ship it` and quitting wait until
it is answered.

With `--manager`, `1` to `3` answer the oldest open permission prompt (Yes,
Yes and don't ask again, No) and, when no prompt takes the key, `1` to `4`
answer the manager's ping with that number (there are at most four). On an
empty message line a digit `1` to `9` is never typed: it answers something or
does nothing. Digits typed after text in the prompt line, or while a question
is open, go there instead.

The prompt at the bottom is you messaging the orchestrator, the lead agent
named in the header. The clock in the header always runs in real time, and it
stops once every agent is done. Under the prompt, a status line shows the lead
model, how much context the swarm has left, the cost and the run time.

## Options and timing

Other options: `-n` sets the number of lead agents (default: whatever fits),
`-i` the number of interns (0 hides them), and `--speed` how fast the agents
work (the clock, `--auto`, and every other timing are real seconds). Want
different names on the panels? `--lead-model` and `--intern-model` set them,
for example `--lead-model fable --intern-model sonnet`.

Each run opens with a plan: a `TodoWrite` screen listing every agent's todo
list (3 to 6 items each), which any key skips (the key still goes to the
prompt, so you can start typing `ship it` right away) and which moves on by
itself after two seconds. Todos are timed work: each agent has a deadline of
about `--length` seconds (0.8 to 1.2 times it, per agent) split across its
todos, and it works through them at the pace of `--speed` and your typing, so
they finish staggered, between half and one and a half times `--length`, and
the prompt goes straight to "ship it?". Type `ship it` early to rush them
instead. With `--forever` they never converge: each time an agent finishes its
list the orchestrator reports some scope creep and it gets 1 to 3 more todos
of the original size. Each panel title shows its progress as `done/total`.

## Manager mode and budgets

`--manager` makes you the manager of the swarm:

- **Permission prompts block.** Agents still stop before some shell commands,
  but the prompt waits for you. A blocked agent stops working, so its todos
  stand still and it cannot finish; only its tokens (and the bill) keep
  growing, and its panel says "Waiting for permission…". Once you type "ship
  it", prompts stop blocking and approve themselves. Yes runs the command; "don't ask again" also stops that agent
  asking for the command's first word; No skips the command, the agent notes
  the rejection and carries on. Prompts also open more often than usual. In
  demo mode (`--auto`, or piped output) prompts are answered with Yes, and
  pings answered, after a short beat.
- **Your manager pings you.** The first ping comes within a few seconds and
  more follow ("can we get an ETA?"), shown numbered in a `manager` strip above
  the footer. An ignored ping escalates every 15 seconds, up to four levels,
  each angrier. At most four wait at once (answer with `1` to `4`). Your
  manager goes quiet once you ship.
- **The receipt rates you.** A `10x rating` from 0 to 10: half of it for how
  quickly you answered prompts and pings (ignoring them scores zero), a fifth for
  staying under budget, and three tenths for shipping, meaning the swarm
  converged rather than being rushed. Prompts closed for you (by "ship it", a
  question or a layoff) count as ignored. With `--forever` there is no
  converged ship, so the rating tops out at 7.0.

`--budget DOLLARS` works with or without `--manager`. Once the imaginary bill
passes it, one running agent is laid off every five seconds, the one with the
most tokens first, and the last running agent is never laid off. A laid-off agent
stops completely, logs a severance note and greys out; its unfinished todos are
dropped, so the swarm still converges. With `--manager`, being over budget costs
points and so does each layoff. `--screensaver` refuses both flags.

When stdin is not a terminal (piped, in CI), `larp` ships itself after six
seconds of work (`--auto` counts work time after the plan, not the plan itself).

## Receipt, recording and the screensaver

After the app, `larp` prints a one-line `✓ shipped` summary and then a receipt
card: the task, agents, tool calls, tokens, cost, todos done, lines added and
removed, auto-compactions, the wall time and a fake `PR #`. Only the PR number
is fixed by `--seed`; the totals depend on real frame timing. The card is a rounded box on a
terminal and plain lines when output is piped; `--no-receipt` keeps only the
one-line summary.

`--record FILE.cast` records everything `larp` writes to the console, during a
show or `--play`, as an asciinema v2 cast. The file is created once the
arguments check out and before anything is drawn. It is never overwritten, and
it can't be inside the `--repo` folder; either is an error (exit code 2), as is
a path that can't be written. If a write fails midway, the show goes on and
`larp` warns at the end. What you see is unchanged. Output of `--then` is not
captured. Play it back with `asciinema play FILE.cast`.

`--screensaver` plays a random scenario's show, auto-ships, runs its app for
about 20 seconds and starts over with another scenario, forever. Any printable
key, arrow, enter or esc leaves (ctrl-c quits as usual). It needs a terminal and
refuses flags it would ignore (a task, `--then`, `--app`, `--repo`, `--grid`,
`--auto`, `--forever`, `--manager`, `--budget`, `--no-receipt`, `--record`) with exit code 2. `-s`
(repeatable) limits the pool to those packs, and `--pack` files join it. `-n`,
`-i`, `--lead-model`, `--intern-model`, `--flag`, `--policy`, `--speed`,
`--length` and `--seed` apply. From Python it is
`agentic_larp.stages.run_screensaver`, with `scenarios=` for your own pool.

## The hacker app

The hacker app plays four stages by itself (SCANNING, DUMPING MEMORY, CRACKING
PASSWORD, TRACING) and ends on a flashing ACCESS GRANTED after roughly 25
seconds. Every keypress pushes it forward, so mashing keys finishes sooner. Tab
flashes ACCESS GRANTED at any time and esc logs off. When failing, the hack
never promises access: tab flashes ACCESS DENIED and the footer says
`tab: access denied`.

## Failing on purpose

Apps never break on their own. `--flag ending=meltdown` forces the meltdown;
`--flag ending=success` (or no flag) keeps the normal ending, and any other
value is an error. `--flag KEY=VALUE` is repeatable and sets free-form session
flags for plugins; if you repeat a key, the last value wins. The meltdown works with `--play` and after a normal show, and
`--then` is unaffected. The app plays normally, breaks by itself a few seconds
in (she says something cursed, regions go red, the chart crashes, the hack gets
traced), and then everything melts down: the frozen frame's characters
glitch-decay into red noise, an error cascade scrolls, a fake death screen
appears (a `137` exit, a kernel panic, or a blue screen), and a "jk" reveal
follows. Esc during the meltdown skips ahead; esc before the app breaks just exits
cleanly with the app's normal goodbye. `--auto` does not cut a failing app
short, and a failing call picks up by itself after two seconds of ringing.

## Grid and spotlight

`--grid COLSxROWS` shows exactly that many feeds (`--grid 3x2` is six). With no
`-n`, that many agents run. With more agents than cells (`larp --grid 3x2 -n 20`),
a spotlight rotates through them: a feed stays on screen for at least two
seconds, then the agent that has waited longest takes its place (ties go to the
busiest). Swaps are staggered one cell at a time. The header still counts every
agent.
