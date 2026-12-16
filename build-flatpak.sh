#!/usr/bin/env bash
# build-flatpak.sh - builds and installs the niiXbox Launcher Flatpak (org.niixa.Larp)
# on Arch / niixaOS. Downloads and installs everything it needs on the way:
# flatpak and flatpak-builder (pacman), Flathub, the GNOME 51 SDK and runtime,
# the 32-bit and GPU driver extensions.
#
#   ./build-flatpak.sh [larp-vX-linux-FULL.zip] [larp source zip or folder] [options]
#
#   larp release zip   the larp Linux package (bin/larp.exe, linux/run.sh). Always
#                      needed. Without a path: the newest one next to this script
#                      or in ~/Downloads.
#   larp source        a larp source tree, e.g. the larp-amd fork: the zip GitHub's
#                      "Download ZIP" gives, or a checkout's folder. larp.exe and its
#                      replacement shaders are compiled from it (Rust, cargo-xwin,
#                      dxc; installed on the way) and take the place of those of the
#                      release zip; the release zip's other files (FSR and DLSS
#                      files, linux/ scripts) are used as they are. Without a path:
#                      a source zip next to this script.
#   --no-source     don't use a source zip found next to this script
#   --fresh         first uninstall the app and delete what it and earlier builds
#                   left: its prefix, caches, downloaded Proton, settings, LARP_*
#                   Flatpak overrides, and this folder's build leftovers (VODKA's
#                   too). Your saves and their backups are kept.
#   --remove-tools  after a successful build, remove the tools a source build
#                   needs: the pacman packages this script installed for it,
#                   rustup's toolchains, cargo's and cargo-xwin's downloads and
#                   .larp-build/, and put Arch's rust back in place of rustup
#   --remove-tools-only   only do what --remove-tools does, build nothing
#   --yes           don't ask before --fresh and --remove-tools delete (pacman
#                   still asks before it removes packages)
#   --file-only     only write niixbox-launcher.flatpak; don't install the app here
#   --no-bundle     don't write niixbox-launcher.flatpak (it is written by default,
#                   next to this script: a single file to keep or install elsewhere)
#   --no-blur       don't add the window to Blur my Shell's glass list
#
# Afterwards: start "niiXbox Launcher" from the start menu, or
#   flatpak run org.niixa.Larp

set -euo pipefail

APP_ID=org.niixa.Larp
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
MANIFEST="$HERE/$APP_ID.yml"
GNOME_VER=51
FDO_VER=26.08
WIN_TARGET=x86_64-pc-windows-msvc
BUILD_ROOT="$HERE/.larp-build"          # an unpacked source zip and what cargo built of it
BUILD_PACKAGES=(cargo-xwin directx-shader-compiler clang lld llvm)   # what a source build needs beside rustup

say() { printf '\n\033[1;38;2;255;10;108m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
die() { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }

INPUTS=()
USE_SOURCE=1
FRESH=0
REMOVE_TOOLS=0
ONLY_REMOVE_TOOLS=0
ASSUME_YES=0
BUNDLE=1
BLUR=1
INSTALL=1
for arg in "$@"; do
  case "$arg" in
    --bundle) BUNDLE=1 ;;
    --no-bundle) BUNDLE=0 ;;
    --file-only) INSTALL=0; BUNDLE=1; BLUR=0 ;;
    --no-blur) BLUR=0 ;;
    --no-source) USE_SOURCE=0 ;;
    --fresh) FRESH=1 ;;
    --remove-tools) REMOVE_TOOLS=1 ;;
    --remove-tools-only) REMOVE_TOOLS=1; ONLY_REMOVE_TOOLS=1 ;;
    --yes) ASSUME_YES=1 ;;
    -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
    -*) die "unknown option: $arg" ;;
    *) INPUTS+=("$arg") ;;
  esac
done

