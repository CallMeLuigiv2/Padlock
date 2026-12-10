"""The benchmark table must say how much data stands behind it.

E03 ended early (one block per arm, 2 conversations against 1) and its table
looked whole. A second model recomputing the notebook from the raw file found
it. These tests keep that from happening silently again.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from paddock.bench import _uneven, report_table

SPEC: dict[str, Any] = {"name": "t", "kind": "single", "trials": 4, "arm": [{"name": "a"}, {"name": "b"}]}


def _trial(arm: str, block: int, trial: int, **extra: Any) -> dict[str, Any]:
    return {"kind": "trial", "arm": arm, "block": block, "trial": trial, "turn": 0, "warmup": trial < 0,
            "gen_tps": 50.0, "prompt_tps": 900.0, "ttft_ms": 100.0, "load_ms": 0.0, "prompt_ms": 90.0,
            "prompt_tokens": 100, "cached_tokens": 0, "text_sha": "x", **extra}


def _blocks(layout: dict[str, dict[int, int]]) -> list[dict[str, Any]]:
    """layout = arm -> {block number: counted trials in it}; every block also gets a warm-up."""
    return [_trial(arm, block, i) for arm, blocks in layout.items() for block, n in blocks.items()
            for i in range(-1, n)]


def test_balanced_experiment_is_not_flagged() -> None:
    assert _uneven(SPEC, _blocks({"a": {0: 2, 3: 2}, "b": {1: 2, 2: 2}})) == []


def test_arm_with_a_lost_block_is_flagged() -> None:
    note = _uneven(SPEC, _blocks({"a": {0: 2, 3: 2}, "b": {1: 2}}))
    assert len(note) == 1 and "UNEVEN DATA" in note[0] and "b: 2 counted in 1 block(s)" in note[0]


def test_block_cut_short_is_flagged() -> None:
    # The shape of E03: one block each, and the second arm's block lost a conversation.
    note = _uneven(SPEC, _blocks({"a": {0: 2}, "b": {1: 1}}))
    assert "a: 2 counted in 1 block(s)" in note[0] and "b: 1 counted in 1 block(s)" in note[0]


def test_arm_that_never_ran_is_flagged() -> None:
    note = _uneven(SPEC, _blocks({"a": {0: 2, 1: 2}}))
    assert "b: 0 counted in 0 block(s)" in note[0]


def test_warm_ups_are_not_counted() -> None:
    only_warm_ups = [_trial("a", 0, -1), _trial("a", 3, -1), _trial("b", 1, -1), _trial("b", 2, -1)]
    assert "a: 0 counted in 0 block(s)" in _uneven(SPEC, only_warm_ups)[0]


def test_conversation_table_shows_how_many_conversations(tmp_path: Path) -> None:
    spec = {**SPEC, "kind": "conversation"}
    rows = [{"kind": "header", "spec": spec, "model": "m"}]
    rows += [_trial("a", 0, t, turn=turn) for t in (-1, 0, 1) for turn in (0, 1)]
    rows += [_trial("b", 1, t, turn=turn) for t in (-1, 0) for turn in (0, 1)]
    path = tmp_path / "r.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    table = report_table(path)
    header = next(line for line in table.splitlines() if line.startswith("arm"))
    assert header.split()[:3] == ["arm", "turn", "n"]
    assert [line.split()[2] for line in table.splitlines() if line.startswith(("a ", "b "))] == ["2", "2", "1", "1"]
    assert "UNEVEN DATA" in table
