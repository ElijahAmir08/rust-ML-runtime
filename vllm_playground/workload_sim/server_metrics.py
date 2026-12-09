"""Polls a vLLM server's Prometheus /metrics endpoint during a run.

This shows what the client can't see from outside: how many requests vLLM is running (its batch) and
holding in its waiting queue, KV-cache usage, preemptions, prefix-cache hits (for new requests and,
separately, for requests resuming after a preemption), vLLM's queue-time histogram and, for P/D,
NIXL KV transfers.
"""
import asyncio
import math
import time
from collections import defaultdict

import aiohttp
import numpy as np
import pandas as pd

GAUGES = {
    "running": "vllm:num_requests_running",  # requests in the current batch
    "waiting": "vllm:num_requests_waiting",  # requests queued in vLLM's scheduler
    "kv_cache_usage": "vllm:kv_cache_usage_perc",  # fraction of KV-cache blocks in use, 0..1
}
QUEUE_HIST = "vllm:request_queue_time_seconds"
# vLLM's own per-request timings (vllm/v1/metrics/stats.py). Splits the client's TTFT into: outside vLLM
# (HTTP, request parsing, streaming back), queue (queued -> first scheduled), prefill (first scheduled -> the
# engine step that produced the first token) and vLLM-internal handoffs (the rest of vLLM's TTFT, which runs
# from the request reaching the frontend to its first token being processed there).
TIMING_HISTS = {
    "ttft": "vllm:time_to_first_token_seconds",
    "e2e": "vllm:e2e_request_latency_seconds",
    "queue": QUEUE_HIST,
    "prefill": "vllm:request_prefill_time_seconds",
    "decode": "vllm:request_decode_time_seconds",
}
PREEMPTIONS = "vllm:num_preemptions_total"
PREFIX_HITS, PREFIX_QUERIES = "vllm:prefix_cache_hits_total", "vllm:prefix_cache_queries_total"
# Our vLLM fork only (vllm/v1/metrics/loggers.py): requests resuming after a preemption. Absent = 0.
RESUME_HITS = "vllm:prefix_cache_preempted_hits_total"
RESUME_QUERIES = "vllm:prefix_cache_preempted_queries_total"
# P/D only (NixlConnector, reported by the decode server)
XFER_TIME, XFER_BYTES = "vllm:nixl_xfer_time_seconds", "vllm:nixl_bytes_transferred"
XFER_FAILED = "vllm:nixl_num_failed_transfers_total"
# counters sampled with the gauges; the timeseries holds their per-interval increase
COUNTERS = {
    "prefix_hits": PREFIX_HITS, "prefix_queries": PREFIX_QUERIES,
    "resume_hits": RESUME_HITS, "resume_queries": RESUME_QUERIES,
    "preemptions": PREEMPTIONS, "kv_xfers": XFER_TIME + "_count",
}


def parse_prometheus(text: str) -> dict:
    """Prometheus text format -> {(name, le): value}, summed over every other label (model, engine, ...).

    `le` is the bucket bound for histogram _bucket series and None for everything else.
    """
    out = defaultdict(float)
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        series, _, value = line.rpartition(" ")
        name, _, labels = series.partition("{")
        le = labels.split('le="', 1)[1].split('"', 1)[0] if 'le="' in labels else None
        try:
            out[(name, le)] += float(value)
        except ValueError:
            pass
    return out


def histogram_quantile(q: float, buckets: list[tuple[float, float]]) -> float | None:
    """Quantile from cumulative (upper_bound, count) buckets, interpolating linearly inside a bucket
    (same method as Prometheus' histogram_quantile)."""
    total = buckets[-1][1] if buckets else 0
    if total <= 0:
        return None
    rank = q * total
    prev_ub, prev_count = 0.0, 0.0
    for ub, count in buckets:
        if count >= rank:
            if math.isinf(ub):
                return prev_ub
            return prev_ub + (ub - prev_ub) * (rank - prev_count) / max(count - prev_count, 1e-12)
        prev_ub, prev_count = ub, count
    return prev_ub


