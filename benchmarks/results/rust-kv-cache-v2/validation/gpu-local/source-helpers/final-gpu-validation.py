"""Exercise the committed command-line tools in the isolated local GPU env."""
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "gpu_setup_for_validation", ROOT / "target/normal-env/bootstrap_gpu.py"
)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
model = setup.STATE / "tiny-random-qwen2"
commands = []
for backend in ("python", "rust"):
    proof = setup.LOGS / ("preflight-" + backend + ".json")
    setup.run("published-preflight-" + backend, [
        setup.PYTHON, "-B", ROOT / "rust_kv_cache/check_backend.py",
        "--backend", backend, "--require-cuda", "--output", proof,
    ], extra_env={"VLLM_KV_CACHE_BACKEND": backend})
    command = [setup.PYTHON, "-B", ROOT / "rust_kv_cache/gpu_correctness_smoke.py",
               "--backend", backend, "--model", model,
               "--output", setup.LOGS / ("published-" + backend + ".json")]
    if backend == "rust":
        command += ["--compare-to", setup.LOGS / "published-python.json"]
    setup.run("published-tiny-inference-" + backend, command, extra_env={
        "VLLM_KV_CACHE_BACKEND": backend,
        "VLLM_KV_CACHE_ATTESTATION_DIR": str(setup.LOGS / ("published-worker-" + backend)),
    })
    destination = setup.LOGS / ("benchmark-driver-" + backend)
    command = [setup.PYTHON, "-B", ROOT / "rust_kv_cache/benchmark_inference.py",
               "--backend", backend, "--model", model,
               "--prompt-lengths", "16", "48", "--requests", "2",
               "--output-tokens", "8", "--max-model-len", "128",
               "--gpu-memory-utilization", "0.2", "--num-gpu-blocks-override", "64",
               "--attention-backend", "TRITON_ATTN", "--warmups", "1", "--trials", "3",
               "--output", destination]
    if backend == "rust":
        command += ["--compare-to", setup.LOGS / "benchmark-driver-python/outputs.json"]
    setup.run("actual-inference-driver-" + backend, command,
              extra_env={"VLLM_KV_CACHE_BACKEND": backend})
result = {
    "scope": "Local tiny RANDOM Qwen2 RTX2080Ti correctness and CLI validation, not V100/7B performance",
    "commands": setup.COMMANDS,
    "status": "passed",
    "source_root": str(ROOT),
    "model": str(model),
}
(setup.LOGS / "final-validation.json").write_text(json.dumps(result, indent=2) + "\n")
print("FINAL GPU VALIDATION", setup.LOGS, flush=True)
