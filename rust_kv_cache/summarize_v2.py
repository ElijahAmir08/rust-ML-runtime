"""Compare saved V1/V2 CPU runs without pooling their measured trials.

Each input is a benchmark_pool.py or benchmark_manager.py result directory.
Times are medians of the labeled process-run medians. Trial quartiles remain
attached to their original runs; run-to-run ranges are not confidence intervals.
"""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics


KINDS = {
    "pool": {
        "size": "batch_size",
        "argument": "batches",
        "metric": "ns_per_block",
        "unit": "ns per configured block",
    },
    "manager": {
        "size": "prompt_blocks",
        "argument": "blocks",
        "metric": "ns_per_request_workflow",
        "unit": "ns per complete request workflow",
    },
}
GROUPS = (
    ("python_v1", "v1", "python"),
    ("rust_v1", "v1", "rust"),
    ("python_v2", "v2", "python"),
    ("rust_v2", "v2", "rust"),
)


def finite_number(value, description, positive=False):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Invalid {description}: {value}") from error
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        raise ValueError(f"Invalid {description}: {value}")
    return number


def positive_integer(value, description):
    if isinstance(value, bool):
        raise ValueError(f"Invalid {description}: {value}")
    try:
        number = int(value)
        equivalent = float(value) == number
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Invalid {description}: {value}") from error
    if number < 1 or not equivalent:
        raise ValueError(f"Invalid {description}: {value}")
    return number


def load_run(directory, version, index, kind):
    directory = Path(directory).resolve()
    environment_path = directory / "environment.json"
    summary_path = directory / "summary.csv"
    metadata = json.loads(environment_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError(f"{directory}: environment.json must contain an object")
    if metadata.get("build_profile") != "release":
        raise ValueError(f"{directory}: a release build is required")
    correctness = metadata.get("correctness")
    if (
        not isinstance(correctness, str)
        or "passed" not in correctness.lower()
        or "failed" in correctness.lower()
    ):
        raise ValueError(f"{directory}: no saved correctness outcome")
    arguments = metadata.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ValueError(f"{directory}: saved arguments must be an object")
    required = ["iterations", "warmups", "trials", "pool_blocks"]
    if kind == "manager":
        required.append("decode_steps")
    contract = {}
    for name in required:
        if name not in arguments:
            raise ValueError(f"{directory}: missing argument {name}")
        if (
            name == "decode_steps"
            and type(arguments[name]) is int
            and arguments[name] == 0
        ):
            contract[name] = 0
        else:
            contract[name] = positive_integer(arguments[name], name)
    if contract["trials"] < 3:
        raise ValueError(f"{directory}: at least three measured trials are required")
    size_argument = KINDS[kind]["argument"]
    sizes = arguments.get(size_argument)
    if not isinstance(sizes, list) or not sizes:
        raise ValueError(f"{directory}: missing argument {size_argument}")
    contract[size_argument] = sorted(
        {positive_integer(size, size_argument) for size in sizes}
    )
    source_harness = metadata.get("source_harness", arguments.get("source_harness"))
    if not isinstance(source_harness, bool):
        raise ValueError(f"{directory}: missing Boolean source_harness setting")
    if "source_harness" in arguments and arguments["source_harness"] != source_harness:
        raise ValueError(f"{directory}: conflicting source_harness settings")
    contract["source_harness"] = source_harness
    for name in ("python", "platform"):
        if not isinstance(metadata.get(name), str) or not metadata[name]:
            raise ValueError(f"{directory}: missing {name} environment information")

    metric = KINDS[kind]["metric"]
    size_field = KINDS[kind]["size"]
    rows = {}
    with summary_path.open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        expected = {
            "operation",
            size_field,
            "backend",
            "trials",
            f"median_{metric}",
            f"q1_{metric}",
            f"q3_{metric}",
        }
        if not expected.issubset(reader.fieldnames or []):
            raise ValueError(f"{summary_path}: columns do not match --kind {kind}")
        for row in reader:
            backend = row["backend"]
            operation = row["operation"]
            size = positive_integer(row[size_field], size_field)
            if backend not in ("python", "rust") or not operation:
                raise ValueError(f"{summary_path}: invalid operation/backend")
            if size not in contract[size_argument]:
                raise ValueError(
                    f"{summary_path}: size {size} is absent from the saved arguments"
                )
            trials = positive_integer(row["trials"], "summary trials")
            if trials != contract["trials"]:
                raise ValueError(
                    f"{summary_path}: trial count disagrees with environment.json"
                )
            values = {
                "median_ns": finite_number(
                    row[f"median_{metric}"], "median", positive=True
                ),
                "q1_ns": finite_number(row[f"q1_{metric}"], "Q1"),
                "q3_ns": finite_number(row[f"q3_{metric}"], "Q3"),
                "trials": trials,
            }
            if not values["q1_ns"] <= values["median_ns"] <= values["q3_ns"]:
                raise ValueError(
                    f"{summary_path}: quartiles do not surround the median"
                )
            key = (operation, size, backend)
            if key in rows:
                raise ValueError(f"{summary_path}: duplicate summary row {key}")
            rows[key] = values
    if not rows:
        raise ValueError(f"{summary_path}: no summaries")
    cases = {(operation, size) for operation, size, _ in rows}
    for operation, size in cases:
        if any(
            (operation, size, backend) not in rows for backend in ("python", "rust")
        ):
            raise ValueError(
                f"{summary_path}: case {(operation, size)} lacks a Python or Rust result"
            )
    for operation in {case[0] for case in cases}:
        for size in contract[size_argument]:
            if (operation, size) not in cases:
                raise ValueError(
                    f"{summary_path}: operation {operation} lacks configured size {size}"
                )
    hashes = {}
    for name in ("environment.json", "summary.csv", "raw.csv"):
        path = directory / name
        if path.is_file():
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "label": f"{version}-{index}",
        "version": version,
        "directory": str(directory),
        "contract": contract,
        "metadata": metadata,
        "rows": rows,
        "cases": cases,
        "input_sha256": hashes,
    }


