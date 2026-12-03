"""Mock the model execution in vLLM, to measure the CPU cost of everything around it.

Start vLLM with  --worker-cls mock_gpu.MockWorker --load-format dummy  (this folder must be on PYTHONPATH;
experiments do this with "server": {"mock_gpu": {...}}, see workload_sim.md).

What still runs for real: the API server, tokenizer, scheduler, KV-cache block manager, and in the worker
everything that builds the batch and pushes it to the GPU (input ids, positions, block tables, slot mappings,
attention metadata, CUDA-graph padding), plus bookkeeping, copying the sampled tokens back, detokenizing and
streaming. The real runner still decides which requests get a token (e.g. none for a partial prefill chunk).

What is skipped, once startup is done:
  - the forward pass (all layers, attention, and so the KV-cache writes): returns a zero buffer
  - the logits matmul: returns its input unchanged
  - the sampler: random token ids, drawn below the first EOS/stop id so outputs run to max_tokens
Startup (memory profiling, warmup, CUDA-graph capture) runs the real model with dummy weights, so the KV
cache gets exactly the size a real run gets.

Settings (environment variables):
  MOCK_GPU_STEP_MS   sleep this long instead of each forward pass (default 0: instant)
  RUN_DIR            if set, write one row per engine step to $RUN_DIR/mock_steps.csv
"""
import atexit
import csv
import os
import time

import torch

from vllm import envs
from vllm.v1.outputs import SamplerOutput
from vllm.v1.worker.gpu_model_runner import GPUModelRunner
from vllm.v1.worker.gpu_worker import Worker

STEP_LOG_COLUMNS = ["unix_time", "step", "cycle_ms", "worker_ms", "num_reqs", "num_new_reqs",
                    "num_continuing_reqs", "num_scheduled_tokens", "num_finished", "num_preempted"]


class MockModelRunner(GPUModelRunner):
    """GPUModelRunner with the model execution skipped once `mock_active` is set (after startup).
    MockWorker switches an existing GPUModelRunner to this class, so it adds no __init__ of its own."""

    mock_active = False

    def start_mock(self) -> None:
        """Called by MockWorker after warmup: from now on, skip the model execution."""
        self.mock_step_s = float(os.environ.get("MOCK_GPU_STEP_MS", "0")) / 1000
        self.mock_hidden = torch.zeros(self.max_num_tokens, self.model_config.get_hidden_size(),
                                       dtype=self.dtype, device=self.device)
        # Random tokens below the first EOS/stop id (for Qwen2.5, ids from 151643 up are special tokens)
        stop_ids = [self.model_config.get_vocab_size()]
        for config in (self.model_config.hf_config.to_dict(), self.model_config.try_get_generation_config()):
            eos = config.get("eos_token_id")
            stop_ids += eos if isinstance(eos, list) else [eos] if isinstance(eos, int) else []
        self.mock_token_limit = min(stop_ids)
        self.mock_generator = torch.Generator(device=self.device)
        self.mock_generator.manual_seed(self.model_config.seed or 0)
        self.model.compute_logits = lambda hidden_states: hidden_states  # skip the LM-head matmul
        self.mock_log = StepLog()
        self.mock_active = True

    def _model_forward(self, input_ids=None, positions=None, intermediate_tensors=None, inputs_embeds=None,
                       **model_kwargs):
        if not self.mock_active:
            return super()._model_forward(input_ids, positions, intermediate_tensors, inputs_embeds,
                                          **model_kwargs)
        num_tokens = (input_ids if input_ids is not None else inputs_embeds).shape[0]
        if num_tokens > self.mock_hidden.shape[0]:  # never expected; grow instead of failing
            self.mock_hidden = self.mock_hidden.new_zeros(num_tokens, self.mock_hidden.shape[1])
        if self.mock_step_s > 0:
            time.sleep(self.mock_step_s)
        return self.mock_hidden[:num_tokens]

    def _sample(self, logits, spec_decode_metadata):
        if not self.mock_active:
            return super()._sample(logits, spec_decode_metadata)
        self.input_batch.update_async_output_token_ids()  # as the real _sample does first
        sampled = torch.randint(0, self.mock_token_limit, (logits.shape[0], 1), dtype=torch.int32,
                                device=self.device, generator=self.mock_generator)
        return SamplerOutput(sampled_token_ids=sampled, logprobs_tensors=None)

    def execute_model(self, scheduler_output, *args, **kwargs):
        if not self.mock_active:
            return super().execute_model(scheduler_output, *args, **kwargs)
        start = time.perf_counter()
        self.mock_log.start_step(start, scheduler_output)
        try:
            return super().execute_model(scheduler_output, *args, **kwargs)
        finally:
            self.mock_log.add_worker_time(time.perf_counter() - start)

    def sample_tokens(self, *args, **kwargs):
        if not self.mock_active:
            return super().sample_tokens(*args, **kwargs)
        start = time.perf_counter()
        try:
            return super().sample_tokens(*args, **kwargs)
        finally:
            self.mock_log.add_worker_time(time.perf_counter() - start)


