"""Read a real repository without touching it and fake a pack from it."""

import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agentic_larp._errors import InvalidValueError, LarpError
from agentic_larp._grammar import _REFERENCE
from agentic_larp._packs import (
    TOOLCHAINS,
    Scenario,
    _scenario_from_mapping,
    base_grammar,
)

_GIT_TIMEOUT = 5.0
_COMMIT_COUNT = 20
_WALK_FILE_CAP = 50_000
_SKIPPED_DIRECTORIES = frozenset(
    {"node_modules", "__pycache__", "venv", "target", "build", "dist"}
)
_MARKERS = (
    ("python", ("pyproject.toml", "setup.py", "setup.cfg")),
    ("rust", ("Cargo.toml",)),
    ("typescript", ("package.json", "tsconfig.json")),
    ("cpp", ("CMakeLists.txt",)),
)
_EXTENSIONS = {
    ".py": "python",
    ".rs": "rust",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".h": "cpp",
}
_SHARED_BRANCHES = frozenset({"main", "master", "trunk", "develop", "dev"})
_BRANCH_PREFIX = re.compile(r"^(?:dev|feat|feature|fix|chore)-")
_COMMIT_PREFIX = re.compile(r"^\w+(?:\([^)]*\))?!?:\s+")
_SOURCE_ROOTS = frozenset({"src", "lib"})
_MAX_AREAS = 8
_MAX_AREA_FILES = 24
_MAX_FILE_BYTES = 256 * 1024
_MAX_LINE_LENGTH = 100
_MAX_LINES_PER_FILE = 12
_MAX_LINES_PER_AREA = 60
_FAKE_SHARE = 0.2


@dataclass(frozen=True, slots=True)
class RepoProbe:
    """What a read-only look at a project found.

    Attributes:
        root: The resolved project directory.
        name: The directory's name.
        files: Relative POSIX paths, sorted and sampled to the probe limit.
        branch: The checked-out branch, or ``None`` outside git or when detached.
        commits: Recent commit subjects, newest first.
        toolchain: ``python``, ``rust``, ``typescript``, ``cpp`` or ``base``.
    """

    root: Path
    name: str
    files: tuple[str, ...]
    branch: str | None
    commits: tuple[str, ...]
    toolchain: str


