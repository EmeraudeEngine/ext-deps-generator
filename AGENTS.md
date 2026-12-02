# AGENTS.md - AI Context File

## Project Purpose
Cross-platform build system for external C/C++ dependencies. Generates static libraries for Windows (MD/MT), Linux, and macOS.

## Architecture

```
build.py                    # Main entry point (static libs from the YAML registry)
build_cef.py                # SEPARATE path: CEF from source (see § CEF below)
builder/
  config.py                 # BuildConfig, Library, LibraryRegistry classes
  cmake_builder.py          # CMake build orchestration + PatchManager
  meson_builder.py          # Meson build orchestration + cross-compilation
  msys2_builder.py          # MSYS2 build orchestration (Windows, for libvpx)
  autotools_builder.py      # Autotools build orchestration (Linux/macOS) + PatchManager
  platforms/
    base.py                 # Abstract Platform class
    windows.py              # Windows-specific (MSVC flags, CRT validation)
    linux.py                # Linux-specific
    macos.py                # macOS-specific
libraries/*.yaml            # Library configurations
patches/                    # Git patches applied before build (see Patch System)
repositories/               # Git submodules (library sources) — EXCEPTION: libressl is a
                            # vendored release tarball, not a submodule (see Vendored Sources)
output/                     # Built libraries (per-config subdirs)
builds/                     # Build intermediates
CMakeLists.txt              # Test project to validate all libs link correctly
```

## Prerequisites

### All Platforms
- Python 3.10+
- CMake 3.26+ (some libraries — e.g. openal-soft — use the `$<BUILD_LOCAL_INTERFACE:...>` generator expression introduced in 3.26)
- Git (for submodules and patch system)

### Windows
- Visual Studio 2022 (MSVC v143 toolchain)
- MSYS2 (required for building libvpx — provides bash/make for its configure script)
  - Install from https://www.msys2.org/
  - Run `pacman -S make diffutils perl` inside MSYS2 to install required tools (libvpx's `configure` needs `diff` and aborts with "Perl is required to build" without `perl`); the preflight check refuses to start when one is missing
  - NASM recommended for x86_64 assembly optimizations (`pacman -S nasm` or install via Windows PATH)
  - The MSYS2 `bash.exe` and `make` must be accessible (used to run libvpx's configure/make targeting MSVC)
  - Set `MSYS2_PATH` environment variable if MSYS2 is not installed at `C:\msys64`
- Python packages: `pip install -r requirements.txt` inside the project venv (installs PyYAML, Meson, Ninja — these have no convenient system installer on Windows)

### macOS
- Xcode Command Line Tools
- Meson and Ninja (e.g., `brew install meson ninja`)
- PyYAML (e.g., `pip install PyYAML` in the project venv)
- Autoconf, Automake, Libtool and NASM (`brew install autoconf automake libtool nasm`): the
  preflight check refuses to start without them, whatever `--library` names. Homebrew installs
  GNU libtoolize as `glibtoolize` only; the Autotools builder hands it to hwloc's `autogen.sh`
  through `LIBTOOLIZE` (autoreconf honours it), nothing to set by hand.
  ⚠️ **Never put `/opt/homebrew/opt/libtool/libexec/gnubin` in `PATH`**: besides `libtoolize`
  it holds a GNU `libtool` that shadows Apple's, and CMake archives every static library with
  `libtool -static` — ktx failed with `libtool: error: unrecognised option: '-static'`. The
  preflight check now refuses a non-Apple `libtool` (2026-10-10).
- With the Python packages in the venv (`pip install -r requirements.txt`), **activate it**
  (`source .venv/bin/activate`): the preflight looks `meson`/`ninja`/`cmake` up in `PATH`, so
  calling `.venv/bin/python build.py` alone reports Meson missing.

### Linux
- GCC or Clang toolchain
- CMake 3.26+. Ubuntu 22.04's system package is 3.22 and is **too old** — install a newer one either via `pip install cmake` in the project venv (matches the macOS/Windows flow) or via Kitware's APT repo at https://apt.kitware.com/
- Meson and Ninja (e.g., `apt install meson ninja-build`, or `pip install -r requirements.txt` in the project venv)
- PyYAML (e.g., `apt install python3-yaml`, or `pip install PyYAML` in the project venv)

## Build policy — what every library in this archive must look like

> [!IMPORTANT]
> **Project-wide rule.** The archive exists to be linked into an engine with a fixed ABI
> profile, so every library is configured toward the same four targets. Apply them when
> adding a library, and when revisiting one. Deviating is allowed — being *silent* about it
> is not: any deviation is written in the library's YAML header and in its README entry,
> with the measurement or the upstream limitation that forced it.
>
> 1. **Static libraries.** `BUILD_SHARED_LIBS=OFF` plus whatever per-library switch upstream
>    adds on top, and `CMAKE_POSITION_INDEPENDENT_CODE=ON` so the archives can land in a
>    shared object later. A shared artifact is a last resort, taken only when the static form
>    is not actually supported upstream — see § Shared-library artifact (`onnxruntime`),
>    which is the one current exception and says how it was measured.
> 2. **C++20.** The consuming engine and `DependenciesTest` are C++20; a library compiled to
>    an older standard can present a different API through the same headers (the
>    `std::string_view` guards are the classic case). Prefer `CMAKE_CXX_STANDARD: 20` in the
>    YAML — but check that upstream honours it: simdjson up to 4.x, for one, overwrote it from
>    its own cache variable and silently ignored the command line (fixed in 5.x, see
>    `libraries/simdjson.yaml`).
> 3. **No C++ exceptions.** The engine compiles with `-fno-exceptions`, so a library whose
>    headers can throw into engine code is a compile error waiting to happen. Turn off the
>    exception interface wherever upstream offers a switch (`SIMDJSON_EXCEPTIONS`,
>    `LIGHTUSD_CXX_EXCEPTIONS`) and record the consumer-side macro that must accompany it.
>    Note the distinction: the switch usually selects an *API* (error codes instead of
>    throws), which is what matters here; compiling the library's own sources with
>    `-fno-exceptions` is a separate, stricter step that is not required.
> 4. **No RTTI when it is reachable.** Hardest of the four and the one to sacrifice first:
>    many upstreams have no switch, and some libraries need `dynamic_cast` internally. Turn
>    it off where a switch exists and the library builds without it. RTTI confined behind a C
>    ABI (a shared library, or an archive whose headers expose no polymorphic type) never
>    reaches the engine and is not worth fighting.
>
> These four are about the *interface the engine links against*, not about taste. A library
> that gets two of them right and documents the other two is fine; a library that quietly
> gets one wrong costs a debugging session in the engine.

**Audited 2026-08-31, whole cascade.** Every C++ library now pins `CMAKE_CXX_STANDARD: 20`
(`cpp_std: c++20` for the Meson build, harfbuzz) except where upstream refuses it, and the exception/RTTI switches that exist upstream are set
explicitly rather than left on a default. The C-only libraries (zlib, bzip2, xz, brotli,
libpng, libjpeg-turbo, libwebp, libtiff, libvpx, the audio codecs, freetype, hwloc,
cpu_features, libressl, ufbx, spirv-headers, libzip, lib3mf) are out of scope for points 2 to
4. The standing deviations, each argued in its own YAML header (tinyusdz left this table on
2026-10-10: its LightUSD rc4 port guards the unguarded C++17 `set()` with a patch):

| library | deviation | why |
|---|---|---|
| `glslang` | C++17 | `set(CMAKE_CXX_STANDARD 17)` unguarded (CMakeLists.txt:229) — a `-D` is silently ignored; lifting it needs a patch |
| `taglib` | C++17 | same unguarded `set()` at the top of its CMakeLists |
| `bc7enc_rdo` | C++17 | sets the `CXX_STANDARD` **target property**, which outranks the cache variable |
| `lunasvg` | C++17 | same, target property (CMakeLists.txt:57) |
| `reproc` | C++11 / C99 | same, target property set on every target it creates (cmake/reproc.cmake:111) |
| `onnxruntime` | shared library | the static form is not installable upstream — measured, see § Shared-library artifact |

⚠️ Two override mechanisms defeat `-DCMAKE_CXX_STANDARD`, and both do it **silently** — no
warning, no error, the build simply uses the other standard. An unguarded
`set(CMAKE_CXX_STANDARD …)` in the upstream CMakeLists shadows the cache entry, and a
`CXX_STANDARD` *target property* outranks it entirely. So never trust the YAML to describe
what was compiled: read the standard back from the generated `build.ninja`
(`grep -o '\-std=[a-z+0-9]*' builds/<config>/<lib>/build.ninja | sort -u`), which is how the
C++ rows above were found. Where a library overrides, the option is left OUT of the YAML
rather than kept as a decorative no-op, and the deviation is written in its header.
Subdirectory scopes count too: `ktx` builds at C++20 while the astc-encoder it vendors and
installs alongside builds at C++14, because that subdirectory sets its own.

Four libraries declare `languages: [c, cxx]` but compile no C++ translation unit today
(`zstd`, `flac`, `libsndfile`, `cppzmq` — the latter is header-only): they carry the standard
option dormant, which costs nothing and starts working the day upstream adds C++ sources.
`pthread-win32` carries it untested, being Windows-only.

**Added after that audit (2026-09-10, for v016): `manifold` and `onetbb`.** Both pin C++20
and both verified from the generated `build.ninja`. manifold needed
`patches/manifold.patch` for it — an unguarded `set(CMAKE_CXX_STANDARD 17)`, the same trap
as glslang and taglib, patched here rather than accepted because the library is new and its
headers are consumed straight away. oneTBB honours the command line unaided (it guards its
own default). Neither upstream offers an exception or RTTI switch, and neither needs one:
manifold reports errors through a status enum and only throws behind
`MANIFOLD_ASSERT && MANIFOLD_DEBUG` (both off), while oneTBB derives `TBB_USE_EXCEPTIONS`
from `__EXCEPTIONS` / `_CPPUNWIND` so its throwing paths compile out of the headers on their
own under `-fno-exceptions`. Both carry a *deployment* consequence instead — see
§ Static oneTBB below.

Only three upstreams offer an exception switch (`glslang`, `SPIRV-Tools` on MSVC,
`tinyusdz`/LightUSD) and three an RTTI switch (`glslang`, `SPIRV-Tools`, `tinyusdz`/LightUSD); all are set the policy way.
Note what that does *not* buy on Windows: the builder passes `/EHsc` in `CMAKE_CXX_FLAGS` for
every library (`builder/platforms/windows.py`), so the MSVC compile line still enables
exceptions regardless of those per-library switches. Making the Windows builds
exception-free is a builder-wide change, not a per-library one, and nobody has needed it yet.

## Key Concepts

### Build Configuration String
Unified grammar: `{os}.{arch}-{build_type}[-{os_tag}]`, where `{os_tag}` encodes
whatever else changes the ABI of the produced static libraries (so
ABI-incompatible builds never overwrite each other in the same folder):

- Linux: `{os}.{arch}-{build_type}-glibc{ver}` (e.g., `linux.x86_64-Release-glibc2.35`)
- macOS: `{os}.{arch}-{build_type}-sdk{ver}` (e.g., `macos.arm64-Release-sdk12.0`)
- Windows: `{os}.{arch}-{build_type}-{runtime}` (e.g., `windows.x86_64-Release-MD`)

The `{os}` prefix is always `linux`/`macos`/`windows` (matches `platform_name`).
Implemented in `BuildConfig.build_suffix` (`builder/config.py`).

**Linux libc tag** (`detect_libc_tag()`): reflects the **build host's** glibc,
which is the *floor* — static `.a` archives embed versioned libc symbol refs
(e.g. `memcpy@GLIBC_2.14`), and the highest one determines the oldest distro the
final binary can run on. The tag reflects this floor; it does **not** lower it.
For true "runs on every distro" compatibility, ALSO build against an old glibc
(a manylinux container or a sysroot) — the tag then records that lower floor.
Other portability factors to control at the toolchain level: `_GLIBCXX_USE_CXX11_ABI`
(libstdc++ dual ABI), a conservative CPU baseline (no `-march=native`), and
`-fPIC` (already set in `linux.py`).

### YAML Library Config
```yaml
name: libname
source_dir: repositories/libname      # Can be overridden per-platform
build_system: cmake                   # or autotools, meson, or msys2
languages: [c, cxx]
depends_on: [zlib, brotli]
cmake_options:
  OPTION: value
meson_options:
  feature_option: disabled     # Meson feature options: enabled/disabled/auto
  bool_option: true            # Meson boolean options: true/false
platforms:
  windows:
    source_dir: path/to/windows/cmake  # Platform-specific source
    build_system: cmake                # Platform-specific build system
    cmake_options: {}
    meson_options: {}
    extra_c_flags: "-DFOO"             # Appended to C flags
    runtime_MT:                        # MT-specific options
      OPTION: value
    runtime_MD:                        # MD-specific options
      OPTION: value
disabled_platforms: [windows]          # Skip on these platforms
```

### Path tokens in `cmake_options` values

String values inside `cmake_options` (top-level or platform-specific) are run through
a simple token substitution by `CMakeBuilder` before being passed as `-DKEY=value`:

| Token | Resolves to |
|-------|-------------|
| `${INSTALL_PREFIX}` | The install/output directory for the current build configuration (`output/<config>`) |
| `${ROOT_DIR}` | The ext-deps-generator root directory |
| `${SOURCE_DIR}` | The library's source directory (after `source_dir` resolution) |
| `${BUILD_DIR}` | The library's build intermediate directory (`builds/<config>/<lib>`) |

Use this when a library expects a path that depends on the build layout — e.g. `spirv-tools`
needs `SPIRV-Headers_SOURCE_DIR=${INSTALL_PREFIX}` so it picks up the headers from the
previously installed `spirv-headers` package without re-adding it as a CMake subdirectory.

### Windows generator: Ninja (since 2026-10-20)
Every CMake library — and the `DependenciesTest` project — is generated with **Ninja** on Windows,
as on Linux and macOS (`WindowsPlatform.get_generator()`). The "Visual Studio 17 2022" generator
it replaces compiled the sources of one target serially: `cmake --build --parallel N` is MSBuild's
`/m` (N *projects* at a time) and no recipe passed `/MP`, so the large single targets (onnxruntime,
tinyusdz) kept one core busy. Measured on the 28-thread build box (2026-10-20), CPU at 13-31 % with
Visual Studio, ~99 % during Ninja compilations:

| Configuration | Visual Studio (v019, existing build trees) | Ninja, from scratch | Ninja + `/Z7` (2026-10-22) |
|---|---|---|---|
| Release-MD | 2004 s | 1288 s | 1147 s |
| Debug-MD   | 1607 s | 951 s  | 858 s  |
| Release-MT | 2056 s | 1347 s | —      |
| Debug-MT   | 1619 s | 958 s  | 839 s  |

onnxruntime ~710 s → ~280 s, tinyusdz ~226 s → ~67 s. What remains is mostly the serial configure
of ~50 libraries (`docs/todo/build-independent-libraries-concurrently.md`).

What the switch implies — keep it in mind when touching the Windows path:
- **cl.exe comes from PATH.** `CMakeBuilder` runs every `cmake` call under
  `WindowsPlatform.get_msvc_env()` (vcvarsall captured once, like the Meson builder). No `-A`: the
  architecture is the vcvarsall one.
- **A build tree of another generator is deleted** before configuring
  (`CMakeBuilder._discard_build_dir_of_another_generator`): CMake refuses to reconfigure it. The
  first Ninja build of a library is therefore a full one.
- **`/Zc:inline` is passed explicitly** (`WindowsPlatform._VS_PROJECT_DEFAULTS`, new with the switch):
  it is the default of a project created in the IDE, NOT of a CMake-generated `.vcxproj` — the v019
  archives were built without it. An object then stops carrying the bodies of the inline functions
  it does not reference: SPIRV-Tools-lint.lib (Release-MD) 4442370 → 856636 bytes with the SAME
  generator (7× fewer functions), the Release libraries of the set 1087 → 476 MiB. Code that relied
  on a non-conforming inline (defined in one .cpp, used elsewhere) would fail to link: every
  configuration's `DependenciesTest` links the whole set.
- **Debug information lives in the objects: `/Z7`** (owner decision 2026-10-22,
  `WindowsPlatform._DEBUG_INFORMATION`), on the three Windows paths:
  CMake (the Debug / RelWithDebInfo flags, plus `CMAKE_MSVC_DEBUG_INFORMATION_FORMAT` =
  `$<$<CONFIG:Debug,RelWithDebInfo>:Embedded>` with `CMAKE_POLICY_DEFAULT_CMP0141=NEW` for the
  3.25+ projects), Meson (`plain` + `debug=false` + `optimization=0` + `/Z7` in `c_args`/`cpp_args`;
  `b_vscrt` keeps the debug CRT) and libvpx's MSBuild (`patches/libvpx.patch`: `DebugInformationFormat`
  `OldStyle` in Debug, `None` in Release like every other Release library).
  Why: with `/Zi` every object records the ABSOLUTE path of a compile PDB in the build tree, and the
  archive misses many of them. On the build machine the link silently finds the build tree; on any
  other machine a Debug consumer gets LNK4099 and loses those objects' debug information. Measured
  in the PUBLISHED v019 Debug-MD (Visual Studio): 3710 objects depend on an external PDB, 376 of
  those references point to a file the archive does not ship (vpxmdd.pdb ×210, tbb12_debug.pdb,
  harfbuzz's one-PDB-per-source from Meson…). Ninja made it worse: its OBJECT libraries (draco,
  libwebp, crypto/ssl, …) compile into a `vc140.pdb` per library, all with the same name, never shipped
  (lib/ is flat). With `/Z7`: 0 object depends on an external PDB in Debug-MD and Debug-MT (3899
  objects embed their types; the 20 others are ml64 assembler objects, whose `-Zi` means "symbols",
  not a type server); projet-alpha's Debug build (Emeraude.dll links crypto, ssl, libwebp, harfbuzz,
  opus, zip) relinked with the ext-deps build tree HIDDEN: 0 LNK4099. The first Ninja claim
  ("0 LNK4099 with the build tree hidden" from `DependenciesTest`) was wrong: that link did not pull
  those objects. The check that counts is the type-server scan of every shipped `.lib`.
  Cost: Debug-MD `.lib` 2316 → 3946 MiB (the types moved inside), `.pdb` 1361 → 949 MiB (only the link
  PDBs of the DLLs and executables are left: onnxruntime, protoc, flatc, …, still found by
  `WindowsPlatform._is_shipped_pdb`), folder 3824 → 5042 MiB; Release unchanged (469 MiB of `.lib`).
  The other generator differences in Debug went with it (the `.debug$S` growth, the target-named PDBs).
