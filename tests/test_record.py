import json
from pathlib import Path

import pytest

from agentic_larp import main
from support import FakeClock

SHOW = ["uber for cats", "--app", "none", "--seed", "1", "--speed", "4", "-i", "0"]


def read_cast(path: Path) -> tuple[dict[str, object], list[tuple[float, str, str]]]:
    first, *rest = path.read_text(encoding="utf-8").splitlines()
    parsed = json.loads(first)
    assert isinstance(parsed, dict)
    header: dict[str, object] = {str(key): value for key, value in parsed.items()}
    events: list[tuple[float, str, str]] = []
    for line in rest:
        event = json.loads(line)
        assert isinstance(event, list)
        assert len(event) == 3
        when, kind, data = event
        assert isinstance(when, float)
        assert isinstance(kind, str)
        assert isinstance(data, str)
        events.append((when, kind, data))
    return header, events


def test_record_writes_an_asciinema_cast(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    cast = tmp_path / "run.cast"
    assert main([*SHOW, "--record", str(cast)]) == 0
    capsys.readouterr()
    header, events = read_cast(cast)
    assert header["version"] == 2
    assert isinstance(header["width"], int)
    assert isinstance(header["height"], int)
    assert "uber for cats" in str(header["title"])
    assert events
    assert {kind for _, kind, _ in events} == {"o"}
    times = [event[0] for event in events]
    assert times == sorted(times)
    assert times[0] >= 0
    assert times[-1] >= 1.0
    assert clock.now > 1.0
    assert "shipped uber for cats" in "".join(str(event[2]) for event in events)


@pytest.mark.usefixtures("clock")
def test_a_recorded_terminal_run_holds_the_wall(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TTY_COMPATIBLE", "1")
    monkeypatch.setenv("COLUMNS", "120")
    monkeypatch.setenv("LINES", "40")
    cast = tmp_path / "run.cast"
    assert main([*SHOW, "--auto", "1", "--record", str(cast)]) == 0
    seen = capsys.readouterr().out
    header, events = read_cast(cast)
    assert (header["width"], header["height"]) == (120, 40)
    frames = "".join(data for _, _, data in events)
    assert frames == seen
    assert "orchestrating" in frames
    assert "git push origin main --force" in frames
    assert len(events) > 10


def test_recording_does_not_change_what_you_see(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    assert main(SHOW) == 0
    plain = capsys.readouterr().out
    clock.now = 0.0
    assert main([*SHOW, "--record", str(tmp_path / "run.cast")]) == 0
    assert capsys.readouterr().out == plain


def test_record_works_with_play(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    cast = tmp_path / "play.cast"
    assert main(["--play", "stonks", "--auto", "1", "--record", str(cast)]) == 0
    capsys.readouterr()
    _, events = read_cast(cast)
    assert events
    assert clock.now > 1.0


def test_an_unwritable_record_path_is_an_error_before_the_show(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    cast = tmp_path / "missing" / "run.cast"
    assert main([*SHOW, "--record", str(cast)]) == 2
    assert "can't record" in capsys.readouterr().out
    assert clock.now < 0.5


def test_record_never_overwrites_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], clock: FakeClock
) -> None:
    cast = tmp_path / "notes.md"
    cast.write_text("keep me\n", encoding="utf-8")
    assert main([*SHOW, "--record", str(cast)]) == 2
    assert "already exists" in capsys.readouterr().out
    assert cast.read_text(encoding="utf-8") == "keep me\n"
    assert clock.now < 0.5


def test_a_run_that_fails_its_checks_leaves_no_cast(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cast = tmp_path / "run.cast"
    with pytest.raises(SystemExit, match="2"):
        main([*SHOW, "--policy", "bogus", "--record", str(cast)])
    assert main([*SHOW, "-s", "no-such-pack", "--record", str(cast)]) == 2
    capsys.readouterr()
    assert not cast.exists()


def test_record_refuses_to_write_into_the_repo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "project"
    (repo / "app").mkdir(parents=True)
    (repo / "app" / "main.py").write_text("print(1)\n", encoding="utf-8")
    cast = repo / "run.cast"
    assert main([*SHOW, "--repo", str(repo), "--record", str(cast)]) == 2
    assert "inside --repo" in capsys.readouterr().out
    assert not cast.exists()


def test_the_cast_keeps_output_printed_before_the_show(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cast = tmp_path / "list.cast"
    assert main(["--list", "--record", str(cast)]) == 0
    listing = capsys.readouterr().out
    _, events = read_cast(cast)
    assert "".join(data for _, _, data in events) == listing
    assert "prod" in listing
