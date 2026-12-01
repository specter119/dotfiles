# llama-server — Inkling-2-Mini UD-Q4_K_XL (RTX PRO 4500 Blackwell, 32 GB)

Local OpenAI-compatible API server for Thinking Machines Lab's
Inkling-2-Mini, unsloth Dynamic V3 quantised (UD-Q4_K_XL), served by the
Unsloth llama.cpp CUDA build. All agents and tools point at
`http://127.0.0.1:8080/v1`.

Replaced the previous Qwen3.8-27B service on this machine — that model's
weights were deleted, this one is 17.6 GB against 27B's larger footprint.

## What the model is

`inkling2_loop`: 24 blocks, hidden 2304, **128 experts with 8 active**
(`general.size_label = 128x1.8B`), native context 1,048,576. It is a sparse
MoE, which is the whole reason this config looks the way it does: per-token
compute is that of a ~2B dense model while resident weights are those of a
26B-class one, so memory is the binding constraint and throughput is not.

Three consequences follow, and every flag below traces to one of them:

1. **Weights are the memory floor.** 17.6 GB of UD-Q4_K_XL + 639 MB vision
   projector. On a 32 GB card that leaves ~13 GB for KV cache and compute
   buffers — enough for a large context, but not for anything generous on top.
2. **It is a reasoning model.** The chat template emits a
   `Thinking effort level: <num>` system message and defaults to **0.9** when
   the client sends no `reasoning_effort`. That default is expensive (see
   [Reasoning effort](#reasoning-effort)), so the server sets a lower default.
3. **Native context is 1M, the card supports 640K here.** KV size, not model
   capability, decides `--ctx-size`.

## Hardware

|          | Value                                                        |
| -------- | ------------------------------------------------------------ |
| GPU      | RTX PRO 4500 Blackwell, 32 623 MiB VRAM                       |
| Driver   | 597.16, WSL2 (Windows driver only — no CUDA toolkit in Linux) |
| System   | 78 GB RAM, 20 threads                                        |
| Compute  | sm_120 (Blackwell), CUDA 13.3 runtime from the unsloth bundle |

WSL2 supplies `libcuda.so.1` through `/usr/lib/wsl/lib`; the CUDA *runtime*
libraries (`libcudart`, `libcublas`, `libcublasLt`, `libnvJitLink`) are not
present and cannot be apt-installed without root, so the install script unpacks
the pinned NVIDIA redistributables next to the binary. `llama-server` finds them
through the bundle's `$ORIGIN` rpath.

## Install layout

| Path                                                          | What                                                   |
| ------------------------------------------------------------- | ------------------------------------------------------ |
| `~/.local/opt/llama.cpp/<tag>/`                                | one unpacked Unsloth bundle per release tag            |
| `~/.local/opt/llama.cpp/current`                               | symlink the unit resolves through                      |
| `~/.cache/huggingface/hub/models--unsloth--Inkling-2-Mini-GGUF` | the two GGUFs (weights + mmproj) and `.hf-meta.json`   |
| `~/.local/share/llama-server/llama-cpp-install.sh`             | `ensure` / `verify` / `reinstall` / `check` / `path`     |
| `~/.local/share/llama-server/model-sync.sh`                    | `ensure` / `model` / `mmproj` / `verify` / `update`     |
| `~/.config/systemd/user/llama-server.service`                  | the unit                                               |

Both scripts are idempotent and offline-safe: a matching size (and sha256 where
the HF API gives one) short-circuits to exit 0, so a boot with no network still
starts an already-populated directory. Bundle tags are never mutated in place —
`reinstall` stages the new tag beside the target and swaps it atomically.

The two scripts use deliberately different verbs, because the things they
version are different:

| | binary (`llama-cpp-install.sh`) | weights (`model-sync.sh`) |
| --- | --- | --- |
| `ensure` | install the pin if missing | fetch any missing file |
| `verify` | re-check the bundle, print version | re-check all three sha256 |
| `check` | ask GitHub for a newer release, change nothing | — |
| `reinstall` / `update` | re-download the **same** pin | re-fetch **only changed** files |
| `path` | print the binary path | — |

There is no `update <tag>`: a tag typed on the command line would have no pinned
sha256 to verify against. Moving versions is an edit of `TAG` and
`ASSET_SHA256`, then `reinstall`. `model-sync.sh update` is incremental — it
refreshes the HF metadata table and re-downloads only files whose size or sha256
changed, so an unchanged 17.6 GB file costs one API call, not a download.

The Unsloth bundle is **not** self-contained. `tar tzf` of the released
`cuda13-portable` archive lists 61 members, all ggml/llama objects — no
`libcudart`, `libcublas` or `libcublasLt`. `libggml-cuda.so` NEEDs
`libcudart.so.13`, `libcublas.so.13` and `libcublasLt.so.13`, so the runtime
redist downloads are required, not defensive.

## Measured on this card

Every number below comes from this machine and this GPU. Unless a table says
otherwise it was measured on b12649-mix-c7059d6; the unit now runs
b12858-mix-86f7dbf (see [Upgrade to b12858](#upgrade-to-b12858-mix-86f7dbf)).

### Context size vs. the VRAM cliff

Prefill is the sensitive signal. A 26 K-token prompt prefills at ~2 100 tok/s
while there is headroom, and collapses when the driver starts oversubscribing
VRAM into host RAM. The cliff is sharp and it is what picks `--ctx-size` and
`--cache-type` (no drafter loaded, ubatch 512 unless noted):

| ctx     | KV   | ubatch | VRAM peak (MiB) | headroom | 26K prefill  |
| ------- | ---- | ------ | --------------- | -------- | ------------ |
| 131 072 | f16  | 512    | 27 628          | 4 995    | 2 090 tok/s  |
| 196 608 | f16  | 512    | 28 257          | 4 366    | 2 139 tok/s  |
| 262 144 | q8_0 | 512    | 27 631          | 4 992    | 2 074 tok/s  |
| **262 144** | **q8_0** | **1024** | **30 084** | **2 539** | **2 175 tok/s** |
| 262 144 | f16  | 512    | 31 642          | 981      | 2 133 tok/s  |
| 262 144 | q8_0 | 512 + drafter | 30 008 | 2 615  | 2 091 tok/s  |
| 262 144 | f16  | 512 + drafter | 32 282 | 341    | **timeout**  |

Three things this table settles:

- **q8_0 KV is worth ~4 GB at 256K**, not a marginal amount: 31 642 → 27 631 MiB,
  for a decode difference inside noise (92.9 vs 90.6 tok/s). q4_0 goes a further
  2.2 GB; see [KV q4_0 and the 384K attempt](#kv-q4_0-and-the-384k-attempt).
- **256K with f16 KV technically fits** (981 MiB spare) but sits one allocation
  away from the cliff — adding a drafter at the same context pushed it to
  32 282 MiB and the identical prompt timed out instead of prefilling.
- **ubatch 1024 costs 2.5 GB and buys 10 % prefill** (2 175 vs 2 074 tok/s).
  That is affordable only because q8_0 freed 4 GB first. ubatch 2048 does not
  fit at all and collapses prefill to **78 tok/s**.

### KV q4_0 and the 384K attempt

Re-measured on the same build with the unit's other flags unchanged (mmproj
loaded, `--parallel 2`, cold distinct prompts, 2–3 cold loads each):

| ctx     | KV   | ubatch | VRAM peak (MiB) | 26K prefill   | decode      |
| ------- | ---- | ------ | --------------- | ------------- | ----------- |
| 262 144 | q8_0 | 1024   | 30 104          | ~2 230 tok/s  | ~90 tok/s   |
| **262 144** | **q4_0** | **1024** | **27 926** | **~2 240 tok/s** | **~91 tok/s** |
| 393 216 | q4_0 | 512    | 29 439          | ~2 140 tok/s  | ~91 tok/s   |
| 393 216 | q4_0 | 832    | 31 279          | ~2 180 tok/s  | ~91 tok/s   |
| 393 216 | q4_0 | 1024   | 32 281          | at the cliff  | —           |
| 524 288 | q4_0 | 512    | > 32 200        | **cliff**     | —           |

- **q4_0 KV costs nothing measurable here.** Prefill and decode are inside
  noise, and a 200K-token needle test (5 facts at different depths, temp 0)
  scored 5/5 for both q8_0 and q4_0 at 256K, and 5/5 at ~350K tokens with
  q4_0 at 384K.
- **K and V must be the same type.** For q8_0/q4_0 this prebuilt logs
  `no FlashAttention vector kernel compiled for K/V types q8_0-q4_0, converting
  K and V to f16 instead (slow)`; 384K with that mix crossed the cliff.
- **The compute buffer, not KV, is what grows past 256K**, and it scales with
  ctx × ubatch (`common_memory_breakdown_print`): 7 970 MiB at 256K/ubatch 1024;
  at 384K, 8 207 (ubatch 512), 10 028 (832), 11 810 (1024), 20 177 (2048).
  More context has to be paid for in ubatch.
- **Why the unit stayed at 256K on b12649.** 384K/ubatch 512 fits at 29.4 GB, but costs
  ~4 % prefill and leaves only the ~2.2 GB that Windows and other processes
  hold outside llama-server as margin; one of its cold loads landed at
  32 192 MiB and prefilled at 1 545 tok/s. The 2.2 GB q4_0 frees is kept as
  headroom instead.
- **Rejected:** `--batch-size 4096 --ubatch-size 2048` (62 tok/s prefill at
  384K, 1 610 at 256K), ubatch 1536 (~2 100 tok/s at 256K, slower than 1024),
  `--no-mmproj-offload` (saves ~840 MiB, but a 1 026-token image goes from
  ~1.2 s to ~8 s).
- **`--cache-ram`:** `-1`, `16384` and `32768` behaved identically in testing
  (RSS 3.0 → 3.9 GB, a repeated 26K prompt served from cache in 0.08 s), so the
  unit bounds it at 16 GB to keep WSL memory from growing without limit.

### Upgrade to b12858-mix-86f7dbf

Same unit flags (256K, q4_0 KV, ubatch 1024), A/B/A server order, cold
distinct prompts, temperature 0:

| build | VRAM after load (MiB) | 26K prefill | 100K prefill | decode (median of 8) |
| ----- | --------------------- | ----------- | ------------ | -------------------- |
| b12858-mix-86f7dbf | **21 061** | **~3 960 tok/s** | **3 213 tok/s** | **100.8 tok/s** |
| b12649-mix-c7059d6 | 27 973 | ~2 245 tok/s | 1 826 tok/s | 93.4 tok/s |
| b12858-mix-86f7dbf (repeat) | 21 053 | ~3 910 tok/s | 3 187 tok/s | 102.8 tok/s |

A cold 200K-token prompt drops from 137.5 s to 79.7 s to first token. Quality
checks on the new build: 6/6 fixed QA, 5/5 needle recall at 200K. The release
notes credit the chunked and banded Inkling 2 relative-bias attention and the
faster MoE prompt processing. The other tables in this section were measured on
b12649.

### 384K on b12858

The compute buffer no longer forces a smaller ubatch past 256K, so the unit now
runs `--ctx-size 393216` at ubatch 1024. One server per row, cold loads, unit
flags otherwise unchanged:

| ctx | VRAM peak (MiB) | 26K prefill | 100K prefill | decode | 2 concurrent | needle |
| --- | --------------- | ----------- | ------------ | ------ | ------------ | ------ |
| 262 144 | 21 073 | ~3 970 tok/s | 3 209 tok/s | 98.8 tok/s | 110.8 tok/s | 5/5 at 200K |
| **393 216** (3 loads) | **22 729–22 751** | **~3 840–3 870 tok/s** | **~3 155 tok/s** | **~100 tok/s** | 106–111 tok/s | **5/5 at 350K** |
| 524 288 | 24 395 | ~3 890 tok/s | 3 173 tok/s | 100.4 tok/s | 111.5 tok/s | not run |

- 384K costs 1.7 GB and ~2–3 % prefill at 26K, and is still ~5 GB below where
  the old 256K config sat on b12649 (27 926 MiB). The three cold loads peaked
  within 22 MiB of each other.
- A cold 350K-token prompt prefills at 1 895 tok/s (184.6 s to first token) and
  all five needles are recalled.

### 640K + DSpark on b12858

The unit is sized for two agent sessions that a router compacts at ~272K
tokens, plus the compaction request itself (full history + a summarise
instruction + the summary), in one `--kv-unified` pool. Same flags otherwise:

| config | VRAM peak (MiB) | 26K / 100K prefill | decode (median of 8) | 2 × 290K + compaction | pool overflow |
| ------ | --------------- | ------------------ | -------------------- | --------------------- | ------------- |
| 640K, ngram-mod | 26 291 | ~3 850 / 3 130 tok/s | 100.3 tok/s | both 5/5, compaction OK | idle slot restored from RAM, 1.3 s |
| **640K, DSpark** (3 loads) | **29 300–29 627** | **~3 740 / 3 079 tok/s** | **124.2 tok/s** | **both 5/5, compaction OK** | **idle slot restored from RAM, 0.9 s** |
| 512K, DSpark | 27 457 | ~3 820 / 3 119 tok/s | 123.3 tok/s | compaction **HTTP 500**, context exceeded | slot cache dropped, 141 s re-prefill |
| 640K, no `--kv-unified` | — | — | — | — | fails to start |

- **DSpark is now a +24 % decode win**, the reverse of b12649 (see below). It
  costs ~3.3 GB: drafter weights 469 MiB, its f16 KV ~2.5 GB, extra compute.
  Quantising the draft KV or shrinking the draft ubatch did not bring the peak
  under 29.4 GB, so the defaults are kept. That leaves ~3 GB to the card; if
  Windows-side GPU use eats it, prefill degrades (restart to recover), WSL
  memory is not affected.
- **512K is too small for this workload**: two sessions past 256K exceed the
  pool and the compaction request fails.
- **Keep `--kv-unified`.** Without it this build reserves a 48.8 GB compute
  buffer at 640K (14.2 GB at 320K) and exits during warm-up, with or without
  DSpark.
- **Pool overflow is not fatal.** llama.cpp logs `failed to restore state`,
  saves the idle slot to the host prompt cache, and restores it on its next
  request. Host RSS peaked at 17 GB with MemAvailable never below 55 GB.
- **One session's long prefill starves the other's decode** (~1 tok/s while a
  200K prompt prefills), with either speculation type.
- Beyond 640K: 768K fits at 27.7 GB without DSpark and recalls 5/5 at 750K, but
  a cold 600K/750K prompt takes 7.4/10.9 min to first token; 1M peaks at 31 GB.

### Speculation on b12649: DSpark was a regression, ngram-mod was free

Cold, distinct prompts, 8 samples, A/B/A server order to rule out drift
(256K / q8_0 / ubatch 512):

| variant                 | median decode | at depth | VRAM peak |
| ----------------------- | ------------- | -------- | --------- |
| no speculation          | **91.7** tok/s | 79.3     | 27 628    |
| `ngram-mod` 8–16        | 90.7          | **89.7** | 27 644    |
| DSpark, `n-max 2`       | 71.6          | 76.5     | 30 117    |
| no speculation (repeat) | 91.2          | 78.2     | 27 628    |

DSpark's drafter reports 0.90 acceptance yet **still loses 20 t/s** — its
per-step cost exceeds what the accepted tokens buy back, which is consistent
with a 128-expert MoE where a draft batch re-reads all expert weights. It also
costs 2.4 GB. `ngram-mod` drafts from the token history, so it has no weights
and no buffers: it ties at cold start (within noise of the repeat pair) and is
13 % faster at depth, where prompts repeat structure. Hence the unit drops
`--model-draft` entirely on that build.

An earlier pass appeared to show the opposite because it repeated the same
prompt three times inside one server; ngram-mod drafts from the context it has
already seen, so repeats inflate it. Cold, distinct prompts are the honest
measurement and are what the table above uses.

### Reasoning effort

The template default (0.9) versus the levels, same prompt, temperature 0:

| `reasoning_effort` | agent question | light coding |
| ------------------ | -------------- | ------------ |
| template default (0.9) | 1 068 tok / 12.1 s | 338 tok / 4.2 s |
| `medium`               | 435 tok / 4.9 s   | 328 tok / 3.4 s |
| `low` (unit default)   | **354 tok / 3.7 s** | 219 tok / 2.3 s |
| `minimal`              | 305 tok / 3.6 s   | 282 tok / 3.3 s |

`low` is not a quality sacrifice — on the agent question it produced the
better-targeted answer (it asked for the journal output instead of speculating),
for a third of the tokens and time. It is set as a **server default, not a cap**:
a client that sends `reasoning_effort` (or `chat_template_kwargs`) still
overrides it per request, verified up to `high`.

### Throughput summary

| Scenario                          | Result                    |
| --------------------------------- | ------------------------- |
| decode, short cold prompt         | ~91 tok/s                 |
| decode, at depth (~26K context)   | ~80–90 tok/s              |
| prefill, 26K prompt               | ~2 075 tok/s              |
| 2 concurrent requests (unified KV)| 407 tok in 3.4 s → 120 tok/s aggregate |
| time to first token, warm         | < 1 s                     |
| start (load 17.6 GB + 640K KV)    | ~4 s with weights in the page cache; minutes on the first cold read from disk |

## End-to-end checks (this unit, verbatim flags)

- text completion, `finish_reason: stop`, reasoning split into
  `message.reasoning_content` with the answer in `message.content`
- vision: 1600×1000 PNG sent as a data URL → `prompt_n` 1 030, correct
  description. `--image-max-tokens 4000` bounds what one image can consume.
- tool calling: `finish_reason: tool_calls` with
  `{"city":"Shanghai"}` — so agent frameworks can drive it directly
- `--parallel 2 --kv-unified`: two simultaneous requests, no slot errors
- `/metrics` 2 587 B, `/v1/models`, `/props` all healthy
- reasoning default verified live: 354 tokens, not 1 068

## Operations

```sh
systemctl --user daemon-reload
systemctl --user enable --now llama-server   # start + autostart on login
systemctl --user status llama-server          # logs via: journalctl --user -u llama-server -f
curl http://127.0.0.1:8080/v1/models          # health / model check
curl http://127.0.0.1:8080/metrics            # prometheus metrics (--metrics)
```

Checking for a newer binary: `llama-cpp-install.sh check` (read-only). To move,
edit `TAG` + `ASSET_SHA256`, run `reinstall`, then restart the unit.
Updating weights: `model-sync.sh update`, which re-reads the HF API and
re-downloads only files whose size or sha256 changed.

## Flags, and why each is there

| Flag | Reason |
| ---- | ------ |
| `--n-gpu-layers all` | 17.6 GB fits; nothing belongs on the CPU |
| `--ctx-size 655360` | two ~272K sessions plus compaction in one pool (see 640K + DSpark on b12858) |
| `--parallel 2` + `--kv-unified` | two agent sessions share one 640K pool; split mode fails to start on this build |
| `--flash-attn on` | required for quantised KV; sm_120 supports it |
| `--cache-type-k/v q4_0` | 2.2 GB below q8_0 at 256K, speed and 200K needle recall unchanged; K and V must match |
| `--ubatch-size 1024` | +10 % prefill over 512; 2048 collapses prefill to 78 tok/s |
| `--model-draft` + `--spec-type draft-dspark` | +24 % decode on b12858 for ~3.3 GB; `--spec-draft-n-max 2` per Unsloth |
| `--cache-ram 16384` | bounds the host prompt cache so WSL memory cannot grow without limit; `-1` measured no better |
| `--ctx-checkpoints 16` | cheap rewind points for long agent turns |
| `--metrics` | the table above is reproducible from `/metrics` |
| `--jinja` | the model's chat template needs it (tools, effort, thinking) |
| `--reasoning-effort low` | server default only; per-request override still works |
| `--image-max-tokens 4000` | bounds vision cost on a 32 GB card |
| `--temp/--top-p/--top-k/--min-p` | sampling defaults for OpenAI-compatible clients (clients override) |

No `--fit`: the defaults are already measured to fit. With `--n-gpu-layers all`
set explicitly, the default `--fit on` aborts at startup (`n_gpu_layers already
set by user`) and changes nothing; on, off and unset measured identical VRAM and
prefill.

## Known limits

- **Do not copy this KV budget to a dense model.** q4_0 KV here is sized for a
  24-block MoE; a dense 27B needs far more KV per token.
- **q4_0 KV is a headroom decision, not a speed decision.** At ≤128K, f16 is
  within noise; use f16 if you lower `--ctx-size`. Keep K and V the same type.
- **Headroom is ~3 GB at 640K with DSpark.** Peak is 29.3–29.6 GB of 32.6 GB,
  so a Windows-side GPU app using a few GB can push the driver into
  oversubscription; the symptom is collapsed prefill, and restarting the unit
  recovers it. Swap DSpark back to `--spec-type ngram-mod` for ~6 GB headroom.
- **`--reasoning-effort low` is a default, not a cap.** Long reasoning tasks
  that need `high` must ask for it per request.
- **The first start after a reboot is slow** — the 17.6 GB of weights have to
  come off disk before anything answers, and the very first boot on a clean
  machine also downloads ~18 GB. Later starts are ~4 s while the page cache is
  warm.
