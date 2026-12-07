import math
import random
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from rich.console import Console

from agentic_larp import GrammarError
from agentic_larp.events import LineShown
from agentic_larp.packs import (
    as_transcript,
    load_scenario,
    parse_activity,
    pick_scenario,
)
from agentic_larp.questions import Option, Question
from agentic_larp.sim import (
    AgentView,
    LogLine,
    PermissionPrompt,
    RunMode,
    Sim,
    SwarmSettings,
    format_duration,
)
from agentic_larp.widgets import AgentPanel, Wall, render_entry

CURSOR = "\u276f"  # the prompt cursor; written as an escape for RUF001
COMPACTED = "✻ Conversation compacted · ctrl+o for history"


def make_sim(
    *,
    activity: float = 1.0,
    mode: RunMode = RunMode.ENDLESS,
    agents: int = 1,
    length: float = 600.0,
    seed: int = 3,
) -> Sim:
    settings = SwarmSettings(
        agents=agents,
        interns=0,
        activity=activity,
        mode=mode,
        length=length,
        log_length=None,
    )
    return Sim([pick_scenario(None, "prod")], settings, random.Random(seed))


def run(sim: Sim, seconds: float, dt: float = 0.05) -> None:
    for _ in range(round(seconds / dt)):
        sim.tick(dt)


def run_until(
    sim: Sim, condition: Callable[[], bool], limit: float = 120.0, dt: float = 0.05
) -> None:
    elapsed = 0.0
    while not condition():
        assert elapsed < limit, "the condition never held"
        sim.tick(dt)
        elapsed += dt


def is_compacted_note(line: LogLine) -> bool:
    return line.kind == "note" and line.text == COMPACTED.removeprefix("✻ ")


def has_compacted(agent: AgentView) -> bool:
    return any(is_compacted_note(line) for line in agent.log)


def panel_text(sim: Sim, agent: AgentView, width: int = 70, height: int = 14) -> str:
    console = Console(
        width=width, height=height, force_terminal=True, color_system=None
    )
    wall = Wall(sim, console)
    with console.capture() as capture:
        console.print(AgentPanel(wall).render(agent), height=height)
    return capture.get()


# ---- auto-compaction ---------------------------------------------------------


def test_an_agent_starts_with_part_of_its_context_used() -> None:
    for seed in range(20):
        agent = make_sim(seed=seed).agents[0]
        assert 0.0 < agent.context_left < 1.0
        assert not agent.is_compacting


def test_working_fills_an_agents_context() -> None:
    sim = make_sim()
    agent = sim.agents[0]
    before = agent.context_left
    run(sim, 1)
    assert 0.0 <= agent.context_left < before


def test_a_full_context_compacts_and_frees_room() -> None:
    sim = make_sim(activity=20.0)
    agent = sim.agents[0]
    run_until(sim, lambda: has_compacted(agent))
    log = list(agent.log)
    index = next(i for i, line in enumerate(log) if is_compacted_note(line))
    summary = log[index + 1]
    assert summary.kind == "result"
    assert summary.text.startswith("Summary: ")
    assert any(todo.text in summary.text for todo in agent.todos)
    assert agent.context_left >= 0.75
    assert not agent.is_compacting


def test_a_compacting_agent_holds_its_tool_calls_for_a_moment() -> None:
    sim = make_sim(activity=20.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.is_compacting)
    lines, calls = len(agent.log), agent.calls
    run(sim, 1.4)
    assert agent.is_compacting
    assert (len(agent.log), agent.calls) == (lines, calls)
    run_until(sim, lambda: not agent.is_compacting, limit=2.0)
    assert has_compacted(agent)


def test_agents_keep_compacting_over_a_long_run() -> None:
    sim = make_sim(activity=20.0)
    agent = sim.agents[0]
    run(sim, 40)
    assert sum(is_compacted_note(line) for line in agent.log) >= 2


def test_a_finished_agent_never_compacts() -> None:
    sim = make_sim(activity=20.0, mode=RunMode.CONVERGE, length=3.0, agents=3)
    run_until(sim, lambda: sim.is_all_done)
    left = [agent.context_left for agent in sim.agents]
    lines = [len(agent.log) for agent in sim.agents]
    run(sim, 30)
    assert [agent.context_left for agent in sim.agents] == left
    assert [len(agent.log) for agent in sim.agents] == lines
    assert not any(agent.is_compacting for agent in sim.agents)


