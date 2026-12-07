"""Drawing helpers shared by the wall and its widgets."""

import math
import re
from collections.abc import Iterator

from rich.console import Console, ConsoleOptions
from rich.text import Text

from agentic_larp._log import LogLine
from agentic_larp._sim import AgentView, PermissionPrompt

SPINNER = "·✢✳✶✻✽✻✶✳✢"
ACCENT = "#e8875b"
BORDER = "#3a4a5a"
_DIFF_STYLES = {"-": "white on #7a1f1f", "+": "white on #1f6b2c"}
PANEL_MIN_HEIGHT = 7
_WARN_BELOW = 0.2
_RESULT_STYLE_ALIASES = {"sub": "", "more": "dim", "summary": "dim"}


def spinner(now: float, offset: float = 0.0) -> str:
    """Return the spinner frame for a moment in time.

    Args:
        now: Seconds since start.
        offset: Phase shift, so neighbouring spinners don't move in lockstep.

    Returns:
        One character.
    """
    return SPINNER[int((now + offset) * 10) % len(SPINNER)]


_TOOL_NAMES = {"Edit": "Update", "Grep": "Search", "WebSearch": "Web Search"}


_MCP_TOOL = re.compile(r"mcp__(?P<server>\w+?)__(?P<tool>\w+)")


def _tool_argument(entry: LogLine) -> str:
    if entry.label == "Grep":
        return f'pattern: "{entry.text}"'
    if entry.label == "WebSearch":
        return f'"{entry.text}"'
    return entry.text


def render_entry(
    entry: LogLine, width: int, *, continued: bool = False, failed: bool = False
) -> Text:
    """Render one log line at exactly the given width.

    Args:
        entry: A line from an agent's log.
        width: Cells available.
        continued: Whether a result follows other output, so it hangs under
            the first line instead of getting its own ``⎿`` marker.
        failed: Whether a tool call's bullet is red because it failed.

    Returns:
        A single, padded line.
    """
    if entry.kind == "tool":
        name = _TOOL_NAMES.get(entry.label, entry.label)
        mcp = _MCP_TOOL.fullmatch(entry.label)
        if mcp:
            name = f"{mcp['server']} - {mcp['tool']} (MCP)"
        line = Text.assemble(("● ", "red" if failed else "green"), (name, "bold"))
        if entry.text:
            line.append("(", style="dim")
            line.append(_tool_argument(entry))
            line.append(")", style="dim")
    elif entry.kind == "diff":
        line = Text(
            f"     {entry.number:>4} {entry.label} {entry.text}",
            style=_DIFF_STYLES.get(entry.label, "dim"),
        )
    elif entry.kind == "result":
        is_continued = continued and entry.label != "summary"
        prefix = "     " if is_continued else "  ⎿  "
        style = _RESULT_STYLE_ALIASES.get(entry.label, entry.label)
        line = Text.assemble((prefix, "dim"), (entry.text, style))
    elif entry.kind == "done":
        line = Text(entry.text, style="bold green")
    elif entry.kind == "note":
        line = Text.assemble(("✻ ", "dim"), (entry.text, "dim"))
    else:
        line = Text.assemble(("● ", "white"), entry.text)
    line.no_wrap = True
    line.truncate(width, overflow="ellipsis", pad=True)
    return line


def _has_failed(entries: list[LogLine], index: int) -> bool:
    for entry in entries[index + 1 :]:
        if entry.kind in {"tool", "quip", "note", "done"}:
            return False
        if entry.kind == "result" and entry.label == "red":
            return True
    return False


def _is_turn(entry: LogLine) -> bool:
    return entry.kind in {"tool", "quip", "note", "done"}


def _prompt_rows(prompt: PermissionPrompt, width: int) -> list[Text]:
    rows = [Text(f" Allow {prompt.tool}({prompt.argument})?", style="bold")]
    for index, option in enumerate(prompt.options):
        picked = index == prompt.cursor
        marker = "❯ " if picked else "  "
        rows.append(
            Text(
                f" {marker}{index + 1}. {option}",
                style=ACCENT if picked else "dim",
            )
        )
    for row in rows:
        row.no_wrap = True
        row.truncate(width, overflow="ellipsis", pad=True)
    return rows


def _fit_prompt(rows: list[Text], height: int) -> list[Text]:
    """Keep the question, then the highlighted option, then the rest as space allows.

    Returns:
        At most ``height`` rows, in their original order.
    """
    if len(rows) <= height:
        return rows
    picked = next((row for row in rows[1:] if row.plain.startswith(" ❯")), rows[1])
    keep = [rows[0], picked]
    keep.extend(row for row in rows[1:] if row is not picked)
    wanted = {id(row) for row in keep[: max(height, 0)]}
    return [row for row in rows if id(row) in wanted]


class AgentBody:
    """The tail of an agent's log, fitted to its panel like a transcript."""

    def __init__(self, agent: AgentView) -> None:
        self.agent = agent

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> Iterator[Text]:
        height = options.height or PANEL_MIN_HEIGHT
        agent = self.agent
        warn = (
            not agent.is_done
            and not agent.is_compacting
            and agent.permission is None
            and agent.finish_at is None
            and agent.context_left < _WARN_BELOW
        )
        prompt = agent.permission
        prompt_rows = (
            _fit_prompt(_prompt_rows(prompt, options.max_width), height)
            if prompt is not None
            else []
        )
        # the prompt wins over the warning, and both win over log lines
        warn = warn and height - len(prompt_rows) >= 1
        height = max(0, height - len(prompt_rows) - (1 if warn else 0))
        log = list(self.agent.log)
        rows: list[Text] = []
        for index in range(len(log)):
            entry = log[index]
            previous = log[index - 1] if index else None
            if _is_turn(entry) and index:
                rows.append(Text(""))
            rows.append(
                render_entry(
                    entry,
                    options.max_width,
                    continued=entry.kind == "result"
                    and previous is not None
                    and previous.kind in {"result", "diff"},
                    failed=entry.kind == "tool" and _has_failed(log, index),
                )
            )
        rows = rows[-height:] if height else []
        if rows and len(rows) == height and not rows[0].plain.strip():
            rows = [*rows[1:], Text("")]
        lines = [Text("")] * (height - len(rows)) + rows
        lines.extend(prompt_rows)
        if warn:
            percent = math.floor(agent.context_left * 100)
            label = f"Context left until auto-compact: {percent}%"
            lines.append(
                Text(label.rjust(options.max_width), style="dim", no_wrap=True)
            )
        yield Text("\n", no_wrap=True).join(lines)
