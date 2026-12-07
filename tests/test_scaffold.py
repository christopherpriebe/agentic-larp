import importlib
import importlib.metadata
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pytest

from agentic_larp import main
from agentic_larp.apps import APP_ENTRY_POINT_GROUP, App
from support import FakeClock

ROOT = Path(__file__).resolve().parents[1]
SHOW = ["--auto", "1", "--speed", "4", "--app", "none"]


@dataclass
class FakeEntryPoint:
    name: str
    target: object

    def load(self) -> object:
        return self.target


def files_under(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def import_app(root: Path, name: str, monkeypatch: pytest.MonkeyPatch) -> App:
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    target = pyproject["project"]["entry-points"][APP_ENTRY_POINT_GROUP][name]
    module_name, _, attribute = target.partition(":")
    monkeypatch.syspath_prepend(str(root / "src"))
    for loaded in [
        m for m in sys.modules if m.split(".")[0] == module_name.split(".")[0]
    ]:
        monkeypatch.delitem(sys.modules, loaded)
    app = getattr(importlib.import_module(module_name), attribute)
    assert isinstance(app, App)
    return app


# ---- --new-pack ------------------------------------------------------------------


def test_new_pack_writes_a_pack_that_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clock: FakeClock,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["--new-pack", "zebra"]) == 0
    pack = tmp_path / "zebra.toml"
    assert pack.is_file()
    assert "zebra.toml" in capsys.readouterr().out
    assert clock.now < 0.5
    assert main(["--pack", str(pack), "-s", "zebra", *SHOW]) == 0
    assert "✓ shipped" in capsys.readouterr().out
    assert clock.now > 1.0


def test_a_new_pack_is_listed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["--new-pack", "zebra"]) == 0
    capsys.readouterr()
    assert main(["--pack", str(tmp_path / "zebra.toml"), "--list"]) == 0
    assert "zebra" in capsys.readouterr().out


def test_new_pack_never_overwrites(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "zebra.toml").write_text("keep me\n", encoding="utf-8")
    assert main(["--new-pack", "zebra"]) == 2
    assert "already exists" in capsys.readouterr().out
    assert (tmp_path / "zebra.toml").read_text(encoding="utf-8") == "keep me\n"


@pytest.mark.parametrize("name", ["", "Has Space", "../escape", "a/b", "-dash"])
def test_new_pack_rejects_a_bad_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    assert main([f"--new-pack={name}"]) == 2
    assert "not a valid name" in capsys.readouterr().out
    assert not list(work.iterdir())
    assert not (tmp_path / "escape.toml").exists()


# ---- --new-app -------------------------------------------------------------------


def test_new_app_writes_a_plugin_package(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clock: FakeClock,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["--new-app", "piggy-bank"]) == 0
    root = tmp_path / "piggy-bank"
    assert "piggy-bank" in capsys.readouterr().out
    assert clock.now < 0.5
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["name"] == "piggy-bank"
    assert any(
        dependency.startswith("agentic-larp")
        for dependency in pyproject["project"]["dependencies"]
    )
    assert set(pyproject["project"]["entry-points"][APP_ENTRY_POINT_GROUP]) == {
        "piggy-bank"
    }
    assert list((root / "tests").glob("test_*.py"))
    app = import_app(root, "piggy-bank", monkeypatch)
    assert app.name == "piggy-bank"
    assert app.description.strip()


def test_a_new_app_plays(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clock: FakeClock,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["--new-app", "piggy-bank"]) == 0
    app = import_app(tmp_path / "piggy-bank", "piggy-bank", monkeypatch)
    real = importlib.metadata.entry_points

    def fake_entry_points(*, group: str) -> object:
        if group == APP_ENTRY_POINT_GROUP:
            return [FakeEntryPoint("piggy-bank", app)]
        return real(group=group)

    monkeypatch.setattr(importlib.metadata, "entry_points", fake_entry_points)
    capsys.readouterr()
    assert main(["--play", "piggy-bank", "--auto", "2"]) == 0
    assert clock.now > 1.0


def test_new_app_never_overwrites(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "piggy-bank").mkdir()
    (tmp_path / "piggy-bank" / "notes.txt").write_text("mine\n", encoding="utf-8")
    assert main(["--new-app", "piggy-bank"]) == 2
    assert "already exists" in capsys.readouterr().out
    assert files_under(tmp_path / "piggy-bank") == {"notes.txt": b"mine\n"}


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Has Space",
        "../escape",
        "9lives",
        "a.b",
        "class",
        "import",
        "agentic-larp",
        "rich",
        "json",
        "test",
    ],
)
def test_new_app_rejects_a_bad_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    assert main([f"--new-app={name}"]) == 2
    assert "not a valid name" in capsys.readouterr().out
    assert not list(work.iterdir())
    assert not (tmp_path / "escape").exists()


# ---- both scaffolders -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("flag", "entry"), [("--new-pack", "zebra.toml"), ("--new-app", "zebra")]
)
def test_a_scaffold_never_follows_a_dangling_symlink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flag: str,
    entry: str,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    elsewhere = tmp_path / "elsewhere"
    (work / entry).symlink_to(elsewhere)
    assert main([flag, "zebra"]) == 2
    assert "already exists" in capsys.readouterr().out
    assert not elsewhere.exists()
    assert [path.name for path in work.iterdir()] == [entry]


@pytest.mark.parametrize("flag", ["--new-pack", "--new-app"])
def test_a_scaffold_that_cannot_be_written_is_a_clean_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flag: str,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    work.chmod(0o500)
    try:
        assert main([flag, "zebra"]) == 2
    finally:
        work.chmod(0o700)
    assert "can't write" in capsys.readouterr().out
    assert not list(work.iterdir())


@pytest.mark.parametrize("flag", ["--new-pack", "--new-app"])
@pytest.mark.parametrize(
    "extra",
    [
        ["a task"],
        ["--list"],
        ["--record", "x.cast"],
        ["-s", "prod"],
        ["--pack", "p.toml"],
        ["--repo", "."],
        ["--app", "stonks"],
        ["--then", "echo hi"],
        ["--flag", "ending=meltdown"],
        ["--auto", "1"],
        ["--manager"],
        ["--budget", "5"],
    ],
)
def test_a_scaffold_refuses_flags_it_would_ignore(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flag: str,
    extra: list[str],
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    with pytest.raises(SystemExit, match="2"):
        main([flag, "zebra", *extra])
    assert "can't be combined with" in capsys.readouterr().err
    assert not list(work.iterdir())


# ---- the example plugin -------------------------------------------------------------


def test_the_example_plugin_is_what_new_app_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["--new-app", "hello"]) == 0
    assert files_under(tmp_path / "hello") == files_under(ROOT / "examples" / "hello")


def test_the_example_plugin_registers_its_app(monkeypatch: pytest.MonkeyPatch) -> None:
    app = import_app(ROOT / "examples" / "hello", "hello", monkeypatch)
    assert app.name == "hello"
