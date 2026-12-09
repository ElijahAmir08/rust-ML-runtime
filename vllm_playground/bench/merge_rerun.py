#!/usr/bin/env python3
"""Replace some runs of an experiment with a rerun of exactly those runs.

    python bench/merge_rerun.py baseline_v1 baseline_v1_rerun            # dry run: show what would change
    python bench/merge_rerun.py baseline_v1 baseline_v1_rerun --apply    # do it

For every sweep row (scenario, rate, rep) in results/<rerun>/, the matching run in results/<experiment>/ is
replaced: its per-request CSV, its server CSV and its row in the summary CSV. Each scenario folder gets a
MERGED.md saying what was replaced, from where and why. Nothing is written unless every rerun row matches an
original run with the same seed and the same workload settings (duration, warmup, scenario filters, model).
The replaced files stay in git history.
"""
import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RESULTS = Path(__file__).resolve().parent.parent / "results"
# run_info args that must agree, or the rerun is not the same workload
SAME = ("scenario", "duration", "warmup", "seed", "short_ctx", "long_ctx", "max_model_len", "model", "trace")
WHY = ("Rerun because the original runs had false prefix-cache hits: with the same seed, request i of every "
       "rate starts with the same prompt tokens, and the previous rate's KV blocks were still cached. The "
       "rerun resets vLLM's prefix cache before every run (workload_sim reset_prefix_cache).")


def args_of(folder: Path, scenario: str) -> dict:
    return json.loads((folder / f"sweep_{scenario}_run_info.json").read_text())["args"]


def plan(exp: Path, rerun: Path) -> list[dict]:
    """Every replacement as a dict, after checking all of them; exits on the first mismatch."""
    todo = []
    for summ in sorted(rerun.glob("*/sweep_*_summary.csv")):
        sc_dir = summ.parent
        new = pd.read_csv(summ)
        orig_summ = exp / sc_dir.name / summ.name
        if not orig_summ.exists():
            sys.exit(f"{orig_summ} missing")
        old = pd.read_csv(orig_summ)
        for row in new.itertuples():
            a_new, a_old = args_of(sc_dir, row.scenario), args_of(orig_summ.parent, row.scenario)
            diff = {k: (a_old.get(k), a_new.get(k)) for k in SAME if a_old.get(k) != a_new.get(k)}
            if diff:
                sys.exit(f"{sc_dir.name}: settings differ from the original (original, rerun): {diff}")
            match = old[(old.scenario == row.scenario) & (old.rate == row.rate) & (old.rep == row.rep)]
            if len(match) != 1 or int(match.seed.iloc[0]) != int(row.seed):
                sys.exit(f"{sc_dir.name}: no single original row with rate {row.rate}, rep {row.rep}, seed {row.seed}")
            stem = f"sweep_{row.scenario}_rate{float(row.rate)}_rep{int(row.rep)}"
            for suffix in (".csv", "_server.csv"):
                if not (sc_dir / f"{stem}{suffix}").exists():
                    sys.exit(f"{sc_dir / (stem + suffix)} missing")
            todo.append({"scenario_dir": sc_dir.name, "summary": summ.name, "scenario": row.scenario,
                         "rate": row.rate, "rep": int(row.rep), "seed": int(row.seed), "stem": stem,
                         "hit_old": match.srv_prefix_cache_hit_rate.iloc[0], "hit_new": row.srv_prefix_cache_hit_rate,
                         "ttft_old": match.ttft_p50_ms.iloc[0], "ttft_new": row.ttft_p50_ms})
    if not todo:
        sys.exit(f"no sweep runs found under {rerun}")
    return todo


def apply(exp: Path, rerun: Path, todo: list[dict]) -> None:
    for sc_name in sorted({t["scenario_dir"] for t in todo}):
        items = [t for t in todo if t["scenario_dir"] == sc_name]
        src, dst = rerun / sc_name, exp / sc_name
        for t in items:
            for suffix in (".csv", "_server.csv"):
                shutil.copy2(src / f"{t['stem']}{suffix}", dst / f"{t['stem']}{suffix}")
        summ = items[0]["summary"]
        old, new = pd.read_csv(dst / summ), pd.read_csv(src / summ)
        replaced = old.set_index(["rate", "rep"]).index.isin(new.set_index(["rate", "rep"]).index)
        merged = pd.concat([old[~replaced], new], ignore_index=True).sort_values(["rep", "rate"])  # sweep order
        merged = merged[list(dict.fromkeys([*old.columns, *new.columns]))]  # original columns first
        merged.to_csv(dst / summ, index=False)
        jobs = ", ".join(p.stem.removeprefix("slurm-") for p in sorted(src.glob("slurm-*.out"))) or "unknown"
        lines = [f"## {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC: replaced {len(items)} runs from "
                 f"results/{rerun.name}/{sc_name}/ (Slurm job {jobs})", "", WHY, "",
                 "| rate (req/s) | rep | seed | prefix-cache hit rate before -> after | TTFT p50 before -> after (ms) |",
                 "|---|---|---|---|---|"]
        lines += [f"| {t['rate']:g} | {t['rep']} | {t['seed']} | {t['hit_old']:.1%} -> {t['hit_new']:.1%} | "
                  f"{t['ttft_old']:.0f} -> {t['ttft_new']:.0f} |" for t in items]
        log = dst / "MERGED.md"
        head = "" if log.exists() else (f"# Runs in this folder replaced by reruns\n\nThe replaced files are in git "
                                        f"history; the rerun's own folder was moved to results_archive/.\n\n")
        with open(log, "a") as f:
            f.write(head + "\n".join(lines) + "\n\n")
        print(f"{dst}: replaced {len(items)} runs; summary now {len(merged)} rows (was {len(old)})")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("experiment")
    p.add_argument("rerun")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    a = p.parse_args()
    exp, rerun = RESULTS / a.experiment, RESULTS / a.rerun
    todo = plan(exp, rerun)
    print(f"{len(todo)} runs of results/{a.experiment}/ to replace from results/{a.rerun}/:")
    for t in todo:
        print(f"  {t['scenario_dir']:9} rate {t['rate']:<5g} rep {t['rep']}  hit {t['hit_old']:6.1%} -> {t['hit_new']:6.1%}"
              f"   TTFT p50 {t['ttft_old']:7.0f} -> {t['ttft_new']:7.0f} ms")
    if a.apply:
        apply(exp, rerun, todo)
    else:
        print("dry run; add --apply to write")


if __name__ == "__main__":
    main()
