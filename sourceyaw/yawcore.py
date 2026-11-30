"""Everything the app does that is not GUI: settings, yaws.cfg, crosshair images.

Two games are supported. Counter-Strike: Source shows the crosshair colour
through KROSSHAIR (below). Momentum Mod has its own crosshair colour cvar, so
each yawspeed's bind just runs a tiny cfg that sets it; nothing else is needed.

For CS:S the pieces fit together like this:
  - the game runs yaws.cfg (autoexec has `exec yaws.cfg`). Pressing the cycle
    key sets the next cl_yawspeed, plays its sound and echoes YAW_<speed>.
  - `con_logfile yaw.log` copies the console into cstrike/yaw.log.
  - crosshair_watch.py gets the YAW_<speed> echoes from the movekit session
    reading that log, and copies crosshairs/YAW_<speed>.png over
    ~/.config/sourceyaw/current.png. The game runs with KROSSHAIR_IMG pointing at
    that file, and the KROSSHAIR Vulkan layer reloads it inside the game's own
    frames (no compositor overlay, so no stutter).
  - launch-hook.sh, run by the Steam launch option movekit-run, runs `yawcore.py --apply`,
    sets KROSSHAIR=1 and KROSSHAIR_IMG for the game, and runs crosshair_watch.py for
    as long as the game runs. The app only edits settings.
"""

import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

# movekit (code shared by the movement tools): next to this file in an installed copy (install.sh
# copies it), one folder up in the repo. Only that folder goes on the path, never ~/.local/share.
_HERE = Path(__file__).resolve().parent
if not (_HERE / "movekit").is_dir() and (_HERE.parent / "movekit").is_dir():
    sys.path.insert(1, str(_HERE.parent))
# after the path above
from movekit import (
    bindnames,
    binds,
    cfgblock,
    files,
    launchopt,
    maps,
    paths,
    sounds,
    steam,
)
from movekit import games as kit_games
from movekit import keys as kit_keys

VERSION = "1.16.0"

HOME = Path.home()
# where the app is installed (or the source checkout it runs from)
HERE = Path(__file__).resolve().parent
XDG_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
XDG_DATA = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share"))
# on Windows %APPDATA%\sourceyaw, the folder module.json's "config:sourceyaw" names (movekit/paths.py)
CONFIG_DIR = paths.config_dir("sourceyaw") if sys.platform == "win32" else XDG_CONFIG / "sourceyaw"
# the app was called CS:S Yaw before 1.2.0; its folders and markers are still recognised
OLD_CONFIG_DIR = XDG_CONFIG / "css-yaw"
SETTINGS = CONFIG_DIR / "settings.json"
CROSSHAIRS = CONFIG_DIR / "crosshairs"
# what the game shows: launch-hook.sh passes it to KROSSHAIR as KROSSHAIR_IMG
CURRENT = CONFIG_DIR / "current.png"
BUILTIN = CONFIG_DIR / "plain-cross.png"
WATCH_ENV = CONFIG_DIR / "watch.env"
# mode_watch.py writes the settings stamp (SETTINGS' st_mtime_ns) it has read and put the here file
# on: Apply waits for it before it runs exec yaws in the game (netcon.py)
WATCH_READ = CONFIG_DIR / "watch.read"
# the launch option: movekit-run (movekit/launch.py), which install.sh links into ~/.local/bin
RUNNER = "movekit-run"
# names from before movekit-run that run Source Yaw too (install.sh keeps them as links, so old
# launch options work): sourceyaw-run, css-yaw-run (before 1.2.0), yaw-run (the full-path form)
OLD_RUNNERS = ("sourceyaw-run", "css-yaw-run", "yaw-run")
BIN_DIR = paths.bin_dir()

CM_DIR = XDG_CONFIG / "crosshair-maker"

# KROSSHAIR, offered as an opt-in download; pinned to the release this was tested with
KROSSHAIR_VERSION = "0.2.5"
KROSSHAIR_URL = ("https://github.com/noahlyk/krosshair/releases/download/"
                 f"v{KROSSHAIR_VERSION}/krosshair-linux-x86_64.tar.gz")
KROSSHAIR_SHA256 = "4f3c8258eb1abb6b6e4b15c55afddbba09296736473206c281e194f094617eef"
KROSSHAIR_LAYER = "VK_LAYER_KROSSHAIR_overlay"
# our own copy lives here; install.sh --uninstall removes both
KROSSHAIR_DIR = XDG_DATA / "sourceyaw/krosshair"
KROSSHAIR_JSON = XDG_DATA / "vulkan/implicit_layer.d/sourceyaw-krosshair.json"

# colors: "krosshair" = KROSSHAIR image swapped by the watcher (CS:S has no crosshair
# without a weapon); "cvar" = the game's own cl_crosshair_color, set from yaws.cfg.
# process: the Linux process name, from movekit.games (sound VPKs live there too).
GAMES = {
    "css": {"name": "Counter-Strike: Source", "short": "CS:S", "colors": "krosshair",
            "process": kit_games.CSS.process},
    "momentum": {"name": "Momentum Mod", "short": "Momentum Mod", "colors": "cvar",
                 "process": kit_games.MOMENTUM.process},
}
# no crosshair colour for CS:S on Windows: KROSSHAIR is a Linux Vulkan layer (Phase 12). Momentum's
# cvar colour is only cfg files, so it works there too (1.14.0; Phase 12 had left it out)
WINDOWS = sys.platform == "win32"
if WINDOWS:
    GAMES["css"]["colors"] = None
# first line of every yaws.cfg the app writes; anything else is the user's own file
YAWS_HEADER = "// Written by Source Yaw."
YAWS_HEADERS = (YAWS_HEADER, "// Written by CS:S Yaw.")
BACKUP = ".bak-sourceyaw"
BACKUPS = (BACKUP, ".bak-css-yaw")
# Momentum: one small cfg per yawspeed that sets the crosshair colour (an alias
# can't hold the quotes cl_crosshair_color "R G B A" needs, but a cfg can)
COLOR_DIR = "yaws_colors"
# bhop and surf lists (1.9.0). A profile with a "surf" list has two cycles. The mode key runs
# MODE_ALIAS, which switches to the other list at once. With auto_mode the cycle key runs
# PRESS_ALIAS: it first execs AUTO_CFG (normally empty), then cycles. When a map of the other mode
# loads, mode_watch.py writes that mode's arm alias into AUTO_CFG, so the next press starts that
# list. Every switch echoes MODE_TOKENS[mode]; the surf list echoes SURF_PREFIX tokens.
# A game that runs cfg/<gamemode>.cfg on map load (movekit.games mode_cfgs: Momentum) switches at
# once instead: apply() puts LOAD_ALIAS + mode into the cfgs of the gamemodes map_modes names, and
# that alias switches only when the game is on the other list (no press, so the next press cycles).
# load_switch (on by default) turns that off, back to the press-time switch; load_sound plays the
# start yawspeed's sound on a map-load switch (on by default).
MODES = ("bhop", "surf")
MODE_TOKENS = {"bhop": "SY_MODE_BHOP", "surf": "SY_MODE_SURF"}
SURF_PREFIX = "YAWSURF_"
MODE_ALIAS = "sourceyaw_mode"
PRESS_ALIAS = "sourceyaw_press"
AUTO_CFG = "sourceyaw_auto"
# a profile with maps where the game runs gamemode cfgs (1.15.0): the gamemode block execs MAPLOAD_CFG
# before LOAD_ALIAS + mode, and mode_watch.py writes it on each map load (it sees the map before the
# gamemode cfg runs): that map's profile, `sy_pstate_<id>; sy_lif_<mode>`, or nothing. sy_lif_<mode>
# restarts the list in place when the game is on it; else the load alias that follows starts it.
MAPLOAD_CFG = "sourceyaw_mapload"
# the press runs AUTO_CFG before cycling (PRESS_ALIAS). Apply ends yaws.cfg with `alias sy_loaded
# sy_is_<hash of yaws.cfg>` and starts AUTO_CFG with rerun_guard(hash): while the game still has a
# yaws.cfg from before that Apply, the next press runs `exec yaws` once, then cycles. Each guard sets
# its sy_is_ back to sy_none after the check, so an older guard's alias can't pass for the new one.
LOADED_ALIAS = "sy_loaded"
# with both lists and the watcher on, yaws.cfg ends with `exec HERE_CFG`: mode_watch.py keeps it on the
# loaded map's list and profile, so running yaws.cfg on a surf map doesn't leave you on the bhop list
HERE_CFG = "sourceyaw_here"
LOAD_ALIAS = "sourceyaw_load_"
# off a map the here file runs MENU_ALIAS + the last list played: its start yawspeed, never a sound
MENU_ALIAS = "sy_menu_"
CFG_TOOL = "sourceyaw"  # its cfgblock name in autoexec.cfg and the gamemode cfgs
DEFAULT_MAP_MODES = {"bhop_": "bhop", "surf_": "surf"}
# commands Source Yaw binds keys to; a key bound to one of them in config.cfg is ours
# (the strafe trainer's sourceyaw_offsets left with it in Phase 13: its own module binds and unbinds it)
OWN_COMMANDS = ("yaw_cycle", PRESS_ALIAS, MODE_ALIAS)
# null turnbinds (1.13.0, off by default): with "null_turns" on, yaws.cfg binds the keys config.cfg
# has on +left/+right to these aliases. Holding both turn keys then turns toward the one pressed last,
# and letting it go turns back to the one still held. The game writes the new binds into config.cfg,
# so keys are found by either name; with the option off (or on uninstall) nulled keys go back to plain.
# Both keys hold +left, and the sign of cl_yawspeed picks the direction: a key can only let go of
# its own +left, because Momentum gives the +/- commands an alias runs the code of the key that ran
# it (kbutton_t frees a slot only for the code that took it), so a -left from the other key does
# nothing there. Each key also gives its own code (TURN_CODES), which Source 2013 (CS:S) goes by.
# The sign flips with multvar, so a yawspeed set by hand (a toggle bind, the console) is kept; the
# yawspeed aliases flip their new value too while a right turn is on. Both keys up: positive again.
# Not in OWN_COMMANDS: apply() unbinds keys bound to those.
TURNS = {"+left": "+sy_left", "+right": "+sy_right"}
TURN_CODES = {"+left": 9001, "+right": 9002}
# picked turn keys (1.16.0): with null turnbinds on, a key picked here takes that turn over from the
# keys config.cfg has on it, which are unbound; "" keeps config.cfg's keys (turn_plan)
TURN_SETTINGS = {"+left": "turn_left", "+right": "turn_right"}

