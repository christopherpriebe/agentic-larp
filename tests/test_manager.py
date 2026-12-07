import io
import math
import random
from collections.abc import Callable

import pytest
from rich.console import Console

from agentic_larp import InvalidValueError, LarpError, main
from agentic_larp.events import AgentLaidOff
from agentic_larp.packs import SCENARIOS, pick_scenario
from agentic_larp.sim import AgentView, ManagerPing, RunMode, Sim, SwarmSettings
from agentic_larp.stages import ReceiptStage, Session, WorkStage, run_flow
from agentic_larp.widgets import Wall
from support import FakeClock, ScriptedKeys, output

DT = 0.05


def manager_sim(
    *,
    manager: bool = True,
    budget: float | None = None,
    seed: int = 4,
    mode: RunMode = RunMode.ENDLESS,
    activity: float = 3.0,
) -> Sim:
    settings = SwarmSettings(
        agents=4,
        interns=0,
        activity=activity,
        mode=mode,
        manager=manager,
        budget=budget,
    )
    return Sim([pick_scenario(None, "prod")], settings, random.Random(seed))


def run(sim: Sim, seconds: float) -> None:
    for _ in range(round(seconds / DT)):
        sim.tick(DT)


def run_until(sim: Sim, done: Callable[[], bool], limit: float = 300.0) -> None:
    for _ in range(round(limit / DT)):
        if done():
            return
        sim.tick(DT)
    pytest.fail(f"condition not met within {limit} simulated seconds")


def prompted(sim: Sim) -> AgentView:
    run_until(sim, lambda: any(agent.permission for agent in sim.agents))
    return next(agent for agent in sim.agents if agent.permission)


def screen(sim: Sim) -> str:
    console = Console(width=140, height=44, force_terminal=True, color_system=None)
    wall = Wall(sim, console)
    with console.capture() as capture:
        console.print(wall.render(), height=console.height)
    return capture.get()


# ---- settings ------------------------------------------------------------------


@pytest.mark.parametrize("budget", [0.0, -5.0, math.nan, math.inf])
def test_a_budget_must_be_a_positive_amount(budget: float) -> None:
    with pytest.raises(InvalidValueError, match="budget"):
        SwarmSettings(budget=budget)


def test_manager_mode_is_off_by_default() -> None:
    settings = SwarmSettings()
    assert settings.manager is False
    assert settings.budget is None


# ---- blocking approvals ----------------------------------------------------------


def test_without_manager_mode_prompts_approve_themselves() -> None:
    sim = manager_sim(manager=False)
    agent = prompted(sim)
    run(sim, 5.0)
    assert agent.permission is None


def test_in_manager_mode_a_prompt_waits_for_you_while_the_bill_runs() -> None:
    sim = manager_sim()
    agent = prompted(sim)
    prompt = agent.permission
    tokens, calls, lines = agent.tokens, agent.calls, len(list(agent.log))
    run(sim, 30.0)
    assert agent.permission == prompt
    assert agent.tokens > tokens
    assert agent.calls == calls
    assert len(list(agent.log)) == lines


def test_yes_runs_the_command() -> None:
    sim = manager_sim()
    agent = prompted(sim)
    prompt = agent.permission
    assert prompt is not None
    sim.approve(agent, 0)
    assert agent.permission is None
    run(sim, 3.0)
    assert any(
        line.kind == "tool" and line.text == prompt.argument for line in agent.log
    )


def test_dont_ask_again_remembers_the_command() -> None:
    sim = manager_sim()
    agent = prompted(sim)
    prompt = agent.permission
    assert prompt is not None
    first_word = prompt.argument.split()[0]
    sim.approve(agent, 1)
    asked_again: list[str] = []
    for _ in range(round(120 / DT)):
        sim.tick(DT)
        for other in sim.agents:
            if other.permission is not None:
                if other is agent:
                    asked_again.append(other.permission.argument.split()[0])
                sim.approve(other, 0)
    assert first_word not in asked_again


def test_no_skips_the_command_and_the_agent_carries_on() -> None:
    sim = manager_sim()
    agent = prompted(sim)
    prompt = agent.permission
    assert prompt is not None
    before = len(list(agent.log))
    sim.approve(agent, 2)
    assert agent.permission is None
    run(sim, 10.0)
    after = list(agent.log)[before:]
    assert any("rejected" in line.text.lower() for line in after)
    assert not any(
        line.kind == "tool" and line.text == prompt.argument for line in after
    )
    assert len(after) > 2


def test_approve_needs_an_open_prompt_and_a_real_choice() -> None:
    sim = manager_sim()
    with pytest.raises(LarpError, match="no open permission prompt"):
        sim.approve(sim.agents[0], 0)
    agent = prompted(sim)
    with pytest.raises(LarpError, match="choice"):
        sim.approve(agent, 3)