- **Generator-dependent file names.** libzmq tagged its archives with the toolset only under the
  Visual Studio generator (`if(MSVC_IDE)`); `patches/libzmq.patch` keeps `libzmq-v143-mt-s[gd]-4_3_6.lib`
  for every generator, because consumers link that name (the test project, a downstream application).
  After a generator change, compare the produced file list with the previous archive's.
- **C++20 module scanning.** CMake ≥ 3.28 scans every C++20 source for modules under Ninja. A library
  whose build makes sources depend on a file produced by another source of the same target (libzmq's
  MSVC precompiled header) gets a `ninja: error: dependency cycle`; `CMAKE_CXX_SCAN_FOR_MODULES: false`
  in its YAML is the fix when the library has no module.
- **libvpx stays on MSBuild** (its configure generates `.vcxproj` files, § MSYS2 Builder); the MSYS2
  builder sets `UseMultiToolTask` / `EnforceProcessCountAcrossBuilds` in the environment, which MSBuild
  reads as properties, so its sources compile in parallel too (~125 s → 77 s).

### Windows CRT Validation
After each library build, `dumpbin /directives` validates .lib files:
- MT: only `LIBCMT`
- MTd: only `LIBCMTD`
- MD: only `MSVCRT`
- MDd: only `MSVCRTD`

Build fails immediately if wrong CRT detected.

**LTCG rejection (infallible-by-construction):** a lib containing `/GL` (LTCG)
objects is rejected outright, BEFORE the directive scan. LTCG compilands store
their `/DEFAULTLIB` directives in opaque metadata that `dumpbin /directives`
cannot read — such a lib used to sail through validation as "no CRT directives
found" while silently pulling the wrong CRT (seen with libvpx: a `/GL` `/MD`
Release lib inside the Debug-MD package → LNK4098 in every consumer Debug
link). Detection scans the archive for the MSVC anonymous-object ClassID
(`{0CB3FE38-D9A5-4DAB-AC9B-D6B6222653C2}`) stamped on every `/GL` compiland
(`WindowsPlatform._contains_ltcg_objects`). `/GL` is forbidden in shipped
archives anyway: it ties the .lib to the exact producing MSVC toolset.

### Build-machine paths (`BuildConfig.path_remap_flags`)
**No archive may carry the absolute path of the machine that built it** (owner requirement,
2026-09-23): `__FILE__` / `assert()` bake `<root>/repositories/<lib>/…` (or `<root>/builds/…` for
sources a library copies or generates into its build tree — cryptopp-cmake) into **every
application linking the archive**. Measured on LycheeSlicer before the fix: ~85 strings per
executable, ~440 in the engine library (libressl, libzmq, opus, mpg123, tinyusdz, libjpeg-turbo,
hwloc, lame, cryptopp, draco, libtiff), on the three OSes.

