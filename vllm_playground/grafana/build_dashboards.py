#!/usr/bin/env python3
"""Generate the Grafana dashboard JSON in dashboards/ (the files Grafana provisions).

    python3 build_dashboards.py

Edit this script and rerun it to change the dashboards. Edits made in the Grafana UI also work
(the provider allows them) but are lost when the container is recreated unless you export the JSON.
"""
import json
from pathlib import Path

OUT = Path(__file__).parent / "dashboards"
DS = {"type": "frser-sqlite-datasource", "uid": "workload-sim"}
SCENARIO_COLORS = {"scheduler": "#0f766e", "baseline": "#2563eb", "kv_cache": "#c2410c", "replay": "#7c3aed"}
RUNS = "run_id IN (${run:sqlstring})"  # multi-value run variable, quoted for SQL


def target(sql, ref="A", fmt="time series"):
    return {"refId": ref, "datasource": DS, "queryType": fmt, "queryText": sql, "rawQueryText": sql,
            "timeColumns": ["time"]}


def timeseries(title, sql, gp, axis, unit=None, display="${__field.labels.label}", desc="", points=False,
               min_=None, max_=None, log=False):
    """Line/point chart against time. `axis` labels the y-axis; the x-axis is always time."""
    custom = {"drawStyle": "points" if points else "line", "lineWidth": 1, "spanNulls": True,
              "showPoints": "never" if not points else "always", "pointSize": 3 if points else 4,
              "fillOpacity": 0, "lineInterpolation": "linear", "axisLabel": axis}
    if log:
        custom["scaleDistribution"] = {"type": "log", "log": 10}
    defaults = {"displayName": display, "custom": custom}
    if unit:
        defaults["unit"] = unit
    if min_ is not None:
        defaults["min"] = min_
    if max_ is not None:
        defaults["max"] = max_
    return {"type": "timeseries", "title": title, "description": desc, "gridPos": gp, "datasource": DS,
            "targets": [target(sql)], "fieldConfig": {"defaults": defaults, "overrides": []},
            "options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                        "tooltip": {"mode": "multi", "sort": "desc"}}}


def barchart(title, sql, gp, axis, unit=None, desc="", log=False, colors=None, x="rate", transformations=None,
             stacking="none"):
    """Bars per x value (default: offered rate). `axis` labels the y-axis. x=None: the first text column
    (what a groupingToMatrix transformation produces, named "rate\\experiment")."""
    custom = {"fillOpacity": 85, "lineWidth": 0, "axisLabel": axis}
    if log:
        custom["scaleDistribution"] = {"type": "log", "log": 10}
    overrides = [{"matcher": {"id": "byName", "options": name},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]}
                 for name, c in (colors or {}).items()]
    overrides.append({"matcher": {"id": "byRegexp", "options": "^rate"},
                      "properties": [{"id": "custom.axisLabel", "value": "offered load (requests per second)"}]})
    defaults = {"custom": custom}
    if unit:
        defaults["unit"] = unit
    options = {"orientation": "vertical", "groupWidth": 0.75, "barWidth": 0.9,
               "showValue": "never", "stacking": stacking, "xTickLabelRotation": 0,
               "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
               "tooltip": {"mode": "multi", "sort": "none"}}
    if x:
        options["xField"] = x
    return {"type": "barchart", "title": title, "description": desc, "gridPos": gp, "datasource": DS,
            "targets": [target(sql, fmt="table")], "transformations": transformations or [],
            "fieldConfig": {"defaults": defaults, "overrides": overrides}, "options": options}