class StepLog:
    """One CSV row per engine step. A row is written when the next step starts, so it is complete:
    cycle_ms = time from this step's execute_model to the next one's (the whole engine cycle while busy);
    worker_ms = time inside this step's execute_model + sample_tokens (input prep, GPU copies, bookkeeping)."""

    def __init__(self) -> None:
        run_dir = os.environ.get("RUN_DIR")
        self.file = open(os.path.join(run_dir, "mock_steps.csv"), "a", newline="") if run_dir else None
        self.writer = csv.writer(self.file) if self.file else None
        if self.file and self.file.tell() == 0:
            self.writer.writerow(STEP_LOG_COLUMNS)
        atexit.register(self.close)  # also save the last rows if the process exits without vllm's shutdown
        self.step = 0
        self.last_flush = time.monotonic()
        self.row: list | None = None
        self.row_start = 0.0
        self.previous_reqs: set[str] = set()

    def start_step(self, now: float, scheduler_output) -> None:
        if self.row is not None:
            self.row[2] = round((now - self.row_start) * 1000, 4)
            self.write(self.row)
        reqs = set(scheduler_output.num_scheduled_tokens)
        self.step += 1
        self.row_start = now
        self.row = [round(time.time(), 6), self.step, "", 0.0, len(reqs), len(scheduler_output.scheduled_new_reqs),
                    len(reqs & self.previous_reqs), scheduler_output.total_num_scheduled_tokens,
                    len(scheduler_output.finished_req_ids), len(scheduler_output.preempted_req_ids or ())]
        self.previous_reqs = reqs

    def add_worker_time(self, seconds: float) -> None:
        if self.row is not None:
            self.row[3] = round(self.row[3] + seconds * 1000, 4)

    def write(self, row: list) -> None:
        if self.writer is None:
            return
        self.writer.writerow(row)
        if time.monotonic() - self.last_flush > 5:  # at most one flush every 5 s, outside the timed calls
            self.file.flush()
            self.last_flush = time.monotonic()

    def close(self) -> None:
        if self.row is not None:
            self.write(self.row)  # last step: no next step, so cycle_ms stays empty
            self.row = None
        if self.file:
            self.file.close()
            self.file = None


class MockWorker(Worker):
    """The real GPU worker, with its model runner switched to MockModelRunner."""

    def init_device(self) -> None:
        if envs.VLLM_USE_V2_MODEL_RUNNER:
            raise RuntimeError("mock_gpu supports only the V1 model runner (unset VLLM_USE_V2_MODEL_RUNNER)")
        super().init_device()
        self.model_runner.__class__ = MockModelRunner

    def compile_or_warm_up_model(self) -> float:
        seconds = super().compile_or_warm_up_model()  # real warmup and CUDA-graph capture (dummy weights)
        self.model_runner.start_mock()
        return seconds

    def shutdown(self) -> None:
        if self.model_runner.mock_active:
            self.model_runner.mock_log.close()
        super().shutdown()