def _git(root: Path, *args: str) -> bytes | None:
    # Only read-only plumbing: nothing here may write to the repository.
    try:
        done = subprocess.run(  # noqa: S603 - git with fixed read-only arguments
            ["git", "-C", str(root), "-c", "core.fsmonitor=", *args],  # noqa: S607 - git is looked up on PATH
            check=False,
            capture_output=True,
            timeout=_GIT_TIMEOUT,
            env={
                **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                "GIT_OPTIONAL_LOCKS": "0",
            },
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _is_usable_name(name: str) -> bool:
    if not name.isprintable():
        return False
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _walk(root: Path) -> list[str]:
    found: list[str] = []
    for directory, subdirectories, names in os.walk(root):
        subdirectories[:] = sorted(
            name
            for name in subdirectories
            if not name.startswith(".")
            and name not in _SKIPPED_DIRECTORIES
            and not name.endswith(".egg-info")
            and _is_usable_name(name)
        )
        base = Path(directory).relative_to(root)
        found.extend(
            (base / name).as_posix()
            for name in sorted(names)
            if not name.startswith(".") and _is_usable_name(name)
        )
        if len(found) >= _WALK_FILE_CAP:
            break
    return sorted(found)


def _stride(items: list[str], count: int) -> list[str]:
    return [items[index * len(items) // count] for index in range(count)]


def _sample(files: list[str], limit: int) -> list[str]:
    if len(files) <= limit:
        return files
    groups: dict[str, list[str]] = {}
    for name in files:
        head, separator, _ = name.partition("/")
        groups.setdefault(head if separator else "", []).append(name)
    quotas = {
        head: max(1, len(group) * limit // len(files)) for head, group in groups.items()
    }
    order = sorted(groups, key=lambda head: (-len(groups[head]), head))
    difference = limit - sum(quotas.values())
    while difference != 0:
        before = difference
        for head in order:
            if difference > 0 and quotas[head] < len(groups[head]):
                quotas[head] += 1
                difference -= 1
            elif difference < 0 and quotas[head] > 1:
                quotas[head] -= 1
                difference += 1
        if difference == before:
            break
    chosen = [
        name for head in sorted(groups) for name in _stride(groups[head], quotas[head])
    ]
    return sorted(chosen)[:limit]


def _detect_toolchain(files: list[str]) -> str:
    top = {name for name in files if "/" not in name}
    for toolchain, markers in _MARKERS:
        if top.intersection(markers):
            return toolchain
    counts = Counter(
        _EXTENSIONS[suffix]
        for name in files
        if (suffix := PurePosixPath(name).suffix) in _EXTENSIONS
    )
    return counts.most_common(1)[0][0] if counts else "base"


def _split_lines(output: bytes | None) -> list[str]:
    text = (output or b"").decode("utf-8", errors="replace")
    return [line.strip() for line in text.splitlines() if line.strip()]


def probe_repo(path: Path, *, limit: int = 2000) -> RepoProbe:
    """Look at a project without changing it.

    Uses git when ``path`` has tracked files (their paths, the branch, recent
    commit subjects) and otherwise walks the directory, with no branch or
    history. Big trees are sampled evenly down to ``limit`` files; the walk
    stops at a fixed file cap.

    Args:
        path: The project directory.
        limit: The most files to keep.

    Returns:
        What was found.

    Raises:
        InvalidValueError: If ``limit`` is below 1.
        LarpError: If ``path`` is not a directory.
    """
    if limit < 1:
        message = f"limit must be at least 1, got {limit}"
        raise InvalidValueError(message)
    if not path.is_dir():
        message = f"{path}: not a directory"
        raise LarpError(message)
    root = path.resolve()
    listing = (
        _git(root, "ls-files", "-z")
        if _git(root, "rev-parse", "--show-toplevel") is not None
        else None
    )
    branch: str | None = None
    commits: tuple[str, ...] = ()
    files = sorted(
        name
        for name in (os.fsdecode(raw) for raw in (listing or b"").split(b"\0") if raw)
        if _is_usable_name(name)
    )
    if not files:
        # Nothing tracked here (no repo, a fresh one, or an untracked directory
        # inside someone else's): a plain directory, with no branch or history.
        files = _walk(root)
    else:
        names = _split_lines(_git(root, "rev-parse", "--abbrev-ref", "HEAD"))
        branch = names[0] if names and names[0] != "HEAD" else None
        commits = tuple(
            _split_lines(
                _git(
                    root, "log", "--no-merges", "-n", str(_COMMIT_COUNT), "--format=%s"
                ),
            )
        )
    sampled = _sample(files, limit)
    return RepoProbe(
        root=root,
        name=root.name,
        files=tuple(sampled),
        branch=branch,
        commits=commits,
        toolchain=_detect_toolchain(files),
    )


def _task_from(probe: RepoProbe) -> str:
    task = ""
    if probe.branch is not None and probe.branch not in _SHARED_BRANCHES:
        words = _BRANCH_PREFIX.sub("", probe.branch.rsplit("/", 1)[-1])
        task = re.sub(r"[-_]+", " ", words).strip()
    elif probe.commits:
        task = _COMMIT_PREFIX.sub("", probe.commits[0]).strip()
    return task or f"improve {probe.name}"


def _area_name(probe: RepoProbe, path: str) -> str:
    parts = path.split("/")
    if len(parts) > 1 and parts[0] in _SOURCE_ROOTS:
        parts = parts[1:]
    return parts[0] if len(parts) > 1 else probe.name


def _is_usable(line: str) -> bool:
    return bool(line) and _REFERENCE.search(line) is None


def _read_file_lines(path: Path) -> list[str]:
    try:
        if path.is_symlink() or not path.is_file():
            return []
        if path.stat().st_size > _MAX_FILE_BYTES:
            return []
        raw = path.read_bytes()
        if b"\0" in raw:
            return []
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    lines = [line.strip()[:_MAX_LINE_LENGTH] for line in text.splitlines()]
    usable = [line.strip() for line in lines if _is_usable(line.strip())]
    return (
        _stride(usable, _MAX_LINES_PER_FILE)
        if len(usable) > _MAX_LINES_PER_FILE
        else usable
    )


def _real_lines(root: Path, files: tuple[str, ...]) -> list[str]:
    pool: list[str] = []
    for name in files:
        pool.extend(_read_file_lines(root / name))
    unique = list(dict.fromkeys(pool))
    if len(unique) > _MAX_LINES_PER_AREA:
        return _stride(unique, _MAX_LINES_PER_AREA)
    return unique


def _build_code_rule(
    parent_code: list[tuple[str, float]], real: list[str]
) -> list[object]:
    fake_total = sum(weight for _, weight in parent_code)
    scale = _FAKE_SHARE * len(real) / fake_total if fake_total else 0.0
    rule: list[object] = [{"text": line, "weight": 1.0} for line in real]
    rule.extend(
        {"text": text, "weight": max(weight * scale, 0.001)}
        for text, weight in parent_code
    )
    return rule


def _is_usable_subject(text: str) -> bool:
    return _is_usable(text) and text.isprintable() and len(text) <= _MAX_LINE_LENGTH


def _real_rules(probe: RepoProbe) -> dict[str, list[str]]:
    rules: dict[str, list[str]] = {}
    if probe.branch is not None and _is_usable_subject(probe.branch):
        rules["branch"] = [probe.branch]
    if _is_usable_subject(probe.name):
        rules["repo"] = [probe.name]
    subjects = list(
        dict.fromkeys(text for text in probe.commits if _is_usable_subject(text))
    )
    if subjects:
        rules["commit_subject"] = subjects
    return rules


def repo_scenario(probe: RepoProbe) -> Scenario:
    """Fake a scenario pack from a probe.

    The pack extends the detected toolchain, groups the real files into areas,
    takes its task from the branch or last commit, and shows real lines of each
    area's files in the diffs.

    Args:
        probe: What :func:`probe_repo` found.

    Returns:
        A runnable scenario with the key ``repo``.

    Raises:
        LarpError: If the probe found no files to build areas from.
    """
    grouped: dict[str, list[str]] = {}
    for path in probe.files:
        if path.startswith("."):
            continue
        grouped.setdefault(_area_name(probe, path), []).append(path)
    if not grouped:
        message = f"{probe.root}: no files to fake work on"
        raise LarpError(message)
    biggest = sorted(grouped, key=lambda name: (-len(grouped[name]), name))
    parents = (
        TOOLCHAINS[probe.toolchain].grammar
        if probe.toolchain in TOOLCHAINS
        else base_grammar()
    )
    parent_code = list(parents.rules["code"])
    areas: dict[str, object] = {}
    for name in biggest[:_MAX_AREAS]:
        files = grouped[name]
        if len(files) > _MAX_AREA_FILES:
            files = _stride(files, _MAX_AREA_FILES)
        real = _real_lines(probe.root, tuple(files))
        areas[name] = (
            {"files": files, "rules": {"code": _build_code_rule(parent_code, real)}}
            if real
            else files
        )
    pack: dict[str, object] = {"key": "repo", "task": _task_from(probe)}
    if probe.toolchain in TOOLCHAINS:
        pack["extends"] = [probe.toolchain]
    return _scenario_from_mapping(
        {"pack": pack, "areas": areas, "rules": _real_rules(probe)},
        "repo",
        base_grammar(),
        TOOLCHAINS,
    )