`BuildConfig.path_remap_flags` rewrites them relative to the ext-deps-generator root
(`repositories/libressl/crypto/…`), for the root as given **and** its resolved path:
GCC/Clang `-fmacro-prefix-map=<root>/=`, MSVC `/d1trimfile:<root>\` + `/d1trimfile:<root>/`
(undocumented, relied on by Chromium; it strips rather than remaps, and matches the path as
spelled, hence both separators). Every builder carries them: the platforms' `get_c_flags()` /
`get_cxx_flags()` (CMake, `CMAKE_<LANG>_FLAGS`), the Autotools `CFLAGS`/`CXXFLAGS`, and Meson —
in the macOS **cross file** when there is one (a command-line `-Dc_args` would *replace* its list
and drop `-arch`), `-Dc_args`/`-Dcpp_args` otherwise. **Macros only**, never `-ffile-prefix-map`:
the Debug archives stay debuggable. Validated on Linux 2026-09-23 on libressl (CMake), hwloc
(Autotools) and harfbuzz (Meson): 0 occurrences of the root left.

⚠️ Not covered by a compiler flag, handled per library:
- **hwloc** compiles its run-state directory (`${localstatedir}/run/hwloc/`, read at runtime)
  from the install prefix → `localstatedir: /var` in `libraries/hwloc.yaml` (Linux/macOS; the
  Windows CMake build has no such path).
- **libvpx** compiles its whole `configure` command line, `--prefix=<root>/output/…` included, into
  `vpx_codec_build_config()` (`repositories/libvpx/configure:846`). Left as is: LycheeSlicer does
  not embed libvpx. Fixing it means rewriting the generated `vpx_config.c` after configure.
- **Assembler sources** (NASM: libjpeg-turbo SIMD) name each object's `STT_FILE` symbol after
  the absolute source path CMake hands them — 27 strings per archive, no NASM option remaps it
  (2.16). `LinuxPlatform.post_install()` removes every `STT_FILE` symbol naming a file under the
  root from the installed archives (`objcopy --strip-symbols`; informational only, no role in
  linking or at runtime). It runs from the CMake, Meson and Autotools builders. Not needed on
  Windows (the linker drops COFF symbols) nor on macOS without `-g`.
- ⚠️ **A library whose YAML omits a language does not receive that language's flags**
  (`languages` defaults to `[c]`, and `CMAKE_CXX_FLAGS` is only passed for `cxx`) — neither the
  remapping nor `-fPIC` / `-arch` from the platform. lib3mf (C++, no key), lunasvg's C
  sub-library plutovg (`[cxx]`) and libtiff's C++ wrapper `tiffxx` (no key) fell in it: their
  Debug archives leaked the root through `assert()`. All three declare `[c, cxx]` since
  2026-10-10. When adding a library, list **every** language it compiles, sub-libraries included.
- The **MSYS2 builder** (libvpx on Windows) drives libvpx's own Visual Studio projects and does
  not receive the flags.
- **Meson on Windows drops the trailing backslash** of `/d1trimfile:<root>\` (a `\` right
  before the closing quote of the generated command line), so its trim leaves
  `\repositories\…` with a leading separator — still relative. The `/` spelling is intact.
- A root directory **containing a space** would split the flags (they travel through
  space-separated flag strings).

Check an archive with `strings -a <lib> | grep -c <root>` (plus a UTF-16LE scan on Windows).

### Post-build assertions
A library YAML can declare post-install checks that abort the build when the
artifact is structurally valid but functionally broken (e.g. OpenAL-soft
compiled with no real Linux audio backend because the matching `-dev`
packages were missing). Implemented in `Library.verify_post_build()`
(`builder/config.py`) and currently invoked from `cmake_builder.py`.

Schema:
```yaml
platforms:
  linux:
    post_build_assertions:
      - kind: require_any_define
        file: config.h                   # relative to the build dir
        defines: [HAVE_ALSA, HAVE_PULSEAUDIO, HAVE_PIPEWIRE, HAVE_JACK]
        message: |
          Remediation message printed when the assertion fails.
```

Single kind for now (`require_any_define`); extend `verify_post_build()` when
a new kind is genuinely needed. Opt-in: libraries without the section behave
as before. The check is CMake-only at the moment — wire it into the other
builders the same way if a non-CMake library ever needs it.

### Vendored Sources (exception to the submodule convention)
All library sources are git submodules, with **one deliberate exception: `repositories/libressl/`
holds the committed contents of an upstream release tarball** (owner-ruled 2026-07-04). Reason:
the `libressl/portable` git repository is not self-contained — its crypto/ssl/tls directories
hold only build files, the real sources are pulled from the OpenBSD tree by `update.sh` at
build time (build-time network access, weak reproducibility). The self-contained form of a
LibreSSL release is the tarball.

Rules for a vendored library:
- The version, source URL, and tarball SHA256 are recorded in the library's YAML header
  (`libraries/libressl.yaml`), along with the upgrade procedure.
- `check_releases.py` does NOT see vendored libraries (it enumerates `.gitmodules`) — release
  freshness must be checked manually (https://www.libressl.org/releases.html).
- Do not add further vendored deps without weighing the submodule alternative first; this is
  an exception, not a precedent.

### Shared-library artifact (`onnxruntime`)
Every artifact in `output/<config>/lib` is a static archive except **`libonnxruntime.so` /
`onnxruntime.dll` / `libonnxruntime.dylib`**, which is a shared library and must be deployed
next to the consuming executable. The reason is upstream's, not ours: a static ONNX Runtime
installs only its own ten archives while its FetchContent dependencies (abseil, onnx,
protobuf-lite, flatbuffers, cpuinfo — and re2, which is never even built) are neither
installed nor linkable, so a consumer link fails on thousands of undefined symbols. Measured
and link-tested; the full account is in `libraries/onnxruntime.yaml`. Practical consequences:
the release zip must be made with `zip -y` so the versioned `.so` symlinks stay symlinks, and
the Windows CRT validation only sees the import lib (an import library carries no CRT
directives, so it reports SKIP — the DLL's own CRT comes from `CMAKE_MSVC_RUNTIME_LIBRARY`,
which the builder passes globally).

⚠️ **Windows ships its own `onnxruntime.dll` and it wins by default.** Windows 11 has an
inbox `C:\Windows\System32\onnxruntime.dll` (the Windows ML runtime, ORT **1.17.x**). Our
import lib records the plain name `onnxruntime.dll`, so an executable with no DLL beside it
resolves to the system one: `OrtGetApiBase()->GetApi(ORT_API_VERSION)` then returns
**nullptr** — the only warning is one line on stderr, *"The requested API version [29] is
not available, only API versions [1, 17] are supported in this build"* — and `Ort::GetApi()`
dereferences it, so the process dies with an access violation (`0xC0000005`) on the first
`Ort::Env`. It reads like a bad build of whatever library the test was on; it is a
deployment problem. `CMakeLists.txt` therefore copies `${LIBS_ROOT}/bin/onnxruntime.dll`
(and `onnxruntime_providers_shared.dll`) next to `DependenciesTest.exe` as a POST_BUILD
step; the same copy is the consumer's job in the engine. Off Windows the equivalent is an
RPATH — the test sets `BUILD_RPATH` to `${LIBS_ROOT}/lib` rather than relying on
`LD_LIBRARY_PATH` / `DYLD_LIBRARY_PATH`.

### Static oneTBB — one module per process

`onetbb` is the second archive-wide *deployment* rule, next to onnxruntime's shared library.
It is built static like everything else, which oneTBB's own CMakeLists warns against at
configure time ("This is highly discouraged and such configuration is not supported"). The
warning is expected and the build is correct — but oneTBB keeps **process-global** state (the
task arena, the worker pool, `global_control`), and a static archive gives one copy of that
state per linked binary instead of one per process.

So: **exactly one module in a process may link this archive** — the executable, or one shared
object, not both. Two modules each with their own copy get two independent thread pools, each
sized for the whole machine (oversubscription), and a `global_control` set in one is invisible
to the other. Nothing in the build can detect this; it is a rule for the consumer.

Two secondary consequences of the static form, both harmless here: the dynamic-dispatch
extras are compiled out (`__TBB_DYNAMIC_LOAD_ENABLED=0`), so `cache_aligned_allocator` falls
back to the platform allocator and NUMA/hybrid-CPU binding (tbbbind) is gone — upstream
disables that target itself for static builds; and the archive basename carries two
decorations no other library here has, `libtbb.a` / `libtbb_debug.a` on Unix and
`tbb12.lib` / `tbb12_debug.lib` on Windows. Full account in `libraries/onetbb.yaml`.

Today its only consumer in the cascade is `manifold` (`MANIFOLD_PAR`).

### Patch System
Some libraries need modifications to build correctly (e.g., forced C++ standard, macOS cross-compilation fixes). Instead of forking, use the patch system.

**Prefer patches over builder changes**: when fixing a library-specific build issue, a small patch on the library's build files (CMakeLists.txt, Makefile, configure, etc.) is almost always cheaper than adding complex workarounds in the builder scripts. If the fix targets one library's build system, patch it. Reserve builder changes for generic cross-cutting concerns.

1. Create `patches/{libname}.patch` (standard git diff format)
2. The `PatchManager` automatically applies it before configure (CMake, Meson, and autotools)
3. A `.patch_applied` marker in the source dir prevents re-applying
4. Submodules stay clean (patches are applied at build time)

**Examples**:
- `patches/manifold.patch`: wraps upstream's unguarded `set(CMAKE_CXX_STANDARD 17)` in `if(NOT CMAKE_CXX_STANDARD)`, so `-DCMAKE_CXX_STANDARD=20` stops being silently ignored. The canonical shape of this fix — three lines, no behaviour change when nothing is passed.
- `patches/libvpx.patch` (three changes):
  1. Replaces `ar` with `libtool -static` on macOS. macOS `ar` creates fat Mach-O archives from cross-arch objects that it cannot update, breaking cross-compilation from ARM to x86_64.
  2. Strips `WholeProgramOptimization` (`/GL`) from the generated Release `.vcxproj` (`gen_msvs_vcxproj.sh`). LTCG objects hide their CRT directives from `dumpbin` (defeating CRT validation) and tie the static lib to the exact producing MSVC toolset — unacceptable for a redistributable archive.
  3. Sets `DebugInformationFormat` in the same generated `.vcxproj`: `OldStyle` (`/Z7`) in Debug, `None` in Release. MSBuild's default `/Zi` made every object record a `vpx*.pdb` the archive never shipped (§ Windows generator: Ninja, the debug information bullet).
- `patches/libpng.patch`: `scripts/cmake/genout.cmake.in` pasted `CMAKE_C_FLAGS` unquoted into a
  generated CMake script, so the MSVC `/d1trimfile:<root>\` flag (§ Build-machine paths) broke
  the Windows build with `Invalid character escape '\U'`. The patch reads the flags through a
  bracket argument and `separate_arguments(... NATIVE_COMMAND ...)` (2026-10-10).
- `patches/libzmq.patch`: the MSVC toolset tag in the archive names (`libzmq-v143-…`) came from
  `CMAKE_VS_PLATFORM_TOOLSET` under the Visual Studio generator only; the patch derives it from
  `MSVC_TOOLSET_VERSION`, which every generator sets, so the Ninja build keeps the names consumers
  link (2026-10-20, § Windows generator: Ninja).
- `patches/hwloc.patch`: a source fix, not a build fix. `hwloc__darwin_build_perflevel_cache_level()` (`hwloc/topology-darwin.c`) restarts at the first CPU after a partial cache group, so a CPU kind whose weight is not a multiple of the cache width (`hw.perflevelN.cpusperl2`) hangs `hwloc_topology_load()` forever. The patch returns once the cpuset is exhausted. Still needed on upstream master; see the header of `libraries/hwloc.yaml` for the 3-core-type Apple silicon story and the master pin.
- `patches/onnxruntime.patch`: makes MLAS's AVX-NE-CONVERT kernel conditional on the **assembler** instead of the compiler. Upstream gates `x86_64/cvtfp16Avx.S` on `CMAKE_CXX_COMPILER_VERSION >= 13.1`, but `vcvtneeph2ps` / `vcvtneoph2ps` are only known to GNU as from binutils 2.40 — gcc-14 on Ubuntu 22.04 (binutils 2.38) fails with `no such instruction`. See `libraries/onnxruntime.yaml` for the fallback and its consequence.

⚠️ **A patch cannot reach outside the library's `source_dir`.** `PatchManager` runs `git apply` with `--directory=<source_dir relative to the submodule root>`, so for a library whose CMake root is a subdirectory (`onnxruntime` → `cmake/`, clipper2 → `CPP/`) the patch paths are relative to *that* subdirectory and a `../` escape is rejected outright (`invalid path`). A fix that must touch sources elsewhere in the submodule has to be expressed from inside the buildable subdirectory — this is why the onnxruntime patch synthesises a fallback translation unit from CMake rather than editing the `#if` in `core/mlas/lib/platform.cpp`.

