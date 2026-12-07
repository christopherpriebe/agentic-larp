"""An eval leaderboard where your model scores 104% on every benchmark."""

import random
from collections import deque

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from agentic_larp.apps._base import App, AppContext
from agentic_larp.apps._flow import BREAK_AT, BREAK_SECONDS, push_feed
from agentic_larp.meltdown import Meltdown, is_doomed, play

BORDER = "#5a7a9a"
GOLD = "#ffd24a"
BENCHMARKS = (
    "MMLU-Pro",
    "HumanEval+",
    "GPQA Diamond",
    "SWE-bench Verified",
    "ARC-AGI",
    "Humanity's Last Exam",
    "vibes-bench",
)
RIVALS = (
    "GPT-9 Turbo",
    "Claude Opus 12",
    "Gemini Ultra Max",
    "Llama 40B-Instruct",
    "DeepSeek-R7",
)
FAIL_ERRORS = (
    "test set contaminated",
    "benchmark answers found in the training data",
    "score 104% -> 3% (held-out set)",
    "reviewer 2 has read the paper",
    "leaderboard: submission withdrawn",
)
MELTDOWN = Meltdown(
    errors=FAIL_ERRORS, reveal="jk. the held-out set was held out of nothing."
)
YOUR_MODEL = "your model"
YOUR_SCORE = 104.0
_CLIMB_SECONDS = 4.0  # seconds a benchmark takes to count up
_STAGGER_SECONDS = 1.5  # delay between benchmarks starting their climb
_MIN_RIVAL = 48.0
_MAX_RIVAL = 93.0
_RIVAL_DRIFT = 0.6
_REFRESH_EVERY = 0.4
_FEED_LENGTH = 4
_FAIL_LINES = (
    "the test set leaked into the training data",
    "benchmark answers found in the weights",
    "held-out score: 3%",
    "submission withdrawn",
)


class LeaderboardScreen:
    """A ranked table per benchmark with your model counting up to 104%."""

    def __init__(self, context: AppContext, rng: random.Random | None = None) -> None:
        self.context = context
        self.doomed = is_doomed(context)
        self.rng = rng or context.rng
        self.clock = 0.0
        self.next_refresh = 0.0
        self.broken_at: float | None = None
        self.next_line = 0.0
        self.fail_lines = list(_FAIL_LINES)
        self.feed: deque[tuple[str, str]] = deque(maxlen=_FEED_LENGTH)
        self.rivals = {
            name: self.rng.uniform(_MIN_RIVAL, _MAX_RIVAL) for name in RIVALS
        }

    @property
    def has_broken(self) -> bool:
        """Return whether the test set has leaked."""
        return self.broken_at is not None

    def on_key(self, key: str) -> bool:
        """Leave the leaderboard.

        Args:
            key: A key name.

        Returns:
            ``False`` on escape.
        """
        return key != "esc"

    def tick(self, dt: float) -> bool:
        """Count your score up, jiggle everyone else's, and (when failing) leak.

        Args:
            dt: Real seconds since the last frame.

        Returns:
            ``False`` once a failing leaderboard has finished collapsing.
        """
        self.clock += dt
        if self.doomed and self.broken_at is None and self.clock >= BREAK_AT:
            self.broken_at = self.next_line = self.clock
        if self.broken_at is not None:
            if self.clock >= self.next_line and self.fail_lines:
                self.next_line = self.clock + BREAK_SECONDS / len(_FAIL_LINES)
                push_feed(self.feed, "bold red", self.fail_lines.pop(0))
            return self.clock - self.broken_at < BREAK_SECONDS
        if self.clock >= self.next_refresh:
            self.next_refresh = self.clock + _REFRESH_EVERY
            for name, score in self.rivals.items():
                moved = score + self.rng.uniform(-_RIVAL_DRIFT, _RIVAL_DRIFT)
                self.rivals[name] = min(_MAX_RIVAL, max(_MIN_RIVAL, moved))
        return True

    def _your_score(self, index: int) -> float:
        started = index * _STAGGER_SECONDS
        progress = min(1.0, max(0.0, (self.clock - started) / _CLIMB_SECONDS))
        score = YOUR_SCORE * progress
        if self.broken_at is not None:
            lost = min(1.0, (self.clock - self.broken_at) / BREAK_SECONDS)
            return score * (1 - lost) + 3.0 * lost
        return score

    def _is_done(self) -> bool:
        last = len(BENCHMARKS) - 1
        return self._your_score(last) >= YOUR_SCORE

    def render(self) -> RenderableType:
        """Draw the standings, sorted by current score.

        Returns:
            The frame.
        """
        rows = [(YOUR_MODEL, self._your_score(0)), *self.rivals.items()]
        rows.sort(key=lambda row: row[1], reverse=True)
        table = Table.grid(padding=(0, 2))
        table.add_column(justify="right", style="dim")
        table.add_column()
        table.add_column(justify="right")
        for rank, (name, score) in enumerate(rows, start=1):
            is_yours = name == YOUR_MODEL
            style = f"bold {GOLD}" if is_yours else ""
            table.add_row(
                f"#{rank}", Text(name, style=style), Text(f"{score:.1f}%", style=style)
            )
        bench = Table.grid(padding=(0, 2))
        bench.add_column()
        bench.add_column(justify="right")
        for index, name in enumerate(BENCHMARKS):
            bench.add_row(name, Text(f"{self._your_score(index):.0f}%", style=GOLD))
        if self.has_broken:
            status = Text("\n").join(
                Text(line, style=style) for style, line in self.feed
            )
        elif self._is_done():
            status = Text(
                "state of the art on every benchmark. footnotes: none (yet)",
                style="dim",
            )
        else:
            status = Text("evaluating...", style="dim")
        border = "red" if self.has_broken else BORDER
        return Group(
            Text.assemble(("🏆 ", ""), (self.context.task, "bold")),
            Panel(table, title="overall", title_align="left", border_style=border),
            Panel(
                bench,
                title=f"{YOUR_MODEL}, per benchmark",
                title_align="left",
                border_style=border,
            ),
            status,
            Text("esc: close the leaderboard", style="dim"),
        )


def run(context: AppContext) -> None:
    """Launch the leaderboard.

    Args:
        context: The app's context.
    """
    play(
        context,
        LeaderboardScreen(context),
        MELTDOWN,
        success=(
            f"[bold {GOLD}]{YOUR_MODEL}[/] scored 104% on every benchmark. "
            "[dim]the benchmarks have been asked to be harder.[/]"
        ),
        failure="the benchmark was in the training data. it is also in your résumé.",
    )


APP = App(
    "leaderboard", "an eval leaderboard where your model scores 104% on everything", run
)