# short UI sounds to offer (movekit.sounds); the app only lists the ones this game install has
SOUNDS = sounds.SOUNDS

# key names the Source engine accepts in `bind`
VALID_KEYS = bindnames.VALID  # in movekit since Phase 13, shared with the strafe trainer

DEFAULTS = {
    "key": "q",
    "crosshair": True,
    # "crosshair-maker", "builtin" or a path to a PNG
    "base": "crosshair-maker",
    # index into entries of the yawspeed the game starts on
    "start": 0,
    "entries": [
        {"speed": 90, "color": None, "sound": "buttons/blip1"},
        {"speed": 210, "color": "#ff00ff", "sound": "buttons/button17"},
    ],
}


def fmt_speed(value):
    """210.0 -> '210', 293.95350 -> '293.9535'. Used for both the cvar and the token."""
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    return text or "0"


def token(value, surf=False):
    return f"{SURF_PREFIX if surf else 'YAW_'}{fmt_speed(value)}"


prefix_value = maps.prefix_value  # in movekit since Phase 13, shared with the strafe trainer


def surf_on(data):
    """Both lists in game: a surf list is saved and "separate" is on."""
    return bool(data.get("surf")) and bool(data.get("separate", True))


def active_mode(data):
    """With one list in game: the list it uses. The other one stays saved, unused."""
    return "surf" if data.get("active") == "surf" and data.get("surf") else "bhop"


def saved_lists(data):
    """Every saved {entries, start}: the bhop list (the profile's own entries), the surf list, then
    the one list."""
    return [data] + [data[k] for k in ("surf", "single") if data.get(k)]


# the list in game while "separate" is off: one of its own ("single", 1.15.0), the bhop and surf
# lists stay as they are. Settings from before it start it as a copy of the list in game then.
SINGLE_KEYS = ("entries", "start", "maps", "sets")  # not "name": the one list has its own
SINGLE_NAME = "main"  # the one list's profile name (PROFILE_CMD + it) when it has none


def single_list(data):
    """The one list: data["single"], else a copy of the list "active" picks (settings before 1.15.0)."""
    if data.get("single"):
        return data["single"]
    old = data if active_mode(data) == "bhop" else data["surf"]
    return json.loads(json.dumps({k: old[k] for k in SINGLE_KEYS if k in old}))


def mode_lists(data):
    """[(mode, letter, {entries, start}, surf_tokens)] of the lists in game. Both: the bhop list,
    then the surf list; letter names their aliases and colour cfgs (yaw_b1, b1.cfg). One: the
    one list (single_list), as 1.8.0 wrote it (c1.cfg, YAW_ tokens)."""
    if surf_on(data):
        return [("bhop", "b", data, False), ("surf", "s", data["surf"], True)]
    # the mode stays the saved "active" one, so yaws.cfg is as before 1.15.0 for the same yawspeeds
    return [(active_mode(data), "c", single_list(data), False)]


def auto_on(data):
    return surf_on(data) and bool(data.get("auto_mode", True))


def mode_key_of(data):
    """The key that switches between the lists, or "" when there is none."""
    key = data.get("mode_key") or ""
    if not surf_on(data) or key.lower() == data["key"].lower():
        return ""
    return key


def map_mode(data, name):
    """"bhop" or "surf" for map `name` by its prefix, or None."""
    return prefix_value(name, data.get("map_modes") or DEFAULT_MAP_MODES)


# ---------------------------------------------------------------- yawspeed profiles (1.15.0)
# A list can hold more than one profile: a named set of yawspeeds. The profile picked in the hub
# stays in place as the list's own entries/start, with its "name" and "maps"; the others are in
# the list's "sets" as {name, entries, start, maps}. With no "sets" yaws.cfg is as before.
# With any list in game holding sets, every profile is in game: its yawspeeds get aliases of
# their own, the console command PROFILE_CMD + name switches to it, and each mode keeps
# pointers to its current profile (sy_<mode>_start, sy_<mode>_quiet, sy_<mode>_mine), so the
# mode key, arms and map-load switches land on that profile. "maps" are map name prefixes: on a
# matching map mode_watch.py writes the profile's arm (sourceyaw_arm_set_<id>) into AUTO_CFG, so
# the next press starts it; where the map-load switch runs, it switches as the map loads (MAPLOAD_CFG).
# A profile's own arm is sy_noop while it is the current one.
PROFILE_CMD = "yawset_"
PROFILE_NAME = re.compile(r"^[a-z0-9_]{1,24}$")
SET_ARM = "sourceyaw_arm_set_"


def list_name(lst, mode):
    return lst.get("name") or mode


def has_sets(data):
    """Whether a list in game holds more than one profile."""
    return any(lst.get("sets") for _, _, lst, _ in mode_lists(data))


def profiles(data):
    """[{mode, id, alias, color, name, list, surf, picked}] of every profile in game, picked one of
    each list first. id names its state aliases; yawspeed i is alias yaw_<alias><i>, colour cfg
    <color><i>. The picked one keeps the names yaws.cfg gave its list before (yaw_set/c with one
    list, yaw_b/b and yaw_s/s with two)."""
    out = []
    for mode, letter, lst, surf in mode_lists(data):
        alias = "set" if letter == "c" else letter
        out.append({"mode": mode, "id": letter, "alias": alias, "color": letter,
                    "name": list_name(lst, SINGLE_NAME if letter == "c" else mode), "list": lst,
                    "surf": surf, "picked": True})
        for k, other in enumerate(lst.get("sets") or [], 1):
            pid = f"{letter}p{k}"
            out.append({"mode": mode, "id": pid, "alias": pid + "_", "color": pid + "_",
                        "name": other["name"], "list": other, "surf": surf, "picked": False})
    return out


def any_profile_maps(data):
    """Whether a profile of any saved list, in game or not, has map prefixes."""
    for lst in (data, data.get("surf"), data.get("single")):
        if lst and (lst.get("maps") or any(s.get("maps") for s in lst.get("sets") or [])):
            return True
    return False


def map_rules(data):
    """[(map prefix, profile id, mode)] of the profiles in game, longest prefix first; none while
    no list in game has a second profile (no arm aliases then), or with "profile by map"
    (profile_auto) off: the maps stay saved, unused."""
    if not has_sets(data) or not data.get("profile_auto", True):
        return []
    rules = [(prefix.lower(), p["id"], p["mode"]) for p in profiles(data)
             for prefix in p["list"].get("maps") or [] if prefix]
    return sorted(rules, key=lambda r: -len(r[0]))


