---
id: 2026-11-30-rtx-3070-ti-cef-156-shared-vs-multi-cage
title: CEF 156 linux64, shared cage vs multi-cage, same tree — no difference on a WebGL render-and-readback loop
date: 2026-11-30
kind: ab
machines:
  - hardware: "Intel i9-14900K 24 cores / 32 threads, 128 GB, NVIDIA RTX 3070 Ti 8 GB"
    os: "Debian 13, Linux 7.2.9"
    driver: "NVIDIA 620.70.10"
build: Release
heads:
  ext-deps-generator: develop@85b2cb6c445a1d818efcaee5ce75d3b880a77c2d
  cef: "e603d97 (Chromium 156.0.8078.100), the checkout that produced v019"
  multi-cage: "v019 cef_binary_156.0.31+ge603d97+chromium-156.0.8078.100_linux64, libcef.so BuildID 05108ebca737da8f3d5da9fbe8832fc3a3e6c684 (== out/Release_GN_x64 of that checkout)"
  shared-cage: "local out/Release_GN_x64_sharedcage, args.gn of out/Release_GN_x64 with ONLY v8_enable_pointer_compression_shared_cage=true, target cefsimple, libcef.so BuildID 553602bb8104a55e0513b95712e27a148cab6717"
idle: true   # except the first shared-cage run (load average 22, started right after the CEF build)
supersedes: []
tags: [cef, v8, pointer-compression, multi-cage, shared-cage, webgl, performance]
---

# CEF 156 linux64, shared cage vs multi-cage, same tree — no difference on a WebGL render-and-readback loop

## Goal

`2026-11-30-multi-cef-156-render-loop-regression.md` found a downstream loop ~11 % slower on the v019 linux64 archive
than on CEF 150, and noticed that the shared-cage macOS build did not slow down. Test the cage mode alone.

## Setup

- Shared-cage build: `gn gen out/Release_GN_x64_sharedcage` with the v019 `args.gn` (diff: one line,
  `v8_enable_pointer_compression_shared_cage=true`; `gn args --list` confirmed it), `autoninja … cefsimple` (56 min on
  32 threads). Packaged as a copy of the extracted v019 distribution with `Release/libcef.so` (stripped, as the
  application strips it) and `Release/v8_context_snapshot.bin` replaced. In the v019 archive, both files are
  byte-identical to `out/Release_GN_x64`'s (same BuildID, same snapshot), so the two variants differ by the cage
  option only.
- The downstream application built twice from the same sources (public configuration, Release, Ninja), one build per
  CEF; its own engine library and JS bundle were byte-identical between the two.
- Workload, timing and protocol as in `2026-11-30-multi-cef-156-render-loop-regression.md`; runs alternated, shared
  cage first, cooldown until the load average fell under 2.

## Results

| Run | CEF 156 variant | Export (s) |
|---|---|---|
| 01 | shared cage | 112.85 (load 22 at launch) |
| 02 | multi-cage (v019) | 113.84 |
| 03 | shared cage | 111.10 |
| 04 | multi-cage (v019) | 109.04 |
| 05 | shared cage | 112.85 |
| 06 | multi-cage (v019) | 112.62 |

- shared cage: mean 112.27 s, sd 1.01 (112.0 s without run 01);
- multi-cage v019: mean 111.83 s, sd 2.49.
- Every output holds the same 1692 layer entries (identical CRCs) as the CEF 150 reference; only a version-info entry
  differs.

## Observations

- The cage mode is NOT the cause of the regression: both modes measure the same, within the run-to-run spread.
- The shared cage runs on linux64 without the sandbox (no V8 abort at start, the export completes).
- The macOS-vs-Linux difference of the first run therefore has another cause (GPU path, compositor, platform), not the
  cage.
- Still open: pointer compression itself (OFF in CEF 150, ON in v019) versus the Chromium 150 → 156 change.

## References

- `docs/rundb/2026-11-30-multi-cef-156-render-loop-regression.md` (the hypothesis this run refutes)
- `docs/todo/cef-v8-shared-cage-trial.md`
