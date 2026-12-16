#!/usr/bin/python3 -I
"""larp-launcher - niiXbox Launcher: picks your game folder, sets up everything
larp needs under Proton (GE-Proton, the Proton prefix, Microsoft's
d3dcompiler_47.dll, DLSS/FSR files) and starts the game. In niixaOS's look
(/usr/local/share/niix/look.css, a copy of it when that is not there).

Everything lives in the Flatpak's own folders:
  ~/.var/app/org.niixa.Larp/data/larp-package   larp (copied from /app/lib/larp)
  ~/.var/app/org.niixa.Larp/data/proton         downloaded GE-Proton versions
  ~/.var/app/org.niixa.Larp/data/larp           prefix, saves, play.log
  ~/.var/app/org.niixa.Larp/cache/larp          larp's shader, pipeline and game data caches
  ~/.var/app/org.niixa.Larp/config/larp-launcher/settings.json
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

APP_ID = "org.niixa.Larp"
GAME_EXE_NAME = "game_scarlett_master.exe"

BUNDLED_PKG = "/app/lib/larp"
HOST_LOOK_CSS = "/run/host/usr/local/share/niix/look.css"   # niixaOS's, live
BUNDLED_LOOK_CSS = "/app/share/larp-launcher/look.css"      # the copy

DATA = GLib.get_user_data_dir()
CONF_DIR = os.path.join(GLib.get_user_config_dir(), "larp-launcher")
SETTINGS_FILE = os.path.join(CONF_DIR, "settings.json")
PKG_DIR = os.path.join(DATA, "larp-package")
PROTON_ROOT = os.path.join(DATA, "proton")
LARP_DATA = os.path.join(DATA, "larp")                  # run.sh's LARP_LINUX_DATA
WINEPREFIX = os.path.join(LARP_DATA, "pfx")             # Proton puts the prefix in pfx/pfx
SYSTEM32 = os.path.join(WINEPREFIX, "pfx", "drive_c", "windows", "system32")
DLSS_DIR = os.path.join(LARP_DATA, "dlss")
PLAY_LOG = os.path.join(LARP_DATA, "play.log")
SAVES_DIR = os.path.join(LARP_DATA, "data")                    # run.sh's LARP_DATA_DIR
LARP_CACHE = os.path.join(GLib.get_user_cache_dir(), "larp")   # run.sh's LARP_LINUX_CACHE
# The game on the host (the system's graphics driver): what is handed over to it
HOST_ENV_KEYS = ("PROTONPATH", "GAMEID", "WINEPREFIX", "WINEDLLOVERRIDES", "UMU_RUNTIME_UPDATE")
HOST_SPAWN = ["flatpak-spawn", "--host", "--watch-bus"]
PROMPTS = [("Automatic (the device used last)", "auto"), ("Keyboard keys", "keys"),
           ("PlayStation", "playstation"), ("Xbox", "xbox")]
SAVES_BACKUP_MAX = 2 << 30                                     # bytes: a larger saves folder is not copied

HOME = os.path.expanduser("~")
# The real ~/.local/share (inside the Flatpak XDG_DATA_HOME is the app's own)
HOST_DATA = os.environ.get("HOST_XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")

GE_API = "https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases/latest"
# Microsoft's d3dcompiler_47.dll (Windows SDK), as larp's own linux/setup.sh fetches it
D3DC_CAB = ("https://download.microsoft.com/download/38ab8f6d-3676-4860-ae84-3361308b9d7f/"
            "KIT_BUNDLE_WINDOWSSDK_MEDIACREATION/Installers/61d57a7a82309cd161a854a6f4619e52.cab")
D3DC_MEMBER = "fil3585cb2ea5db13cc0838f8d06b5c9679"
D3DC_SHA256 = "3e56c1a0867aa04cbca948b3664fcac5d51275865cd044a45a3fd6ce636ee914"
D3DC_OLD_SHA256 = "e994847e01a6f1e4cbdc5a864616ac262f67ee4f14db194984661a8d927ab7f4"

DOWNLOAD_NEW = "__download__"
CONSOLES = [("Xbox Series X", "series-x"), ("Xbox Series S (6–12 GB VRAM)", "series-s")]
FRAME_RATES = [("60", "60"), ("40", "40"), ("30 (the game's own)", "30")]
BUDGETS = [("Default", "default"), ("4000 MB", "4000"), ("3000 MB", "3000"), ("2000 MB", "2000")]
UPSCALERS = [("Automatic", "auto"), ("NVIDIA DLSS", "dlss"), ("AMD FSR", "fsr")]
# How much of each side of the output the game renders before the upscaler
# (LARP_UPSCALER_SCALE: larp and larp-amd take the mode by its name)
UPSCALER_MODES = [("Native", "native"), ("Quality", "quality"), ("Balanced", "balanced"),
                  ("Performance", "performance")]

# BUILD.txt's first line when build-flatpak.sh compiled larp.exe from a source tree (larp-amd)
SOURCE_BUILD = "LARP source build:"
ANSI_COLOURS = re.compile(r"\x1b\[[0-9;]*m")

DEFAULTS = {
    "game_exe": "",
    "proton": "",
    "console": "series-x",
    "frame_rate": "60",
    "stream_budget": "default",
    "upscaler": "auto",
    "upscaler_mode": "balanced",
    "system_driver": True,
    "prompts": "auto",
    "borderless": True,
    "intro": False,
}


# ---- settings
def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as fh:
            s.update({k: v for k, v in json.load(fh).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    os.makedirs(CONF_DIR, exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(s, fh, indent=2)
    os.replace(tmp, SETTINGS_FILE)


# ---- what is there
def detect_gpu():
    nvidia = amd = False
    try:
        cards = os.listdir("/sys/class/drm")
    except OSError:
        cards = []
    for card in cards:
        try:
            with open(f"/sys/class/drm/{card}/device/vendor", encoding="ascii") as fh:
                vendor = fh.read().strip().lower()
        except OSError:
            continue
        nvidia |= vendor == "0x10de"
        amd |= vendor == "0x1002"
    return "nvidia" if nvidia else "amd" if amd else "unknown"


def resolve_game(path):
    """The game's .exe from a folder or the .exe itself, or None"""
    if not path:
        return None
    if os.path.isfile(path) and os.path.basename(path).lower() == GAME_EXE_NAME:
        return path
    for cand in (os.path.join(path, GAME_EXE_NAME), os.path.join(path, "game", GAME_EXE_NAME)):
        if os.path.isfile(cand):
            return cand
    return None