def case_record(case):
    return {"operation": case[0], "size": case[1]}


def analyze(v1_directories, v2_directories, kind):
    if kind not in KINDS:
        raise ValueError("kind must be pool or manager")
    runs = []
    seen_directories = set()
    for version, directories in (("v1", v1_directories), ("v2", v2_directories)):
        if not directories:
            raise ValueError("Provide at least one --v1 and one --v2 directory")
        for index, directory in enumerate(directories, 1):
            run = load_run(directory, version, index, kind)
            if run["directory"] in seen_directories:
                raise ValueError(
                    "A result directory cannot be counted as multiple process runs"
                )
            seen_directories.add(run["directory"])
            runs.append(run)
    first = runs[0]
    for run in runs[1:]:
        for name in ("python", "platform"):
            if run["metadata"][name] != first["metadata"][name]:
                raise ValueError(
                    f"{run['label']}: {name} differs from {first['label']}"
                )
        if run["contract"] != first["contract"]:
            raise ValueError(
                f"{run['label']}: benchmark arguments differ from {first['label']}"
            )
    processors = {
        run["metadata"].get("processor")
        for run in runs
        if run["metadata"].get("processor")
    }
    if len(processors) > 1:
        raise ValueError("Recorded CPU processors differ between runs")
    common = set.intersection(*(run["cases"] for run in runs))
    union = set.union(*(run["cases"] for run in runs))
    if not common:
        raise ValueError("No complete cases are common to every provided run")
    warnings = []
    for version in ("v1", "v2"):
        count = sum(run["version"] == version for run in runs)
        if count < 2:
            warnings.append(
                f"{version.upper()} has one process run; its min/max process-median range does not measure repeat-process variation."
            )
    for field in ("timing", "normalization", "exclusions", "gc"):
        descriptions = {
            run["metadata"].get(field) for run in runs if run["metadata"].get(field)
        }
        if len(descriptions) > 1:
            warnings.append(
                f"Saved {field} descriptions differ. Review those records before interpreting the cases as matched workloads."
            )
    if any(not run["metadata"].get("processor") for run in runs):
        warnings.append(
            "At least one run lacks a recorded processor; matching platform/Python does not independently establish identical CPU hardware."
        )
    excluded = []
    for case in sorted(union - common):
        excluded.append(
            {
                **case_record(case),
                "missing_from": [
                    run["label"] for run in runs if case not in run["cases"]
                ],
            }
        )
    if excluded:
        warnings.append(
            "Only cases present in every supplied run are compared. Missing cases are listed explicitly; no V1 result is inferred for an unmeasured V2 operation."
        )
    comparison = []
    for operation, size in sorted(common):
        row = {"operation": operation, "size": size, "unit": KINDS[kind]["unit"]}
        for name, version, backend in GROUPS:
            values = [
                run["rows"][(operation, size, backend)]["median_ns"]
                for run in runs
                if run["version"] == version
            ]
            row[f"{name}_ns"] = statistics.median(values)
            row[f"{name}_run_min_ns"] = min(values)
            row[f"{name}_run_max_ns"] = max(values)
        for version in ("v1", "v2"):
            ratios = [
                run["rows"][(operation, size, "python")]["median_ns"]
                / run["rows"][(operation, size, "rust")]["median_ns"]
                for run in runs
                if run["version"] == version
            ]
            row[f"python_{version}_over_rust_{version}"] = (
                row[f"python_{version}_ns"] / row[f"rust_{version}_ns"]
            )
            row[f"python_{version}_over_rust_{version}_run_min"] = min(ratios)
            row[f"python_{version}_over_rust_{version}_run_max"] = max(ratios)
        row["rust_v1_over_rust_v2"] = row["rust_v1_ns"] / row["rust_v2_ns"]
        row["rust_v1_over_rust_v2_all_pairs_min"] = (
            row["rust_v1_run_min_ns"] / row["rust_v2_run_max_ns"]
        )
        row["rust_v1_over_rust_v2_all_pairs_max"] = (
            row["rust_v1_run_max_ns"] / row["rust_v2_run_min_ns"]
        )
        comparison.append(row)
    run_records = []
    for run in runs:
        summaries = []
        for operation, size in sorted(run["cases"]):
            summaries.append(
                {
                    "operation": operation,
                    "size": size,
                    "python": run["rows"][(operation, size, "python")],
                    "rust": run["rows"][(operation, size, "rust")],
                }
            )
        run_records.append(
            {
                "label": run["label"],
                "version": run["version"],
                "directory": run["directory"],
                "input_sha256": run["input_sha256"],
                "environment": run["metadata"],
                "summaries": summaries,
            }
        )
    return {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "analysis_script_sha256": hashlib.sha256(
            Path(__file__).read_bytes()
        ).hexdigest(),
        "unit": KINDS[kind]["unit"],
        "comparison_contract": {
            "python": first["metadata"]["python"],
            "platform": first["metadata"]["platform"],
            "processor": next(iter(processors), None),
            **first["contract"],
        },
        "aggregation": "Each central time is the median of the labeled process-run medians. Individual measured trials are not pooled. Ratios use these central times.",
        "variation": "Process-median min/max ranges and per-run Q1/Q3 trial ranges are descriptive variation, not confidence intervals or significance tests. Cross-version runs are not paired; their ratio envelope includes every pair of process medians.",
        "scope": "Saved CPU component/manager measurements only; no GPU inference improvement is established.",
        "warnings": warnings,
        "excluded_cases": excluded,
        "runs": run_records,
        "comparison": comparison,
    }


