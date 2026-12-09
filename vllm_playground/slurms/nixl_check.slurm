#!/bin/bash -l
#SBATCH -N 1 -n 1 -p gpu --gres=gpu:2 -c 8 --mem=32G -t 0:20:00
#SBATCH -J nixl_check -o results/nixl_check/slurm-%j.out
# Does NIXL (vLLM's P/D KV transport) work on this cluster? Prints the node's GPU interconnect and RDMA
# devices, then runs bench/nixl_check.py: one process per GPU, decode READs a 256 MB buffer from prefill.
# From vllm_playground/:  mkdir -p results/nixl_check && sbatch slurms/nixl_check.slurm
set -uo pipefail
cd "${SLURM_SUBMIT_DIR:-$(pwd)}"
export CUDA_HOME=/sw/cuda/cuda-12.9
source ../vllm/.venv/bin/activate

echo "== $(hostname), CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"
nvidia-smi topo -m
echo "== RDMA devices"; ls /sys/class/infiniband 2>/dev/null || echo none
lsmod | grep -E "nvidia_peermem|nv_peer_mem|gdrdrv" || echo "no GPUDirect RDMA module (nvidia_peermem/gdrdrv)"

IFS=, read -r GPU_P GPU_D <<< "$CUDA_VISIBLE_DEVICES"
XDIR=$(mktemp -d)
export UCX_PROTO_INFO=y   # UCX prints the transport it chose for each transfer
FAIL=0
for MB in 16 64 256 1024; do   # ~280 to ~18,000 tokens of Qwen2.5-7B KV
  echo "== NIXL READ, $MB MB, GPU $GPU_D <- GPU $GPU_P"
  CUDA_VISIBLE_DEVICES=$GPU_P python bench/nixl_check.py prefill "$XDIR/$MB" "$MB" &
  CUDA_VISIBLE_DEVICES=$GPU_D python bench/nixl_check.py decode "$XDIR/$MB" "$MB"; D=$?
  wait $!; P=$?
  echo "exit codes: decode $D, prefill $P"
  [ $D -eq 0 ] && [ $P -eq 0 ] || FAIL=1
done
rm -rf "$XDIR"
echo "== $( [ $FAIL -eq 0 ] && echo PASS || echo FAIL )"
exit $FAIL
