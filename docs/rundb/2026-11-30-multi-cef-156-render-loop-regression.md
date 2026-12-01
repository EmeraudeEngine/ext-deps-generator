---
id: 2026-11-30-multi-cef-156-render-loop-regression
title: CEF 156 (v019) slows a WebGL render-and-readback loop on Linux and Windows, not on macOS
date: 2026-11-30
kind: ab
machines:
  - hardware: "Intel i9-14900K 24 cores / 32 threads, 128 GB, NVIDIA RTX 3070 Ti 8 GB"
    os: "Debian 13, Linux 7.2.9"
    driver: "NVIDIA 620.70.10"
  - hardware: "Intel i7-13850HX 20 cores / 28 threads, 80 GB, NVIDIA RTX 3500 Ada Generation Laptop GPU 12 GB"
    os: "Windows 11 Pro 26H2 (build 26300)"
    driver: "NVIDIA 596.58, Vulkan 1.4.329"
  - hardware: "Apple M6, 12-core CPU, 12-core GPU, 16 GB unified memory"
    os: "macOS 27.2.1"
    driver: "MoltenVK 1.4.2, Vulkan 1.1.357"
build: Release
heads:
  ext-deps-generator: develop@85b2cb6c445a1d818efcaee5ce75d3b880a77c2d
  cef-archive-old: "v014 cef_binary_150.0.11+gb887805+chromium-150.0.7871.115 (V8 pointer compression OFF)"
  cef-archive-new: "v019 cef_binary_156.0.31+ge603d97+chromium-156.0.8078.100 (pointer compression ON: multi-cage on linux64/windows64, shared cage on macOS)"
idle: true   # Linux and macOS idle; Windows had other interactive sessions open (see Observations)
supersedes: []
tags: [cef, v8, pointer-compression, multi-cage, shared-cage, webgl, performance]
---

# CEF 156 (v019) slows a WebGL render-and-readback loop on Linux and Windows, not on macOS

## Goal

A downstream CEF application measured a slower export between two of its releases. Find whether the regression comes
from the application or from the CEF archive, and whether it follows the V8 cage mode of the v019 build.

## Setup

- Workload: the application exports one scene as 1692 layers. Each layer is drawn by WebGL in an off-screen (OSR)
  renderer, read back to an ArrayBuffer and handed to a native encoder over the zero-copy bridge; the JS loop is
  driven by `setTimeout(…, 5)` and polls the readback fence with `setTimeout(1)`. The same frozen scene file
  (identical SHA256) on every machine; the output is compared entry by entry (CRC).
- Timing: from the save dialog's answer to the "finished" notification (Linux) or to the output file's mtime (macOS,
  Windows). Cold launch per run, isolated configuration, runs alternated between the variants, a cooldown until the
  load average fell under 2 (Linux, macOS).
- Variants:
  - **old release**: the application's previous release, on CEF 150 (v014);
  - **new release**: the application's next release built from its release tags, public configuration, on CEF 156
    (v019);
  - **new release + CEF 150** (Linux only): the SAME new-release sources and JS bundle, configured with
    `CEF_PACKAGE_VERSION=150.0.11+gb887805+chromium-150.0.7871.115` from v014. The application's own engine library
    was byte-identical between the two builds; only CEF differed.

## Results

Seconds, one value per run.

| Machine | Old release (CEF 150) | New release (CEF 156) | Delta |
|---|---|---|---|
| Linux, RTX 3070 Ti (multi-cage) | 96.99, 97.79, 97.97 — mean 97.58, sd 0.52 | 109.90, 107.31, 108.10 — mean 108.44, sd 1.33 | +11.1 % |
| Windows, RTX 3500 Ada (multi-cage) | 99.32, 98.83, 142.78 — median 99.32 | 122.93, 121.86, 124.04 — mean 122.94, sd 1.09 | +8 % (mean) to +24 % (median) |
| macOS, Apple M6 (shared cage) | 141.27, 140.95, 141.66 — mean 141.29, sd 0.36 | 143.44, 142.60, 141.68 — mean 142.57, sd 0.88 | +0.9 % |

CEF-only A/B on Linux (same application build, alternated):

| Variant | Runs | Mean |
|---|---|---|
| new release + CEF 150 (no pointer compression) | 99.37, 98.78, 96.67 | 98.27 s, sd 1.42 |
| new release + CEF 156 v019 (multi-cage) | 108.58, 108.35, 111.83 | 109.59 s, sd 1.95 |

- Swapping CEF alone moves the new release from 109.6 s to 98.3 s; it then sits 0.7 s from the old release.
- Phase split (Linux, screenshots every 30 s): the per-layer render loop runs at ~23.5 layers/s on CEF 150 and
  ~20.5 layers/s on CEF 156; the final packaging step (~24 s) does not change.
- Every output holds the same 1692 layer entries (identical CRCs) in every variant; only a version-info entry differs.

## Observations

- The regression follows the cage mode of the v019 archive: the two multi-cage platforms (linux64, windows64) slow
  down, the shared-cage platform (macOS) does not. On Linux the CEF-only A/B attributes the whole delta to the CEF
  archive.
- NOT proven in isolation: the Linux A/B changes Chromium 150 → 156 AND pointer compression OFF → multi-cage at once,
  and macOS also differs by its GPU path (Metal/MoltenVK). The decisive run is the one `docs/todo/cef-v8-shared-cage-trial.md`
  plans: the same CEF 156 for linux64 rebuilt with `v8_enable_pointer_compression_shared_cage=true`, A/B against v019.
- Windows: the old release is bimodal (two runs at ~99 s, one at 143 s); the machine had other interactive sessions
  open. Three runs cannot separate the modes; the new release was steady.

## References

- `docs/todo/cef-v8-shared-cage-trial.md`
- `build_cef.py`, `BASE_GN_DEFINES` and `PLATFORM_GN_DEFINES["macos"]`
- `AGENTS.md` § CEF, point 2 (cage mode)