def test_shipping_cuts_a_compaction_short() -> None:
    sim = make_sim(activity=20.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.is_compacting)
    sim.ship()
    sim.tick(0.05)
    assert not agent.is_compacting
    run_until(sim, lambda: sim.is_all_done, limit=10.0)


def test_seeded_runs_compact_identically() -> None:
    first, second = make_sim(activity=20.0, seed=5), make_sim(activity=20.0, seed=5)
    run(first, 15)
    run(second, 15)
    assert list(first.agents[0].log) == list(second.agents[0].log)
    assert has_compacted(first.agents[0])


def test_a_nearly_full_context_warns_in_the_panel() -> None:
    sim = make_sim(activity=5.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.context_left < 0.2 and not agent.is_compacting)
    percent = math.floor(agent.context_left * 100)
    assert f"Context left until auto-compact: {percent}%" in panel_text(sim, agent)


def test_a_roomy_context_shows_no_warning() -> None:
    sim = make_sim(activity=5.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.context_left >= 0.2 and not agent.is_compacting)
    assert "auto-compact" not in panel_text(sim, agent)


def test_a_compacting_panel_says_so() -> None:
    sim = make_sim(activity=20.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.is_compacting)
    assert "Compacting conversation…" in panel_text(sim, agent)


def test_the_compacted_note_reads_like_claude_code() -> None:
    sim = make_sim(activity=20.0)
    agent = sim.agents[0]
    run_until(sim, lambda: has_compacted(agent))
    text = panel_text(sim, agent)
    assert COMPACTED in text
    assert "⎿  Summary: " in text


# ---- nested subagents --------------------------------------------------------

DONE = re.compile(r"Done \((\d+) tool uses · [\d.]+k tokens · (\d+m )?\d+s\)")
DELEGATE_PACK = """
[pack]
key = "delegator"
task = "build delegator"
keywords = ["delegator"]
app = "stonks"

[areas]
alpha = ["alpha.py", "alpha_test.py"]

[rules]
action = "#delegate#"
quip = ["ok"]
final = ["done"]
"""


def delegated(script: str) -> list[LogLine]:
    return as_transcript(parse_activity(script))


def test_a_task_with_sub_calls_reads_like_a_claude_code_subagent() -> None:
    lines = delegated(
        "tool: Task(intern-03: cache)\nsub: Read(src/a.ts)\nsub: Bash(make test)\n"
        "more: 9"
    )
    assert lines[0] == LogLine("tool", "intern-03: cache", "Task")
    texts = [line.text for line in lines[1:]]
    assert texts[:3] == ["Read(src/a.ts)", "Bash(make test)", "… +9 more tool uses"]
    done = DONE.fullmatch(texts[3])
    assert done is not None
    assert done.group(1) == "11"
    assert len(lines) == 5


def test_a_task_without_more_counts_only_its_sub_calls() -> None:
    lines = delegated("tool: Task(intern-01: auth)\nsub: Read(a.py)\nsub: Read(b.py)")
    done = DONE.fullmatch(lines[-1].text)
    assert done is not None
    assert done.group(1) == "2"


def test_the_same_task_always_reports_the_same_totals() -> None:
    script = "tool: Task(intern-02: db)\nsub: Grep(TODO)\nmore: 4"
    assert delegated(script) == delegated(script)


def test_different_tasks_report_different_token_totals() -> None:
    totals = {
        delegated(f"tool: Task(intern-0{n}: x)\nsub: Read(a.py)\nmore: 5")[-1].text
        for n in range(1, 10)
    }
    assert len(totals) > 1


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("tool: Task(x)\nsub: not a call", "sub: lines look like Name"),
        ("tool: Task(x)\nsub: Read(a.py)\nmore: lots", "more: needs a whole number"),
        ("tool: Task(x)\nsub: Read(a.py)\nmore: 0", "more: needs a whole number"),
    ],
)
def test_malformed_sub_calls_are_grammar_errors(script: str, message: str) -> None:
    with pytest.raises(GrammarError, match=message):
        parse_activity(script)


def delegating_sim(tmp_path: Path, seed: int = 2) -> Sim:
    path = tmp_path / "delegator.toml"
    path.write_text(DELEGATE_PACK, encoding="utf-8")
    settings = SwarmSettings(agents=1, interns=4, mode=RunMode.ENDLESS, length=600.0)
    return Sim([load_scenario(path)], settings, random.Random(seed))