def table(title, sql, gp, link=True, desc=""):
    overrides = []
    # the unit is in each header, so cells are plain numbers (no mixing of "596 ms" and "3 mins")
    for col, dec in TABLE_DECIMALS.items():
        overrides.append({"matcher": {"id": "byName", "options": col},
                          "properties": [{"id": "unit", "value": "none"}, {"id": "decimals", "value": dec},
                                         # wide enough for the whole header; the table scrolls sideways
                                         {"id": "custom.minWidth", "value": max(110, 8 * len(col) + 34)}]})
    overrides.append({"matcher": {"id": "byName", "options": "run"},
                      "properties": [{"id": "custom.width", "value": 300}]})
    for col in ("run_id", "experiment", "from_ms", "to_ms"):
        overrides.append({"matcher": {"id": "byName", "options": col},
                          "properties": [{"id": "custom.hidden", "value": True}]})
    if link:
        overrides.append({"matcher": {"id": "byName", "options": "run"}, "properties": [{"id": "links", "value": [{
            "title": "Open this run over time",
            "url": "/d/vllm-run/vllm-run-detail?var-experiment=${__data.fields.experiment}"
                   "&var-run=${__data.fields.run_id}&from=${__data.fields.from_ms}&to=${__data.fields.to_ms}"}]}]})
    for col, steps in (("queue: mean waiting (requests)", [("green", None), ("orange", 1), ("red", 5)]),
                       ("KV cache used, mean (%)", [("green", None), ("orange", 70), ("red", 90)])):
        overrides.append({"matcher": {"id": "byName", "options": col}, "properties": [
            {"id": "custom.cellOptions", "value": {"type": "color-text"}},
            {"id": "thresholds", "value": {"mode": "absolute",
                                           "steps": [{"color": c, "value": v} for c, v in steps]}}]})
    return {"type": "table", "title": title, "description": desc, "gridPos": gp, "datasource": DS,
            "targets": [target(sql, fmt="table")],
            "fieldConfig": {"defaults": {"custom": {"align": "auto", "filterable": True}}, "overrides": overrides},
            "options": {"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}}


def text(content, gp, title=""):
    return {"type": "text", "title": title, "gridPos": gp, "options": {"mode": "markdown", "content": content}}


def row(title, y, repeat=None, collapsed=False):
    r = {"type": "row", "title": title, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "collapsed": collapsed,
         "panels": []}
    if repeat:
        r["repeat"] = repeat
    return r


def var(name, label, sql, multi=False, include_all=False, hide=0):
    return {"type": "query", "name": name, "label": label, "datasource": DS, "query": sql,
            "definition": sql, "refresh": 1, "multi": multi, "includeAll": include_all, "hide": hide,
            "sort": 0, "current": {}, "options": []}


def dashboard(uid, title, panels, variables, time_from, time_to, desc):
    for i, p in enumerate(panels, 1):
        p["id"] = i
    return {"uid": uid, "title": title, "description": desc, "tags": ["vllm", "workload_sim"],
            "timezone": "utc", "schemaVersion": 39, "editable": True, "graphTooltip": 1,
            "time": {"from": time_from, "to": time_to}, "timepicker": {}, "refresh": "",
            "templating": {"list": variables}, "panels": panels, "annotations": {"list": []},
            # links to the other dashboards, top right
            "links": [{"type": "dashboards", "tags": ["workload_sim"], "asDropdown": False, "title": "Dashboards",
                       "includeVars": False, "keepTime": False, "targetBlank": False, "icon": "external link"}]}


LATENCY_COLS = [  # (summary metric, table label, unit, decimals)
    ("ttft", "TTFT", "ms", 0), ("tpot", "TPOT", "ms/token", 1), ("itl", "ITL", "ms", 1),
    ("e2e", "E2E", "ms", 0), ("norm_latency", "norm. latency", "ms/token", 1),
]
STATS = ("mean", "p50", "p90", "p95", "p99")
RUN_TABLE_SQL = """SELECT label AS run, scenario, rate AS [rate (req/s)], rep AS repeat,
  offered_rps AS [offered (req/s)], steady_requests_per_s AS [completed (req/s)],
  steady_output_tokens_per_s AS [output (tokens/s)],
  """ + ",\n  ".join(f"{m}_{s}_ms AS [{lbl} {s} ({unit})]" for m, lbl, unit, _ in LATENCY_COLS for s in STATS) + """,
  srv_running_mean AS [batch: mean running (requests)], srv_waiting_mean AS [queue: mean waiting (requests)],
  srv_waiting_max AS [queue: max waiting (requests)],
  srv_kv_cache_usage_mean * 100 AS [KV cache used, mean (%)], srv_kv_cache_usage_max * 100 AS [KV cache used, max (%)],
  srv_preemptions AS [preemptions (count)], srv_queue_mean_ms AS [vLLM queue wait, mean (ms)],
  [srv_queue_frac_over_1.0s] * 100 AS [waited > 1 s in vLLM queue (%)],
  srv_prefix_cache_hit_rate * 100 AS [prefix cache hit rate (%)],
  srv_resume_cache_hit_rate * 100 AS [resumed after preemption: KV still cached (%)],
  srv_kv_xfer_mean_ms AS [P/D KV transfer, mean (ms)], srv_kv_xfer_gb_per_s AS [P/D KV transfer (GB/s)],
  ttft_all_mean_ms AS [TTFT mean, all requests (ms)], ttft_outside_vllm_ms AS [TTFT outside vLLM (ms)],
  ttft_vllm_handoff_ms AS [TTFT vLLM handoffs (ms)], srv_queue_mean_ms AS [TTFT in vLLM queue (ms)],
  srv_prefill_mean_ms AS [TTFT prefill (ms)], ttft_pd_prefill_server_ms AS [P/D TTFT: prefill server (ms)],
  ttft_pd_decode_server_ms AS [P/D TTFT: decode server (ms)],
  successes AS [completed (requests)], requests AS [sent (requests)], client_max_lag_ms AS [client max lag (ms)],
  run_id, experiment, from_ms, to_ms
FROM runs WHERE {where} ORDER BY mode, scenario, rate, experiment, rep"""
EXPS = "experiment IN (${experiments:sqlstring})"  # multi-value experiments variable (compare dashboard)
TABLE_DECIMALS = {
    "rate (req/s)": 2, "offered (req/s)": 2, "completed (req/s)": 2, "output (tokens/s)": 0,
    **{f"{lbl} {s} ({unit})": dec for _, lbl, unit, dec in LATENCY_COLS for s in STATS},
    "batch: mean running (requests)": 1, "queue: mean waiting (requests)": 1, "queue: max waiting (requests)": 0,
    "KV cache used, mean (%)": 0, "KV cache used, max (%)": 0, "preemptions (count)": 0,
    "vLLM queue wait, mean (ms)": 0, "waited > 1 s in vLLM queue (%)": 1, "prefix cache hit rate (%)": 1,
    "resumed after preemption: KV still cached (%)": 1, "P/D KV transfer, mean (ms)": 1, "P/D KV transfer (GB/s)": 2,
    "completed (requests)": 0, "sent (requests)": 0, "client max lag (ms)": 1,
    "TTFT mean, all requests (ms)": 1, "TTFT outside vLLM (ms)": 1, "TTFT vLLM handoffs (ms)": 1,
    "TTFT in vLLM queue (ms)": 1, "TTFT prefill (ms)": 1, "P/D TTFT: prefill server (ms)": 1,
    "P/D TTFT: decode server (ms)": 1,
}
# Where the mean TTFT goes, stacked (parts add up to the client's mean TTFT over all requests). Single
# server: outside vLLM + vLLM handoffs + queue + prefill. P/D: proxy/HTTP + prefill server + decode server.
TTFT_PARTS = [("ttft_outside_vllm_ms", "outside vLLM (HTTP, streaming; P/D: + proxy)", "#94a3b8"),
              ("ttft_vllm_handoff_ms", "vLLM handoffs", "#f59e0b"), ("srv_queue_mean_ms", "vLLM queue", "#be123c"),
              ("srv_prefill_mean_ms", "prefill", "#2563eb"),
              ("ttft_pd_prefill_server_ms", "P/D: prefill server (whole request)", "#1d4ed8"),
              ("ttft_pd_decode_server_ms", "P/D: decode server (KV pull + first token)", "#7c3aed")]
TTFT_DESC = ("Mean TTFT over every request of the run (warmup included, as vLLM counts them), split with vLLM's own "
             "per-request timings: outside vLLM = client TTFT - vLLM's TTFT; handoffs = vLLM's TTFT - queue - "
             "prefill (frontend <-> engine messages, waiting for the step to end). P/D: the prefill server's whole "
             "request, then the decode server's TTFT; the rest is the proxy (both servers' queues are inside their "
             "parts). Each part is the median over repeats, so the stack can differ slightly from the median "
             "total. Empty for runs recorded before these metrics were added (2026-11-29).")


def shades(dark, light):
    """Bar colors for a mean / p50 / p99 chart: mean neutral grey, p50 light, p99 dark."""
    return {"mean": "#94a3b8", "p50": light, "p99": dark}

GUIDE = """**How to use.** Each row below is one scenario's rate sweep: bars are the **median over repeats**
at each offered rate. Latency charts show mean (grey), p50 (light) and p99 (dark); p90/p95 are in the table. The table at the bottom lists every run; click a run name to open it in
**vLLM run detail** and watch load, batch size, queue depth, KV cache and latency change *during* the run.
Select several runs there to overlay them (sweep runs share an elapsed-time axis: 00:01:30 = 90 s in).

Every bar chart: **x-axis = offered load (requests per second)**, y-axis label and unit on each chart.
*completed* is steady-state throughput (requests finished inside the measured interval ÷ its length); when the
server keeps up it matches *offered*. Batch / queue / KV cache are vLLM's own gauges (`num_requests_running`,
`num_requests_waiting`, `kv_cache_usage_perc`), averaged over the measured interval. With two GPUs (P/D or
data parallel) they are summed over both, so KV cache used goes up to 200%."""


def overview():
    panels = [text(GUIDE, {"x": 0, "y": 0, "w": 24, "h": 4})]
    y = 4
    panels.append(row("$scenario", y, repeat="scenario"))
    y += 1
    # sweep_agg.rate, not rate: that would sort by the printf'd text label (10, 12, 2, 4, ...)
    agg = "FROM sweep_agg WHERE experiment = '$experiment' AND scenario = '$scenario' ORDER BY sweep_agg.rate"
    rate_lbl = "printf('%g req/s', rate) AS rate"

    def lat(m):  # mean, p50 and p99 columns of one latency metric
        return f"SELECT {rate_lbl}, {m}_mean_ms_med AS mean, {m}_p50_ms_med AS p50, {m}_p99_ms_med AS p99 {agg}"

    def gp(x):
        return {"x": x, "y": y, "w": 6, "h": 8}

    panels += [  # throughput and the scheduler's view
        barchart("Throughput: offered vs completed (requests/s)",
                 f"SELECT {rate_lbl}, offered_rps_med AS offered, steady_requests_per_s_med AS completed {agg}",
                 gp(0), "throughput (requests/s)", unit="reqps",
                 colors={"offered": "#94a3b8", "completed": "#2563eb"},
                 desc="If completed < offered, requests pile up in vLLM's queue: the server is past saturation."),
        barchart("Output throughput (tokens/s)",
                 f"SELECT {rate_lbl}, steady_output_tokens_per_s_med AS [output tokens/s] {agg}",
                 gp(6), "output tokens per second", unit="none", colors={"output tokens/s": "#2563eb"},
                 desc="Output tokens streamed inside the measured interval ÷ its length."),
        barchart("vLLM batch and queue: mean number of requests",
                 f"SELECT {rate_lbl}, srv_running_mean_med AS [batch (running)], "
                 f"srv_waiting_mean_med AS [queued (waiting)] {agg}",
                 gp(12), "requests (count)", unit="none",
                 colors={"batch (running)": "#2563eb", "queued (waiting)": "#be123c"}),
        barchart("vLLM queue wait: mean (ms)",
                 f"SELECT {rate_lbl}, srv_queue_mean_ms_med AS [mean wait] {agg}",
                 gp(18), "time in vLLM's queue", unit="ms", colors={"mean wait": "#be123c"},
                 desc="Mean time from arriving at vLLM to first being scheduled (includes warmup requests)."),
    ]
    y += 8
    panels += [  # latency: mean (grey), p50 (light), p99 (dark)
        barchart("Time to first token: mean, p50, p99 (log scale)", lat("ttft"), gp(0), "time to first token",
                 unit="ms", log=True, colors=shades("#1d4ed8", "#60a5fa"),
                 desc="Arrival → first token. Queue wait + prefill."),
        barchart("Time per output token: mean, p50, p99 (ms/token)", lat("tpot"), gp(6), "time per output token",
                 unit="ms", colors=shades("#0f766e", "#5eead4"),
                 desc="Per request: (e2e - ttft) / (tokens - 1), the average gap between its tokens."),
        barchart("Inter-token latency: mean, p50, p99 (ms)", lat("itl"), gp(12), "gap between tokens",
                 unit="ms", colors=shades("#7c3aed", "#c4b5fd"),
                 desc="Every gap between two consecutive tokens of a request, pooled (≈ one engine step). "
                      "p99 = decode stalls: a big prefill in the same step, or a preemption."),
        barchart("End-to-end latency: mean, p50, p99 (log scale)", lat("e2e"), gp(18), "end-to-end latency",
                 unit="ms", log=True, colors=shades("#9a3412", "#fdba74"),
                 desc="Arrival → last token. Dominated by output length: compare within a scenario."),
    ]
    y += 8
    panels += [  # normalized latency and KV-cache pressure
        barchart("Normalized latency: mean, p50, p99 (ms per output token, log scale)", lat("norm_latency"),
                 gp(0), "latency per output token", unit="ms", log=True, colors=shades("#a21caf", "#f0abfc"),
                 desc="e2e ÷ output tokens (the vLLM paper's metric); comparable across scenarios."),
        barchart("KV cache used: mean and max (%)",
                 f"SELECT {rate_lbl}, srv_kv_cache_usage_mean_med * 100 AS mean, "
                 f"srv_kv_cache_usage_max_med * 100 AS max {agg}",
                 gp(6), "KV-cache blocks in use (%)", unit="percent", colors={"mean": "#fdba74", "max": "#c2410c"},
                 desc="Near 100% vLLM must preempt running requests."),
        barchart("Preemptions (count per run)",
                 f"SELECT {rate_lbl}, srv_preemptions_med AS preemptions {agg}",
                 gp(12), "preemptions", unit="none", colors={"preemptions": "#be123c"},
                 desc="Requests evicted for lack of KV blocks and recomputed later. > 0 = real KV-cache pressure."),
        barchart("Requests that waited > 1 s in vLLM's queue (%)",
                 f"SELECT {rate_lbl}, [srv_queue_frac_over_1.0s_med] * 100 AS [waited > 1 s] {agg}",
                 gp(18), "requests (%)", unit="percent", colors={"waited > 1 s": "#be123c"},
                 desc="From vLLM's queue-time histogram (includes warmup requests)."),
    ]
    y += 8
    panels += [  # KV cache: what the prefix cache saved, and P/D KV transfers
        barchart("Prefix cache hit rate: new vs resumed requests (%)",
                 f"SELECT {rate_lbl}, srv_prefix_cache_hit_rate_med * 100 AS [new requests], "
                 f"srv_resume_cache_hit_rate_med * 100 AS [resumed after preemption] {agg}",
                 gp(0), "prompt tokens found in cache (%)", unit="percent",
                 colors={"new requests": "#fdba74", "resumed after preemption": "#c2410c"},
                 desc="Share of prompt tokens served from the prefix cache. New requests: our prompts are random, "
                      "so ~0 is expected. Resumed: how much of a preempted request's KV was still cached when it "
                      "came back (the rest is recomputed). Resumed needs our vLLM fork's counters."),
        barchart("Tokens re-queried by requests resuming after preemption",
                 f"SELECT {rate_lbl}, srv_resume_tokens_med AS [tokens] {agg}",
                 gp(6), "tokens", unit="short", colors={"tokens": "#be123c"},
                 desc="Prompt + already generated tokens of preempted requests, looked up again when they resume. "
                      "Times (1 - resumed hit rate) = tokens recomputed."),
        barchart("P/D: KV transfer time per request, mean (ms)",
                 f"SELECT {rate_lbl}, srv_kv_xfer_mean_ms_med AS [mean transfer] {agg}",
                 gp(12), "transfer time", unit="ms", colors={"mean transfer": "#7c3aed"},
                 desc="Disaggregated prefill/decode only: NIXL time to move one request's KV cache from the "
                      "prefill GPU to the decode GPU (decode server's vllm:nixl_xfer_time_seconds)."),
        barchart("P/D: KV transfer bandwidth (GB/s)",
                 f"SELECT {rate_lbl}, srv_kv_xfer_gb_per_s_med AS [bandwidth] {agg}",
                 gp(18), "GB/s", unit="none", colors={"bandwidth": "#7c3aed"},
                 desc="Bytes moved ÷ transfer time. Raw NVLink between these V100s measured ~45 GB/s "
                      "(bench/nixl_check.py)."),
    ]
    y += 8
    parts = []
    for col, name, _ in TTFT_PARTS:
        expr = f"{col}_med"
        if col == "srv_queue_mean_ms":  # only alongside the rest of the single-server breakdown (see TTFT_DESC)
            expr = f"CASE WHEN ttft_vllm_handoff_ms_med IS NOT NULL THEN {expr} END"
        parts.append(f"{expr} AS [{name}]")
    panels.append(barchart("Where time to first token goes: mean (ms), stacked", f"SELECT {rate_lbl}, "
                           + ", ".join(parts) + f" {agg}", {"x": 0, "y": y, "w": 24, "h": 8}, "time to first token",
                           unit="ms", colors={name: c for _, name, c in TTFT_PARTS}, desc=TTFT_DESC,
                           stacking="normal"))
    y += 8
    panels.append(row("All runs (click a run to open it over time)", y))
    y += 1
    panels.append(table("Runs", RUN_TABLE_SQL.format(where="experiment = '$experiment'"),
                        {"x": 0, "y": y, "w": 24, "h": 14}))
    variables = [
        var("experiment", "Experiment", "SELECT DISTINCT experiment FROM runs ORDER BY experiment"),
        var("scenario", "Scenario",
            "SELECT DISTINCT scenario FROM sweep_agg WHERE experiment = '$experiment' ORDER BY "
            "CASE scenario WHEN 'scheduler' THEN 0 WHEN 'baseline' THEN 1 WHEN 'kv_cache' THEN 2 ELSE 3 END",
            multi=True, include_all=True),
    ]
    d = dashboard("vllm-overview", "vLLM baseline: overview", panels, variables, "now-1h", "now",
                  "Rate sweeps per scenario and every run of an experiment.")
    d["timepicker"] = {"hidden": True}  # nothing on this page is plotted against time
    for v in d["templating"]["list"]:
        if v["name"] == "scenario":
            v["current"] = {"selected": True, "text": ["All"], "value": ["$__all"]}
    return d


def run_detail():
    w = "FROM windows JOIN runs USING (run_id) WHERE " + RUNS.replace("run_id", "windows.run_id") + " ORDER BY time"
    s = "FROM server JOIN runs USING (run_id) WHERE " + RUNS.replace("run_id", "server.run_id") + " ORDER BY time"
    r = "FROM requests JOIN runs USING (run_id) WHERE " + RUNS.replace("run_id", "requests.run_id")
    two = "${__field.name} · ${__field.labels.label}"
    panels = [
        text("**x-axis of every chart = time.** Sweep runs: **elapsed time since the run's first request** "
             "(hh:mm:ss; 00:01:30 = 90 s in; the time picker shows this as 2000-01-01). Replays: the **trace's "
             "own UTC time of day**. The first `warmup` seconds of a sweep are not in its summaries. Pick several "
             "runs in *Run* to overlay them; drag on a chart to zoom.",
             {"x": 0, "y": 0, "w": 24, "h": 2}),
        timeseries("Offered load: requests arriving per second", f"SELECT time, arrivals_per_s AS value, label {w}",
                   {"x": 0, "y": 2, "w": 12, "h": 8}, "arrivals (requests/s)", unit="reqps",
                   desc="Requests arriving in each window (Poisson for sweeps, the real trace for replay)."),
        timeseries("Completions: requests finishing per second", f"SELECT time, completions_per_s AS value, label {w}",
                   {"x": 12, "y": 2, "w": 12, "h": 8}, "completions (requests/s)", unit="reqps",
                   desc="Requests finishing in each window. Falls behind arrivals when vLLM saturates."),
        timeseries("vLLM batch size: requests running (count)", f"SELECT time, running AS value, label {s}",
                   {"x": 0, "y": 10, "w": 8, "h": 8}, "requests running", unit="none", min_=0,
                   desc="vLLM's num_requests_running, sampled every 1 s."),
        timeseries("vLLM queue depth: requests waiting (count)", f"SELECT time, waiting AS value, label {s}",
                   {"x": 8, "y": 10, "w": 8, "h": 8}, "requests waiting", unit="none", min_=0,
                   desc="vLLM's num_requests_waiting, sampled every 1 s: requests held in its scheduler. "
                        "Growing without bound = overloaded."),
        timeseries("KV cache used (% of blocks)", f"SELECT time, kv_cache_usage AS value, label {s}",
                   {"x": 16, "y": 10, "w": 8, "h": 8}, "KV cache used (%)", unit="percentunit", min_=0, max_=1,
                   desc="Fraction of KV-cache blocks in use. Near 100% vLLM preempts running requests."),
        timeseries("Time to first token: p50 and p99 per time window (log scale)",
                   f"SELECT windows.time, windows.ttft_p50_ms AS p50, windows.ttft_p99_ms AS p99, label {w}",
                   {"x": 0, "y": 18, "w": 12, "h": 9}, "time to first token", unit="ms", display=two, log=True,
                   desc="Requests grouped by arrival time into windows (10 s of run time for sweeps)."),
        timeseries("Time per output token: p50 and p99 per time window (ms per token)",
                   f"SELECT windows.time, windows.tpot_p50_ms AS p50, windows.tpot_p99_ms AS p99, label {w}",
                   {"x": 12, "y": 18, "w": 12, "h": 9}, "time per output token", unit="ms", display=two,
                   desc="Requests grouped by arrival time into windows (10 s of run time for sweeps)."),
        timeseries("Every request: time to first token, by arrival time (log scale)",
                   f"SELECT time, ttft_ms AS value, label {r} AND success ORDER BY time",
                   {"x": 0, "y": 27, "w": 12, "h": 9}, "time to first token", unit="ms", points=True, log=True,
                   desc="One dot per request, placed at its scheduled arrival time."),
        timeseries("Every request: end-to-end latency, by arrival time (log scale)",
                   f"SELECT time, e2e_ms AS value, label {r} AND success ORDER BY time",
                   {"x": 12, "y": 27, "w": 12, "h": 9}, "end-to-end latency", unit="ms", points=True, log=True,
                   desc="One dot per request, placed at its scheduled arrival time."),
        timeseries("End-to-end latency: p50 and p99 per time window (log scale)",
                   f"SELECT windows.time, windows.e2e_p50_ms AS p50, windows.e2e_p99_ms AS p99, label {w}",
                   {"x": 0, "y": 36, "w": 12, "h": 9}, "end-to-end latency", unit="ms", display=two, log=True,
                   desc="Requests grouped by arrival time into windows (10 s of run time for sweeps)."),
        timeseries("Normalized latency: p50 and p99 per time window (ms per output token, log scale)",
                   f"SELECT windows.time, windows.norm_latency_p50_ms AS p50, windows.norm_latency_p99_ms AS p99, "
                   f"label {w}",
                   {"x": 12, "y": 36, "w": 12, "h": 9}, "latency per output token", unit="ms", display=two, log=True,
                   desc="e2e ÷ output tokens, requests grouped by arrival time."),
        timeseries("Prefix cache hit rate, per 1 s sample (%)",
                   f"SELECT time, prefix_hit_rate AS [new requests], resume_hit_rate AS [resumed after preemption], "
                   f"label {s}",
                   {"x": 0, "y": 45, "w": 8, "h": 8}, "prompt tokens found in cache", unit="percentunit",
                   display=two, min_=0, max_=1, points=True,
                   desc="Share of prompt tokens looked up in each sample that were already cached. Only samples "
                        "with lookups are shown. Resumed needs our vLLM fork's counters."),
        timeseries("Preemptions per 1 s sample", f"SELECT time, preemptions AS value, label {s}",
                   {"x": 8, "y": 45, "w": 8, "h": 8}, "preemptions", unit="none", min_=0,
                   desc="Requests evicted for lack of KV blocks in each sample; compare with KV cache used."),
        timeseries("P/D: KV transfers per 1 s sample", f"SELECT time, kv_xfers AS value, label {s}",
                   {"x": 16, "y": 45, "w": 8, "h": 8}, "transfers", unit="none", min_=0,
                   desc="Disaggregated prefill/decode only: requests whose KV the decode GPU pulled over NIXL."),
        table("Selected runs", RUN_TABLE_SQL.format(where=RUNS), {"x": 0, "y": 53, "w": 24, "h": 6},
              link=False),
    ]
    variables = [  # several experiments: the same scenario and rate of each sit next to each other in Run
        var("experiment", "Experiment(s)", "SELECT DISTINCT experiment FROM runs ORDER BY experiment",
            multi=True, include_all=True),
        var("run", "Run",
            "SELECT run_id AS __value, label AS __text FROM runs WHERE experiment IN (${experiment:sqlstring}) "
            "ORDER BY mode, scenario, rate, experiment, rep", multi=True),
    ]
    return dashboard("vllm-run", "vLLM run detail", panels, variables, "1999-12-31T23:59:55.000Z", "2000-01-01T00:05:00.000Z",
                     "Load, vLLM scheduler state and latency over the course of selected runs.")


COMPARE_GUIDE = """**Compare experiments.** Pick two or more experiments in *Experiments*. Each scenario row has one
bar per experiment at every offered rate (x-axis), each bar the **median over repeats**. A missing bar means that
experiment did not run that rate (the 2-GPU experiments sweep higher rates). Sweep runs of the same scenario use the
same seeds, duration and warmup in every experiment, so same rate = same arrivals and prompts. The replay row
compares trace replays (mean over repeats; check the experiments replayed the same window, see the table). To overlay
runs from different experiments over time, select them in **vLLM run detail** (its *Experiment(s)* is multi-select)."""


def compare():
    def by_exp(col, scale=1):
        """rate, experiment, value: every (rate, experiment) pair, so each experiment is a column in every chart
        and keeps its color (null where it did not run that rate); groupingToMatrix turns it into one column
        per experiment."""
        val = f"a.[{col}]" + (f" * {scale}" if scale != 1 else "")
        return (f"SELECT printf('%g req/s', r.rate) AS rate, e.experiment, {val} AS value "
                f"FROM (SELECT DISTINCT rate FROM sweep_agg WHERE {EXPS} AND scenario = '$scenario') r "
                f"CROSS JOIN (SELECT DISTINCT experiment FROM sweep_agg WHERE {EXPS} AND scenario = '$scenario') e "
                f"LEFT JOIN sweep_agg a ON a.experiment = e.experiment AND a.scenario = '$scenario' AND a.rate = r.rate "
                f"ORDER BY r.rate, e.experiment")

    matrix = [{"id": "groupingToMatrix", "options": {"columnField": "experiment", "rowField": "rate",
                                                     "valueField": "value", "emptyValue": "null"}}]
    charts = [  # (title, sweep_agg column, y-axis label, unit, log scale, scale, description), 4 per row
        ("Completed (requests/s)", "steady_requests_per_s_med", "throughput (requests/s)", "reqps", False, 1,
         "Steady-state throughput. Below the offered rate (x-axis) = past saturation."),
        ("Output throughput (tokens/s)", "steady_output_tokens_per_s_med", "output tokens per second", "none",
         False, 1, ""),
        ("vLLM queue: mean requests waiting", "srv_waiting_mean_med", "requests waiting", "none", False, 1,
         "Summed over both servers for 2-GPU experiments."),
        ("KV cache used, mean (%)", "srv_kv_cache_usage_mean_med", "KV-cache blocks in use (%)", "percent", False,
         100, "Summed over both servers for 2-GPU experiments, so up to 200%."),
        ("Time to first token p50 (log scale)", "ttft_p50_ms_med", "time to first token", "ms", True, 1, ""),
        ("Inter-token latency p50", "itl_p50_ms_med", "gap between tokens", "ms", False, 1, ""),
        ("Time per output token p50", "tpot_p50_ms_med", "time per output token", "ms", False, 1, ""),
        ("End-to-end latency p50 (log scale)", "e2e_p50_ms_med", "end-to-end latency", "ms", True, 1, ""),
        ("Time to first token p99 (log scale)", "ttft_p99_ms_med", "time to first token", "ms", True, 1, ""),
        ("Inter-token latency p99", "itl_p99_ms_med", "gap between tokens", "ms", False, 1,
         "Decode stalls: a big prefill in the same step, or a preemption."),
        ("Time per output token p99", "tpot_p99_ms_med", "time per output token", "ms", False, 1, ""),
        ("End-to-end latency p99 (log scale)", "e2e_p99_ms_med", "end-to-end latency", "ms", True, 1, ""),
        ("Preemptions (count per run)", "srv_preemptions_med", "preemptions", "none", False, 1, ""),
        ("Prefix cache hit rate (%)", "srv_prefix_cache_hit_rate_med", "prompt tokens found in cache (%)",
         "percent", False, 100, "Should be ~0: prompts are random and the cache is reset before every run."),
        ("vLLM queue wait: mean (ms)", "srv_queue_mean_ms_med", "time in vLLM's queue", "ms", False, 1, ""),
        ("P/D: KV transfer time per request, mean (ms)", "srv_kv_xfer_mean_ms_med", "transfer time", "ms", False,
         1, "Disaggregated prefill/decode experiments only."),
    ]
    panels = [text(COMPARE_GUIDE, {"x": 0, "y": 0, "w": 24, "h": 4})]
    y = 4
    panels.append(row("$scenario", y, repeat="scenario"))
    y += 1
    for i, (title, col, axis, unit, log, scale, desc) in enumerate(charts):
        if i and i % 4 == 0:
            y += 8
        panels.append(barchart(title, by_exp(col, scale), {"x": 6 * (i % 4), "y": y, "w": 6, "h": 8}, axis,
                               unit=unit, log=log, desc=desc, x=None, transformations=matrix))
    y += 8

    panels.append(row("Replay (trace)", y))
    y += 1
    rep = f"FROM runs WHERE mode = 'replay' AND {EXPS} GROUP BY experiment ORDER BY experiment"

    def pq(m):  # p50 and p99 of one latency metric, one bar group per experiment
        return f"SELECT experiment, AVG({m}_p50_ms) AS p50, AVG({m}_p99_ms) AS p99 {rep}"

    for i, (title, sql, axis, unit, log, colors) in enumerate([
        ("Replay: completed (requests/s) and output (tokens/s ÷ 100)",
         f"SELECT experiment, AVG(steady_requests_per_s) AS [requests/s], "
         f"AVG(steady_output_tokens_per_s) / 100 AS [output tokens/s ÷ 100] {rep}",
         "throughput", "none", False, {"requests/s": "#94a3b8", "output tokens/s ÷ 100": "#2563eb"}),
        ("Replay: time to first token p50, p99 (log scale)", pq("ttft"), "time to first token", "ms", True,
         shades("#1d4ed8", "#60a5fa")),
        ("Replay: inter-token latency p50, p99", pq("itl"), "gap between tokens", "ms", False,
         shades("#7c3aed", "#c4b5fd")),
        ("Replay: end-to-end latency p50, p99 (log scale)", pq("e2e"), "end-to-end latency", "ms", True,
         shades("#9a3412", "#fdba74")),
    ]):
        panels.append(barchart(title, sql, {"x": 6 * i, "y": y, "w": 6, "h": 8}, axis, unit=unit, log=log,
                               colors=colors, x="experiment"))
    y += 8
    panels.append(row("All runs of the selected experiments (click a run to open it over time)", y))
    y += 1
    panels.append(table("Runs", RUN_TABLE_SQL.format(where=EXPS), {"x": 0, "y": y, "w": 24, "h": 14}))
    variables = [
        var("experiments", "Experiments", "SELECT DISTINCT experiment FROM runs ORDER BY experiment",
            multi=True, include_all=True),
        var("scenario", "Scenario",
            f"SELECT DISTINCT scenario FROM sweep_agg WHERE {EXPS} ORDER BY "
            "CASE scenario WHEN 'scheduler' THEN 0 WHEN 'baseline' THEN 1 WHEN 'kv_cache' THEN 2 ELSE 3 END",
            multi=True, include_all=True),
    ]
    d = dashboard("vllm-compare", "vLLM: compare experiments", panels, variables, "now-1h", "now",
                  "The same scenarios and rates side by side for several experiments.")
    d["timepicker"] = {"hidden": True}
    for v in d["templating"]["list"]:
        if v["name"] == "scenario":
            v["current"] = {"selected": True, "text": ["All"], "value": ["$__all"]}
    return d


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, d in (("overview", overview()), ("run_detail", run_detail()), ("compare", compare())):
        (OUT / f"{name}.json").write_text(json.dumps(d, indent=2) + "\n")
        print(f"wrote {OUT / name}.json")
