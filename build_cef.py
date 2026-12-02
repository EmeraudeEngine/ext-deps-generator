#!/usr/bin/env python3
"""
Standalone CEF (Chromium Embedded Framework) build script.

CEF is deliberately NOT integrated into build.py / the libraries/*.yaml registry:
the other dependencies are small static libs built from git submodules via
cmake/autotools/meson, ordered by a dependency graph and linked together by the
DependenciesTest. CEF is a completely different beast — a full Chromium checkout
(~100 GB, several hours) driven by depot_tools + automate-git.py + GN, producing
a *binary distribution* (a shared libcef + a libcef_dll_wrapper static lib +
resources + headers), not a static lib. It has its own versioning (a CEF branch
number tied to a Chromium milestone). Shoehorning it into the registry would
pollute the dependency graph and the link test. So it lives here, on its own.

Why we build CEF ourselves (both reasons require a from-source build):

  1. H.264 / proprietary codecs — the official/Spotify builds ship with
     proprietary_codecs=false, ffmpeg_branding="Chromium". Enabling H.264 needs
     proprietary_codecs=true + ffmpeg_branding=Chrome, hence a source build.

  2. No V8 sandbox — app_system's zero-copy ArrayBuffer bridge (ASArrayBuffer /
     ASArrayBufferView, external C++ memory exposed to V8) is fundamentally
     incompatible with the V8 sandbox: when the sandbox is on, every ArrayBuffer
     backing store MUST live inside the sandbox's address space, so an external
     pointer crashes at ArrayBuffer::NewBackingStore. The sandbox is default-ON
     upstream but still disable-able at build time — which is why we can stay
     current AND keep zero-copy, as long as the flag survives upstream.

     Pointer compression stays ON (since CEF 156): only the sandbox forbids
     external backing stores, compression does not. The ordinary JS objects of
     a renderer process live in a 4 GB cage (multi-cage mode, owner decision
     2026-11-19); ArrayBuffer contents are not in the cage. See the comment on
     the V8 entries of BASE_GN_DEFINES below for the source references.

Staying current: bump DEFAULT_CEF_BRANCH + DEFAULT_CEF_CHECKOUT (below) every
2-3 months to the current Spotify-CDN stable, re-run this script per platform,
publish the archive. The GN_DEFINES do not change across versions — only the
version pins do.

    Find the current stable branch:
      https://bitbucket.org/chromiumembedded/cef/wiki/BranchesAndBuilding.md
      https://cef-builds.spotifycdn.com/index.html   (branch = milestone)

Usage:
    python build_cef.py                                  # host platform, Release, x86_64
    python build_cef.py --branch 6478                    # target a specific CEF branch
    python build_cef.py --arch arm64 --macos-sdk 13.0    # macOS arm64
    python build_cef.py --arch both --macos-sdk 13.0     # macOS: arm64 THEN x86_64 (two distributions)
    python build_cef.py --build-type Debug               # debug distribution
    python build_cef.py --build-type Both                # Release + Debug in one run
    python build_cef.py --sync-only                      # update the checkout, build nothing
    python build_cef.py --distrib minimal                # smaller, ship-ready distribution
    python build_cef.py --download-dir /data/chromium    # where the ~100 GB checkout lives
    python build_cef.py --dry-run                         # print the plan, build nothing
    python build_cef.py --clean                           # remove the CEF output archives

CANNOT cross-compile Chromium: run this on the target OS (the one exception is
macOS x86_64/arm64 on an Apple-Silicon host). depot_tools is bootstrapped into
the download dir automatically if absent.

Download dir (the ~100 GB Chromium checkout + depot_tools + automate-git.py):
    --download-dir  >  $CEF_DOWNLOAD_DIR  >  <repo>/../cef-chromium
The default is a SIBLING of the repo (outside it), so it stays invisible to git and
to IDEs that would otherwise index the giant tree (CLion), and a `build.py --clean`
never reaches it.
"""

import argparse
import os
import platform as _platform
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from builder.chromium_patches import apply_all as apply_chromium_patches
from builder.chromium_patches import discover_patches as discover_chromium_patches
from builder.chromium_patches import MissingBranchPatchesError
from builder.gclient_deps import verify_gclient_deps
from builder.config import BuildConfig


# ---------------------------------------------------------------------------
# Pinned CEF version — the ONLY knobs to bump when staying current.
# ---------------------------------------------------------------------------
# Bump BOTH to the current Spotify-CDN stable on each refresh cycle (see the
# URLs in the module docstring). From a CDN version string such as
# `156.0.31+ge603d97+chromium-156.0.8078.100`:
#   branch   = 3rd component of the Chromium version -> 8078
#   checkout = the CEF commit after '+g'             -> e603d97
# Override per-run with --branch / --checkout.
#   8078 @ e603d97 == CEF 156.0.31 / Chromium 156.0.8078.100 (CDN stable, 2026-11)
#   7871 @ b887805 == CEF 150.0.11 / Chromium 150.0.7871.115 (previous anchor, 2026-07)
#   7827           == CEF 149 / Chromium 149 (previous anchor)
#   6478           == CEF 126 / Chromium 126 (mid-2024 anchor, kept for reference)
DEFAULT_CEF_BRANCH = "8078"
# Exact CEF commit within DEFAULT_CEF_BRANCH: pins the produced version string
# to the Spotify CDN artifact (the branch HEAD may have moved past it, which
# would yield a different cef_binary_<version> name). Only applied while
# --branch is left at its default; `--checkout head` unpins.
DEFAULT_CEF_CHECKOUT = "e603d97"