[[ $EUID -ne 0 ]] || die "run this as your own user, not root (it asks for sudo when needed)."
[[ -n "${HOME:-}" && "$HOME" == /* ]] || die "HOME is not set."
[[ -f "$MANIFEST" ]] || die "$MANIFEST is missing; run the script from the launcher's folder."
for item in "${INPUTS[@]}"; do
  [[ -e "$item" ]] || die "not found: $item"
done

# Asks before something is deleted (not with --yes)
confirm() {
  local answer=""
  [[ $ASSUME_YES -eq 0 ]] || return 0
  { printf '%s [y/N] ' "$1" > /dev/tty; } 2>/dev/null \
    || die "there is no terminal to ask on; pass --yes to go on without asking."
  read -r answer < /dev/tty || answer=""
  [[ "$answer" == [yY] || "$answer" == [yY][eE][sS] ]]
}

# Installs pacman packages; what is still missing afterwards is the caller's to check
pacman_install() {
  command -v pacman >/dev/null 2>&1 \
    || die "missing: $* (this script installs with pacman; on another distribution install them yourself, then run it again)."
  say "Installing $* (sudo pacman)"
  sudo pacman -S --needed --noconfirm "$@" || true
}

# When pacman installed a package the last time ("2026-12-15T05:01:22+0100"), from its log
last_installed() {
  grep -F "] [ALPM] installed $1 (" /var/log/pacman.log 2>/dev/null | tail -n1 | sed -n 's/^\[\([^]]*\)\].*/\1/p' || true
}

# -- the tools of a source build, off again: what pacman installed for it, rustup's
#    toolchains, cargo's and cargo-xwin's downloads, the build's own folder
remove_build_tools() {
  local p when since path
  local -a remove=() paths=()
  say "Removing the build tools"
  for path in "$BUILD_ROOT" "$HOME/.rustup" "$HOME/.cache/cargo-xwin" "$HOME/.cargo/registry" "$HOME/.cargo/git" "$HOME/.cargo/bin/cargo-xwin"; do
    if [[ -e "$path" || -L "$path" ]]; then
      paths+=("$path")
    fi
  done
  if command -v pacman >/dev/null 2>&1; then
    # The build's packages came after rustup: one that was installed before it was yours already
    since="$(last_installed rustup)"
    for p in "${BUILD_PACKAGES[@]}"; do
      pacman -Qq "$p" >/dev/null 2>&1 || continue
      when="$(last_installed "$p")"
      if [[ -n "$since" && -n "$when" && "$when" < "$since" ]]; then
        printf '    keeping %s: installed %s, before the build tools\n' "$p" "$when"
      elif [[ -z "$since" || -z "$when" ]] && [[ "$p" != cargo-xwin && "$p" != directx-shader-compiler ]]; then
        printf '    keeping %s: pacman'"'"'s log does not say when it was installed\n' "$p"
      else
        remove+=("$p")
      fi
    done
  fi
  if [[ ${#paths[@]} -eq 0 && ${#remove[@]} -eq 0 ]] && ! pacman -Qq rustup >/dev/null 2>&1; then
    printf '    nothing of them is left.\n'
    return 0
  fi
  if [[ ${#paths[@]} -gt 0 ]]; then
    printf '    folders and files to delete:\n'
    printf '      %s\n' "${paths[@]}"
  fi
  if [[ ${#remove[@]} -gt 0 ]]; then
    printf '    packages to remove, with what only they needed: %s\n' "${remove[*]}"
  fi
  if pacman -Qq rustup >/dev/null 2>&1; then
    printf '    rustup is replaced with Arch'"'"'s rust package\n'
  fi
  if ! confirm "Remove these?"; then
    printf '    left as they are.\n'
    return 0
  fi
  for path in "${paths[@]}"; do
    rm -rf --one-file-system -- "$path"
  done
  if [[ ${#remove[@]} -gt 0 ]]; then
    # (pacman asks itself; together first, one by one if something else needs one of them)
    if ! sudo pacman -Rns "${remove[@]}"; then
      for p in "${remove[@]}"; do
        if pacman -Qq "$p" >/dev/null 2>&1; then
          sudo pacman -Rns "$p" || warn "$p was not removed (see pacman's message above)."
        fi
      done
    fi
  fi
  if pacman -Qq rustup >/dev/null 2>&1; then
    say "Putting Arch's rust back in place of rustup: answer y when pacman asks to remove rustup"
    sudo pacman -S rust || warn "rust was not put back. Do it later with: sudo pacman -S rust"
  fi
  local left=0
  pacman -Qq rustup >/dev/null 2>&1 && left=1
  for p in "${remove[@]}"; do
    pacman -Qq "$p" >/dev/null 2>&1 && left=1
  done
  if [[ $left -eq 1 ]]; then
    warn "not everything was removed. To try again: ./build-flatpak.sh --remove-tools-only"
  fi
}

if [[ $ONLY_REMOVE_TOOLS -eq 1 ]]; then
  remove_build_tools
  exit 0
fi

# -- a fresh start: the installed app, everything of it but the saves, the LARP_*
#    overrides, and what earlier builds left in this folder
fresh_start() {
  local app="$HOME/.var/app/$APP_ID" e var
  local -a leftovers=() vars=()
  say "Fresh start"
  shopt -s nullglob
  for e in "$BUILD_ROOT" "$HERE/build-dir" "$HERE/repo" "$HERE/.flatpak-builder" "$HERE/larp-src" \
           "$HERE/.larp-unpack" "$HERE/niixbox-launcher.flatpak" "$HERE"/vodka*.zip; do
    if [[ -e "$e" || -L "$e" ]]; then
      leftovers+=("$e")
    fi
  done
  shopt -u nullglob
  if command -v flatpak >/dev/null 2>&1; then
    while IFS= read -r var; do
      [[ -n "$var" ]] && vars+=("$var")
    done < <(flatpak override --user --show "$APP_ID" 2>/dev/null | sed -n 's/^\(LARP_[A-Za-z0-9_]*\)=.*/\1/p' || true)
  fi
  printf '    uninstalls the app %s (if it is installed)\n' "$APP_ID"
  if [[ -d "$app" ]]; then
    printf '    deletes everything in %s\n' "$app"
    printf '      (the Proton prefix, downloaded Proton, caches, settings, logs)\n'
    printf '      but keeps your saves: %s/data/larp/data and saves-backup-*\n' "$app"
  fi
  if [[ ${#vars[@]} -gt 0 ]]; then
    printf '    takes back the Flatpak overrides: %s\n' "${vars[*]}"
  fi
  if [[ ${#leftovers[@]} -gt 0 ]]; then
    printf '    deletes in this folder:\n'
    printf '      %s\n' "${leftovers[@]}"
  fi
  confirm "Go on?" || die "stopped; nothing was deleted."

  if command -v flatpak >/dev/null 2>&1 && flatpak info --user "$APP_ID" >/dev/null 2>&1; then
    flatpak kill "$APP_ID" >/dev/null 2>&1 || true
    flatpak uninstall --user -y --noninteractive "$APP_ID" || die "the app could not be uninstalled."
  fi
  if [[ -d "$app" ]]; then
    shopt -s nullglob dotglob
    for e in "$app"/*; do
      [[ "$e" == "$app/data" ]] || rm -rf --one-file-system -- "$e"
    done
    for e in "$app/data"/*; do
      [[ "$e" == "$app/data/larp" ]] || rm -rf --one-file-system -- "$e"
    done
    for e in "$app/data/larp"/*; do
      case "$(basename "$e")" in
        data|saves-backup-*) ;;
        *) rm -rf --one-file-system -- "$e" ;;
      esac
    done
    shopt -u nullglob dotglob
  fi
  for var in "${vars[@]}"; do
    flatpak override --user --unset-env="$var" "$APP_ID" || warn "the override $var was not taken back."
  done
  for e in "${leftovers[@]}"; do
    rm -rf --one-file-system -- "$e"
  done
  printf '    done.\n'
}

# "package" (a larp Linux release zip), "source" (a larp source tree: its zip
# or its folder), or nothing for anything else
kind_of() {
  local path="$1" listing top
  if [[ -d "$path" ]]; then
    if [[ -f "$path/Cargo.toml" && -f "$path/apps/larp/Cargo.toml" ]]; then
      printf 'source\n'
    fi
    return 0
  fi
  [[ -f "$path" ]] || return 0
  # (no grep -q on a pipe: it stops reading early, unzip dies of SIGPIPE and pipefail fails the check)
  listing="$(unzip -Z1 "$path" 2>/dev/null || true)"
  [[ -n "$listing" ]] || return 0
  top="$(grep -E '^([^/]+/)?bin/larp\.exe$' <<<"$listing" | head -n1 || true)"
  if [[ -n "$top" ]]; then
    top="${top%bin/larp.exe}"           # "Larp/" or "" (packed without a top folder)
    if grep -qxF "${top}linux/run.sh" <<<"$listing"; then
      printf 'package\n'
      return 0
    fi
  fi
  top="$(grep -E '^([^/]+/)?apps/larp/Cargo\.toml$' <<<"$listing" | head -n1 || true)"
  if [[ -n "$top" ]]; then
    top="${top%apps/larp/Cargo.toml}"
    if grep -qxF "${top}Cargo.toml" <<<"$listing"; then
      printf 'source\n'
    fi
  fi
  return 0
}

# The newest of the files given that is of a kind
newest_of_kind() {
  local want="$1" f
  shift
  [[ $# -gt 0 ]] || return 0
  while IFS= read -r f; do
    if [[ "$(kind_of "$f")" == "$want" ]]; then
      printf '%s\n' "$f"
      return 0
    fi
  done < <(ls -t -- "$@" 2>/dev/null || true)
  return 0
}

# -- 1. tools: flatpak, flatpak-builder, git (for cabextract's source), unzip
need=()
command -v flatpak >/dev/null 2>&1 || need+=(flatpak)
command -v flatpak-builder >/dev/null 2>&1 || need+=(flatpak-builder)
command -v git >/dev/null 2>&1 || need+=(git)
command -v unzip >/dev/null 2>&1 || need+=(unzip)
if [[ ${#need[@]} -gt 0 ]]; then
  pacman_install "${need[@]}"
  for tool in flatpak flatpak-builder git unzip; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool could not be installed."
  done
fi
# umu-launcher on the system: the launcher's "Use the system's graphics driver"
# starts the game with it outside the sandbox (the system's Mesa, not Flatpak's)
if ! command -v umu-run >/dev/null 2>&1; then
  pacman_install umu-launcher
  command -v umu-run >/dev/null 2>&1 \
    || warn "umu-launcher was not installed; install it yourself, or switch off \"Use the system's graphics driver\" in the launcher."
fi

# -- 2. the larp package (a release zip, with or without a top folder "Larp/")
#       and, when there is one, the source tree larp.exe is compiled from
PKG=""
SRC=""
for item in "${INPUTS[@]}"; do
  case "$(kind_of "$item")" in
    package)
      [[ -z "$PKG" ]] || die "two larp release zips given: $PKG and $item"
      PKG="$item"
      ;;
    source)
      [[ -z "$SRC" ]] || die "two larp source trees given: $SRC and $item"
      SRC="$item"
      ;;
    *)
      if [[ -f "$item" ]] && unzip -Z1 "$item" 2>/dev/null | grep -E '^([^/]+/)?bin/larp\.exe$' >/dev/null; then
        die "$item has no linux/run.sh: it isn't the Linux package (a Windows package can't be used; give the Linux release zip, and a source tree to compile another larp.exe)."
      fi
      die "$item is neither a larp Linux release zip (bin/larp.exe, linux/run.sh) nor a larp source tree (Cargo.toml, apps/larp)."
      ;;
  esac
done

shopt -s nullglob
pkg_candidates=("$HERE"/larp*.zip "$HOME"/Downloads/larp*.zip)
src_candidates=()
for f in "$HERE"/*.zip; do
  # (VODKA's source zip, left by an earlier build, is a larp fork's tree too: never picked up by itself)
  [[ "$(basename "$f")" == [vV][oO][dD][kK][aA]* ]] || src_candidates+=("$f")
done
shopt -u nullglob
if [[ -z "$PKG" ]]; then
  PKG="$(newest_of_kind package "${pkg_candidates[@]}")"
  [[ -n "$PKG" ]] || die "no larp Linux release zip found (it is needed with a source tree too, for its linux/ scripts and its FSR and DLSS files). Pass its path: ./build-flatpak.sh /path/to/larp-v1_2_1-linux-FULL.zip"
fi
if [[ -z "$SRC" && $USE_SOURCE -eq 1 ]]; then
  SRC="$(newest_of_kind source "${src_candidates[@]}")"
fi

if [[ $FRESH -eq 1 ]]; then
  fresh_start
fi

say "Using larp package: $PKG"
listing="$(unzip -Z1 "$PKG" 2>/dev/null || true)"
exe_path="$(grep -E '^([^/]+/)?bin/larp\.exe$' <<<"$listing" | head -n1 || true)"
[[ -n "$exe_path" ]] || die "$PKG doesn't look like a larp release (no bin/larp.exe in it)."
top="${exe_path%bin/larp.exe}"          # "Larp/" or "" (packed without a top folder)

say "Unpacking larp into larp-src/"
rm -rf "$HERE/larp-src" "$HERE/.larp-unpack"
mkdir -p "$HERE/.larp-unpack"
unzip -q "$PKG" -d "$HERE/.larp-unpack"
if [[ -n "$top" ]]; then
  mv "$HERE/.larp-unpack/${top%/}" "$HERE/larp-src"
else
  mv "$HERE/.larp-unpack" "$HERE/larp-src"
fi
rm -rf "$HERE/.larp-unpack"
[[ -f "$HERE/larp-src/bin/larp.exe" ]] || die "unpacking went wrong: no larp-src/bin/larp.exe"
[[ -f "$HERE/larp-src/linux/run.sh" ]] || die "unpacking went wrong: no larp-src/linux/run.sh"
if [[ -f "$HERE/larp-src/BUILD.txt" ]]; then
  printf '    %s\n' "$(head -n1 "$HERE/larp-src/BUILD.txt")"
fi

# -- 2b. larp.exe and its replacement shaders from a source tree, into larp-src/
build_larp_from_source() {
  local src="$1" tree name id zip_sha="" channel tool exe shaders hlsl_count dxil_count exe_sha base_line
  local -a need=() missing=()

  say "Using larp source: $src"
  printf '    larp.exe and its replacement shaders are compiled from it (--no-source builds without it)\n'

  # The tree to build in: a folder as it is, a zip unpacked under .larp-build/
  if [[ -d "$src" ]]; then
    tree="$(cd "$src" && pwd -P)"
    name="$(basename "$tree")"
    id="local"
  else
    zip_sha="$(sha256sum "$src" | cut -d ' ' -f 1)"
    id="${zip_sha:0:12}"
    tree="$BUILD_ROOT/src"
    mkdir -p "$BUILD_ROOT"
    # What cargo built is kept for the same zip only: another zip's files can be
    # older than the ones built from, which cargo would take for unchanged
    if [[ -d "$tree/target" && -f "$BUILD_ROOT/source.sha256" && "$(<"$BUILD_ROOT/source.sha256")" == "$zip_sha" ]]; then
      rm -rf "$BUILD_ROOT/target.keep"
      mv "$tree/target" "$BUILD_ROOT/target.keep"
    else
      rm -rf "$BUILD_ROOT/target.keep"
    fi
    rm -rf "$tree" "$BUILD_ROOT/unpack" "$BUILD_ROOT/source.sha256"
    mkdir -p "$BUILD_ROOT/unpack"
    unzip -q "$src" -d "$BUILD_ROOT/unpack"
    local src_listing src_top
    src_listing="$(unzip -Z1 "$src" 2>/dev/null || true)"
    src_top="$(grep -E '^([^/]+/)?apps/larp/Cargo\.toml$' <<<"$src_listing" | head -n1 || true)"
    src_top="${src_top%apps/larp/Cargo.toml}"
    if [[ -n "$src_top" ]]; then
      mv "$BUILD_ROOT/unpack/${src_top%/}" "$tree"
      name="${src_top%/}"
    else
      mv "$BUILD_ROOT/unpack" "$tree"
      name="$(basename "$src")"
      name="${name%.zip}"
    fi
    rm -rf "$BUILD_ROOT/unpack"
    if [[ -d "$BUILD_ROOT/target.keep" ]]; then
      mv "$BUILD_ROOT/target.keep" "$tree/target"
    fi
    printf '%s\n' "$zip_sha" > "$BUILD_ROOT/source.sha256"
  fi
  [[ -f "$tree/Cargo.toml" && -f "$tree/apps/larp/Cargo.toml" ]] || die "$src is not a larp source tree (no Cargo.toml and apps/larp in it)."
  name="${name//[^A-Za-z0-9._-]/-}"

  # Tools: rustup (the tree pins its Rust), cargo-xwin with clang-cl, lld-link and
  # llvm-lib (builds for Windows on Linux), dxc (compiles the shaders)
  export PATH="$HOME/.cargo/bin:$PATH"
  if ! command -v rustup >/dev/null 2>&1; then
    if command -v pacman >/dev/null 2>&1 && pacman -Qq rust >/dev/null 2>&1; then
      die "Rust is installed from the 'rust' package; larp's source needs rustup instead (it pins a Rust version and the Windows target). Replace it with: sudo pacman -S rustup   then run this script again. (--remove-tools puts rust back after the build.)"
    fi
    need+=(rustup)
  fi
  command -v clang-cl >/dev/null 2>&1 || need+=(clang)
  command -v lld-link >/dev/null 2>&1 || need+=(lld)
  command -v llvm-lib >/dev/null 2>&1 || need+=(llvm)
  [[ -n "${DXC:-}" ]] || command -v dxc >/dev/null 2>&1 || need+=(directx-shader-compiler)
  command -v cargo-xwin >/dev/null 2>&1 || need+=(cargo-xwin)
  if [[ ${#need[@]} -gt 0 ]]; then
    pacman_install "${need[@]}"
  fi
  for tool in rustup clang-cl lld-link llvm-lib "${DXC:-dxc}"; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
  done
  [[ ${#missing[@]} -eq 0 ]] || die "still missing after installing: ${missing[*]} (Arch packages: rustup clang lld llvm directx-shader-compiler)."

  channel="$(sed -n 's/^[[:space:]]*channel[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$tree/rust-toolchain.toml" 2>/dev/null | head -n1 || true)"
  [[ -n "$channel" ]] || channel=stable
  say "Installing Rust $channel with the $WIN_TARGET target (rustup)"
  rustup toolchain install "$channel" --profile minimal --target "$WIN_TARGET" --no-self-update \
    || die "rustup could not install Rust $channel with the $WIN_TARGET target."
  export RUSTUP_TOOLCHAIN="$channel"
  if ! command -v cargo-xwin >/dev/null 2>&1; then
    say "Installing cargo-xwin (cargo install)"
    cargo install --locked cargo-xwin || die "cargo-xwin could not be installed."
    command -v cargo-xwin >/dev/null 2>&1 || die "cargo-xwin was installed but is not on the PATH ($HOME/.cargo/bin)."
  fi

  # The build, as larp's own linux/build.sh does it. The first one downloads the
  # crates and, through cargo-xwin, Microsoft's C runtime and Windows SDK
  # libraries, and takes a while; the name the F9 panel and the logs show is set
  # here for a tree without git.
  export RUSTFLAGS="${RUSTFLAGS:--C target-cpu=x86-64-v3}"
  if [[ ! -e "$tree/.git" ]]; then
    export LARP_RELEASE_VERSION="${LARP_RELEASE_VERSION:-$name-src-$id}"
  fi
  shaders="$tree/target/shader-replace"
  rm -rf "$shaders"                     # none of an earlier build's is left in
  say "Compiling larp.exe from $name (the first time takes 10 to 40 minutes)"
  (cd "$tree" && env -u CARGO_BUILD_TARGET_DIR -u CARGO_TARGET_DIR cargo xwin build --release --locked -p larp \
      --target "$WIN_TARGET" --xwin-arch x86_64 --target-dir "$tree/target") \
    || die "larp.exe did not compile; the error is above. (dxc failing with 'unsigned' means a DirectX Shader Compiler that does not sign its output: update directx-shader-compiler.)"

  exe="$tree/target/$WIN_TARGET/release/larp.exe"
  [[ -f "$exe" ]] || die "the build finished but $exe was not made (is this larp's or larp-amd's source? Another fork's program can have another name)."
  [[ "$(head -c 2 "$exe")" == "MZ" ]] || die "$exe is not a Windows program."
  hlsl_count="$(find "$tree/shaders/replace" -maxdepth 1 -type f -name '*.hlsl' 2>/dev/null | wc -l)"
  dxil_count="$(find "$shaders" -maxdepth 1 -type f -name '*.dxil' -size +0c 2>/dev/null | wc -l)"
  [[ "$dxil_count" -gt 0 ]] || die "the build made no replacement shaders in $shaders."
  [[ "$dxil_count" -eq "$hlsl_count" ]] || die "the build made $dxil_count replacement shaders of $hlsl_count in $shaders."

  # Into the package: the program, its shaders (all of the folder: the release
  # zip's are for its own larp.exe), and a BUILD.txt that says what this is
  say "Putting larp.exe and $dxil_count replacement shaders into larp-src/"
  install -m 644 "$exe" "$HERE/larp-src/bin/larp.exe"
  rm -rf "$HERE/larp-src/bin/shader-replace"
  mkdir -p "$HERE/larp-src/bin/shader-replace"
  cp -a "$shaders/." "$HERE/larp-src/bin/shader-replace/"
  exe_sha="$(sha256sum "$HERE/larp-src/bin/larp.exe" | cut -d ' ' -f 1)"
  base_line=""
  if [[ -f "$HERE/larp-src/BUILD.txt" ]]; then
    base_line="$(head -n1 "$HERE/larp-src/BUILD.txt" | tr -d '\r')"
  fi
  {
    printf 'LARP source build: %s (%s), Linux / Proton\n' "$name" "${exe_sha:0:12}"
    printf 'Source: %s\n' "$(basename "$src")"
    if [[ -n "$zip_sha" ]]; then
      printf 'Source SHA-256: %s\n' "${zip_sha^^}"
    fi
    printf 'Toolchain: %s, %s (cargo-xwin)\n' "$(rustc --version 2>/dev/null || printf 'Rust %s' "$channel")" "$WIN_TARGET"
    printf 'Replacement shaders: %s\n' "$dxil_count"
    printf 'larp.exe SHA-256: %s\n' "${exe_sha^^}"
    printf 'Built UTC: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'Base package: %s\n' "${base_line:-unknown}"
  } > "$HERE/larp-src/BUILD.txt"
  printf '    %s\n' "$(head -n1 "$HERE/larp-src/BUILD.txt")"
}

if [[ -n "$SRC" ]]; then
  build_larp_from_source "$SRC"
fi

# -- 3. Flathub and the runtimes
say "Adding Flathub (for your user)"
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo

say "Installing the GNOME $GNOME_VER SDK/runtime and the 32-bit extensions (about 1.5 GB the first time)"
flatpak install --user -y --noninteractive flathub \
  "org.gnome.Platform//$GNOME_VER" \
  "org.gnome.Sdk//$GNOME_VER"
for ext in "org.freedesktop.Platform.Compat.i386//$FDO_VER" "org.freedesktop.Platform.GL32.default//$FDO_VER"; do
  flatpak install --user -y --noninteractive flathub "$ext" \
    || printf 'warning: could not install %s (32-bit games parts); continuing.\n' "$ext" >&2
done

# NVIDIA: the Flatpak copy of your driver must match the kernel module exactly
if [[ -r /sys/module/nvidia/version ]]; then
  nv="$(tr '.' '-' < /sys/module/nvidia/version)"
  say "NVIDIA driver $(cat /sys/module/nvidia/version): installing its Flatpak GL extensions"
  flatpak install --user -y --noninteractive flathub \
    "org.freedesktop.Platform.GL.nvidia-$nv//1.4" \
    "org.freedesktop.Platform.GL32.nvidia-$nv//1.4" \
    || printf 'warning: no Flathub build of NVIDIA %s yet; run "flatpak update" later.\n' "$nv" >&2
fi

# -- 4. build and install
say "Building $APP_ID"
cd "$HERE"
install_opt=(--install)
[[ $INSTALL -eq 1 ]] || install_opt=()
flatpak-builder --user "${install_opt[@]}" --force-clean \
  --install-deps-from=flathub \
  --repo="$HERE/repo" \
  --state-dir="$HERE/.flatpak-builder" \
  "$HERE/build-dir" "$MANIFEST"

if [[ $BUNDLE -eq 1 ]]; then
  say "Writing niixbox-launcher.flatpak"
  flatpak build-bundle "$HERE/repo" "$HERE/niixbox-launcher.flatpak" "$APP_ID" \
    --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
  printf '    %s (%s)\n' "$HERE/niixbox-launcher.flatpak" "$(du -h "$HERE/niixbox-launcher.flatpak" | cut -f1)"
fi

# -- 5. niixaOS's glass (Blur my Shell blurs only the windows on its list)
if [[ $BLUR -eq 1 ]] && command -v dconf >/dev/null 2>&1; then
  key=/org/gnome/shell/extensions/blur-my-shell/applications/whitelist
  cur="$(dconf read "$key" 2>/dev/null || true)"
  cur="${cur#@as }"
  if [[ "$cur" == \[*\] && "$cur" != *"'$APP_ID'"* ]]; then
    if [[ "$cur" == "[]" ]]; then
      new="['$APP_ID']"
    else
      new="${cur%]}, '$APP_ID']"
    fi
    dconf write "$key" "$new" && say "Added the launcher to Blur my Shell's glass list"
  fi
fi

# -- 6. the tools of the source build, off again (the Flatpak is built: nothing needs them)
if [[ $REMOVE_TOOLS -eq 1 ]]; then
  remove_build_tools
fi

if [[ $INSTALL -eq 1 ]]; then
  say "Done. Start \"niiXbox Launcher\" from the start menu, or: flatpak run $APP_ID"
else
  say "Done. Not installed here. Install the file with: flatpak install --user $HERE/niixbox-launcher.flatpak"
fi
