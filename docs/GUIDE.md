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

Without a path, the script uses the newest `larp*.zip` in this folder or in
`~/Downloads` (with or without a `Larp/` folder inside).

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

Options: Series X/S, frame rate, upscaler, streaming budget, borderless
fullscreen, intro videos. They're saved in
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
| `build-flatpak.sh` | builds, installs and bundles the Flatpak |
| `org.niixa.Larp.yml` | the Flatpak manifest |
| `src/larp-launcher.py` | the launcher (Python, GTK 4) |
| `data/look.css` | niixaOS's look, used when the system's copy is missing |
| `data/org.niixa.Larp.desktop`, `.svg` | start-menu entry and icon |

## Troubleshooting

- **Black world**: d3dcompiler_47 is missing. Press **Set up again**.
- **The game exits at once with ~72 "missing" functions in the log**: the
  `.exe` isn't next to the game's DLLs. Move it beside `MicrosoftGame.Config`.
- **AMD: GPU fault / "device removed" (`0x887A0005`) after a while**: turn off
  larp's saved pipeline blobs, then try 30 fps:
  `flatpak override --user --env=LARP_PIPELINE_BLOBS=0 org.niixa.Larp`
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

- [larp](https://github.com/gamingwithhomie/larp) (GPL), which does all the
  real work
- [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) and
  [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom)
- The Flatpak setup for umu and pressure-vessel follows Flathub's Lutris and
  Heroic manifests
