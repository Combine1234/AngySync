# Reproduce the coordination benchmarks

Run these commands from a clone of the revision you want to measure. They create temporary synthetic rooms. They do not need paid models, a hosted account, a pairing link or access to your projects.

```sh
uv sync --locked
uv run --locked python scripts/benchmark_reservations.py --rounds 3
uv run --locked python scripts/benchmark_reservations.py --reads --rounds 3
uv run --locked python scripts/benchmark_loopback.py --rounds 3
uv run --locked --with tiktoken==0.14.0 python scripts/benchmark_coordination.py
```

Each command writes CSV to standard output. Compare the same fixtures on the same machine, with other workloads stopped. Keep raw rows and use the median across runs. A single machine's timings are local observations.

## Competing claims

Two to five writers start at a barrier. Each participant uses a separate membership and task grant. One set of trials uses distinct paths. The other gives everyone the same path. The winner renews at three quarters of the lease duration. The provider clock then moves past the original expiry. Every losing writer tries again, checks the holder, and finally retries in sequence after the prior owner finishes. The script fails if ownership or cleanup is wrong. Only the initial concurrent calls are timed.

## Provider reads

With 0, 500 and 2,000 live reservations, the meter counts provider requests and the bytes of their compact decoded JSON before the bridge adds task information. It reports the size of the compact MCP result separately. Neither size includes transport headers or compression. A warm-up collects sizes outside the timer. Each median covers 12 further reads.

## Local HTTP and text processing

The loopback test starts a fresh Core process on `127.0.0.1` for each round. One writer claims and releases either one or 128 files per cycle with 0, 500 and 2,000 other paths held. It verifies the count acquired, the count released and the number still held. Each round includes one warm-up per case, 60 measured cycles per batch size and load, 30 full-state reads and 60 check-ins. The last two cases time local filtering of a short repeated prompt and roughly 200 KB of generated Python. The `--quick` flag reduces sample counts for a smoke test.

## MCP responses

The coordination fixture uses three independent rooms with 0, 1, 5 and 10 peers. Each peer asks a synthetic question. A warm-up precedes 30 samples of each tool. The CSV reports the median of the per-room medians and the median of the per-room 95th percentiles. The delivery test places 30 questions per room into an already waiting inbox. It measures local delivery through the in-process provider and MCP bridge, excluding time to generate a reply.

The tokenizer uses `o200k_base`. Text and structured JSON describe the same response. Count them separately. Tool definitions are measured separately as well. These are payload estimates. They do not measure a model's context, cache, billing or application overhead.

See the [two-writer walkthrough](quickstart.md#try-it-with-a-teammate) for a manual test and [agent read options](connect-agents.md#compact-status-and-incoming-questions) for choosing the right level of detail.
