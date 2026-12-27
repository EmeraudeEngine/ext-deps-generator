---
id: vulkan-sdk-1-4-370
title: Move the Vulkan SDK subtree from 1.4.363.0 to 1.4.370.0
status: open
priority: unranked
scope: extract_vulkan_sdk.py (SDK_VERSION), vulkan_sdk_licenses/, the vulkan-sdk/ subtree of every archive, the spirv-headers / spirv-tools / glslang trio
opened: 2026-12-27
tags: [vulkan, validation-layer, moltenvk, macos, v020]
---

# Move the Vulkan SDK subtree from 1.4.363.0 to 1.4.370.0

Owner, 2026-12-27: to be done for **v020**. Not urgent: nothing in the cascade is blocked on 1.4.363.0.

## Why

- **The validation layer is the gain**: 554 commits between the two SDK tags. Only the subjects of the last 70 or so
  were read (2026-12-27): synchronization validation (secondary command buffers, indirect count draws), GPU-AV, data
  races inside the layer, corrected VUID logic. New messages on unchanged engine code are to be expected.
- MoltenVK is 1.4.2 in both SDKs. The GPU driver does not come from the SDK: no performance gain is expected.

## What remains

1. **Try the layer alone first**, on Linux and macOS, without touching the archives: run a few emeraude-engine demos
   with the 1.4.370 layer in place of the bundled one, prove which layer is loaded (`VK_LOADER_DEBUG=layer`), and
   compare the `VUID-` messages with a 1.4.363 run. A real defect gets its item in emeraude-engine.
2. macOS: settle the `VK_KHR_portability_subset` question below before going further.
3. Install SDK 1.4.370.0 on the three OS (macOS: select MoltenVK), set `SDK_VERSION`, refresh `vulkan_sdk_licenses/`
   (files and the tags in its `README.md`), and extract into every `output/` directory.
4. Decide whether the spirv-headers / spirv-tools / glslang trio moves in the same release. If so, it moves together,
   from glslang's `known_good.json` (`README.md`, § spirv-headers), never library by library.
5. emeraude-engine pins its `volk` submodule to the SDK's tag (`vulkan-sdk-1.4.363.0` today): it moves with the headers.
6. Publish as v020, then build the consumers and run the demos under validation on the three OS.

## ⚠️ Traps

- **`VK_KHR_portability_subset` is removed in 1.4.370.0** (macOS release notes: "applications that use this extension
  will no longer build"; layer commit f954f06 "layers: Remove VK_KHR_portability_subset"). emeraude-engine enables it
  on MoltenVK.
  - Build: expected to pass, since the engine mirrors the name and the structure itself
    (`src/Vulkan/PortabilitySubset.hpp`). Not compiled yet. Check that the new headers still define
    `VK_KHR_PORTABILITY_ENUMERATION_EXTENSION_NAME`, which the engine uses as a macro.
  - Run: the layer no longer knows an extension the driver still advertises, so it may report false `VUID-`s on the
    extension name or on the chained structure. This is a deduction, not a measurement: step 1 answers it.
- **MoltenVK became an optional package** of the macOS installer, and LunarG announces its complete retirement.
  `extract_vulkan_sdk.py` refuses the extraction without `libMoltenVK.dylib` and its ICD manifest. Where MoltenVK comes
  from afterwards (Khronos directly, or KosmicKrisp, which needs Metal 4 and macOS 26) is a separate owner decision.
- The macOS SDK layout moved: `macOS/Frameworks` is gone, `vulkan.framework` is in `macOS/Libs`. The script reads `lib/`
  and `share/vulkan/`: check those paths on the installed SDK.
- Windows: the script takes `vulkan-1.dll` from System32 and refuses it unless its version is exactly `SDK_VERSION`.
- Never re-publish v019 in place: a machine stamped with v019 would keep its old content.

## References

- `extract_vulkan_sdk.py`, `AGENTS.md` § Vulkan SDK, `vulkan_sdk_licenses/README.md`.
- Release notes: https://vulkan.lunarg.com/doc/view/1.4.370.0/linux/release_notes.html,
  https://vulkan.lunarg.com/doc/view/1.4.370.0/mac/release_notes.html (the `/doc/sdk/` form returned no content).
- Layer commits: https://github.com/KhronosGroup/Vulkan-ValidationLayers/commits/vulkan-sdk-1.4.370