def rerun_guard(gen):
    """AUTO_CFG's first lines after an Apply that wrote yaws.cfg `gen` (see LOADED_ALIAS)."""
    return ('alias sy_none ""\nalias sy_fresh "exec yaws"\n'
            f'alias sy_is_{gen} "alias sy_fresh sy_none"\n{LOADED_ALIAS}\nalias sy_is_{gen} sy_none\nsy_fresh\n')


def watch_on(data):
    """Whether the cycle key goes through AUTO_CFG and mode_watch.py runs: auto by map prefix,
    or a profile with maps."""
    return auto_on(data) or bool(map_rules(data))


def mapload_on(data, game):
    """Whether profiles switch as a map loads (MAPLOAD_CFG): profile maps, and gamemode cfgs that
    run the map-load switch."""
    return bool(map_rules(data)) and bool(mode_cfg_lists(data, game))


def watch_plan(data, game=None):
    """What mode_watch.py needs: map_modes (empty unless auto by prefix is on), the profile rules,
    each mode's picked profile id, and whether it writes MAPLOAD_CFG (needs `game`)."""
    return {"map_modes": (data.get("map_modes") or dict(DEFAULT_MAP_MODES)) if auto_on(data) else {},
            "rules": map_rules(data),
            "picked": {p["mode"]: p["id"] for p in profiles(data) if p["picked"]},
            "mapload": bool(game) and mapload_on(data, game),
            "here": here_on(data)}


def here_on(data):
    """Whether yaws.cfg runs `exec HERE_CFG`: the watcher on, with both lists in game or with
    profile maps (one list)."""
    return watch_on(data) and (surf_on(data) or bool(map_rules(data)))


def last_list(path):
    """The list the here file at `path` puts the game on ("bhop" or "surf"), or None. Off a map
    that is the list of the last map played, so the menu and the next start stay on it."""
    try:
        text = Path(path).read_text()
    except OSError:
        return None
    found = re.search(rf"(?:{LOAD_ALIAS}|{MENU_ALIAS})(\w+)\s*$", text)
    return found[1] if found and found[1] in MODES else None


# ---------------------------------------------------------------- locations

def find_game(game):
    """The game's mod folder (cstrike, momentum), or None. Flatpak Steam is left out:
    movekit-run can't run inside its sandbox (see flatpak_steam_only). A function here, not an
    alias, so the checks can swap it."""
    return kit_games.find(game)


in_folder = files.in_folder  # in movekit since Phase 13


def find_cstrike():
    return find_game("css")


def installed_games():
    return [g for g in GAMES if find_game(g)]


def game_running(game):
    """Whether the game is running (Linux; on Windows always False, as no caller needs it there)."""
    if WINDOWS:
        return False
    name = GAMES[game]["process"]
    for proc in Path("/proc").iterdir():
        try:
            if proc.name.isdigit() and (proc / "comm").read_text().strip() == name:
                return True
        except OSError:
            continue
    return False


def flatpak_steam_only(game="css"):
    """True when the game is only found in a Flatpak Steam, which isn't supported."""
    if find_game(game):
        return False
    return steam.game_dir(kit_games.GAMES[game], steam.flatpak_roots()) is not None


def crosshair_maker_png():
    """PNG of the crosshair picked in crosshair-maker, if it is installed."""
    try:
        project = json.loads((CM_DIR / "config.json").read_text())["current_crosshair"]
    except (OSError, ValueError, KeyError):
        return None
    png = Path(project).with_suffix(".png")
    return png if png.is_file() else None


def _image():
    """Pillow's Image, imported only by the crosshair colour code (Linux only), so this file
    imports on Windows, where the core exe has no Pillow."""
    try:
        from PIL import Image
    except ImportError as e:  # also what check_modules' import rule accepts in a Windows module
        raise RuntimeError("the crosshair colour needs Pillow (Linux only)") from e
    return Image


def plain_cross():
    """A simple 22x22 plus, for people without a crosshair of their own."""
    if not BUILTIN.exists():
        BUILTIN.parent.mkdir(parents=True, exist_ok=True)
        im = _image().new("RGBA", (22, 22), (0, 0, 0, 0))
        for i in range(1, 21):
            for j in (10, 11):
                im.putpixel((j, i), (255, 255, 255, 255))
                im.putpixel((i, j), (255, 255, 255, 255))
        im.save(BUILTIN)
    return BUILTIN


def resolve_base(data):
    """The crosshair image the colours are made from. Falls back to the plain cross."""
    base = data.get("base", "crosshair-maker")
    if base == "crosshair-maker":
        png = crosshair_maker_png()
    elif base == "builtin":
        png = None
    else:
        png = Path(base) if Path(base).is_file() else None
    return png or plain_cross()


def layer_dirs():
    """Where the Vulkan loader looks for implicit layers."""
    dirs = [XDG_CONFIG, Path("/etc/xdg"), Path("/etc"), XDG_DATA]
    dirs += [Path(d) for d in os.environ.get("XDG_DATA_DIRS",
                                             "/usr/local/share:/usr/share").split(":") if d]
    return [d / "vulkan/implicit_layer.d" for d in dirs]


def krosshair_installed():
    """Path of an installed KROSSHAIR layer manifest, or None."""
    for folder in layer_dirs():
        for manifest in folder.glob("*.json") if folder.is_dir() else ():
            try:
                if KROSSHAIR_LAYER in manifest.read_text(errors="replace"):
                    return manifest
            except OSError:
                continue
    return None


def krosshair_crosshairs():
    """Folder of the crosshairs that came with the user's KROSSHAIR, if any."""
    for folder in (Path("/usr/share/krosshair/crosshairs"), KROSSHAIR_DIR / "crosshairs"):
        if folder.is_dir():
            return folder
    return None


def can_install_krosshair():
    # upstream only publishes an x86_64 build
    return platform.machine() == "x86_64" and not krosshair_installed()


def install_krosshair(tarball=None):
    """Downloads the pinned KROSSHAIR release into the user's data folder (no root).
    `tarball` is for tests: a local copy of the release archive."""
    if krosshair_installed():
        raise RuntimeError("KROSSHAIR is already installed")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "krosshair.tar.gz"
        if tarball:
            shutil.copyfile(tarball, archive)
        else:
            with urllib.request.urlopen(KROSSHAIR_URL, timeout=30) as r:
                archive.write_bytes(r.read())
        if hashlib.sha256(archive.read_bytes()).hexdigest() != KROSSHAIR_SHA256:
            raise RuntimeError("The download doesn't match the expected KROSSHAIR release")
        with tarfile.open(archive) as tar:
            wanted = [m for m in tar.getmembers()
                      if m.name.lstrip("./") in ("krosshair.so", "LICENSE", "krosshair.json")
                      or m.name.lstrip("./").startswith("crosshairs/")]
            try:
                tar.extractall(tmp, members=wanted, filter="data")
            except TypeError:
                # Python without extraction filters (e.g. Debian 12's 3.11.2): only plain
                # files and folders, with no absolute or ../ paths
                for m in wanted:
                    if not (m.isfile() or m.isdir()) or m.name.startswith("/") or ".." in m.name.split("/"):
                        raise RuntimeError(f"Unexpected file in the KROSSHAIR archive: {m.name}")
                tar.extractall(tmp, members=wanted)
        src = Path(tmp)
        manifest = json.loads((src / "krosshair.json").read_text())
        KROSSHAIR_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / "krosshair.so", KROSSHAIR_DIR / "krosshair.so")
        shutil.copyfile(src / "LICENSE", KROSSHAIR_DIR / "LICENSE")
        if (src / "crosshairs").is_dir():
            shutil.copytree(src / "crosshairs", KROSSHAIR_DIR / "crosshairs", dirs_exist_ok=True)
    manifest["layer"]["library_path"] = str(KROSSHAIR_DIR / "krosshair.so")
    KROSSHAIR_JSON.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(KROSSHAIR_JSON, json.dumps(manifest, indent=4) + "\n")


# ---------------------------------------------------------------- settings

def migrate_old_name():
    """Moves ~/.config/css-yaw (from before the rename) to ~/.config/sourceyaw."""
    if OLD_CONFIG_DIR.is_dir() and not CONFIG_DIR.exists():
        OLD_CONFIG_DIR.rename(CONFIG_DIR)


def _read_settings_file():
    """{"game": last used, "profiles": {game: settings}}. Before Momentum support the
    file held just the CS:S settings, which become the CS:S profile."""
    try:
        raw = json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {"game": "css", "profiles": {}}
    if "profiles" not in raw:
        return {"game": "css", "profiles": {"css": raw}}
    return raw


def has_profile(game):
    return game in _read_settings_file()["profiles"]


def last_game():
    return _read_settings_file().get("game", "css")


