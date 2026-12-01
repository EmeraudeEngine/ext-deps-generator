# Local patches to the Chromium/CEF source tree

Every patch in this directory is applied to the Chromium checkout by
[`builder/chromium_patches.py`](../../builder/chromium_patches.py) during
`build_cef.py`, between automate-git's *update* and *build* phases.

They are **not** the same thing as the flat `patches/*.patch` files one level up:
those are looked up by library name and applied to vendored submodules by
`PatchManager` (`builder/cmake_builder.py`). These target the ~100 GB external
Chromium checkout instead, and are discovered by globbing this directory.

## Why they are files and not working-tree edits

Before this directory existed, these fixes were bare edits in the checkout.
Nothing recorded them, nothing verified them, and a `gclient revert` dropped
them silently — the build still succeeded, the archive still shipped, and the
regression resurfaced in the field weeks later. That is the failure mode this
mechanism removes:

| | bare edit | patch file here |
|---|---|---|
| Survives a fresh checkout | no, silently | yes |
| Survives `gclient revert` | no, silently | yes (re-applied every build) |
| Source drift detected | no | **hard build error** |
| Rationale recorded | in nobody's memory | in the patch preamble |
| Reviewable / diffable | no | yes, in git |

## One set per CEF branch

Patches live in `patches/chromium/<branch>/`, `<branch>` being the CEF branch number
(the 3rd component of the Chromium version): `7871/` for CEF 150
(`150.0.11+gb887805`, Chromium 150.0.7871.115), `8078/` for CEF 156
(`156.0.31+ge603d97`, Chromium 156.0.8078.100). `build_cef.py --branch N` applies
`N/` only, so each set keeps its own `# target-commit:` guards. A branch without a
set is a hard error, never "no patches" (2026-11-30, when CEF 150 was rebuilt with
the 156 options next to 156).

Porting a set to another branch: copy the closest branch's patches, re-verify each
one against the new source (`git show <commit>:<path>` reads a file of another
revision without touching the checkout), regenerate what moved, update every
`# target-commit:`. The 7871 set: `angle-max-texture-bytes` and `mallinfo-overflow`
are the 150 versions restored from `6d7e6ef`; `blink-bindings-pool-size` is the 156
patch unchanged (its target file is byte-identical in 150 and 156).

## File format

A `# key: value` preamble, then a `-p0` diff (no `a/` / `b/` prefixes — the same
convention CEF's own patcher uses):

```
# target-dir: third_party/angle     optional, relative to chromium/src (default '.')
# target-commit: 8d3c5a8caebd       REQUIRED — HEAD of the target repo when authored
# description: one-line summary     optional, shown while applying
#
# Free-form rationale: why it is needed, what breaks without it, how to
# re-verify it on the shipped binary, links to the consumer-side docs.
diff --git base/foo.cc base/foo.cc
...
```

Produce the diff with `--no-prefix`, never by hand:

```bash
cd <checkout>/chromium/src
git diff --no-prefix -- path/to/file.cc >> ../../../patches/chromium/<branch>/my-fix.patch
```

Filenames drive the apply order (sorted), so prefix them (`10-`, `20-`) if two
patches ever touch the same file.

## The `# target-commit:` guard

This is the whole point. On every build the applier compares the header against
the target repo's actual `HEAD`:

- **Match** → apply (or report "already applied" — the check is content-based,
  via `git apply --reverse --check`, never a marker file).
- **Mismatch** → **the build fails** with the two SHAs and what to do.
- **Header absent** → the build fails too. An unguarded patch is precisely what
  we are getting rid of.

When the guard fires after a CEF version bump, the correct move is never to
delete the patch. It is to re-verify that the fix is *still needed* and *still
correct* against the new source, regenerate the diff, and update the SHA.

Which platforms have already been rebuilt with these patches, and how the
resulting archive is published, is tracked in
[`AGENTS.md`](../../AGENTS.md) § CEF → "Publishing a CEF archive".

## Current patches

The same three patches exist in both sets (`7871/` and `8078/`), each guarded by its own
branch's commits (ANGLE `8d3c5a8` / `f10470c`, Chromium `25f5b661` / `46876a0c`).

| File | Target | Platform | Summary |
|---|---|---|---|
| `mallinfo-overflow.patch` | `.` (Chromium) | Linux only | Legacy glibc `struct mallinfo` has `int` fields; past 2 GiB of renderer heap they wrap negative and `checked_cast<size_t>` CHECK-fails on a bare `ud2` — a silent SIGILL with no log line in an official build. Saturate instead. |
| `blink-bindings-pool-size.patch` | `.` (Chromium) | all (inert unless `BLINK_BINDINGS_POOL_SIZE` is set) | Blink's bindings generator opens one worker per core, each reloading the ~225 MiB Web IDL database; several actions at once exhausted a 16 GB Mac (two watchdog kernel panics). The env var caps the pool; `build_cef.py` sets it on RAM-bound machines (`AGENTS.md` § CEF, "Memory-bound machines"). |
| `angle-max-texture-bytes.patch` | `third_party/angle` | all | ANGLE refuses any *single* texture/renderbuffer allocation over `Limitations::maxTextureBytes` (1 GiB) with `GL_INVALID_OPERATION` while every declared capability still reports support. The slicer's HD AA path crosses it (1.19 GiB, 1.76 GiB on a 16K plate), every layer renders black and an empty print file is written. Raised to 2 GiB. |

## Regenerating the ANGLE patch

Two hunks, and the second one is easy to drop by mistake:

- `src/libANGLE/Caps.h` — `Limitations::maxTextureBytes`. Covers D3D11 (Windows)
  and Metal (macOS), which declare no native override.
- `src/libANGLE/renderer/vulkan/vk_renderer.cpp` — `kMemoryAllocationSizeLimit`.
  **Required for Linux to move at all**: the Vulkan backend overwrites the
  `Caps.h` default unconditionally in `vk_caps_utils.cpp` with
  `min(maintenance3.maxMemoryAllocationSize, kMemoryAllocationSizeLimit)`. Note
  the effective ceiling stays driver-dependent there — the Vulkan spec only
  requires drivers to report 1 GiB, though desktop drivers report far more.

```bash
cd <checkout>/chromium/src/third_party/angle
# edit both files, then:
git diff --no-prefix -- src/libANGLE/Caps.h \
    src/libANGLE/renderer/vulkan/vk_renderer.cpp \
    >> ../../../../patches/chromium/<branch>/angle-max-texture-bytes.patch
```

Upstream is moving on this, so expect the guard to fire on a CEF bump: the
1 -> 1.25 GiB bump (ANGLE `8e69854ca6`) first appears in `chromium/7926`, missing
the M151 branch point by four revisions, and it raises **only** `Caps.h`. Still
true on Chromium 156 (checked 2026-11-19, when the patch was regenerated with the
same 2 GiB values): the effective unpatched ceiling is 1.25 GiB on Windows/macOS
and an unchanged 1 GiB on Linux — which clears neither a 16K plate nor, with any
real margin, the case that surfaced this. Re-verify, do not assume the bump fixed
it. The patch preamble carries the full reasoning, including why 2 GiB and not
more.

On a regeneration, the Vulkan hunk usually still applies and only the `Caps.h`
hunk needs rebasing: `git apply -p0 --include=<file>` applies one hunk of the old
patch, then edit `Caps.h` by hand, take the `git diff --no-prefix`, and reverse it
(`git apply -p0 -R`) so the checkout is left as gclient expects it.
