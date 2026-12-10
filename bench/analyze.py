"""Second look at one experiment's raw results, independent of the table in bench.py.

    python bench/analyze.py bench/results/<file>.jsonl

Prints, per arm: the median and range of writing speed, the change against the
first arm, whether that change clears the "ranges do not overlap" bar, whether
early and late blocks agree (drift), and whether every arm wrote the same text.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path


def main(path: Path) -> None:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    spec = next(r for r in rows if r["kind"] == "header")["spec"]
    trials = [r for r in rows if r["kind"] == "trial" and not r["warmup"]]
    arms: list[str] = []
    for t in trials:
        if t["arm"] not in arms:
            arms.append(t["arm"])
    metric = "prompt_tps" if spec.get("cache_bust") else "gen_tps"
    print(f"{spec['name']}: metric = {metric}, {len(trials)} measured trials")
    base = [t[metric] for t in trials if t["arm"] == arms[0]]
    base_med = statistics.median(base)
    print(f"{'arm':20} {'median':>8} {'low':>8} {'high':>8} {'vs first':>9} {'clear?':>7} {'early':>8} {'late':>8}")
    for arm in arms:
        mine = [t for t in trials if t["arm"] == arm]
        vals = [t[metric] for t in mine]
        blocks = sorted({t["block"] for t in mine})
        early = [t[metric] for t in mine if t["block"] == blocks[0]]
        late = [t[metric] for t in mine if t["block"] == blocks[-1]]
        med = statistics.median(vals)
        clear = "-" if arm == arms[0] else ("yes" if min(vals) > max(base) or max(vals) < min(base) else "no")
        print(f"{arm:20} {med:8.1f} {min(vals):8.1f} {max(vals):8.1f} {100 * (med / base_med - 1):+8.1f}% {clear:>7} "
              f"{statistics.median(early):8.1f} {statistics.median(late):8.1f}")
    texts = {arm: {t["text_sha"] for t in trials if t["arm"] == arm} for arm in arms}
    everything = set().union(*texts.values())
    print(f"distinct output texts across all arms: {len(everything)}",
          "(every arm wrote the same text)" if len(everything) == 1 else str({a: len(s) for a, s in texts.items()}))
    temps = [t.get("gpu_temp_c") for t in trials if t.get("gpu_temp_c") is not None]
    ram = [t.get("free_ram_mb") for t in trials if t.get("free_ram_mb") is not None]
    if temps:
        print(f"GPU temperature during trials: {min(temps):.0f}-{max(temps):.0f} C; "
              f"free RAM: {min(ram):.0f}-{max(ram):.0f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
