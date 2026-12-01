---
id: 2026-11-30-rtx-3070-ti-cef-150-vs-156-confirmation
title: Same downstream build on CEF 150 (v014) vs CEF 156 (v019), end-of-day confirmation — CEF 150 is 12 % faster
date: 2026-11-30
kind: ab
machines:
  - hardware: "Intel i9-14900K 24 cores / 32 threads, 128 GB, NVIDIA RTX 3070 Ti 8 GB"
    os: "Debian 13, Linux 7.2.9"
    driver: "NVIDIA 620.70.10"
build: Release
heads:
  ext-deps-generator: develop@85b2cb6c445a1d818efcaee5ce75d3b880a77c2d
  cef-150: "v014 cef_binary_150.0.11+gb887805+chromium-150.0.7871.115_linux64, pointer compression OFF, libcef.so BuildID 28749ab5325d9d57d178f6d9a7b447ba20843d11"
  cef-156: "v019 cef_binary_156.0.31+ge603d97+chromium-156.0.8078.100_linux64, libcef.so BuildID 05108ebca737da8f3d5da9fbe8832fc3a3e6c684"
idle: true
supersedes: []
tags: [cef, chromium-156, webgl, performance, regression]
---

# Same downstream build on CEF 150 (v014) vs CEF 156 (v019), end-of-day confirmation — CEF 150 is 12 % faster

## Goal

Re-measure the CEF 150 vs CEF 156 comparison of `2026-11-30-multi-cef-156-render-loop-regression.md` at the end of the
day, after the v019 timings had drifted upwards over four series.

## Setup

Same downstream application sources (its next release, public configuration), built twice, the two builds differing
by the CEF distribution only (its engine library and JS bundle byte-identical). Workload, timing and protocol as in the
earlier runs of the day; alternated, CEF 150 first; load average under 0.5 before every run. Each run's launch log
names the intended binary.

## Results

| Run | CEF | Export (s) |
|---|---|---|
| 01 | 150 (v014) | 96.57 |
| 02 | 156 (v019) | 112.91 |
| 03 | 150 (v014) | 99.86 |
| 04 | 156 (v019) | 113.51 |
| 05 | 150 (v014) | 100.81 |
| 06 | 156 (v019) | 112.18 |

- CEF 150: mean 99.08 s, sd 2.22; CEF 156: mean 112.87 s, sd 0.67; CEF 156 costs +13.8 s (+13.9 %).
- Every output holds the same 1692 layer entries (identical CRCs); only a version-info entry differs.

## Observations

- Confirms the earlier A/B (98.3 vs 109.6 s). CEF 150 stayed at 98-99 s all day while v019 drifted from ~108 to
  ~113 s, so the gap widened rather than closed.
- With V8 ruled out (`…-shared-vs-multi-cage.md`, `…-pointer-compression-off.md`), this is Chromium/CEF 156's cost.

## References

- `docs/todo/cef-156-webgl-render-loop-slower-than-150.md`
- `docs/rundb/2026-11-30-rtx-3070-ti-cef-156-pointer-compression-off.md`