# automate-git.py is fetched from the CEF repo (kept out of the checkout so a
# --force-clean of the Chromium tree never deletes our tooling).
AUTOMATE_GIT_URL = (
    "https://bitbucket.org/chromiumembedded/cef/raw/master/tools/automate/automate-git.py"
)
DEPOT_TOOLS_URL = "https://chromium.googlesource.com/chromium/tools/depot_tools.git"

# Default location for the ~100 GB Chromium checkout + depot_tools + automate-git.py:
# a sibling of the repo root (<repo>/../<CEF_CHECKOUT_DIRNAME>/). Living OUTSIDE the
# repo keeps it invisible to git (no .gitignore entry needed) and to IDEs that would
# otherwise try to index the giant tree (CLion), and puts it out of reach of
# `build.py --clean` (which only touches paths inside the repo) without special-casing.
# build.py still imports this name to preserve any legacy in-repo checkout under
# builds/. Overridable via --download-dir / $CEF_DOWNLOAD_DIR.
CEF_CHECKOUT_DIRNAME = "cef-chromium"


# ---------------------------------------------------------------------------
# GN build arguments — the heart of this script. Same across every platform and
# every CEF version. These two goals (H.264 + no V8 sandbox) are the entire
# reason we build CEF ourselves; see the module docstring for the rationale.
# ---------------------------------------------------------------------------
# Values are written verbatim into the GN_DEFINES env var as `key=value`,
# space-separated. Booleans are the strings "true"/"false"; string-enum values
# (ffmpeg_branding) are bare per CEF's GN_DEFINES convention (no surrounding
# quotes — gn/automate handle them).
BASE_GN_DEFINES: dict[str, str] = {
    # --- Official, optimized build ---
    "is_official_build": "true",
    "use_thin_lto": "false",     # custom-build friendly + faster (skips the slow, RAM-hungry LTO link)
    "is_cfi": "false",           # MUST accompany use_thin_lto=false: is_official_build enables CFI
                                 # by default on Linux x64/arm64, and compiler.gni asserts
                                 # `!is_cfi || use_thin_lto` (CFI requires ThinLTO). No-op on
                                 # Windows/macOS where CFI is already off.
    "chrome_pgo_phase": "0",     # no profile-guided optimization data for a custom build

    # --- Symbols: match the official/Spotify builds ---
    # Without it, is_official_build keeps full debug info (symbol_level=2):
    # multi-GB libcef.so, slow links — and gdb still struggled to symbolize it.
    # Level 1 = function-level symbols: small binary, fast link, backtraces
    # with function names. NOTE: GN_DEFINES apply to BOTH configs
    # (cef/tools/gn_args.py merges them before the per-config split), so the
    # Debug distribution also gets level 1 — identical to the official CDN
    # builds (DCHECKs + function names, not full debug info). Bump to 2 here
    # (one-off) if a full-symbol Debug build is ever needed.
    "symbol_level": "1",

    # --- Goal 1: H.264 / AAC proprietary codecs ---
    "proprietary_codecs": "true",
    "ffmpeg_branding": "Chrome",

    # --- Goal 2: disable the V8 sandbox (mandatory for zero-copy ArrayBuffers) ---
    # Only the sandbox forbids an ArrayBuffer over external memory, and only
    # the sandbox is turned off:
    #   - CefV8Value::CreateArrayBuffer(void*, ...) is compiled out under
    #     V8_ENABLE_SANDBOX alone (cef/libcef/renderer/v8_impl.cc);
    #   - v8::ArrayBuffer::NewBackingStore(void* data, ...) checks that `data`
    #     lies in the sandbox under V8_ENABLE_SANDBOX alone (v8/src/api/api.cc);
    #   - the ArrayBuffer size limit depends on the sandbox only: 2^53-1 bytes
    #     without it, compressed pointers or not (v8/include/v8-array-buffer.h);
    #   - no GN assert in V8 or Chromium ties the sandbox to compression.
    #
    # Pointer compression is ON (owner decision 2026-11-19, CEF 156): tagged
    # fields take 4 bytes instead of 8, so the V8 heap shrinks substantially
    # (CEF <= 150 shipped it OFF, on the wrong belief that a sandbox-free build
    # required it). The cost is a 4 GB cage holding the ordinary JS objects;
    # ArrayBuffer contents are NOT in it.
    #
    # Multi-cage (shared_cage=false, owner decision 2026-11-19). It does NOT
    # mean one cage per isolate: the cage belongs to an IsolateGroup, and every
    # isolate created without a group lands in the default one
    # (v8/include/v8-isolate.h, class IsolateGroup; Isolate::New in
    # v8/src/api/api.cc). Neither Chromium nor CEF 156 creates a group, so a
    # renderer process still holds ONE 4 GB cage shared by its main thread and
    # workers -- the same limit as the shared cage. What differs from the shared
    # cage: the cage base is not a process-wide constant, and it is not the mode
    # Chrome ships. (V8's partition_alloc, which multi-cage forbids, is off in
    # any Chromium build anyway: v8/BUILD.gn asserts it.) Set explicitly:
    # V8 would otherwise default the shared cage to the value of
    # v8_enable_pointer_compression.
    # Trying the shared cage is planned: docs/todo/cef-v8-shared-cage-trial.md.
    "v8_enable_sandbox": "false",
    "v8_enable_pointer_compression": "true",
    "v8_enable_pointer_compression_shared_cage": "false",
}