def set_last_game(game):
    whole = _read_settings_file()
    whole["game"] = game
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(whole, indent=2) + "\n")
    tmp.replace(SETTINGS)


def load_settings(game="css"):
    data = _read_settings_file()["profiles"].get(game)
    if data is None:
        data = json.loads(json.dumps(DEFAULTS))
        if GAMES[game]["colors"] == "cvar":
            # remember the user's own crosshair colour, to start from and to put back
            game_dir = find_game(game)
            data["original_color"] = game_crosshair_color(game_dir) if game_dir else None
    elif WINDOWS and GAMES[game]["colors"] == "cvar" and "original_color" not in data:
        # a profile made while this game had no colour here (Momentum on Windows before 1.14.0): its
        # yawspeeds hold white placeholders. Start from the user's own colour, as a new profile does,
        # so nothing changes in game until they pick colours.
        game_dir = find_game(game)
        data["original_color"] = game_crosshair_color(game_dir) if game_dir else None
        for lst in saved_lists(data):
            if all(e.get("color") in (None, "", "#ffffff") for e in lst["entries"]):
                for entry in lst["entries"]:
                    entry["color"] = ""  # filled from original_color below
    data.setdefault("crosshair", True)
    data.setdefault("base", "crosshair-maker")
    data["start"] = start_index(data)
    data.setdefault("mode_key", "")
    data.setdefault("auto_mode", True)
    # profile by map: on for settings from before the switch (1.15.0) that have profile maps
    data.setdefault("profile_auto", any_profile_maps(data))
    data.setdefault("load_switch", True)
    data.setdefault("load_sound", True)
    data.setdefault("null_turns", False)
    for setting in TURN_SETTINGS.values():
        data.setdefault(setting, "")
    data.setdefault("map_modes", dict(DEFAULT_MAP_MODES))
    if data.get("surf"):
        data["surf"]["start"] = start_index(data["surf"])
    data["single"] = single_list(data)
    data["single"]["start"] = start_index(data["single"])
    for lst in saved_lists(data):
        for entry in lst["entries"]:
            if not entry.get("color"):
                original = data.get("original_color")
                # no colour (CS:S on Windows): a placeholder, kept for when the profile is used on
                # Linux. Momentum on Windows has no Pillow to read an image: the game's default green.
                entry["color"] = (rgba_to_hex(original) if original
                                  else "#ffffff" if GAMES[game]["colors"] is None
                                  else "#00ff00" if WINDOWS and GAMES[game]["colors"] == "cvar"
                                  else main_color(resolve_base(data)))
    return data


def save_settings(data, game="css"):
    whole = _read_settings_file()
    whole["profiles"][game] = data
    whole["game"] = game
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(whole, indent=2) + "\n")
    tmp.replace(SETTINGS)


def start_index(data):
    start = data.get("start", 0)
    return start if isinstance(start, int) and 0 <= start < len(data["entries"]) else 0


def validate(data, game=None):
    """List of problems that block Apply; empty when fine. `game` (None: not known) adds the
    game's own rules (CS:S crosshair images for profiles)."""
    problems = []
    if data["key"] not in VALID_KEYS:
        problems.append(f"'{data['key']}' is not a key name CS:S knows")
    for mode, _, lst, _ in mode_lists(data):
        what = " surf" if surf_on(data) and mode == "surf" else ""
        if not lst["entries"]:
            problems.append(f"Add at least one{what} yawspeed")
        tokens = [token(e["speed"]) for e in lst["entries"]]
        if len(set(tokens)) != len(tokens):
            problems.append(f"Each{what} yawspeed must be different")
    if has_sets(data):
        problems += _profile_problems(data, game)
    if surf_on(data):
        key = data.get("mode_key") or ""
        if key:
            if key not in VALID_KEYS:
                problems.append(f"'{key}' is not a key name the game knows")
            elif key.lower() == data["key"].lower():
                problems.append("The mode key must differ from the yaw key")
    problems += _turn_problems(data)
    return problems


def _turn_problems(data):
    """validate() for the picked turn keys (only used with null turnbinds on)."""
    if not data.get("null_turns"):
        return []
    problems, seen = [], set()
    taken = {data["key"].lower(): "the yaw key"}
    if mode_key_of(data):
        taken[mode_key_of(data).lower()] = "the mode key"
    for plain, setting in TURN_SETTINGS.items():
        key = data.get(setting) or ""
        side = plain[1:]
        if not key:
            continue
        if key.lower() not in VALID_KEYS:
            problems.append(f"'{key}' is not a key name the game knows")
        elif key.lower() in taken:
            problems.append(f"The {side} turn key must differ from {taken[key.lower()]}")
        elif key.lower() in seen:
            problems.append("The left and right turn keys must differ")
        seen.add(key.lower())
    return problems


def _profile_problems(data, game):
    """validate() for the profiles in game: names, yawspeeds, maps; on CS:S, one colour per speed
    token, since its crosshair images go by the token alone."""
    problems, names, colors = [], set(), {}
    images = game in GAMES and GAMES[game]["colors"] == "krosshair"
    for p in profiles(data):
        name, lst = p["name"], p["list"]
        if not PROFILE_NAME.match(name):
            problems.append(f"Profile name '{name}': use 1-24 lowercase letters, digits or _")
        elif name in names:
            problems.append(f"Two profiles are called '{name}'")
        names.add(name)
        if not lst["entries"]:
            problems.append(f"Profile '{name}' needs at least one yawspeed")
        tokens = [token(e["speed"], p["surf"]) for e in lst["entries"]]
        if len(set(tokens)) != len(tokens):
            problems.append(f"Each yawspeed in profile '{name}' must be different")
        for prefix in lst.get("maps") or []:
            if not re.fullmatch(r"[A-Za-z0-9_\-.]+", prefix):
                problems.append(f"Profile '{name}': '{prefix}' isn't a map name or prefix")
        if images and data.get("crosshair"):
            for tok, entry in zip(tokens, lst["entries"]):
                if colors.setdefault(tok, (entry["color"].lower(), name))[0] != entry["color"].lower():
                    problems.append(f"Yawspeed {fmt_speed(entry['speed'])} needs the same colour in profiles "
                                    f"'{colors[tok][1]}' and '{name}' (CS:S crosshairs go by speed)")
    return problems


# ---------------------------------------------------------------- crosshair images

def _pixels(im):
    # get_flattened_data is Pillow 12+; older Pillow (most stable distros) only has getdata
    return im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()


def main_color(png):
    """Most common visible colour of a crosshair, as #rrggbb."""
    im = _image().open(png).convert("RGBA")
    counts = {}
    for r, g, b, a in _pixels(im):
        if a:
            counts[(r, g, b)] = counts.get((r, g, b), 0) + 1
    if not counts:
        return "#ffffff"
    r, g, b = max(counts, key=counts.get)
    return f"#{r:02x}{g:02x}{b:02x}"


def recolor(png, color):
    """Every visible pixel becomes `color`, alpha kept. Outlines lose their own colour."""
    rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    im = _image().open(png).convert("RGBA")
    im.putdata([(*rgb, a) if a else (r, g, b, a) for r, g, b, a in _pixels(im)])
    return im


def write_crosshairs(data, reset_current):
    """One image per yawspeed. reset_current also puts the start yawspeed's image in
    current.png; done at launch (it must exist before the game's first frame), but
    not when applying mid-game, where it would show a different colour than the
    game is on."""
    base = resolve_base(data)
    CROSSHAIRS.mkdir(parents=True, exist_ok=True)
    for old in CROSSHAIRS.glob("*.png"):
        old.unlink()
    # every profile in game; validate() keeps one colour per token
    for n, p in enumerate(profiles(data)):
        lst = p["list"]
        for i, entry in enumerate(lst["entries"]):
            im = recolor(base, entry["color"])
            im.save(CROSSHAIRS / f"{token(entry['speed'], p['surf'])}.png")
            # the game starts on the first list's picked profile (bhop, or the one list in game)
            if n == 0 and i == start_index(lst) and (reset_current or not CURRENT.exists()):
                tmp = CURRENT.with_name(CURRENT.name + ".tmp.png")
                im.save(tmp)
                tmp.replace(CURRENT)


# ---------------------------------------------------------------- game config

def keys_bound_to_cycle(cstrike, command="yaw_cycle"):
    """Keys config.cfg binds to yaw_cycle (or `command`). It keeps binds across
    launches and the game rewrites it on exit, so a key that was changed away
    from stays bound there until yaws.cfg unbinds it."""
    return binds.keys_bound_to(binds.cfg_text(cstrike / "cfg/config.cfg"), command)


