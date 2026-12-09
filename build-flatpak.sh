#!/usr/bin/env bash
# build-flatpak.sh - builds and installs the niiXbox Launcher Flatpak (org.niixa.Larp)
# on Arch / niixaOS. Downloads and installs everything it needs on the way:
# flatpak and flatpak-builder (pacman), Flathub, the GNOME 51 SDK and runtime,
# the 32-bit and GPU driver extensions.
#
#   ./build-flatpak.sh [path/to/larp-vX-linux-FULL.zip] [--file-only] [--no-bundle] [--no-blur]
#
#   (no zip given)  uses the newest larp*.zip next to this
#                   script or in ~/Downloads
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

ZIP=""
BUNDLE=1
BLUR=1
INSTALL=1
for arg in "$@"; do
  case "$arg" in
    --bundle) BUNDLE=1 ;;
    --no-bundle) BUNDLE=0 ;;
    --file-only) INSTALL=0; BUNDLE=1; BLUR=0 ;;
    --no-blur) BLUR=0 ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    -*) printf 'unknown option: %s\n' "$arg" >&2; exit 1 ;;
    *) ZIP="$arg" ;;
  esac
done

say() { printf '\n\033[1;38;2;255;10;108m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
die() { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

[[ $EUID -ne 0 ]] || die "run this as your own user, not root (it asks for sudo when needed)."
[[ -f "$MANIFEST" ]] || die "$MANIFEST is missing; run the script from the larp-flatpak folder."

# -- 1. tools: flatpak, flatpak-builder, git (for cabextract's source), unzip
need=()
command -v flatpak >/dev/null 2>&1 || need+=(flatpak)
command -v flatpak-builder >/dev/null 2>&1 || need+=(flatpak-builder)
command -v git >/dev/null 2>&1 || need+=(git)
command -v unzip >/dev/null 2>&1 || need+=(unzip)
if [[ ${#need[@]} -gt 0 ]]; then
  say "Installing ${need[*]} (sudo pacman)"
  sudo pacman -S --needed --noconfirm "${need[@]}"
fi

# -- 2. the larp package: any larp zip, with or without a top folder ("Larp/")
if [[ -z "$ZIP" ]]; then
  ZIP="$(ls -t "$HERE"/larp*.zip "$HOME"/Downloads/larp*.zip 2>/dev/null \
         | grep -v -e '/larp-flatpak[^/]*\.zip$' -e '/larp\.zip$' | head -n1 || true)"
  [[ -n "$ZIP" ]] || die "no larp zip found. Pass its path: ./build-flatpak.sh /path/to/larp-v1_2_1-linux-FULL.zip"
fi
[[ -f "$ZIP" ]] || die "not a file: $ZIP"
say "Using larp package: $ZIP"
# (no grep -q on a pipe: it stops reading early, unzip dies of SIGPIPE and pipefail fails the check)
listing="$(unzip -Z1 "$ZIP" 2>/dev/null || true)"
exe_path="$(grep -E '^([^/]+/)?bin/larp\.exe$' <<<"$listing" | head -n1 || true)"
[[ -n "$exe_path" ]] || die "$ZIP doesn't look like a larp release (no bin/larp.exe in it)."
top="${exe_path%bin/larp.exe}"          # "Larp/" or "" (packed without a top folder)
grep -qx "${top}linux/run.sh" <<<"$listing" || die "$ZIP has no linux/run.sh: it isn't the Linux package."

say "Unpacking larp into larp-src/"
rm -rf "$HERE/larp-src" "$HERE/.larp-unpack"
mkdir -p "$HERE/.larp-unpack"
unzip -q "$ZIP" -d "$HERE/.larp-unpack"
mv "$HERE/.larp-unpack/${top%/}" "$HERE/larp-src" 2>/dev/null || mv "$HERE/.larp-unpack" "$HERE/larp-src"
rm -rf "$HERE/.larp-unpack"
[[ -f "$HERE/larp-src/bin/larp.exe" ]] || die "unpacking went wrong: no larp-src/bin/larp.exe"
if [[ -f "$HERE/larp-src/BUILD.txt" ]]; then
  printf '    %s\n' "$(head -n1 "$HERE/larp-src/BUILD.txt")"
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

if [[ $INSTALL -eq 1 ]]; then
  say "Done. Start \"niiXbox Launcher\" from the start menu, or: flatpak run $APP_ID"
else
  say "Done. Not installed here. Install the file with: flatpak install --user $HERE/niixbox-launcher.flatpak"
fi
