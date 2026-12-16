# niiXbox Launcher

**Larp made Easy.** A Flatpak with a GTK 4 launcher for
[larp](https://github.com/gamingwithhomie/larp), the layer that runs Xbox Series
titles on PC, under Proton on Linux. Choose your game folder, press **Set up**
once, then **Play**. The launcher downloads everything else.

Made for niixaOS (Arch + GNOME) and styled like it, but it builds and runs on
any Linux with Flatpak.

> This repository contains **no game files and no larp binaries**. You need
> your own dump of the Xbox Series version of the game, and the larp Linux
> release zip.

## Build

```bash
git clone https://github.com/<you>/niixbox-launcher.git
cd niixbox-launcher
./build-flatpak.sh /path/to/larp-v1_2_1-linux-FULL.zip
```

Without a path, the script uses the newest larp release zip in this folder or
in `~/Downloads` (with or without a `Larp/` folder inside).

### With larp-amd, compiled from source

[larp-amd](https://github.com/iceboerg00/larp-amd) is a fork of larp for
Radeon cards. It comes as source code without Linux scripts, so the script
compiles its `larp.exe` and puts it into the larp release package, whose
Linux scripts and FSR and DLSS files are still used. Give both: the release
zip and the fork's source (the zip from GitHub's **Code → Download ZIP**, or a
checkout's folder). A source zip in this folder is used without being named.

```bash
./build-flatpak.sh /path/to/larp-linux-FULL.zip /path/to/larp-amd-main.zip
```

The script then also:

- installs `rustup`, `clang`, `lld`, `llvm`, `cargo-xwin` and
  `directx-shader-compiler` with pacman if any are missing, and the Rust
  version the source pins with its Windows target. (If Rust is installed from
  Arch's `rust` package, replace it with `rustup` first: the script says so.)
- compiles `larp.exe` and its replacement shaders as larp's own
  `linux/build.sh` does. The first build downloads the crates and, through
  cargo-xwin, Microsoft's C runtime and Windows SDK libraries (their licence
  applies), and takes 10 to 40 minutes. Later builds of the same zip reuse
  what is in `.larp-build/`.
- replaces `bin/larp.exe` and `bin/shader-replace/` in `larp-src/` and writes
  a `BUILD.txt` that names the source and the SHA-256 of `larp.exe`.

larp-amd is made for Windows. Under Proton it runs with larp's Linux scripts;
nobody has tested that combination for you.

When **Set up** finds another `larp.exe` than before (the fork after a
release, or back), it copies your saves to
`~/.var/app/org.niixa.Larp/data/larp/saves-backup-<date>` and clears larp's
cache, so the first start builds the shaders again.

### A fresh start, and removing the build tools

```bash
./build-flatpak.sh --fresh --remove-tools
```

- `--fresh` first uninstalls the app and deletes what it left in
  `~/.var/app/org.niixa.Larp` (Proton prefix, downloaded Proton, caches,
  settings, logs), the `LARP_*` Flatpak overrides, and this folder's build
  leftovers. **Your saves and their backups are kept.** It lists everything
  and asks before it deletes.
- `--remove-tools` runs after a successful build: it removes the pacman
  packages the source build needed (only those installed after `rustup`, per
  pacman's log), rustup's toolchains (`~/.rustup`), cargo's and cargo-xwin's
  downloads (`~/.cargo/registry`, `~/.cargo/git`, `~/.cache/cargo-xwin`) and
  `.larp-build/`, and puts Arch's `rust` back in place of `rustup`. pacman
  asks before it removes packages. The next source build installs the tools
  again.
- `--remove-tools-only` does only that, without building.

The script:

1. installs `flatpak`, `flatpak-builder`, `git` and `unzip` with pacman if any
   are missing (on Arch-based systems; it asks for sudo once)
2. adds Flathub for your user and installs the GNOME 51 SDK and runtime, plus
   the 32-bit and GL32 extensions. On NVIDIA it also installs the Flatpak
   driver that matches your kernel module.
3. builds `org.niixa.Larp` (cabextract, umu-launcher 1.4.4, the launcher and
   your larp zip) and installs it for your user
4. writes `niixbox-launcher.flatpak`, a single installable file
5. on niixaOS, adds the window to Blur my Shell's glass list

| Option | Effect |
|---|---|
| `--no-source` | don't use a source zip found in this folder |
| `--fresh` | uninstall and delete everything but your saves first |
| `--remove-tools` | remove the source build's tools after the build |
| `--remove-tools-only` | only remove those tools |
| `--yes` | don't ask before `--fresh` and `--remove-tools` delete |
| `--file-only` | only write `niixbox-launcher.flatpak`; don't install it here |
| `--no-bundle` | install, but don't write the `.flatpak` file |
| `--no-blur` | leave Blur my Shell's settings alone |

The first build downloads about 1.5 GB of runtimes.

Install a built file on another PC with:

```bash
flatpak install --user niixbox-launcher.flatpak
```

## Get larp

Download the **Linux** release zip (`larp-vX-linux-FULL.zip`) from the larp
project's releases. It is not included here; its licence and those of the
NVIDIA, AMD and Microsoft components inside it govern how it may be shared.

## What the launcher does

| Step | What happens |
|---|---|
| Game folder | **Browse…** or **Find** (searches home, `/run/media`, `/mnt`) for `game_scarlett_master.exe` |
| larp | copies the bundled larp into `~/.var/app/org.niixa.Larp/data/larp-package` (Proton's container can't see `/app`) |
| Proton | downloads the newest GE-Proton for your CPU (checks its SHA-512) or uses one you have from Steam |
| Proton prefix | created through umu-run. The first time also downloads the Steam Linux Runtime to `~/.local/share/umu` |
| d3dcompiler_47 | Microsoft's DLL from the Windows SDK (same file and SHA-256 check as larp's `setup.sh`) plus a Wine DLL override |
| DLSS / FSR | links the DLLs from the larp package. FSR is turned on automatically on AMD |
| Play | runs larp's own `linux/run.sh` with your options. `play.log` streams into the Log section |

Options: Series X/S, frame rate, upscaler and its quality, streaming budget,
borderless fullscreen, intro videos. They're saved in
`~/.var/app/org.niixa.Larp/config/larp-launcher/settings.json`.

**The game folder** must be the one that holds `game_scarlett_master.exe`
together with `MicrosoftGame.Config`, the game's DLLs and its `.rpf` archives.

## The look

The window uses niixaOS's `/usr/local/share/niix/look.css` when it is there
(read live, so theme updates carry over), otherwise the copy in `data/`. It
also loads `~/.config/gtk-4.0/niixaos.css` from niix-theme for your accent
and transparency.

## Repository layout

| Path | What it is |
|---|---|
| `build-flatpak.sh` | builds, installs and bundles the Flatpak; compiles larp.exe when given a source tree |
| `org.niixa.Larp.yml` | the Flatpak manifest |
| `src/larp-launcher.py` | the launcher (Python, GTK 4) |
| `data/look.css` | niixaOS's look, used when the system's copy is missing |
| `data/org.niixa.Larp.desktop`, `.svg` | start-menu entry and icon |

## Keyboard and mouse

- **The keys:** larp-amd starts with its Classic PC layout (W A S D, Shift run,
  Space jump, Ctrl crouch, F enter, Tab weapon wheel, Q cover; at the wheel W / S
  gas and brake, Space handbrake). F10 → Controls changes single keys or the
  whole profile.
- **The prompts:** with **Options → Button prompts** on *Automatic* the game
  shows the symbols of the device you used last: keyboard keys after a key
  press, controller buttons after a button press. The other choices fix one
  style. After changing a key, the key caps follow at the next start.

## The graphics driver

By default the launcher starts the game **outside the sandbox**, so that it
uses your system's graphics driver (Mesa) and not the one Flatpak ships. The
reason: Flatpak's runtime 26.08 has Mesa 26.2.8, with which a Radeon RX 9070 XT
hangs in this game (the kernel log says `ring gfx_0.0.0 timeout`, the game
stops with code `-1073741819` or `-2005270523`); with the system's Mesa 26.3.2
the same install ran for hours.

- It needs `umu-launcher` on the system; `build-flatpak.sh` installs it.
- The launcher has the permission `org.freedesktop.Flatpak` for it, which lets
  it run programs outside the sandbox.
- The saves, the Proton prefix, Proton and larp's cache are the same either
  way. The pipeline cache is per driver: the first start after a change of
  driver compiles for some minutes.
- **Options → Use the system's graphics driver** switches it off; the game
  then runs in the sandbox with Flatpak's Mesa. Do that once
  `flatpak list --runtime --columns=application,branch,version | grep GL.default`
  shows a Mesa at least as new as your system's for branch 26.08.

## Troubleshooting

- **Black world**: d3dcompiler_47 is missing. Press **Set up again**.
- **The game exits at once with ~72 "missing" functions in the log**: the
  `.exe` isn't next to the game's DLLs. Move it beside `MicrosoftGame.Config`.
- **AMD: the card hangs or "device removed" (`0x887A0005`; the game stops with
  code `-2005270523` or `-1073741819`; the kernel log has `ring gfx_0.0.0
  timeout`)**: that was Flatpak's older Mesa on a Radeon RX 9070 XT. Keep
  **Use the system's graphics driver** on (see "The graphics driver").
  Don't set `LARP_RT=off` (the lighting goes dark) or `LARP_PIPELINE_BLOBS=0`
  (every start compiles all pipelines again) for it.
- **NVIDIA: no Vulkan device**: run `flatpak update` after every NVIDIA driver
  update, so the Flatpak driver matches.
- **Game on another drive**: it needs to be under `/run/media`, `/mnt`,
  `/media` or your home. Other places:
  `flatpak override --user --filesystem=/path org.niixa.Larp`
- **Logs**: the folder button in the title bar opens the data folder
  (`larp/play.log`).
- **Undo overrides**: `flatpak override --user --reset org.niixa.Larp`

## Uninstall

```bash
flatpak uninstall --user --delete-data org.niixa.Larp
```

## Credits

- [larp](https://github.com/gamingwithhomie/larp) (GPL) and its fork
  [larp-amd](https://github.com/iceboerg00/larp-amd), which do all the real work
- [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) and
  [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom)
- The Flatpak setup for umu and pressure-vessel follows Flathub's Lutris and
  Heroic manifests