def key_conflicts(cstrike, key):
    """[(file name, command)] for binds of `key` to anything but Source Yaw's own
    commands in the configs that run before yaws.cfg would take the key over."""
    found = []
    for name in ("config.cfg", "autoexec.cfg"):
        for line in binds.cfg_text(cstrike / "cfg" / name).splitlines():
            bind = binds.parse_bind(binds.strip_comment(line))
            if not bind or bind[0].lower() != key.lower():
                continue
            command = bind[1].strip().strip('"')
            if command not in OWN_COMMANDS:
                found.append((name, command))
    return found


def _set_alias(name, entry, nxt, surf, color_cfg, signed=False):
    """`alias <name> "cl_yawspeed ..; echo ..; [exec colour cfg]; [play ..]; alias yaw_cycle <nxt>"`.
    `signed` (null turnbinds on): sy_resign then flips the new value while a right turn is on."""
    speed = fmt_speed(entry["speed"])
    parts = [f"cl_yawspeed {speed}", f"echo {token(speed, surf)}"]
    if signed:
        parts.insert(1, "sy_resign")
    if color_cfg:
        parts.append(f"exec {COLOR_DIR}/{color_cfg}")
    if entry.get("sound"):
        parts.append(f"play {entry['sound']}")
    parts.append(f"alias yaw_cycle {nxt}")
    return f'alias {name} "{"; ".join(parts)}"'


def _signed(data, turns):
    """Whether yaws.cfg nulls turn keys, so the yawspeed aliases keep the turn's sign."""
    return bool(turns) and bool(data.get("null_turns"))


def turn_keys(cstrike, ours=()):
    """{key: (plain turn command, whether it is nulled now)} for keys config.cfg binds to +left or
    +right, plain or through TURNS. Keys in `ours` (the cycle and mode keys) are left out."""
    text = binds.cfg_text(cstrike / "cfg/config.cfg")
    skip = {k.lower() for k in ours if k}
    found = {}
    for plain, null in TURNS.items():
        for command in (plain, null):
            for key in binds.keys_bound_to(text, command):
                if key.lower() not in skip:
                    found[key] = (plain, command == null)
    return found


def picked_turns(data):
    """{plain turn command: picked key} for the turns with a picked key; {} with null turnbinds off."""
    if not data.get("null_turns"):
        return {}
    return {plain: data[setting] for plain, setting in TURN_SETTINGS.items() if data.get(setting)}


def turn_plan(data, cstrike, ours=()):
    """(turns, dropped): turn_keys() with each picked key (picked_turns) in place of the keys
    config.cfg has on that turn, and those replaced keys, which yaws.cfg unbinds."""
    turns = turn_keys(cstrike, ours)
    picked = picked_turns(data)
    if not picked:
        return turns, []
    picks = {k.lower() for k in picked.values()}
    dropped = [key for key, (plain, _) in turns.items() if plain in picked and key.lower() not in picks]
    turns = {key: v for key, v in turns.items() if v[0] not in picked and key.lower() not in picks}
    for plain, key in picked.items():
        turns[key] = (plain, False)
    return turns, dropped


def set_config_turns(cstrike, turns, dropped):
    """Writes the null turn binds of `turns` (turn_plan) into config.cfg and takes `dropped` keys'
    binds out, as the game would on exit, so tools that read config.cfg at launch (the Strafe
    Trainer) find the new keys on the next launch."""
    path = cstrike / "cfg/config.cfg"
    text = binds.cfg_text(path)
    if not text:
        return
    want = {key.lower(): (key, TURNS[plain]) for key, (plain, _) in turns.items()}
    gone = {key.lower() for key in dropped}
    lines, done = [], set()
    for line in text.splitlines():
        bind = binds.parse_bind(binds.strip_comment(line))
        name = bind[0].lower() if bind else None
        if name in gone:
            continue
        if name in want:
            line = f'bind "{bind[0]}" "{want[name][1]}"'
            done.add(name)
        lines.append(line)
    lines += [f'bind "{key}" "{command}"' for name, (key, command) in want.items() if name not in done]
    new = "\n".join(lines) + "\n"
    if new != text:
        write_text_atomic(path, new)


def own_turn_keys(cstrike, ours=()):
    """{key: command} for keys config.cfg binds to a turn through someone's own aliases (a null
    script's +nleft, say): Source Yaw leaves those as they are. Keys in `ours` are left out."""
    cfg = cstrike / "cfg"
    alias_map = binds.aliases(cfg)
    wanted = {"+left": "left", "+right": "right"}
    skip = {k.lower() for k in ours if k}
    found = {}
    for line in binds.cfg_text(cfg / "config.cfg").splitlines():
        bind = binds.parse_bind(binds.strip_comment(line))
        if not bind or bind[0].lower() in skip:
            continue
        command = bind[1].strip().strip('"')
        if command.lower() in wanted or command.lower() in TURNS.values():
            continue
        if binds.resolve(command, wanted, alias_map):
            found[bind[0]] = command
    return found


def _turn_lines(data, turns):
    """Null turnbind aliases and binds for `turns` (turn_keys) with null_turns on; with it off,
    plain binds for the keys still nulled from before, so none is left on an undefined alias."""
    if not turns:
        return []
    if not data.get("null_turns"):
        back = [f'bind "{key}" "{plain}"' for key, (plain, nulled) in turns.items() if nulled]
        return ["", "// null turnbinds off: back to plain turns", *back] if back else []
    left, right = TURN_CODES["+left"], TURN_CODES["+right"]
    lines = ["",
             "// null turnbinds: holding both turn keys turns toward the one pressed last. Both keys",
             "// hold +left (each lets go of its own only); the sign of cl_yawspeed is the direction.",
             "// the sign of cl_yawspeed: sy_goleft/sy_goright flip it when it points the other way",
             'alias sy_tnone ""',
             'alias sy_flip "multvar cl_yawspeed -100000 100000 -1"',
             'alias sy_ispos "alias sy_goleft sy_tnone; alias sy_goright sy_toneg; alias sy_resign sy_tnone"',
             'alias sy_isneg "alias sy_goleft sy_topos; alias sy_goright sy_tnone; alias sy_resign sy_flip"',
             'alias sy_toneg "sy_flip; sy_isneg"',
             'alias sy_topos "sy_flip; sy_ispos"',
             "sy_ispos",
             "alias sy_lback sy_tnone",
             "alias sy_rback sy_tnone",
             f'alias +sy_left "alias sy_lback sy_goleft; sy_goleft; +left {left}"',
             f'alias -sy_left "alias sy_lback sy_tnone; -left {left}; sy_goleft; sy_rback"',
             f'alias +sy_right "alias sy_rback sy_goright; sy_goright; +left {right}"',
             f'alias -sy_right "alias sy_rback sy_tnone; -left {right}; sy_goleft; sy_lback"']
    lines += [f'bind "{key}" "{TURNS[plain]}"' for key, (plain, _) in turns.items()]
    return lines


def _key_lines(data, unbind, cycle_command, turns=None):
    lines = [f'unbind "{key}"' for key in unbind]
    lines.append(f'bind "{data["key"]}" "{cycle_command}"')
    mode_key = mode_key_of(data)
    if mode_key:
        lines.append(f'bind "{mode_key}" "{MODE_ALIAS}"')
    return lines + _turn_lines(data, turns)


