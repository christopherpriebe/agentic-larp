"""The screensaver: one fake show after another until a key is pressed."""

import random
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, replace

from rich.console import Console

from agentic_larp._fit import fit_agents
from agentic_larp._flow import Session, run_flow, stage_registry
from agentic_larp._keys import Keys, KeySource
from agentic_larp._packs import SCENARIOS, Scenario
from agentic_larp._policies import ChoicePolicy
from agentic_larp._sim import Sim, SwarmSettings
from agentic_larp._widgets import widget_registry
from agentic_larp.apps._base import app_registry

_SHOW = ("plan", "work", "wrap", "ready", "ship")
_INTERNS = 16


class _KeyPressed(BaseException):
    """Raised from the key source to leave the screensaver at once.

    A ``BaseException`` like ``KeyboardInterrupt``, so a plugin's
    ``except Exception`` cannot swallow it.
    """


class _AnyKey:
    """A key source that raises as soon as the wrapped one reports a key."""

    def __init__(self, source: KeySource) -> None:
        self.source = source

    def read(self) -> list[str]:
        if self.source.read():
            raise _KeyPressed
        return []


def _ignore(_name: str, _error: Exception) -> None:
    """Skip a plugin that fails to load; a screensaver has nobody to tell."""


def run_screensaver(  # noqa: PLR0913 - keyword options mirror the CLI flags
    console: Console,
    rng: random.Random,
    *,
    keys: KeySource | None = None,
    speed: float = 1.0,
    length: float = 20.0,
    app_seconds: float = 20.0,
    scenarios: Sequence[Scenario] | None = None,
    agents: int | None = None,
    interns: int = _INTERNS,
    lead_model: str = "maestro",
    intern_model: str = "intern",
    flags: Mapping[str, str] | None = None,
    policy: Callable[[], ChoicePolicy] | None = None,
) -> int:
    """Play shows and their apps forever, until any key is pressed.

    Each round picks a scenario at random (never the same twice in a row),
    runs the swarm until it ships by itself, then runs the scenario's app for
    ``app_seconds``. No receipt is printed. Any printable key, arrow, enter or
    esc leaves; ctrl-c quits as usual.

    Args:
        console: Where to draw.
        rng: Randomness for the scenarios and the shows; the same seed plays
            the same scenarios in the same order, however long each show runs.
        keys: Key source to read from; ``None`` reads the real keyboard. A
            ``Keys`` instance is entered for the duration.
        speed: How fast the agents work.
        length: Seconds each swarm takes to converge at speed 1.
        app_seconds: Seconds each app runs before the next show.
        scenarios: The scenarios to cycle; ``None`` cycles every built-in
            scenario that is not abstract.
        agents: Lead agents per show; ``None`` fits the terminal.
        interns: Tiny swarm agents per show.
        lead_model: Name for lead agents.
        intern_model: Name for swarm agents.
        flags: Session flags for every show.
        policy: Factory for the choice policy; ``None`` picks randomly.

    Returns:
        Always 0.
    """
    pool = (
        [scenario for scenario in SCENARIOS.values() if not scenario.abstract]
        if scenarios is None
        else list(scenarios)
    )
    options = _Options(
        speed=speed,
        length=length,
        app_seconds=app_seconds,
        agents=agents,
        interns=interns,
        lead_model=lead_model,
        intern_model=intern_model,
        flags=dict(flags or {}),
        policy=policy,
    )
    picker = random.Random(rng.getrandbits(64))
    previous: Scenario | None = None
    with ExitStack() as stack:
        if keys is None:
            source: KeySource = Keys()
            fresh = True
        else:
            source, fresh = keys, False
        if isinstance(source, Keys):
            stack.enter_context(source)
        if fresh:
            source.read()  # whatever was typed to start the screensaver is not a key to leave on
        watch = _AnyKey(source)
        try:
            while True:
                choices = [s for s in pool if s is not previous] or pool
                previous = picker.choice(choices)
                _play(
                    console,
                    random.Random(picker.getrandbits(64)),
                    previous,
                    keys=watch,
                    options=options,
                )
        except _KeyPressed:
            return 0


@dataclass(frozen=True, slots=True)
class _Options:
    speed: float
    length: float
    app_seconds: float
    agents: int | None
    interns: int
    lead_model: str
    intern_model: str
    flags: dict[str, str]
    policy: Callable[[], ChoicePolicy] | None


def _play(
    console: Console,
    rng: random.Random,
    scenario: Scenario,
    *,
    keys: KeySource,
    options: _Options,
) -> None:
    apps = app_registry(on_error=_ignore)
    stages = stage_registry(on_error=_ignore)
    width, height = console.size
    speed, length, app_seconds = options.speed, options.length, options.app_seconds
    settings = SwarmSettings(
        agents=options.agents
        or fit_agents(width, height, has_interns=options.interns > 0),
        interns=options.interns,
        activity=speed,
        length=length,
        lead_model=options.lead_model,
        intern_model=options.intern_model,
    )
    if options.policy is not None:
        settings = replace(settings, policy=options.policy)
    sim = Sim([scenario], settings, rng)
    show = Session(
        console=console,
        task=sim.task,
        sim=sim,
        rng=rng,
        app=scenario.app,
        auto=length,
        keys=keys,
        flags=dict(options.flags),
        pinned=frozenset(options.flags),
        apps=apps,
        widgets=widget_registry(_ignore),
        on_error=_ignore,
        receipt=False,
    )
    run_flow(show, _SHOW, stages)
    if scenario.app not in apps:
        return
    launch = Session(
        console=console,
        task=sim.task,
        sim=None,
        rng=rng,
        app=scenario.app,
        auto=app_seconds,
        keys=keys,
        flags=show.flags,
        apps=apps,
        on_error=_ignore,
        receipt=False,
    )
    run_flow(launch, ("launch",), stages)
