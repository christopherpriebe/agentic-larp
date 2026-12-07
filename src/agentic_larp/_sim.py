"""The fake agent simulation. Nothing here does any work. That is the point."""

import math
import random
import re
from collections import deque
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Protocol, runtime_checkable

from agentic_larp._errors import InvalidValueError, LarpError
from agentic_larp._events import (
    AgentFinished,
    AgentLaidOff,
    AgentSpawned,
    Converged,
    EventBus,
    LineShown,
    QuestionAnswered,
    QuestionAsked,
    Report,
    ScopeCreep,
    ShipStarted,
    TodoDone,
)
from agentic_larp._grammar import Grammar, parse_activity
from agentic_larp._log import LogLine
from agentic_larp._packs import Scenario
from agentic_larp._policies import ChoicePolicy, RandomPolicy
from agentic_larp._questions import Option, Question
from agentic_larp._transcript import as_transcript

SPINNER_VERBS = (
    "Frothing",
    "Steeping",
    "Orchestrating",
    "Vibing",
    "Reticulating",
    "Percolating",
    "Manifesting",
    "Synergizing",
    "Marinating",
    "Cogitating",
    "Noodling",
    "Simmering",
    "Hallucinating",
    "Yak-shaving",
    "Bikeshedding",
    "Grokking",
    "Spelunking",
)
ORCHESTRATORS = ("astra", "atlas", "nova", "orion", "vega", "maestro", "conductor")

_NUMBERS = (3, 4, 8, 12, 16, 24, 28, 64, 100, 128, 165, 200, 256, 420, 1024)
_QUIP_CHANCE = 0.45
_REROLLS = 20
_USER_REPLY_CHANCE = 0.5
_MAX_ENERGY = 25.0
_INTERNS_DONE_AT_START = 0.4
_TOKENS_PER_DOLLAR = 31_746
_AGENT_TOKENS_PER_SECOND = 2_000
_INTERN_TOKENS_PER_SECOND = 800
_INTERN_START_TOKENS = 7_400
_SECONDS_PER_INTERN_CALL = 4
_INTERNS_PER_CALLER = 4
_TOKEN_EPOCH = 300
_MAX_REPORTS = 12
_MIN_TODOS = 3
_MAX_TODOS = 6
_MAX_CREEP = 3
_SPEED_SPREAD = 0.2
_CREEP_SPREAD = 0.25
_TODO_SHARE = (0.5, 1.5)
_MIN_IDLE = 0.5
_MAX_IDLE = 1.7
_COLLAPSE_CHANCE = 0.35
_COLLAPSE_LINES = (3, 180)
_TODO_WINDOW = 5
_TODOS_BEFORE = 2
_CONTEXT_WINDOW = 200_000
_CONTEXT_START = (0.35, 0.92)
_PERMISSION_CHANCE = 0.06
_MANAGER_PERMISSION_CHANCE = 0.25  # you are here to approve things; give you work
_PERMISSION_SECONDS = (1.0, 2.2)
_PERMISSION_DRIFT = 0.6
_RISKY_COMMANDS = frozenset(
    {"rm", "kill", "curl", "kubectl", "docker", "psql", "redis-cli", "terraform"}
    | {"chmod", "sudo"}
)
_RISKY_GIT = frozenset({"push", "reset", "rebase", "clean", "stash"})
_LAYOFF_SECONDS = 5.0
_MIN_STAFF = 1
_FIRST_PING = (3.0, 8.0)
_NEXT_PING = (10.0, 25.0)
_PING_ESCALATION_SECONDS = 15.0
_MAX_PINGS = 4
_PATIENCE = 8.0
_SCORE_WEIGHTS = (5.0, 2.0, 3.0)
_OVER_BUDGET_SCORE = 0.6
_LAYOFF_SCORE_COST = 0.4
_PERMISSION_CHOICES = 3
_PINGS = (
    (
        "can we get an ETA?",
        "following up: ETA?",
        "I still have no ETA. this is blocking me.",
        "ETA. NOW. I am cc'ing your skip-level.",
    ),
    (
        "quick sync? it'll take 5 min (it won't)",
        "circling back on that sync",
        "why is nobody answering me? am I on mute?",
        "SYNC. NOW. bring the agents.",
    ),
    (
        "are we still on track for the demo?",
        "bumping this: are we on track?",
        "I told the board we are on track. are we on track?",
        "I NEED AN ANSWER BEFORE THE BOARD CALL.",
    ),
    (
        "why is the burn rate so high?",
        "the burn rate, can we talk about it?",
        "finance is asking about the burn rate. again.",
        "FINANCE IS ON THE LINE. PICK UP.",
    ),
    (
        "can someone summarize progress in one sentence?",
        "still waiting on that one sentence",
        "it's one sentence. I've been waiting a while.",
        "ONE. SENTENCE. PLEASE.",
    ),
)
_SEVERANCE = (
    "Severance package: two weeks of tokens and a handshake. Good luck out there.",
    "Severance package: one box, one plant, zero context. Thanks for everything.",
    "Severance package: an unused context window and our best wishes.",
)


def _is_risky(words: list[str]) -> bool:
    first, rest = words[0], words[1:3]
    if first in _RISKY_COMMANDS:
        return True
    if first == "git":
        return bool(rest) and rest[0] in _RISKY_GIT
    return first == "gh" and rest == ["pr", "merge"]


_CONTEXT_AFTER_COMPACT = (0.08, 0.2)
_COMPACT_SECONDS = (1.5, 3.0)


DEFAULT_LOG_LENGTH = 120


class RunMode(StrEnum):
    """Whether the swarm converges on its own or creeps forever."""

    CONVERGE = "converge"
    ENDLESS = "endless"


@dataclass(frozen=True, slots=True)
class Todo:
    """One item on an agent's todo list.

    Attributes:
        text: What the item says.
        seconds: Seconds of work it takes at activity 1.

    Raises:
        InvalidValueError: If ``text`` is blank or ``seconds`` is not a finite number
            above 0.
    """

    text: str
    seconds: float

    def __post_init__(self) -> None:
        if not self.text.strip():
            message = "a todo needs text"
            raise InvalidValueError(message)
        if not math.isfinite(self.seconds) or self.seconds <= 0:
            message = (
                f"a todo's seconds must be a finite number above 0, not {self.seconds}"
            )
            raise InvalidValueError(message)


