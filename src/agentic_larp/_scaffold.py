"""Starting points for your own content: ``larp --new-pack`` and ``--new-app``.

The templates are plain strings in this module, so they ship in the wheel with
the code and need no package-data configuration. ``@NAME@`` and ``@MODULE@``
mark where the name goes.
"""

import keyword
import re
import shutil
import sys
from pathlib import Path

from agentic_larp._errors import LarpError

_NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
# sys.stdlib_module_names leaves out the test packages: "test" would shadow the
# stdlib's, and "tests" collides with the plugin's own tests/ folder.
_TAKEN_MODULES = frozenset({"agentic_larp", "rich", "test", "tests"})

_PACK = """\
# @NAME@: a starter pack for agentic-larp.
#
# Try it:   larp --pack ./@NAME@.toml -s @NAME@
# Docs:     docs/packs.md in the agentic-larp repository
#
# To load it every time, move it to ~/.config/agentic-larp/packs/.
# The base grammar (edits, builds that fail and recover, greps, ...) is built
# in; a pack mostly brings vocabulary.

[pack]
key = "@NAME@"                    # the name for -s
# extends = "python"              # optional: real build and test commands (cpp, rust, ...)
task = "build me a @NAME@"        # shown in the header
keywords = ["@NAME@"]             # a task containing one of these picks this pack
app = "deploy"                    # launched after shipping (see larp --list)

[areas]                           # one agent per area, dealt in order
core = ["main.py", "engine.py"]
tests = ["test_main.py"]
docs = ["README.md", "CHANGELOG.md"]

[rules]                           # your vocabulary; the base does the rest
word = ["widget", "gadget", "gizmo", "doohickey"]
code = ["#word# = #n#", "import #word#"]
command = ["pytest -q", "make @NAME@"]
quip = [
  "Works on my machine.",
  "#word.capitalize# refactored.",
  { text = "A rare quip.", weight = 0.2 },
]
final = ["@NAME@ shipped."]
"""

_APP_PROJECT = """\
[project]
name = "@NAME@"
version = "0.1.0"
description = "A payoff app for agentic-larp."
readme = "README.md"
requires-python = ">=3.11"
dependencies = ["agentic-larp>=0.1"]

[project.entry-points."agentic_larp.apps"]
@NAME@ = "@MODULE@:APP"

[build-system]
requires = ["uv_build>=0.13.4,<0.14"]
build-backend = "uv_build"
"""

_APP_README = """\
# @NAME@

A payoff app for [agentic-larp](https://pypi.org/project/agentic-larp/): what
launches after the agents ship.

    uv pip install -e .
    larp --play @NAME@

The app lives in `src/@MODULE@/__init__.py`: a screen with `render`, `on_key`
and `tick`, driven by `run_loop`, and registered under the `agentic_larp.apps`
entry-point group in `pyproject.toml`. Press esc to leave.
"""

_APP_MODULE = '''\
"""@NAME@: a payoff app for agentic-larp."""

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


APP = App(name="@NAME@", description="Counts the seconds since you shipped.", run=run)
'''

_APP_TEST = '''\
"""Play the app the way demo mode does, with no keys pressed."""

import io

from rich.console import Console

from agentic_larp.apps import AppContext

from @MODULE@ import APP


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
    assert APP.name == "@NAME@"
'''


class ScaffoldError(LarpError):
    """A name is not valid, or what would be written already exists."""


def _check_name(name: str) -> None:
    if _NAME.fullmatch(name) is None:
        message = (
            f"{name!r} is not a valid name: use lowercase letters, digits and "
            "single dashes, starting with a letter"
        )
        raise ScaffoldError(message)


def _check_app_name(name: str) -> None:
    _check_name(name)
    module = name.replace("-", "_")
    if (
        keyword.iskeyword(module)
        or module in sys.stdlib_module_names
        or module in _TAKEN_MODULES
    ):
        message = (
            f"{name!r} is not a valid name: it would shadow a Python keyword "
            "or an importable module"
        )
        raise ScaffoldError(message)


def _fill(template: str, name: str) -> str:
    module = name.replace("-", "_")
    return template.replace("@MODULE@", module).replace("@NAME@", name)


def write_pack(name: str, directory: Path) -> Path:
    """Write a commented starter pack, ``NAME.toml``, into a directory.

    Args:
        name: The pack key.
        directory: Where to write it.

    Returns:
        The file written.

    Raises:
        ScaffoldError: If the name is not valid or the file already exists;
            nothing is written.
    """
    _check_name(name)
    path = directory / f"{name}.toml"
    created = False
    try:
        with path.open("x", encoding="utf-8") as file:
            created = True
            file.write(_fill(_PACK, name))
    except FileExistsError as err:
        message = f"{path} already exists; not overwriting it"
        raise ScaffoldError(message) from err
    except OSError as err:
        if created:
            path.unlink(missing_ok=True)
        message = f"can't write {path}: {err.strerror or err}"
        raise ScaffoldError(message) from err
    return path


def write_app(name: str, directory: Path) -> list[Path]:
    """Write a plugin package for a payoff app into ``directory/NAME``.

    Args:
        name: The app name, also the project name.
        directory: Where to create the package directory.

    Returns:
        The files written.

    Raises:
        ScaffoldError: If the name is not valid or the directory already
            exists; nothing is written.
    """
    _check_app_name(name)
    root = directory / name
    try:
        root.mkdir()
    except FileExistsError as err:
        message = f"{root} already exists; not touching it"
        raise ScaffoldError(message) from err
    except OSError as err:
        message = f"can't write {root}: {err.strerror or err}"
        raise ScaffoldError(message) from err
    module = name.replace("-", "_")
    files = {
        root / "pyproject.toml": _APP_PROJECT,
        root / "README.md": _APP_README,
        root / "src" / module / "__init__.py": _APP_MODULE,
        root / "tests" / f"test_{module}.py": _APP_TEST,
    }
    try:
        for path, template in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as file:
                file.write(_fill(template, name))
    except OSError as err:
        shutil.rmtree(root, ignore_errors=True)
        message = f"can't write {root}: {err.strerror or err}"
        raise ScaffoldError(message) from err
    return list(files)