def _profile_lines(data, signed, cvar_colors, one_list):
    """yaws.cfg's profiles block (see PROFILE_CMD): the other profiles' yawspeeds, each profile's
    state, arm and console aliases, then every mode put on its picked profile. Lines stay short:
    the console cuts a command past 512 characters."""
    # the quiet starts: for a silent map-load switch, and for MENU_ALIAS
    quiet = not data.get("load_sound", True) or (not one_list and here_on(data))
    found = profiles(data)
    lines = ["", f"// yawspeed profiles: {PROFILE_CMD}<name> in the console switches to one.",
             "// sy_<mode>_start and sy_<mode>_mine point at the mode's current profile; a profile's",
             "// own arm is sy_noop while it is the current one."]
    if one_list:
        lines.append('alias sy_noop ""')
    for p in found:
        lst, a, pid, mode = p["list"], p["alias"], p["id"], p["mode"]
        entries, start = lst["entries"], start_index(lst)
        nxt = f"yaw_{a}{(start + 1) % len(entries) + 1}"
        color = f"{p['color']}{start + 1}" if cvar_colors else None
        lines.append(f"// profile {p['name']} ({mode})")
        if not p["picked"]:
            for i, entry in enumerate(entries):
                lines.append(_set_alias(f"yaw_{a}{i + 1}", entry, f"yaw_{a}{(i + 1) % len(entries) + 1}",
                                        p["surf"], f"{p['color']}{i + 1}" if cvar_colors else None, signed))
        first = f"yaw_{a}{start + 1}"
        state = f"alias sy_{mode}_start {first}; alias sy_{mode}_mine sy_mine_{pid}"
        if quiet:
            lines.append(_set_alias(f"{first}_quiet", dict(entries[start], sound=None), nxt, p["surf"],
                                    color, signed))
            state += f"; alias sy_{mode}_quiet {first}_quiet"
        lines += [f'alias sy_mine_{pid} "alias {SET_ARM}{pid} sy_noop"',
                  f'alias sy_reset_{pid} "alias {SET_ARM}{pid} sy_parm_{pid}"',
                  f'alias sy_pstate_{pid} "{state}"',
                  f'alias sy_parm_{pid} "sy_pstate_{pid}; sy_{mode}_state; alias yaw_cycle {first}"',
                  f'alias {PROFILE_CMD}{p["name"]} "sy_pstate_{pid}; sy_{mode}_state; {first}"']
    lines.append('alias sy_arms_reset "' + "; ".join(f"sy_reset_{p['id']}" for p in found) + '"')
    if one_list:
        mode = found[0]["mode"]
        lines.append(f'alias sy_{mode}_state "sy_arms_reset; sy_{mode}_mine"')
    lines += [f"sy_pstate_{p['id']}" for p in found if p["picked"]]
    if one_list:  # with two lists the start section runs sy_bhop_state
        lines.append(f"sy_{mode}_state")
        if map_rules(data):  # the map-load switch and the here file (see MAPLOAD_CFG)
            start = f"sy_{mode}_start" if data.get("load_sound", True) else f"sy_{mode}_quiet"
            lines += [f'alias sy_load_{mode} "sy_{mode}_state; {start}"',
                      f"alias sy_lif_{mode} sy_load_{mode}", f"alias {LOAD_ALIAS}{mode} sy_noop"]
    return lines


def _yaws_cfg_modes(data, unbind, game, turns=None):
    """yaws.cfg with a bhop and a surf list (see MODE_ALIAS)."""
    cvar_colors = GAMES[game]["colors"] == "cvar" and data["crosshair"]
    lines = [f"{YAWS_HEADER} Change it in the app, edits here are overwritten."]
    if GAMES[game]["colors"] == "krosshair":
        lines += ["// echo goes to the console and yaw.log (read by the crosshair watcher and the",
                  "// list switcher); play is a local-only sound cue.",
                  "con_logfile yaw.log"]
    else:
        lines.append("// play is a local-only sound cue; the yaws_colors cfgs set the crosshair colour."
                     if GAMES[game]["colors"] == "cvar" else "// play is a local-only sound cue.")
        if watch_on(data):
            lines += ["// the list switcher reads map loads from yaw.log",
                      "con_logfile yaw.log"]
    signed = _signed(data, turns)
    sets = has_sets(data)
    starts = {}
    for mode, letter, lst, _ in mode_lists(data):
        entries = lst["entries"]
        starts[mode] = f"sy_{mode}_start" if sets else f"yaw_{letter}{start_index(lst) + 1}"
        lines += ["", f"// {mode} yawspeeds"]
        for i, entry in enumerate(entries):
            lines.append(_set_alias(f"yaw_{letter}{i + 1}", entry,
                                    f"yaw_{letter}{(i + 1) % len(entries) + 1}", mode == "surf",
                                    f"{letter}{i + 1}" if cvar_colors else None, signed))
    lines += [
        "",
        f"// switching lists: sourceyaw_bhop/_surf switch at once ({MODE_ALIAS} runs the other one);",
        f"// an arm alias only makes the next yaw key press start its list. {PRESS_ALIAS} runs",
        f"// {AUTO_CFG}.cfg first, where the list switcher writes an arm alias when a map loads.",
        "// An arm works once: switching to a list turns its own arm off.",
        'alias sy_noop ""',
    ]
    for mode, other in (("bhop", "surf"), ("surf", "bhop")):
        lines.append(f'alias sy_{mode}_state "alias {MODE_ALIAS} sourceyaw_{other}; '
                     f'alias sourceyaw_arm_{mode} sy_noop; alias sourceyaw_arm_{other} sy_arm_{other}; '
                     f'alias {LOAD_ALIAS}{mode} sy_noop; alias {LOAD_ALIAS}{other} sy_load_{other}; '
                     + (f"alias sy_lif_{mode} sy_load_{mode}; alias sy_lif_{other} sy_noop; "
                        f"sy_arms_reset; sy_{mode}_mine; " if sets else "")
                     + f'echo {MODE_TOKENS[mode]}"')
    for mode in MODES:
        lines.append(f'alias sourceyaw_{mode} "sy_{mode}_state; {starts[mode]}"')
    for mode in MODES:
        lines.append(f'alias sy_arm_{mode} "sy_{mode}_state; alias yaw_cycle {starts[mode]}"')
    # a map-load switch (the gamemode cfgs run LOAD_ALIAS + mode): the start yawspeed, silent unless load_sound
    # MENU_ALIAS + mode (the here file off a map): the same, always silent
    loud = bool(data.get("load_sound", True))
    for mode, letter, lst, _ in mode_lists(data):
        quiet = None
        if sets:  # the quiet start of each profile is in the profiles block
            quiet = f"sy_{mode}_quiet"
        elif not loud or here_on(data):
            start, entries = start_index(lst), lst["entries"]
            quiet = f"yaw_{letter}{start + 1}_quiet"
            lines.append(_set_alias(quiet, dict(entries[start], sound=None),
                                    f"yaw_{letter}{(start + 1) % len(entries) + 1}", mode == "surf",
                                    f"{letter}{start + 1}" if cvar_colors else None, signed))
        lines.append(f'alias sy_load_{mode} "sy_{mode}_state; {starts[mode] if loud else quiet}"')
        if here_on(data):
            lines.append(f'alias {MENU_ALIAS}{mode} "sy_{mode}_state; {quiet}"')
    if watch_on(data):
        lines.append(f'alias {PRESS_ALIAS} "exec {AUTO_CFG}; yaw_cycle"')
    if sets:
        lines += _profile_lines(data, signed, cvar_colors, one_list=False)
    start = start_index(data)
    entries = data["entries"]
    first = fmt_speed(entries[start]["speed"])
    lines += [
        "",
        "// start on the bhop list's start yawspeed (no sound at launch); the next press goes to the one after it",
        f"cl_yawspeed {first}",
        f"echo {token(first)}",
    ]
    if cvar_colors:
        lines.append(f"exec {COLOR_DIR}/b{start + 1}")
    lines += [f"alias yaw_cycle yaw_b{(start + 1) % len(entries) + 1}", "sy_bhop_state"]
    if here_on(data):
        lines += [f"// on a map, its list and profile (the list switcher writes {HERE_CFG}.cfg)",
                  f"exec {HERE_CFG}"]
    lines.append("")
    lines += _key_lines(data, unbind, PRESS_ALIAS if watch_on(data) else "yaw_cycle", turns)
    return "\n".join(lines) + "\n"


def yaws_cfg(data, unbind=(), game="css", turns=None):
    """`turns`: turn_keys() of the game, for the null turnbinds (None: none)."""
    if surf_on(data):
        return _yaws_cfg_modes(data, unbind, game, turns)
    lst = mode_lists(data)[0][2]  # the one list in game
    entries = lst["entries"]
    cvar_colors = GAMES[game]["colors"] == "cvar" and data["crosshair"]
    lines = [f"{YAWS_HEADER} Change it in the app, edits here are overwritten."]
    if GAMES[game]["colors"] == "krosshair":
        lines += [
            "// echo goes to the console and yaw.log (read by the crosshair watcher);",
            "// play is a local-only sound cue.",
            "con_logfile yaw.log",
        ]
    else:
        lines.append("// play is a local-only sound cue; the yaws_colors cfgs set the crosshair colour."
                     if GAMES[game]["colors"] == "cvar" else "// play is a local-only sound cue.")
        if watch_on(data):
            lines += ["// the profile switcher reads map loads from yaw.log", "con_logfile yaw.log"]
    lines.append("")
    for i, entry in enumerate(entries):
        lines.append(_set_alias(f"yaw_set{i + 1}", entry, f"yaw_set{(i + 1) % len(entries) + 1}", False,
                                f"c{i + 1}" if cvar_colors else None, _signed(data, turns)))
    if has_sets(data):
        lines += _profile_lines(data, _signed(data, turns), cvar_colors, one_list=True)
    if watch_on(data):
        lines.append(f'alias {PRESS_ALIAS} "exec {AUTO_CFG}; yaw_cycle"')
    start = start_index(lst)
    first = fmt_speed(entries[start]["speed"])
    lines += [
        "",
        "// start on the chosen yawspeed (no sound at launch); the next press goes to the one after it",
        f"cl_yawspeed {first}",
        f"echo {token(first)}",
    ]
    if cvar_colors:
        lines.append(f"exec {COLOR_DIR}/c{start + 1}")
    lines.append(f'alias yaw_cycle "yaw_set{(start + 1) % len(entries) + 1}"')
    if here_on(data):
        lines += [f"// on a map with a profile, that profile (the profile switcher writes {HERE_CFG}.cfg)",
                  f"exec {HERE_CFG}"]
    lines.append("")
    lines += _key_lines(data, unbind, PRESS_ALIAS if watch_on(data) else "yaw_cycle", turns)
    return "\n".join(lines) + "\n"