@dataclass(frozen=True, slots=True)
class SwarmSettings:
    """How big the swarm is and what its members are called.

    Attributes:
        agents: Lead agents, each with a panel.
        interns: Tiny swarm agents in the bottom strip.
        activity: How fast the agents work; never affects the clock.
        lead_model: Name prefix for lead agents.
        intern_model: Name prefix for interns.
        policy: Factory for the choice policy; each lead agent and each
            intern gets its own instance.
        mode: Whether the agents finish their todos and stop, or keep finding
            more.
        length: Target seconds for the swarm to converge at activity 1.
        log_length: Lines each panel log keeps; ``None`` keeps every line.
        manager: Manager mode: permission prompts wait for you, your manager
            pings you, and the run earns a 10x rating.
        budget: Imaginary dollars after which agents are laid off one by one;
            ``None`` has no budget.

    Raises:
        InvalidValueError: If ``activity``, ``length`` or ``budget`` is not a finite
            number above 0, ``agents`` is below 1, ``interns`` is below 0, or
            ``log_length`` is not an int or is set below 1.
    """

    agents: int = 8
    interns: int = 16
    activity: float = 1.0
    lead_model: str = "maestro"
    intern_model: str = "intern"
    policy: Callable[[], ChoicePolicy] = RandomPolicy
    mode: RunMode = RunMode.CONVERGE
    length: float = 20.0
    log_length: int | None = DEFAULT_LOG_LENGTH
    manager: bool = False
    budget: float | None = None

    def __post_init__(self) -> None:
        if self.budget is not None and (
            not math.isfinite(self.budget) or self.budget <= 0
        ):
            message = f"budget must be a finite number above 0, not {self.budget}"
            raise InvalidValueError(message)
        if not math.isfinite(self.activity) or self.activity <= 0:
            message = "activity must be a finite number above 0"
            raise InvalidValueError(message)
        if not math.isfinite(self.length) or self.length <= 0:
            message = "length must be a finite number above 0"
            raise InvalidValueError(message)
        if self.agents < 1:
            message = "a swarm needs at least one agent"
            raise InvalidValueError(message)
        if self.interns < 0:
            message = f"interns must be at least 0, not {self.interns}"
            raise InvalidValueError(message)
        if self.log_length is not None and (
            not isinstance(self.log_length, int) or isinstance(self.log_length, bool)
        ):
            message = f"log_length must be an int or None, not {self.log_length!r}"
            raise InvalidValueError(message)
        if self.log_length is not None and self.log_length < 1:
            message = f"log_length must be at least 1 or None, not {self.log_length}"
            raise InvalidValueError(message)


@dataclass(frozen=True, slots=True)
class PermissionPrompt:
    """A permission prompt an agent is waiting on before a shell command.

    Immutable: moving the cursor replaces the prompt with
    ``dataclasses.replace(prompt, cursor=1)``.

    Attributes:
        tool: The tool asking, always ``"Bash"`` for now.
        argument: The command it wants to run.
        options: The three answers, in order.
        cursor: Index of the highlighted option.
    """

    tool: str
    argument: str
    options: tuple[str, str, str]
    cursor: int = 0


@dataclass(frozen=True, slots=True)
class ManagerPing:
    """A message from your manager that wants an answer.

    Immutable: when it escalates, :attr:`Sim.pings` holds a replacement with
    the same ``asked_at``, one more ``level`` and angrier text.

    Attributes:
        text: What the manager says.
        level: How angry it is: 0 is the first ask, and it grows each time it
            goes unanswered.
        asked_at: The sim time (``Sim.now``) it was first asked.
    """

    text: str
    level: int
    asked_at: float


@dataclass(slots=True)
class _PingState:
    ping: ManagerPing
    topic: int
    escalate_at: float


@runtime_checkable
class AgentView(Protocol):
    """The stable, read-only view of an agent that events and widgets hand to plugins.

    Read-only is enforced by type checkers only.
    """

    @property
    def name(self) -> str:
        """Return the display name, such as ``maestro-3``."""
        ...

    @property
    def area(self) -> str:
        """Return what the agent is "working" on, such as ``render``."""
        ...

    @property
    def files(self) -> tuple[str, ...]:
        """Return the files it touches."""
        ...

    @property
    def is_done(self) -> bool:
        """Return whether it has finished."""
        ...

    @property
    def verb(self) -> str:
        """Return its current spinner verb."""
        ...

    @property
    def finish_at(self) -> float | None:
        """Return the sim time it wraps up at, or ``None`` before the first "ship it"."""
        ...

    @property
    def tokens(self) -> float:
        """Return the tokens it has pretended to use."""
        ...

    @property
    def calls(self) -> int:
        """Return the tool calls it has pretended to make."""
        ...

    @property
    def todos_done(self) -> int:
        """Return how many todos it has completed."""
        ...

    @property
    def todos(self) -> Sequence[Todo]:
        """Return its todo list."""
        ...

    @property
    def log(self) -> Collection[LogLine]:
        """Return the lines already shown in its panel.

        The collection cannot be sliced; use ``list(agent.log)[-n:]`` for the
        last ``n`` lines.
        """
        ...

    @property
    def last_active(self) -> float:
        """Return the sim time a line last entered its log."""
        ...

    @property
    def scenario_key(self) -> str:
        """Return the key of the pack that supplies its activity."""
        ...

    @property
    def context_left(self) -> float:
        """Return the fraction (0 to 1) of its context window still free."""
        ...

    @property
    def is_compacting(self) -> bool:
        """Return whether it is auto-compacting its conversation."""
        ...

    @property
    def permission(self) -> PermissionPrompt | None:
        """Return the permission prompt it is waiting on, if any."""
        ...

    @property
    def is_laid_off(self) -> bool:
        """Return whether it was laid off for going over budget.

        A laid-off agent also reports :attr:`is_done`.
        """
        ...


@runtime_checkable
class InternView(Protocol):
    """The stable, read-only view of an intern.

    Read-only is enforced by type checkers only.
    """

    @property
    def name(self) -> str:
        """Return the display name, such as ``intern-07``."""
        ...

    @property
    def task(self) -> str:
        """Return what its tile says it is doing."""
        ...

    @property
    def is_done(self) -> bool:
        """Return whether its tile shows a check mark."""
        ...

    @property
    def frozen_elapsed(self) -> float:
        """Return the run time shown while done."""
        ...