# Platform-specific additions merged on top of BASE_GN_DEFINES.
PLATFORM_GN_DEFINES: dict[str, dict[str, str]] = {
    "linux": {
        # Build against the bundled sysroot for a portable glibc floor
        # (mirrors the "build on the oldest target" discipline used elsewhere).
        "use_sysroot": "true",
    },
    "windows": {},
    "macos": {
        # Shared cage on macOS (owner decision 2026-11-20): multi-cage without
        # the sandbox cannot run on Apple silicon. V8 enables the external code
        # space only with the shared cage (v8/BUILD.gn, the
        # v8_enable_external_code_space default), so in multi-cage the code range
        # is carved out of the 4 GB pointer-compression cage, which
        # PtrComprCageReservationParams reserves without MAP_JIT
        # (v8/src/init/isolate-group.cc handles that case for Fuchsia only). The
        # mprotect to RWX then fails with EACCES and V8 dies in
        # OS::SetPermissions -- mksnapshot during the build, and every renderer
        # at run time. With the shared cage the code range is its own MAP_JIT
        # reservation, the path Chrome ships. Same 4 GB cage per renderer and
        # same zero-copy behaviour (docs/todo/cef-v8-shared-cage-trial.md);
        # linux64 and windows64 stay multi-cage.
        "v8_enable_pointer_compression_shared_cage": "true",
    },
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build CEF from source with H.264 enabled and the V8 sandbox disabled.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--branch",
        default=DEFAULT_CEF_BRANCH,
        metavar="N",
        help=f"CEF branch number (default: {DEFAULT_CEF_BRANCH}). Bump to stay current.",
    )
    parser.add_argument(
        "--checkout",
        metavar="COMMIT",
        default=None,
        help=(
            "Exact CEF commit/tag to build (passed to automate-git.py --checkout). "
            f"Defaults to the pinned {DEFAULT_CEF_CHECKOUT} while --branch is left "
            "at its default, otherwise to the branch head. Pass 'head' to force "
            "the branch head explicitly."
        ),
    )
    parser.add_argument(
        "--arch",
        choices=["x86_64", "arm64", "both"],
        default="x86_64",
        help=(
            "Target architecture (default: x86_64). 'both' builds arm64 then "
            "x86_64 in sequence from the same checkout — macOS only (the sole "
            "supported Chromium cross-compile), yielding the two Spotify "
            "distributions (macosarm64 + macosx64)."
        ),
    )
    parser.add_argument(
        "--build-type",
        choices=["Release", "Debug", "Both"],
        default="Release",
        help=(
            "Build type (default: Release). 'Both' compiles Release AND Debug in a "
            "single automate-git.py run, yielding one distribution folder that "
            "already contains both subdirs (the complete Spotify layout)."
        ),
    )
    parser.add_argument(
        "--distrib",
        choices=["standard", "minimal", "client"],
        default="standard",
        help=(
            "Distribution flavor (default: standard). 'minimal' strips debug "
            "symbols/tools (ship-ready, much smaller); 'client' also builds the "
            "cefclient/cefsimple samples (useful to validate a build)."
        ),
    )
    parser.add_argument(
        "--macos-sdk",
        metavar="VERSION",
        help=(
            "macOS deployment target (required on macOS, e.g. 13.0). Only sets "
            "MACOSX_DEPLOYMENT_TARGET for automate-git: Chromium's compile flags come from "
            "its own mac_deployment_target GN value (13.0 since Chromium 156), so pass "
            "that value."
        ),
    )
    parser.add_argument(
        "--gn-define",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help=(
            "Extra GN argument for this run, repeatable; overrides BASE_GN_DEFINES / "
            "PLATFORM_GN_DEFINES on the same key. For per-machine or per-run values that "
            "do not belong in the tables (e.g. mac_sdk_path for CEF 150 on macOS, see "
            "AGENTS.md § CEF), and for one-variable-per-build trials. No whitespace: "
            "GN_DEFINES is space-separated."
        ),
    )
    parser.add_argument(
        "--download-dir",
        metavar="PATH",
        help=(
            "Where the Chromium checkout + depot_tools live (~100 GB). "
            "Defaults to $CEF_DOWNLOAD_DIR, then <repo>/../cef-chromium "
            "(a sibling of the repo: outside git, unseen by IDEs, untouched by `build.py --clean`)."
        ),
    )
    parser.add_argument(
        "--force-clean",
        action="store_true",
        help="Pass --force-clean to automate-git.py (wipe & re-fetch the Chromium tree).",
    )
    parser.add_argument(
        "--force-update",
        action="store_true",
        help=(
            "Pass --force-update to automate-git.py (update phase only): gclient revert, "
            "gclient sync and runhooks even though the Chromium commit did not change. "
            "The recovery after a sync that died part-way, which the dependency check "
            "reports; src/out is kept (automate-git moves it aside and back)."
        ),
    )
    parser.add_argument(
        "--force-build",
        action="store_true",
        help=(
            "Pass --force-build to automate-git.py. Needed to build when the checkout "
            "already exists and is unchanged: automate-git.py otherwise no-ops the build "
            "AND the distribution (returning success with no binary_distrib) unless the "
            "source hashes changed. Use this to compile/re-compile an already-synced tree; "
            "building implies --force-distrib upstream."
        ),
    )
    parser.add_argument(
        "--build-target",
        metavar="NAME",
        default=None,
        help=(
            "Ninja target passed to automate-git.py's --build-target. Defaults to "
            "'cefsimple' on Linux (cefclient needs GTK, unavailable in the sysroot "
            "we build against) and to automate-git.py's own default ('cefclient') "
            "elsewhere. Either way libcef + the wrapper are built, which is all the "
            "binary distribution needs."
        ),
    )
    parser.add_argument(
        "--sync-only",
        action="store_true",
        help=(
            "Update the CEF/Chromium checkout to the pinned version and exit "
            "(passes --no-build --no-distrib to automate-git.py). Useful to "
            "refresh the tree or regenerate the seed tar without compiling."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the resolved plan (env, command, paths) and exit without building.",
    )
    parser.add_argument(
        "--archive",
        action="store_true",
        help="Also zip the distribution folder for publishing (output/<folder>-<cefversion>.zip).",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove this repo's CEF distribution folders (output/*.cef.*) and exit. Does NOT touch the Chromium checkout.",
    )
    return parser.parse_args()


def resolve_download_dir(arg: str | None, root_dir: Path) -> Path:
    """--download-dir > $CEF_DOWNLOAD_DIR > <repo>/../cef-chromium.

    The default lives *beside* the repo (a sibling directory), not inside it. An
    earlier iteration kept it under <repo>/builds/ (git-ignored), but IDEs such as
    CLion still try to index the ~100 GB Chromium tree when it sits inside the
    project. Placing it outside the repo keeps it invisible to git and to the IDE,
    and puts it out of reach of `build.py --clean` (which only ever touches paths
    inside the repo) with no special-casing. Use `--download-dir` / $CEF_DOWNLOAD_DIR
    to place it elsewhere (e.g. a bigger disk).
    """
    if arg:
        return Path(arg).expanduser().resolve()
    env = os.environ.get("CEF_DOWNLOAD_DIR")
    if env:
        return Path(env).expanduser().resolve()
    return (root_dir.parent / CEF_CHECKOUT_DIRNAME).resolve()


# Map (platform, arch) to the Spotify CDN platform token — the exact tokens the
# official CEF binary distributions use. Naming our output like Spotify's means
# the app_system consumer keeps working unchanged: only the download base URL
# changes (Spotify CDN -> our GitHub release), the cef_binary_<ver>_<token> name
# stays identical.
SPOTIFY_PLATFORM_TOKEN = {
    ("linux", "x86_64"): "linux64",
    ("linux", "arm64"): "linuxarm64",
    ("windows", "x86_64"): "windows64",
    ("windows", "arm64"): "windowsarm64",
    ("macos", "x86_64"): "macosx64",
    ("macos", "arm64"): "macosarm64",
}


def spotify_platform_token(config: BuildConfig) -> str:
    return SPOTIFY_PLATFORM_TOKEN[(config.platform_name, config.arch)]


def cef_output_root(root_dir: Path) -> Path:
    """Parent dir under which the Spotify-named distribution folders/archives land."""
    return root_dir / "output"


def clean_output(root_dir: Path) -> int:
    """Remove every CEF distribution (output/cef_binary_*, folders and archives).

    The Chromium checkout under the download dir is left untouched.
    """
    out_root = cef_output_root(root_dir)
    targets = sorted(out_root.glob("cef_binary_*")) if out_root.exists() else []
    print(f"\n{'=' * 60}\nCleaning CEF output\n{'=' * 60}\n")
    if targets:
        for t in targets:
            print(f"Removing: {t}")
            if t.is_dir():
                shutil.rmtree(t)
            else:
                t.unlink()
        print("  Done")
    else:
        print(f"Nothing to remove under {out_root} (no cef_binary_* entries).")
    print("\nNote: the Chromium checkout under the download dir is left untouched.")
    return 0


def check_download_dir(arg: str | None, download_dir: Path) -> list[str]:
    """Refuse to bootstrap a checkout at a dead explicit path.

    When --download-dir/$CEF_DOWNLOAD_DIR points somewhere that does not exist
    AND whose parent does not exist either, the most likely cause is an
    unmounted removable disk (the mount point only exists while mounted).
    Blindly mkdir-ing would silently start a fresh ~100 GB checkout on the
    wrong disk, so explicit locations require an existing parent. The default
    sibling-of-repo location keeps its bootstrap behavior.
    """
    explicit = bool(arg or os.environ.get("CEF_DOWNLOAD_DIR"))
    if not explicit or download_dir.exists() or download_dir.parent.exists():
        return []
    return [
        f"Download dir '{download_dir}' does not exist, nor does its parent. "
        "If the checkout lives on a removable disk, mount it first (e.g. "
        "`udisksctl mount -b /dev/disk/by-label/CEF-LINUX`); otherwise create "
        "the parent directory. Refusing to start a fresh checkout at a dead path."
    ]


def confirm_bootstrap(download_dir: Path, dry_run: bool) -> bool:
    """Warn — and prompt on a TTY — before starting a brand-new checkout.

    Forgetting CEF_DOWNLOAD_DIR (checkout on an unmounted/unexported external
    disk) silently falls back to the default path and kicks off a fresh
    ~100 GB Chromium download. An existing checkout passes straight through;
    automation (no TTY) proceeds too, with the warning in the log.
    """
    if (download_dir / "automate-git.py").exists() or (download_dir / "chromium").exists():
        return True
    print(f"\nWARNING: no existing checkout under {download_dir}")
    print("A FRESH Chromium checkout (~100 GB download, hours of sync) will be bootstrapped there.")
    print("If your checkout lives elsewhere (external disk?), set CEF_DOWNLOAD_DIR or --download-dir.")
    if dry_run or not sys.stdin.isatty():
        return True
    return input("Continue? [y/N] ").strip().lower() in ("y", "yes")


def check_cross_compile(config: BuildConfig) -> list[str]:
    """Chromium can't be cross-compiled, except macOS x86_64/arm64 on Apple Silicon."""
    errors: list[str] = []
    host_machine = _platform.machine().lower()
    host_arch = "arm64" if host_machine in ("arm64", "aarch64") else "x86_64"

    if config.arch != host_arch:
        if config.platform_name == "macos":
            # arm64 host can target x86_64 (and vice-versa) on macOS only.
            pass
        else:
            errors.append(
                f"Cannot cross-compile Chromium: host is {host_arch}, target is "
                f"{config.arch}. Run this script on a native {config.arch} "
                f"{config.platform_name} machine."
            )
    return errors


def parse_gn_overrides(values: list[str]) -> tuple[dict[str, str], list[str]]:
    """Parse --gn-define KEY=VALUE entries into a dict, with one error per bad entry."""
    overrides: dict[str, str] = {}
    errors: list[str] = []
    for value in values:
        key, sep, val = value.partition("=")
        if not sep or not key or not val:
            errors.append(f"--gn-define expects KEY=VALUE, got {value!r}.")
        elif any(c.isspace() for c in value):
            errors.append(
                f"--gn-define {value!r} contains whitespace: GN_DEFINES is space-separated, "
                "so it would be split into several arguments."
            )
        else:
            overrides[key] = val
    return overrides, errors


def build_gn_defines(platform_name: str, overrides: dict[str, str] | None = None) -> str:
    """Merge base + platform GN args, then the --gn-define overrides, into the
    space-separated GN_DEFINES string."""
    merged = dict(BASE_GN_DEFINES)
    merged.update(PLATFORM_GN_DEFINES.get(platform_name, {}))
    merged.update(overrides or {})
    return " ".join(f"{k}={v}" for k, v in merged.items())


def build_environment(config: BuildConfig, gn_defines: str) -> dict[str, str]:
    """Environment for automate-git.py, including depot_tools on PATH."""
    env = dict(os.environ)
    env["CEF_USE_GN"] = "1"
    env["GN_DEFINES"] = gn_defines

    if config.platform_name == "windows":
        # Use the locally installed Visual Studio, not Google's internal toolchain.
        env["DEPOT_TOOLS_WIN_TOOLCHAIN"] = "0"
        env.setdefault("GYP_MSVS_VERSION", "2022")
        # Only GN-gen the configs we build. Without this, CEF's gclient_hook
        # also generates the x86 configs, whose `gn gen` fails unless the SDK's
        # x86 "Debugging Tools for Windows" (dbghelp.dll) are installed.
        cpu = "arm64" if config.arch == "arm64" else "x64"
        env.setdefault("GN_OUT_CONFIGS", f"Debug_GN_{cpu},Release_GN_{cpu}")
    elif config.platform_name == "macos":
        if config.macos_sdk:
            env["MACOSX_DEPLOYMENT_TARGET"] = config.macos_sdk
        # CEF's gn_args.py generates GN configs only for the HOST cpu by default
        # (machine == 'arm64' on Apple Silicon), so cross-compiling the other
        # arch needs CEF_ENABLE_{AMD64,ARM64}=1 to make it a "supported_cpu" —
        # otherwise gclient_hook never writes out/Debug_GN_x64/args.gn and
        # automate-git.py dies reading it. GN_OUT_CONFIGS then restricts gn gen
        # to just the target configs (skips a wasteful gen of the host arch).
        cpu = "arm64" if config.arch == "arm64" else "x64"
        env.setdefault("GN_OUT_CONFIGS", f"Debug_GN_{cpu},Release_GN_{cpu}")
        env.setdefault("CEF_ENABLE_ARM64" if cpu == "arm64" else "CEF_ENABLE_AMD64", "1")

    apply_memory_limits(env)
    return env


# RAM a Chromium build needs per local job. siso defaults to one job per core,
# which a 12-core 16 GB Mac cannot hold: two "watchdog timeout" kernel panics on
# 2026-11-20 (AGENTS.md, section CEF, "Memory-bound machines").
GIB_PER_LOCAL_JOB = 2.5
# Workers per Blink bindings action once RAM-bound (patches/chromium/
# blink-bindings-pool-size.patch): each one is ~225 MiB, and siso runs several
# of these actions at once.
BLINK_BINDINGS_POOL_SIZE = 2


def host_memory_gib() -> float:
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30


def apply_memory_limits(env: dict[str, str]) -> None:
    """Cap siso's local jobs and the Blink bindings pool where RAM, not CPU, is the limit.

    Inert on a machine with GIB_PER_LOCAL_JOB of RAM per core or more (the Linux
    and Windows build machines). A value already in the environment wins.
    """
    if _platform.system() == "Windows":
        return  # os.sysconf does not exist there; the Windows box has 80 GB anyway
    cores = os.cpu_count() or 1
    jobs = max(2, int(host_memory_gib() // GIB_PER_LOCAL_JOB))
    if jobs >= cores:
        return
    env.setdefault("SISO_LIMITS", f"local={jobs}")
    env.setdefault("BLINK_BINDINGS_POOL_SIZE", str(BLINK_BINDINGS_POOL_SIZE))


def ensure_depot_tools(download_dir: Path, env: dict[str, str], dry_run: bool) -> Path:
    """Clone depot_tools into the download dir if absent; prepend it to PATH."""
    depot_tools = download_dir / "depot_tools"
    if not depot_tools.exists():
        print(f"depot_tools not found — cloning into {depot_tools} ...")
        if not dry_run:
            download_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["git", "clone", DEPOT_TOOLS_URL, str(depot_tools)], check=True
            )
    else:
        print(f"depot_tools present: {depot_tools}")

    # Prepend to PATH (both the caller's PATH copy and the child env).
    env["PATH"] = f"{depot_tools}{os.pathsep}{env.get('PATH', '')}"
    return depot_tools


def ensure_automate_git(download_dir: Path, dry_run: bool) -> Path:
    """Fetch automate-git.py into the download dir (kept out of the Chromium tree)."""
    automate = download_dir / "automate-git.py"
    if not automate.exists():
        print(f"Fetching automate-git.py -> {automate} ...")
        if not dry_run:
            download_dir.mkdir(parents=True, exist_ok=True)
            # depot_tools ships no downloader we can rely on cross-platform here;
            # urllib keeps this dependency-free.
            import urllib.request

            urllib.request.urlretrieve(AUTOMATE_GIT_URL, automate)
    else:
        print(f"automate-git.py present: {automate}")
    return automate


def automate_git_command(
    automate: Path,
    config: BuildConfig,
    args: argparse.Namespace,
    download_dir: Path,
    subsequent: bool = False,
    phase: str | None = None,
) -> list[str]:
    """Assemble the automate-git.py invocation.

    `subsequent` marks the 2nd+ run over the same checkout in one invocation
    (--arch both): the sync already happened, so the update phase is skipped
    and the build forced (unchanged hashes would otherwise no-op it).

    `phase` splits automate-git's normally-single run in two, which is what lets
    local source patches be applied between them (see builder/chromium_patches.py):
      'update' -- sync the checkout, build nothing.
      'build'  -- build the checkout as-is, without re-running the update phase
                  (whose `gclient revert` would wipe the patches).
    None keeps the historical single-run behaviour.
    """
    cmd = [
        sys.executable,
        str(automate),
        f"--download-dir={download_dir}",
        f"--branch={args.branch}",
    ]

    # Exact CEF commit pin — keeps the produced cef_binary_<version> name
    # identical to the Spotify CDN artifact. The default pin belongs to the
    # default branch, so it is dropped when --branch is overridden without a
    # matching --checkout (the Chromium version follows the CEF commit via
    # CHROMIUM_BUILD_COMPATIBILITY.txt either way).
    checkout = args.checkout
    if checkout is None and args.branch == DEFAULT_CEF_BRANCH:
        checkout = DEFAULT_CEF_CHECKOUT
    if checkout and checkout.lower() != "head":
        cmd.append(f"--checkout={checkout}")

    # Build type: automate-git.py builds BOTH Release and Debug by default;
    # restrict unless 'Both' was requested (then neither flag is passed).
    if args.build_type == "Release":
        cmd.append("--no-debug-build")
    elif args.build_type == "Debug":
        cmd.append("--no-release-build")

    # Architecture flag.
    cmd.append("--arm64-build" if config.arch == "arm64" else "--x64-build")

    # Distribution flavor.
    if args.distrib == "minimal":
        cmd.append("--minimal-distrib")
    elif args.distrib == "client":
        cmd.append("--client-distrib")
    # 'standard' -> automate produces the standard distribution by default.

    # Build target. automate-git.py defaults to 'cefclient', but on Linux that
    # sample #includes <gtk/gtk.h> unconditionally (cef_paths2.gypi bundles the
    # *_gtk.cc files into cefclient_sources_linux) while CEF sets
    # `cef_use_gtk = !use_sysroot` — so with our mandatory use_sysroot=true the
    # GTK include/link config is never added and cefclient fails to compile.
    # 'cefsimple' (X11-only, no GTK) still pulls in libcef + the wrapper, which
    # is all the binary distribution needs. Let the caller override either way.
    target = args.build_target
    if target is None and config.platform_name == "linux":
        target = "cefsimple"
    if target is not None:
        cmd.append(f"--build-target={target}")

    # --force-clean belongs to the update phase alone: handing it to a
    # build-only run would wipe out/ (and the freshly applied patches) right
    # before compiling.
    if args.force_clean and phase != "build":
        cmd.append("--force-clean")

    # --force-update likewise: it re-runs gclient revert + sync, which in a
    # build-only run would wipe the patches applied after the update phase.
    if args.force_update and phase != "build" and not subsequent:
        cmd.append("--force-update")

    if args.force_build or subsequent or phase == "build":
        cmd.append("--force-build")

    if subsequent or phase == "build":
        # The update phase already ran -- either the previous arch's run, or
        # this run's own 'update' phase. Skip git fetch / gclient revert+sync /
        # hooks outright. For a patched build this is mandatory rather than an
        # optimization: `gclient revert` would drop the patches applied between
        # the two phases.
        cmd.append("--no-update")

    if args.sync_only or phase == "update":
        # Update the checkout only: no compile, no distribution.
        cmd += ["--no-build", "--no-distrib"]

    return cmd


def run_automate(
    automate: Path,
    config: BuildConfig,
    args: argparse.Namespace,
    env: dict[str, str],
    download_dir: Path,
    subsequent: bool,
    phase: str | None,
) -> bool:
    """Print, then run, one automate-git.py invocation. False on failure."""
    cmd = automate_git_command(
        automate, config, args, download_dir, subsequent=subsequent, phase=phase
    )
    print("Command     :", " ".join(cmd))

    if args.dry_run:
        return True

    step = {
        "update": "sync only, patches applied next",
        "build": "build only, patched checkout -- this takes hours",
    }.get(phase, "sync only" if args.sync_only else "this takes hours")
    print(f"\n{'=' * 60}\nRunning automate-git.py for {config.arch} ({step})\n{'=' * 60}\n")

    if subprocess.run(cmd, env=env).returncode != 0:
        print("\nError: automate-git.py failed.", file=sys.stderr)
        return False

    return True


def locate_distribution(download_dir: Path) -> Path | None:
    """Find the freshly produced CEF binary distribution folder.

    automate-git.py drops it under
    <download-dir>/chromium/src/cef/binary_distrib/cef_binary_<version>_<platform>[_minimal|_client].
    """
    distrib_root = download_dir / "chromium" / "src" / "cef" / "binary_distrib"
    if not distrib_root.exists():
        return None
    candidates = sorted(
        (p for p in distrib_root.iterdir() if p.is_dir() and p.name.startswith("cef_binary_")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def install_distribution(distrib: Path, output_root: Path, dry_run: bool) -> Path:
    """Copy the produced cef_binary_* distribution into output/, keeping its
    EXACT Spotify CDN name (cef_binary_<version>_<platform>[_<flavor>]).

    Because the name is identical to Spotify's, the app_system consumer keeps
    working unchanged — only its download base URL flips to our GitHub release.

    Merge semantics: building Release then Debug of the SAME branch yields the
    same folder name, so the second run adds its build subdir (Release/Debug)
    and refreshes the shared dirs (include, Resources, libcef_dll, cmake, *.txt)
    WITHOUT wiping the build subdir it didn't rebuild — only dirs present in the
    new distrib are replaced. A different version or flavor is a different folder
    (Spotify logic). Build both from the same branch for a Spotify-complete
    distribution (Release + Debug in one folder).
    """
    target = output_root / distrib.name
    print(f"\nInstalling distribution:\n  from: {distrib}\n  into: {target}")
    if dry_run:
        return target

    target.mkdir(parents=True, exist_ok=True)
    for entry in distrib.iterdir():
        dest = target / entry.name
        if entry.is_dir():
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(entry, dest)
        else:
            shutil.copy2(entry, dest)
    return target


def archive_dist(target: Path, dry_run: bool) -> Path:
    """Re-pack the distribution as <name>.tar.bz2 — the Spotify archive format.

    Extracts to a single top-level cef_binary_<version>_<platform>/ directory,
    exactly like the official CEF archives.
    """
    archive_path = target.parent / f"{target.name}.tar.bz2"
    print(f"\nArchiving:\n  from: {target}\n  into: {archive_path}")
    if dry_run:
        return archive_path
    if archive_path.exists():
        archive_path.unlink()
    with tarfile.open(archive_path, "w:bz2") as tar:
        tar.add(target, arcname=target.name)
    return archive_path


def main() -> int:
    args = parse_args()
    root_dir = Path(__file__).parent.resolve()

    if args.clean:
        return clean_output(root_dir)

    # 'both' = arm64 then x86_64 from the same checkout (two automate-git runs,
    # two Spotify distributions). Native arch first on Apple Silicon.
    archs = ["arm64", "x86_64"] if args.arch == "both" else [args.arch]

    # BuildConfig only knows Release/Debug and a single arch (the static-lib
    # grammar); stand-ins pass validation — the real build-type/arch selection
    # happens in automate_git_command(), which reads args directly.
    configs = [
        BuildConfig(
            arch=arch,
            build_type="Release" if args.build_type == "Both" else args.build_type,
            macos_sdk=args.macos_sdk,
            root_dir=root_dir,
        )
        for arch in archs
    ]

    download_dir = resolve_download_dir(args.download_dir, root_dir)

    errors: list[str] = []
    for cfg in configs:
        errors += cfg.validate()
        errors += check_cross_compile(cfg)
    errors += check_download_dir(args.download_dir, download_dir)
    if args.arch == "both" and configs[0].platform_name != "macos":
        errors.append(
            "--arch both is only supported on macOS (Apple Silicon), the sole "
            "platform where Chromium can cross-compile the second arch."
        )
    if args.sync_only and (args.force_build or args.archive):
        errors.append("--sync-only builds nothing: it cannot be combined with --force-build or --archive.")
    if args.sync_only and args.arch == "both":
        errors.append("--sync-only syncs the shared checkout once: use it with a single --arch.")
    gn_overrides, gn_override_errors = parse_gn_overrides(args.gn_define)
    errors.extend(gn_override_errors)
    if errors:
        # Both configs can yield the same error: dedupe, preserving order.
        for e in dict.fromkeys(errors):
            print(f"Error: {e}", file=sys.stderr)
        return 1

    gn_defines = build_gn_defines(configs[0].platform_name, gn_overrides)
    env = build_environment(configs[0], gn_defines)

    # Local source patches (Chromium, ANGLE, ...). Their mere presence forces
    # the two-phase automate-git run: they can only be applied between the
    # update and the build. See builder/chromium_patches.py.
    try:
        chromium_patches = discover_chromium_patches(root_dir, args.branch)
    except MissingBranchPatchesError as error:
        print(f"\nError: {error}", file=sys.stderr)
        return 1
    split_run = bool(chromium_patches) and not args.sync_only

    build_type_display = (
        "Release + Debug" if args.build_type == "Both" else args.build_type
    )
    arch_display = " + ".join(archs)
    print(f"\n{'=' * 60}")
    print(f"Building CEF {args.branch} for {configs[0].platform_name}.{arch_display} ({build_type_display})")
    print(f"{'=' * 60}\n")
    print(f"  CEF branch    : {args.branch}")
    print(f"  Platform      : {configs[0].platform_name} ({arch_display})")
    print(f"  Build type    : {build_type_display}")
    print(f"  Distribution  : {args.distrib}")
    print(f"  Download dir  : {download_dir}")
    if "SISO_LIMITS" in env or "BLINK_BINDINGS_POOL_SIZE" in env:
        print(
            f"  Memory limits : SISO_LIMITS={env.get('SISO_LIMITS', '-')} "
            f"BLINK_BINDINGS_POOL_SIZE={env.get('BLINK_BINDINGS_POOL_SIZE', '-')} "
            f"({host_memory_gib():.0f} GiB RAM, {os.cpu_count()} cores)"
        )
    if chromium_patches:
        print(f"  Local patches : {len(chromium_patches)} (patches/chromium/{args.branch}/)")
        for patch in chromium_patches:
            print(f"                  - {patch.name} -> {patch.target_dir}")
    for cfg in configs:
        print(f"  Output        : {cef_output_root(root_dir)}/cef_binary_<version>_{spotify_platform_token(cfg)}/  (Spotify layout)")
    if gn_overrides:
        print(f"  GN overrides  : {' '.join(f'{k}={v}' for k, v in gn_overrides.items())}  (--gn-define)")
    print(f"\n  GN_DEFINES:\n    {gn_defines}\n")

    if not confirm_bootstrap(download_dir, args.dry_run):
        print("Aborted — nothing downloaded.")
        return 1

    depot_tools = ensure_depot_tools(download_dir, env, args.dry_run)
    automate = ensure_automate_git(download_dir, args.dry_run)
    print("depot_tools :", depot_tools)

    results: list[tuple[Path, Path | None]] = []
    for i, cfg in enumerate(configs):
        subsequent = i > 0
        # A subsequent arch builds from the checkout the first config already
        # synced AND patched, so it only ever needs the build phase -- which is
        # exactly what `subsequent` already produces on its own.
        phases: list[str | None] = (
            ["update", "build"] if (split_run and not subsequent) else [None]
        )

        for phase in phases:
            if not run_automate(automate, cfg, args, env, download_dir, subsequent, phase):
                return 1

            # Patch between the two phases: the update phase's `gclient revert`
            # wipes local modifications, so anything applied before it is gone.
            if phase == "update" or args.sync_only:
                # Dependencies first: automate-git re-syncs only when the src commit
                # changes, so a sync that died part-way goes unnoticed on every later
                # run -- and a dependency left on an old commit would otherwise show
                # up below as a misleading patch-guard mismatch.
                if not verify_gclient_deps(download_dir, env, dry_run=args.dry_run):
                    print(
                        "\nError: the Chromium checkout is not fully synced — refusing to build.",
                        file=sys.stderr,
                    )
                    return 1

                if not apply_chromium_patches(root_dir, download_dir, args.branch, dry_run=args.dry_run):
                    print(
                        "\nError: a local Chromium patch did not apply — refusing to build.\n"
                        "  Building an unpatched tree would silently ship the very bugs those\n"
                        "  patches exist to fix. Resolve the mismatch reported above, then\n"
                        "  re-run.",
                        file=sys.stderr,
                    )
                    return 1

        if args.dry_run:
            continue

        if args.sync_only:
            print(f"\n{'=' * 60}")
            print("Checkout synced — nothing built (--sync-only).")
            print(f"  Checkout : {download_dir}")
            print(f"{'=' * 60}\n")
            return 0

        distrib = locate_distribution(download_dir)
        if distrib is None:
            print(
                "\nError: no CEF binary distribution found under "
                f"{download_dir / 'chromium' / 'src' / 'cef' / 'binary_distrib'}.",
                file=sys.stderr,
            )
            return 1

        # CEF version = the distribution folder name with the 'cef_binary_' prefix and
        # the trailing platform tokens stripped (e.g. cef_binary_126.2.7+g...+chromium-126.0...._linux64).
        dist_dir = install_distribution(distrib, cef_output_root(root_dir), args.dry_run)
        archive_path = archive_dist(dist_dir, args.dry_run) if args.archive else None
        results.append((dist_dir, archive_path))

    if args.dry_run:
        print("\nDry run — nothing built.")
        return 0

    print(f"\n{'=' * 60}")
    print("CEF build completed successfully!")
    for dist_dir, archive_path in results:
        print(f"  Dist folder : {dist_dir}  (Spotify-named: Release/Debug + shared dirs)")
        if archive_path:
            print(f"  Archive     : {archive_path}")
    print(f"{'=' * 60}\n")
    print(
        "The folder/archive name matches the Spotify CDN exactly "
        "(cef_binary_<version>_<platform>), so the app_system consumer only needs "
        "its CEF download base URL pointed at our GitHub release. For local dev, "
        "symlink the consumer's CEF path at the dist folder. Add --archive to "
        "produce the .tar.bz2 for publishing."
    )
    return 0


if __name__ == "__main__":
    # A build is followed through its log file: without this, Python block-buffers a
    # redirected stdout and our own lines (the dependency check, the patch report) only
    # reach the file when the multi-hour run ends.
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(main())