def test_the_panel_says_the_agent_waits_for_permission() -> None:
    sim = manager_sim()
    prompted(sim)
    run(sim, 10.0)
    assert "Waiting for permission" in screen(sim)


# ---- the work stage ----------------------------------------------------------------


def start_work(
    clock: FakeClock, sim: Sim, *, auto: float | None = None
) -> tuple[Console, WorkStage]:
    console = Console(
        file=io.StringIO(),
        width=140,
        height=44,
        force_terminal=True,
        color_system=None,
    )
    session = Session(
        console=console,
        task=sim.task,
        sim=sim,
        rng=random.Random(3),
        keys=ScriptedKeys(clock),
        auto=auto,
    )
    work = WorkStage()
    work.begin(session)
    return console, work


def advance_until(work: WorkStage, done: Callable[[], bool], limit: float) -> None:
    for _ in range(round(limit / DT)):
        if done() or work.is_done:
            return
        work.tick(DT)
    pytest.fail(f"condition not met within {limit} simulated seconds")


def test_a_number_key_answers_the_oldest_prompt(clock: FakeClock) -> None:
    sim = manager_sim()
    _, work = start_work(clock, sim)
    opened: dict[str, float] = {}

    def oldest_is_not_first_in_line() -> bool:
        waiting = [agent for agent in sim.agents if agent.permission]
        for agent in waiting:
            opened.setdefault(agent.name, sim.now)
        for name in [name for name in opened if name not in {a.name for a in waiting}]:
            del opened[name]
        if len(waiting) < 2 or sim.open_question is not None:
            return False
        oldest = min(waiting, key=lambda agent: opened[agent.name])
        if oldest is waiting[0]:
            sim.approve(oldest, 0)  # shuffle the queue until spawn order misleads
            return False
        return True

    advance_until(work, oldest_is_not_first_in_line, 300.0)
    waiting = [agent for agent in sim.agents if agent.permission]
    oldest = min(waiting, key=lambda agent: opened[agent.name])
    work.on_key("1")
    assert oldest.permission is None
    assert all(agent.permission for agent in waiting if agent is not oldest)


def test_demo_mode_answers_prompts_by_itself(clock: FakeClock) -> None:
    sim = manager_sim()
    _, work = start_work(clock, sim, auto=120.0)  # long before the demo ships
    advance_until(work, lambda: any(a.permission for a in sim.agents), 300.0)
    agent = next(agent for agent in sim.agents if agent.permission)
    prompt = agent.permission
    assert prompt is not None
    advance_until(work, lambda: agent.permission is None, 3.0)
    assert agent.permission is None
    assert not work.is_done
    for _ in range(round(3.0 / DT)):
        work.tick(DT)
    assert any(
        line.kind == "tool" and line.text == prompt.argument for line in agent.log
    )


def test_demo_mode_answers_pings_by_itself(clock: FakeClock) -> None:
    sim = manager_sim()
    _, work = start_work(clock, sim, auto=120.0)
    advance_until(work, lambda: bool(sim.pings), 60.0)
    first = sim.pings[0].asked_at
    advance_until(work, lambda: all(p.asked_at != first for p in sim.pings), 5.0)
    assert all(ping.asked_at != first for ping in sim.pings)
    assert not work.is_done


def test_digits_never_land_in_an_empty_message_line(clock: FakeClock) -> None:
    sim = manager_sim()
    _, work = start_work(clock, sim)
    for key in "17":
        work.on_key(key)
    assert work.wall.buffer == ""


def test_digits_after_text_are_typed_and_answer_nothing(clock: FakeClock) -> None:
    sim = manager_sim()
    _, work = start_work(clock, sim)
    advance_until(
        work,
        lambda: sim.open_question is None and any(a.permission for a in sim.agents),
        300.0,
    )
    waiting = [agent for agent in sim.agents if agent.permission]
    for key in "hi1":
        work.on_key(key)
    assert work.wall.buffer == "hi1"
    assert all(agent.permission for agent in waiting)


@pytest.mark.parametrize("key", ["²", "٣", "①"])
def test_a_digit_like_key_is_typed_not_a_crash(clock: FakeClock, key: str) -> None:
    sim = manager_sim()
    _, work = start_work(clock, sim)
    advance_until(
        work,
        lambda: sim.open_question is None and any(a.permission for a in sim.agents),
        300.0,
    )
    waiting = [agent for agent in sim.agents if agent.permission]
    work.on_key(key)
    assert work.wall.buffer == key
    assert all(agent.permission for agent in waiting)


