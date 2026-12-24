"""Teaching the judge again: the texts come out as the night saw them, the weights survive the
slow link, and the check is fitted on what the verdicts say (`scripts/judge_data.py`,
`scripts/judge_weights.py`, `scripts/fit_swapcheck.py`)."""

from __future__ import annotations

import datetime as dt
import gzip
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from tests.test_swapcheck import _cite, _row
from tracker.db import init_db, session_scope
from tracker.models import Project

np = pytest.importorskip("numpy")


def _script(name):
    """A script by its path: `scripts/` is not a package."""
    path = Path(__file__).resolve().parent.parent / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fit_swapcheck, judge_data, judge_weights = map(
    _script, ("fit_swapcheck", "judge_data", "judge_weights")
)

# --- the texts -------------------------------------------------------------------------------


@pytest.fixture
def nights(tmp_path):
    """Three nightly snapshots: 300 MW, then 45 in its place, then a later page saying 300."""
    path, folder = tmp_path / "tracker.db", tmp_path / "backups"
    folder.mkdir()

    def night(day, change):
        engine, _ = init_db(path)
        with session_scope(engine) as s:
            change(s)
        engine.dispose()
        with sqlite3.connect(path) as db:
            db.execute(
                "VACUUM INTO ?", (str(folder / f"tracker.backup-overnight-{day}-180101.db"),)
            )

    def cite(host, value):
        return lambda s: _cite(s, s.query(Project).one(), host, "mw_planned", value)

    night("20261220", lambda s: _row(s, ("a.example", 300.0)))
    night("20261221", cite("b.example", 45.0))
    night("20261222", cite("later.example", 300.0))
    return folder


def _run(*args):
    assert judge_data.main([str(a) for a in args] + ["--workers", "1"]) == 0


def test_what_there_is_to_judge_is_every_value_replaced_between_two_nights(nights, tmp_path):
    _run("--list", "2026-12-20", "--backups", nights, "--out", tmp_path / "changes.json")
    first, *_ = json.loads((tmp_path / "changes.json").read_text(encoding="utf-8"))
    assert (first["night"], first["field"], first["before"], first["after"]) == (
        "2026-12-20", "mw_planned", 300.0, 45.0,
    )  # fmt: skip
    assert first["live"] and first["can_hold"] and first["key"] is False


def test_a_change_is_written_as_that_night_saw_it_and_nothing_later(nights, tmp_path):
    verdict = {
        "id": 7, "project_id": 1, "field": "mw_planned", "night": "2026-12-20", "before": 300.0,
        "after": 45.0, "after_verdict": "wrong", "before_verdict": "right",
    }  # fmt: skip
    (tmp_path / "v.json").write_text(json.dumps([verdict]), encoding="utf-8")
    out = tmp_path / "judge.jsonl.gz"
    _run(tmp_path / "v.json", "--backups", nights, "--articles", tmp_path, "--out", out)
    with gzip.open(out, "rt", encoding="utf-8") as lines:
        (one,) = map(json.loads, lines)
    assert "NEW VALUE 45 MW" in one["text"] and "NEW VALUE 300 MW" in one["back"]
    assert "a.example" in one["text"] and "b.example" in one["text"]
    assert "later.example" not in one["text"], "read the night after"
    assert (one["can_hold"], one["facts"]["new_first"]) == (True, 1.0)
    assert fit_swapcheck.better(one) == "old"


# --- the weights -----------------------------------------------------------------------------


@pytest.fixture
def base(tmp_path, monkeypatch):
    """A model of one matrix worth coding, one table of tokens and one small tensor."""
    monkeypatch.setattr(judge_weights, "SMALL", 1000)
    rng = np.random.default_rng(0)
    held = {
        "model.language_model.embed_tokens.weight": rng.normal(0, 0.02, (90, 64)),
        "model.language_model.layers.0.mlp.up_proj.weight": rng.normal(0, 0.5, (48, 64)),
        "model.language_model.norm.weight": rng.normal(1, 0.1, 64),
    }
    held["model.language_model.layers.0.mlp.up_proj.weight"][3, 5] = 40.0  # far outside its row
    held = {name: value.astype(np.float32) for name, value in held.items()}
    folder = tmp_path / "base"
    folder.mkdir()
    shapes = {name: list(value.shape) for name, value in held.items()}
    judge_weights._write(
        folder / "model.safetensors", shapes, "BF16", map(judge_weights._to_bf16, held.values())
    )
    (folder / "config.json").write_text("{}", encoding="utf-8")
    judge_weights.squeeze(folder / "model.safetensors", tmp_path / "parts", None)
    return tmp_path, held


def _read(folder):
    path = folder / "model.safetensors"
    table, begins = judge_weights._header(path)
    raw = path.read_bytes()
    return {
        name: judge_weights._to_float(
            raw[begins + t["data_offsets"][0] : begins + t["data_offsets"][1]], t["dtype"]
        ).reshape(t["shape"])
        for name, t in table.items()
    }


