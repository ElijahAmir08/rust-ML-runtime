"""Actual CUDA forward/decode correctness with random local model weights.

No model is downloaded. Results are backend-equivalence evidence only, with
no connection to Qwen2.5-7B quality, V100 timing, or inference speedup.
"""

import argparse
import json
import os
from pathlib import Path


def create_model(destination):
    import torch
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from transformers import PreTrainedTokenizerFast, Qwen2Config, Qwen2ForCausalLM

    marker = destination / "random-fixture.json"
    if marker.exists():
        return
    if destination.exists() and any(destination.iterdir()):
        raise RuntimeError("Refusing an existing unmarked model directory")
    destination.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(263)
    config = Qwen2Config(
        vocab_size=256,
        hidden_size=128,
        intermediate_size=256,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=2,
        max_position_embeddings=128,
        bos_token_id=2,
        eos_token_id=1,
        pad_token_id=3,
        tie_word_embeddings=False,
    )
    model = Qwen2ForCausalLM(config)
    model.save_pretrained(destination, safe_serialization=True)
    vocabulary = {"<unk>": 0, "<eos>": 1, "<bos>": 2, "<pad>": 3}
    for token in range(4, 256):
        vocabulary["t" + str(token)] = token
    tokenizer = Tokenizer(WordLevel(vocabulary, unk_token="<unk>"))
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        unk_token="<unk>",
        eos_token="<eos>",
        bos_token="<bos>",
        pad_token="<pad>",
        model_max_length=128,
    )
    tokenizer.save_pretrained(destination)
    marker.write_text(
        json.dumps(
            {
                "scope": "Tiny random Qwen2 CUDA correctness fixture; not pretrained",
                "seed": 263,
                "parameter_count": sum(
                    parameter.numel() for parameter in model.parameters()
                ),
                "config": config.to_dict(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def inference(backend, model, output, compare_to=None):
    os.environ["VLLM_KV_CACHE_BACKEND"] = backend
    # Keep the tiny correctness run in one process so actual pool ownership
    # can be inspected, without relying on a server or GPU benchmark timing.
    os.environ["VLLM_ENABLE_V1_MULTIPROCESSING"] = "0"
    import torch
    import vllm
    from vllm import LLM, SamplingParams
    from vllm.v1.core.rust_kv_attestation import pool_metadata

    expected_source = Path(__file__).resolve().parents[1] / "vllm/vllm/__init__.py"
    if Path(vllm.__file__).resolve() != expected_source:
        raise RuntimeError("The modified V2 vLLM source is not the imported package")
    if not torch.cuda.is_available():
        raise RuntimeError("The tiny correctness run requires actual CUDA execution")
    llm = LLM(
        model=str(model),
        tokenizer=str(model),
        dtype="float16",
        seed=263,
        tensor_parallel_size=1,
        distributed_executor_backend="uni",
        attention_backend="TRITON_ATTN",
        enforce_eager=True,
        max_model_len=128,
        max_num_seqs=2,
        max_num_batched_tokens=128,
        block_size=16,
        num_gpu_blocks_override=64,
        gpu_memory_utilization=0.20,
        enable_prefix_caching=True,
        enable_chunked_prefill=True,
        async_scheduling=False,
        disable_log_stats=True,
    )
    sampling = SamplingParams(temperature=0, max_tokens=8, ignore_eos=True)
    prompts = [
        {"prompt_token_ids": list(range(4, 52))},
        {"prompt_token_ids": list(range(4, 51)) + [80]},
    ]
    tokens = []
    cached_tokens = []
    # A second pass reuses finalized prefix blocks from the first pass.
    for _ in range(2):
        results = llm.generate(prompts, sampling, use_tqdm=False)
        if len(results) != len(prompts) or len(results) != 2:
            raise RuntimeError(
                "The actual engine did not return both requested results"
            )
        for result in results:
            ids = list(result.outputs[0].token_ids)
            if len(ids) != 8:
                raise RuntimeError("The actual decode did not produce eight tokens")
            tokens.append(ids)
            cached_tokens.append(result.num_cached_tokens)
    if tokens[:2] != tokens[2:]:
        raise RuntimeError("Repeated deterministic requests changed their outputs")
    if not all(count is not None and count > 0 for count in cached_tokens[2:]):
        raise RuntimeError(
            "The second pass did not reuse any actual prefix-cache tokens"
        )
    pool = llm.llm_engine.engine_core.engine_core.scheduler.kv_cache_manager.block_pool
    metadata = pool_metadata(pool, backend)
    if pool.get_num_free_blocks() != 63:
        raise RuntimeError("Finished requests did not return the non-null cache blocks")
    torch.cuda.synchronize()
    record = {
        "scope": "Actual tiny RANDOM Qwen2 prefill/decode correctness; no performance claim",
        "backend": backend,
        "model": str(model),
        "vllm_source": vllm.__file__,
        "vllm_version": vllm.__version__,
        "torch_version": torch.__version__,
        "cuda_version": torch.version.cuda,
        "gpu": torch.cuda.get_device_name(0),
        "compute_capability": torch.cuda.get_device_capability(0),
        "attention_backend": "TRITON_ATTN",
        "dtype": "float16",
        "enforce_eager": True,
        "token_ids": tokens,
        "num_cached_tokens": cached_tokens,
        "pool": metadata,
        "final_free_blocks": pool.get_num_free_blocks(),
        "cross_backend_equivalence": "not requested",
    }
    if compare_to is not None:
        baseline = json.loads(compare_to.read_text(encoding="utf-8"))
        if baseline["backend"] != "python" or baseline["model"] != str(model):
            raise RuntimeError("Use the Python baseline from this same model directory")
        if baseline["token_ids"] != tokens:
            raise RuntimeError("Python and Rust produced different greedy token IDs")
        if baseline["pool"]["configuration"] != metadata["configuration"]:
            raise RuntimeError("The compared pool configurations differ")
        record["cross_backend_equivalence"] = "passed exact token-ID comparison"
    with output.open("x", encoding="utf-8") as result_file:
        result_file.write(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create-model", action="store_true")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--backend", choices=("python", "rust"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--compare-to", type=Path, help="Python baseline JSON")
    args = parser.parse_args()
    if args.create_model:
        create_model(args.model)
    else:
        if args.backend is None or args.output is None:
            parser.error("Inference requires --backend and --output")
        if args.output.exists():
            parser.error("Choose a fresh output file; results are not overwritten")
        if args.compare_to is not None and args.backend != "rust":
            parser.error(
                "Use --compare-to for the Rust run against its Python baseline"
            )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        inference(args.backend, args.model.resolve(), args.output, args.compare_to)


if __name__ == "__main__":
    main()
