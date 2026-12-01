---
id: 2026-11-30-rtx-3070-ti-cef-156-pointer-compression-off
title: CEF 156 linux64 without V8 pointer compression vs v019 — no difference; the regression is Chromium 156 itself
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
  v019: "libcef.so BuildID 05108ebca737da8f3d5da9fbe8832fc3a3e6c684 (== out/Release_GN_x64)"
  no-compression: "local out/Release_GN_x64_nocompress, args.gn of out/Release_GN_x64 with ONLY v8_enable_pointer_compression=false (shared_cage false, sandbox false; confirmed by gn args --list), target cefsimple, libcef.so BuildID e0b95634b640522893af07253187235b90977219"
  cef-150-v014: "libcef.so BuildID 28749ab5325d9d57d178f6d9a7b447ba20843d11"
idle: true
supersedes: []
tags: [cef, v8, pointer-compression, chromium-156, webgl, performance]
---

# CEF 156 linux64 without V8 pointer compression vs v019 — no difference; the regression is Chromium 156 itself

## Goal

`2026-11-30-rtx-3070-ti-cef-156-shared-vs-multi-cage.md` ruled the cage mode out. Test pointer compression itself, the
other V8 difference between the v014 (CEF 150) and v019 (CEF 156) archives.

## Setup

- `gn gen out/Release_GN_x64_nocompress` with the v019 `args.gn`, one line changed
  (`v8_enable_pointer_compression=false`), `autoninja … cefsimple` (55 min on 32 threads). Packaged like the
  shared-cage variant: a copy of the extracted v019 distribution with `Release/libcef.so` (stripped) and
  `Release/v8_context_snapshot.bin` replaced.
- Downstream application, workload, timing and protocol as in the two earlier runs of the day; alternated,
  no-compression first; the first run started once the load average had fallen under 2 after the CEF build.
- Run-time proof (all four variants of the day): every process of each variant (browser, GPU, renderers) maps the
  `libcef.so` of its own build directory, and that file's BuildID equals the intended one (v019 `05108ebc…`, v014
  `28749ab5…` — also the `libcef.so` of the downstream application's old release —, shared cage `553602bb…`,
  no compression `e0b95634…`); each `v8_context_snapshot.bin` equals its out dir's. The launch log of each series
  names the intended binary for every run.

## Results

| Run | CEF 156 variant | Export (s) |
|---|---|---|
| 01 | pointer compression OFF | 113.51 |
| 02 | v019 (compression ON, multi-cage) | 112.66 |
| 03 | pointer compression OFF | 113.00 |
| 04 | v019 | 111.38 |
| 05 | pointer compression OFF | 111.78 |
| 06 | v019 | 112.43 |

- compression OFF: mean 112.77 s, sd 0.89; v019: mean 112.16 s, sd 0.68.
- Every output holds the same 1692 layer entries (identical CRCs) as the CEF 150 reference.

## Observations

- Pointer compression is NOT the cause either. With both V8 differences ruled out, and the GN arguments of v014 and
  v019 differing in nothing else (`git diff` of `BASE_GN_DEFINES` between the two builds: the compression line only),
  the ~11 % lies in Chromium/CEF 156 itself relative to 150.
- The local Chromium patches are not the cause: the ANGLE and mallinfo patches were already in v014 (the patched
  CEF 150 set, `AGENTS.md` § Publishing), and the Blink bindings pool patch only acts at build time.
- A structural change worth keeping in mind for the follow-up: Chromium 156 links ANGLE statically into `libcef.so`
  (`use_static_angle = true`), 150 shipped it as `libEGL.so` / `libGLESv2.so`.
- The v019 timings drift upwards over the day (108.4 → 109.6 → 111.8 → 112.2 s in four alternated series); the
  alternation keeps each comparison fair, absolute values across series are not comparable to the second.

## References

- `docs/rundb/2026-11-30-multi-cef-156-render-loop-regression.md`
- `docs/rundb/2026-11-30-rtx-3070-ti-cef-156-shared-vs-multi-cage.md`
- `docs/todo/cef-156-webgl-render-loop-slower-than-150.md`