def markdown(report):
    lines = [
        "# Saved V1 versus V2 CPU comparison",
        "",
        report["scope"],
        "",
        report["aggregation"],
        "",
        report["variation"],
        "",
        f"Units: **{report['unit']}**.",
        "",
    ]
    for warning in report["warnings"]:
        lines.extend([f"- {warning}"])
    lines.extend(
        [
            "",
            "## Central times and ratios",
            "",
            "Ratios below 1 indicate more measured time for the denominator implementation.",
            "",
            "| Operation | Size | Python V1 | Rust V1 | Python V2 | Rust V2 | Python V1 / Rust V1 | Python V2 / Rust V2 | Rust V1 / Rust V2 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in report["comparison"]:
        lines.append(
            f"| {row['operation']} | {row['size']} | {row['python_v1_ns']:.2f} | {row['rust_v1_ns']:.2f} | {row['python_v2_ns']:.2f} | {row['rust_v2_ns']:.2f} | {row['python_v1_over_rust_v1']:.3f} | {row['python_v2_over_rust_v2']:.3f} | {row['rust_v1_over_rust_v2']:.3f} |"
        )
    lines.extend(["", "## Regressions visible in the central medians", ""])
    regressions = [
        row
        for row in report["comparison"]
        if row["rust_v1_over_rust_v2"] < 1 or row["python_v2_over_rust_v2"] < 1
    ]
    if not regressions:
        lines.append(
            "No common case has a Rust V2 central median above Rust V1 or its matched Python V2 control. This is not a statistical significance claim."
        )
    for row in regressions:
        lines.append(
            f"- {row['operation']}, size {row['size']}: Rust V1 / Rust V2 = {row['rust_v1_over_rust_v2']:.4f}; Python V2 / Rust V2 = {row['python_v2_over_rust_v2']:.4f}."
        )
    lines.extend(
        [
            "",
            "## Separate process runs: median [Q1, Q3]",
            "",
            "Quartiles stay with their original measured trials. They are not combined into a new quartile interval.",
            "",
            "| Operation | Size | Run | Python | Rust |",
            "| --- | ---: | --- | ---: | ---: |",
        ]
    )
    for run in report["runs"]:
        for row in run["summaries"]:
            python, rust = row["python"], row["rust"]
            lines.append(
                f"| {row['operation']} | {row['size']} | {run['label']} | {python['median_ns']:.2f} [{python['q1_ns']:.2f}, {python['q3_ns']:.2f}] | {rust['median_ns']:.2f} [{rust['q1_ns']:.2f}, {rust['q3_ns']:.2f}] |"
            )
    lines.extend(["", "## Missing cases", ""])
    if not report["excluded_cases"]:
        lines.append("Every supplied run contains the same cases.")
    for case in report["excluded_cases"]:
        lines.append(
            f"- {case['operation']}, size {case['size']}: not measured in {', '.join(case['missing_from'])}; excluded from the cross-version comparison."
        )
    lines.extend(["", "## Input runs", ""])
    for run in report["runs"]:
        lines.append(f"- {run['label']}: `{run['directory']}`")
    lines.extend(
        [
            "",
            "`comparison.csv` includes process-median ranges and ratio ranges. `summary.json` retains the input manifests, file hashes, all labeled trial quartiles, and missing-case details.",
            "",
        ]
    )
    return "\n".join(lines)


def write_results(report, output):
    output = Path(output).resolve()
    for run in report["runs"]:
        source = Path(run["directory"]).resolve()
        if output == source or source in output.parents:
            raise ValueError(
                "Keep derived comparison output outside the input result directories"
            )
    output.mkdir(parents=True, exist_ok=False)
    with (output / "comparison.csv").open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(report["comparison"][0]))
        writer.writeheader()
        writer.writerows(report["comparison"])
    (output / "summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    (output / "comparison.md").write_text(markdown(report), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=sorted(KINDS), required=True)
    parser.add_argument(
        "--v1",
        type=Path,
        action="append",
        required=True,
        help="V1 result directory; repeat for each process run",
    )
    parser.add_argument(
        "--v2",
        type=Path,
        action="append",
        required=True,
        help="V2 result directory; repeat for each process run",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New output directory; existing data are never overwritten",
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error(
            "Choose a new output directory; existing results are not overwritten"
        )
    try:
        report = analyze(args.v1, args.v2, args.kind)
        write_results(report, args.output)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"STOP: {error}\n")
    print(
        f"Compared {len(report['comparison'])} common cases across {len(report['runs'])} labeled process runs."
    )
    print(f"Saved comparison.csv, summary.json, comparison.md in {args.output}")
    for warning in report["warnings"]:
        print("NOTE: " + warning)
    print(
        "No trials were pooled, no confidence intervals computed, and no inference speedup inferred."
    )


if __name__ == "__main__":
    main()