def test_sub_calls_stream_in_one_at_a_time(tmp_path: Path) -> None:
    sim = delegating_sim(tmp_path)
    shown: list[tuple[float, LogLine]] = []
    sim.events.subscribe(LineShown, lambda event: shown.append((sim.now, event.line)))
    run(sim, 20)
    nested = [(when, line) for when, line in shown if line.label == "sub"]
    assert len(nested) >= 4
    first_task = next(i for i, (_, line) in enumerate(shown) if line.label == "Task")
    block = []
    for when, line in shown[first_task + 1 :]:
        if line.kind != "result":
            break
        block.append(when)
    assert len(block) >= 3
    assert block == sorted(block)
    assert len(set(block)) == len(block)


def test_a_delegating_panel_nests_its_subagent(tmp_path: Path) -> None:
    sim = delegating_sim(tmp_path)
    agent = sim.agents[0]
    run_until(sim, lambda: any(DONE.fullmatch(line.text) for line in agent.log))
    text = panel_text(sim, agent, height=30)
    assert "● Task(" in text
    rows = text.splitlines()
    done_row = max(i for i, row in enumerate(rows) if "Done (" in row)
    assert "  ⎿  Done (" in rows[done_row]
    task_row = max(i for i, row in enumerate(rows[:done_row]) if "● Task(" in row)
    nested = rows[task_row + 1 : done_row]
    assert len(nested) >= 2
    assert "  ⎿  " in nested[0]
    assert all("⎿" not in row for row in nested[1:])


def test_the_base_grammar_delegates_to_nested_subagents() -> None:
    settings = SwarmSettings(agents=4, interns=8, mode=RunMode.ENDLESS, length=600.0)
    lines: list[LogLine] = []
    for seed in range(5):
        sim = Sim([pick_scenario(None, "prod")], settings, random.Random(seed))
        run(sim, 120)
        lines += [line for agent in sim.agents for line in agent.log]
    assert any(line.label == "sub" for line in lines)
    assert any(DONE.fullmatch(line.text) for line in lines)
    assert not any(line.text == "delegated" for line in lines)


# ---- hooks, plan mode, MCP ---------------------------------------------------


@pytest.mark.parametrize(
    ("label", "argument", "expected"),
    [
        (
            "mcp__github__create_pull_request",
            'title: "fix auth"',
            '● github - create_pull_request (MCP)(title: "fix auth")',
        ),
        ("mcp__linear__list_issues", "", "● linear - list_issues (MCP)"),
        (
            "mcp__sentry__get_issue_details",
            "issue: APP-42",
            "● sentry - get_issue_details (MCP)(issue: APP-42)",
        ),
    ],
)
def test_mcp_tools_render_like_claude_code(
    label: str, argument: str, expected: str
) -> None:
    line = LogLine("tool", argument, label)
    assert render_entry(line, 80).plain.rstrip() == expected


def test_a_pack_can_call_an_mcp_tool() -> None:
    lines = parse_activity("tool: mcp__github__get_pull_request(pr: 42)")
    assert lines == [LogLine("tool", "pr: 42", "mcp__github__get_pull_request")]


def long_run_logs(seed: int = 4) -> dict[str, list[LogLine]]:
    settings = SwarmSettings(
        agents=6, interns=8, activity=3.0, mode=RunMode.ENDLESS, length=600.0
    )
    sim = Sim([pick_scenario(None, "prod")], settings, random.Random(seed))
    logs: dict[str, list[LogLine]] = {}
    sim.events.subscribe(
        LineShown,
        lambda event: logs.setdefault(event.agent.name, []).append(event.line),
    )
    run(sim, 180)
    return logs


def is_stop_hook(line: LogLine) -> bool:
    return line.kind == "quip" and line.text == "Stop hook feedback:"


def test_a_long_run_shows_hooks_plans_and_mcp_calls() -> None:
    lines = [line for log in long_run_logs().values() for line in log]
    texts = [line.text for line in lines]
    assert any(
        text.startswith("PostToolUse:Edit [")
        and text.endswith("] completed successfully")
        for text in texts
    )
    assert any(is_stop_hook(line) for line in lines)
    assert any(
        line.kind == "quip" and line.text == "User approved Claude's plan:"
        for line in lines
    )
    assert any(line.kind == "tool" and line.label.startswith("mcp__") for line in lines)


def test_stop_hook_feedback_sends_the_agent_back_to_a_failing_test() -> None:
    log = next(log for log in long_run_logs().values() if any(map(is_stop_hook, log)))
    index = next(i for i, line in enumerate(log) if is_stop_hook(line))
    feedback = log[index + 1]
    assert feedback.kind == "result"
    assert feedback.label == "red"
    assert "failed" in feedback.text
    rerun = log[index + 2]
    assert (rerun.kind, rerun.label) == ("tool", "Bash")


