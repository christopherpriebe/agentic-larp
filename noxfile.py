"""Nox sessions for linting, type checking, and testing.

Run ``nox`` for the default sessions, ``nox -l`` to list all sessions, and
``nox -s <name>`` to run one.
"""

import os
import re
import shutil
import tomllib
from pathlib import Path

import nox

nox.options.default_venv_backend = "uv"
nox.options.reuse_venv = "yes"
nox.options.error_on_external_run = True
nox.options.sessions = [
    "lint",
    "typecheck",
    "tests",
    "examples",
    "coverage",
]

ROOT = Path(__file__).parent
EXAMPLES = ROOT / "examples"
# A new example also needs its `src` added to ty's `extra-paths` in pyproject.toml.
PYTHON_VERSIONS = ["3.11", "3.12", "3.13", "3.14", "3.15"]
DEFAULT_PYTHON = PYTHON_VERSIONS[0]
BASE_BRANCH = "dev"
WORK_BRANCH_PREFIX = "dev-"
RUNS_DIR = ROOT / ".claude" / "runs"
AUTOPILOT_SETTINGS = ROOT / ".claude" / "settings.autopilot.json"
GATE_PATHS = (
    "noxfile.py",
    "pyproject.toml",
    ".pre-commit-config.yaml",
    "CLAUDE.md",
    ".claude/",
    ".github/",
)
SKIP_MARKER = re.compile(r"^\+.*\b(skip|skipif|xfail|importorskip)\b")


def _sync(session: nox.Session, *groups: str) -> None:
    """Install the locked project and the given dependency groups.

    Args:
        session: The session whose virtualenv is synced.
        *groups: Dependency groups from ``pyproject.toml`` to install.
    """
    session.run_install(
        "uv",
        "sync",
        "--locked",
        "--no-default-groups",
        *(f"--group={group}" for group in groups),
        f"--python={session.virtualenv.location}",
        env={"UV_PROJECT_ENVIRONMENT": session.virtualenv.location},
        external=True,
    )


@nox.session(python=DEFAULT_PYTHON)
def lint(session: nox.Session) -> None:
    """Check formatting and lint rules with ruff."""
    session.run_install(
        "uv",
        "sync",
        "--locked",
        "--only-group=lint",
        f"--python={session.virtualenv.location}",
        env={"UV_PROJECT_ENVIRONMENT": session.virtualenv.location},
        external=True,
    )
    session.run("ruff", "format", "--check", ".")
    session.run("ruff", "check", ".")


@nox.session(python=DEFAULT_PYTHON)
def typecheck(session: nox.Session) -> None:
    """Type check with ty against every supported Python version."""
    _sync(session, "typecheck")
    for version in PYTHON_VERSIONS:
        session.log(f"ty: Python {version}")
        session.run("ty", "check", f"--python-version={version}")


@nox.session(python=PYTHON_VERSIONS)
def tests(session: nox.Session) -> None:
    """Run the test suite in parallel with coverage."""
    _sync(session, "test")
    session.run(
        "pytest",
        "--cov",
        "--cov-report=",
        *session.posargs,
        env={"COVERAGE_FILE": str(ROOT / f".coverage.{session.python}")},
    )


@nox.session(python=DEFAULT_PYTHON)
def examples(session: nox.Session) -> None:
    """Install each example plugin offline, test it, and check larp finds it."""
    _sync(session, "test")
    work = Path(session.create_tmp()).resolve()
    config = work / "pytest.ini"
    config.write_text("[pytest]\nfilterwarnings = error\n", encoding="utf-8")
    for source in sorted(path for path in EXAMPLES.iterdir() if path.is_dir()):
        copy = work / source.name
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(source, copy)
        session.install("--no-deps", str(copy), env={"UV_OFFLINE": "1"})
        with session.chdir(copy):
            session.run(
                "pytest",
                "-p",
                "no:cacheprovider",
                f"--config-file={config}",
                f"--rootdir={copy}",
                "tests",
            )
        pyproject = tomllib.loads((copy / "pyproject.toml").read_text(encoding="utf-8"))
        names = pyproject["project"]["entry-points"]["agentic_larp.apps"]
        listing = session.run("larp", "--list", silent=True)
        apps_section = (
            listing.partition("apps  (")[2] if isinstance(listing, str) else ""
        )
        for name in names:
            if not re.search(rf"(?m)^\s*{re.escape(name)}\b(?!-)", apps_section):
                session.error(f"larp --list does not show the {name!r} app")


