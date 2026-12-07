"""A service mesh grows from one monolith to 400 services for one user."""

import random
from collections import deque

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.text import Text

from agentic_larp.apps._base import App, AppContext
from agentic_larp.apps._flow import BREAK_AT, BREAK_SECONDS, push_feed
from agentic_larp.meltdown import Meltdown, is_doomed, play

BORDER = "#4a8a7a"
TEAL = "#5fd3b3"
GOLD = "#ffd24a"
SERVICE_NAMES = (
    "auth",
    "billing",
    "invoice",
    "notify",
    "cart",
    "search",
    "avatar",
    "cookie-banner",
    "feature-flag",
    "sidecar",
    "healthcheck",
    "left-pad",
    "yaml-linter",
    "tracing",
    "config",
    "retry",
)
EVENTS = (
    "pod {s} restarted (reason: vibes)",
    "{s} calls {s2} calls {s} (cycle detected, shipping anyway)",
    "latency p99: {n} ms (it was 4 ms)",
    "{s} needs 3 replicas to say hello",
    "mTLS handshake with {s}: ok, nobody knows why",
    "on-call paged for {s}. on-call is also {s}",
)
FAIL_ERRORS = (
    "cascading failure: auth -> billing -> auth -> ...",
    "circuit breaker open on 399 of 400 services",
    "service discovery: who is anyone",
    "the dashboard for the dashboards is down",
    "on-call: also a service, also down",
)
MELTDOWN = Meltdown(
    errors=FAIL_ERRORS, reveal="jk. it was one service. it was always one service."
)
_TARGET_SERVICES = 400
_GROW_SECONDS = 40.0  # seconds from the monolith to 400 services
_FEED_LENGTH = 6
_EVENT_RATE = 3.0
_MAX_NODES = 120
_BASE_LATENCY = 4
_LATENCY_PER_SERVICE = 6
_MAX_EVENT_N = 9000
_FAIL_LINES = (
    "{s} timed out waiting for {s2}",
    "{s} retried {s2} 9000 times",
    "cascading failure: {s} took {s2} down with it",
    "all 400 pods restarted (reason: vibes)",
)


class ServiceMeshScreen:
    """A service count, a node map and an incident feed, all for one user."""

    def __init__(self, context: AppContext, rng: random.Random | None = None) -> None:
        self.context = context
        self.doomed = is_doomed(context)
        self.rng = rng or context.rng
        self.clock = 0.0  # growth clock: real time, plus a second per key
        self.elapsed = 0.0
        self.broken_at: float | None = None
        self.next_line = 0.0
        self.fail_lines = list(_FAIL_LINES)
        self.feed: deque[tuple[str, str]] = deque(maxlen=_FEED_LENGTH)
        push_feed(self.feed, TEAL, "monolith.war: 1 service, 1 user, no problems")

    @property
    def has_broken(self) -> bool:
        """Return whether the mesh has started to fall over."""
        return self.broken_at is not None

    def on_key(self, key: str) -> bool:
        """Split another service off, or leave.

        Args:
            key: A key name.

        Returns:
            ``False`` on escape.
        """
        if key == "esc":
            return False
        if not self.has_broken:
            self.clock += 1.0
            push_feed(self.feed, TEAL, f"split {self.rng.choice(SERVICE_NAMES)} off")
        return True

    @property
    def services(self) -> int:
        """Return how many services exist now."""
        progress = min(1.0, self.clock / _GROW_SECONDS)
        return max(1, round(progress * _TARGET_SERVICES))

    def tick(self, dt: float) -> bool:
        """Grow the mesh, raise incidents, and (when failing) cascade.

        Args:
            dt: Real seconds since the last frame.

        Returns:
            ``False`` once a failing mesh has finished falling over.
        """
        self.elapsed += dt
        if self.doomed and self.broken_at is None and self.elapsed >= BREAK_AT:
            self.broken_at = self.next_line = self.elapsed
        if self.broken_at is not None:
            if self.elapsed >= self.next_line and self.fail_lines:
                self.next_line = self.elapsed + BREAK_SECONDS / len(_FAIL_LINES)
                template = self.fail_lines.pop(0)
                line = template.format(
                    s=self.rng.choice(SERVICE_NAMES),
                    s2=self.rng.choice(SERVICE_NAMES),
                )
                push_feed(self.feed, "bold red", line)
            return self.elapsed - self.broken_at < BREAK_SECONDS
        self.clock += dt
        if self.rng.random() < dt * _EVENT_RATE:
            template = self.rng.choice(EVENTS)
            line = template.format(
                s=self.rng.choice(SERVICE_NAMES),
                s2=self.rng.choice(SERVICE_NAMES),
                n=self.rng.randint(_BASE_LATENCY, _MAX_EVENT_N),
            )
            push_feed(self.feed, "dim", line)
        return True

    def _map(self, width: int) -> Text:
        nodes = min(self.services, _MAX_NODES, max(1, width - 4))
        glyphs = Text()
        glyphs.append("◉", style=f"bold {GOLD}")
        glyphs.append("●" * (nodes - 1), style="red" if self.has_broken else TEAL)
        return glyphs

    def render(self) -> RenderableType:
        """Draw the counts, node map and incident feed.

        Returns:
            The frame.
        """
        width = self.context.console.size.width
        services = self.services
        latency = _BASE_LATENCY + services * _LATENCY_PER_SERVICE
        counts = Text.assemble(
            (f"{services} services serving 1 user", f"bold {TEAL}"),
            (f"   p99 {latency} ms", "dim"),
        )
        border = "red" if self.has_broken else BORDER
        return Group(
            Text.assemble(("🕸  ", ""), (self.context.task, "bold")),
            Panel(counts, title="mesh", title_align="left", border_style=border),
            Panel(
                self._map(width),
                title="topology",
                title_align="left",
                border_style=border,
            ),
            Panel(
                Text("\n").join(Text(line, style=style) for style, line in self.feed),
                title="incidents",
                title_align="left",
                border_style=border,
                height=_FEED_LENGTH + 2,
            ),
            Text("any key: split a service · esc: back to the monolith", "dim"),
        )


def run(context: AppContext) -> None:
    """Launch the service mesh.

    Args:
        context: The app's context.
    """
    play(
        context,
        ServiceMeshScreen(context),
        MELTDOWN,
        success=(
            f"[bold {TEAL}]{_TARGET_SERVICES} services serving 1 user[/]. "
            "[dim]the user is you. you are on call.[/]"
        ),
        failure="the monolith is a distant memory. so is the user.",
    )


APP = App("servicemesh", "a monolith splits into 400 services for 1 user", run)
