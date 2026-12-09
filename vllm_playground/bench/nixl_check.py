"""GPU -> GPU transfer check with NIXL, shaped like vLLM's P/D KV handoff.

Two processes, one GPU each (like a prefill and a decode server). "prefill" fills a buffer and
publishes its NIXL metadata through files in XDIR; "decode" READs that buffer into its own GPU
(vLLM's NixlConnector pulls KV the same way), checks every byte, and reports bandwidth.

    CUDA_VISIBLE_DEVICES=0 python bench/nixl_check.py prefill XDIR 256 &
    CUDA_VISIBLE_DEVICES=1 python bench/nixl_check.py decode  XDIR 256

256 MB is about the KV cache of one 4,500-token prompt for Qwen2.5-7B (57 KB/token).
Set UCX_PROTO_INFO=y to have UCX print which transport it picked (cuda_ipc = GPU-direct).
"""
import os
import pathlib
import sys
import time

import torch
from nixl._api import nixl_agent, nixl_agent_config

role, xdir, mb = sys.argv[1], pathlib.Path(sys.argv[2]), int(sys.argv[3])
repeats = 5
n = mb * 2**20 // 2  # int16 elements
xdir.mkdir(parents=True, exist_ok=True)
agent = nixl_agent(role, nixl_agent_config(backends=["UCX"]))
print(f"{role}: GPU {torch.cuda.get_device_name()}, NIXL backends {agent.get_plugin_list()}", flush=True)


def wait_for(path: pathlib.Path, timeout: float = 120):
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() > deadline:
            sys.exit(f"{role}: timed out waiting for {path}")
        time.sleep(0.1)


def close(remote: str | None = None):
    """Tear down in vLLM's NixlConnector order: drop the peer, deregister memory, then free the agent
    while CUDA is still up. Without this, the destructors at interpreter exit segfault."""
    global agent
    if remote:
        agent.remove_remote_agent(remote)
    agent.deregister_memory(reg)
    del agent
    torch.cuda.synchronize()


def finish(code: int):
    """Exit without running native library destructors: NIXL 0.9 / UCX segfault in their own
    teardown after Python has shut down (exit 139 even with close() and a successful transfer)."""
    print(f"{role}: clean shutdown, exit {code}", flush=True)
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(code)


if role == "prefill":
    buf = (torch.arange(n, device="cuda", dtype=torch.int32) % 32749).to(torch.int16)  # known pattern
    reg = agent.register_memory(buf)
    (xdir / "prefill.descs").write_bytes(agent.get_serialized_descs(agent.get_xfer_descs(buf)))
    (xdir / "prefill.meta.tmp").write_bytes(agent.get_agent_metadata())
    (xdir / "prefill.meta.tmp").rename(xdir / "prefill.meta")  # publish atomically
    # stay alive (memory registered) until decode says it's done
    while not any(b"done" in m for msgs in agent.get_new_notifs().values() for m in msgs):
        time.sleep(0.05)
    print("prefill: decode finished reading", flush=True)
    close()
    finish(0)

elif role == "decode":
    buf = torch.zeros(n, device="cuda", dtype=torch.int16)
    reg = agent.register_memory(buf)
    wait_for(xdir / "prefill.meta")
    remote = agent.add_remote_agent((xdir / "prefill.meta").read_bytes())
    remote_descs = agent.deserialize_descs((xdir / "prefill.descs").read_bytes())
    local_descs = agent.get_xfer_descs(buf)

    times = []
    for i in range(repeats):
        buf.zero_()
        torch.cuda.synchronize()
        handle = agent.initialize_xfer("READ", local_descs, remote_descs, remote)
        t0 = time.perf_counter()
        state = agent.transfer(handle)
        while state == "PROC":
            state = agent.check_xfer_state(handle)
        times.append(time.perf_counter() - t0)
        if state != "DONE":
            sys.exit(f"decode: transfer {i} failed: {state}")
        agent.release_xfer_handle(handle)

    expected = (torch.arange(n, device="cuda", dtype=torch.int32) % 32749).to(torch.int16)
    ok = torch.equal(buf, expected)
    best = min(times)
    print(f"decode: READ {mb} MB x{repeats}: " + ", ".join(f"{t * 1000:.1f}" for t in times) + " ms; "
          f"best {mb / 1024 / best:.1f} GB/s; data {'OK' if ok else 'CORRUPT'}", flush=True)
    agent.send_notif(remote, b"done")
    time.sleep(0.5)  # let the notification go out before tearing down the connection
    close(remote)
    finish(0 if ok else 1)
