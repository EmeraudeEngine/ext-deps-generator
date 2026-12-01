---
id: 2026-12-01-rtx-3070-ti-cef-150-rebuilt-156-options
title: CEF 150 rebuilt with the 156 GN options (pointer compression ON, multi-cage) vs the v014 CEF 150 — same speed
date: 2026-12-01
kind: ab
machines:
  - hardware: "Intel i9-14900K 24 cores / 32 threads, 128 GB, NVIDIA RTX 3070 Ti 8 GB"
    os: "Debian 13, Linux 7.2.9"
    driver: "NVIDIA 620.70.10"
build: Release
heads:
  ext-deps-generator: "develop@85b2cb6c445a1d818efcaee5ce75d3b880a77c2d + uncommitted per-branch patch sets (patches/chromium/7871/)"
  cef-150-v014: "v014 cef_binary_150.0.11+gb887805+chromium-150.0.7871.115_linux64, pointer compression OFF, libcef.so BuildID 28749ab5325d9d57d178f6d9a7b447ba20843d11"
  cef-150-rebuilt: "same file name, built 2026-12-01 (published on v019 after this run), pointer compression ON, shared cage OFF, sandbox OFF, Chromium 25f5b661 + ANGLE 8d3c5a8 + the 3 patches of patches/chromium/7871/, libcef.so BuildID 929d63aa5717569bc41d02789cf514f87bb445cb, archive SHA-256 d5511ef1a98ccbb86f2bad60233c57152d42cf7227ee225dc947779e318df4ed"
idle: true
supersedes: []
tags: [cef, cef-150, pointer-compression, webgl, performance]
---

# CEF 150 rebuilt with the 156 GN options (pointer compression ON, multi-cage) vs the v014 CEF 150 — same speed

## Goal

Before publishing the rebuilt CEF 150 next to CEF 156 on `v019`: check that a downstream application consumes the
archive the way it consumes a published one, and that the 156 options (pointer compression ON, multi-cage) cost
nothing on 150 — the v014 CEF 150 had compression OFF, and the 156 slowdown was already shown not to come from V8
(`2026-11-30-rtx-3070-ti-cef-156-pointer-compression-off.md`).

## Setup

The same downstream application sources (its next release, public configuration), built twice, differing by the CEF
distribution only: the v014 archive, and the rebuilt archive dropped into the consumer's archive cache under the
same name (the consumer extracted and stripped it itself; the shipped `libcef.so` keeps BuildID `929d63aa…`). The
JS bundle is byte-identical between the two builds; the engine library differs only by its `__DATE__` string.
Workload, timing and protocol as in the 2026-11-30 runs (render-and-readback export of a frozen scene, 1692 layers);
alternated, v014 first; load average under 2.1 (1-minute) before every run.
Run 02 overlapped a 15 s `dump_syms` of the archive's libcef (pinned to E-cores 24-31, `nice 19`).

## Results

| Run | CEF 150 | Export (s) |
|---|---|---|
| 01 | v014 (compression OFF) | 97.90 |
| 02 | rebuilt (compression ON) | 100.48 (overlapped `dump_syms`) |
| 03 | v014 (compression OFF) | 96.47 |
| 04 | rebuilt (compression ON) | 98.32 |
| 05 | v014 (compression OFF) | 99.35 |
| 06 | rebuilt (compression ON) | 99.24 |

- v014: mean 97.91 s, sd 1.44; rebuilt: mean 99.35 s, sd 1.09 (98.78 s without run 02). Difference +1.4 s
  (+1.5 %), within the run-to-run spread of either set.
- Every output holds the same 1699 entries with identical CRCs, also identical to the 2026-11-30 outputs (CEF 150
  and CEF 156).
- For scale: CEF 156 (v019) measured 112.87 s on the same workload the day before
  (`2026-11-30-rtx-3070-ti-cef-150-vs-156-confirmation.md`).

## Observations

- The 156 GN options cost nothing measurable on CEF 150: the rebuilt archive keeps CEF 150's speed, ~13 s ahead of
  CEF 156. Consistent with the V8 A/Bs of 2026-11-30: the 156 slowdown is Chromium 156 itself.
- The archive is consumable as is (extraction, strip, link, run, clean shutdown through the remote console).
- An earlier attempt of this series stopped at its first rebuilt-CEF run: the harness gave that build a fresh, empty
  configuration directory (remote console closed), nothing to do with the archive. Not counted.

## References

- `AGENTS.md` § CEF, "CEF 150 rebuilt with the 156 options, next to 156 on `v019`"
- `docs/todo/cef-156-webgl-render-loop-slower-than-150.md`
- `docs/rundb/2026-11-30-rtx-3070-ti-cef-150-vs-156-confirmation.md`
