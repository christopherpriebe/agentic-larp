import random
import re
from collections.abc import Callable

import pytest
from rich.console import Console

from agentic_larp.apps import AppContext, app_registry
from agentic_larp.packs import pick_scenario
from agentic_larp.sim import RunMode, Sim, SwarmSettings
from support import FakeClock, ScriptedKeys, output


@pytest.mark.parametrize(
    ("task", "key"),
    [
        ("build AGI", "agi"),
        ("make the model conscious", "agi"),
        ("split the monolith", "microservices"),
        ("move billing to microservices", "microservices"),
    ],
)
def test_a_task_picks_the_new_scenarios(task: str, key: str) -> None:
    scenario = pick_scenario(task, None)
    assert scenario.key == key
    assert scenario.task == task


def test_the_agi_pack_works_on_agi_files() -> None:
    scenario = pick_scenario(None, "agi")
    assert scenario.task == "build AGI"
    files = {name for group in scenario.areas.values() for name in group}
    assert {"consciousness.py", "alignment.md", "scaling_law.ipynb"} <= files
    assert scenario.app == "leaderboard"


def test_the_microservices_pack_splits_the_monolith() -> None:
    scenario = pick_scenario(None, "microservices")
    assert scenario.task == "split the monolith"
    assert scenario.app == "servicemesh"


@pytest.mark.parametrize("key", ["agi", "microservices"])
def test_the_new_packs_run(key: str) -> None:
    settings = SwarmSettings(agents=4, interns=4, activity=6.0, mode=RunMode.ENDLESS)
    sim = Sim([pick_scenario(None, key)], settings, random.Random(1))
    for _ in range(400):
        sim.tick(0.05)
    assert all(agent.log for agent in sim.agents)


def play(
    name: str,
    console: Console,
    make_keys: Callable[..., ScriptedKeys],
    seconds: float,
) -> str:
    app = app_registry()[name]
    app(
        AppContext(
            console=console,
            task="the thing",
            auto=seconds,
            keys=make_keys(),
            rng=random.Random(3),
        )
    )
    return output(console)


def test_the_leaderboard_scores_104_percent_on_everything(
    console: Console, clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    text = play("leaderboard", console, make_keys, 20.0)
    assert text.count("104.0%") >= 3  # drawn in the frames, not only said at exit
    assert clock.now >= 20.0


def service_counts(text: str) -> list[int]:
    return [int(count) for count in re.findall(r"(\d+) services serving 1 user", text)]


def test_the_service_mesh_grows_to_400_services_for_one_user(
    console: Console, clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    counts = service_counts(play("servicemesh", console, make_keys, 60.0))
    assert min(counts) <= 10
    assert max(counts) == 400
    assert counts.count(400) >= 3  # drawn in the frames, not only said at exit
    assert clock.now >= 60.0


def test_a_key_splits_off_another_service(
    clock: FakeClock, make_keys: Callable[..., ScriptedKeys]
) -> None:
    def grown(*keys: tuple[float, str]) -> int:
        console = Console(width=140, height=44, force_terminal=True, color_system=None)
        clock.now = 0.0
        with console.capture() as capture:
            app_registry()["servicemesh"](
                AppContext(
                    console=console,
                    task="the thing",
                    auto=5.0,
                    keys=make_keys(*keys),
                    rng=random.Random(3),
                )
            )
        *frames, _goodbye = service_counts(capture.get())
        return max(frames)

    assert grown(*((0.5 + i * 0.1, "x") for i in range(20))) > grown()


@pytest.mark.parametrize("name", ["leaderboard", "servicemesh"])
def test_the_new_apps_leave_on_escape_only(
    name: str,
    console: Console,
    clock: FakeClock,
    make_keys: Callable[..., ScriptedKeys],
) -> None:
    app_registry()[name](
        AppContext(
            console=console, task="the thing", auto=4.0, keys=make_keys((1.0, "q"))
        )
    )
    assert clock.now >= 4.0


@pytest.mark.parametrize(
    ("task", "key"),
    [
        ("deploy to kubernetes", "prod"),
        ("an AGI chatbot wrapper", "wrapper"),
        ("a sentient, conscious girlfriend", "girlfriend"),
        ("fix the basic alignment of the logo", "generic"),
    ],
)
def test_the_new_scenarios_do_not_steal_other_tasks(task: str, key: str) -> None:
    assert pick_scenario(task, None).key == key


@pytest.mark.parametrize("name", ["leaderboard", "servicemesh"])
def test_the_new_apps_leave_on_escape(
    name: str,
    console: Console,
    clock: FakeClock,
    make_keys: Callable[..., ScriptedKeys],
) -> None:
    app_registry()[name](
        AppContext(console=console, task="the thing", keys=make_keys((1.0, "esc")))
    )
    assert clock.now < 2.0
