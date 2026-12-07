import io
import random

import pytest
from rich.console import Console

from agentic_larp import main
from agentic_larp.events import LineShown
from agentic_larp.packs import pick_scenario
from agentic_larp.sim import RunMode, Sim, SwarmSettings, format_duration, format_tokens
from agentic_larp.stages import ReceiptStage, Session, run_flow
from support import FakeClock, output


def finished_sim(seed: int = 5) -> Sim:
    settings = SwarmSettings(agents=4, interns=6, activity=4.0, length=6.0)
    sim = Sim([pick_scenario(None, "prod")], settings, random.Random(seed))
    while not sim.is_all_done:
        sim.tick(0.05)
    return sim


def receipt_text(console: Console, sim: Sim, *, receipt: bool = True) -> str:
    session = Session(
        console=console,
        task=sim.task,
        sim=sim,
        rng=random.Random(1),
        receipt=receipt,
    )
    run_flow(session, ("receipt",), {"receipt": ReceiptStage})
    return output(console)


def plain_console() -> Console:
    return Console(
        file=io.StringIO(), width=100, force_terminal=False, color_system=None
    )


# ---- the counters behind it ----------------------------------------------------


def test_the_sim_counts_every_diff_line_it_shows() -> None:
    settings = SwarmSettings(agents=3, interns=0, activity=3.0, mode=RunMode.ENDLESS)
    sim = Sim([pick_scenario(None, "prod")], settings, random.Random(2))
    added, removed = sim.lines_added, sim.lines_removed
    seen = {"+": 0, "-": 0}

    def count(event: LineShown) -> None:
        if event.line.kind == "diff" and event.line.label in seen:
            seen[event.line.label] += 1

    sim.events.subscribe(LineShown, count)
    for _ in range(600):
        sim.tick(0.05)
    assert sim.lines_added - added == seen["+"] > 0
    assert sim.lines_removed - removed == seen["-"] > 0


def test_the_sim_counts_compactions() -> None:
    settings = SwarmSettings(agents=2, interns=0, activity=20.0, mode=RunMode.ENDLESS)
    sim = Sim([pick_scenario(None, "prod")], settings, random.Random(3))
    notes = 0

    def count(event: LineShown) -> None:
        nonlocal notes
        notes += event.line.kind == "note" and "compacted" in event.line.text

    sim.events.subscribe(LineShown, count)
    assert sim.compactions == 0
    for _ in range(800):
        sim.tick(0.05)
    assert sim.compactions == notes > 0


# ---- the card ------------------------------------------------------------------


def test_the_receipt_is_a_card_of_the_runs_totals(console: Console) -> None:
    sim = finished_sim()
    everything = receipt_text(console, sim)
    assert f"✓ shipped {sim.task}" in everything
    assert "╭" in everything
    text = everything[everything.index("╭") :]  # the card alone, not the summary
    assert sim.task in text
    assert f"{sim.total_calls:,}" in text
    assert format_tokens(sim.total_tokens) in text
    assert f"${sim.cost:,.2f}" in text
    assert format_duration(sim.run_time) in text
    assert f"+{sim.lines_added:,}" in text
    assert f"-{sim.lines_removed:,}" in text
    done = sum(agent.todos_done for agent in sim.agents)
    total = sum(len(agent.todos) for agent in sim.agents)
    assert f"{done}/{total}" in text
    assert f"{len(sim.agents)} agents" in text
    assert "PR #" in text


def test_the_receipt_is_plain_text_when_piped() -> None:
    console = plain_console()
    sim = finished_sim()
    text = receipt_text(console, sim)
    assert f"✓ shipped {sim.task}" in text
    assert f"${sim.cost:,.2f}" in text
    assert "PR #" in text
    assert not set("╭╮╰╯│─") & set(text)


def test_the_same_seed_prints_the_same_receipt() -> None:
    first, second = plain_console(), plain_console()
    assert receipt_text(first, finished_sim(7)) == receipt_text(second, finished_sim(7))


def pr_line(text: str) -> str:
    return next(line for line in text.splitlines() if "PR #" in line)


def test_the_pr_number_does_not_depend_on_how_long_the_run_took() -> None:
    sim = finished_sim(7)
    lines = []
    for extra_draws in (0, 1, 50):
        console = plain_console()
        rng = random.Random(1)
        session = Session(console=console, task=sim.task, sim=sim, rng=rng)
        for _ in range(extra_draws):
            rng.random()  # frames drawing from the shared random source
        run_flow(session, ("receipt",), {"receipt": ReceiptStage})
        lines.append(pr_line(output(console)))
    assert len(set(lines)) == 1


def test_one_agent_is_not_agents() -> None:
    settings = SwarmSettings(agents=1, interns=0, activity=4.0, length=4.0)
    sim = Sim([pick_scenario(None, "prod")], settings, random.Random(1))
    while not sim.is_all_done:
        sim.tick(0.05)
    text = receipt_text(plain_console(), sim)
    assert "1 agent " in text or "1 agent\n" in text
    assert "1 agents" not in text


def test_turning_the_receipt_off_keeps_the_one_line_summary(console: Console) -> None:
    sim = finished_sim()
    text = receipt_text(console, sim, receipt=False)
    assert f"✓ shipped {sim.task}" in text
    assert "PR #" not in text
    assert "╭" not in text
    assert len(text.strip().splitlines()) == 1


def test_the_cli_prints_the_receipt(
    capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    args = ["uber for cats", "--app", "none", "--seed", "1", "--speed", "4", "-i", "0"]
    assert main(args) == 0
    text = capsys.readouterr().out
    assert "✓ shipped uber for cats" in text
    assert "PR #" in text
    assert clock.now > 1.0


def test_no_receipt_turns_the_card_off(
    capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    args = ["uber for cats", "--app", "none", "--seed", "1", "--no-receipt", "-i", "0"]
    assert main(args) == 0
    text = capsys.readouterr().out
    assert "✓ shipped uber for cats" in text
    assert "PR #" not in text
    assert clock.now > 1.0
