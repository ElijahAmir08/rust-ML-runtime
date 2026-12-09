## This is brief instructions on how to set up vllm repo in dev mode
*The instructions are based off the ones found here: https://docs.vllm.ai/en/latest/contributing/index.html#developing*

- Make you hav cded into the vllm repo
- if uv isnt installed run `python -m pip install uv`
```
uv venv --python 3.12 --seed --managed-python
source .venv/bin/activate
uv pip install torch torchvision torchaudio --extra-index-url https://download.pytorch.org/whl/cu129
cd requirements
grep -v '^torch==' cuda.txt | uv pip install -r -
cd ..
uv pip install setuptools_scm
export MAX_JOBS=4
export CUDA_HOME=/sw/cuda/cuda-12.9
export TORCH_CUDA_ARCH_LIST="7.0"
uv pip install -e . --no-build-isolation
uv pip install pandas   # needed by vllm_playground/workload_sim; not a vLLM dependency
```

### Optional: NIXL, for disaggregated prefill/decode (P/D)
vLLM's `NixlConnector` moves the KV cache from the prefill GPU to the decode GPU with NIXL. Install it
**into the vllm venv** (with it activated, or with `VIRTUAL_ENV` pointing at it):
```
uv pip install "nixl>=0.7.1,<0.10.0"
```
- The version range comes from `requirements/kv_connectors.txt`. It adds just `nixl` and `nixl-cu12`
  (which bundles its own CUDA-enabled UCX); it leaves torch alone.
- Don't install it into a fresh/empty venv: there the resolver also pulls the newest torch (CUDA 13).
- Check it: `python -c "import nixl._api"`, then on a GPU node from `vllm_playground/`:
  `mkdir -p results/nixl_check && sbatch slurms/nixl_check.slurm` (2-GPU transfer test, see `bench/nixl_check.py`).
- Remove it: `uv pip uninstall nixl nixl-cu12`.




### Optional: Rust KV-cache backend
The steps above are all you need for the default (Python) KV cache: vLLM only loads the Rust block pool when
`VLLM_KV_CACHE_BACKEND=rust` is set. To run experiments with the Rust backend, also build the Rust extension
**into this venv** (needs a Rust toolchain from [rustup](https://www.rust-lang.org/tools/install), Rust ≥ 1.85).
From the project root (`rust-ML-runtime/`, one level above `vllm/`):
```
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh   # once, if `cargo` isn't installed
export PATH="$HOME/.cargo/bin:$PATH"
unset CONDA_PREFIX      # maturin refuses to run if a conda env and the venv are both active
source vllm/.venv/bin/activate
uv pip install --python vllm/.venv/bin/python --no-deps 'maturin>=1.16,<2'
python -m maturin develop --uv --manifest-path rust_kv_cache/Cargo.toml --release --locked
```
- Check it: `python -c 'import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)'` must print `0.2.0 2 release`.
- Rebuild after changing anything in `rust_kv_cache/src/`.
- Using it in experiments: see "Python vs Rust KV cache in serving" in `docs/REPRODUCING-RESULTS.md`.