**Creating a patch**:
```bash
cd repositories/libname
# Make changes
git diff > ../../patches/libname.patch
git checkout .  # Revert changes
```

### MSYS2 Builder (Windows)
For libraries like libvpx that use their own configure/make system (not CMake, not standard autotools), the `msys2` build system runs the configure script via MSYS2 bash targeting MSVC:
- Configure uses `--target=x86_64-win64-vs17` to generate `.vcxproj` files
- `make` invokes `msbuild.exe` internally (requires Windows PATH to be preserved); the builder
  exports `UseMultiToolTask=true` and `EnforceProcessCountAcrossBuilds=true`, so MSBuild compiles
  the sources of each `.vcxproj` in parallel (it reads environment variables as properties)
- `--enable-static-msvcrt` is passed for MT runtime builds
- `--enable-debug-libs` is passed for Debug builds: libvpx's `make` builds BOTH
  msbuild configurations, but `make install` only ships the Release lib
  (`vpxmt.lib`/`vpxmd.lib`) unless `CONFIG_DEBUG_LIBS` is set (`libs.mk`) —
  without it a "Debug" package silently contains a Release-CRT library
- Debug installs then purge the Release-CRT twin that `make install` ships
  unconditionally, so a Debug package only contains `vpxmtd.lib`/`vpxmdd.lib`
  (`_purge_release_libs`)
- libvpx lib naming: `vpx{mt|md}[d].lib` — runtime in the name, `d` appended
  for the Debug configuration
- Post-install flattens `lib/x64/` subdirectories to `lib/` for consistency
- CRT validation runs after install

### Meson Builder
For libraries that use Meson as their build system (e.g., harfbuzz). The builder:
- Runs `meson setup` with `--default-library=static` and `--buildtype=release|debug`
- Options from `meson_options` in YAML are passed as `-Doption=value`
- Uses Meson values directly: features use `enabled`/`disabled`/`auto`, booleans use `true`/`false`
- For macOS cross-compilation (ARM host -> x86_64 target), generates a Meson cross-file with `[host_machine]` and `[built-in options]` sections
- ⚠️ macOS deployment target: the cross file covers only the x86_64-on-arm64 case. A NATIVE macOS
  build passes `-mmacosx-version-min=<--macos-sdk>` through `-Dc_args`/`-Dcpp_args` and
  `-Dc_link_args`/`-Dcpp_link_args`. Until 2026-10-31 a native arm64 build got none, and clang
  stamped harfbuzz with the SDK's own version: minos 27.0 in the published `sdk12.0.v019` arm64
  archives (Release and Debug), corrected the same day. Check with `otool -l <lib>.a | grep minos`.
- Runs `meson compile` and `meson install`
- Post-install validation (CRT on Windows, architecture on macOS) runs after install
- ⚠️ On Windows it runs Meson with `PYTHONUTF8=0`. A localized MSVC (French) prints in the
  console's OEM code page, and Python 3.15+ defaults to UTF-8 mode (PEP 686), which pushes Meson
  onto a strict UTF-8 decode: compiler detection then dies with `UnicodeDecodeError` followed by
  `'NoneType' object has no attribute 'split'` ("This is a Meson bug"). `VSLANG=1033` does not
  help on a French-only Visual Studio install, which lacks the English resources (2026-10-10).

## Open work — `docs/todo/`, one file per idea

> [!IMPORTANT]
> **Project-wide rule (all repositories).** Open work lives in `docs/todo/`, **one file per idea
> to do**; there is no root `TODO.md`. **Done = the file is deleted** — no `[x]`, no "DONE"
> section, no `done/` archive. The knowledge that must survive the work (measurements, traps,
> decisions) goes to the documentation, written **before** the item file is deleted.
> Every item file carries a YAML front-matter: `id` (== file name, kebab-case), `title`,
> `status` (`open` | `in-progress` | `blocked` | `parked`), `priority`
> (`high` | `medium` | `low` | `unranked`), `scope`, `opened` (`YYYY-MM-DD` or `unknown`),
> plus optional `blocked-by` / `tags`. An ambiguous inherited item is **asked about**, never
> guessed.

## Run history — `docs/rundb/`, one file per run

Measurements, validations on another machine, A/B comparisons and test series, one frozen file per
run, hardware described without host names (`docs/rundb/README.md`). A trap or a decision a run
reveals is also written here or in the topic doc, which link back to the run file.

## CLI Usage
```bash
python build.py                              # Build all
python build.py --runtime-lib MT             # Windows MT runtime
python build.py --jobs 4                     # Cap parallel compile jobs per library
python build.py --build-type Debug           # Debug build
python build.py --library zlib               # Single lib + deps
python build.py --library zlib --no-deps     # Single lib only
python build.py --clean                      # ⚠️ GLOBAL: wipes ALL of builds/ and empties EVERY output/ subdir (other configs, extracted cef_binary_*)
python build.py --list                       # List libraries
```

`--jobs N` caps the compile parallelism of every builder (`cmake --build --parallel N`,
`meson compile -j N`, `make -jN`, also the MSYS2 `make`). Without it each build system uses its
own default — Ninja runs nproc + 2 compilers, `make -j` is unbounded. A 15 GB Windows machine
(MSVC with `/bigobj`) could not hold that: Meson's harfbuzz got the whole run killed for low
memory (2026-09-23). The current Windows build machine (28 threads, 80 GB) runs `--jobs 20`.

Before publishing macOS archives, check every library's minimum OS against the archive's sdk
tag (`vtool -show-build` or `otool -l <lib>.a | grep minos`; see the Meson builder's deployment
target note). NASM objects carry no version command, which is normal.

To rebuild **one** configuration from scratch, do not use `--clean` (global, see above): delete
`builds/<suffix>`, empty `output/<suffix>` (keep the directory: links may point to it), then
run `build.py` for that configuration.

## Test Project (CMakeLists.txt)
Builds all dependencies then links a test executable. Requires:
- Windows: `-DRUNTIME_LIB=MD|MT`
- macOS: `-DMACOS_SDK=12.0`

## Claude Commands, Rules and Skills

`.claude/rules/working-here.md` (always loaded) and the `release-archives` skill
(`.claude/skills/release-archives/SKILL.md`: build, verify, publish a release) digest this file for AI sessions;
this file stays authoritative.

### `/build-library <name>`
Builds a library for both macOS architectures (ARM64 + x86_64) in Release mode with `--no-deps`, for each published
deployment target (12.0 and 13.0). Useful for quick validation after modifying a library config or patch; a
`--no-deps` run skips `DependenciesTest`.

### `/check-releases`
Runs `check_releases.py` to compare each submodule's pinned commit against upstream release tags. Read-only: reports which libraries have a newer stable tag, which are on a branch with a tag suggestion, and which have no tags upstream. Does not modify anything.

## Vulkan SDK (separate extraction path — `extract_vulkan_sdk.py`)

Owner decision (2026-10-11): the strict minimum of the LunarG Vulkan SDK ships INSIDE each archive, as
`output/<cfg>/vulkan-sdk/` (identical in Release and Debug), so emeraude-engine needs no installed SDK. It is NOT built
from source: `extract_vulkan_sdk.py` copies it from the SDK installed on each OS (`SDK_VERSION` in the script is the
single place where the version lives — the engine carries none):