def find_games(stop, max_depth=5):
    """Looks for the game's .exe in home, mounted drives and /mnt"""
    roots = [HOME, "/run/media", "/mnt", "/media"]
    skip = {"proc", "sys", "dev", "node_modules", "__pycache__", "pfx", "drive_c"}
    found = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        base = root.rstrip("/").count("/")
        for cur, dirs, files in os.walk(root, onerror=lambda _e: None):
            if stop.is_set():
                return found
            depth = cur.rstrip("/").count("/") - base
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in skip] if depth < max_depth else []
            if GAME_EXE_NAME in files:
                found.append(os.path.join(cur, GAME_EXE_NAME))
    return found


# ELF e_machine values: what CPU a program is built for
ELF_MACHINES = {0x3E: "x86_64", 0xB7: "aarch64", 0x03: "i386"}
HOST_ARCH = os.uname().machine  # "x86_64" on a normal PC


def proton_arch(path):
    """The CPU a Proton's Wine is built for ("x86_64", "aarch64"), or None"""
    for rel in ("files/bin/wineserver", "files/bin/wine", "dist/bin/wineserver", "dist/bin/wine"):
        try:
            with open(os.path.join(path, rel), "rb") as fh:
                head = fh.read(20)
        except OSError:
            continue
        if len(head) == 20 and head[:4] == b"\x7fELF":
            return ELF_MACHINES.get(int.from_bytes(head[18:20], "little"), "unknown")
    return None


def proton_usable(path):
    """Has a proton script and, when it can be told, Wine for this PC's CPU"""
    if not os.path.isfile(os.path.join(path, "proton")):
        return False
    if "aarch64" in os.path.basename(path).lower() and HOST_ARCH != "aarch64":
        return False
    arch = proton_arch(path)
    return arch is None or arch == HOST_ARCH


def find_protons():
    """(label, path) of every Proton this launcher can use, newest first"""
    out = []
    seen = set()

    def add(label, path):
        real = os.path.realpath(path)
        if real not in seen and proton_usable(path):
            seen.add(real)
            out.append((label, path))

    def version_key(name):
        return [int(n) for n in re.findall(r"\d+", name)]

    if os.path.isdir(PROTON_ROOT):
        for name in sorted(os.listdir(PROTON_ROOT), key=version_key, reverse=True):
            add(f"{name} (downloaded)", os.path.join(PROTON_ROOT, name))
    steam_roots = [os.path.join(HOST_DATA, "Steam"), os.path.join(HOME, ".steam", "root"),
                   os.path.join(HOME, ".var/app/com.valvesoftware.Steam/.local/share/Steam")]
    for root in steam_roots:
        common = os.path.join(root, "steamapps", "common")
        if os.path.isdir(common):
            for name in sorted(os.listdir(common), reverse=True):
                if name.startswith("Proton"):
                    add(f"{name} (Steam)", os.path.join(common, name))
        tools = os.path.join(root, "compatibilitytools.d")
        if os.path.isdir(tools):
            for name in sorted(os.listdir(tools), key=version_key, reverse=True):
                add(f"{name} (Steam tools)", os.path.join(tools, name))
    return out