class ServerMonitor:
    """Samples vLLM's gauges every `interval` seconds and snapshots its counters/histograms at the
    start and end of a run, so they can be differenced.

    Use as `async with ServerMonitor(urls) as mon:` around LoadGenerator.run().

    With several servers (P/D: prefill + decode) every series is summed across them, the same way
    parse_prometheus sums across engines. So kv_cache_usage is a sum of fractions: 0..2 for two GPUs.
    vLLM's timing histograms are also reported per server (srv0_*, srv1_*, in --metrics-url order),
    because a mean over prefill and decode servers together means nothing.
    """

    def __init__(self, base_urls: str | list[str], interval: float = 1.0):
        self.urls = [u.rstrip("/") + "/metrics" for u in ([base_urls] if isinstance(base_urls, str) else base_urls)]
        self.interval = interval
        self.samples: list[tuple] = []  # (monotonic time, *GAUGES, *COUNTERS)
        self.start_snap = self.end_snap = None
        self.start_snaps = self.end_snaps = None  # one per server

    async def _scrape_one(self, url: str) -> dict:
        async with self.session.get(url) as resp:
            resp.raise_for_status()
            return parse_prometheus(await resp.text())

    async def _scrape(self) -> tuple[dict, list[dict]]:
        """(sum over all servers, each server's own)"""
        snaps = await asyncio.gather(*(self._scrape_one(u) for u in self.urls))
        out = defaultdict(float)
        for snap in snaps:
            for k, v in snap.items():
                out[k] += v
        return out, snaps

    async def _poll(self):
        while True:
            try:
                snap, _ = await self._scrape()
                self.samples.append((time.monotonic(), *(snap.get((m, None), math.nan) for m in GAUGES.values()),
                                     *(snap.get((m, None), 0.0) for m in COUNTERS.values())))
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass  # a missed sample is fine; don't let monitoring break the run
            await asyncio.sleep(self.interval)

    async def __aenter__(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        self.start_snap, self.start_snaps = await self._scrape()
        self._task = asyncio.create_task(self._poll())
        return self

    async def __aexit__(self, *exc):
        self._task.cancel()
        try:
            self.end_snap, self.end_snaps = await self._scrape()
        finally:
            await self.session.close()

    def timeseries(self, start: float) -> pd.DataFrame:
        """Samples with t = seconds after `start` (the LoadGenerator's start time): the gauges, the
        increase of each counter since the previous sample, and per-interval prefix-cache hit rates
        (NaN when there were no queries)."""
        df = pd.DataFrame(self.samples, columns=["t", *GAUGES, *COUNTERS])
        df["t"] -= start
        for c in COUNTERS:
            df[c] = df[c].diff().clip(lower=0)  # first sample has no interval -> NaN
        df["prefix_hit_rate"] = df.prefix_hits / df.prefix_queries.where(df.prefix_queries > 0)
        df["resume_hit_rate"] = df.resume_hits / df.resume_queries.where(df.resume_queries > 0)
        return df

    def summary(self, start: float, warmup: float) -> dict:
        """Gauge stats over samples after warmup, plus counter/histogram deltas over the whole run.

        The deltas (queue time, preemptions, prefix cache) cover every request in the run, including
        warmup ones, because vLLM only exposes them in aggregate.
        """
        out = {}
        ts = self.timeseries(start)
        ts = ts[ts.t >= warmup]
        for g in GAUGES:
            v = ts[g].dropna().to_numpy()
            if len(v):
                out |= {f"srv_{g}_mean": v.mean(), f"srv_{g}_p50": np.median(v),
                        f"srv_{g}_p95": np.percentile(v, 95), f"srv_{g}_max": v.max()}

        if self.start_snap is None or self.end_snap is None:
            return out

        def delta(name, le=None):
            return self.end_snap.get((name, le), 0.0) - self.start_snap.get((name, le), 0.0)

        n = delta(QUEUE_HIST + "_count")
        if n > 0:
            out["srv_queue_requests"] = n
            out["srv_queue_mean_ms"] = delta(QUEUE_HIST + "_sum") / n * 1000
            # vLLM's smallest bucket is 0.3 s, so interpolated percentiles (histogram_quantile) would be
            # guesses at normal load. Report exact bucket fractions instead.
            for le in ("0.3", "1.0"):
                if (QUEUE_HIST + "_bucket", le) in self.end_snap:
                    out[f"srv_queue_frac_over_{le}s"] = 1 - delta(QUEUE_HIST + "_bucket", le) / n
        out["srv_preemptions"] = delta(PREEMPTIONS)
        queries = delta(PREFIX_QUERIES)
        if queries > 0:
            out["srv_prefix_cache_hit_rate"] = delta(PREFIX_HITS) / queries
        # Requests resuming after a preemption: the share of their tokens still in the prefix cache
        # (the rest is recomputed). Only from our vLLM fork; absent otherwise.
        resumed = delta(RESUME_QUERIES)
        out["srv_resume_tokens"] = resumed
        if resumed > 0:
            out["srv_resume_cache_hit_rate"] = delta(RESUME_HITS) / resumed
        xfers = delta(XFER_TIME + "_count")
        if xfers > 0:  # P/D
            xfer_s, xfer_b = delta(XFER_TIME + "_sum"), delta(XFER_BYTES + "_sum")
            out["srv_kv_xfers"] = xfers
            out["srv_kv_xfer_mean_ms"] = xfer_s / xfers * 1000
            out["srv_kv_xfer_mean_mb"] = xfer_b / xfers / 2**20
            out["srv_kv_xfer_gb_per_s"] = xfer_b / xfer_s / 2**30 if xfer_s > 0 else math.nan
            out["srv_kv_xfer_failed"] = delta(XFER_FAILED)

        # vLLM's own timing means (_sum / _count over the run); exact, unlike percentiles from its buckets
        def timings(start, end, prefix):
            for key, hist in TIMING_HISTS.items():
                n = end.get((hist + "_count", None), 0.0) - start.get((hist + "_count", None), 0.0)
                if n > 0:
                    s = end.get((hist + "_sum", None), 0.0) - start.get((hist + "_sum", None), 0.0)
                    out[f"{prefix}_{key}_mean_ms"] = s / n * 1000
                    out[f"{prefix}_{key}_requests"] = n

        if len(self.urls) == 1:
            timings(self.start_snap, self.end_snap, "srv")  # srv_queue_mean_ms: same value as above
        else:
            for i, (a, b) in enumerate(zip(self.start_snaps, self.end_snaps)):
                timings(a, b, f"srv{i}")
        return out


def ttft_breakdown(server: dict, client_ttft_ms: float) -> dict:
    """Split the client's mean TTFT (over the same requests vLLM counted: all of them, warmup included)
    into parts that add up to it. One server: outside vLLM / vLLM handoffs / queue / prefill. Two servers
    (P/D: srv0 = prefill, srv1 = decode, behind the proxy): the prefill server's whole request (its e2e),
    the decode server's TTFT, and the rest (proxy, HTTP and streaming)."""
    out = {"ttft_all_mean_ms": client_ttft_ms}
    if "srv_ttft_mean_ms" in server:
        t = server["srv_ttft_mean_ms"]
        out["ttft_outside_vllm_ms"] = client_ttft_ms - t
        if "srv_prefill_mean_ms" in server and "srv_queue_mean_ms" in server:
            out["ttft_vllm_handoff_ms"] = t - server["srv_queue_mean_ms"] - server["srv_prefill_mean_ms"]
    elif "srv0_e2e_mean_ms" in server and "srv1_ttft_mean_ms" in server:
        out["ttft_pd_prefill_server_ms"] = server["srv0_e2e_mean_ms"]
        out["ttft_pd_decode_server_ms"] = server["srv1_ttft_mean_ms"]
        out["ttft_outside_vllm_ms"] = client_ttft_ms - server["srv0_e2e_mean_ms"] - server["srv1_ttft_mean_ms"]
    return out
