"""How many agents fit a terminal."""

from agentic_larp._draw import PANEL_MIN_HEIGHT
from agentic_larp._wall import PANEL_MIN_WIDTH

_MAX_AGENTS = 12
_CHROME_ROWS = 6
_SWARM_ROWS = 5


def fit_agents(width: int, height: int, *, has_interns: bool) -> int:
    """Choose how many lead agents fill a terminal without cramping.

    Args:
        width: Terminal columns.
        height: Terminal rows.
        has_interns: Whether the intern strip takes up rows.

    Returns:
        Between 2 and 12 agents.
    """
    columns = max(1, width // PANEL_MIN_WIDTH)
    usable = height - _CHROME_ROWS - (_SWARM_ROWS if has_interns else 0)
    rows = max(1, usable // (PANEL_MIN_HEIGHT + 2))
    return max(2, min(_MAX_AGENTS, columns * rows))
