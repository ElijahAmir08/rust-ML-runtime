# Victor's Rust KV-cache package

Download `victor-rust-kv-package-2026-12-07.zip` from this directory and extract
it outside the working repository. Start with `START-HERE.md` inside it, or read
[the committed quickstart](../../docs/victor-rust-kv-quickstart.md).

The package contains both Git bundles, exact changed-file copies, patches,
commit records, source hashes, CPU results, and build/test/Grafana commands.
It requires the existing repository, initialized vLLM base, working Linux GPU
environment, cached model, and workload trace; it does not bundle those assets.

- Functional parent payload: `382c1b5a1ac831f01a865ea4621b556ae9f4d919`
- vLLM payload: `374fdcd41cd38ff73b3406ee3305cc189bc4f075`
- ZIP SHA-256: `921021445ef43b1bdf475814f8be0267855cfe9c2d68e905765f249c5e6bb26b`
- ZIP size: 629,494 bytes

Both bundles were verified and successfully imported into separate bare stores
whose object sources did not contain the payload commits beforehand. Their
imported parent gitlink matches the imported vLLM commit. ZIP CRC and every
entry's bytes were verified. These transfer checks do not run vLLM or inference.

This ZIP was generated before the packaging-only commit that stores it, avoiding
an archive containing itself. The imported payload has all functional source,
tests, and instructions; the later storage commit only adds the packaged copy.
No remote branch was pushed or merged.

Normal vLLM tests and V100 inference remain unverified. The normal-import
preflight and test gates in the quickstart must pass before a long comparison.
