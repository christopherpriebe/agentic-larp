"""hello: a payoff app for agentic-larp."""

from rich.align import Align
from rich.text import Text

from agentic_larp.apps import App, AppContext, Screen, run_loop


class Greeter:
    """A screen that counts the seconds since the agents shipped."""

    def __init__(self, task: str) -> None:
        self.task = task
        self.seconds = 0.0

    def render(self) -> Align:
        """Build the current frame.

        Returns:
            The message, centered on the screen.
        """
        text = Text(f"{self.task}: shipped {self.seconds:.0f}s ago. esc leaves.")
        return Align.center(text, vertical="middle")

    def on_key(self, key: str) -> bool:
        """Handle a keypress.

        Args:
            key: The key's name, such as "x" or "esc".

        Returns:
            False to exit, which esc does.
        """
        return key != "esc"

    def tick(self, dt: float) -> bool:
        """Advance the clock.

        Args:
            dt: Real seconds since the last tick.

        Returns:
            True to keep running.
        """
        self.seconds += dt
        return True


def run(context: AppContext) -> None:
    """Launch the app; run_loop stops it early when context.auto is set."""
    screen: Screen = Greeter(context.task)
    run_loop(context, screen)


APP = App(name="hello", description="Counts the seconds since you shipped.", run=run)