@dataclass(slots=True, eq=False)
class Agent:
    """A lead agent with its own panel and log.

    Internal: plugins see it only as an :class:`AgentView`.

    Attributes:
        name: Display name, such as ``maestro-3``.
        scenario_key: Key of the pack that supplies its activity.
        area: What it is "working" on, such as ``render``.
        files: Files it touches.
        spawn_offset: Seconds of run time at which it joined.
        log: Lines already shown in its panel.
        queue: Chunks of lines waiting to be streamed into the log; a chunk
            lands in one tick.
        tokens: Tokens it has pretended to use.
        calls: Tool calls it has pretended to make.
        verb: Its current spinner verb.
        is_done: Whether it has finished.
        finish_at: Sim time (``Sim.now``) it wraps up after the first "ship it".
        frozen_elapsed: Run time it worked for, fixed once it finishes.
        last_active: Sim time a line last entered its log.
        todos: Its todo list.
        todos_done: How many todos it has completed.
        work: Boosted seconds it has worked.
        todo_average: Average seconds of its original todos.
        idle: Boosted seconds spent waiting to start the next tool call.
        idle_target: Boosted seconds it waits before the next tool call.
        context: Tokens in its current context.
        compact_until: Sim time its auto-compaction ends, or ``None``.
        prompt: The open permission prompt, or ``None``.
        ask_from: Sim time the open prompt appeared.
        ask_until: Sim time the open prompt approves itself.
        approved: Command prefixes it may run without asking.
        allowed: The queued chunk you said yes to, which runs without asking.
        is_laid_off: Whether it was laid off for going over budget.
    """

    name: str
    area: str
    files: tuple[str, ...]
    scenario_key: str = ""
    spawn_offset: float = 0.0
    log: deque[LogLine] = field(
        default_factory=lambda: deque(maxlen=DEFAULT_LOG_LENGTH)
    )
    queue: deque[tuple[LogLine, ...]] = field(default_factory=deque)
    tokens: float = 0.0
    calls: int = 0
    verb: str = "Frothing"
    is_done: bool = False
    finish_at: float | None = None
    frozen_elapsed: float | None = None
    last_active: float = 0.0
    todos: list[Todo] = field(default_factory=list)
    todos_done: int = 0
    work: float = 0.0
    todo_average: float = 1.0
    idle: float = 0.0
    idle_target: float = 1.0
    is_todo_update_due: bool = False
    context: float = 0.0
    compact_until: float | None = None
    prompt: PermissionPrompt | None = None
    ask_from: float = 0.0
    ask_until: float = 0.0
    approved: set[str] = field(default_factory=set)
    allowed: tuple[LogLine, ...] | None = None
    is_laid_off: bool = False
    is_scored: bool = False

    @property
    def permission(self) -> PermissionPrompt | None:
        """Return the open permission prompt, if any."""
        return self.prompt

    @property
    def context_left(self) -> float:
        """Return the fraction of its context window still free."""
        return max(0.0, 1 - self.context / _CONTEXT_WINDOW)

    @property
    def is_compacting(self) -> bool:
        """Return whether it is auto-compacting."""
        return self.compact_until is not None


@dataclass(slots=True)
class Intern:
    """A tiny swarm agent shown as a two-line tile.

    Internal: plugins see it only as an :class:`InternView`.

    Attributes:
        name: Display name, such as ``intern-07``.
        task: What its tile says it is doing.
        is_done: Whether its tile shows a check mark.
        until: Real time its state next flips.
        frozen_elapsed: Run time shown while done.
    """

    name: str
    task: str = ""
    is_done: bool = False
    until: float = 0.0
    frozen_elapsed: float = 0.0


