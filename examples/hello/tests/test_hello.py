"""Play the app the way demo mode does, with no keys pressed."""

import io

from rich.console import Console

from agentic_larp.apps import AppContext

from hello import APP


class NoKeys:
    """A key source that never has a key to report."""

    def read(self) -> list[str]:
        """Return no keys."""
        return []


def test_the_app_runs_in_demo_mode_and_leaves_by_itself() -> None:
    """Play for a moment; auto ends it, so a hang fails the test."""
    console = Console(file=io.StringIO(), force_terminal=True, width=60, height=10)
    context = AppContext(
        console=console, task="the thing", auto=0.2, fps=50, keys=NoKeys()
    )
    APP.run(context)
    assert APP.name == "hello"
