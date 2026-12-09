"""Run unchanged, model-free vLLM tests with explicit backend evidence.

Python runs the complete prefix-cache file plus seven original block/free-list
tests. Rust runs only eleven supported real-KVCacheManager test functions.
Direct Python BlockPool/map fixtures, hybrid specs, EAGLE, events and mismatched
hash block sizes are not presented as tests of the Rust implementation.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
PREFIX = ROOT / "vllm/tests/v1/core/test_prefix_caching.py"
UTILS = ROOT / "vllm/tests/v1/core/test_kv_cache_utils.py"
RUST_TESTS = [
    "test_prefill",
    "test_decode",
    "test_evict",
    "test_hash_block_correct_reuse",
    "test_computed_blocks_not_evicted",
    "test_basic_prefix_caching_disabled",
    "test_mm_prefix_caching",
    "test_cache_key_salting",
    "test_prefill_not_enough_free_blocks_with_computed_blocks",
    "test_reset_prefix_cache",
    "test_prefix_cache_stats_disabled",
]
QUEUE_TESTS = [
    "test_kv_cache_block",
    "test_kv_cache_block_uses_slots",
    "test_free_kv_cache_block_queue_initialization",
    "test_free_kv_cache_block_queue_operations",
    "test_free_kv_cache_block_queue_append_n",
    "test_free_kv_cache_block_queue_popleft_n",
    "test_free_kv_cache_block_queue_get_all_free_blocks",
]


def junit_counts(path):
    cases = list(ET.parse(path).getroot().iter("testcase"))
    return {
        "tests": len(cases),
        "skipped": sum(case.find("skipped") is not None for case in cases),
        "failures": sum(case.find("failure") is not None for case in cases),
        "errors": sum(case.find("error") is not None for case in cases),
    }


def run_tests(label, selected, backend, destination):
    environment = dict(os.environ)
    environment["VLLM_KV_CACHE_BACKEND"] = backend
    environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.pop("VLLM_KV_CACHE_ATTESTATION_DIR", None)
    attestation = destination / (label + "-pool-evidence")
    if backend == "rust":
        environment["VLLM_KV_CACHE_ATTESTATION_DIR"] = str(attestation)
    xml = destination / (label + ".xml")
    command = [
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "-s",
        "--noconftest",
        "-p",
        "no:cacheprovider",
        "-q",
        "-rA",
        *selected,
        "--junitxml",
        str(xml),
    ]
    with (destination / (label + ".txt")).open("x", encoding="utf-8") as output:
        output.write("COMMAND: " + json.dumps(command) + "\n")
        output.flush()
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        for line in process.stdout:
            output.write(line)
            output.flush()
            print(line, end="", flush=True)
        code = process.wait()
    counts = junit_counts(xml) if xml.exists() else None
    record = {
        "label": label,
        "backend": backend,
        "selected_node_ids": selected,
        "exit_code": code,
        "counts": counts,
    }
    if (
        code
        or not counts
        or counts["tests"] == 0
        or any(counts[key] for key in ("skipped", "failures", "errors"))
    ):
        raise RuntimeError(
            "Original-test gate did not fully pass: " + json.dumps(record)
        )
    if backend == "rust":
        files = list(attestation.glob("pool-*.json"))
        if not files:
            raise RuntimeError(
                "No actual Rust manager-construction evidence was written"
            )
        for path in files:
            proof = json.loads(path.read_text())
            if (
                proof["backend"] != "rust"
                or proof["pool_class"] != "vllm.v1.core.rust_block_pool.RustBlockPool"
            ):
                raise RuntimeError(
                    "Original tests did not select the actual RustBlockPool"
                )
            if (
                not proof["native_owner_class"].endswith(".NativeBlockPool")
                or proof["native_api_version"] != 2
                or proof["build_profile"] != "release"
            ):
                raise RuntimeError(
                    "Original tests did not use the API2 release native owner"
                )
        record["actual_rust_manager_pool_records"] = len(files)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    records = []
    code = 0
    error = None
    try:
        records.append(
            run_tests("python-original-prefix", [str(PREFIX)], "python", args.output)
        )
        records.append(
            run_tests(
                "python-original-free-queue",
                [str(UTILS) + "::" + name for name in QUEUE_TESTS],
                "python",
                args.output,
            )
        )
        records.append(
            run_tests(
                "rust-original-supported-manager",
                [str(PREFIX) + "::" + name for name in RUST_TESTS],
                "rust",
                args.output,
            )
        )
    except Exception as exception:
        code = 1
        error = repr(exception)
        print("STOPPED:", error, flush=True)
    finally:
        (args.output / "result.json").write_text(
            json.dumps(
                {
                    "scope": __doc__,
                    "exit_code": code,
                    "error": error,
                    "runs": records,
                    "excluded_rust_scopes": [
                        "Direct Python BlockPool/map fixtures",
                        "Foreign noncanonical block fixtures",
                        "Hybrid/multigroup/sliding/Mamba",
                        "EAGLE/context parallelism",
                        "KV events/metrics collector",
                        "Different hash/attention block sizes",
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    raise SystemExit(code)


if __name__ == "__main__":
    main()
