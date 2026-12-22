---
id: cef-survives-an-unusable-gpu-process
title: Keep the application alive when Chromium's GPU process is unusable
status: open
priority: high
scope: patches/chromium/<branch>/ (a new patch), with the next CEF build of every platform
opened: 2026-12-22
tags: [cef, chromium, gpu, crash]
---

# Keep the application alive when Chromium's GPU process is unusable

## Why

When its GPU process has failed in every mode, Chromium ends the BROWSER process on purpose. In a browser, only the
browser is lost. With CEF, the browser process is the application: the user loses their work because the web interface
can no longer draw.

Owner decision (2026-12-22): a defect, priority high. The patch leaves the application alive, its web interface stopped,
with a clear message in the log. It is made with the next CEF build, not with a build of its own.

**Mechanism** (read in Chromium 156.0.8078.100, `content/browser/gpu/`):
- `GpuProcessHost::RecordProcessCrash()` counts the deaths AND the failed launches of the GPU process. The third one in
  the same mode calls `GpuDataManagerImplPrivate::FallBackToNextGpuModeDueToCrash()`. One is forgiven for every 5 minutes
  between two of them (10 in the last mode).
- `FallBackToNextGpuMode()` takes the next mode of `fallback_modes_`: hardware (one or two modes), then software GL, then
  the display compositor alone. When the list is empty: `IntentionallyCrashBrowserForUnusableGpuProcess()`, which is
  `LOG(FATAL) << "GPU process isn't usable. Goodbye."`.
- CEF 156 has no callback for any of it: the application is told neither before nor after.

**Where it was met:**
- a downstream application receives it from its users, mostly on Windows, in normal use;
- nine `kill -KILL` of the GPU process in a row, on Linux (three modes): exit −5 at the ninth, 3 runs out of 3, with the
  official CEF 156 build and with ours;
- a session end on Linux: the system signals the helpers too, the zygotes die, every relaunch fails
  (`GPU process launch failed: error_code=1002`). This half is already covered on the application's side, by a helper that
  obeys SIGTERM / SIGHUP only when the application sends them (emeraude-engine,
  `PlatformSpecific::acceptTerminationFromParentOnly()`);
- Unreal Engine 5.6.1 with its CEF 128.4 has the same defect: "The GPU process has crashed 9 time(s)", "GPU process isn't
  usable. Goodbye.", and the engine is gone (<https://forums.unrealengine.com/t/2657521>, 2025-09).

## What remains

1. **The patch**, in `patches/chromium/<branch>/`. With no mode left: one `LOG(ERROR)` that says it, a state "no GPU process
   any more", and `GpuProcessHost::Get()` answers `nullptr` from then on. It already does at the end of the browser and,
   on Windows, at the end of the session (`IsSessionEnding()`), so its callers handle it.
2. **To decide with the owner when it is written**: how the application learns it (a line in the log only, or a callback,
   which changes CEF's API); whether a new try is allowed later, on a delay or at the application's request.
3. **The proof, on the three platforms**: the nine kills, then a GPU process that crashes at every device allocation. The
   application stays alive, stops normally, and the message is in the log. One single kill still gives a GPU process
   relaunched in hardware mode, as today.

## ⚠️ Traps

- `--disable-gpu-process-crash-limit` is NOT the answer. Measured on Linux with a GPU process that crashes at every device
  allocation: without the switch, 6 deaths then a software GPU process and a working interface; with it, 72 launches or
  deaths in 20 s, no software fallback, no interface.
- `FallBackToNextGpuMode()` reads `fallback_modes_.back()` right after the fatal call: the patch must return before it, and
  `FallBackToNextGpuModeDueToCrash()`, which may call it twice, must stop there too. Its other
  callers: `InitializeGpuModes()`, `UpdateGpuFeatureInfo()`, `GpuProcessHost::DidFailInitialize()`, and
  `DisableHardwareAcceleration()`, whose loop ends only when the mode changes.
- Whoever asks for a GPU channel tries again when it gets none: check that a `nullptr` answered for ever is not a busy loop.
- Every `LOG(FATAL)` of one build ends at the same address: a crash is attributed by its message, never by its offset.
- One set of patches per CEF branch, each with its `# target-commit:` guard (`patches/chromium/README.md`).

## References

- emeraude-engine `docs/caution-points.md` § *The system's stop*.
- `patches/chromium/8078/`: the three patches of the current branch, as models.