@pytest.mark.parametrize(
    ("toolchain", "formatter"),
    [
        ("python", "ruff format"),
        ("rust", "fmt"),
        ("typescript", "npx "),
        ("cpp", "clang-format"),
    ],
)
def test_the_format_hook_runs_the_toolchains_own_formatter(
    tmp_path: Path, toolchain: str, formatter: str
) -> None:
    path = tmp_path / "pack.toml"
    path.write_text(
        f'[pack]\nkey = "p"\ntask = "t"\nextends = "{toolchain}"\n'
        '[areas]\nalpha = ["alpha.x"]\n[rules]\nquip = ["q"]\nfinal = ["f"]\n',
        encoding="utf-8",
    )
    grammar = load_scenario(path).grammar
    bindings = {"file": "a.x", "area": "alpha", "agent": "a", "intern": "i", "n": "1"}
    commands = {
        grammar.expand("format_hook_command", random.Random(seed), bindings)
        for seed in range(40)
    }
    assert all(formatter in command for command in commands)


# ---- permission prompts ------------------------------------------------------


def permission_sim(seed: int = 6, agents: int = 4) -> Sim:
    return make_sim(activity=3.0, agents=agents, seed=seed)


def asking_agent(sim: Sim) -> AgentView:
    run_until(sim, lambda: any(agent.permission for agent in sim.agents))
    return next(agent for agent in sim.agents if agent.permission is not None)


def test_an_agent_asks_permission_before_a_shell_command() -> None:
    sim = permission_sim()
    agent = asking_agent(sim)
    prompt = agent.permission
    assert isinstance(prompt, PermissionPrompt)
    assert prompt.tool == "Bash"
    assert prompt.argument
    assert prompt.options[0] == "Yes"
    assert prompt.options[1].startswith("Yes, and don't ask again for ")
    assert prompt.options[2] == "No, and tell Claude what to do differently (esc)"
    assert prompt.cursor == 0


def test_an_asking_agent_holds_its_tool_calls() -> None:
    sim = permission_sim()
    agent = asking_agent(sim)
    lines, calls = len(agent.log), agent.calls
    sim.tick(0.05)
    assert agent.permission is not None
    assert (len(agent.log), agent.calls) == (lines, calls)


def test_a_prompt_drifts_to_dont_ask_again_and_approves_itself() -> None:
    sim = permission_sim()
    agent = asking_agent(sim)
    prompt = agent.permission
    assert prompt is not None
    cursors = []
    elapsed = 0.0
    while agent.permission is not None:
        assert elapsed < 2.5, "the prompt never resolved"
        cursors.append(agent.permission.cursor)
        sim.tick(0.05)
        elapsed += 0.05
    assert elapsed >= 0.8
    assert cursors[0] == 0
    assert cursors[-1] == 1
    assert cursors == sorted(cursors)
    run_until(
        sim,
        lambda: LogLine("tool", prompt.argument, "Bash") in agent.log,
        limit=5.0,
    )


def test_an_approved_prefix_is_never_asked_again() -> None:
    sim = permission_sim(agents=3)
    asked: dict[str, list[str]] = {agent.name: [] for agent in sim.agents}
    for _ in range(round(240 / 0.05)):
        for agent in sim.agents:
            prompt = agent.permission
            if prompt is not None and (
                not asked[agent.name] or asked[agent.name][-1] != prompt.argument
            ):
                asked[agent.name].append(prompt.argument)
        sim.tick(0.05)
    for arguments in asked.values():
        prefixes = [argument.split()[0] for argument in arguments]
        assert len(prefixes) == len(set(prefixes))
    assert sum(map(len, asked.values())) >= 3


def test_shipping_answers_every_open_prompt() -> None:
    sim = permission_sim()
    asking_agent(sim)
    sim.ship()
    assert all(agent.permission is None for agent in sim.agents)
    run_until(sim, lambda: sim.is_all_done, limit=10.0)


def test_seeded_runs_ask_the_same_questions() -> None:
    first, second = permission_sim(seed=8), permission_sim(seed=8)
    for _ in range(round(30 / 0.05)):
        first.tick(0.05)
        second.tick(0.05)
        assert [agent.permission for agent in first.agents] == [
            agent.permission for agent in second.agents
        ]
    assert [list(agent.log) for agent in first.agents] == [
        list(agent.log) for agent in second.agents
    ]


