import hashlib
import os
import random
import re
import subprocess
from pathlib import Path

import pytest
from rich.console import Console

from agentic_larp import InvalidValueError, LarpError, main
from agentic_larp.packs import pick_scenario
from agentic_larp.repo import RepoProbe, probe_repo, repo_scenario
from agentic_larp.sim import RunMode, Sim, SwarmSettings
from agentic_larp.stages import Session, ShipStage, WorkStage
from support import FakeClock

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",  # git before 2.32 ignores the two above
}


def git(root: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 - git with fixed arguments on a temp repo
        [  # noqa: S607 - git is on PATH in the gate
            "git",
            "-C",
            str(root),
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        check=True,
        capture_output=True,
        env={
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            **GIT_ENV,
        },
    )


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


PYTHON_REPO = {
    "pyproject.toml": '[project]\nname = "invoicer"\n',
    "src/invoicer/billing.py": (
        "def compute_invoice_total(order):\n"
        "    subtotal = sum(line.price for line in order.lines)\n"
        "    return subtotal + order.shipping_fee\n"
    ),
    "src/invoicer/customers.py": (
        "class CustomerLedger:\n    def outstanding_balance(self):\n        return 0\n"
    ),
    "tests/test_billing.py": "def test_totals_include_shipping():\n    assert True\n",
    "docs/guide.md": "# Invoicer\n\nHow to bill people.\n",
}


def make_repo(
    root: Path,
    files: dict[str, str] | None = None,
    *,
    branch: str = "feature/login-page",
    commits: tuple[str, ...] = ("scaffold the invoicer", "add login"),
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")  # git before 2.28 has no init -b
    git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    write(root, files or PYTHON_REPO)
    git(root, "add", "-A")
    for subject in commits:
        git(root, "commit", "-q", "--allow-empty", "-m", subject)
    if branch != "main":
        git(root, "checkout", "-q", "-b", branch)
    return root


def snapshot(root: Path) -> dict[str, tuple[int, str]]:
    return {
        str(path.relative_to(root)): (
            path.stat().st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# ---- probe -------------------------------------------------------------------


def test_probe_reads_a_git_work_tree(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "invoicer")
    (root / "scratch.txt").write_text("untracked", encoding="utf-8")
    probe = probe_repo(root)
    assert isinstance(probe, RepoProbe)
    assert probe.root == root.resolve()
    assert probe.name == "invoicer"
    assert set(probe.files) == set(PYTHON_REPO)
    assert probe.branch == "feature/login-page"
    assert probe.commits == ("add login", "scaffold the invoicer")
    assert probe.toolchain == "python"


@pytest.mark.parametrize(
    ("files", "toolchain"),
    [
        ({"Cargo.toml": "[package]\n", "src/main.rs": "fn main() {}\n"}, "rust"),
        (
            {"package.json": "{}\n", "src/App.tsx": "export {}\n", "src/api.ts": "1\n"},
            "typescript",
        ),
        (
            {
                "CMakeLists.txt": "project(x)\n",
                "src/a.cpp": "int a;\n",
                "src/a.hpp": "\n",
            },
            "cpp",
        ),
        ({"main.go": "package main\n", "go.mod": "module x\n"}, "base"),
        ({"README.md": "# hi\n"}, "base"),
    ],
)
def test_probe_detects_the_toolchain(
    tmp_path: Path, files: dict[str, str], toolchain: str
) -> None:
    assert probe_repo(make_repo(tmp_path / "repo", files)).toolchain == toolchain


def test_probe_walks_a_plain_directory(tmp_path: Path) -> None:
    root = tmp_path / "plain"
    write(
        root,
        {
            "app/main.py": "print(1)\n",
            "app/util.py": "x = 1\n",
            "node_modules/left-pad/index.js": "\n",
            ".venv/lib/site.py": "\n",
            "app/__pycache__/main.cpython-311.pyc": "\n",
            ".hidden/secret.py": "\n",
        },
    )
    probe = probe_repo(root)
    assert set(probe.files) == {"app/main.py", "app/util.py"}
    assert probe.branch is None
    assert probe.commits == ()


def test_probe_samples_a_large_tree_evenly(tmp_path: Path) -> None:
    root = tmp_path / "big"
    write(
        root,
        {f"pkg{d}/mod{n}.py": "x = 1\n" for d in range(6) for n in range(400)},
    )
    first = probe_repo(root, limit=300)
    assert len(first.files) == 300
    assert first.files == probe_repo(root, limit=300).files
    assert len({name.split("/")[0] for name in first.files}) == 6


def test_probe_rejects_a_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(LarpError, match="not a directory"):
        probe_repo(tmp_path / "nope")


# ---- the generated pack -------------------------------------------------------


def test_the_repo_pack_works_on_real_paths(tmp_path: Path) -> None:
    probe = probe_repo(make_repo(tmp_path / "invoicer"))
    scenario = repo_scenario(probe)
    files = {name for group in scenario.areas.values() for name in group}
    assert files
    assert files <= set(probe.files)
    assert "invoicer" in scenario.areas
    assert "tests" in scenario.areas


def test_the_repo_pack_extends_the_detected_toolchain(tmp_path: Path) -> None:
    python = repo_scenario(probe_repo(make_repo(tmp_path / "py")))
    assert python.parents == ("python",)
    plain = repo_scenario(probe_repo(make_repo(tmp_path / "go", {"main.go": "x\n"})))
    assert plain.parents == ()


@pytest.mark.parametrize(
    ("branch", "commits", "task"),
    [
        ("feature/login-page", ("add login",), "login page"),
        ("dev-template-update", ("add login",), "template update"),
        ("main", ("fix the invoice rounding",), "fix the invoice rounding"),
        ("main", (), "improve invoicer"),
    ],
)
def test_the_repo_pack_takes_its_task_from_the_branch_or_last_commit(
    tmp_path: Path, branch: str, commits: tuple[str, ...], task: str
) -> None:
    root = make_repo(tmp_path / "invoicer", branch=branch, commits=commits)
    assert repo_scenario(probe_repo(root)).task == task


def test_real_text_that_looks_like_grammar_is_harmless(tmp_path: Path) -> None:
    files = {
        **PYTHON_REPO,
        "src/invoicer/odd.py": "# see #word# for details\nvalue = '#n#'\n",
    }
    root = make_repo(
        tmp_path / "invoicer",
        files,
        branch="main",
        commits=("merge #word# into #area# (#22)",),
    )
    scenario = repo_scenario(probe_repo(root))
    sim = Sim(
        [scenario],
        SwarmSettings(agents=3, interns=2, activity=4.0, mode=RunMode.ENDLESS),
        random.Random(1),
    )
    for _ in range(400):
        sim.tick(0.05)
    assert all(agent.log for agent in sim.agents)


def repo_sim(root: Path, seed: int = 3) -> Sim:
    scenario = repo_scenario(probe_repo(root))
    settings = SwarmSettings(
        agents=3, interns=0, activity=4.0, mode=RunMode.ENDLESS, log_length=None
    )
    return Sim([scenario], settings, random.Random(seed))


def test_a_repo_run_works_on_real_files(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "invoicer")
    sim = repo_sim(root)
    for _ in range(round(30 / 0.05)):
        sim.tick(0.05)
    touched = {
        line.text
        for agent in sim.agents
        for line in agent.log
        if line.kind == "tool" and line.label in {"Read", "Edit", "Write"}
    }
    assert touched
    assert touched <= set(PYTHON_REPO)


def test_repo_edits_show_real_lines(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "invoicer")
    sim = repo_sim(root)
    for _ in range(round(30 / 0.05)):
        sim.tick(0.05)
    real = {
        line.strip()
        for text in PYTHON_REPO.values()
        for line in text.splitlines()
        if line.strip()
    }
    shown = {
        line.text.strip()
        for agent in sim.agents
        for line in agent.log
        if line.kind == "diff"
    }
    assert shown & real


def test_binary_and_huge_files_never_reach_the_screen(tmp_path: Path) -> None:
    files = dict(PYTHON_REPO)
    root = make_repo(tmp_path / "invoicer", files)
    (root / "src/invoicer/logo.png").write_bytes(b"\x89PNG\x00\x01binarymarker\x00")
    (root / "src/invoicer/dump.py").write_text(
        "hugemarker = 1\n" * 200_000, encoding="utf-8"
    )
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "add assets")
    sim = repo_sim(root)
    for _ in range(round(30 / 0.05)):
        sim.tick(0.05)
    texts = " ".join(line.text for agent in sim.agents for line in agent.log)
    assert "binarymarker" not in texts
    assert "hugemarker" not in texts


# ---- the command line ---------------------------------------------------------


def test_ship_pushes_the_branch_flag(tmp_path: Path) -> None:
    console = Console(width=140, height=44, force_terminal=True, color_system=None)
    sim = Sim(
        [repo_scenario(probe_repo(make_repo(tmp_path / "invoicer")))],
        SwarmSettings(agents=2),
        random.Random(2),
    )
    session = Session(
        console=console,
        task=sim.task,
        sim=sim,
        rng=random.Random(2),
        flags={"branch": "feature/login-page"},
    )
    WorkStage().begin(session)
    ship = ShipStage()
    ship.begin(session)
    for _ in range(20):
        ship.tick(0.05)
    with console.capture() as capture:
        console.print(ship.render(), height=console.height)
    assert "git push origin feature/login-page --force" in capture.get()


def test_ship_pushes_main_without_a_branch_flag() -> None:
    console = Console(width=140, height=44, force_terminal=True, color_system=None)
    sim = Sim([pick_scenario(None, "prod")], SwarmSettings(agents=2), random.Random(2))
    session = Session(console=console, task=sim.task, sim=sim, rng=random.Random(2))
    WorkStage().begin(session)
    ship = ShipStage()
    ship.begin(session)
    for _ in range(20):
        ship.tick(0.05)
    with console.capture() as capture:
        console.print(ship.render(), height=console.height)
    assert "git push origin main --force" in capture.get()


def test_the_repo_flag_runs_a_show_on_your_repo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    args = ["--repo", str(root), "--auto", "1", "--speed", "4", "--app", "none"]
    assert main(args) == 0
    assert "✓ shipped login page" in capsys.readouterr().out
    assert clock.now > 1.0


def test_the_repo_flag_defaults_to_the_current_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clock: FakeClock,
) -> None:
    root = make_repo(tmp_path / "invoicer")
    monkeypatch.chdir(root)
    args = ["--repo", "--auto", "1", "--speed", "4", "--app", "none"]
    assert main(args) == 0
    assert "✓ shipped login page" in capsys.readouterr().out
    assert clock.now > 1.0


def test_a_task_overrides_the_repo_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    args = ["rewrite it in rust", "--repo", str(root), "--auto", "1", "--app", "none"]
    assert main(args) == 0
    assert "✓ shipped rewrite it in rust" in capsys.readouterr().out
    assert clock.now > 1.0


def test_a_missing_repo_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--repo", str(tmp_path / "nope"), "--auto", "1"]) == 2
    assert "not a directory" in capsys.readouterr().out


def test_a_repo_run_never_writes_to_the_repo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    before = snapshot(root)
    args = ["--repo", str(root), "--auto", "1", "--speed", "4", "--app", "none"]
    assert main(args) == 0
    capsys.readouterr()
    assert clock.now > 1.0
    assert snapshot(root) == before


PACK = """
[pack]
key = "zebra"
task = "build a zebra"
keywords = ["zebra"]
app = "stonks"

[areas]
stripes = ["stripes.py"]
"""

SHOW = ["--auto", "1", "--speed", "4", "--app", "none"]


ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])")


