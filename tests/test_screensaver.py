import random
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

import pytest
from rich.console import Console

from agentic_larp import main
from agentic_larp.packs import SCENARIOS, pick_scenario
from agentic_larp.stages import run_screensaver
from support import FakeClock, ScriptedKeys, output


class Fast(TypedDict):
    speed: float
    length: float
    app_seconds: float


FAST: Fast = {"speed": 4.0, "length": 3.0, "app_seconds": 2.0}


def tasks_in_order(text: str) -> list[str]:
    firsts = {
        scenario.task: text.index(scenario.task)
        for scenario in SCENARIOS.values()
        if not scenario.abstract and scenario.task in text
    }
    return sorted(firsts, key=firsts.__getitem__)


def test_the_screensaver_cycles_scenarios_until_a_key(
    console: Console, clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    keys = make_keys((40.0, "x"))
    assert run_screensaver(console, random.Random(3), keys=keys, **FAST) == 0
    assert 40.0 <= clock.now < 41.0
    assert len(tasks_in_order(output(console))) >= 2


def test_any_key_leaves_the_screensaver_at_once(
    console: Console, clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    keys = make_keys((1.0, "q"))
    assert run_screensaver(console, random.Random(1), keys=keys) == 0
    assert clock.now < 2.0


def test_the_screensaver_prints_no_receipts(
    console: Console, clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    run_screensaver(console, random.Random(2), keys=make_keys((25.0, "x")), **FAST)
    assert "✓ shipped" not in output(console)
    assert clock.now >= 25.0


def shown_in_order(
    clock: FakeClock,
    make_keys: Callable[..., ScriptedKeys],
    seed: int,
    *,
    length: float,
) -> list[str]:
    console = Console(width=140, height=44, force_terminal=True, color_system=None)
    with console.capture() as capture:
        clock.now = 0.0
        run_screensaver(
            console,
            random.Random(seed),
            keys=make_keys((60.0, "x")),
            speed=4.0,
            length=length,
            app_seconds=2.0,
        )
    return tasks_in_order(capture.get())


def test_the_seed_fixes_the_order_of_scenarios(
    clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    first = shown_in_order(clock, make_keys, 5, length=3.0)
    assert len(first) >= 3
    assert shown_in_order(clock, make_keys, 5, length=3.0) == first


def test_the_order_does_not_depend_on_how_long_each_show_runs(
    clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    short = shown_in_order(clock, make_keys, 5, length=3.0)
    long = shown_in_order(clock, make_keys, 5, length=6.0)
    assert len(long) >= 2
    assert short[: len(long)] == long


def test_the_screensaver_can_be_limited_to_some_scenarios(
    console: Console, clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    hacker = pick_scenario(None, "hacker")
    run_screensaver(
        console,
        random.Random(4),
        keys=make_keys((30.0, "x")),
        scenarios=[hacker],
        **FAST,
    )
    assert tasks_in_order(output(console)) == [hacker.task]
    assert clock.now >= 30.0


def test_the_screensaver_needs_a_terminal(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--screensaver"]) == 2
    assert "needs a terminal" in capsys.readouterr().out


def test_the_screensaver_does_not_mix_with_play(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit, match="2"):
        main(["--screensaver", "--play", "stonks"])
    assert "not allowed with" in capsys.readouterr().err


@pytest.mark.parametrize(
    "extra",
    [
        ["a task"],
        ["--then", "echo hi"],
        ["--app", "stonks"],
        ["--repo", "."],
        ["--grid", "2x2"],
        ["--auto", "1"],
        ["--forever"],
        ["--no-receipt"],
        ["--record", "x.cast"],
        ["--manager"],
        ["--budget", "5"],
    ],
)
def test_the_screensaver_refuses_flags_it_would_ignore(
    extra: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    with pytest.raises(SystemExit, match="2"):
        main(["--screensaver", *extra])
    assert "can't be combined with" in capsys.readouterr().err
    assert not list(work.iterdir())