# a line that runs yaws.cfg, e.g. `exec yaws`, `exec "yaws.cfg"  // comment`
_EXEC_YAWS = re.compile(r'^\s*exec\s+"?yaws(\.cfg)?"?\s*(//.*)?$', re.IGNORECASE)
# autoexec.cfg runs yaws.cfg from a `// movekit:sourceyaw begin` ... `end` block (cfgblock). Before
# 2026-11-02 it was this comment line with the exec line under it; set_autoexec replaces that in place.
_AUTOEXEC_TOOL = CFG_TOOL
_AUTOEXEC_COMMENTS = ("// added by Source Yaw", "// added by CS:S Yaw")


def autoexec_runs_yaws(cstrike):
    try:
        lines = (cstrike / "cfg/autoexec.cfg").read_text(errors="replace").splitlines()
    except OSError:
        return False
    return any(_EXEC_YAWS.match(line) for line in lines)


def _old_exec_lines(lines):
    """[(start, stop)] of each exec line under one of the old comments, with the comment."""
    return [(i - 1, i + 1) for i, line in enumerate(lines)
            if i and _EXEC_YAWS.match(line) and lines[i - 1].strip() in _AUTOEXEC_COMMENTS]


def _own_exec_lines(lines):
    """Exec lines the user wrote: not in our block and not under one of the old comments."""
    ours = {i for a, b in cfgblock.spans(lines, *cfgblock.markers(_AUTOEXEC_TOOL)) + _old_exec_lines(lines)
            for i in range(a, b)}
    return [(i, i + 1) for i, line in enumerate(lines) if i not in ours and _EXEC_YAWS.match(line)]


def set_autoexec(cstrike, on):
    """Adds or removes `exec yaws.cfg` in autoexec.cfg. Backs the file up the first time.
    Turning it on leaves an exec line the user wrote alone (and adds none); turning it off
    removes that one too."""
    path = cstrike / "cfg/autoexec.cfg"
    if on:
        lines, _ = cfgblock.read_cfg(path)
        if _own_exec_lines(lines):
            cfgblock.set_block(path, _AUTOEXEC_TOOL, [], False, BACKUPS, legacy=_old_exec_lines)
            return
        cfgblock.set_block(path, _AUTOEXEC_TOOL, ["exec yaws.cfg"], True, BACKUPS, legacy=_old_exec_lines)
    else:
        cfgblock.set_block(path, _AUTOEXEC_TOOL, [], False, BACKUPS,
                           legacy=lambda lines: _old_exec_lines(lines) + _own_exec_lines(lines))


# ---------------------------------------------------------------- Momentum crosshair colour

_CROSSHAIR_COLOR = re.compile(r'^(\s*cl_crosshair_color\s+)"([^"]*)"', re.MULTILINE)


def game_crosshair_color(game_dir):
    """The user's cl_crosshair_color ("R G B A") from config.cfg, or None."""
    try:
        m = _CROSSHAIR_COLOR.search((game_dir / "cfg/config.cfg").read_text(errors="replace"))
    except OSError:
        return None
    return m.group(2) if m else None


def rgba_to_hex(rgba):
    try:
        r, g, b = (max(0, min(255, int(float(v)))) for v in rgba.split()[:3])
    except ValueError:
        return "#00ff00"
    return f"#{r:02x}{g:02x}{b:02x}"


def hex_to_rgba(color, alpha="255"):
    return " ".join(str(int(color[i:i + 2], 16)) for i in (1, 3, 5)) + f" {alpha}"


def write_color_cfgs(data, game_dir):
    folder = game_dir / "cfg" / COLOR_DIR
    if folder.is_dir():
        for old in folder.glob("[bcs]*.cfg"):
            old.unlink()
    if not data["crosshair"]:
        return
    folder.mkdir(exist_ok=True)
    original = data.get("original_color") or "0 255 0 255"
    alpha = original.split()[3] if len(original.split()) > 3 else "255"
    # c<i> with one list; b<i> and s<i> with a bhop and a surf list; bp1_<i> and so on for the
    # other profiles
    for p in profiles(data):
        for i, entry in enumerate(p["list"]["entries"]):
            write_text_atomic(folder / f"{p['color']}{i + 1}.cfg",
                              f'cl_crosshair_color "{hex_to_rgba(entry["color"], alpha)}"\n')


def restore_crosshair_color(data, game_dir, game):
    """Puts the user's own crosshair colour back in config.cfg. Returns a note when that
    can't be done now (the game rewrites config.cfg when it exits)."""
    original = data.get("original_color")
    if not original or game_crosshair_color(game_dir) in (None, original):
        return None
    if game_running(game):
        return f'Game is running: type cl_crosshair_color "{original}" in its console'
    path = game_dir / "cfg/config.cfg"
    text = path.read_text(errors="replace")
    write_text_atomic(path, _CROSSHAIR_COLOR.sub(lambda m: f'{m.group(1)}"{original}"', text, 1))
    return None


def mode_cfg_lists(data, game):
    """{gamemode: "bhop"|"surf"} for the gamemode cfgs `game` runs on map load, by map_modes
    (gamemode surf matches the surf_ prefix). Empty when auto isn't on or the game runs none.
    With one list and profile maps: {gamemode: ""} for every one (the block only execs MAPLOAD_CFG)."""
    if not data.get("load_switch", True):
        return {}
    if not surf_on(data):
        return dict.fromkeys(getattr(kit_games.GAMES.get(game), "mode_cfgs", ()), "") if map_rules(data) else {}
    if not auto_on(data):
        return {}
    table = data.get("map_modes") or DEFAULT_MAP_MODES
    found = {}
    for gamemode in getattr(kit_games.GAMES.get(game), "mode_cfgs", ()):  # () with an older core
        mode = prefix_value(f"{gamemode}_", table)
        if mode in MODES:
            found[gamemode] = mode
    return found


def runs_mode_cfgs(game):
    """Whether `game` runs gamemode cfgs on map load, so the map-load switch settings apply."""
    return bool(getattr(kit_games.GAMES.get(game), "mode_cfgs", ()))


def set_mode_cfgs(game_dir, wanted, game, mapload=False):
    """Puts the load alias block into each wanted gamemode cfg and takes it out of the others;
    a cfg left with nothing but blank lines once our block is out is deleted (the game ships none).
    `mapload`: the block execs MAPLOAD_CFG first."""
    for gamemode in getattr(kit_games.GAMES.get(game), "mode_cfgs", ()):
        path = game_dir / "cfg" / f"{gamemode}.cfg"
        mode = wanted.get(gamemode)
        if gamemode in wanted and (mode or mapload):  # mode "": one list, the map-load switch only
            cfgblock.set_block(path, CFG_TOOL, ([f"exec {MAPLOAD_CFG}"] if mapload else [])
                               + ([f"{LOAD_ALIAS}{mode}"] if mode else []), True, BACKUPS)
            continue
        had_block = bool(cfgblock.spans(cfgblock.read_cfg(path)[0], *cfgblock.markers(CFG_TOOL)))
        if had_block:
            cfgblock.set_block(path, CFG_TOOL, [], False, BACKUPS)
            if not path.read_text(errors="replace").strip():
                path.unlink()