def read_build(pkg):
    """A package's BUILD.txt, or None"""
    try:
        with open(os.path.join(pkg, "BUILD.txt"), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def is_source_build(build):
    """Was this package's larp.exe compiled by build-flatpak.sh from a source tree?"""
    return bool(build) and build.startswith(SOURCE_BUILD)


def build_exe_sha(build):
    """The SHA-256 of larp.exe a BUILD.txt names (lower case), or None"""
    m = re.search(r"^larp\.exe SHA-256:\s*([0-9A-Fa-f]{64})\s*$", build or "", re.M)
    return m.group(1).lower() if m else None


def package_version(pkg):
    build = read_build(pkg)
    if build is None:
        return None
    first = build.split("\n", 1)[0].strip()
    if is_source_build(build):
        # "LARP source build: larp-amd-main (1a2b3c4d5e6f), Linux / Proton"
        m = re.match(re.escape(SOURCE_BUILD) + r"\s*(.+?\))", first)
        return m.group(1) if m else first
    m = re.search(r"v[\d.]+", first)
    return m.group(0) if m else first


def package_current():
    """Is the copy in the data folder the bundled one?"""
    build = read_build(PKG_DIR)
    return build is not None and build == read_build(BUNDLED_PKG) \
        and os.path.isfile(os.path.join(PKG_DIR, "bin", "larp.exe"))


def prefix_ready():
    return os.path.isfile(os.path.join(WINEPREFIX, "pfx", "system.reg"))


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def d3dcompiler_ready():
    dll = os.path.join(SYSTEM32, "d3dcompiler_47.dll")
    try:
        if os.path.getsize(dll) < 1_000_000:
            return False
        return sha256_of(dll) != D3DC_OLD_SHA256
    except OSError:
        return False


def host_argv(argv, env, cwd=None):
    """argv as a command on the host (outside the sandbox), with the LARP_ and
    Proton settings of env; the rest of its environment is the host's own."""
    out = list(HOST_SPAWN)
    if cwd:
        out.append(f"--directory={cwd}")
    for key in sorted(env):
        if key.startswith("LARP_") or key in HOST_ENV_KEYS:
            out.append(f"--env={key}={env[key]}")
    return out + list(argv)


def host_problem(exe):
    """Why the game can't be started on the host, or None when it can."""
    if exe.startswith("/run/user/") or exe.startswith("/run/flatpak/") or exe.startswith("/app/"):
        return "the game's folder is only visible inside the sandbox"
    if not shutil.which("flatpak-spawn"):
        return "flatpak-spawn is not in this Flatpak runtime"
    try:
        probe = subprocess.run(HOST_SPAWN + ["sh", "-c", "command -v umu-run"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"the host could not be reached ({exc})"
    if probe.returncode == 0:
        return None
    if "org.freedesktop.Flatpak" in probe.stderr or "ServiceUnknown" in probe.stderr \
            or "AccessDenied" in probe.stderr:
        return "the launcher has no permission to start programs on the host (build it again with build-flatpak.sh)"
    return "umu-launcher is not installed on the system (install it with: sudo pacman -S umu-launcher)"


def wine_path(path):
    return "Z:" + os.path.abspath(path).replace("/", "\\")


# ---- the setup (runs in a thread; ui is a Window)
class SetupError(Exception):
    pass


class Worker:
    def __init__(self, ui):
        self.ui = ui

    def status(self, text, fraction=None):
        GLib.idle_add(self.ui.set_progress, text, fraction)

    def log(self, text):
        GLib.idle_add(self.ui.append_log, text)

    def download(self, url, dest, what):
        req = urllib.request.Request(url, headers={"User-Agent": "larp-launcher"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    self.status(f"Downloading {what}… {done >> 20} of {total >> 20} MB", done / total)
                else:
                    self.status(f"Downloading {what}… {done >> 20} MB")

    def run_logged(self, argv, env):
        self.log("$ " + " ".join(argv))
        proc = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace")
        for line in proc.stdout:
            self.log(line.rstrip("\n"))
        return proc.wait()

    # The steps
    def install_package(self):
        if package_current():
            return
        if not os.path.isdir(BUNDLED_PKG):
            raise SetupError("larp is missing from this Flatpak (rebuild it with your larp zip).")
        # Another larp.exe than the one before, one of them compiled from a source
        # tree (larp-amd): what the one before cached is not for this one (larp-amd's
        # own advice: delete the cache when larp.exe changes), and the saves are
        # copied first. A release zip after another keeps its cache, as larp's
        # BUILD.txt says it may.
        before = read_build(PKG_DIR)
        after = read_build(BUNDLED_PKG)
        other_exe = before is not None and (is_source_build(before) or is_source_build(after)) \
            and build_exe_sha(before) != build_exe_sha(after)
        if other_exe:
            self.backup_saves()
        self.status("Copying larp into your data folder…", None)
        tmp = PKG_DIR + ".new"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(BUNDLED_PKG, tmp, symlinks=True)
        for name in os.listdir(os.path.join(tmp, "linux")):
            if name.endswith(".sh"):
                os.chmod(os.path.join(tmp, "linux", name), 0o755)
        shutil.rmtree(PKG_DIR, ignore_errors=True)
        os.replace(tmp, PKG_DIR)
        self.log(f"larp {package_version(PKG_DIR)} copied to {PKG_DIR}")
        if other_exe:
            self.clear_cache()

    def backup_saves(self):
        try:
            if not os.listdir(SAVES_DIR):
                return
        except OSError:
            return                          # no saves yet
        size = 0
        for cur, _dirs, files in os.walk(SAVES_DIR):
            for name in files:
                try:
                    size += os.lstat(os.path.join(cur, name)).st_size
                except OSError:
                    pass
        if size > SAVES_BACKUP_MAX:
            self.log(f"Your saves folder is {size >> 20} MB: not copied. Before you play, copy "
                     f"{SAVES_DIR} somewhere yourself.")
            return
        base = os.path.join(LARP_DATA, "saves-backup-" + time.strftime("%Y%m%d-%H%M%S"))
        dest, n = base, 1
        while os.path.lexists(dest):        # (an earlier backup of the same second is never touched)
            n += 1
            dest = f"{base}-{n}"
        self.status("Backing up your saves…", None)
        try:
            if shutil.disk_usage(LARP_DATA).free < size + (64 << 20):
                raise OSError("not enough free space")
            shutil.copytree(SAVES_DIR, dest, symlinks=True)
        except OSError as exc:
            shutil.rmtree(dest, ignore_errors=True)
            raise SetupError(f"Your saves could not be backed up before the change to another "
                             f"larp ({exc}). Copy {SAVES_DIR} somewhere yourself, or free some "
                             f"space, then set up again.") from exc
        self.log(f"Another larp.exe than before: your saves were copied to {dest}")

    def clear_cache(self):
        """Empties larp's cache folder (translated shaders, pipelines, unpacked game
        data). Saves and settings are in the data folder and stay."""
        try:
            entries = list(os.scandir(LARP_CACHE))
        except OSError:
            return
        if not entries:
            return
        self.status("Clearing the cache of the larp before this one…", None)
        failed = 0
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path)
                else:
                    os.remove(entry.path)
            except OSError as exc:
                failed += 1
                self.log(f"could not remove {entry.path}: {exc}")
        self.log(f"Another larp.exe than before: its cache in {LARP_CACHE} was cleared"
                 + (f" ({failed} entries could not be removed)." if failed else ".")
                 + " The first start builds the shaders again, which takes a while.")

    def download_ge_proton(self):
        self.status("Looking up the newest GE-Proton…", None)
        req = urllib.request.Request(GE_API, headers={"User-Agent": "larp-launcher",
                                                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            rel = json.load(resp)
        tag = rel["tag_name"]
        dest = os.path.join(PROTON_ROOT, tag)
        if proton_usable(dest):
            return dest
        shutil.rmtree(dest, ignore_errors=True)   # e.g. a wrong-CPU build from before
        assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
        other_arch = ("aarch64", "arm64") if HOST_ARCH != "aarch64" else ("x86_64", "amd64")
        tarballs = [n for n in assets if n.endswith(".tar.gz")
                    and not any(a in n.lower() for a in other_arch)]
        # Prefer the plain "<tag>.tar.gz" (the x86-64 build), then any other match
        tarballs.sort(key=lambda n: (n != f"{tag}.tar.gz", len(n)))
        if not tarballs:
            raise SetupError(f"GE-Proton {tag} has no download for this PC ({HOST_ARCH}).")
        tarball = tarballs[0]
        base = tarball[: -len(".tar.gz")]
        sumfile = f"{base}.sha512sum" if f"{base}.sha512sum" in assets else None
        self.log(f"GE-Proton {tag}: downloading {tarball}")
        os.makedirs(PROTON_ROOT, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=PROTON_ROOT, prefix=".dl-") as tmp:
            tar_path = os.path.join(tmp, tarball)
            self.download(assets[tarball], tar_path, tag)
            if sumfile:
                self.status(f"Checking {tag}…", None)
                sum_path = os.path.join(tmp, sumfile)
                self.download(assets[sumfile], sum_path, f"{tag} checksum")
                with open(sum_path, encoding="ascii", errors="replace") as fh:
                    want = fh.read().split()[0].lower()
                h = hashlib.sha512()
                with open(tar_path, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                if h.hexdigest() != want:
                    raise SetupError(f"{tarball} did not match its checksum; try again.")
            self.status(f"Unpacking {tag}…", None)
            out = os.path.join(tmp, "x")
            os.makedirs(out)
            if shutil.which("tar"):
                if subprocess.run(["tar", "-xzf", tar_path, "-C", out]).returncode != 0:
                    raise SetupError(f"Could not unpack {tarball}.")
            else:
                with tarfile.open(tar_path, "r:gz") as tf:
                    tf.extractall(out, filter="tar")
            inner = [d for d in os.listdir(out) if os.path.isfile(os.path.join(out, d, "proton"))]
            if not inner:
                raise SetupError(f"{tarball} does not contain a Proton.")
            arch = proton_arch(os.path.join(out, inner[0]))
            if arch is not None and arch != HOST_ARCH:
                raise SetupError(f"{tarball} is built for {arch}, this PC is {HOST_ARCH}.")
            os.replace(os.path.join(out, inner[0]), dest)
        self.log(f"GE-Proton installed: {dest}")
        return dest

    def umu_env(self, proton):
        env = dict(os.environ)
        env.update({"GAMEID": "umu-default", "PROTONPATH": proton, "WINEPREFIX": WINEPREFIX})
        return env

    def init_prefix(self, proton):
        if HOST_ARCH != "aarch64":
            stale = os.path.join(HOST_DATA, "umu", "steamrt4-arm64")
            if os.path.isdir(stale):
                self.log(f"Removing the ARM runtime downloaded by mistake: {stale}")
                shutil.rmtree(stale, ignore_errors=True)
        os.makedirs(WINEPREFIX, exist_ok=True)
        if not prefix_ready():
            self.status("Creating the Proton prefix (first time downloads the Steam Linux Runtime)…", None)
            rc = self.run_logged(["umu-run", "cmd", "/c", "exit", "0"], self.umu_env(proton))
            if not prefix_ready():
                raise SetupError(f"Proton could not create its prefix (exit {rc}). See the log below.")

    def install_d3dcompiler(self, proton):
        if d3dcompiler_ready():
            return
        with tempfile.TemporaryDirectory(dir=DATA, prefix=".d3dc-") as tmp:
            cab = os.path.join(tmp, "compiler.cab")
            self.download(D3DC_CAB, cab, "Microsoft d3dcompiler_47")
            self.status("Unpacking d3dcompiler_47.dll…", None)
            rc = subprocess.run(["cabextract", "-q", "-L", "-F", D3DC_MEMBER, "-d", tmp, cab]).returncode
            member = os.path.join(tmp, D3DC_MEMBER)
            if rc != 0 or not os.path.isfile(member):
                raise SetupError("Could not unpack d3dcompiler_47.dll from Microsoft's package.")
            if sha256_of(member) != D3DC_SHA256:
                raise SetupError("d3dcompiler_47.dll did not match its checksum; try again.")
            dll = os.path.join(SYSTEM32, "d3dcompiler_47.dll")
            if os.path.exists(dll) and not os.path.exists(dll + ".wine-builtin"):
                shutil.copy2(dll, dll + ".wine-builtin")
            shutil.copyfile(member, dll)
        self.status("Telling Wine to use Microsoft's d3dcompiler_47.dll…", None)
        self.run_logged(["umu-run", "reg", "add", r"HKCU\Software\Wine\DllOverrides",
                         "/v", "d3dcompiler_47", "/d", "native", "/f"], self.umu_env(proton))
        self.log("Microsoft d3dcompiler_47.dll installed.")

    def link_dlss(self):
        src = os.path.join(PKG_DIR, "bin", "dlss")
        if not os.path.isdir(src):
            return
        os.makedirs(DLSS_DIR, exist_ok=True)
        for name in os.listdir(src):
            dst = os.path.join(DLSS_DIR, name)
            if os.path.lexists(dst):
                os.remove(dst)
            os.symlink(os.path.join(src, name), dst)

    def run_setup(self, proton_choice):
        try:
            os.makedirs(LARP_DATA, exist_ok=True)
            self.status("Step 1 of 4: larp", 0.0)
            self.install_package()
            self.status("Step 2 of 4: Proton", None)
            if proton_choice == DOWNLOAD_NEW or not proton_usable(proton_choice or ""):
                proton_choice = self.download_ge_proton()
            self.status("Step 3 of 4: Proton prefix", None)
            self.init_prefix(proton_choice)
            self.status("Step 4 of 4: Microsoft d3dcompiler_47", None)
            self.install_d3dcompiler(proton_choice)
            self.link_dlss()
        except Exception as exc:  # anything: the window must not stay "busy"
            self.log(f"{type(exc).__name__}: {exc}")
            GLib.idle_add(self.ui.setup_done, None, str(exc) or type(exc).__name__)
            return
        GLib.idle_add(self.ui.setup_done, proton_choice, None)


# ---- the window
def card():
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box.add_css_class("niix-group")
    box.rows = 0
    return box


def heading(text):
    label = Gtk.Label(xalign=0, margin_top=18, margin_start=6)
    label.set_markup(f"<b>{GLib.markup_escape_text(text)}</b>")
    label.add_css_class("heading")
    return label


def add_row(group, icon, title, subtitle, *widgets):
    row = Gtk.Box(spacing=12, margin_top=12, margin_bottom=12)
    if icon:
        img = Gtk.Image.new_from_icon_name(icon)
        img.set_pixel_size(20)
        img.set_valign(Gtk.Align.CENTER)
        row.append(img)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
    text.append(Gtk.Label(label=title, xalign=0, wrap=True))
    sub = Gtk.Label(label=subtitle or "", xalign=0, wrap=True, selectable=False)
    sub.add_css_class("dim-label")
    sub.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    sub.set_visible(bool(subtitle))
    text.append(sub)
    row.append(text)
    for w in widgets:
        w.set_valign(Gtk.Align.CENTER)
        row.append(w)
    if group.rows:
        group.append(Gtk.Separator())
    group.append(row)
    group.rows += 1
    return sub, (row.get_first_child() if icon else None)


def dropdown(choices, current, on_change):
    dd = Gtk.DropDown.new_from_strings([label for label, _v in choices])
    values = [v for _l, v in choices]
    dd.set_selected(values.index(current) if current in values else 0)
    dd.connect("notify::selected", lambda d, _p: on_change(values[d.get_selected()]))
    return dd


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="niiXbox Launcher", default_width=780, default_height=820)
        self.add_css_class("niix")
        self.settings = load_settings()
        self.gpu = detect_gpu()
        self.busy = False
        self.game_proc = None
        self.log_pos = 0
        self.log_timer = 0
        self.find_stop = threading.Event()

        header = Gtk.HeaderBar()
        title = Gtk.Label()
        title.set_markup("<b>niiXbox Launcher</b>")
        header.set_title_widget(title)
        folder_btn = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Open the launcher's data folder")
        folder_btn.add_css_class("flat")
        folder_btn.connect("clicked", lambda _b: self.open_uri(DATA))
        header.pack_end(folder_btn)
        self.set_titlebar(header)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=12, margin_bottom=24,
                       margin_start=18, margin_end=18, halign=Gtk.Align.CENTER)
        page.set_size_request(640, -1)

        intro = Gtk.Label(xalign=0, wrap=True, margin_start=6, margin_end=6)
        intro.set_markup('<span size="x-large" weight="heavy">Larp made Easy</span>')
        intro.add_css_class("page-title")
        page.append(intro)
        hint = Gtk.Label(xalign=0, wrap=True, margin_start=6, margin_end=6,
                         label="Choose the folder with your game files, set up once, then play. "
                               "Everything else is downloaded for you.")
        hint.add_css_class("dim-label")
        page.append(hint)

        # -- The game
        page.append(heading("Game"))
        game = card()
        find_btn = Gtk.Button(label="Find")
        find_btn.set_tooltip_text("Search your home folder and drives for " + GAME_EXE_NAME)
        find_btn.connect("clicked", self.on_find)
        self.find_btn = find_btn
        browse_btn = Gtk.Button(label="Browse…")
        browse_btn.connect("clicked", self.on_browse)
        self.game_sub, self.game_icon = add_row(game, "folder-symbolic", "Game folder", "", find_btn, browse_btn)
        page.append(game)

        # -- Setup
        page.append(heading("Setup"))
        setup = card()
        self.pkg_sub, self.pkg_icon = add_row(setup, "package-x-generic-symbolic", "larp", "")
        self.proton_values = []
        self.proton_dd = Gtk.DropDown.new_from_strings([])
        self.proton_dd.connect("notify::selected", self.on_proton_selected)
        self.proton_sub, self.proton_icon = add_row(setup, "applications-games-symbolic", "Proton", "",
                                                    self.proton_dd)
        self.prefix_sub, self.prefix_icon = add_row(setup, "drive-harddisk-symbolic", "Proton prefix", "")
        self.d3dc_sub, self.d3dc_icon = add_row(setup, "applications-graphics-symbolic",
                                                "Microsoft d3dcompiler_47", "")
        self.gpu_sub, self.gpu_icon = add_row(setup, "video-display-symbolic", "Graphics", "")
        page.append(setup)

        progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6,
                               margin_start=6, margin_end=6)
        self.progress = Gtk.ProgressBar()
        self.progress_label = Gtk.Label(xalign=0, wrap=True)
        self.progress_label.add_css_class("dim-label")
        progress_box.append(self.progress)
        progress_box.append(self.progress_label)
        self.progress_box = progress_box
        progress_box.set_visible(False)
        page.append(progress_box)

        # -- Options
        page.append(heading("Options"))
        opts = card()
        add_row(opts, None, "Console", "What the game sees. Series S uses less video memory.",
                dropdown(CONSOLES, self.settings["console"], lambda v: self.set_opt("console", v)))
        add_row(opts, None, "Frame rate", "The game's target. Overrides the cap in the F10 menu.",
                dropdown(FRAME_RATES, self.settings["frame_rate"], lambda v: self.set_opt("frame_rate", v)))
        add_row(opts, None, "Upscaler", "Automatic picks DLSS on NVIDIA, FSR on AMD. Change it live with F10.",
                dropdown(UPSCALERS, self.settings["upscaler"], lambda v: self.set_opt("upscaler", v)))
        add_row(opts, None, "Upscaler quality",
                "How sharp the picture is: Native renders every pixel, Performance half of each "
                "side. Lower it if the game runs slowly.",
                dropdown(UPSCALER_MODES, self.settings["upscaler_mode"],
                         lambda v: self.set_opt("upscaler_mode", v)))
        add_row(opts, None, "Streaming budget",
                "Lower it if the VRAM row in the F9 panel is full; textures get less detailed.",
                dropdown(BUDGETS, self.settings["stream_budget"], lambda v: self.set_opt("stream_budget", v)))
        add_row(opts, None, "Button prompts",
                "The symbols the game shows. Automatic follows the device you used last: keyboard keys "
                "(the ones bound in F10 → Controls) or controller buttons.",
                dropdown(PROMPTS, self.settings["prompts"], lambda v: self.set_opt("prompts", v)))
        sw_border = Gtk.Switch(active=self.settings["borderless"])
        sw_border.connect("notify::active", lambda s, _p: self.set_opt("borderless", s.get_active()))
        add_row(opts, None, "Borderless fullscreen", "Alt+Enter switches in the game.", sw_border)
        sw_intro = Gtk.Switch(active=self.settings["intro"])
        sw_intro.connect("notify::active", lambda s, _p: self.set_opt("intro", s.get_active()))
        add_row(opts, None, "Play the intro videos", None, sw_intro)
        sw_host = Gtk.Switch(active=self.settings["system_driver"])
        sw_host.connect("notify::active", lambda s, _p: self.set_opt("system_driver", s.get_active()))
        add_row(opts, None, "Use the system's graphics driver",
                "Starts the game outside the sandbox, with your system's Mesa instead of Flatpak's "
                "older one. Needs umu-launcher on the system.", sw_host)
        page.append(opts)

        note = Gtk.Label(xalign=0, wrap=True, margin_top=6, margin_start=6, margin_end=6,
                         label="In the game: F9 performance panel, F10 settings menu, F7 first-person view. "
                               "The first start compiles shaders and is slow; later starts use the cache.")
        note.add_css_class("dim-label")
        page.append(note)

        # -- Log
        expander = Gtk.Expander(label="Log", margin_top=12)
        self.log_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                     wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.log_view.set_left_margin(12)
        self.log_view.set_right_margin(12)
        self.log_view.set_top_margin(8)
        self.log_view.set_bottom_margin(8)
        log_scroll = Gtk.ScrolledWindow(min_content_height=220, vexpand=False)
        log_scroll.add_css_class("framed")
        log_scroll.set_child(self.log_view)
        self.log_scroll = log_scroll
        expander.set_child(log_scroll)
        self.expander = expander
        page.append(expander)

        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(page)

        # -- Bottom bar
        bar = Gtk.Box(spacing=12, margin_top=12, margin_bottom=12, margin_start=18, margin_end=18)
        self.bar_label = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self.bar_label.add_css_class("dim-label")
        self.setup_btn = Gtk.Button(label="Set up")
        self.setup_btn.connect("clicked", self.on_setup)
        self.play_btn = Gtk.Button(label="Play")
        self.play_btn.add_css_class("suggested-action")
        self.play_btn.set_size_request(140, -1)
        self.play_btn.connect("clicked", self.on_play)
        bar.append(self.bar_label)
        bar.append(self.setup_btn)
        bar.append(self.play_btn)
        bar_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        bar_wrap.add_css_class("bar-bottom")
        bar_wrap.append(bar)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.append(scroller)
        root.append(bar_wrap)
        self.set_child(root)

        self.connect("close-request", self.on_close)
        self.refresh()

    # -- state shown
    def set_status(self, icon_widget, ok):
        if icon_widget is None:
            return
        icon_widget.set_from_icon_name("object-select-symbolic" if ok else "dialog-warning-symbolic")
        if ok:
            icon_widget.add_css_class("accent")
            icon_widget.remove_css_class("warning")
        else:
            icon_widget.add_css_class("warning")
            icon_widget.remove_css_class("accent")

    def reload_protons(self):
        found = find_protons()
        labels = [label for label, _p in found] + ["Download the newest GE-Proton"]
        self.proton_values = [p for _l, p in found] + [DOWNLOAD_NEW]
        current = self.settings["proton"]
        self.proton_dd.handler_block_by_func(self.on_proton_selected)
        self.proton_dd.set_model(Gtk.StringList.new(labels))
        if current in self.proton_values:
            self.proton_dd.set_selected(self.proton_values.index(current))
        else:
            # Prefer one we downloaded, then GE-Proton anywhere, then the first
            pick = next((i for i, (_l, p) in enumerate(found) if p.startswith(PROTON_ROOT)), None)
            if pick is None:
                pick = next((i for i, (l, _p) in enumerate(found) if "GE-Proton" in l), None)
            self.proton_dd.set_selected(pick if pick is not None else len(self.proton_values) - 1)
            self.settings["proton"] = self.proton_values[self.proton_dd.get_selected()]
        self.proton_dd.handler_unblock_by_func(self.on_proton_selected)

    def proton_path(self):
        p = self.settings["proton"]
        return p if p and p != DOWNLOAD_NEW and proton_usable(p) else None

    def refresh(self):
        exe = resolve_game(self.settings["game_exe"])
        if exe:
            self.game_sub.set_label(os.path.dirname(exe))
        elif self.settings["game_exe"]:
            self.game_sub.set_label(f"No {GAME_EXE_NAME} in {self.settings['game_exe']}")
        else:
            self.game_sub.set_label(f"Not chosen yet: the folder with {GAME_EXE_NAME}")
        self.game_sub.set_visible(True)
        self.set_status(self.game_icon, bool(exe))

        ok_pkg = package_current()
        ver = package_version(BUNDLED_PKG) or "missing"
        self.pkg_sub.set_label(f"{ver}, ready" if ok_pkg else f"{ver}, will be set up")
        self.pkg_sub.set_visible(True)
        self.set_status(self.pkg_icon, ok_pkg)

        self.reload_protons()
        proton = self.proton_path()
        self.proton_sub.set_label("Ready" if proton else "Will be downloaded (about 500 MB)")
        self.proton_sub.set_visible(True)
        self.set_status(self.proton_icon, bool(proton))

        ok_prefix = prefix_ready()
        self.prefix_sub.set_label("Ready" if ok_prefix else
                                  "Will be created (the first time also fetches the Steam Linux Runtime)")
        self.prefix_sub.set_visible(True)
        self.set_status(self.prefix_icon, ok_prefix)

        ok_d3dc = ok_prefix and d3dcompiler_ready()
        self.d3dc_sub.set_label("Installed" if ok_d3dc else
                                "Will be installed. Without it the world renders black.")
        self.d3dc_sub.set_visible(True)
        self.set_status(self.d3dc_icon, ok_d3dc)

        gpu_text = {"nvidia": "NVIDIA: DLSS, frame generation and Reflex (the matching Flatpak NVIDIA "
                              "driver comes with flatpak update)",
                    "amd": "AMD (RADV): FSR upscaling and frame generation",
                    "unknown": "No NVIDIA or AMD card found; larp may not run"}[self.gpu]
        self.gpu_sub.set_label(gpu_text)
        self.gpu_sub.set_visible(True)
        self.set_status(self.gpu_icon, self.gpu != "unknown")

        ready = ok_pkg and proton is not None and ok_prefix and ok_d3dc
        self.setup_btn.set_label("Set up again" if ready else "Set up")
        self.setup_btn.remove_css_class("suggested-action")
        if not ready and exe:
            self.setup_btn.add_css_class("suggested-action")
        running = self.game_proc is not None
        self.play_btn.set_label("Stop" if running else "Play")
        self.play_btn.set_sensitive(running or (ready and bool(exe) and not self.busy))
        self.setup_btn.set_sensitive(not self.busy and not running)
        self.proton_dd.set_sensitive(not self.busy and not running)
        if running:
            self.bar_label.set_label("The game is running.")
        elif self.busy:
            self.bar_label.set_label("Setting up…")
        elif not exe:
            self.bar_label.set_label("Choose your game folder first.")
        elif not ready:
            self.bar_label.set_label("Set up once, then play.")
        else:
            self.bar_label.set_label("Ready to play.")

    def set_opt(self, key, value):
        self.settings[key] = value
        save_settings(self.settings)

    # -- the game folder
    def on_browse(self, _btn):
        dialog = Gtk.FileDialog(title=f"The folder with {GAME_EXE_NAME}", modal=True)
        start = self.settings["game_exe"]
        if start and os.path.isdir(start):
            dialog.set_initial_folder(Gio.File.new_for_path(start))
        dialog.select_folder(self, None, self.on_folder_chosen)

    def on_folder_chosen(self, dialog, result):
        try:
            gfile = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path() if gfile else None
        if not path:
            return
        if path.startswith("/run/user/") and "/doc/" in path:
            self.show_error("That folder can't be opened from here",
                            "Put the game in your home folder, on a drive under /run/media or in /mnt.")
            return
        self.use_game(path)

    def use_game(self, path):
        exe = resolve_game(path)
        self.settings["game_exe"] = os.path.dirname(exe) if exe else path
        save_settings(self.settings)
        if not exe:
            self.show_error(f"No {GAME_EXE_NAME} here",
                            f"{path}\n\nChoose the folder that holds {GAME_EXE_NAME} "
                            "and the game's archive files.")
        self.refresh()

    def on_find(self, _btn):
        if not self.find_btn.get_sensitive():
            return
        self.find_btn.set_sensitive(False)
        self.find_btn.set_label("Searching…")
        self.find_stop.clear()

        def work():
            found = find_games(self.find_stop)
            GLib.idle_add(self.found_games, found)
        threading.Thread(target=work, daemon=True).start()

    def found_games(self, found):
        self.find_btn.set_sensitive(True)
        self.find_btn.set_label("Find")
        if not found:
            self.show_error("No game found",
                            f"No {GAME_EXE_NAME} in your home folder, /run/media or /mnt "
                            "(5 folders deep). Use Browse… to pick it.")
        elif len(found) == 1:
            self.use_game(os.path.dirname(found[0]))
        else:
            self.choose_game(found)
        return False

    def choose_game(self, found):
        win = Gtk.Window(title="Which game folder?", transient_for=self, modal=True,
                         default_width=560, default_height=360)
        win.add_css_class("niix")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=18, margin_bottom=18,
                      margin_start=18, margin_end=18)
        box.append(Gtk.Label(label="More than one copy was found:", xalign=0))
        lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        for exe in found:
            lst.append(Gtk.Label(label=os.path.dirname(exe), xalign=0, wrap=True))
        lst.select_row(lst.get_row_at_index(0))
        sc = Gtk.ScrolledWindow(vexpand=True)
        sc.add_css_class("framed")
        sc.set_child(lst)
        box.append(sc)
        btns = Gtk.Box(spacing=12, halign=Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: win.close())
        use = Gtk.Button(label="Use this one")
        use.add_css_class("suggested-action")

        def pick(_b):
            row = lst.get_selected_row()
            if row is not None:
                self.use_game(os.path.dirname(found[row.get_index()]))
            win.close()
        use.connect("clicked", pick)
        btns.append(cancel)
        btns.append(use)
        box.append(btns)
        win.set_child(box)
        win.present()

    # -- setup
    def on_proton_selected(self, dd, _p):
        i = dd.get_selected()
        if 0 <= i < len(self.proton_values):
            self.set_opt("proton", self.proton_values[i])
            self.refresh()

    def on_setup(self, _btn):
        if self.busy:
            return
        self.busy = True
        self.progress_box.set_visible(True)
        self.expander.set_expanded(True)
        self.refresh()
        choice = self.settings["proton"] or DOWNLOAD_NEW
        threading.Thread(target=Worker(self).run_setup, args=(choice,), daemon=True).start()

    def set_progress(self, text, fraction):
        self.progress_label.set_label(text)
        if fraction is None:
            self.progress.pulse()
        else:
            self.progress.set_fraction(max(0.0, min(1.0, fraction)))
        return False

    def setup_done(self, proton, error):
        self.busy = False
        if error:
            self.progress_label.set_label("Setup stopped: " + error)
            self.append_log("error: " + error)
            self.show_error("Setup stopped", error)
        else:
            self.settings["proton"] = proton
            save_settings(self.settings)
            self.progress.set_fraction(1.0)
            self.progress_label.set_label("All set.")
        self.refresh()
        return False

    # -- the log
    def append_log(self, text):
        text = ANSI_COLOURS.sub("", text)
        buf = self.log_view.get_buffer()
        buf.insert(buf.get_end_iter(), text + "\n")
        if buf.get_line_count() > 4000:
            start = buf.get_start_iter()
            buf.delete(start, buf.get_iter_at_line(buf.get_line_count() - 3000)[1])
        adj = self.log_scroll.get_vadjustment()
        GLib.idle_add(lambda: adj.set_value(adj.get_upper()) and False)
        return False

    def tail_log(self):
        try:
            with open(PLAY_LOG, "rb") as fh:
                if os.fstat(fh.fileno()).st_size < self.log_pos:
                    self.log_pos = 0        # written anew since the last look
                fh.seek(self.log_pos)
                data = fh.read()
                self.log_pos = fh.tell()
        except OSError:
            data = b""
        if data:
            self.append_log(data.decode("utf-8", "replace").replace("\r", "").rstrip("\n"))
        return self.game_proc is not None

    # -- play
    def on_play(self, _btn):
        if self.game_proc is not None:
            self.stop_game()
            return
        exe = resolve_game(self.settings["game_exe"])
        proton = self.proton_path()
        if not exe or not proton:
            return
        s = self.settings
        env = dict(os.environ)
        env.update({
            "PROTONPATH": proton,
            "GAMEID": "umu-default",
            "LARP_LINUX_CONFIG": "/dev/null",
            "LARP_LINUX_CACHE": LARP_CACHE,
            "LARP_LINUX_GPU": self.gpu if self.gpu != "unknown" else "auto",
            "LARP_FRAME_RATE": s["frame_rate"],
            "LARP_UPSCALER_SCALE": s["upscaler_mode"],
            "LARP_PROMPTS": s["prompts"] if s["prompts"] in dict((v, k) for k, v in PROMPTS) else "auto",
            "WINEDLLOVERRIDES": "d3dcompiler_47=n;dxgi=n,b",
        })
        if s["borderless"]:
            env["LARP_DISPLAY_MODE"] = "borderless"
        upscaler = s["upscaler"]
        if upscaler == "fsr" or (upscaler == "auto" and self.gpu == "amd"):
            env["LARP_FSR_PATH"] = wine_path(os.path.join(PKG_DIR, "bin", "fsr"))
            if upscaler == "fsr":
                env["LARP_UPSCALER"] = "fsr"
        elif upscaler == "dlss":
            env["LARP_UPSCALER"] = "dlss"
        larp_args = []
        if s["console"] == "series-s":
            larp_args += ["--console", "series-s"]
        if s["stream_budget"] != "default":
            larp_args += ["--stream-budget", s["stream_budget"]]
        if not s["intro"]:
            larp_args += ["--", "-skipToIIS"]
        argv = ["bash", os.path.join(PKG_DIR, "linux", "run.sh"), "--no-tail", exe]
        if larp_args:
            argv += ["--"] + larp_args

        self.expander.set_expanded(True)
        self.game_on_host = False
        if s["system_driver"]:
            problem = host_problem(exe)
            if problem:
                self.show_error("The system's graphics driver can't be used",
                                f"{problem[0].upper()}{problem[1:]}.\n\nFlatpak's own graphics driver is older "
                                "and can hang the graphics card in this game. To play with it all the same, "
                                "switch off \"Use the system's graphics driver\" in the options.")
                self.append_log(f"[not started: {problem}]")
                return
            # On the host the folders are not the sandbox's: name them (the prefix too)
            env.update({"LARP_LINUX_DATA": LARP_DATA, "LARP_LINUX_CACHE": LARP_CACHE, "WINEPREFIX": WINEPREFIX})
            self.append_log("[on the host, with the system's graphics driver]")
            self.append_log("$ " + " ".join(argv))
            argv = host_argv(argv, env, PKG_DIR)
            self.game_on_host = True
        else:
            self.append_log("[in the sandbox, with Flatpak's graphics driver]")
            self.append_log("$ " + " ".join(argv))
        try:
            self.game_proc = subprocess.Popen(argv, env=env, cwd=PKG_DIR, stdout=subprocess.PIPE,
                                              stderr=subprocess.STDOUT, text=True, errors="replace",
                                              start_new_session=True)
        except OSError as exc:
            self.show_error("The game could not start", str(exc))
            return
        self.log_pos = 0
        threading.Thread(target=self.watch_game, args=(self.game_proc,), daemon=True).start()
        self.log_timer = GLib.timeout_add(500, self.tail_log)
        self.refresh()

    def watch_game(self, proc):
        for line in proc.stdout:
            GLib.idle_add(self.append_log, line.rstrip("\n"))
        rc = proc.wait()
        GLib.idle_add(self.game_ended, rc)

    def game_ended(self, rc):
        self.tail_log()
        self.game_proc = None
        self.append_log(f"[the game ended, exit {rc}] full log: {PLAY_LOG}")
        self.refresh()
        if rc not in (0, -signal.SIGTERM, -signal.SIGKILL):
            self.bar_label.set_label(f"The game stopped with code {rc}. See the log below.")
        return False

    def stop_game(self):
        proc = self.game_proc
        if proc is None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        # Wine's own processes: ask the prefix's wineserver to end them all
        proton = self.proton_path()
        if proton:
            env = dict(os.environ, GAMEID="umu-default", PROTONPATH=proton, WINEPREFIX=WINEPREFIX,
                       UMU_RUNTIME_UPDATE="0")
            argv = ["umu-run", "wineboot", "-k"]
            if getattr(self, "game_on_host", False):
                # (the host's wineserver is not reachable from the sandbox)
                argv = host_argv(argv, {k: env[k] for k in HOST_ENV_KEYS if k in env})
            try:
                subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass

    # -- other
    def show_error(self, title, text):
        dlg = Gtk.AlertDialog(message=title, detail=text, buttons=["OK"], modal=True)
        dlg.show(self)

    def open_uri(self, path):
        os.makedirs(path, exist_ok=True)
        Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(self, None, None)

    def on_close(self, _w):
        self.find_stop.set()
        if self.game_proc is not None:
            self.stop_game()
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        display = Gdk.Display.get_default()
        if display is None:
            return
        # niix-theme's per-user colours (accent, your glass setting), then
        # niixaOS's look.css (live from the system, else the bundled copy)
        for css in (os.path.join(HOME, ".config", "gtk-4.0", "niixaos.css"),
                    HOST_LOOK_CSS if os.path.isfile(HOST_LOOK_CSS) else BUNDLED_LOOK_CSS):
            if os.path.isfile(css):
                provider = Gtk.CssProvider()
                try:
                    provider.load_from_path(css)
                except GLib.Error:
                    continue
                Gtk.StyleContext.add_provider_for_display(display, provider,
                                                          Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # niixaOS is dark
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)

    def do_activate(self):
        win = self.props.active_window or Window(self)
        win.present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