def test_an_asking_panel_shows_the_prompt() -> None:
    sim = permission_sim()
    agent = asking_agent(sim)
    prompt = agent.permission
    assert prompt is not None
    text = panel_text(sim, agent)
    assert f"Allow Bash({prompt.argument})?" in text
    assert f"{CURSOR} 1. Yes" in text
    assert "2. Yes, and don't ask again for " in text
    assert "Waiting for permission" in text


def test_the_panel_cursor_follows_the_prompt() -> None:
    sim = permission_sim()
    agent = asking_agent(sim)
    run_until(
        sim, lambda: agent.permission is not None and agent.permission.cursor == 1
    )
    text = panel_text(sim, agent)
    assert f"{CURSOR} 2. Yes, and don't ask again" in text
    assert f"{CURSOR} 1." not in text


# ---- status line -------------------------------------------------------------

STATUS_WIDTH, STATUS_HEIGHT = 140, 44


def wall_screen(sim: Sim) -> list[str]:
    console = Console(
        width=STATUS_WIDTH, height=STATUS_HEIGHT, force_terminal=True, color_system=None
    )
    wall = Wall(sim, console)
    with console.capture() as capture:
        console.print(wall.render(), height=STATUS_HEIGHT)
    return capture.get().splitlines()


def status_sim(*, lead_model: str = "maestro", length: float = 20.0) -> Sim:
    settings = SwarmSettings(agents=4, interns=8, lead_model=lead_model, length=length)
    return Sim([pick_scenario(None, "prod")], settings, random.Random(12))


def expected_context(sim: Sim) -> int:
    agents = [agent for agent in sim.agents if not agent.is_done] or list(sim.agents)
    return math.floor(sum(agent.context_left for agent in agents) / len(agents) * 100)


def test_the_status_line_sits_under_the_prompt() -> None:
    sim = status_sim()
    run(sim, 2)
    lines = wall_screen(sim)
    assert len(lines) == STATUS_HEIGHT
    assert CURSOR in lines[-2]
    assert lines[-1].startswith("◆ maestro · ")


def test_the_status_line_agrees_with_the_header() -> None:
    sim = status_sim()
    run(sim, 2)
    lines = wall_screen(sim)
    cost = f"${sim.cost:,.2f}"
    duration = format_duration(sim.run_time)
    assert cost in lines[0]
    assert duration in lines[0]
    assert f" · {cost} · " in lines[-1]
    assert lines[-1].rstrip().endswith(duration)


def test_the_status_line_reports_the_swarms_context() -> None:
    sim = status_sim()
    run(sim, 2)
    assert f" · {expected_context(sim)}% context left · " in wall_screen(sim)[-1]


def test_the_status_line_averages_and_rounds_down_the_context_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sim = status_sim()
    for agent, used in zip(
        sim.agents, (50_000, 100_000, 150_000, 190_000), strict=True
    ):
        monkeypatch.setattr(agent, "context", used)
    # 75% + 50% + 25% + 5% averages to 38.75%, shown as 38%.
    assert " · 38% context left · " in wall_screen(sim)[-1]


def test_the_status_line_names_the_lead_model() -> None:
    sim = status_sim(lead_model="fable")
    assert wall_screen(sim)[-1].startswith("◆ fable · ")


def test_the_status_line_freezes_with_the_swarm() -> None:
    sim = status_sim(length=2.0)
    run_until(sim, lambda: sim.is_all_done)
    before = wall_screen(sim)[-1]
    run(sim, 5)
    assert wall_screen(sim)[-1] == before


# ---- M1 review fixes ---------------------------------------------------------


def compacting_logs(seed: int) -> list[list[LogLine]]:
    sim = make_sim(activity=20.0, agents=4, seed=seed)
    run(sim, 30)
    return [list(agent.log) for agent in sim.agents]


@pytest.mark.parametrize("seed", range(6))
def test_compaction_never_splits_a_tool_call_from_its_output(seed: int) -> None:
    checked = 0
    for log in compacting_logs(seed):
        for index, line in enumerate(log):
            if not is_compacted_note(line):
                continue
            checked += 1
            assert log[index - 1].kind != "tool"
            after = log[index + 2 : index + 3]
            assert all(row.kind in {"tool", "quip", "note", "done"} for row in after)
    assert checked