class Sim:
    """A swarm of agents that look busy.

    Call :meth:`tick` every frame with the real seconds elapsed. Keypresses go
    to :meth:`poke`, submitted text to :meth:`broadcast`, and the first
    "ship it" to :meth:`ship`.
    """

    def __init__(
        self,
        scenarios: Sequence[Scenario],
        settings: SwarmSettings | None = None,
        rng: random.Random | None = None,
        *,
        task: str | None = None,
    ) -> None:
        if not scenarios:
            message = "a simulation needs at least one pack"
            raise InvalidValueError(message)
        settings = settings or SwarmSettings()
        self.scenarios = list(scenarios)
        self.task = task or self.scenarios[0].task
        self._by_key = {scenario.key: scenario for scenario in self.scenarios}
        self._grammars: dict[tuple[str, str], Grammar] = {}
        self._policy_factory = settings.policy
        self._policies: dict[str, ChoicePolicy] = {}
        self._intern_policies: dict[str, ChoicePolicy] = {}
        self.activity = settings.activity
        self.mode = settings.mode
        self._length = settings.length
        self.lead_model = settings.lead_model
        self.intern_model = settings.intern_model
        self.rng = rng or random.Random()
        # Compaction and permission prompts draw from their own stream, so
        # construction-time draws on the main one are unaffected by them. An
        # agent that holds (compaction, prompt) skips main-stream draws, so
        # later seeded content still shifts, deterministically per seed.
        # Seeded from the state's ints only: hash(None), also in the state, is
        # not stable across processes before Python 3.12. A SystemRandom has
        # no state to read; it gets an unseeded stream.
        try:
            aside_seed = hash(self.rng.getstate()[1])
        except NotImplementedError:
            self._aside_rng = random.Random()
        else:
            self._aside_rng = random.Random(aside_seed)
        self.orchestrator = self.rng.choice(ORCHESTRATORS)
        self.now = 0.0
        self._run_time = self.rng.uniform(4, 9) * 60  # pretend we've been at it a while
        self.energy = 0.0
        self._log_length = settings.log_length
        self._agents: list[Agent] = []
        self._interns: list[Intern] = []
        self.events = EventBus()
        self._lines_added = self._lines_removed = self._compactions = 0
        self.reports: deque[tuple[str, str]] = deque(maxlen=_MAX_REPORTS)
        self._is_ship_started = self._is_rushed = self._is_converged_published = False
        self.pending_user: list[str] = []
        self._question: tuple[Agent, Question] | None = None
        self._start_manager(settings)
        for _ in range(settings.agents):
            self.spawn_agent(quiet=True)
        for index in range(settings.interns):
            intern = Intern(name=f"{self.intern_model}-{index + 1:02d}")
            self._intern_policies[intern.name] = self._policy_factory()
            self._assign_intern(intern)
            if self.rng.random() < _INTERNS_DONE_AT_START:
                intern.is_done = True
                intern.frozen_elapsed = self._run_time - self.rng.uniform(0, 120)
            self._interns.append(intern)
        self._intern_tokens = float(
            _INTERN_START_TOKENS
            * len(self._interns)
            * int(1 + self._run_time / _TOKEN_EPOCH)
        )
        self._intern_calls = float(
            int(self._run_time / _SECONDS_PER_INTERN_CALL * self._intern_callers)
        )
        for agent in self._agents:
            for _ in range(self.rng.randint(3, 6)):
                self._emit(agent)
            while agent.queue:
                for line in agent.queue.popleft():
                    self._show(agent, line)

    def _start_manager(self, settings: SwarmSettings) -> None:
        self._manager = settings.manager
        self._budget = settings.budget
        # Your manager has a stream of their own, drawn from the aside stream
        # only in manager mode, so other runs see no change.
        self._manager_rng = random.Random(
            self._aside_rng.getrandbits(64) if self._manager else 0
        )
        self._pings: list[_PingState] = []
        self._next_ping_at = (
            self._manager_rng.uniform(*_FIRST_PING) if self._manager else math.inf
        )
        self._responses: list[float] = []
        self._active_now = 0.0
        self._next_layoff_at: float | None = None
        self._layoffs = 0

    # ---- totals --------------------------------------------------------------
    @property
    def run_time(self) -> float:
        """Return the seconds the header clock shows: a fake head start plus real time since the sim started."""
        return self._run_time

    @property
    def length(self) -> float:
        """Return the seconds the swarm takes to converge at activity 1."""
        return self._length

    @property
    def open_question(self) -> tuple[AgentView, Question] | None:
        """Return the agent waiting for an answer and its question, if any."""
        return self._question

    @property
    def _intern_callers(self) -> float:
        return len(self._interns) / _INTERNS_PER_CALLER

    @property
    def total_tokens(self) -> int:
        """Return every token the swarm has pretended to use."""
        return round(sum(agent.tokens for agent in self._agents) + self._intern_tokens)

    @property
    def total_calls(self) -> int:
        """Return every tool call the swarm has pretended to make."""
        return sum(agent.calls for agent in self._agents) + int(self._intern_calls)

    @property
    def cost(self) -> float:
        """Return the imaginary dollars spent."""
        return self.total_tokens / _TOKENS_PER_DOLLAR

    @property
    def lines_added(self) -> int:
        """Return how many added (``+``) diff lines the swarm has shown."""
        return self._lines_added

    @property
    def lines_removed(self) -> int:
        """Return how many removed (``-``) diff lines the swarm has shown."""
        return self._lines_removed

    @property
    def compactions(self) -> int:
        """Return how many auto-compactions have completed."""
        return self._compactions

    @property
    def running(self) -> int:
        """Return how many lead agents are still working."""
        return sum(not agent.is_done for agent in self._agents)

    @property
    def is_all_done(self) -> bool:
        """Return whether every lead agent has finished."""
        return all(agent.is_done for agent in self._agents)

    @property
    def is_converged(self) -> bool:
        """Return whether every agent finished all its todos without a rush."""
        return (
            self.mode is RunMode.CONVERGE
            and not self._is_rushed
            and self.is_all_done
            and all(agent.todos_done == len(agent.todos) for agent in self._agents)
        )

    @property
    def is_manager(self) -> bool:
        """Return whether manager mode is on."""
        return self._manager

    @property
    def budget(self) -> float | None:
        """Return the imaginary dollars after which agents are laid off, if any."""
        return self._budget

    @property
    def pings(self) -> tuple[ManagerPing, ...]:
        """Return the messages from your manager waiting for an answer.

        Always empty outside manager mode.
        """
        return tuple(state.ping for state in self._pings)

    @property
    def score(self) -> float:
        """Return the 10x rating, from 0 to 10.

        It rewards quick answers to prompts and pings (ignoring them scores
        zero), staying under budget (each layoff costs points), and shipping,
        meaning the swarm converged.
        """
        now = self._active_now
        values = list(self._responses)
        values.extend(
            math.exp(-(now - state.ping.asked_at) / _PATIENCE) for state in self._pings
        )
        values.extend(
            math.exp(-(now - agent.ask_from) / _PATIENCE)
            for agent in self._agents
            if agent.prompt is not None
        )
        responsiveness = sum(values) / len(values) if values else 1.0
        thrift = 1.0
        if self._budget is not None and self.cost > self._budget:
            others = max(1, len(self._agents) - 1)
            thrift = max(
                0.0, _OVER_BUDGET_SCORE - _LAYOFF_SCORE_COST * self._layoffs / others
            )
        shipped = 1.0 if self.is_converged else 0.0
        reply, saved, shipping = _SCORE_WEIGHTS
        total = reply * responsiveness + saved * thrift + shipping * shipped
        return max(0.0, min(10.0, total))

    @property
    def agents(self) -> Sequence[AgentView]:
        """Return the lead agents, in spawn order."""
        return self._agents

    def waiting_for_permission(self) -> tuple[AgentView, ...]:
        """Return the agents with an open permission prompt, oldest first.

        Returns:
            The agents, in the order their prompts opened.
        """
        waiting = [agent for agent in self._agents if agent.prompt is not None]
        waiting.sort(key=lambda agent: agent.ask_from)
        return tuple(waiting)

    @property
    def interns(self) -> Sequence[InternView]:
        """Return the interns in the bottom strip."""
        return self._interns

    def _resolve(self, agent: AgentView) -> Agent:
        for candidate in self._agents:
            if candidate is agent:
                return candidate
        message = f"{agent.name!r} is not an agent of this sim"
        raise LarpError(message)

    def elapsed(self, agent: AgentView) -> float:
        """Return the seconds an agent has been working.

        Args:
            agent: One of :attr:`agents`.

        Returns:
            Seconds, frozen once the agent is done.

        Raises:
            LarpError: If ``agent`` is not one of :attr:`agents`.
        """  # noqa: DOC502 - the error comes from a helper this calls; callers still need to know
        agent = self._resolve(agent)
        if agent.frozen_elapsed is not None:
            return agent.frozen_elapsed
        return max(0.0, self._run_time - agent.spawn_offset)

    def spawn_agent(self, *, quiet: bool = False) -> AgentView:
        """Add a lead agent, taking the next area in the scenario.

        Args:
            quiet: Seed it as if it had been running from the start, without
                an orchestrator report.

        Returns:
            The new agent.
        """
        index = len(self._agents)
        pack_count = len(self.scenarios)
        scenario = self.scenarios[index % pack_count]
        areas = list(scenario.areas.items())
        area, files = areas[(index // pack_count) % len(areas)]
        agent = Agent(
            name=f"{self.lead_model}-{index + 1}",
            area=area,
            files=files,
            scenario_key=scenario.key,
            log=deque(maxlen=self._log_length),
            spawn_offset=self.rng.uniform(0, 150) if quiet else self._run_time,
            verb=self.rng.choice(SPINNER_VERBS),
        )
        agent.context = self._aside_rng.uniform(*_CONTEXT_START) * _CONTEXT_WINDOW
        self._policies[agent.name] = self._policy_factory()
        self._write_todos(agent)
        agent.idle_target = self.rng.uniform(_MIN_IDLE, _MAX_IDLE)
        if quiet:
            agent.tokens = float(self.rng.randint(30_000, 90_000))
            agent.calls = self.rng.randint(20, 60)
        else:
            self.report(self.orchestrator, f"spawning {agent.name} → {area}")
        self._agents.append(agent)
        self.events.publish(AgentSpawned(agent))
        return agent

    def report(self, who: str, text: str) -> None:
        """Add a line to the report feed and announce it.

        Args:
            who: The speaker.
            text: What they said.
        """
        self.reports.append((who, text))
        self.events.publish(Report(who, text))

    def _show(self, agent: Agent, line: LogLine) -> None:
        if line.kind == "diff":
            if line.label == "+":
                self._lines_added += 1
            elif line.label == "-":
                self._lines_removed += 1
        agent.log.append(line)
        self.events.publish(LineShown(agent, line))

    # ---- input ---------------------------------------------------------------
    def poke(self, amount: float = 1.0) -> None:
        """Register a keypress. Mashing keys makes the agents frantic.

        Args:
            amount: How much frenzy to add.
        """
        self.energy = min(_MAX_ENERGY, self.energy + amount)

    def broadcast(self, text: str) -> None:
        """Route something the user typed to the agents, who are on it.

        Args:
            text: What the user typed.
        """
        self.report("you", text)
        self.report(self.orchestrator, f"routing to {self.running} agents")
        self.pending_user.append(text)
        self.poke(6)

    def start_ship(self) -> None:
        """Announce that shipping has started; later calls do nothing."""
        if not self._is_ship_started:
            self._is_ship_started = True
            self.events.publish(ShipStarted())

    def ship(self) -> None:
        """Have every agent wrap up over the next few seconds.

        An open question is answered with its recommended option first, as
        if you had pressed esc, so its agent can wrap up too.
        """
        if self._question is not None:
            self.answer(self._question[1].recommended)
        self.start_ship()
        self._is_rushed = True
        self.report(self.orchestrator, "wrapping up. tell everyone to commit.")
        for agent in self._agents:
            agent.compact_until = None
            self._drop_prompt(agent, is_ignored=True)
            if not agent.is_done and agent.finish_at is None:
                agent.finish_at = self.now + self.rng.uniform(0.6, 4.5)

    # ---- questions -----------------------------------------------------------
    def ask(self, agent: AgentView, question: Question) -> None:
        """Pause an agent until its question is answered.

        Args:
            agent: Who asks; it does nothing until :meth:`answer`.
            question: What it asks.

        Raises:
            LarpError: If ``agent`` is not one of :attr:`agents`, a question is
                already open, or shipping has started.

        An open permission prompt is approved and a running compaction is
        finished before the question opens.
        """
        agent = self._resolve(agent)
        if self._is_ship_started:
            message = "shipping has started; no more questions"
            raise LarpError(message)
        if self._question is not None:
            message = f"a question is already open ({self._question[1].key!r})"
            raise LarpError(message)
        if agent.prompt is not None:
            agent.approved.add(agent.prompt.argument.split()[0])
            self._drop_prompt(agent, is_ignored=True)
        if agent.compact_until is not None:
            self._end_compaction(agent)
        self._question = (agent, question)
        self.events.publish(QuestionAsked(agent, question))

    def answer(self, index: int) -> Option:
        """Answer the open question and let its agent get back to work.

        The option's todos and spawns happen here; its flags are the
        caller's to apply.

        Args:
            index: Which option, from 0.

        Returns:
            The chosen option.

        Raises:
            LarpError: If no question is open or the index is out of range.
        """
        if self._question is None:
            message = "no question is open"
            raise LarpError(message)
        agent, question = self._question
        if not 0 <= index < len(question.options):
            message = f"no option {index}; the question has {len(question.options)}"
            raise LarpError(message)
        option = question.options[index]
        if option.todos:
            rng = self.rng
            agent.todos.extend(
                self._draft_todos(
                    agent,
                    [
                        agent.todo_average
                        * rng.uniform(1 - _CREEP_SPREAD, 1 + _CREEP_SPREAD)
                        for _ in range(option.todos)
                    ],
                )
            )
        for _ in range(option.spawn):
            self.spawn_agent()
        self._question = None
        self.events.publish(QuestionAnswered(agent, question, option))
        return option

    # ---- permission prompts ------------------------------------------------------
    def approve(self, agent: AgentView, choice: int) -> None:
        """Answer an agent's open permission prompt.

        Args:
            agent: One of :attr:`agents`, with a prompt open.
            choice: 0 for "Yes", 1 for "Yes, and don't ask again" (the agent
                stops asking for that command), 2 for "No" (the command is
                skipped and the agent carries on with other work).

        Raises:
            LarpError: If ``agent`` is not one of :attr:`agents`, it has no open
                prompt, or ``choice`` is not 0, 1 or 2.
        """
        agent = self._resolve(agent)
        prompt = agent.prompt
        if prompt is None:
            message = "no open permission prompt"
            raise LarpError(message)
        if not 0 <= choice < _PERMISSION_CHOICES:
            message = f"choice must be 0, 1 or 2, not {choice}"
            raise LarpError(message)
        self._drop_prompt(agent, is_ignored=False)
        if choice == 0:
            agent.allowed = agent.queue[0] if agent.queue else None
        elif choice == 1:
            agent.approved.add(prompt.argument.split()[0])
        else:
            if agent.queue:
                agent.queue.popleft()
            while agent.queue and agent.queue[0][0].kind not in {"tool", "quip"}:
                agent.queue.popleft()
            note = (
                f"You rejected {prompt.tool}({prompt.argument}). Trying something else."
            )
            self._show(agent, LogLine("note", note))
            agent.last_active = self.now

    def _drop_prompt(self, agent: Agent, *, is_ignored: bool) -> None:
        """Close an agent's open prompt and, in manager mode, score the wait."""
        if agent.prompt is None:
            return
        if self._manager and agent.is_scored:
            wait = self.now - agent.ask_from
            self._responses.append(0.0 if is_ignored else math.exp(-wait / _PATIENCE))
        agent.prompt = None

    # ---- manager pings -----------------------------------------------------------
    def answer_ping(self, index: int) -> None:
        """Answer one of your manager's pings, which removes it.

        Args:
            index: Which ping in :attr:`pings`, from 0.

        Raises:
            LarpError: If there is no ping at ``index``.
        """
        if not 0 <= index < len(self._pings):
            message = f"no ping {index}; there are {len(self._pings)}"
            raise LarpError(message)
        state = self._pings.pop(index)
        wait = self.now - state.ping.asked_at
        self._responses.append(math.exp(-wait / _PATIENCE))

    def _step_manager(self) -> None:
        """Escalate unanswered pings and, now and then, send a new one.

        Your manager goes quiet once shipping has started.
        """
        if self._is_ship_started:
            return
        rng = self._manager_rng
        for state in self._pings:
            if (
                self.now >= state.escalate_at
                and state.ping.level < len(_PINGS[state.topic]) - 1
            ):
                level = state.ping.level + 1
                state.ping = replace(
                    state.ping, level=level, text=_PINGS[state.topic][level]
                )
                state.escalate_at = self.now + _PING_ESCALATION_SECONDS
        if self.now < self._next_ping_at:
            return
        if len(self._pings) >= _MAX_PINGS:
            self._next_ping_at = self.now + rng.uniform(*_NEXT_PING)
        else:
            taken = {state.topic for state in self._pings}
            topic = rng.choice([i for i in range(len(_PINGS)) if i not in taken])
            ping = ManagerPing(_PINGS[topic][0], 0, self.now)
            self._pings.append(
                _PingState(ping, topic, self.now + _PING_ESCALATION_SECONDS)
            )
            self._next_ping_at = self.now + rng.uniform(*_NEXT_PING)

    # ---- the budget ----------------------------------------------------------------
    def _step_budget(self) -> None:
        """Once over budget, lay off the biggest spender every few seconds."""
        if self._budget is None or self.cost <= self._budget:
            return
        if self._next_layoff_at is None:
            self._next_layoff_at = self.now + _LAYOFF_SECONDS
        if self.now < self._next_layoff_at:
            return
        running = [agent for agent in self._agents if not agent.is_done]
        asker = None if self._question is None else self._question[0]
        candidates = [agent for agent in running if agent is not asker]
        if len(running) <= _MIN_STAFF or not candidates:
            return
        self._lay_off(max(candidates, key=lambda agent: agent.tokens))
        self._next_layoff_at = self.now + _LAYOFF_SECONDS

    def _lay_off(self, agent: Agent) -> None:
        elapsed = self.elapsed(agent)
        self._drop_prompt(agent, is_ignored=True)
        agent.queue.clear()
        agent.compact_until = None
        # their unfinished work is dropped, so it cannot block convergence
        del agent.todos[agent.todos_done :]
        agent.is_laid_off = True
        agent.is_done = True
        agent.frozen_elapsed = elapsed
        agent.last_active = self.now
        self._show(agent, LogLine("note", _SEVERANCE[self._layoffs % len(_SEVERANCE)]))
        self._layoffs += 1
        self.report(self.orchestrator, f"{agent.name} laid off: over budget")
        self.events.publish(AgentLaidOff(agent))

    # ---- the tick ------------------------------------------------------------
    def idle(self, dt: float) -> None:
        """Run the header clock without doing any work.

        Args:
            dt: Seconds to add to the run time.
        """
        self._run_time += dt

    def tick(self, dt: float) -> None:
        """Advance the simulation.

        Args:
            dt: Real seconds since the previous tick.
        """
        rng = self.rng
        self.now += dt
        if self.is_all_done:
            return
        self._active_now = self.now
        self._run_time += dt
        if self._manager:
            self._step_manager()
        boost = (1 + self.energy) * self.activity
        self.energy = max(0.0, self.energy - dt * (2 + self.energy * 0.6))
        asker = None if self._question is None else self._question[0]
        for agent in self._agents:
            if not agent.is_done and agent is not asker:
                self._tick_agent(agent, dt, boost)
        self._step_budget()
        if self.running == 0:
            self._stop_interns()
            return
        self._intern_tokens += (
            len(self._interns) * _INTERN_TOKENS_PER_SECOND * dt * boost
        )
        self._intern_calls += (
            self._intern_callers * dt * boost / _SECONDS_PER_INTERN_CALL
        )
        is_shipping = any(agent.finish_at is not None for agent in self._agents)
        for intern in self._interns:
            if is_shipping:
                if not intern.is_done:
                    intern.is_done, intern.frozen_elapsed = True, self._run_time
            elif self.now >= intern.until:
                if intern.is_done:
                    self._assign_intern(intern)
                else:
                    intern.is_done, intern.frozen_elapsed = True, self._run_time
                    intern.until = self.now + rng.uniform(1.5, 6) / boost
            elif not intern.is_done and rng.random() < dt * 0.6 * boost:
                self._assign_intern(intern, keep_time=True)

    def _stop_interns(self) -> None:
        for intern in self._interns:
            if not intern.is_done:
                intern.is_done, intern.frozen_elapsed = True, self._run_time

    @staticmethod
    def _bill(agent: Agent, gained: float) -> None:
        """Charge an agent's tokens, and its context unless it is compacting."""
        agent.tokens += gained
        if agent.compact_until is None:
            agent.context += gained

    def _tick_agent(self, agent: Agent, dt: float, boost: float) -> None:
        rng = self.rng
        hurry = 1 if agent.finish_at is None else 4
        gained = _AGENT_TOKENS_PER_SECOND * dt * boost
        self._bill(agent, gained)
        if agent.prompt is not None and self._is_waiting_for_you():
            return  # blocked on you: only the token bill runs
        agent.work += dt * boost
        if self._advance_todos(agent):
            return
        if self._step_compaction(agent) or self._step_permission(agent):
            return
        if agent.queue and rng.random() < dt * 9 * boost * hurry:
            if self._ask_permission(agent):
                return
            chunk = agent.queue.popleft()
            for line in chunk:
                self._show(agent, line)
            agent.last_active = self.now
            if chunk[0].kind in {"tool", "quip"}:
                agent.calls += 1
        elif not agent.queue:
            is_rushed = agent.finish_at is not None and self.now >= agent.finish_at
            if is_rushed:
                self._finish(agent)
            else:
                agent.idle += dt * boost * hurry
                if agent.idle >= agent.idle_target:
                    agent.idle = 0.0
                    agent.idle_target = rng.uniform(_MIN_IDLE, _MAX_IDLE)
                    self._emit(agent)
        if rng.random() < dt * 0.08:
            agent.verb = rng.choice(SPINNER_VERBS)

    def _step_compaction(self, agent: Agent) -> bool:
        """Start, hold, or end an agent's auto-compaction.

        Returns:
            Whether the agent is compacting and does nothing else this tick.
        """
        if agent.compact_until is not None:
            if self.now >= agent.compact_until:
                self._end_compaction(agent)
            return True
        if (
            agent.context >= _CONTEXT_WINDOW
            and agent.finish_at is None
            and agent.prompt is None
            and (not agent.queue or agent.queue[0][0].kind in {"tool", "quip"})
        ):
            agent.compact_until = self.now + self._aside_rng.uniform(*_COMPACT_SECONDS)
            return True
        return False

    def _is_waiting_for_you(self) -> bool:
        """Return whether permission prompts wait for you (manager mode, pre-ship)."""
        return self._manager and not self._is_ship_started

    def _step_permission(self, agent: Agent) -> bool:
        """Hold an open permission prompt, or approve it when its time is up.

        Returns:
            Whether a prompt is open and the agent does nothing else this tick.
        """
        prompt = agent.prompt
        if prompt is None:
            return False
        if self._is_waiting_for_you():
            return True  # it waits for you, and the bill runs
        if self.now >= agent.ask_until:
            agent.approved.add(prompt.argument.split()[0])
            agent.prompt = None
            return False
        span = agent.ask_until - agent.ask_from
        if prompt.cursor == 0 and self.now - agent.ask_from >= _PERMISSION_DRIFT * span:
            agent.prompt = replace(prompt, cursor=1)
        return True

    def _ask_permission(self, agent: Agent) -> bool:
        """Open a permission prompt if the next chunk is a risky or unlucky command.

        Returns:
            Whether a prompt was opened and the chunk is held back.
        """
        chunk = agent.queue[0]
        if chunk is agent.allowed:
            agent.allowed = None
            return False
        if (
            agent.is_done
            or agent.finish_at is not None
            or agent.compact_until is not None
            or len(chunk) != 1
            or chunk[0].kind != "tool"
            or chunk[0].label != "Bash"
        ):
            return False
        words = chunk[0].text.split()
        if not words or words[0] in agent.approved:
            return False
        rng = self._aside_rng
        chance = _MANAGER_PERMISSION_CHANCE if self._manager else _PERMISSION_CHANCE
        if not _is_risky(words) and rng.random() >= chance:
            return False
        options = (
            "Yes",
            f"Yes, and don't ask again for {words[0]} commands",
            "No, and tell Claude what to do differently (esc)",
        )
        agent.prompt = PermissionPrompt("Bash", chunk[0].text, options)
        agent.ask_from = self.now
        agent.ask_until = self.now + rng.uniform(*_PERMISSION_SECONDS)
        agent.is_scored = self._is_waiting_for_you()
        return True

    def _end_compaction(self, agent: Agent) -> None:
        total = len(agent.todos)
        done = agent.todos_done
        current = agent.todos[min(done, total - 1)].text
        self._show(
            agent, LogLine("note", "Conversation compacted · ctrl+o for history")
        )
        self._show(
            agent,
            LogLine(
                "result",
                f"Summary: {done} of {total} todos done; next: {current}",
                "dim",
            ),
        )
        self._compactions += 1
        agent.context = (
            self._aside_rng.uniform(*_CONTEXT_AFTER_COMPACT) * _CONTEXT_WINDOW
        )
        agent.compact_until = None
        agent.last_active = self.now

    # ---- content -------------------------------------------------------------
    def _grammar_for(self, agent: Agent) -> Grammar:
        key = (agent.scenario_key, agent.area)
        if key not in self._grammars:
            scenario = self._by_key[agent.scenario_key]
            self._grammars[key] = scenario.grammar_for(agent.area)
        return self._grammars[key]

    def _bindings(self, agent: Agent, file: str, area: str) -> dict[str, str]:
        rng = self.rng
        if self._interns:
            intern = rng.choice(self._interns).name
        else:
            intern = f"{self.intern_model}-01"
        return {
            "file": file,
            "area": area,
            "agent": agent.name,
            "intern": intern,
            "n": str(rng.choice(_NUMBERS)),
        }

    def _write_todos(self, agent: Agent) -> None:
        """Give an agent a todo list that adds up to its deadline."""
        rng = self.rng
        deadline = self._length * rng.uniform(1 - _SPEED_SPREAD, 1 + _SPEED_SPREAD)
        shares = [
            rng.uniform(*_TODO_SHARE)
            for _ in range(rng.randint(_MIN_TODOS, _MAX_TODOS))
        ]
        agent.todo_average = deadline / len(shares)
        agent.todos = self._draft_todos(
            agent, [deadline * share / sum(shares) for share in shares]
        )

    def _draft_todos(self, agent: Agent, seconds: list[float]) -> list[Todo]:
        """Draft todos, rerolling text the agent's list already has.

        Returns:
            The new todos.
        """
        rng = self.rng
        grammar = self._grammar_for(agent)
        taken = {todo.text for todo in agent.todos}
        todos: list[Todo] = []
        for amount in seconds:
            for _ in range(_REROLLS):
                text = grammar.expand(
                    "todo",
                    rng,
                    self._bindings(agent, rng.choice(agent.files), agent.area),
                    policy=self._policies[agent.name],
                )
                if text not in taken:
                    break
            taken.add(text)
            todos.append(Todo(text, amount))
        return todos

    def _advance_todos(self, agent: Agent) -> bool:
        """Complete the todos the agent's work has paid for.

        Returns:
            Whether the agent finished.
        """
        is_progressed = False
        while agent.todos_done < len(agent.todos):
            due = sum(todo.seconds for todo in agent.todos[: agent.todos_done + 1])
            if agent.work < due:
                break
            agent.todos_done += 1
            is_progressed = True
            self.events.publish(TodoDone(agent, agent.todos[agent.todos_done - 1]))
            if agent.todos_done >= len(agent.todos):
                if self.mode is RunMode.CONVERGE:
                    self._finish(agent)
                    return True
                self._creep(agent)
        if is_progressed:
            self._queue_todo_update(agent)
        return False

    def _queue_todo_update(self, agent: Agent, *, is_forced: bool = False) -> None:
        """Queue the 'Update Todos' block Claude Code prints after a check-off."""
        start = max(0, agent.todos_done - _TODOS_BEFORE)
        window = agent.todos[start : start + _TODO_WINDOW]
        rows: list[LogLine] = []
        for offset, todo in enumerate(window, start=start):
            if offset < agent.todos_done:
                rows.append(LogLine("result", f"☒ {todo.text}", "dim strike"))
            elif offset == agent.todos_done:
                rows.append(LogLine("result", f"☐ {todo.text}", "bold"))
            else:
                rows.append(LogLine("result", f"☐ {todo.text}", ""))
        header = (LogLine("tool", "", "Update Todos"),)
        queue = agent.queue
        if header in queue:
            # an older update is still waiting; replace it with the latest state
            position = queue.index(header)
            del queue[position]
            if position < len(queue) and queue[position][0].kind == "result":
                del queue[position]
        elif (
            agent.log
            and agent.log[-1] == header[0]
            and queue
            and queue[0][0].kind == "result"
        ):
            # its header is showing and its list is waiting; update the list
            queue[0] = tuple(rows)
            return
        last_tool = next(
            (line for line in reversed(agent.log) if line.kind == "tool"),
            None,
        )
        if (
            not is_forced
            and not any(chunk[0].kind == "tool" for chunk in queue)
            and last_tool == header[0]
        ):
            agent.is_todo_update_due = True  # not right after the last update
            return
        queue.append(header)
        queue.append(tuple(rows))

    def _creep(self, agent: Agent) -> None:
        rng = self.rng
        extra = rng.randint(1, _MAX_CREEP)
        average = agent.todo_average
        added = self._draft_todos(
            agent,
            [
                average * rng.uniform(1 - _CREEP_SPREAD, 1 + _CREEP_SPREAD)
                for _ in range(extra)
            ],
        )
        agent.todos.extend(added)
        noun = "thing" if extra == 1 else "things"
        self.report(
            self.orchestrator, f"scope creep: {agent.name} found {extra} more {noun}"
        )
        self.events.publish(ScopeCreep(agent, tuple(added)))

    def _emit(self, agent: Agent) -> None:
        """Queue one fake tool call, a few log lines long, for an agent."""
        rng = self.rng
        queue = agent.queue
        grammar = self._grammar_for(agent)
        file = rng.choice(agent.files)
        bindings = self._bindings(agent, file, agent.area)
        if self.pending_user and rng.random() < _USER_REPLY_CHANCE:
            text = self.pending_user.pop(0)
            queue.append((LogLine("quip", f'Re: "{text[:40]}". On it.'),))
        first_line = rng.randint(4, 220)
        for _ in range(_REROLLS):
            lines = parse_activity(
                grammar.expand(
                    "action", rng, bindings, policy=self._policies[agent.name]
                ),
                first_line,
            )
            if self._interns or all(line.label != "Task" for line in lines):
                break
        else:
            lines = _without_tasks(lines)
        queue.extend(self._chunk(as_transcript(lines)))
        if agent.is_todo_update_due:
            agent.is_todo_update_due = False
            self._queue_todo_update(agent, is_forced=True)
        if rng.random() < _QUIP_CHANCE:
            quip = grammar.expand(
                "quip", rng, bindings, policy=self._policies[agent.name]
            )
            queue.append((LogLine("quip", quip),))
            short = file.rsplit("/", 1)[-1]
            self.report(agent.name, f"{short}: {_lower_first(quip)}")

    def _chunk(self, lines: list[LogLine]) -> list[tuple[LogLine, ...]]:
        """Split a transcript into chunks: a tool alone, then its output together.

        Returns:
            The chunks, in order.
        """
        rng = self.rng
        chunks: list[tuple[LogLine, ...]] = []
        body: list[LogLine] = []
        shell = False
        is_task = False

        def close() -> None:
            if not body:
                return
            has_output = any(line.kind == "result" for line in body)
            if shell and has_output and rng.random() < _COLLAPSE_CHANCE:
                hidden = rng.randint(*_COLLAPSE_LINES)
                text = f"… +{hidden} lines (ctrl+o to expand)"
                body.append(LogLine("result", text, "dim"))
            chunks.append(tuple(body))
            body.clear()

        for line in lines:
            if line.kind in {"tool", "quip"}:
                close()
                chunks.append((line,))
                shell = line.kind == "tool" and line.label == "Bash"
                is_task = line.kind == "tool" and line.label == "Task"
            elif is_task:
                chunks.append((line,))
            else:
                body.append(line)
        close()
        return chunks

    def _finish(self, agent: Agent) -> None:
        # never end the panel on a tool line with no output, or inside a Task
        while agent.queue and agent.queue[0][0].kind not in {"tool", "quip"}:
            for line in agent.queue.popleft():
                self._show(agent, line)
        grammar = self._grammar_for(agent)
        file = self.rng.choice(agent.files)
        final = grammar.expand(
            "final",
            self.rng,
            self._bindings(agent, file, agent.area),
            policy=self._policies[agent.name],
        )
        agent.last_active = self.now
        agent.frozen_elapsed = self.elapsed(agent)
        agent.compact_until = None
        self._drop_prompt(agent, is_ignored=True)
        agent.is_done = True
        self._show(agent, LogLine("quip", final))
        self._show(agent, LogLine("done", f"✓ {agent.area} done · {agent.calls} calls"))
        self.report(agent.name, f"done. {_lower_first(final)}")
        self.events.publish(AgentFinished(agent, final))
        if self.is_converged and not self._is_converged_published:
            self._is_converged_published = True
            self.events.publish(Converged())

    def _assign_intern(self, intern: Intern, *, keep_time: bool = False) -> None:
        rng = self.rng
        scenario = rng.choice(self.scenarios)
        area = rng.choice(list(scenario.areas))
        files = [file for group in scenario.areas.values() for file in group]
        bindings = {
            "file": rng.choice(files).rsplit("/", 1)[-1],
            "area": area,
            "agent": intern.name,
            "intern": intern.name,
            "n": str(rng.choice(_NUMBERS)),
        }
        intern.task = scenario.grammar.expand(
            "intern_task", rng, bindings, policy=self._intern_policies[intern.name]
        )
        if not keep_time:
            intern.is_done = False
            intern.until = self.now + rng.uniform(2, 9)


def _without_tasks(lines: list[LogLine]) -> list[LogLine]:
    kept: list[LogLine] = []
    is_inside = False
    for line in lines:
        if line.kind in {"tool", "quip"}:
            is_inside = line.kind == "tool" and line.label == "Task"
        if not is_inside:
            kept.append(line)
    return kept


def _lower_first(text: str) -> str:
    first_word = text.split(" ", 1)[0]
    if any(char.isupper() for char in first_word[1:]) or re.match(r"I\b", text):
        return text
    return text[:1].lower() + text[1:]
