"""Record everything larp writes to the console as an asciinema v2 cast."""

import json
import sys
import time
from pathlib import Path
from typing import IO, Any, TextIO, cast

from rich.console import Console
from rich.markup import escape


class _Tee:
    """A stream that passes everything to the real one and tells the recorder."""

    def __init__(self, real: IO[str], recorder: "Recorder") -> None:
        self._real = real
        self.recorder = recorder

    def write(self, text: str) -> int:
        written = self._real.write(text)
        self.recorder.add(text)
        return written

    def flush(self) -> None:
        self._real.flush()

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - mirrors whatever the real stream offers
        return getattr(self._real, name)


class Recorder:
    """Write an asciinema v2 cast file as a console draws.

    The file is created by :meth:`begin`, once the run's arguments have been
    checked; events written before that wait in memory. The file is never
    overwritten.

    Args:
        path: The cast file to create.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.has_failed = False
        self._file: IO[str] | None = None
        self._started = time.monotonic()
        self._console: Console | None = None
        self._pending: list[tuple[float, str]] = []
        self._is_closed = False

    def make_console(self) -> Console:
        """Build the console whose output is recorded.

        Returns:
            A console writing to standard output through the recorder.
        """
        self._console = Console(file=cast("TextIO", _Tee(sys.stdout, self)))
        return self._console

    def begin(self, title: str, *, keep_out: Path | None = None) -> str | None:
        """Create the file, write the header and the events waiting for it.

        Args:
            title: What the recording is called.
            keep_out: A directory the cast must not be inside, or ``None``.

        Returns:
            Console markup describing why the cast can't be made, or ``None``.
        """
        if self._file is not None or self._is_closed:
            return None
        name = escape(str(self.path))
        if keep_out is not None and self.path.resolve().is_relative_to(
            keep_out.resolve()
        ):
            return f"[red]can't record {name}: it is inside --repo[/]"
        try:
            self._file = self.path.open("x", encoding="utf-8", errors="replace")
        except FileExistsError:
            return f"[red]can't record {name}: it already exists[/]"
        except OSError as err:
            reason = err.strerror or str(err)
            return f"[red]can't record {name}: {escape(reason)}[/]"
        width, height = (80, 24) if self._console is None else self._console.size
        header = {"version": 2, "width": width, "height": height, "title": title}
        self._write(json.dumps(header, ensure_ascii=False) + "\n")
        for at, text in self._pending:
            self._write_event(at, text)
        self._pending.clear()
        return None

    def add(self, text: str) -> None:
        """Record one write to the console.

        Args:
            text: Exactly what was written.
        """
        if not text or self._is_closed or self.has_failed:
            return
        at = time.monotonic() - self._started
        if self._file is not None:
            self._write_event(at, text)
        else:
            self._pending.append((at, text))

    def close(self) -> None:
        """Finish the file; safe to call more than once."""
        if self._is_closed:
            return
        self._is_closed = True
        self._pending.clear()
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                self.has_failed = True

    def _write_event(self, at: float, text: str) -> None:
        event = json.dumps([float(at), "o", text], ensure_ascii=False)
        self._write(event + "\n")

    def _write(self, line: str) -> None:
        if self._file is None or self.has_failed:
            return
        try:
            self._file.write(line)
            self._file.flush()
        except OSError:
            self.has_failed = True
            self._pending.clear()


def begin_recording(
    console: Console, title: str, *, keep_out: Path | None = None
) -> str | None:
    """Start the cast if this console is being recorded.

    Args:
        console: The run's console.
        title: What the recording is called.
        keep_out: A directory the cast must not be inside, or ``None``.

    Returns:
        Console markup describing why the cast can't be made, or ``None``.
    """
    stream = console.file
    if isinstance(stream, _Tee):
        return stream.recorder.begin(title, keep_out=keep_out)
    return None