@pytest.mark.parametrize("height", [3, 4, 5, 6])
def test_a_permission_prompt_fits_a_short_panel(height: int) -> None:
    sim = permission_sim()
    agent = asking_agent(sim)
    prompt = agent.permission
    assert prompt is not None
    text = panel_text(sim, agent, width=70, height=height)
    assert len(text.splitlines()) == height
    assert "Allow Bash(" in text
    first_line = next(iter(agent.log)).text
    if first_line:
        assert first_line not in text


@pytest.mark.parametrize("height", [3, 4])
def test_the_context_warning_fits_a_short_panel(height: int) -> None:
    sim = make_sim(activity=5.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.context_left < 0.2 and not agent.is_compacting)
    text = panel_text(sim, agent, width=70, height=height)
    assert len(text.splitlines()) == height
    assert "auto-compact" in text


def test_a_sim_accepts_a_system_random() -> None:
    settings = SwarmSettings(agents=2, interns=2)
    sim = Sim([pick_scenario(None, "prod")], settings, random.SystemRandom())
    run(sim, 2)
    assert all(agent.log for agent in sim.agents)


def test_without_interns_no_subagent_lines_are_left_behind(tmp_path: Path) -> None:
    path = tmp_path / "delegator.toml"
    path.write_text(DELEGATE_PACK, encoding="utf-8")
    settings = SwarmSettings(agents=2, interns=0, mode=RunMode.ENDLESS, log_length=None)
    sim = Sim([load_scenario(path)], settings, random.Random(4))
    run(sim, 30)
    labels = {line.label for agent in sim.agents for line in agent.log}
    assert not labels & {"Task", "sub", "more", "summary"}


@pytest.mark.parametrize("seed", range(4))
def test_a_finishing_agent_never_cuts_a_subagent_short(
    tmp_path: Path, seed: int
) -> None:
    path = tmp_path / "delegator.toml"
    path.write_text(DELEGATE_PACK, encoding="utf-8")
    settings = SwarmSettings(agents=4, interns=4, length=4.0, log_length=None)
    sim = Sim([load_scenario(path)], settings, random.Random(seed))
    run(sim, 1)
    sim.ship()
    run_until(sim, lambda: sim.is_all_done, limit=20.0)
    for agent in sim.agents:
        log = list(agent.log)
        for index, line in enumerate(log):
            if line.label != "Task":
                continue
            block = []
            for row in log[index + 1 :]:
                if row.kind in {"tool", "quip", "note", "done"}:
                    break
                block.append(row)
            assert block[-1].label == "summary", [row.text for row in block]


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("tool: Bash(make)\nsub: Read(a.py)", "sub: lines belong inside a Task"),
        ("sub: Read(a.py)", "sub: lines belong inside a Task"),
        ("tool: Bash(make)\nmore: 3", "more: lines belong inside a Task"),
        ("tool: Task(x)\nmore: 3", "more: needs a sub: line before it"),
    ],
)
def test_sub_and_more_lines_only_live_inside_a_task(script: str, message: str) -> None:
    with pytest.raises(GrammarError, match=message):
        parse_activity(script)


def test_a_task_rejects_other_lines_once_it_has_sub_calls() -> None:
    with pytest.raises(GrammarError, match="a Task with sub: lines"):
        parse_activity("tool: Task(x)\nsub: Read(a.py)\nnote: delegated")


FRIDAY = Question(
    key="friday",
    prompt="Deploy on a Friday?",
    options=(Option("Yes", "yolo"), Option("No", "coward")),
)


def test_asking_a_prompting_agent_approves_its_prompt_first() -> None:
    sim = permission_sim()
    agent = asking_agent(sim)
    prompt = agent.permission
    assert prompt is not None
    sim.ask(agent, FRIDAY)
    assert agent.permission is None
    sim.answer(0)
    run_until(
        sim, lambda: LogLine("tool", prompt.argument, "Bash") in agent.log, limit=5.0
    )


def test_asking_a_compacting_agent_finishes_the_compaction_first() -> None:
    sim = make_sim(activity=20.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.is_compacting)
    sim.ask(agent, FRIDAY)
    assert not agent.is_compacting
    assert has_compacted(agent)
    assert agent.context_left >= 0.75


def test_a_rushing_agent_shows_no_context_warning() -> None:
    sim = make_sim(activity=5.0)
    agent = sim.agents[0]
    run_until(sim, lambda: agent.context_left < 0.2 and not agent.is_compacting)
    sim.ship()
    assert "auto-compact" not in panel_text(sim, agent)
