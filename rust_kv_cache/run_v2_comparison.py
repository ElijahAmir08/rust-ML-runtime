"""Plan or run the existing workload framework with gated V2 Python/Rust runs.

The default is a read-only plan. Execution requires an allocated GPU node,
the existing server venv, a built release extension, and --execute. The helper
never installs dependencies, changes Git branches, or submits Slurm jobs.
"""

import argparse
import configparser
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
PARENT_BRANCH = "refs/heads/codex/rust-kv-cache-manager-v2"
CHILD_BRANCH = "refs/heads/codex/vllm-rust-kv-cache-manager-v2"
ATTESTATION_ENV = "VLLM_KV_CACHE_ATTESTATION_DIR"


def read_head(repo):
    """Read local revision metadata even on GPU nodes without a Git executable."""
    marker = repo / ".git"
    if marker.is_file():
        location = marker.read_text(encoding="utf-8").strip()
        if not location.startswith("gitdir:"):
            raise ValueError(f"Invalid Git pointer in {marker}")
        git_dir = (repo / location.split(":", 1)[1].strip()).resolve()
    else:
        git_dir = marker
    head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    reference = None
    if head.startswith("ref:"):
        reference = head.split(":", 1)[1].strip()
        common = git_dir
        common_file = git_dir / "commondir"
        if common_file.is_file():
            common = (
                git_dir / common_file.read_text(encoding="utf-8").strip()
            ).resolve()
        directories = list(dict.fromkeys((git_dir, common)))
        for directory in directories:
            loose = directory / reference
            if loose.is_file():
                head = loose.read_text(encoding="utf-8").strip()
                break
        else:
            for directory in directories:
                packed = directory / "packed-refs"
                if packed.is_file():
                    for line in packed.read_text(encoding="utf-8").splitlines():
                        if line and not line.startswith(("#", "^")):
                            commit, name = line.split(" ", 1)
                            if name == reference:
                                head = commit
                                break
                    if re.fullmatch(r"[0-9a-f]{40,64}", head):
                        break
    if not re.fullmatch(r"[0-9a-f]{40,64}", head):
        raise ValueError(f"Cannot determine the checked-out commit in {repo}")
    return {"commit": head, "reference": reference}


def checkout_info(root, expected_parent=None, expected_vllm=None):
    parent = read_head(root)
    child = read_head(root / "vllm")
    if expected_parent and parent["commit"] != expected_parent:
        raise ValueError("Parent checkout does not match --expect-parent")
    if expected_vllm and child["commit"] != expected_vllm:
        raise ValueError("vLLM checkout does not match --expect-vllm")
    if parent["reference"] != PARENT_BRANCH and not expected_parent:
        raise ValueError(
            "Use the V2 parent branch, or supply its exact --expect-parent commit for a review checkout"
        )
    if child["reference"] not in (None, CHILD_BRANCH) and not expected_vllm:
        raise ValueError(
            "Use the V2 vLLM branch/pin, or supply --expect-vllm for a review checkout"
        )
    pin = parent_gitlink(root)
    manifest_path = root / "rust_kv_cache/v2-source-revisions.json"
    manifest_pin = None
    if manifest_path.is_file():
        manifest_pin = json.loads(manifest_path.read_text(encoding="utf-8")).get(
            "vllm_commit"
        )
        if not isinstance(manifest_pin, str) or not re.fullmatch(
            r"[0-9a-f]{40,64}", manifest_pin
        ):
            raise ValueError(
                "The tracked V2 revision manifest has no valid vllm_commit"
            )
    for description, expected in (
        ("parent's vLLM gitlink", pin),
        ("V2 revision manifest", manifest_pin),
    ):
        if expected is not None and child["commit"] != expected:
            raise ValueError(f"The vLLM checkout does not match the {description}")
    if (
        child["reference"] is None
        and pin is None
        and manifest_pin is None
        and not expected_vllm
    ):
        raise ValueError(
            "Without Git or the tracked revision manifest, a detached child requires --expect-vllm"
        )
    modules = configparser.ConfigParser()
    modules.read(root / ".gitmodules", encoding="utf-8")
    if modules.get(
        'submodule "vllm"', "branch", fallback=""
    ) != CHILD_BRANCH.removeprefix("refs/heads/"):
        raise ValueError(".gitmodules does not select the V2 companion branch")
    return {
        "parent": parent,
        "vllm": child,
        "parent_gitlink": pin,
        "manifest_vllm_commit": manifest_pin,
    }