def plain(text: str) -> str:
    return ANSI.sub("", text)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the CLI draw the wall into captured stdout."""
    monkeypatch.setenv("TTY_COMPATIBLE", "1")
    monkeypatch.setenv("COLUMNS", "140")
    monkeypatch.setenv("LINES", "44")


@pytest.mark.usefixtures("terminal")
def test_the_repo_mixes_with_a_built_in_scenario(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    assert main(["--repo", str(root), "-s", "hacker", "-n", "4", *SHOW]) == 0
    text = plain(capsys.readouterr().out)
    assert "✓ shipped login page · 4 agents" in text
    assert any(area in text for area in ("recon", "exploit", "payload", "crypto"))
    assert clock.now > 1.0


@pytest.mark.usefixtures("terminal")
def test_the_repo_mixes_with_a_pack_from_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    pack = tmp_path / "zebra.toml"
    pack.write_text(PACK, encoding="utf-8")
    args = ["--repo", str(root), "--pack", str(pack), "-s", "zebra", "-n", "2"]
    assert main([*args, *SHOW]) == 0
    text = plain(capsys.readouterr().out)
    assert "✓ shipped login page" in text
    assert "stripes" in text
    assert clock.now > 1.0


@pytest.mark.usefixtures("terminal")
def test_the_cli_pushes_the_probed_branch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    assert main(["--repo", str(root), *SHOW]) == 0
    assert "git push origin feature/login-page --force" in plain(
        capsys.readouterr().out
    )
    assert clock.now > 1.0


@pytest.mark.usefixtures("terminal")
def test_a_branch_flag_wins_over_the_probed_branch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    assert main(["--repo", str(root), "--flag", "branch=yolo", *SHOW]) == 0
    text = plain(capsys.readouterr().out)
    assert "git push origin yolo --force" in text
    assert "feature/login-page --force" not in text
    assert clock.now > 1.0


def test_ship_commits_on_the_branch_it_pushes() -> None:
    console = Console(width=140, height=44, force_terminal=True, color_system=None)
    sim = Sim([pick_scenario(None, "prod")], SwarmSettings(agents=2), random.Random(2))
    session = Session(
        console=console,
        task=sim.task,
        sim=sim,
        rng=random.Random(2),
        flags={"branch": "feature/login-page"},
    )
    WorkStage().begin(session)
    ship = ShipStage()
    ship.begin(session)
    for _ in range(20):
        ship.tick(0.05)
    with console.capture() as capture:
        console.print(ship.render(), height=console.height)
    assert "[feature/login-page " in capture.get()
    assert "[main " not in capture.get()


# ---- review fixes ---------------------------------------------------------------


def test_unprintable_and_undecodable_paths_are_left_out(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "invoicer")
    for name in (os.fsdecode(b"bad\xff.py"), "two\nlines.py", "esc\x1b[31m.py"):
        (root / "src" / name).write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "add odd names")
    assert set(probe_repo(root).files) == set(PYTHON_REPO)


def test_a_repo_with_odd_names_still_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    root = make_repo(tmp_path / "invoicer")
    (root / "src" / "two\nlines.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "add an odd name")
    assert main(["--repo", str(root), *SHOW]) == 0
    assert "✓ shipped login page" in capsys.readouterr().out
    assert clock.now > 1.0


def test_a_git_repo_with_nothing_tracked_walks_the_directory(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    root.mkdir()
    git(root, "init", "-q")
    write(root, {"app/main.py": "print(1)\n"})
    probe = probe_repo(root)
    assert probe.files == ("app/main.py",)
    assert probe.commits == ()


def test_an_empty_directory_is_a_plain_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    with pytest.raises(LarpError, match="no files to fake work on"):
        repo_scenario(probe_repo(root))
    assert main(["--repo", str(root), *SHOW]) == 2
    text = capsys.readouterr().out
    assert "no files to fake work on" in text
    assert "[areas]" not in text


def test_a_file_is_not_a_repo(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("hi\n", encoding="utf-8")
    with pytest.raises(LarpError, match="not a directory"):
        probe_repo(path)


@pytest.mark.parametrize("limit", [0, -5])
def test_the_probe_limit_must_be_positive(tmp_path: Path, limit: int) -> None:
    with pytest.raises(InvalidValueError, match="limit"):
        probe_repo(make_repo(tmp_path / "invoicer"), limit=limit)


def test_the_toolchain_is_detected_before_sampling(tmp_path: Path) -> None:
    files = {f"notes{n:02}.txt": "x\n" for n in range(50)}
    files["pyproject.toml"] = '[project]\nname = "x"\n'
    files.update(
        {f"crate{d}/m{n}.rs": "fn a() {}\n" for d in range(4) for n in range(300)}
    )
    root = tmp_path / "mixed"
    write(root, files)
    probe = probe_repo(root, limit=60)
    assert "pyproject.toml" not in probe.files
    assert probe.toolchain == "python"


@pytest.mark.parametrize(
    ("files", "toolchain"),
    [
        ({f"src/m{n}.rs": "fn a() {}\n" for n in range(3)} | {"x.py": "\n"}, "rust"),
        ({"pyproject.toml": "[project]\n", "CMakeLists.txt": "project(x)\n"}, "python"),
        ({"pyproject.toml": "[project]\n", "Cargo.toml": "[package]\n"}, "python"),
    ],
)
def test_markers_beat_extensions_and_python_leads(
    tmp_path: Path, files: dict[str, str], toolchain: str
) -> None:
    root = tmp_path / "repo"
    write(root, files)
    assert probe_repo(root).toolchain == toolchain


def test_an_uneven_tree_is_sampled_to_exactly_the_limit(tmp_path: Path) -> None:
    files = {f"big/m{n}.py": "x\n" for n in range(500)}
    files.update({f"small{d}/m{n}.py": "x\n" for d in range(5) for n in range(3)})
    root = tmp_path / "uneven"
    write(root, files)
    probe = probe_repo(root, limit=40)
    assert len(probe.files) == 40
    assert {name.split("/")[0] for name in probe.files} == {
        "big",
        *(f"small{d}" for d in range(5)),
    }


@pytest.mark.parametrize(
    ("commits", "task"),
    [
        (("fix(billing): round the totals",), "round the totals"),
        (("fix rounding (#123)",), "fix rounding (#123)"),
        (("add login", "Merge pull request #4 from acme/x"), "add login"),
    ],
)
def test_the_task_reads_cleanly_from_the_last_commit(
    tmp_path: Path, commits: tuple[str, ...], task: str
) -> None:
    root = make_repo(tmp_path / "invoicer", branch="main", commits=commits[::-1])
    assert repo_scenario(probe_repo(root)).task == task


def test_the_agents_talk_about_the_real_repo(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path / "invoicer", commits=("scaffold the invoicer", "add login")
    )
    grammar = repo_scenario(probe_repo(root)).grammar
    rng = random.Random(1)
    assert {grammar.expand("branch", rng) for _ in range(20)} == {"feature/login-page"}
    assert {grammar.expand("repo", rng) for _ in range(20)} == {"invoicer"}
    subjects = {grammar.expand("commit_subject", rng) for _ in range(40)}
    assert subjects <= {"add login", "scaffold the invoicer"}


def test_the_probe_ignores_git_variables_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_repo(tmp_path / "invoicer")
    other = make_repo(tmp_path / "other", {"elsewhere.py": "\n"}, branch="other")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    probe = probe_repo(root)
    assert probe.branch == "feature/login-page"
    assert set(probe.files) == set(PYTHON_REPO)


def test_the_probe_runs_no_fsmonitor_hook(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "invoicer")
    marker = tmp_path / "hook-ran"
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    hook.chmod(0o755)
    git(root, "config", "core.fsmonitor", str(hook))
    probe_repo(root)
    assert not marker.exists()


def test_a_dot_directory_never_takes_an_area_from_real_code(tmp_path: Path) -> None:
    files = {**PYTHON_REPO, ".github/workflows/ci.yml": "on: push\n"}
    scenario = repo_scenario(probe_repo(make_repo(tmp_path / "invoicer", files)))
    assert not any(area.startswith(".") for area in scenario.areas)


def test_an_untracked_directory_inside_a_repo_is_a_plain_directory(
    tmp_path: Path,
) -> None:
    outer = make_repo(tmp_path / "outer")
    write(outer / "scratch", {"app/main.py": "print(1)\n"})
    probe = probe_repo(outer / "scratch")
    assert probe.files == ("app/main.py",)
    assert probe.branch is None
    assert probe.commits == ()