@nox.session(python=DEFAULT_PYTHON)
def coverage(session: nox.Session) -> None:
    """Combine coverage from all test runs and enforce the threshold."""
    _sync(session, "test")
    if any(ROOT.glob(".coverage.*")):
        session.run("coverage", "combine")
    elif not (ROOT / ".coverage").exists():
        session.error("no coverage data; run the tests sessions first")
    session.run("coverage", "html")
    session.run("coverage", "report")


@nox.session(python=DEFAULT_PYTHON)
def build(session: nox.Session) -> None:
    """Build the sdist and wheel into ``dist/``."""
    shutil.rmtree(ROOT / "dist", ignore_errors=True)
    session.run("uv", "build", external=True)


@nox.session(venv_backend="none")
def bump(session: nox.Session) -> None:
    """Bump the version: ``nox -s bump -- major|minor|patch``."""
    if len(session.posargs) != 1:
        session.error("usage: nox -s bump -- major|minor|patch")
    part = session.posargs[0]
    session.run("uv", "version", "--bump", part, "--no-sync", external=True)


def _git(session: nox.Session, *args: str) -> str:
    """Run a git command in the project and return its output.

    Args:
        session: The running session.
        *args: The git arguments.

    Returns:
        The command's standard output without surrounding whitespace.
    """
    output = session.run("git", "-C", str(ROOT), *args, external=True, silent=True)
    return output.strip() if isinstance(output, str) else ""


def _clean_gate(session: nox.Session, ref: str) -> str:
    """Run the default sessions on a fresh clone of a commit.

    The clone holds only what is committed and starts without a virtualenv,
    so untracked files, ignored files, and cached environments cannot make a
    broken commit pass. This is the local stand-in for a remote CI run.

    Args:
        session: The running session.
        ref: The commit, branch, or tag to check.

    Returns:
        The full hash of the commit that passed.
    """
    sha = _git(session, "rev-parse", "--verify", ref + "^{commit}")
    clone = Path(session.create_tmp()) / "clone"
    shutil.rmtree(clone, ignore_errors=True)
    session.run(
        "git", "clone", "--quiet", "--no-checkout", str(ROOT), str(clone), external=True
    )
    session.run(
        "git", "-C", str(clone), "checkout", "--quiet", "--detach", sha, external=True
    )
    with session.chdir(clone):
        session.run("uv", "sync", "--locked", external=True)
        session.run("uv", "run", "nox", external=True)
    shutil.rmtree(clone, ignore_errors=True)
    return sha


def _review_flags(session: nox.Session, base: str, ref: str) -> list[str]:
    """List the changes between two commits that a reviewer should look at.

    These are facts read from git, independent of what the author of the
    change reports: tests that were deleted or edited, skip and xfail markers
    that were added, and changes to the files that define the gate itself.

    Args:
        session: The running session.
        base: The branch the change will merge into.
        ref: The commit, branch, or tag holding the change.

    Returns:
        One line per flag; empty when there is nothing to flag or ``base``
        does not exist.
    """
    if not _git(session, "branch", "--list", base):
        session.warn(f"no {base!r} branch; skipping the review flags")
        return []
    span = f"{base}...{ref}"
    flags: list[str] = []
    changed = _git(session, "diff", "--name-status", "--no-renames", span)
    for line in changed.splitlines():
        status, _, path = line.partition("\t")
        if path.startswith("tests/") and status == "D":
            flags.append(f"test file deleted: {path}")
        elif path.startswith("tests/") and status == "M":
            flags.append(f"existing test file edited: {path}")
        elif path.startswith(GATE_PATHS):
            flags.append(f"gate or agent configuration changed: {path}")
    added = _git(session, "diff", "--unified=0", span, "--", "tests")
    flags.extend(
        f"skip or xfail added: {line[1:].strip()}"
        for line in added.splitlines()
        if not line.startswith("+++") and SKIP_MARKER.match(line)
    )
    return flags