def write_text_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def apply(data, cstrike, reset_current=False, game="css"):
    """Write yaws.cfg plus the game's colour files (CS:S: crosshair images and watcher
    env; Momentum: colour cfgs). `cstrike` is the game's mod folder. Returns notes."""
    notes = []
    picked = list(picked_turns(data).values())
    ours = {data["key"], mode_key_of(data), *picked}
    # for the other tools' clash warnings (the Strafe Trainer's offset key); at launch too, so
    # settings saved before Phase 13 count
    kit_keys.record("sourceyaw", game, [data["key"], mode_key_of(data), *picked])
    unbind = [k for k in dict.fromkeys(key for command in OWN_COMMANDS
                                       for key in keys_bound_to_cycle(cstrike, command))
              if k not in ours]
    for key in unbind:
        notes.append(f"'{key}' gets unbound next time yaws.cfg runs")
    turns, dropped = turn_plan(data, cstrike, ours)
    for key in dropped:
        if key not in unbind:
            unbind.append(key)
            notes.append(f"'{key}' gets unbound: it no longer turns")
    if data.get("null_turns"):
        own = own_turn_keys(cstrike, ours)
        if turns:
            notes.append(f"Turn keys nulled: {', '.join(turns)}")
        if own:
            notes.append("Left as they are, on your own turn aliases: "
                         + ", ".join(f"{key} ({command})" for key, command in own.items()))
            if game == "momentum":
                notes.append("Null aliases that release the other key's turn (-right; +left) get stuck "
                             "in Momentum Mod; bind those keys to +left/+right to use Source Yaw's")
        if not turns and not own:
            notes.append("Null turnbinds: no +left/+right binds found in config.cfg")
    else:
        notes += [f"'{key}' goes back to {plain}" for key, (plain, nulled) in turns.items() if nulled]
    target = cstrike / "cfg/yaws.cfg"
    try:
        theirs = not target.read_text(errors="replace").startswith(YAWS_HEADERS)
    except FileNotFoundError:
        theirs = False
    backup = target.with_name("yaws.cfg" + BACKUP)
    if theirs and not any(target.with_name("yaws.cfg" + b).exists() for b in BACKUPS):
        # someone's own yaws.cfg: keep it rather than silently replace it
        shutil.copyfile(target, backup)
        notes.append(f"Your old yaws.cfg was saved as {backup.name}")
    text = yaws_cfg(data, unbind, game, turns)
    gen = hashlib.sha256(text.encode()).hexdigest()[:10]
    if watch_on(data):
        text += f"\n// the next press reruns this file if the game has an older one (see LOADED_ALIAS)\n" \
                f"alias {LOADED_ALIAS} sy_is_{gen}\n"
    write_text_atomic(target, text)
    if picked:
        set_config_turns(cstrike, turns, dropped)
    # no arm left from the last game (a crash, a launch without the hook) fires; the guard only
    auto = cstrike / "cfg" / f"{AUTO_CFG}.cfg"
    if watch_on(data):
        write_text_atomic(auto, rerun_guard(gen))
    else:
        auto.unlink(missing_ok=True)
    mapload = cstrike / "cfg" / f"{MAPLOAD_CFG}.cfg"
    if mapload_on(data, game):
        write_text_atomic(mapload, "")
    else:
        mapload.unlink(missing_ok=True)
    set_mode_cfgs(cstrike, mode_cfg_lists(data, game), game, mapload_on(data, game))
    here = cstrike / "cfg" / f"{HERE_CFG}.cfg"
    if here_on(data):
        if not here.exists():  # a running watcher's file stays: yaws.cfg is run again on that map
            write_text_atomic(here, "")
    else:
        here.unlink(missing_ok=True)
    krosshair = GAMES[game]["colors"] == "krosshair"
    # read by launch-hook.sh (shell), so quote the path: it has spaces
    write_text_atomic(WATCH_ENV, f"LOG={shlex.quote(str(cstrike / 'yaw.log'))}\n"
                                 f"COLORS={1 if krosshair and data['crosshair'] else 0}\n"
                                 f"AUTO={1 if watch_on(data) else 0}\n")
    if krosshair:
        write_crosshairs(data, reset_current)
    elif GAMES[game]["colors"] == "cvar":
        write_color_cfgs(data, cstrike)
        if not data["crosshair"]:
            note = restore_crosshair_color(data, cstrike, game)
            if note:
                notes.append(note)
    save_settings(data, game)
    return notes


def unnull_config(cstrike):
    """Puts config.cfg's binds to the null turn aliases back on +left/+right: yaws.cfg, which
    defines those aliases, is about to go."""
    path = cstrike / "cfg/config.cfg"
    text = binds.cfg_text(path)
    new = text
    for plain, null in TURNS.items():
        new = re.sub(rf'^(bind "[^"]+" )"{re.escape(null)}"', rf'\1"{plain}"', new, flags=re.MULTILINE)
    if new != text:
        write_text_atomic(path, new)


def remove_from_game(cstrike, game="css"):
    """For uninstalling: takes yaws.cfg out of autoexec.cfg and deletes it (if it is
    ours), putting back a yaws.cfg the user had before."""
    set_autoexec(cstrike, False)
    unnull_config(cstrike)
    (cstrike / "cfg" / f"{AUTO_CFG}.cfg").unlink(missing_ok=True)
    (cstrike / "cfg" / f"{MAPLOAD_CFG}.cfg").unlink(missing_ok=True)
    (cstrike / "cfg" / f"{HERE_CFG}.cfg").unlink(missing_ok=True)
    set_mode_cfgs(cstrike, {}, game)
    if GAMES[game]["colors"] == "cvar":
        shutil.rmtree(cstrike / "cfg" / COLOR_DIR, ignore_errors=True)
        if has_profile(game):
            note = restore_crosshair_color(load_settings(game), cstrike, game)
            if note:
                print(note)
    target = cstrike / "cfg/yaws.cfg"
    try:
        if target.read_text(errors="replace").startswith(YAWS_HEADERS):
            target.unlink()
    except FileNotFoundError:
        pass
    for suffix in BACKUPS:
        backup = target.with_name("yaws.cfg" + suffix)
        if backup.exists() and not target.exists():
            backup.replace(target)


# ---------------------------------------------------------------- sound preview

def sound_file(cstrike, sound, game="css"):
    """Local file for a `play` sound name like buttons/blip1 (movekit.sounds), or None."""
    return sounds.sound_file(cstrike, sound, game)


def available_sounds(cstrike, game="css"):
    return sounds.available(cstrike, game)


def play_sound(cstrike, sound, game="css"):
    """Plays a game sound on the desktop. False if the game doesn't have it."""
    return sounds.play(cstrike, sound, game)


# ---------------------------------------------------------------- launch option

def current_launch_options(game="css"):
    """The game's launch options in the most recently used Steam account, or None (movekit.launchopt)."""
    return launchopt.current(game)


steam_path = launchopt.steam_path


def runner():
    """How the launch option should call the wrapper (movekit.launchopt.runner)."""
    return launchopt.runner()


def launch_option(current=None, run=None):
    """The full launch options with the wrapper added, and whether it was there already. Source
    Yaw's old wrapper names count too (install.sh keeps them as links)."""
    return launchopt.with_runner(current, run, OLD_RUNNERS)


def set_up(game):
    """Whether a launch of `game` should apply Source Yaw: it has saved settings, or it is CS:S
    (a fresh install), so a game is never set up behind your back."""
    return has_profile(game) or game == "css"


def apply_at_launch(game):
    """Rewrites `game`'s files from its saved settings right before it starts (launch-hook.sh
    through --apply on Linux, launch_win.py on Windows), so the start yawspeed's colour is
    correct. Prints the notes, or why it couldn't; True when it applied."""
    game_dir = find_game(game)
    if not game_dir:
        print(f"{GAMES[game]['name']} not found in your Steam libraries")
        return False
    settings = load_settings(game)
    problems = validate(settings, game)
    if problems:
        print(f"{GAMES[game]['name']}: " + "; ".join(problems))
        return False
    for note in apply(settings, game_dir, reset_current=True, game=game):
        print(note)
    return True


if __name__ == "__main__":
    # `python3 yawcore.py --apply [game]`: rewrite a game's files from its saved settings
    #   (launch-hook.sh passes the game it is starting; without one: every game that has saved
    #   settings, or CS:S on a fresh install, so a game is never set up behind your back)
    # `python3 yawcore.py --remove-from-game`: undo the game side (install.sh --uninstall)
    import sys
    migrate_old_name()
    args = sys.argv[1:]
    if not args or args[0] not in ("--apply", "--remove-from-game") or len(args) > 2 \
            or (len(args) == 2 and args[1] not in GAMES):
        sys.exit(f"usage: yawcore.py --apply [{'|'.join(GAMES)}] | --remove-from-game")
    if args[0] == "--remove-from-game":
        for name in installed_games():
            remove_from_game(find_game(name), name)
        sys.exit(0)
    if len(args) == 2:
        games = [args[1]] if set_up(args[1]) else []
    else:
        games = [g for g in GAMES if has_profile(g)] or ["css"]
    for name in games:
        apply_at_launch(name)