def test_a_blocked_agent_makes_no_progress() -> None:
    sim = manager_sim(mode=RunMode.CONVERGE)
    agent = prompted(sim)
    prompt = agent.permission
    done = agent.todos_done
    run(sim, 120.0)
    assert agent.permission == prompt
    assert agent.todos_done == done
    assert not agent.is_done


def test_after_ship_it_nothing_waits_for_permission() -> None:
    sim = manager_sim(mode=RunMode.CONVERGE)
    prompted(sim)
    sim.ship()
    run_until(sim, lambda: sim.is_all_done, limit=120.0)
    assert all(agent.permission is None for agent in sim.agents)


@pytest.mark.parametrize("closer", ["ship", "ask"])
def test_a_prompt_closed_for_you_earns_no_credit(closer: str) -> None:
    question = SCENARIOS["prod"].questions[0]

    def close(sim: Sim, agent: AgentView) -> None:
        if closer == "ship":
            sim.ship()
        else:
            sim.ask(agent, question)

    ignored = manager_sim()
    close(ignored, prompted(ignored))
    answered = manager_sim()
    agent = prompted(answered)
    answered.approve(agent, 0)
    close(answered, agent)
    assert ignored.score < answered.score


# ---- budget ------------------------------------------------------------------------


def test_over_budget_agents_are_laid_off_one_by_one() -> None:
    sim = manager_sim(budget=1.0)
    laid_off: list[tuple[str, float, float]] = []

    def record(event: AgentLaidOff) -> None:
        running = [a for a in sim.agents if not a.is_laid_off and a is not event.agent]
        most = max((a.tokens for a in running), default=0.0)
        laid_off.append((event.agent.name, event.agent.tokens, most))

    sim.events.subscribe(AgentLaidOff, record)
    run(sim, 120.0)
    assert sim.cost > 1.0
    assert len(laid_off) == 3
    assert len({name for name, _, _ in laid_off}) == 3
    for _, tokens, most_of_the_rest in laid_off:
        assert tokens >= most_of_the_rest
    survivors = [agent for agent in sim.agents if not agent.is_laid_off]
    assert len(survivors) == 1


def test_a_laid_off_agent_stops_and_gets_a_severance_note() -> None:
    sim = manager_sim(budget=1.0)
    run_until(sim, lambda: any(agent.is_laid_off for agent in sim.agents))
    agent = next(agent for agent in sim.agents if agent.is_laid_off)
    assert agent.permission is None
    assert "severance" in list(agent.log)[-1].text.lower()
    tokens, lines = agent.tokens, len(list(agent.log))
    run(sim, 20.0)
    assert (agent.tokens, len(list(agent.log))) == (tokens, lines)
    assert "laid off" in screen(sim).lower()


def test_under_budget_nobody_is_laid_off() -> None:
    sim = manager_sim(budget=1_000_000.0)
    run(sim, 60.0)
    assert not any(agent.is_laid_off for agent in sim.agents)


def test_a_budget_works_without_manager_mode() -> None:
    sim = manager_sim(manager=False, budget=1.0)
    run(sim, 120.0)
    assert any(agent.is_laid_off for agent in sim.agents)


def test_a_run_with_layoffs_still_converges() -> None:
    sim = manager_sim(budget=1.0, mode=RunMode.CONVERGE, manager=False)
    run_until(sim, lambda: sim.is_converged, limit=600.0)
    assert any(agent.is_laid_off for agent in sim.agents)


# ---- manager pings -------------------------------------------------------------------


def test_your_manager_pings_you_only_in_manager_mode() -> None:
    quiet = manager_sim(manager=False)
    run(quiet, 60.0)
    assert quiet.pings == ()
    sim = manager_sim()
    run_until(sim, lambda: bool(sim.pings), limit=60.0)
    ping = sim.pings[0]
    assert isinstance(ping, ManagerPing)
    assert ping.text
    assert ping.level == 0


def test_an_ignored_ping_escalates() -> None:
    sim = manager_sim()
    run_until(sim, lambda: bool(sim.pings), limit=60.0)
    first = sim.pings[0]
    run_until(
        sim,
        lambda: any(
            ping.asked_at == first.asked_at and ping.level > 0 for ping in sim.pings
        ),
        limit=60.0,
    )
    escalated = next(ping for ping in sim.pings if ping.asked_at == first.asked_at)
    assert escalated.text != first.text


def test_answering_a_ping_clears_it() -> None:
    sim = manager_sim()
    run_until(sim, lambda: bool(sim.pings), limit=60.0)
    first = sim.pings[0]
    sim.answer_ping(0)
    assert all(ping.asked_at != first.asked_at for ping in sim.pings)
    with pytest.raises(LarpError, match="ping"):
        sim.answer_ping(len(sim.pings))