@nox.session(venv_backend="none")
def ci(session: nox.Session) -> None:
    """Gate a commit on a clean clone: ``nox -s ci -- [ref] [base]``.

    ``ref`` defaults to ``HEAD`` and ``base`` to ``dev``. Uncommitted changes
    are not part of the run.
    """
    ref = session.posargs[0] if session.posargs else "HEAD"
    base = session.posargs[1] if len(session.posargs) > 1 else BASE_BRANCH
    sha = _clean_gate(session, ref)
    flags = _review_flags(session, base, sha)
    for flag in flags:
        session.warn(f"review: {flag}")
    session.log(
        f"gate passed on a clean clone of {sha[:12]}; {len(flags)} review flag(s)"
    )


@nox.session(venv_backend="none")
def pr(session: nox.Session) -> None:
    """Gate the current ``dev-*`` branch, push it, and open a pull request.

    The description comes from ``.claude/runs/<slug>.pr.md``, whose first line
    is the title. The gate result and the review flags are appended to it.
    Nothing is merged.
    """
    branch = _git(session, "branch", "--show-current")
    if not branch.startswith(WORK_BRANCH_PREFIX):
        session.error(
            f"on {branch or 'a detached HEAD'}; a pull request comes from a {WORK_BRANCH_PREFIX}* branch"
        )
    if _git(session, "status", "--porcelain"):
        session.error("uncommitted changes; commit or stash them first")
    slug = branch.removeprefix(WORK_BRANCH_PREFIX)
    description = RUNS_DIR / f"{slug}.pr.md"
    if not description.is_file():
        blocked = RUNS_DIR / f"{slug}.blocked.md"
        reason = f"read {blocked}" if blocked.is_file() else f"write {description}"
        session.error(f"no pull-request description for {branch}; {reason}")
    title, _, body = description.read_text(encoding="utf-8").partition("\n")
    sha = _clean_gate(session, "HEAD")
    flags = _review_flags(session, BASE_BRANCH, sha)
    report = [
        "## Gate",
        "",
        f"`uv run nox` passed on a clean clone of `{sha[:12]}`.",
        "",
        "Read from git, not written by the author:",
        "",
        *(f"- {flag}" for flag in flags or ["nothing flagged"]),
    ]
    for flag in flags:
        session.warn(f"review: {flag}")
    if not _git(session, "remote"):
        session.log(f"no remote; {branch} passed the gate and is ready locally")
        return
    session.run("git", "push", "--set-upstream", "origin", branch, external=True)
    session.run(
        "gh",
        "pr",
        "create",
        f"--base={BASE_BRANCH}",
        f"--head={branch}",
        f"--title={title.lstrip('# ').strip()}",
        f"--body={body.strip()}\n\n" + "\n".join(report),
        external=True,
    )


@nox.session(venv_backend="none")
def autopilot(session: nox.Session) -> None:
    """Run Claude unattended on one task: ``nox -s autopilot -- <task>``.

    The task is a description, a path to a markdown plan, ``#<issue>``,
    ``improve``, or ``resume <slug>``. Claude is the sole author and committer
    on a ``dev-*`` branch and cannot push; the ``pr`` session runs afterwards.
    ``AUTOPILOT_MODEL`` (default ``opus``) and ``AUTOPILOT_BUDGET_USD`` (no
    default) tune the run.
    """
    if not session.posargs:
        session.error(
            "usage: nox -s autopilot -- <task | plan.md | #issue | improve | resume slug>"
        )
    if _git(session, "status", "--porcelain"):
        session.error("uncommitted changes; an unattended run starts from a clean tree")
    command = [
        "claude",
        "--print",
        "/autopilot " + " ".join(session.posargs),
        "--permission-mode=acceptEdits",
        f"--settings={AUTOPILOT_SETTINGS}",
        f"--model={os.environ.get('AUTOPILOT_MODEL', 'opus')}",
    ]
    budget = os.environ.get("AUTOPILOT_BUDGET_USD", "")
    if budget:
        command.append(f"--max-budget-usd={budget}")
    session.run(
        *command,
        external=True,
        env={
            "GIT_AUTHOR_NAME": "Claude",
            "GIT_AUTHOR_EMAIL": "noreply@anthropic.com",
            "GIT_COMMITTER_NAME": "Claude",
            "GIT_COMMITTER_EMAIL": "noreply@anthropic.com",
        },
    )
    session.notify("pr")