def parent_gitlink(root):
    """Verify the parent's recorded child revision when Git is available.

    GPU nodes without Git use the tracked child-revision manifest or an explicit
    expected pin. Revision reading itself does not require a Git executable.
    """
    git = shutil.which("git")
    if git is None:
        return None
    result = subprocess.run(
        [git, "-C", str(root), "ls-tree", "HEAD", "--", "vllm"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    match = re.fullmatch(r"160000 commit ([0-9a-f]{40,64})\tvllm\s*", result.stdout)
    if result.returncode or match is None:
        raise ValueError("Cannot verify the parent's vLLM gitlink using read-only Git")
    return match.group(1)


def server_config(root, name):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(
            "Experiment names may contain letters, numbers, underscores, and hyphens"
        )
    path = root / "vllm_playground/experiments" / f"{name}.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    scheduler = [run for run in config["runs"] if run["name"] == "scheduler"]
    if len(scheduler) != 1 or scheduler[0].get("mode") != "sweep":
        raise ValueError(f"{name} does not define one scheduler sweep")
    server = config.get("server", {})
    venv = (root / "vllm_playground" / server.get("venv", "../vllm/.venv")).resolve()
    return {"path": str(path), "server": server, "venv": venv}


def command_environment(base, root, backend, attestation=None):
    env = dict(base)
    # A preflight-created pool must never be mistaken for a serving worker.
    env.pop(ATTESTATION_ENV, None)
    env["VLLM_KV_CACHE_BACKEND"] = backend
    previous = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(root / "vllm") + (os.pathsep + previous if previous else "")
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env["VLLM_NO_USAGE_STATS"] = "1"
    env["DO_NOT_TRACK"] = "1"
    if attestation is not None:
        env[ATTESTATION_ENV] = str(attestation.resolve())
        # The shared local-job template otherwise changes to the allocation's
        # original submission directory, which need not be this playground.
        env["SLURM_SUBMIT_DIR"] = str(root / "vllm_playground")
    return env


def validate_preflight(proof, root, backend, revisions):
    if proof.get("backend") != backend:
        raise ValueError("Preflight backend does not match the requested backend")
    if (
        Path(proof.get("vllm_source", "")).resolve()
        != (root / "vllm/vllm/__init__.py").resolve()
    ):
        raise ValueError("Preflight imported another vLLM source tree")
    if not proof.get("cuda_available"):
        raise ValueError("CUDA is unavailable in the server environment")
    expected_class = (
        "vllm.v1.core.rust_block_pool.RustBlockPool"
        if backend == "rust"
        else "vllm.v1.core.block_pool.BlockPool"
    )
    if proof.get("pool_class") != expected_class:
        raise ValueError("Preflight selected another pool implementation")
    for key, field in (("parent", "parent_commit"), ("vllm", "vllm_commit")):
        if proof.get(field) != revisions[key]["commit"]:
            raise ValueError(f"Preflight {field} does not match this checkout")
    source_hashes = proof.get("runtime_source_sha256")
    if (
        not isinstance(source_hashes, dict)
        or not source_hashes
        or any(
            not isinstance(path, str)
            or not path
            or not isinstance(digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            for path, digest in source_hashes.items()
        )
    ):
        raise ValueError("Preflight requires valid runtime source SHA-256 hashes")
    if backend == "rust":
        if (
            proof.get("build_profile") != "release"
            or proof.get("native_api_version", 0) < 2
        ):
            raise ValueError("A V2 release extension is required")
        if proof.get("native_owner_class", "").rsplit(".", 1)[-1] != "NativeBlockPool":
            raise ValueError("Preflight did not verify the native pool owner")
        path = Path(proof.get("extension", ""))
        if not path.is_file() or hashlib.sha256(
            path.read_bytes()
        ).hexdigest() != proof.get("extension_sha256"):
            raise ValueError(
                "Preflight native binary hash does not match its loaded file"
            )


def validate_attestations(folder, proof, root, backend, revisions):
    files = sorted(folder.glob("*.json"))
    if not files:
        raise ValueError(
            "No server-worker pool attestation was produced; do not label this a verified backend run"
        )
    records = []
    for path in files:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("attestation_format") != 1 or record.get("backend") != backend:
            raise ValueError(f"Unexpected serving attestation: {path}")
        if not isinstance(record.get("pid"), int) or record["pid"] <= 0:
            raise ValueError("Serving attestation has no valid worker PID")
        validate_preflight({**record, "cuda_available": True}, root, backend, revisions)
        if record["runtime_source_sha256"] != proof["runtime_source_sha256"]:
            raise ValueError("The serving worker loaded different runtime source files")
        if backend == "rust" and (
            record.get("extension_sha256") != proof["extension_sha256"]
            or Path(record["extension"]).resolve() != Path(proof["extension"]).resolve()
        ):
            raise ValueError("The serving worker loaded another Rust binary")
        config = record.get("configuration", {})
        if (
            not isinstance(config.get("num_gpu_blocks"), int)
            or config["num_gpu_blocks"] <= 1
        ):
            raise ValueError("Serving attestation has an invalid pool capacity")
        if (
            not isinstance(config.get("enable_caching"), bool)
            or config.get("hash_block_size", 0) <= 0
        ):
            raise ValueError("Serving attestation has invalid cache settings")
        records.append(record)
    if any(
        record["configuration"] != records[0]["configuration"] for record in records
    ):
        raise ValueError("Serving workers report inconsistent pool configurations")
    return records


def validate_test_report(path):
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    totals = {
        key: sum(int(suite.get(key, 0)) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }
    if totals["tests"] <= 0 or any(
        totals[key] for key in ("failures", "errors", "skipped")
    ):
        raise ValueError(f"Normal vLLM tests must run and pass without skips: {totals}")
    return totals


def validate_environment_log(path, expected_source):
    # env.txt prints the import spelling; resolve it so a legitimate symlink
    # to the same installation is not mistaken for another source checkout.
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.partition(" | torch")[0].split(maxsplit=2)
        if len(fields) == 3 and fields[0] == "vllm":
            if Path(fields[2]).resolve() == Path(expected_source).resolve():
                return
            raise ValueError("The job's environment log points to another vLLM source")
    raise ValueError("The job's environment log has no vLLM import path")


def workload_summary(folder, require_success):
    path = folder / "sweep_scheduler_summary.csv"
    with path.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    if not rows:
        raise ValueError("The workload did not produce summary rows")
    report = []
    for row in rows:
        requests = int(float(row["requests"]))
        successes = int(float(row["successes"]))
        if requests <= 0 or successes < 0 or successes > requests:
            raise ValueError("Invalid request/success counts in workload summary")
        if require_success and successes != requests:
            raise ValueError(
                "The workload smoke has failed requests; inspect its logs before longer runs"
            )
        report.append(
            {
                "rate": float(row["rate"]),
                "rep": int(float(row["rep"])),
                "requests": requests,
                "successes": successes,
                "failures": requests - successes,
                "client_max_lag_ms": float(row["client_max_lag_ms"]),
            }
        )
    return report


class Journal:
    def __init__(self, output, metadata):
        self.output = output
        output.mkdir(parents=True, exist_ok=False)
        (output / "logs").mkdir()
        self.data = {**metadata, "status": "running", "commands": [], "workloads": []}
        self.save()

    def save(self):
        (self.output / "comparison.json").write_text(
            json.dumps(self.data, indent=2) + "\n", encoding="utf-8"
        )

    def run(self, label, command, cwd, env):
        logfile = self.output / "logs" / f"{label}.log"
        print(f"Running {label}; log: {logfile}", flush=True)
        started = time.monotonic()
        with logfile.open("x", encoding="utf-8") as file:
            result = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                stdout=file,
                stderr=subprocess.STDOUT,
                check=False,
            )
        self.data["commands"].append(
            {
                "label": label,
                "argv": [str(item) for item in command],
                "cwd": str(cwd),
                "returncode": result.returncode,
                "environment": {
                    key: env[key]
                    for key in (
                        "VLLM_KV_CACHE_BACKEND",
                        ATTESTATION_ENV,
                        "PYTHONPATH",
                        "SLURM_SUBMIT_DIR",
                        "VIRTUAL_ENV",
                        "HF_HUB_OFFLINE",
                        "TRANSFORMERS_OFFLINE",
                    )
                    if key in env
                },
                "elapsed_s": time.monotonic() - started,
                "log": str(logfile),
            }
        )
        self.save()
        if result.returncode:
            raise RuntimeError(
                f"{label} failed with exit {result.returncode}; see {logfile}"
            )


def workload_command(root, experiment, tag, backend):
    return [
        "bash",
        str(root / "vllm_playground/run.sh"),
        "--local",
        experiment,
        "--only",
        "scheduler",
        "--tag",
        f"{tag}_{backend}",
    ]


def run_comparison(args, root, configurations, revisions, output, tag):
    venv = configurations["smoke"]["venv"]
    if os.name != "posix" or not (3, 10) <= sys.version_info[:2] < (3, 14):
        raise ValueError(
            "Execution needs the supported Linux/Python vLLM environment; --plan works locally"
        )
    if Path(sys.prefix).resolve() != venv:
        raise ValueError(f"Activate the configured server environment first: {venv}")
    if args.model is None or not args.model.is_dir():
        raise ValueError(
            "--execute requires --model pointing to an existing local model directory"
        )
    trace = root / "vllm_playground/AzureLLMInferenceTrace_conv_1week.csv"
    if not trace.is_file():
        raise ValueError(f"The existing workload trace is missing: {trace}")
    phases = ["smoke"] + ([args.experiment] if args.mode == "scheduler" else [])
    for experiment in phases:
        for backend in ("python", "rust"):
            destination = (
                root / "vllm_playground/results" / f"{experiment}_{tag}_{backend}"
            )
            if destination.exists():
                raise ValueError(
                    f"Refusing to overwrite existing workload results: {destination}"
                )
    metadata = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "tag": tag,
        "root": str(root),
        "revisions": revisions,
        "mode": args.mode,
        "experiment": args.experiment,
        "configuration_sha256": {
            name: hashlib.sha256(Path(config["path"]).read_bytes()).hexdigest()
            for name, config in configurations.items()
        },
        "source_sha256": {
            relative: hashlib.sha256((root / relative).read_bytes()).hexdigest()
            for relative in (
                "rust_kv_cache/run_v2_comparison.py",
                "rust_kv_cache/check_backend.py",
                "rust_kv_cache/benchmark_inference.py",
                "vllm_playground/run.sh",
                "vllm_playground/slurms/_job.slurm",
                "vllm_playground/bench/resolve.py",
                "vllm_playground/workload_sim/metrics.py",
            )
        },
        "scope": "normal tests, real inference, and existing HTTP workload framework; no GPU result is assumed before execution",
    }
    journal = Journal(output, metadata)
    proofs = {}
    try:
        for backend in ("python", "rust"):
            env = command_environment(os.environ, root, backend)
            proof_path = output / f"preflight-{backend}.json"
            journal.run(
                f"preflight-{backend}",
                [
                    sys.executable,
                    "-B",
                    str(root / "rust_kv_cache/check_backend.py"),
                    "--backend",
                    backend,
                    "--require-cuda",
                    "--output",
                    str(proof_path),
                ],
                root,
                env,
            )
            proof = json.loads(proof_path.read_text(encoding="utf-8"))
            validate_preflight(proof, root, backend, revisions)
            if (
                Path(proof["python_executable"]).parent.resolve()
                != (venv / "bin").resolve()
            ):
                raise ValueError(
                    "Preflight did not use the configured server Python environment"
                )
            proofs[backend] = proof
        env = command_environment(os.environ, root, "python")
        env["PYO3_PYTHON"] = sys.executable
        journal.run(
            "rust-tests",
            [
                "cargo",
                "test",
                "--offline",
                "--locked",
                "--manifest-path",
                str(root / "rust_kv_cache/Cargo.toml"),
            ],
            root,
            env,
        )
        test_files = sorted(
            (root / "vllm/tests/v1/core").glob("test_rust_block_pool*.py")
        )
        if not test_files:
            raise ValueError("The normal-import Rust backend tests are missing")
        junit = output / "normal-tests.xml"
        journal.run(
            "normal-vllm-tests",
            [
                sys.executable,
                "-B",
                "-m",
                "pytest",
                "--noconftest",
                "-q",
                *[str(path) for path in test_files],
                "--junitxml",
                str(junit),
            ],
            root / "vllm",
            env,
        )
        journal.data["normal_tests"] = validate_test_report(junit)
        journal.save()
        for backend in ("python", "rust"):
            env = command_environment(os.environ, root, backend)
            inference_output = output / f"inference-{backend}"
            command = [
                sys.executable,
                "-B",
                str(root / "rust_kv_cache/benchmark_inference.py"),
                "--backend",
                backend,
                "--model",
                str(args.model.resolve()),
                "--prompt-lengths",
                "16",
                "128",
                "--requests",
                "4",
                "--output-tokens",
                "8",
                "--max-model-len",
                "512",
                "--warmups",
                "1",
                "--trials",
                "3",
                "--output",
                str(inference_output),
            ]
            if backend == "rust":
                command.extend(
                    ["--compare-to", str(output / "inference-python/outputs.json")]
                )
            journal.run(f"inference-{backend}", command, root, env)
        inference = json.loads(
            (output / "inference-rust/outputs.json").read_text(encoding="utf-8")
        )
        if (
            inference.get("cross_backend_equivalence")
            != "passed exact token-ID comparison"
        ):
            raise ValueError(
                "The real inference smoke did not establish exact Python/Rust output equivalence"
            )
        for experiment in phases:
            records = {}
            for backend in ("python", "rust"):
                attestation = output / f"runtime-{experiment}-{backend}"
                attestation.mkdir(exist_ok=False)
                env = command_environment(os.environ, root, backend, attestation)
                journal.run(
                    f"workload-{experiment}-{backend}",
                    workload_command(root, experiment, tag, backend),
                    root / "vllm_playground",
                    env,
                )
                evidence = validate_attestations(
                    attestation, proofs[backend], root, backend, revisions
                )
                if any(
                    Path(item["python_executable"]).parent.resolve()
                    != (venv / "bin").resolve()
                    for item in evidence
                ):
                    raise ValueError("A serving worker used another Python environment")
                folder = (
                    root
                    / "vllm_playground/results"
                    / f"{experiment}_{tag}_{backend}"
                    / "scheduler"
                )
                validate_environment_log(
                    folder / "env.txt", proofs[backend]["vllm_source"]
                )
                summary = workload_summary(
                    folder, require_success=experiment == "smoke"
                )
                records[backend] = evidence[0]["configuration"]
                journal.data["workloads"].append(
                    {
                        "experiment": experiment,
                        "backend": backend,
                        "results": str(folder),
                        "attestations": [
                            str(path) for path in sorted(attestation.glob("*.json"))
                        ],
                        "summary": summary,
                    }
                )
                journal.save()
            if records["python"] != records["rust"]:
                raise ValueError(
                    "Python/Rust serving pool configurations differ; inspect capacity and cache settings before comparing"
                )
        journal.data["status"] = "completed"
        journal.save()
    except BaseException as error:
        journal.data["status"] = "failed"
        journal.data["error"] = f"{type(error).__name__}: {error}"
        journal.save()
        raise
    return journal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Run tests, a real inference smoke, then sequential HTTP workload smokes",
    )
    parser.add_argument(
        "--plan", action="store_true", help="Print the read-only plan (the default)"
    )
    parser.add_argument("--mode", choices=["smoke", "scheduler"], default="smoke")
    parser.add_argument(
        "--allow-long-run",
        action="store_true",
        help="Explicitly allow the scheduler sweep after all smoke gates pass",
    )
    parser.add_argument(
        "--experiment",
        default="baseline_v1",
        help="Existing scheduler experiment for --mode scheduler",
    )
    parser.add_argument("--model", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--tag",
        help="Fresh result tag; otherwise a unique timestamp/random tag is generated",
    )
    parser.add_argument("--expect-parent")
    parser.add_argument("--expect-vllm")
    args = parser.parse_args()
    if args.execute and args.plan:
        parser.error("Choose --plan or --execute")
    if args.execute and args.mode == "scheduler" and not args.allow_long_run:
        parser.error("Long scheduler sweeps require --allow-long-run")
    if args.mode == "scheduler" and args.experiment == "smoke":
        parser.error("Use --mode smoke for the smoke experiment")
    tag = args.tag or "kv-v2-" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    ) + "-" + secrets.token_hex(3)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", tag):
        parser.error("Tags may contain letters, numbers, underscores, and hyphens")
    output = (
        args.output or ROOT / "benchmarks/results/rust-kv-cache-v2" / tag
    ).resolve()
    if output.exists():
        parser.error(
            "Choose a new output directory; previous records are not overwritten"
        )
    try:
        revisions = checkout_info(ROOT, args.expect_parent, args.expect_vllm)
        configurations = {"smoke": server_config(ROOT, "smoke")}
        if args.mode == "scheduler":
            configurations[args.experiment] = server_config(ROOT, args.experiment)
            if (
                configurations[args.experiment]["server"]
                != configurations["smoke"]["server"]
            ):
                raise ValueError(
                    "Smoke and scheduler experiments use different server settings; review them before automatic comparison"
                )
        print(
            json.dumps(
                {
                    "mode": "execute" if args.execute else "plan",
                    "output": str(output),
                    "tag": tag,
                    "revisions": revisions,
                    "server_venv": str(configurations["smoke"]["venv"]),
                    "model": str(args.model)
                    if args.model
                    else "REQUIRED FOR EXECUTION",
                },
                indent=2,
            )
        )
        print(
            "Gates: normal backend preflights -> Rust tests -> normal vLLM tests (no skips) -> exact real-inference output comparison"
        )
        for experiment in ["smoke"] + (
            [args.experiment] if args.mode == "scheduler" else []
        ):
            for backend in ("python", "rust"):
                print(
                    backend
                    + ": "
                    + shlex.join(workload_command(ROOT, experiment, tag, backend))
                )
        if not args.execute:
            print(
                "Plan only: no tests/workloads launched, dependencies installed, or outputs created. Use --execute on an allocated GPU node."
            )
            return
        journal = run_comparison(args, ROOT, configurations, revisions, output, tag)
        print(f"Completed. Evidence: {journal.output / 'comparison.json'}")
        print(
            "For Grafana, copy the workload result directories and use: RESULTS_DIR=../results docker compose run --rm loader"
        )
        print(
            "Compare the Python/Rust experiment tags in separate Grafana tabs; offline inference CSVs use another schema."
        )
    except (
        OSError,
        ValueError,
        RuntimeError,
        ET.ParseError,
        subprocess.SubprocessError,
    ) as error:
        parser.exit(1, f"STOP: {error}\n")


if __name__ == "__main__":
    main()
