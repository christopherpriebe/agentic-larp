"""The unit of fake agent output."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class LogLine:
    """One line in an agent's panel.

    Attributes:
        kind: ``"tool"``, ``"diff"``, ``"result"``, ``"quip"``, ``"note"``, or ``"done"``.
        text: The tool argument, code, or message.
        label: The tool name, the diff sign, or the result style. Results may
            also carry the semantic labels ``sub``, ``more``, and ``summary``,
            which are not Rich styles; plugin renderers should handle them.
        number: The line number of a diff line.
    """

    kind: Literal["tool", "diff", "result", "quip", "note", "done"]
    text: str
    label: str = ""
    number: int = 0
