---
id: cef-156-webgl-render-loop-slower-than-150
title: CEF 156 runs a WebGL render-and-readback loop ~11 % slower than CEF 150 on linux64 (cause inside Chromium)
status: open
priority: high
scope: CEF archives (linux64, likely windows64), Chromium 150 -> 156 behaviour, downstream WebGL workloads
opened: 2026-11-30
tags: [cef, chromium-156, webgl, angle, performance, regression]
---

# CEF 156 runs a WebGL render-and-readback loop ~11 % slower than CEF 150 on linux64 (cause inside Chromium)

## Why

A downstream application's export (1692 layers drawn by WebGL in an off-screen renderer, each read back and handed to
a native encoder; the loop is driven by `setTimeout(…, 5)` and polls the readback fence with `setTimeout(1)`) is
~11 % slower on the v019 linux64 archive than on v014's CEF 150, with the same application build: 98.3 s vs
109.6-112.2 s, alternated runs, identical output. The per-layer loop drops from ~23.5 to ~20.5 layers/s.

Already ruled out (run files in `docs/rundb/`, 2026-11-30):
- the V8 cage mode (shared vs multi-cage: same time);
- V8 pointer compression (OFF vs ON: same time);
- the local `patches/chromium/` patches (already in v014, or build-time only);
- the GN arguments (v014 and v019 differ by the compression line only).

What is left is Chromium/CEF 156 itself. Seen on other platforms with the same downstream builds: windows64 (v019,
multi-cage) +8 to +24 %, macOS (v019, shared cage, Metal backend) +0.9 % — macOS differs by its GPU path too.

## What remains

1. Locate the cost inside the loop: a Performance trace (DevTools protocol, non-public downstream build) of the same
   export on CEF 150 and on CEF 156 — JS time, GPU process, timer waits, readback fence polling.
2. Candidates to check first: the timer clamping/alignment of `setTimeout` in 156; WebGL readback
   (`readPixels` / fence) and the ANGLE Vulkan backend; static ANGLE (`use_static_angle = true` in 156, dynamic
   `libGLESv2.so` in 150).
3. If a Chromium switch, a GN argument or a small patch restores the rate, carry it in `build_cef.py` /
   `patches/chromium/`; otherwise record the cost and re-measure on the next CEF bump.

CEF 156 stays the CEF of every consumer meanwhile (owner, 2026-12-01). CEF 150 rebuilt with the 156 options is
published on `v019` only as a fallback (`AGENTS.md` § CEF, "CEF 150 rebuilt with the 156 options"): linux64 and
windows64 are there, macosarm64 joined them on 2026-12-02, macosx64 is postponed.

## ⚠️ Traps

- Measure only with alternated runs: absolute timings drifted ~4 s over one day on the same machine.
- Isolate one variable per build: copy the v019 `args.gn` into a new out dir and change one line; package by
  replacing `libcef.so` and `v8_context_snapshot.bin` in a copy of the extracted v019 distribution; check the BuildID
  every process maps at run time.

## References

- `docs/rundb/2026-11-30-multi-cef-156-render-loop-regression.md`
- `docs/rundb/2026-11-30-rtx-3070-ti-cef-156-shared-vs-multi-cage.md`
- `docs/rundb/2026-11-30-rtx-3070-ti-cef-156-pointer-compression-off.md`
- `docs/rundb/2026-11-30-rtx-3070-ti-cef-150-vs-156-confirmation.md` (end of day: 99.1 vs 112.9 s)
- `AGENTS.md` § CEF (cage mode paragraph; "ANGLE is inside libcef")
