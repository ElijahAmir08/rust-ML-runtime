"""Prepare an isolated CUDA environment for a tiny random-model correctness check.

This is not a V100, Qwen2.5-7B, or inference-performance experiment. Source
stays in the V2 checkout; dependencies and build files use our owned EXT4 root.
Run --setup first. --test runs normal source tests; --smoke is opt-in.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
if platform.system() != "Linux" or sys.version_info[:2] != (3, 12):
    raise SystemExit("Use the existing Ubuntu Python 3.12 interpreter")
EXTERNAL = Path("/home/mitch/codex-rust-kv-v2-20261208")
OWNER = {"task": "cmpsc263-rust-kv-v2-20261208", "source_root": str(ROOT)}
if EXTERNAL.is_symlink() or EXTERNAL.resolve() != EXTERNAL:
    raise RuntimeError("Dependency root must not be a symlink")
if not (EXTERNAL / "owner.json").exists():
    raise RuntimeError("Run the owned normal-environment migration first")
if json.loads((EXTERNAL / "owner.json").read_text()) != OWNER:
    raise RuntimeError("Dependency directory belongs to a different workspace")
STATE = EXTERNAL / "gpu"
NORMAL = EXTERNAL / "normal"
LEGACY = ROOT / "target/normal-env"
# The CPU dependency copy can take a while on DrvFS. Reuse this V2-only
# verified toolchain until its isolated EXT4 copy is complete.
RUST_TOOLS = NORMAL
if not (NORMAL / "cargo-home/bin/cargo").exists() or not any(
    (NORMAL / "rustup-home/toolchains").glob("*")
):
    RUST_TOOLS = LEGACY
LINKER = RUST_TOOLS / "tools/zigcc"
GPU_CC = STATE / "tools/zigcc-with-python-headers"
UV = NORMAL / "tools/uv"
VENV = STATE / "venv-gpu"
PYTHON = VENV / "bin/python"
BASE = "a26e8dc7ff2111a005144d775ecf9cebf56c45b2"
WHEEL_NAME = "vllm-0.18.1.dev13+ga26e8dc7f-cp38-abi3-manylinux_2_31_x86_64.whl"
WHEEL_URL = "https://wheels.vllm.ai/" + BASE + "/" + WHEEL_NAME.replace("+", "%2B")
WHEEL = STATE / "artifacts" / WHEEL_NAME
RUN_ID = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:6]
LOGS = ROOT / "target/normal-env/gpu-logs" / RUN_ID
LOGS.mkdir(parents=True, exist_ok=False)
COMMANDS = []
ARTIFACTS = []
ENV = dict(os.environ)
for name, relative in {
    "UV_CACHE_DIR": "uv-cache",
    "PIP_CACHE_DIR": "pip-cache",
    "XDG_CACHE_HOME": "xdg-cache",
    "TMPDIR": "tmp",
    "TORCHINDUCTOR_CACHE_DIR": "torchinductor",
    "TORCH_EXTENSIONS_DIR": "torch-extensions",
    "TRITON_CACHE_DIR": "triton-cache",
    "HF_HOME": "huggingface-cache",
}.items():
    destination = STATE / relative
    destination.mkdir(parents=True, exist_ok=True)
    ENV[name] = str(destination)
ENV.update(
    {
        "UV_NO_CACHE": "1",
        "UV_PYTHON_DOWNLOADS": "never",
        "UV_INDEX_URL": "https://pypi.org/simple",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "263",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTHONPATH": str(ROOT / "vllm"),
        "VIRTUAL_ENV": str(VENV),
        "CARGO_HOME": str(RUST_TOOLS / "cargo-home"),
        "RUSTUP_HOME": str(RUST_TOOLS / "rustup-home"),
        "CARGO_TARGET_DIR": str(STATE / "cargo-target"),
        "PYO3_PYTHON": str(PYTHON),
        "CC": str(GPU_CC if GPU_CC.exists() else LINKER),
        "CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER": str(LINKER),
    }
)
ENV.pop("UV_EXTRA_INDEX_URL", None)
ENV.pop("VLLM_KV_CACHE_ATTESTATION_DIR", None)
ENV["PATH"] = (
    str(VENV / "bin")
    + ":"
    + str(NORMAL / "tools")
    + ":"
    + str(RUST_TOOLS / "cargo-home/bin")
    + ":"
    + ENV.get("PATH", "")
)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while True:
            data = source.read(1024 * 1024)
            if not data:
                break
            digest.update(data)
    return digest.hexdigest()


def run(label, command, required=True, extra_env=None, cwd=None):
    environment = dict(ENV)
    if extra_env:
        environment.update(extra_env)
    logfile = LOGS / (label + ".txt")
    print("RUN", label, flush=True)
    started = time.monotonic()
    with logfile.open("x", encoding="utf-8") as output:
        output.write("COMMAND: " + json.dumps([str(item) for item in command]) + "\n")
        output.flush()
        process = subprocess.Popen(
            [str(item) for item in command],
            cwd=ROOT if cwd is None else cwd,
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
        output.write("\nEXIT CODE: " + str(code) + "\n")
    COMMANDS.append(
        {
            "label": label,
            "exit_code": code,
            "seconds": time.monotonic() - started,
            "command": [str(item) for item in command],
            "cwd": str(ROOT if cwd is None else cwd),
            "log": str(logfile),
        }
    )
    if code and required:
        raise RuntimeError(label + " failed; see " + str(logfile))
    return code


def pip_install(label, packages, extra=()):
    run(
        label,
        [
            UV,
            "pip",
            "install",
            "--python",
            PYTHON,
            "--default-index",
            "https://pypi.org/simple",
            "--only-binary",
            ":all:",
            *extra,
            *packages,
        ],
    )


def install_headers():
    """Download/extract distro headers locally, without installing OS packages."""
    headers = STATE / "python-headers"
    packages = headers / "packages"
    packages.mkdir(parents=True, exist_ok=True)
    run(
        "installed-python-package-version", ["dpkg-query", "-W", "libpython3.12-stdlib"]
    )
    run("python-dev-candidate", ["apt-cache", "policy", "libpython3.12-dev"])
    code = run(
        "download-python-dev-headers",
        ["apt-get", "download", "libpython3.12-dev"],
        cwd=packages,
        required=False,
    )
    if code:
        # The preexisting apt index can reference a superseded security build.
        # Keep the same upstream CPython 3.12.3 ABI using Noble's retained base
        # package; apt still verifies its recorded package hash. No apt update.
        run(
            "download-python-dev-base-headers",
            ["apt-get", "download", "libpython3.12-dev=3.12.3-1"],
            cwd=packages,
        )
    files = list(packages.glob("libpython3.12-dev_*.deb"))
    if len(files) != 1:
        raise RuntimeError("Inspect the header package directory: expected one .deb")
    package = files[0]
    ARTIFACTS.append(
        {
            "path": str(package),
            "sha256": sha256(package),
            "provenance": "Ubuntu configured apt candidate; downloaded only, never installed",
        }
    )
    run("extract-python-dev-headers", ["dpkg-deb", "-x", package, headers])
    includes = headers / "usr/include/python3.12"
    arch_includes = headers / "usr/include/x86_64-linux-gnu/python3.12"
    if (
        not (includes / "Python.h").exists()
        or not (arch_includes / "pyconfig.h").exists()
    ):
        raise RuntimeError("The downloaded package lacks expected CPython headers")
    GPU_CC.parent.mkdir(parents=True, exist_ok=True)
    GPU_CC.write_text(
        "#!" + str(PYTHON) + "\n"
        "import os, sys\n"
        "args = " + repr([
            str(LINKER), "-I" + str(includes), "-I" + str(arch_includes),
            "-I" + str(headers / "usr/include"),
        ]) + "\n"
        "for argument in sys.argv[1:]:\n"
        "    if argument == '-l:libcuda.so.1':\n"
        "        args.append('/usr/lib/wsl/lib/libcuda.so.1')\n"
        "    else:\n"
        "        args.append(argument)\n"
        "os.execv(args[0], args)\n",
        encoding="utf-8",
    )
    GPU_CC.chmod(0o755)
    ENV["CC"] = str(GPU_CC)


def setup():
    if not UV.is_file():
        raise RuntimeError("The migrated isolated uv executable is absent")
    if shutil.disk_usage(EXTERNAL).free < 15 * 1024**3:
        raise RuntimeError(
            "At least 15 GiB free is needed before the isolated CUDA setup"
        )
    if not PYTHON.exists():
        if VENV.exists():
            raise RuntimeError("Inspect an existing partial GPU environment first")
        run("create-gpu-venv", [UV, "venv", "--python", sys.executable, VENV])
    pip_install(
        "torch-cu129",
        [
            "torch==2.10.0+cu129",
            "torchvision==0.25.0+cu129",
            "torchaudio==2.10.0+cu129",
        ],
        [
            "--index",
            "https://download.pytorch.org/whl/cu129",
            "--index-strategy",
            "unsafe-best-match",
        ],
    )
    # Use the pinned source's common requirements; do not silently upgrade Torch.
    constraints = STATE / "torch-constraints.txt"
    constraints.write_text(
        "torch==2.10.0+cu129\ntorchvision==0.25.0+cu129\ntorchaudio==2.10.0+cu129\ntransformers==4.57.6\n",
        encoding="utf-8",
    )
    pip_install(
        "vllm-runtime-dependencies",
        [
            "-r",
            str(ROOT / "vllm/requirements/common.txt"),
            "-c",
            str(constraints),
            "pytest==8.3.5",
            "maturin>=1.16,<2.0",
            "numba==0.61.2",
            "flashinfer-python==0.6.6",
            "nvidia-cudnn-frontend>=1.13.0,<1.19.0",
        ],
    )
    WHEEL.parent.mkdir(parents=True, exist_ok=True)
    if not WHEEL.exists():
        partial = WHEEL.with_suffix(".partial")
        if partial.exists():
            raise RuntimeError(
                "Inspect the previous partial wheel download before retrying"
            )
        print("Downloading exact source-commit CUDA wheel:", WHEEL_URL, flush=True)
        with (
            urllib.request.urlopen(WHEEL_URL, timeout=120) as source,
            partial.open("xb") as output,
        ):
            shutil.copyfileobj(source, output, length=1024 * 1024)
        partial.rename(WHEEL)
    ARTIFACTS.append(
        {
            "url": WHEEL_URL,
            "path": str(WHEEL),
            "sha256": sha256(WHEEL),
            "source_commit": BASE,
            "bytes": WHEEL.stat().st_size,
        }
    )
    pip_install("exact-commit-vllm-wheel", [str(WHEEL)], ["--no-deps"])
    run(
        "cuda-tensor-preflight",
        [
            PYTHON,
            "-B",
            "-c",
            "import torch; print('Torch', torch.__version__, 'CUDA', torch.version.cuda); "
            "assert torch.__version__ == '2.10.0+cu129'; assert torch.cuda.is_available(); "
            "print(torch.cuda.get_device_name(0), torch.cuda.get_device_capability(0), torch.cuda.get_arch_list()); "
            "a=torch.arange(8, device='cuda'); assert int((a*a).sum().item())==140; torch.cuda.synchronize(); print('CUDA tensor execution passed')",
        ],
    )
    link_wheel_artifacts()
    build()


def build():
    if not (RUST_TOOLS / "cargo-home/bin/cargo").exists() or not LINKER.exists():
        raise RuntimeError("The existing isolated V2 Rust/CC tools are absent")
    print("Using isolated V2 Rust tools:", RUST_TOOLS, flush=True)
    run(
        "build-gpu-python-rust-extension",
        [
            PYTHON,
            "-m",
            "maturin",
            "develop",
            "--uv",
            "--release",
            "--locked",
            "--manifest-path",
            ROOT / "rust_kv_cache/Cargo.toml",
            "--features",
            "pyo3/extension-module",
        ],
    )
    run(
        "gpu-source-import-proof",
        [
            PYTHON,
            "-B",
            "-c",
            "import vllm, torch, _rust_kv_cache as n; import vllm._C as c; "
            "from vllm.v1.core.kv_cache_manager import KVCacheManager; "
            "print(vllm.__file__, vllm.__version__, c.__file__, n.__file__, n.API_VERSION, n.BUILD_PROFILE); "
            "assert n.API_VERSION==2 and n.BUILD_PROFILE=='release'",
        ],
    )
    run("gpu-env-freeze", [UV, "pip", "freeze", "--python", PYTHON])


def link_wheel_artifacts():
    """Attach only generated wheel artifacts, preserving every existing file."""
    installed = VENV / "lib/python3.12/site-packages/vllm"
    source = ROOT / "vllm/vllm"
    members = list(installed.rglob("*.so"))
    version = installed / "_version.py"
    if version.is_file():
        members.append(version)
    for relative in (
        "vllm_flash_attn",
        "third_party/triton_kernels",
        "third_party/flashmla",
    ):
        directory = installed / relative
        if directory.is_dir():
            members.extend(directory.rglob("*.py"))
    attached = []
    for item in members:
        destination = source / item.relative_to(installed)
        if destination.exists():
            # Existing tracked Python files belong to the source checkout.
            if destination.suffix == ".py":
                continue
            if sha256(destination) != sha256(item):
                raise RuntimeError(
                    "Refusing a different existing compiled artifact: "
                    + str(destination)
                )
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            destination.symlink_to(item)
            action = "symlink"
        except OSError:
            shutil.copy2(item, destination)
            action = "copy"
        attached.append(
            {
                "source": str(item),
                "destination": str(destination),
                "sha256": sha256(item),
                "action": action,
            }
        )
    (LOGS / "linked-wheel-artifacts.json").write_text(
        json.dumps(attached, indent=2) + "\n", encoding="utf-8"
    )
    ARTIFACTS.extend(attached)


def test():
    code = run(
        "normal-vllm-backend-tests-gpu-env",
        [
            PYTHON,
            "-B",
            "-m",
            "pytest",
            "-s",
            "--noconftest",
            "-p",
            "no:cacheprovider",
            "-q",
            "-rA",
            ROOT / "vllm/tests/v1/core/test_rust_block_pool.py",
            "--junitxml",
            LOGS / "normal-tests.xml",
        ],
        required=False,
    )
    if code == 0:
        cases = list(ET.parse(LOGS / "normal-tests.xml").getroot().iter("testcase"))
        if len(cases) < 18 or any(
            child.tag in ("skipped", "failure", "error")
            for case in cases
            for child in case
        ):
            raise RuntimeError(
                "Normal integration gate needs all 18+ actual tests passing without skips"
            )
    return code


def test_original():
    return run(
        "original-model-free-vllm-tests",
        [
            PYTHON,
            "-B",
            ROOT / "target/normal-env/original_tests.py",
            "--output",
            LOGS / "original-tests",
        ],
        required=False,
    )


def smoke():
    helper = ROOT / "target/normal-env/tiny_gpu_smoke.py"
    if not helper.exists():
        raise RuntimeError("The explicit tiny random-model fixture helper is not ready")
    model = STATE / "tiny-random-qwen2"
    run(
        "create-random-model-fixture",
        [PYTHON, "-B", helper, "--create-model", "--model", model],
    )
    for backend in ("python", "rust"):
        run(
            "tiny-random-inference-" + backend,
            [
                PYTHON,
                "-B",
                helper,
                "--backend",
                backend,
                "--model",
                model,
                "--output",
                LOGS / (backend + "-tokens.json"),
            ],
            extra_env={
                "VLLM_KV_CACHE_BACKEND": backend,
                "VLLM_KV_CACHE_ATTESTATION_DIR": str(LOGS / (backend + "-attestation")),
            },
        )
    python = json.loads((LOGS / "python-tokens.json").read_text())
    rust = json.loads((LOGS / "rust-tokens.json").read_text())
    if python["token_ids"] != rust["token_ids"]:
        raise RuntimeError("Python and Rust backend greedy token IDs differ")
    print("Actual tiny random-model CUDA inference token IDs match", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument(
        "--headers", "--prepare-headers", dest="headers", action="store_true"
    )
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--test-original", action="store_true")
    parser.add_argument("--smoke", "--smoke-only", dest="smoke", action="store_true")
    parser.add_argument("--extra-deps", nargs="*", default=[])
    args = parser.parse_args()
    error = None
    code = 0
    try:
        if args.setup:
            setup()
        elif args.build:
            build()
        if args.headers:
            install_headers()
        if args.extra_deps:
            pip_install("extra-gpu-dependencies", args.extra_deps)
        if args.test or args.test_original:
            code = test()
        if args.test_original and code == 0:
            code = test_original()
        if args.smoke and code == 0:
            smoke()
    except Exception as exception:
        error = repr(exception)
        code = 1
        print("STOPPED:", error, flush=True)
    finally:
        result = {
            "run_id": RUN_ID,
            "source_root": str(ROOT),
            "external_dependency_root": str(STATE),
            "scope": "Actual normal vLLM imports and optional tiny RANDOM Qwen2 CUDA correctness; no pretrained download, V100, 7B, or inference-speedup claim",
            "source_base_commit": BASE,
            "wheel_url": WHEEL_URL,
            "exit_code": code,
            "error": error,
            "commands": COMMANDS,
            "artifacts": ARTIFACTS,
        }
        (LOGS / "result.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
        print("RESULT", LOGS / "result.json", flush=True)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
