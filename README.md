# niiXbox Launcher

**Larp made Easy.**

[larp](https://github.com/gamingwithhomie/larp) lets you play Xbox Series games on a PC.
It's powerful, but getting it running on Linux means installing Proton, setting up a
Wine prefix, fetching the right DLLs and typing long commands into a terminal.

niiXbox Launcher does all of that for you. Point it at your game folder, click
**Set up** once, and from then on it's just **Play**.

![niiXbox Launcher](screens/niixbox.png)

## What it does for you

- Finds your game folder, or lets you pick it
- Downloads the right version of Proton for your PC
- Sets up everything larp needs, with nothing to type
- Picks the best settings for your graphics card (FSR on AMD, DLSS on NVIDIA)
- Shows you what's happening, with a live log if something goes wrong

It comes as a Flatpak, so it works on most Linux distributions and keeps
everything in its own folder. It's made for niixaOS and matches its look, but you
don't need niixaOS to use it.

## What you need

- A Linux PC with a recent AMD or NVIDIA graphics card
- The larp Linux release zip
- Your own copy of the game's Xbox Series files

This project doesn't include any game files or larp itself.

## Get started

```bash
git clone https://github.com/<you>/niixbox-launcher.git
cd niixbox-launcher
./build-flatpak.sh /path/to/larp-linux-FULL.zip
```

Then open **niiXbox Launcher** from your app menu.

The full guide, with options and troubleshooting, is in [docs/GUIDE.md](docs/GUIDE.md).

## Thanks

All the real work is done by [larp](https://github.com/gamingwithhomie/larp),
[umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) and
[GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom).