| Path | Content |
|---|---|
| `VERSION` | the SDK version (first line, read by the engine's `SetupVulkan.cmake`) and the source path |
| `include/` | `vulkan/*.h`, `vk_video/*.h` only (no `vulkan.hpp`: 27 MB the cascade never includes) |
| `lib/` | the link library: `libvulkan.so` chain (Linux), `vulkan-1.lib` (Windows), `libvulkan.dylib` chain + `libMoltenVK.dylib` (macOS) |
| `layers/` | `VK_LAYER_KHRONOS_validation` + its manifest, `library_path` rewritten to `./<lib>`; **stripped on Linux** (the SDK ships it unstripped: 393 MB → 32 MB) |
| `icd/` | macOS: `MoltenVK_icd.json` → `../lib/libMoltenVK.dylib` |
| `LICENSES/` | LunarG's SDK notice (`LICENSE.txt`: the SDK has no licence of its own) + the licence of every redistributed component, from `vulkan_sdk_licenses/` (Vulkan-Headers, Vulkan-Loader, Vulkan-ValidationLayers, SPIRV-Tools, SPIRV-Headers; MoltenVK on macOS), fetched at the SDK's tag. `--licenses-only` refreshes them in existing outputs without an installed SDK |

The loader is shipped on every OS (owner decision 2026-10-11): the engine opens it by explicit path from
`<binary>/vulkan/` (macOS: `Contents/Frameworks`), while CEF keeps its own copy for its GPU process. Run it after a build and before
packaging (`python3 extract_vulkan_sdk.py`, or `--sdk PATH --output output/<cfg>`); a missing file refuses the whole
extraction. Linux: 38 MiB per configuration (2026-10-11). ⚠️ Re-publishing a tag (v018 upgraded in place): consumers
that already extracted it must delete `dependencies/<cfg>` and the `.zip`, `InstallDependencies.cmake` does not
re-download an existing one.

## CEF (separate build path — `build_cef.py`)

CEF is **deliberately NOT** in the `libraries/*.yaml` registry. The registry
handles small static libs from git submodules (cmake/autotools/meson/msys2),
ordered by a dependency graph and linked together by `DependenciesTest`. CEF is
a full Chromium checkout (~100 GB, hours) driven by `depot_tools` +
`automate-git.py` + GN, producing a *binary distribution* (shared libcef +
`libcef_dll_wrapper` static lib + resources + headers), versioned by a CEF
branch number. Putting a `cef.yaml` in `libraries/` would break the registry
(the loader would order/link it like a static lib). So it lives in its own
standalone script.

**Why build CEF ourselves** — two goals, each requiring a from-source build:
1. **H.264 / proprietary codecs**: official builds ship `proprietary_codecs=false`.
2. **No V8 sandbox**: app_system's zero-copy ArrayBuffer bridge is incompatible
   with the V8 sandbox (external backing stores must live inside the sandbox
   cage). The sandbox is default-ON upstream but still disable-able at build time.
   **Pointer compression is ON** (since CEF 156, owner decision 2026-11-19):
   only the sandbox forbids external backing stores, compression does not — CEF
   compiles `CefV8Value::CreateArrayBuffer(void*, …)` out under `V8_ENABLE_SANDBOX`
   alone, V8's `NewBackingStore` check and the 2^53−1 ArrayBuffer size limit depend
   on the sandbox alone, and no GN assert ties the two. CEF ≤ 150 shipped it OFF on
   the wrong belief that a sandbox-free build needed it. Cage mode: **multi-cage**
   (`v8_enable_pointer_compression_shared_cage=false`, set explicitly — V8 would
   default it to the compression value). ⚠️ Multi-cage does NOT mean a cage per
   isolate: the cage belongs to an `IsolateGroup`, every isolate created without one
   lands in the default group, and neither Chromium nor CEF 156 creates any — so a
   renderer process keeps ONE 4 GB cage of ordinary JS objects for its main thread
   and workers, exactly like the shared cage; ArrayBuffer contents stay outside it.
   Versus the shared cage it costs a non-constant cage base, and it is not the mode
   Chrome ships (V8's own partition_alloc, which multi-cage forbids, is off in every
   Chromium build anyway); a shared-cage
   trial is planned (`docs/todo/cef-v8-shared-cage-trial.md`). ⚠️ Measured 2026-11-30: a
   downstream WebGL render-and-readback loop runs ~11 % slower on linux64 v019 than on CEF 150
   (`docs/rundb/2026-11-30-multi-cef-156-render-loop-regression.md`). V8 is NOT the cause: the
   same CEF 156 tree rebuilt with the shared cage, and again without pointer compression, measured
   the same as v019 (`docs/rundb/2026-11-30-rtx-3070-ti-cef-156-shared-vs-multi-cage.md`,
   `…-pointer-compression-off.md`); the cost is in Chromium 156 itself
   (`docs/todo/cef-156-webgl-render-loop-slower-than-150.md`). Source references in
   `BASE_GN_DEFINES`.
   ⚠️ **macOS is the exception: shared cage** (`PLATFORM_GN_DEFINES["macos"]`, owner
   decision 2026-11-20). Multi-cage without the sandbox cannot run on Apple silicon:
   V8 turns the external code space on only with the shared cage
   (`v8_enable_external_code_space` default in `v8/BUILD.gn`), so in multi-cage the
   code range is carved out of the 4 GB compression cage, which
   `PtrComprCageReservationParams` (`v8/src/init/isolate-group.cc`) reserves
   without `MAP_JIT` — it handles that case for Fuchsia only. The `mprotect` to RWX
   then fails with `EACCES` and V8 aborts: `Check failed: 12 == (*__error()) (12 vs.
   13)` in `OS::SetPermissions` (`platform-posix.cc`), from
   `CodeRange::InitReservation`. Seen in `mksnapshot` (CEF 156 arm64 build,
   2026-11-20); every renderer would die the same way at run time. Linux and Windows
   have no `MAP_JIT` and are unaffected, Chrome ships sandbox + shared cage, so
   nobody upstream runs this combination. With the shared cage the code range is its
   own `MAP_JIT` reservation. `linux64` and `windows64` on `v019` stay multi-cage.
   How it was found: a `DYLD_INSERT_LIBRARIES` interposer logging `mmap` /
   `mprotect` showed the failing range inside a 4 GiB-aligned reservation made with
   flags `0x1042` (no `MAP_JIT` = `0x800`); a minimal C test proved `MAP_JIT` + RWX
   still works on macOS 27.2.

**Staying current**: bump `DEFAULT_CEF_BRANCH` + `DEFAULT_CEF_CHECKOUT` in
`build_cef.py` every 2-3 months to the current Spotify-CDN stable (from a CDN
version `156.0.31+ge603d97+chromium-156.0.8078.100`: branch = `8078`, checkout =
`e603d97` — the exact-commit pin makes the produced `cef_binary_<version>` name
match the CDN artifact instead of the moving branch HEAD), re-run per platform,
publish the archive. The GN args do not change with a version bump — only the
version pins do (pointer compression changed at 156 as a deliberate decision). This works as long
as `v8_enable_sandbox=false` survives upstream (unsupported config → guard the
zero-copy in CI after each bump).

**Linux glibc floor (why CEF has NO glibc tag, unlike the static libs)**: CEF is
built with `use_sysroot=true` (`BASE_GN_DEFINES` in `build_cef.py`), so it links
against Chromium's bundled Debian sysroot — currently **Bullseye → glibc 2.31** —
*regardless of the build host's glibc*. The produced `libcef.so` therefore runs
on any distro with glibc ≥ 2.31, exactly like the official Spotify CDN builds
(which use the same infrastructure). This is the deliberate difference from the
static libs built by `build.py`: those link against the **host** glibc, so their
output folder carries a `-glibc<ver>` tag (see § Build Configuration String),
whereas CEF's folder keeps the plain Spotify token (`linux64`, no glibc tag)
because its floor is fixed by the sysroot, not by the machine.
Caveat: the sysroot pins the floor of `libcef.so` and Chromium's own code only.
`libcef_dll_wrapper` (the static C++ lib you compile and link engine-side) and
your own code still follow the host toolchain — that is the link to watch if the
final app must run on a distro older than the build host.

**Local Chromium source patches (`patches/chromium/`)** — the third way our build
differs from Spotify's, alongside H.264 and the disabled V8 sandbox. These target
the ~100 GB Chromium/ANGLE checkout itself, not a submodule (the flat
`patches/*.patch` files one level up are a different mechanism entirely — see
§ Patch System). `patches/chromium/README.md` holds the file format, the rationale
of each patch and the regeneration procedure: read it before touching one. What
matters when *running* a build:

- Their mere presence **splits the automate-git run in two** (`update` → apply
  patches → `build`), because the update phase's `gclient revert` would otherwise
  wipe them. `build_cef.py` decides this on its own — nothing to pass.
- The build phase therefore already carries `--force-build`. With patches present
  you no longer need to pass it by hand on a freshly-seeded checkout.
- Every patch carries a `# target-commit:` guard compared against the target
  repo's actual `HEAD`. **A mismatch — or a missing header — fails the build**
  instead of silently shipping an unpatched binary. Expect it to fire on every CEF
  version bump: re-verify that the fix is still needed and still correct against
  the new source, regenerate the diff, update the SHA. Never just delete the patch.
- **No platform filter**: every patch is applied on every OS. A platform-specific
  fix must be inert elsewhere by construction — e.g. `mallinfo-overflow` sits under
  `#if defined(__GLIBC__)`, so it compiles away on Windows/macOS.
- **Verify the patch reached the binary, not just the tree.** A rebuild over an
  already-complete `out/` is incremental and can finish in minutes, which looks
  indistinguishable from a no-op. Check that the relevant objects were actually
  recompiled and that `libcef.so` was relinked:
  ```bash
  # <date> = the day the run started, e.g. 2026-08-24
  find out/Release_GN_x64/obj/third_party/angle -name '*.o' -newermt <date> | wc -l
  ls -la out/Release_GN_x64/libcef.so
  ```
  A patched ANGLE rebuild recompiles ~180 objects per configuration; zero means
  the patch never reached the compiler.

```bash
python build_cef.py                     # host platform, Release, x86_64
python build_cef.py --branch 7827       # target another CEF branch (drops the exact-commit pin)
python build_cef.py --arch arm64 --macos-sdk 13.0
python build_cef.py --arch both --macos-sdk 13.0   # macOS only: arm64 THEN x86_64 (two Spotify distributions)
python build_cef.py --build-type Both   # Release + Debug in ONE run (complete Spotify layout)
python build_cef.py --sync-only         # update the checkout to the pinned version, build nothing
python build_cef.py --distrib minimal   # ship-ready, smaller
python build_cef.py --archive           # also zip the dist folder for publishing
python build_cef.py --dry-run           # print plan (env, GN_DEFINES, command), build nothing
python build_cef.py --gn-define KEY=VALUE   # extra GN arg for this run (repeatable), overrides the tables
python build_cef.py --force-build       # compile an already-synced tree (see note below)
python build_cef.py --force-update      # re-run gclient revert + sync + runhooks (half-synced checkout, see below)
python build_cef.py --clean             # remove output/*.cef.* folders (NOT the Chromium checkout)
```

- **`--force-build` (resuming an interrupted run)**: automate-git.py only builds
  when the source hashes changed or the `out/` dir is absent. If a run dies during
  the multi-hour sync (e.g. a transient `chromium.googlesource.com` fetch timeout),
  the *next* run finds the checkout complete-and-unchanged, so it **no-ops the build
  AND the distribution, yet returns success** — build_cef.py then fails with
  "no CEF binary distribution found under …/cef/binary_distrib". That is not a build
  failure: the compile simply never ran. Re-run with `--force-build` to compile the
  already-synced tree (building implies `--force-distrib` upstream). Use `--force-clean`
  only to wipe and re-fetch the whole tree from scratch.
  **Moot while `patches/chromium/` is non-empty**: the split run already passes
  `--force-build` on its build phase, so an unchanged checkout still compiles.
- **`--force-update` (a sync that died part-way)**: automate-git.py runs
  `gclient sync` only when the commit of `src` changes. When the sync dies in the
  middle (HTTP 429 from `chromium.googlesource.com`, a half-cloned dependency
  reported as "You have uncommitted changes"), `src` is already on the new tag and
  **every later run skips the sync**, leaving the dependencies on the previous
  version. CEF 156 bump, 2026-11-19: 45 dependencies (v8, skia, webrtc, vulkan-*, …)
  on 150-era or wrong commits and one missing, while `src` and ANGLE were right;
  CEF's own `v8_build.patch` failing to apply was the only symptom. `build_cef.py`
  now checks every dependency against `DEPS` after the update phase
  (`builder/gclient_deps.py`: `gclient revinfo` vs each `git rev-parse HEAD`) and
  refuses to build, naming them; `--force-update` is the cure (update phase only;
  automate-git moves `src/out` aside and back, so an existing build survives).
  A half-cloned dependency must be moved out of the way first (gclient refuses to
  touch it): move it, do not delete it, and let the sync re-clone it.
  ⚠️ **CIPD packages can keep files of their previous version** after such a sync:
  the new version is installed over the old directory and nothing removes what it
  no longer ships. Same 156 bump: the Go toolchain of Dawn
  (`third_party/dawn/tools/golang/linux-*`) kept 834 Go 1.24-era files, and the build
  died 25 s in, in `//third_party/dawn/src/tint:generate_sources`, on
  `internal/abi/map_swiss.go: ctrlEmpty redeclared` (old and new `internal/abi`
  compiled together); `mold`, the JDK and `typescript` had stale files too. The same
  check after the update phase now reports them (`STALE` lines): each package's file
  list is `chromium/.cipd/pkgs/<n>/<instance>/.cipdpkg/manifest.json` — `<instance>`
  is the `_current` symlink on Linux/macOS, the id written in `_current.txt` on
  Windows — its directory is `description.json`'s `subdir`, and a file under that
  directory that no manifest declares and git does not track is a leftover (`.git`,
  `__pycache__` and `.DS_Store` ignored; 0 such file on a clean Linux 156 checkout,
  31 packages). A package the check cannot read fails it. ⚠️ Until the fix of
  2026-11-19 the check only knew `_current` and skipped every Windows package in
  silence ("no file outside their manifests"): the Windows 156 build then died on
  the same Go `ctrlEmpty redeclared` (231 Go 1.24-era files per arch in
  `dawn/tools/golang/windows-*`, left there by the seed), with seed-era Linux
  binaries (`ninja`, `esbuild`, `siso`, luci-go, `typescript/linux-amd64`) in other
  package directories. On Windows, `third_party/wtl`, `third_party/webview2` and
  `lzma_sdk/bin/*` are both CIPD directories and `chromium/src` sources. Move the reported files out of the
  checkout keeping their paths (the 156 ones are in
  `<download-dir>/stale-cipd-2026-11-19/` on `CEF-LINUX`, `stale-win-2026-11-19/` on
  `CEF-WIN`), then resume the build.
  ⚠️ **An EMPTY dependency directory breaks `gclient revert`** (the first step of
  every update phase, `--force-update` included). `revert` clones a dependency whose
  directory is absent ("is missing, syncing instead"), but runs its git commands
  inside one that exists — and in an empty directory without `.git`, git climbs to
  `chromium/src`: the parallel jobs then fetch `chromium/src` concurrently and die on
  `cannot lock ref 'refs/remotes/origin/main'`, reported against the dependency
  (`… failed in …\third_party\jsoncpp\src`). If a revision had resolved there, `revert`
  would even `reset --hard` + `clean -f -d` `chromium/src` itself. Seen on the
  Windows 156 run (2026-11-19, `CEF-WIN`): `jsoncpp/src`, `jetstream/v3.0`, `tink/src`,
  `openscreen/src/third_party/simple_dns/src` were empty. Cure: for every path of
  `gclient revinfo --ignore-dep-type=cipd` that exists, has no `.git` and is empty,
  `rmdir` it (never a recursive delete), then re-run. Not a transient error:
  re-running alone races again.
- **Linux build target is `cefsimple`, not `cefclient`**: automate-git.py defaults
  to building the `cefclient` sample, but on Linux its sources
  (`cefclient_sources_linux` in `cef_paths2.gypi`) unconditionally `#include
  <gtk/gtk.h>`, while CEF's `BUILD.gn` sets `cef_use_gtk = !use_sysroot`. Because we
  always build with `use_sysroot=true`, the GTK include/link config is never added
  and cefclient fails with `'gtk/gtk.h' file not found`. `build_cef.py` therefore
  passes `--build-target=cefsimple` on Linux (X11-only, no GTK); libcef + the wrapper
  — all the binary distribution actually needs — are still built as dependencies.
  Override with `--build-target` if you truly need cefclient (then you must make GTK3
  resolvable, e.g. `cef_use_gtk=true` + GTK `.pc` files reachable by the sysroot
  pkg-config). Windows/macOS keep automate-git.py's `cefclient` default.
- **Memory-bound machines (the 16 GB Mac mini)**: RAM, not CPU, limits a Chromium
  build there. siso runs one local job per core, and Blink's bindings generator
  (`third_party/blink/renderer/bindings/scripts/generate_bindings.py`, 11 actions)
  opens a `multiprocessing.Pool(cpu_count())` per action whose `spawn`ed workers each
  reload `web_idl_database.pickle` (~225 MiB, nothing shared). 2026-11-20, CEF 156
  arm64: two kernel panics, `watchdog timeout: no checkins from watchdogd` — free
  memory 0, compressor segments exhausted; the second with siso already capped at 6
  local jobs, 5 bindings actions × 13 processes = 14.5 GiB. Nothing in a log: the Mac
  just reboots, the reports are in `/Library/Logs/DiagnosticReports/Retired/panic-full-*`
  (their `processByPid` gives each process's parent and resident size).
  `build_cef.py` now applies `apply_memory_limits()` wherever RAM / 2.5 GiB < cores:
  `SISO_LIMITS=local=<RAM/2.5>` (6 on 16 GB) and `BLINK_BINDINGS_POOL_SIZE=2`, read by
  `patches/chromium/<branch>/blink-bindings-pool-size.patch`. Inert on the Linux (128 GB) and
  Windows (80 GB) machines; a value already in the environment wins; the launch
  summary prints them (`Memory limits :`). The `gclient sync` of a version bump is the
  other memory peak there (up to 51 `git` processes, jetsam kills, no panic):
  `docs/todo/cef-gclient-sync-memory-macos.md`.
- **Cannot cross-compile** Chromium (except macOS x86_64/arm64 on Apple Silicon):
  run on a native machine per target OS.
- **Checkout location**: `--download-dir` > `$CEF_DOWNLOAD_DIR` >
  `<repo>/../cef-chromium` (the ~100 GB Chromium checkout + depot_tools +
  automate-git.py). The default is a **sibling of the repo, outside it**: this
  keeps it invisible to git (no `.gitignore` entry needed) and to IDEs that would
  otherwise try to index the giant tree (CLion), and it is naturally out of reach
  of `build.py --clean` (which only touches paths inside the repo). `build.py`
  still imports `CEF_CHECKOUT_DIRNAME` to preserve any *legacy* in-repo checkout
  under `builds/`. Point `--download-dir` at a bigger disk if needed.
- **Multi-OS checkouts on one external SSD (chosen scheme: one partition per OS)**:
  since Chromium can't be cross-compiled, each OS needs its own ~100 GB checkout.
  To avoid dedicating that space on every machine, the checkouts live on a shared
  external SSD **partitioned in three** — ext4 (Linux), APFS (macOS), NTFS
  (Windows) — one native checkout per partition, with `CEF_DOWNLOAD_DIR` (or
  `--download-dir`) pointed at the current OS's partition on each machine.
  **Do NOT try a single checkout shared by all three OSes**, even though gclient's
  `target_os = ['linux', 'mac', 'win']` can fetch all three OSes' deps (and
  automate-git.py would preserve a hand-edited `.gclient` — it only writes it when
  absent or with `--force-config`). Three things break it:
  1. *Filesystem*: no FS is natively writable by all three OSes AND checkout-safe.
     exFAT has no symlinks/exec bits (hooks and git break on Linux/macOS); NTFS is
     read-only on macOS without paid drivers; Chromium's Windows docs require NTFS
     (git packfiles > 4 GB rule out FAT). ext4/APFS are single-OS.
  2. *Host-specific toolchains overwrite each other*: hooks download host-OS
     binaries into fixed paths (e.g. clang under `src/third_party/llvm-build`,
     ~2 GB) — every OS switch re-downloads and clobbers them.
  3. *`out/` collides*: automate-git.py names the build dir `out/Release_GN_x64`
     on every OS, so object files from different OSes would mix — full rebuild per
     switch at best, poisoned artifacts at worst.
  To save re-downloading when seeding a new partition: `tar` an existing checkout's
  download dir (tar preserves symlinks/modes in transit), untar it on the new
  partition, delete `chromium/src/out/`, then run `build_cef.py` normally — git
  fetches only deltas and `runhooks` swaps in the host-OS binaries. Practical
  notes: budget ~150-200 GB per partition (checkout + build); prefer an NVMe
  USB4/Thunderbolt enclosure (the link step is I/O-heavy).
- **Arriving on a new machine with the seed (Windows/macOS quick-start)**: the
  seed tar lives on the NTFS `CEF-WIN` partition (readable by all three OSes;
  macOS mounts NTFS read-only natively, which suffices to extract).
  1. Extract the tar to the machine's build location — the OS's SSD partition,
     or a faster internal/VM disk if space allows. **Windows: extraction MUST
     preserve symlinks** — use a symlink-capable tar from an elevated Git Bash,
     or enable Windows Developer Mode first; a symlink-blind extraction leaves
     a subtly broken checkout.
  2. Point `--download-dir` (or `$CEF_DOWNLOAD_DIR`) at the extracted
     `cef-chromium/`. While `patches/chromium/` is non-empty you can run
     `build_cef.py` plainly — the split run forces the build phase on its own.
     Only on a patch-free tree do you need `--force-build` by hand, because the
     seeded checkout is already at the pinned git hashes and automate-git.py
     would consider it unchanged and no-op the build (see the `--force-build`
     bullet above). The first run still downloads a few GB of host-OS hook
     artifacts (clang, GCS/CIPD objects) — normal.
  3. Windows prerequisites for CEF (distinct from the static-libs list in
     § Prerequisites): Visual Studio 2022 and the exact Windows 11 SDK the
     branch names, with its Debugging Tools (Chromium 150: 10.0.26100; 156:
     10.0.28000, § Publishing a CEF archive); `build_cef.py` already sets
     `DEPOT_TOOLS_WIN_TOOLCHAIN=0` / `GYP_MSVS_VERSION=2022`. No MSYS2 needed
     for CEF. macOS: full Xcode (not just the Command Line Tools).
     **Windows CRLF gotcha**: the seeded checkout is all-LF (tarred on Linux),
     but Git for Windows defaults to `core.autocrlf=true` (system gitconfig) —
     every repo then shows hundreds of phantom "local changes" and
     `update_depot_tools.bat` aborts on its `git checkout`. Fix without touching
     the user's git config: export the `GIT_CONFIG_*` env override before
     running `build_cef.py` (inherited by every git spawned by gclient/depot_tools):
     ```powershell
     $env:GIT_CONFIG_COUNT='4'
     $env:GIT_CONFIG_KEY_0='core.autocrlf';  $env:GIT_CONFIG_VALUE_0='false'
     $env:GIT_CONFIG_KEY_1='core.filemode';  $env:GIT_CONFIG_VALUE_1='false'
     $env:GIT_CONFIG_KEY_2='safe.directory'; $env:GIT_CONFIG_VALUE_2='*'
     $env:GIT_CONFIG_KEY_3='core.ignorecase'; $env:GIT_CONFIG_VALUE_3='true'
     ```
     The fourth entry: git sets `core.ignorecase=true` when it CREATES a repository
     on NTFS, but every repository of the seeded checkout was cloned on Linux and
     carries none (false). A path renamed only in case between two revisions then
     breaks the checkout: git does not see that `libxnvctrl/BUILD.gn` on disk is the
     tracked `libXNVCtrl/BUILD.gn`, calls it untracked and refuses with "untracked
     working tree files would be overwritten by checkout". Hit on the Windows 156 run
     (2026-11-19): `gclient revert` puts every dependency on its `main` first, ANGLE's
     `main` has `src/third_party/libxnvctrl`, 156's ANGLE (f10470c) `libXNVCtrl`.
     Proven with a dry `read-tree -n -m -u HEAD f10470c…` in ANGLE: exit 128 with
     `ignorecase=false`, 0 with `true`. Not a residue to move away: those files are
     tracked by the current HEAD.
     **macOS too** (APFS is case-insensitive, and the `CEF-MACOS` checkout comes from
     the same Linux seed): the CEF 150 rebuild of 2026-12-02 died in the update
     phase's `gclient sync` on the same ANGLE rename, in the other direction (156's
     ANGLE has `libxnvctrl`, 150's `8d3c5a8` `libXNVCtrl`); same dry `read-tree`
     proof (128 / 0). Run `build_cef.py` there with
     `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.ignorecase GIT_CONFIG_VALUE_0=true`
     in its environment (the macOS checkout needs neither the CRLF nor the ownership
     entries). A sync that died there leaves `src` on the target tag: re-run with
     `--force-update`.
     The third entry answers **"detected dubious ownership"**: NTFS records the
     owner as a SID local to the machine that wrote the files, so on the
     external `CEF-WIN` partition every repository belongs to the PC that seeded
     it and git refuses them all on any other Windows PC (seen 2026-11-19, owner
     shown as "(inconvertible) S-1-5-21-…"). git honours `safe.directory` only
     from protected configuration — system, global or the command scope — and
     `GIT_CONFIG_*` is the command scope, so the override lives for this run only
     and writes nothing. The alternatives (a global `safe.directory`, or
     `takeown`/`icacls` over ~100 GB) are permanent.
     (The companion pitfall — `patches/chromium/*.patch` themselves getting
     CRLF-converted in *this* repo's working tree and refusing to apply — is
     fixed for good by `.gitattributes` (`*.patch -text`); re-checkout the
     patch files if they were checked out before that file existed.)
  4. macOS ships two archs: `--arch both --macos-sdk <ver>` builds arm64 then
     x86_64 from the same checkout (second run auto-forces the build and skips
     the re-sync). Disk note: 2 archs x 2 configs of `out/` can crowd the
     310 GiB partition — if `df` gets tight, archive the first arch then delete
     its `chromium/src/out/*_GN_arm64` dirs before the second run.
- **Output — matches the Spotify CDN exactly**: the produced distribution is
  copied into `output/` keeping its verbatim official name
  `cef_binary_<version>_<token>[_<flavor>]/` (e.g.
  `output/cef_binary_156.0.31+ge603d97+chromium-156.0.8078.100_linux64/`). The platform
  `<token>` is the Spotify one — `linux64`, `linuxarm64`, `windows64`,
  `windowsarm64`, `macosx64`, `macosarm64`. **Why identical to Spotify**: the
  app_system consumer keeps working unchanged — only its CEF **download base URL**
  flips from the Spotify CDN to our GitHub release (a single `-DCEF_DOWNLOAD_BASE_URL=…`
  configure flag in `cmake/InstallCEF.cmake`, + a `CEF_PACKAGE_VERSION` bump); the
  archive name is the same.
  The folder is laid out like an extracted Spotify archive: `Release/` and/or
  `Debug/` subdirs (only the build type(s) built; same-branch runs **merge**, so
  a Debug run keeps an existing Release/ and vice-versa — or pass
  `--build-type Both` to get the two in a single run) plus the shared dirs
  (`include`, `Resources`, `libcef_dll`, `cmake`, `*.txt`). Add `--archive` to
  also produce `output/cef_binary_<version>_<token>.tar.bz2` (the Spotify archive
  format) for upload as a GitHub release asset.

### Publishing a CEF archive (and the CEF 156 rollout)

**CEF does not follow the ext-deps release numbering.** The static-lib zips are
versioned `vNNN` and re-cut together; a CEF archive is just an *annex asset* that
rides along on a deps release tag. The CEF 156 set goes onto **`v019`** (owner
decision 2026-11-19), next to its static-lib zips. History: the patched CEF 150 set
went onto `v014` (2026-08-24/26), replacing the unpatched 150 archives of `v013`
under the same file names.

**What changes in CEF 156 (`156.0.31+ge603d97+chromium-156.0.8078.100`) besides the
version**: V8 pointer compression is ON (multi-cage on Linux and Windows, shared cage on
macOS, § CEF "Why build CEF ourselves"), both pre-existing `patches/chromium/` patches were
re-verified and the ANGLE one regenerated, a third one bounds the Blink bindings pool on
RAM-bound machines (§ CEF, "Memory-bound machines"), and
two platform floors moved upstream:
- **macOS 13.0** (was 12.0 in 150): Chromium sets `mac_deployment_target` and
  `mac_min_system_version` to `"13.0"` in `build/config/mac/mac_sdk.gni`, and CEF's
  `cmake/cef_variables.cmake.in` says `CEF_TARGET_SDK "13.0"`, exactly like the
  Spotify CDN build. Owner decision 2026-11-19: follow it — a downstream application
  using this CEF drops macOS 12. ⚠️ `--macos-sdk` only sets `MACOSX_DEPLOYMENT_TARGET`
  in automate-git's environment; Chromium's compile flags come from the GN value, so
  passing 12.0 would not produce a macOS 12 build, only a misleading command line.
  CEF's branch table gives the build system for 8078: macOS 26.6+ with the 27.0 base
  SDK (Xcode 27.0).
- **ANGLE is inside libcef**: the 156 Linux distribution ships no `libEGL.so` /
  `libGLESv2.so` any more and its `libcef.so` carries the ANGLE code
  (`EGL_ANGLE_platform_*` strings); 150's `cmake/cef_variables.cmake` listed
  `libEGL.so`, `libGLESv2.so`, `libEGL.dll`, `libGLESv2.dll`, 156's lists none, so
  Windows should match (check its distribution; macOS keeps its libraries inside the
  framework, not in that file — check too). A consumer that copies those files
  by name, or a symbol dump that expects them, must drop them; the ANGLE patch now
  reaches the binary through libcef.
- **Windows SDK 10.0.28000** (was 10.0.26100): `build/toolchain/win/setup_toolchain.py`
  hands `SDK_VERSION = '10.0.28000.0'` to `vcvarsall.bat` explicitly, so that exact
  SDK must be installed, with its "Debugging Tools for Windows" feature
  (`build/vs_toolchain.py` copies `dbghelp.dll` from it). VS 2022 is still accepted
  (`MSVS_VERSIONS`), even though Chromium's `docs/windows_build_instructions.md` says
  "requires Visual Studio 2026": that is Google's packaged toolchain, not a check in the
  code. CEF's own branch table (chromiumembedded.github.io/cef/branches_and_building)
  gives for 8078 "VS2022 17.13.4, Win 10.0.28000.2270 SDK" — the toolchain CEF and the
  Spotify CDN build with. The SDK is installed with its standalone installer: the VS 2022
  installer does not offer 10.0.28000.

| Archive | State |
|---|---|
| `linux64` | on `v019` with its `_breakpad_symbols.zip` (Linux main, 2026-11-19; `.tar.bz2` 873195349 bytes, SHA-256 `b032236ea8ef27f7e3f5e7b2e75407a6a949f6366a181437116841572712d365`) |
| `windows64` | on `v019` with its `_breakpad_symbols.zip` (WIN-LONDNOIR, 2026-11-20, VS 2022 17.14 + SDK 10.0.28000.2957, 7 h 16 min for Debug + Release; `.tar.bz2` 371960940 bytes, SHA-256 `a388e4cfa1c6093a6f7aa67ec29c3f25f6ab85082596b76dbfa57a62dfa76a36`; no `libEGL.dll` / `libGLESv2.dll`, ANGLE is inside `libcef.dll` as on Linux) |
| `macosx64` | on `v019` with its `_breakpad_symbols.zip` (Mac mini M6 16 GB, cross-built on arm64, shared V8 cage, `SISO_LIMITS=local=6`; paused 2026-11-20 16:29 part-way through Debug, resumed 18:38, done 2026-11-21 00:52: Debug remainder ~3 h, Release from scratch ~3 h; `.tar.bz2` 369505398 bytes, SHA-256 `bb990467c799e82d75fa8a71d5292d55d9b93d29feea5eda94304f291da9da87`; `minos 13.0`; no `libEGL` / `libGLESv2`) |
| `macosarm64` | on `v019` with its `_breakpad_symbols.zip` (Mac mini M6 16 GB, macOS 27.2.1, 2026-11-20, shared V8 cage, `SISO_LIMITS=local=6`, Debug + Release ~6 h after the cage switch; `.tar.bz2` 320365948 bytes, SHA-256 `b6c94f6bd0792c5f024974343db9d5c6a7f8053ca8957d4751a3664b2698c07a`; `minos 13.0`; no `libEGL` / `libGLESv2`, ANGLE is inside the framework; renderer verified: a downstream application ran on it, owner, 2026-11-21 — the first run of the shared cage outside `mksnapshot`) |

**CEF 150 rebuilt with the 156 options, next to 156 on `v019`** (owner decision 2026-11-30,
in progress): CEF/Chromium 156 made a downstream WebGL render-and-readback loop ~12 % slower
than CEF 150 on linux64, and V8 was ruled out
(`docs/todo/cef-156-webgl-render-loop-slower-than-150.md`), so `150.0.11+gb887805` is rebuilt
on every OS with exactly the 156 GN arguments (pointer compression ON, multi-cage on Linux and
Windows, shared cage on macOS, sandbox OFF) and the 150 patch set `patches/chromium/7871/`.
**CEF 156 stays the CEF of every consumer** (owner, 2026-12-01): this 150 build is only a fallback,
ready before a downstream release in case 156 has to be backed out — it is not a second supported
CEF, and nothing switches to it by default. Command: the per-OS one below plus `--branch 7871 --checkout b887805`; on a
checkout that holds 156, automate-git moves `out/` to `<download-dir>/out_8078`, moves an existing
`<download-dir>/out_7871` back in (incremental rebuild), **deletes `chromium/src/cef` — so
`binary_distrib/` and the 156 Windows PDBs / macOS dSYMs in it: copy them off first**
(`docs/todo/cef-breakpad-symbols-in-release.md`), and the update phase syncs back to 150 (expect the CIPD `STALE` report and `--force-update` cases described
above, in reverse).
⚠️ **Windows: a reused `out/` can fail the first build step on a non-English Windows** (2026-12-01,
`CEF-WIN`, fr-BE): the restored `out_7871` died at the first siso step of `Debug_GN_x64`,
`//build/config/win:set_appcontainer_acls`, on a `UnicodeDecodeError` (byte `0x90`) in
`testing/scripts/common.py`. The script runs `icacls <out dir>` with `universal_newlines` and compares
its output with English strings (`CORRECT_ACL_VARIANTS`), so on a French Windows it never sees the ACL
as correct and always re-grants; the grant of the earlier 150 build had left the localized ACE
`AUTORITÉ DE PACKAGE D'APPLICATION\TOUS LES PACKAGES D'APPLICATION RESTREINTS`, whose `É` is printed in
the console code page (cp850) and decodes neither as UTF-8 nor as cp1252. `PYTHONUTF8=1` makes it worse
(more localized names fail). On top of that the `out/` folders belonged to the account of the PC that
seeded the partition: without elevation `icacls /grant` and `/remove` are refused. A fresh `out/`
(created by the current user, no ACE yet) builds — the 156 build on the same partition did. Cure
chosen: move the old `out/` aside (`<download-dir>/stale-win-2026-12-01/chromium/src/out`, nothing
deleted) and build from scratch (~8 h for Debug + Release).
⚠️ **macOS: Chromium 150 needs the macOS 26.5 SDK; Xcode 27's SDK cannot build it** (2026-12-02,
Xcode 27.2): two incompatibilities, both fixed upstream only after the M150 branch point. (1) From
SDK 27 on, `<math.h>` includes `<float.h>` under clang modules, and 150's
`buildtools/third_party/libc++/BUILD.gn` does not let `_DarwinFoundation1` import `_Builtin_float`:
the first module build fails (`module '_Builtin_float' is needed but has not been provided`;
Chromium `99cfba998c72a` fixes it, 156 has it). (2) Past that, 150's bundled `ld64.lld` (LLVM
`20b6ec66`) cannot read the SDK 27 `.tbd` files, which list a new `arm64e.x1` architecture:
`could not load TAPI file … libSystem.tbd: malformed file … unknown architecture`, then
`undefined symbol: memcpy` on the first Rust host tool. (2) needs another LLVM, not a source patch,
so the build points GN at the 26.5 SDK the Command Line Tools still ship, Chromium 150's official
one (`mac_sdk_official_version`, owner decision 2026-12-02):
`--gn-define mac_sdk_path=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk`. Xcode 27.2 still
provides the tools (actool, metal). Only the Info.plist's `DTSDKName` / `DTSDKBuild` keep Xcode's
27.2 (`find_sdk.py` reads them from `xcrun`); the `LC_BUILD_VERSION` sdk field comes from
`-isysroot`, so 26.5. The v014 150 macOS build used Xcode 26.6 and met neither. Full macOS
command (Chromium 150's floor is macOS 12.0, `mac_deployment_target` in its `mac_sdk.gni`):
`GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.ignorecase GIT_CONFIG_VALUE_0=true GCLIENT_JOBS=4
python build_cef.py --branch 7871 --checkout b887805 --arch arm64 --macos-sdk 12.0 --build-type Both
--archive --download-dir <CEF-MACOS>/cef-chromium --gn-define mac_sdk_path=<the 26.5 SDK>`
(`GCLIENT_JOBS=4`: `docs/todo/cef-gclient-sync-memory-macos.md`).
⚠️ **Same file names as the 150 archives of `v013` (unpatched) and `v014` (patched), different
content** (owner decision: same name, on `v019`): a consumer that cached a `v014` archive under
that name keeps it silently. Purge the cached `cef_binary_150.0.11+gb887805+chromium-150.0.7871.115_*`
archive and its extracted tree before consuming the `v019` one, and check the `libcef`
BuildID (`file -L …/Release/libcef.so`) against the table below.
Each archive goes up with its `…_breakpad_symbols.zip` (still a manual step,
`docs/todo/cef-breakpad-symbols-in-release.md`); 150 still ships `libEGL` / `libGLESv2` beside
libcef, so they are dumped too.
Measured before publishing (linux64, 2026-12-01): the 156 options cost nothing on 150 — 99.35 s vs
97.91 s for the v014 build (within the spread), against 112.87 s on CEF 156
(`docs/rundb/2026-12-01-rtx-3070-ti-cef-150-rebuilt-156-options.md`).

| CEF 150 archive on `v019` | State |
|---|---|
| `linux64` | on `v019` with its `_breakpad_symbols.zip` (built and published 2026-12-01; URL download re-hashed identical): 811 256 508 bytes, SHA-256 `d5511ef1a98ccbb86f2bad60233c57152d42cf7227ee225dc947779e318df4ed`; Release `libcef.so` BuildID `929d63aa5717569bc41d02789cf514f87bb445cb` (`v014`: `28749ab5…`), Debug `2f3d9902e0a0575b8d4e376abe0599d086d7126c`; Chromium `25f5b661`, ANGLE `8d3c5a8`, 3 patches applied; `_breakpad_symbols.zip` 35 344 123 bytes, SHA-256 `a5dc1ca7e615383b359f121b8f42e9106f3bd4b96258466d57da165b4266e583` (libcef, libEGL, libGLESv2, libvk_swiftshader) |
| `windows64` | on `v019` with its `_breakpad_symbols.zip` (built and published 2026-12-01; URL download re-hashed identical; Windows build machine, full build in a fresh `out/` after the ACL trap above, 9 h 19 for Debug + Release, multi-cage, args.gn read: `v8_enable_pointer_compression=true`, `v8_enable_pointer_compression_shared_cage=false`, `v8_enable_sandbox=false`; Chromium `25f5b661`, ANGLE `8d3c5a8`, CEF `b8878052`, 3 patches applied): 347 036 343 bytes, SHA-256 `639033334abf61b9ead7bb222acf4c8bffb9c85dbe230dbfdce17f8b590a9b41`; `_breakpad_symbols.zip` 63 808 802 bytes, SHA-256 `cd1955c9dd99d73ba332b71207f815d452f391de311b7d5429bcc99f4ac07581`, 9 modules each dumped from its binary with the PDB beside it, every id and `INFO CODE_ID` re-read from the shipped binary's CodeView record (identical); libcef.dll id `207505242FC165A14C4C44205044422E1`, code id `6A4D3F4D11B65000`, 611 396 FUNC, 525 718 STACK CFI INIT; `libEGL` / `libGLESv2` present; `d3dcompiler_47.dll` / `dxil.dll` (Microsoft redistributables, no PDB in `release_symbols`) not dumped. `*_release_symbols.zip` (693 474 530 bytes, `597F045F…`) and `*_debug_symbols.zip` (780 848 299 bytes, `60266F73…`) copied off the checkout on the build machine |
| `macosx64` | to build — postponed (owner, 2026-12-02: the Intel build comes later). Started 2026-12-02 with the macosarm64 settings (`--arch x86_64`, same `--gn-define mac_sdk_path=…`) and stopped ~40 min into Debug: `out/Debug_GN_x64` is kept, so the next run resumes incrementally. The 156 dSYMs are already off the checkout (`CEF-MACOS/cef156-symbols/`); the 150 arm64 ones stay in `binary_distrib` (same branch, nothing wipes them) |
| `macosarm64` | on `v019` with its `_breakpad_symbols.zip` (built and published 2026-12-02; URL download re-hashed identical; Mac mini M6 16 GB, Xcode 27.2 tools against the CLT's macOS 26.5 SDK — see the macOS SDK trap above —, shared V8 cage, `SISO_LIMITS=local=6`, from scratch: Debug ~2 h 50, Release ~2 h 20; Chromium `25f5b661`, ANGLE `8d3c5a8`, CEF `b8878052`, the 3 patches of `7871/` applied; args.gn read: `v8_enable_pointer_compression=true`, `v8_enable_pointer_compression_shared_cage=true`, `v8_enable_sandbox=false`, `mac_sdk_path` = the 26.5 SDK): `.tar.bz2` 292 163 840 bytes, SHA-256 `9db81527e15d683428d0e235a36d60cf864cbb68120ed1d3d397975bf8e2b945`; framework and the four dylibs `minos 12.0`, `sdk 26.5`; `libEGL` / `libGLESv2` present (150 keeps ANGLE beside the framework); Release framework UUID `4C4C44E2-5555-3144-A11B-D414AF0788F0` (= its dSYM), Debug `4C4C4431-5555-3144-A156-BC6BC0A2563B`. `_breakpad_symbols.zip` 63 659 020 bytes, SHA-256 `68d67e447807c6b4b1109389cbe56a483d290a27e07d74740cd40682675b3694` (framework, libcef_sandbox, libEGL, libGLESv2, libvk_swiftshader, each binary/dSYM pair checked by UUID; framework 670 751 FUNC, 662 681 STACK CFI INIT = 98.8 %, like the v014 set). The 156 `out/` dirs were deleted first (owner, 2026-12-02) and the 156 `*_release_symbols.zip` moved to `CEF-MACOS/cef156-symbols/` |

Per-OS command (same pins everywhere — `DEFAULT_CEF_BRANCH=8078`,
`DEFAULT_CEF_CHECKOUT=e603d97`; `mallinfo-overflow` is inert outside glibc):

```bash
# Linux (sysroot: glibc floor fixed by Chromium, see above)
python build_cef.py --build-type Both --archive --download-dir <CEF-LINUX>/cef-chromium
# Windows (VS 2022 + Windows SDK 10.0.28000 with the Debugging Tools)
python build_cef.py --build-type Both --archive --download-dir <CEF-WIN>/cef-chromium
# macOS (full Xcode) — one arch per run, arm64 first
python build_cef.py --arch arm64 --macos-sdk 13.0 --build-type Both --archive --download-dir <CEF-MACOS>/cef-chromium
python build_cef.py --arch x86_64 --macos-sdk 13.0 --build-type Both --archive --download-dir <CEF-MACOS>/cef-chromium
```

A sync that stops part-way (an HTTP 429 is common on a branch change: hundreds of
dependencies are fetched at once) is reported by the dependency check after the
update phase; re-run with `--force-update` (§ CEF, the `--force-update` bullet).

**macOS re-build lessons (2026-08-25/26 patched-150 run)** — a *patch* rebuild is
cheap on Linux (~180 ANGLE objects) but was ~full on macOS, twice over:
- **An Xcode update between the two runs invalidates almost the whole graph.** The
  macOS build uses the *system* SDK (unlike Linux's hermetic clang + sysroot), so
  Xcode 26 → 26.6 forced all 46.9k objects per config to recompile even though only
  2 source files changed. Budget a from-scratch build after any Xcode bump.
- **An Xcode update also purges the Metal Toolchain** (seed-blocker #7 in
  [[cef-seed-toolchain-gotcha]]): re-run `xcodebuild -downloadComponent MetalToolchain`
  *before* launching, or ninja dies on ANGLE's Metal shaders hours in. Verify with
  `echo 'kernel void k(){}' | xcrun metal -x metal -c - -o /tmp/t.air`.
- **Deleting `out/*_GN_<arch>` to free disk costs a full rebuild of that arch later.**
  With the x64 archive published, the partition had room for all four `out/` dirs
  (~86 GiB free after both) — keep them if another patch is plausible. On a branch
  change automate-git moves the previous `out/` to `<download-dir>/out_<old-branch>`
  (`out_7871` for 150): it stays on the partition until someone deletes it.
- **Run one arch at a time, not `--arch both`, when you need one archive early**:
  `--arch both` does arm64 first, so the Intel archive would have waited a full
  arm64 build. Two sequential single-arch runs give the same result, first archive
  sooner. Each run's update phase re-applies the patches (cheap, guards re-checked).
- **Launch detached and keep the Mac awake**: two runs were killed mid-compile by
  session-level signals, and a sleep cycle stalled a third. Use
  `nohup python build_cef.py … & disown` plus `caffeinate -ims -w <pid>`. Kills are
  recoverable — ninja resumes incrementally — but each costs hours of wall clock.

Then upload the produced `.tar.bz2` alongside the existing assets:

```bash
gh release upload v019 "output/cef_binary_<version>_<token>.tar.bz2"
```

**A consumer flips only once all four are uploaded.** A downstream application with a
single CEF download base URL for every platform would 404 the missing platforms of a
partial set — a hard configure failure. With a new version string (156 after 150),
the stale-archive trap of the 150 re-publication does not apply: the consumer's
cached `cef_binary_150.…` archive has a different name. Re-publishing an archive
under an EXISTING name (a patch rebuild, a GN-arg change without a version bump)
brings that trap back: the consumer only tests whether the file exists, so its
cached archive and extracted tree must be deleted by hand.

## Common Issues

1. **CRT mismatch**: Library built with wrong runtime. Check YAML `runtime_MT`/`runtime_MD` options.
2. **Missing Windows system libs**: Add to CMakeLists.txt (e.g., `usp10`, `dwrite`, `rpcrt4` for harfbuzz).
3. **Static linking defines**: Add compile definitions like `LZMA_API_STATIC`, `ZMQ_STATIC`, `AL_LIBTYPE_STATIC`.
4. **Library name mismatch**: Windows .lib names differ from Unix (e.g., `libpng16_static.lib` vs `png16`).
5. **C++ ABI mismatch**: Library forces old C++ standard but headers use newer features (e.g., `std::string_view`). Use `CMAKE_CXX_STANDARD` in YAML + patch if library overrides it.
6. **macOS cross-compilation**: When building x86_64 from ARM host, ensure `CMAKE_SYSTEM_PROCESSOR` is set (handled by `macos.py`). For autotools libraries, macOS `ar` creates broken fat archives from cross-arch objects — use `libtool -static` instead (fix via patch system). Libraries with custom cross-compile handling can define `cross_compile_targets` in YAML to use `--target` instead of `--build`/`--host`.
