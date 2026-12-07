"""The ``larp`` command."""

import argparse
import math
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from importlib.metadata import version
from pathlib import Path
from typing import cast

from rich.console import Console
from rich.markup import escape

from agentic_larp._errors import GrammarError, LarpError
from agentic_larp._fit import fit_agents
from agentic_larp._flow import (
    FLOW,
    STAGE_ENTRY_POINT_GROUP,
    Session,
    Stage,
    run_flow,
    stage_registry,
)
from agentic_larp._grid import Grid
from agentic_larp._keys import is_interactive
from agentic_larp._packs import (
    SCENARIOS,
    TOOLCHAINS,
    Scenario,
    default_pack_dirs,
    discover_scenarios,
    load_scenario,
)
from agentic_larp._policies import (
    POLICY_ENTRY_POINT_GROUP,
    ChoicePolicy,
    policy_registry,
)
from agentic_larp._record import Recorder, begin_recording
from agentic_larp._repo import probe_repo, repo_scenario
from agentic_larp._scaffold import ScaffoldError, write_app, write_pack
from agentic_larp._scenarios import pick_scenario
from agentic_larp._screensaver import run_screensaver
from agentic_larp._sim import RunMode, Sim, SwarmSettings
from agentic_larp._stages import LaunchStage, describe_unknown_app
from agentic_larp._wall import Wall
from agentic_larp._widgets import (
    WIDGET_ENTRY_POINT_GROUP,
    PanelWidget,
    Widget,
    widget_registry,
)
from agentic_larp.apps import APP_ENTRY_POINT_GROUP, App, app_registry
from agentic_larp.meltdown import check_ending

_NON_INTERACTIVE_AUTO = 6.0
_INTERRUPTED = 130
_BAD_PACK = 2
_BAD_FLAG = 2
_UNKNOWN_APP = 2