def test_pings_show_on_the_wall_numbered() -> None:
    sim = manager_sim()
    run_until(sim, lambda: bool(sim.pings), limit=60.0)
    text = screen(sim)
    assert sim.pings[0].text in text
    assert "1." in text
    assert "manager" in text.lower()


def test_a_number_key_answers_a_ping_when_no_prompt_waits(clock: FakeClock) -> None:
    sim = manager_sim()
    _, work = start_work(clock, sim)

    def ping_without_prompt() -> bool:
        for agent in sim.agents:
            if agent.permission is not None:
                sim.approve(agent, 1)
        return bool(sim.pings)

    advance_until(work, ping_without_prompt, 120.0)
    count = len(sim.pings)
    work.on_key("1")
    assert len(sim.pings) == count - 1


def test_answering_a_ping_at_the_cap_does_not_summon_another_at_once() -> None:
    sim = manager_sim()
    run_until(sim, lambda: len(sim.pings) == 4, limit=300.0)
    run(sim, 30.0)
    assert len(sim.pings) == 4
    sim.answer_ping(0)
    run(sim, 5.0)
    assert len(sim.pings) == 3


def test_your_manager_goes_quiet_once_you_ship() -> None:
    sim = manager_sim()
    run_until(sim, lambda: bool(sim.pings), limit=60.0)
    sim.ship()
    pings = sim.pings
    run(sim, 60.0)
    assert sim.pings == pings


# ---- the score ------------------------------------------------------------------------


def play_until_converged(sim: Sim, *, respond_after: float) -> None:
    waited: dict[str, float] = {}
    for _ in range(round(900 / DT)):
        if sim.is_converged:
            return
        sim.tick(DT)
        for agent in sim.agents:
            if agent.permission is None:
                waited.pop(agent.name, None)
                continue
            waited[agent.name] = waited.get(agent.name, 0.0) + DT
            if waited[agent.name] >= respond_after:
                sim.approve(agent, 1)
        if sim.pings and sim.now - sim.pings[0].asked_at >= respond_after:
            sim.answer_ping(0)
    pytest.fail("the swarm never converged")


def test_a_quick_manager_scores_higher_than_a_slow_one() -> None:
    quick = manager_sim(mode=RunMode.CONVERGE, activity=4.0)
    slow = manager_sim(mode=RunMode.CONVERGE, activity=4.0)
    play_until_converged(quick, respond_after=0.5)
    play_until_converged(slow, respond_after=20.0)
    assert 0.0 <= slow.score < quick.score <= 10.0


def test_blowing_the_budget_costs_you_score() -> None:
    thrifty = manager_sim(mode=RunMode.CONVERGE, activity=4.0, budget=1_000_000.0)
    broke = manager_sim(mode=RunMode.CONVERGE, activity=4.0, budget=1.0)
    play_until_converged(thrifty, respond_after=0.5)
    play_until_converged(broke, respond_after=0.5)
    assert broke.score < thrifty.score


def receipt(sim: Sim) -> str:
    console = Console(file=io.StringIO(), width=100, color_system=None)
    session = Session(console=console, task=sim.task, sim=sim, rng=random.Random(1))
    run_flow(session, ("receipt",), {"receipt": ReceiptStage})
    return output(console)


def test_the_receipt_rates_a_manager() -> None:
    sim = manager_sim(mode=RunMode.CONVERGE, activity=4.0)
    play_until_converged(sim, respond_after=1.0)
    text = receipt(sim)
    assert "10x rating" in text
    assert f"{sim.score:.1f}x" in text


def test_the_receipt_rates_nobody_outside_manager_mode() -> None:
    sim = manager_sim(manager=False, mode=RunMode.CONVERGE, activity=4.0)
    run_until(sim, lambda: sim.is_converged, limit=600.0)
    assert "10x rating" not in receipt(sim)


# ---- the command line -------------------------------------------------------------------


def test_the_manager_flag_plays_a_whole_run(
    capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    args = ["--manager", "--budget", "50", "--auto", "1", "--speed", "4"]
    assert main([*args, "--app", "none", "--seed", "2", "-i", "0"]) == 0
    text = capsys.readouterr().out
    assert "✓ shipped" in text
    assert "10x rating" in text
    assert clock.now > 1.0


@pytest.mark.parametrize("budget", ["0", "-3", "nan", "lots"])
def test_a_bad_budget_is_a_usage_error(
    budget: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit, match="2"):
        main(["--budget", budget])
    assert "budget" in capsys.readouterr().err