def _taught(folder, layer, rank, seed):
    """An adapter as peft saves one."""
    rng = np.random.default_rng(seed)
    down, up = rng.normal(0, 1, (rank, 64)), rng.normal(0, 0.01, (48, rank))
    name = f"base_model.model.model.layers.{layer}.mlp.up_proj.lora_A.weight"
    pair = {name: down, name.replace("lora_A", "lora_B"): up}
    folder.mkdir()
    judge_weights._write(
        folder / "adapter_model.safetensors",
        {k: list(v.shape) for k, v in pair.items()},
        "F16",
        [v.astype(np.float16).tobytes() for v in pair.values()],
    )
    (folder / "adapter_config.json").write_text(json.dumps({"r": rank, "lora_alpha": 2 * rank}))
    return 2.0 * up @ down


def test_the_base_comes_back_as_it_was_but_for_rounding(base):
    folder, held = base
    (folder / "parts" / "config.json").chmod(0o444)
    judge_weights.restore(folder / "parts", folder / "out", None)
    judge_weights.restore(folder / "parts", folder / "out", None)  # and again over itself
    for name, was in held.items():
        now = _read(folder / "out")[name]
        assert (
            np.abs(now - was).max() < 0.04 * np.maximum(was.std(), 0.02) + 0.004 * np.abs(was).max()
        )
    assert _read(folder / "out")["model.language_model.layers.0.mlp.up_proj.weight"][3, 5] == 40.0
    assert (folder / "out" / "config.json").is_file()
    assert (folder / "out" / "Modelfile").read_text(encoding="utf-8") == "FROM .\n"


def test_adapters_taught_one_on_the_other_arrive_as_their_sum(base):
    folder, _ = base
    more = _taught(folder / "one", 0, 4, 1) + _taught(folder / "two", 0, 2, 2)
    judge_weights.slim(folder / "taught", [folder / "one", folder / "two"])
    judge_weights.restore(folder / "parts", folder / "plain", None)
    judge_weights.restore(folder / "parts", folder / "out", folder / "taught")
    name = "model.language_model.layers.0.mlp.up_proj.weight"
    moved = _read(folder / "out")[name] - _read(folder / "plain")[name]
    moved[3, 5] = more[3, 5]  # forty hides what was added to it
    assert np.abs(moved - more).max() < 0.02


def test_a_damaged_part_and_somebody_elses_adapter_are_refused(base):
    folder, _ = base
    _taught(folder / "other", 7, 4, 3)
    with pytest.raises(SystemExit, match="another model"):
        judge_weights.restore(folder / "parts", folder / "out", folder / "other")
    part = folder / "parts" / "p0000"
    part.write_bytes(part.read_bytes()[:-1] + b"!")
    with pytest.raises(SystemExit, match="part 0 is damaged"):
        judge_weights.restore(folder / "parts", folder / "out2", None)


# --- the fit ---------------------------------------------------------------------------------


def _verdicts(path, n=240):
    """Changes whose new value is the better one when two publishers report it, mostly."""
    rng = np.random.default_rng(4)
    with gzip.open(path, "wt", encoding="utf-8") as out:
        for i in range(n):
            backed, good = bool(i % 2), rng.random() < (0.8 if i % 2 else 0.2)
            out.write(
                json.dumps(
                    {
                        "project_id": i // 2, "field": "mw_planned",
                        "night": str(dt.date(2026, 10, 1) + dt.timedelta(days=i % 60)),
                        "key": i < 4, "can_hold": True, "better": "new" if good else "old",
                        "facts": {"backed": float(backed), "noise": float(rng.normal())},
                        "after_verdict": "unsure", "before_verdict": "unsure",
                    }
                )
                + "\n"
            )  # fmt: skip


def test_the_fit_learns_from_the_verdicts_and_leaves_the_answer_key_out(tmp_path, capsys):
    _verdicts(tmp_path / "v.jsonl.gz")
    assert fit_swapcheck.main([str(tmp_path / "v.jsonl.gz")]) == 0
    said = capsys.readouterr().out
    assert "236 replacements" in said and "118 campuses" in said
    assert float(said.split("unseen campuses ")[1].split()[0]) > 0.7


def test_opinions_are_not_written_without_the_name_of_who_gave_them(tmp_path, capsys):
    _verdicts(tmp_path / "v.jsonl.gz")
    with gzip.open(tmp_path / "v.jsonl.gz", "rt", encoding="utf-8") as lines:
        rows = [json.loads(line) for line in lines]
    said = [
        {k: r[k] for k in ("project_id", "field", "night")} | {"new": 1.0, "old": 0.5} for r in rows
    ]
    (tmp_path / "o.json").write_text(json.dumps(said), encoding="utf-8")
    args = [str(tmp_path / "v.jsonl.gz"), "--opinions", str(tmp_path / "o.json"), "--write"]
    assert fit_swapcheck.main(args) == 1
    assert "--judge TAG" in capsys.readouterr().err