def _parse_speed(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value <= 0:
        message = f"must be a finite number above 0, not {text!r}"
        raise argparse.ArgumentTypeError(message)
    return value


def _parse_delay(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        message = f"must be a finite number of at least 0, not {text!r}"
        raise argparse.ArgumentTypeError(message)
    return value


def _parse_length(text: str) -> float:
    return _parse_speed(text)


def _parse_budget(text: str) -> float:
    return _parse_speed(text)


def _parse_agent_count(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        message = f"must be a whole number of at least 1, not {text!r}"
        raise argparse.ArgumentTypeError(message)
    return value


class _Warnings:
    """Print startup warnings as they happen and remember them for later."""

    def __init__(self, console: Console) -> None:
        self.console = console
        self.lines: list[str] = []

    def _record(self, text: str) -> None:
        line = f"[yellow]warning: {escape(text)}[/]"
        self.lines.append(line)
        _print_unwrapped(self.console, line)

    def plugin(self, group: str | None = None) -> Callable[[str, Exception], None]:
        kind = "plugin" if group is None else f"{group} plugin"

        def warn(name: str, error: Exception) -> None:
            self._record(f"{name}: skipped {kind} ({type(error).__name__}: {error})")

        return warn

    def pack(self, error: GrammarError) -> None:
        self._record(str(error))

    def repeat(self) -> None:
        if not self.lines:
            return
        count = len(self.lines)
        noun = "warning" if count == 1 else "warnings"
        self.console.print()
        self.console.print(
            f"[yellow]{count} {noun} at startup (the screen hid them):[/]"
        )
        for line in self.lines:
            _print_unwrapped(self.console, line)


def _find_apps(name: str, apps: Mapping[str, App]) -> list[str]:
    if name in apps:
        return [name]
    return [key for key in apps if key.casefold() == name.casefold()]


def _describe_bad_app(name: str, apps: Mapping[str, App], matches: list[str]) -> str:
    if len(matches) < 2:  # noqa: PLR2004 - zero matches is unknown, one is fine
        return describe_unknown_app(name, apps)
    options = " or ".join(escape(repr(key)) for key in matches)
    return f"[red]ambiguous app name {escape(repr(name))};[/] did you mean {options}?"


@dataclass(frozen=True, slots=True)
class _Plugins:
    apps: Mapping[str, App]
    stages: Mapping[str, Callable[[], Stage]]
    widgets: Mapping[str, Callable[[Wall], Widget | PanelWidget]]
    warn: Callable[[str, Exception], None]
    warnings: _Warnings


def _check_policy(
    parser: argparse.ArgumentParser,
    registry: Mapping[str, Callable[[], ChoicePolicy]],
    name: str,
) -> Callable[[], ChoicePolicy]:
    factory = registry.get(name)
    if factory is None:
        parser.error(
            f"argument --policy: unknown policy {name!r}; try: {', '.join(registry)}"
        )
    try:
        policy = factory()
    except Exception as err:  # noqa: BLE001 - a plugin factory may fail any way it likes
        parser.error(
            f"argument --policy: {name!r} failed to build: {type(err).__name__}: {err}"
        )
    if not callable(getattr(policy, "choose", None)):
        parser.error(f"argument --policy: {name!r} is not a choice policy")
    return factory


def _parse_grid(text: str) -> Grid:
    try:
        return Grid.parse(text)
    except LarpError as err:
        raise argparse.ArgumentTypeError(str(err)) from err


def _parse_flag(text: str) -> tuple[str, str]:
    key, separator, value = text.partition("=")
    key, value = key.strip(), value.strip()
    if not separator or not key:
        message = f"expected KEY=VALUE, not {text!r}"
        raise argparse.ArgumentTypeError(message)
    return key, value


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for ``larp``.

    Returns:
        The parser.
    """
    parser = argparse.ArgumentParser(
        prog="larp",
        description="Pretend a swarm of AI agents is building your app. Type 'ship it'. Twice.",
        epilog=(
            'examples:  larp "build me a girlfriend"   larp -s hacker   '
            'larp --play stonks   larp --then "cmatrix"'
        ),
    )
    parser.add_argument(
        "task",
        nargs="*",
        help="what the agents are 'building' (default: a random scenario)",
    )
    parser.add_argument(
        "-s",
        "--scenario",
        action="append",
        metavar="PACK",
        help="force a scenario pack; repeat to mix packs across agents",
    )
    parser.add_argument(
        "--repo",
        nargs="?",
        const=Path(),
        type=Path,
        metavar="PATH",
        help=(
            "fake work on a real project (default: the current directory); "
            "put the task before --repo or use --repo=PATH"
        ),
    )
    parser.add_argument(
        "--pack",
        action="append",
        type=Path,
        metavar="FILE",
        help="load a pack file (repeatable); see the README",
    )
    parser.add_argument(
        "--grid",
        type=_parse_grid,
        metavar="COLSxROWS",
        help="show a fixed grid of feeds and rotate a spotlight through the agents",
    )
    parser.add_argument(
        "-n",
        "--agents",
        type=_parse_agent_count,
        help="number of lead agents (default: fits your terminal)",
    )
    parser.add_argument(
        "-i",
        "--interns",
        type=int,
        default=16,
        help="number of tiny swarm agents (default 16; 0 hides them)",
    )
    parser.add_argument(
        "-a", "--app", help="app to launch after shipping (see --list), or 'none'"
    )
    parser.add_argument(
        "--then",
        metavar="CMD",
        help="shell command to run after shipping (your real app, cmatrix, ...)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--play", metavar="APP", help="skip the agents and launch an app")
    mode.add_argument(
        "--screensaver",
        action="store_true",
        help="cycle shows and their apps until a key is pressed (needs a terminal)",
    )
    mode.add_argument(
        "--new-pack",
        metavar="NAME",
        help="write a commented starter pack to ./NAME.toml and exit",
    )
    mode.add_argument(
        "--new-app",
        metavar="NAME",
        help="write a plugin package for a payoff app to ./NAME/ and exit",
    )
    parser.add_argument(
        "--no-receipt",
        action="store_false",
        dest="receipt",
        help="skip the card of totals after shipping",
    )
    parser.add_argument(
        "--record",
        type=Path,
        metavar="FILE.cast",
        help="record the run as an asciinema cast (play it with asciinema play)",
    )
    parser.add_argument(
        "--policy",
        default="random",
        metavar="NAME",
        help="how repeated lines are chosen (see --list; default random)",
    )
    parser.add_argument(
        "--flag",
        action="append",
        dest="flags",
        default=[],
        type=_parse_flag,
        metavar="KEY=VALUE",
        help=(
            "set a session flag (repeatable; a repeated key keeps its last value); "
            "--flag ending=meltdown melts the app down"
        ),
    )
    parser.add_argument(
        "--auto",
        type=_parse_delay,
        metavar="SECS",
        help="ship automatically after SECS (demo mode)",
    )
    parser.add_argument(
        "--speed",
        type=_parse_speed,
        default=1.0,
        help=(
            "how fast the agents work (default 1.0); the clock, --auto and "
            "every other timing are real seconds"
        ),
    )
    parser.add_argument(
        "--length",
        type=_parse_length,
        default=20.0,
        metavar="SECS",
        help="seconds the swarm takes to converge at speed 1 (default 20)",
    )
    parser.add_argument(
        "--forever",
        action="store_true",
        help="never converge: the agents keep finding more to do",
    )
    parser.add_argument(
        "--manager",
        action="store_true",
        help=(
            "manager mode: permission prompts wait for you (keys 1-3) and "
            "block their agent, your manager pings you (keys 1-4), and the "
            "receipt rates you"
        ),
    )
    parser.add_argument(
        "--budget",
        type=_parse_budget,
        metavar="DOLLARS",
        help="lay agents off one by one once the imaginary bill passes DOLLARS",
    )
    parser.add_argument("--lead-model", default="maestro", help="name for lead agents")
    parser.add_argument(
        "--intern-model", default="intern", help="name for swarm agents"
    )
    parser.add_argument(
        "--seed", type=int, help="random seed, for reproducible nonsense"
    )
    parser.add_argument("--list", action="store_true", help="list scenarios and apps")
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"agentic-larp {version('agentic-larp')}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run ``larp``.

    Args:
        argv: Arguments, without the program name; defaults to ``sys.argv[1:]``.

    Returns:
        The process exit code.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.screensaver:
        _refuse_ignored_flags(parser, args)
    if args.new_pack is not None or args.new_app is not None:
        _refuse_flags_a_scaffold_ignores(parser, args)
    recorder = None if args.record is None else Recorder(args.record)
    console = Console() if recorder is None else recorder.make_console()
    try:
        code = _run(parser, args, console)
    finally:
        if recorder is not None:
            recorder.close()
    if recorder is not None and recorder.has_failed:
        name = escape(str(args.record))
        _print_unwrapped(
            console,
            f"[yellow]warning: stopped recording to {name}: it could not be written[/]",
        )
    return code


def _refuse_ignored_flags(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    given = {
        "a task": bool(args.task),
        "--then": args.then is not None,
        "--app": args.app is not None,
        "--repo": args.repo is not None,
        "--grid": args.grid is not None,
        "--auto": args.auto is not None,
        "--forever": args.forever,
        "--manager": args.manager,
        "--budget": args.budget is not None,
        "--no-receipt": not args.receipt,
        "--record": args.record is not None,
    }
    ignored = [name for name, is_given in given.items() if is_given]
    if ignored:
        parser.error(f"--screensaver can't be combined with {', '.join(ignored)}")


_SCAFFOLD_IGNORED = (
    ("--list", "list"),
    ("--record", "record"),
    ("-s", "scenario"),
    ("--pack", "pack"),
    ("--repo", "repo"),
    ("--app", "app"),
    ("--then", "then"),
    ("--flag", "flags"),
    ("--auto", "auto"),
    ("--grid", "grid"),
    ("--agents", "agents"),
    ("--interns", "interns"),
    ("--no-receipt", "receipt"),
    ("--policy", "policy"),
    ("--speed", "speed"),
    ("--length", "length"),
    ("--forever", "forever"),
    ("--manager", "manager"),
    ("--budget", "budget"),
    ("--lead-model", "lead_model"),
    ("--intern-model", "intern_model"),
    ("--seed", "seed"),
)


def _refuse_flags_a_scaffold_ignores(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    flag = "--new-pack" if args.new_pack is not None else "--new-app"
    ignored = ["a task"] if args.task else []
    ignored.extend(
        option
        for option, dest in _SCAFFOLD_IGNORED
        if getattr(args, dest) != parser.get_default(dest)
    )
    if ignored:
        parser.error(f"{flag} can't be combined with {', '.join(ignored)}")


def _start_cast(console: Console, title: str, keep_out: Path | None = None) -> bool:
    problem = begin_recording(console, title, keep_out=keep_out)
    if problem is None:
        return True
    _print_unwrapped(console, problem)
    return False


def _run(  # noqa: PLR0911 - one early exit per kind of bad input, then the run
    parser: argparse.ArgumentParser, args: argparse.Namespace, console: Console
) -> int:
    if args.new_pack is not None or args.new_app is not None:
        return _run_scaffold(args, console)
    try:
        check_ending(dict(args.flags))
    except LarpError as err:
        _print_unwrapped(console, f"[red]{escape(str(err))}[/]")
        return _BAD_FLAG
    warnings = _Warnings(console)
    apps = app_registry(on_error=warnings.plugin(APP_ENTRY_POINT_GROUP))
    stages = stage_registry(on_error=warnings.plugin(STAGE_ENTRY_POINT_GROUP))
    widgets = widget_registry(on_error=warnings.plugin(WIDGET_ENTRY_POINT_GROUP))
    try:
        packs, loaded = _collect_packs(args.pack or [], warnings)
    except LarpError as err:
        _print_unwrapped(console, f"[red]{escape(str(err))}[/]")
        return _BAD_PACK
    registry = policy_registry(on_error=warnings.plugin(POLICY_ENTRY_POINT_GROUP))
    if args.list:
        if not _start_cast(console, "larp: list"):
            return _BAD_FLAG
        _print_list(console, apps, packs, registry)
        return 0
    args.policy_factory = _check_policy(parser, registry, args.policy)
    auto = args.auto
    if auto is None and not is_interactive():
        auto = _NON_INTERACTIVE_AUTO
    try:
        if args.screensaver:
            return _run_screensaver(args, console, warnings, packs, loaded)
        if args.play:
            return _run_play(args, console, apps, auto, warnings)
        return _run_show(
            args,
            console,
            auto,
            packs,
            _Plugins(apps, stages, widgets, warnings.plugin(), warnings),
        )
    except KeyboardInterrupt:
        console.print("\n[dim]ctrl-c. the agents will remember this.[/]")
        return _INTERRUPTED


def _run_scaffold(args: argparse.Namespace, console: Console) -> int:
    try:
        if args.new_pack is not None:
            written = [write_pack(args.new_pack, Path.cwd())]
        else:
            written = write_app(args.new_app, Path.cwd())
    except ScaffoldError as err:
        _print_unwrapped(console, f"[red]{escape(str(err))}[/]")
        return _BAD_FLAG
    for path in written:
        _print_unwrapped(console, f"wrote {escape(str(path))}")
    return 0


def _play_flow(
    session: Session,
    flow: tuple[str, ...],
    stages: Mapping[str, Callable[[], Stage]],
    warnings: _Warnings,
) -> int:
    try:
        return run_flow(session, flow, stages)
    except KeyboardInterrupt:
        session.console.print("\n[dim]ctrl-c. the agents will remember this.[/]")
        return _INTERRUPTED
    finally:
        warnings.repeat()


def _run_screensaver(
    args: argparse.Namespace,
    console: Console,
    warnings: _Warnings,
    packs: Mapping[str, Scenario],
    loaded: list[str],
) -> int:
    if not (is_interactive() and console.is_terminal):
        _print_unwrapped(console, "[red]--screensaver needs a terminal[/]")
        return _BAD_FLAG
    rng = random.Random(args.seed)
    try:
        if args.scenario:
            pool = [
                pick_scenario(None, key, rng, scenarios=packs) for key in args.scenario
            ]
        else:
            named = {
                key: scenario
                for key, scenario in SCENARIOS.items()
                if not scenario.abstract
            }
            named.update({key: packs[key] for key in loaded if not packs[key].abstract})
            pool = list(named.values())
    except LarpError as err:
        _print_unwrapped(console, f"[red]{escape(str(err))}[/]")
        return _BAD_PACK
    try:
        return run_screensaver(
            console,
            rng,
            speed=args.speed,
            length=args.length,
            scenarios=pool,
            agents=args.agents,
            interns=max(0, args.interns),
            lead_model=args.lead_model,
            intern_model=args.intern_model,
            flags=dict(args.flags),
            policy=args.policy_factory,
        )
    finally:
        warnings.repeat()


def _run_play(
    args: argparse.Namespace,
    console: Console,
    apps: Mapping[str, App],
    auto: float | None,
    warnings: _Warnings,
) -> int:
    matches = _find_apps(args.play, apps)
    if len(matches) != 1:
        console.print(_describe_bad_app(args.play, apps, matches))
        return _UNKNOWN_APP
    app = matches[0]
    task = " ".join(args.task) or "the thing"
    if not _start_cast(console, f"larp: {task}"):
        return _BAD_FLAG
    session = Session(
        console=console,
        task=task,
        sim=None,
        rng=random.Random(args.seed),
        app=app,
        auto=auto,
        flags=dict(args.flags),
        apps=apps,
    )
    return _play_flow(session, ("launch",), {"launch": LaunchStage}, warnings)


def _run_show(
    args: argparse.Namespace,
    console: Console,
    auto: float | None,
    packs: Mapping[str, Scenario],
    plugins: _Plugins,
) -> int:
    rng = random.Random(args.seed)
    given_task = " ".join(args.task) or None
    flags = dict(args.flags)
    try:
        if args.repo is not None:
            probe = probe_repo(args.repo)
            scenario = repo_scenario(probe)
            scenarios = [
                scenario if given_task is None else replace(scenario, task=given_task),
                *(
                    pick_scenario(given_task, key, rng, scenarios=packs)
                    for key in args.scenario or ()
                ),
            ]
            if probe.branch is not None:
                flags = {"branch": probe.branch, **flags}
        elif args.scenario:
            scenarios = [
                pick_scenario(given_task, key, rng, scenarios=packs)
                for key in args.scenario
            ]
        else:
            scenarios = [pick_scenario(given_task, None, rng, scenarios=packs)]
    except LarpError as err:
        _print_unwrapped(console, f"[red]{escape(str(err))}[/]")
        return _BAD_PACK
    name = args.app or scenarios[0].app
    matches = [] if name.casefold() == "none" else _find_apps(name, plugins.apps)
    if len(matches) != 1 and not args.then and name.casefold() != "none":
        console.print(_describe_bad_app(name, plugins.apps, matches))
        return _UNKNOWN_APP
    interns = max(0, args.interns)
    width, height = console.size
    grid = cast("Grid | None", args.grid)
    if args.agents:
        agent_count = args.agents
    elif grid:
        agent_count = grid.cells
    else:
        agent_count = fit_agents(width, height, has_interns=interns > 0)
    settings = SwarmSettings(
        agents=agent_count,
        interns=interns,
        activity=args.speed,
        lead_model=args.lead_model,
        intern_model=args.intern_model,
        policy=args.policy_factory,
        mode=RunMode.ENDLESS if args.forever else RunMode.CONVERGE,
        length=args.length,
        manager=args.manager,
        budget=args.budget,
    )
    try:
        sim = Sim(scenarios, settings, rng)
        if not _start_cast(console, f"larp: {sim.task}", args.repo):
            return _BAD_FLAG
        session = Session(
            console=console,
            task=sim.task,
            sim=sim,
            rng=rng,
            app=_pick_app(name, matches),
            then=args.then,
            auto=auto,
            grid=grid,
            flags=flags,
            pinned=frozenset(dict(args.flags)),
            apps=plugins.apps,
            widgets=plugins.widgets,
            on_error=plugins.warn,
            receipt=args.receipt,
        )
        return _play_flow(session, FLOW, plugins.stages, plugins.warnings)
    except LarpError as err:
        _print_unwrapped(console, f"[red]{escape(str(err))}[/]")
        return _BAD_PACK


def _pick_app(name: str, matches: list[str]) -> str | None:
    if name.casefold() == "none":
        return None
    return matches[0] if len(matches) == 1 else name.casefold()


def _print_unwrapped(console: Console, markup: str) -> None:
    console.print(markup, soft_wrap=True)


def _collect_packs(
    files: list[Path], warnings: _Warnings
) -> tuple[dict[str, Scenario], list[str]]:
    packs = {**TOOLCHAINS, **SCENARIOS}
    packs.update(discover_scenarios(default_pack_dirs(), on_error=warnings.pack))
    loaded: list[str] = []
    for file in files:
        scenario = load_scenario(file, packs=packs)
        packs[scenario.key] = scenario
        loaded.append(scenario.key)
    return packs, loaded


def _print_list(
    console: Console,
    apps: dict[str, App],
    packs: Mapping[str, Scenario],
    policies: Mapping[str, Callable[[], ChoicePolicy]],
) -> None:
    console.print("[bold]scenarios[/]  (picked by keywords in your task, or -s)")
    for key, scenario in packs.items():
        if scenario.abstract:
            continue
        console.print(
            f"  [cyan]{escape(key):<11}[/] {escape(scenario.task)}  "
            f"[dim]→ launches {escape(scenario.app)}[/]"
        )
    console.print("  [cyan]generic    [/] anything else you type")
    console.print("\n[bold]toolchains[/]  (abstract; extend them from a pack)")
    for key, scenario in packs.items():
        if scenario.abstract:
            console.print(f"  [cyan]{escape(key):<11}[/]")
    console.print("\n[bold]policies[/]  (--policy NAME)")
    for name in policies:
        console.print(f"  [cyan]{escape(name):<11}[/]")
    console.print("\n[bold]apps[/]  (--app NAME or --play NAME)")
    for name, app in apps.items():
        console.print(f"  [cyan]{escape(name):<11}[/] {escape(app.description)}")
