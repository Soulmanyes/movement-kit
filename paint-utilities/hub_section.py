"""Paint Utilities' hub section (movekit/hub.py): what it does, its two switches (install.read_settings),
how to use it, the Steam launch option it needs, and the paint saved per map (paint.json, written at each
game start by install.py --launch).

The colour cycle (colorcycle.py): its mode (off, hold the paint key, toggle key), the keys that step the
ring while cycling, own keys that always step it, the toggle key and the palette, saved together by
apply with the switches (the page's Apply button). apply also sends the new aliases and binds into the
open game when Source Yaw's net console reaches it (install.live_commands), so a change works without a
restart. key_notes says what each picked key does in config.cfg now. The Paint HUD module (paint-hud) shows the colour and the
cycle's state in game; the page offers to install it through the Modules page's calls (hub.modules in
the page's JS), so here only whether it's installed.

Each map in the saved paint list has a Delete button (delete): it takes that map's paint out of paint.json
at once (paintlog.drop, which keeps it from coming back with an mk_savepaint still unread in yaw.log) and
installs again, so the HUD script's plan drops it after panorama_reload or the next game start.

The Save, Load and Delete buttons run mk_savepaint, mk_loadpaint and mk_clearpaint in the open game
through Source Yaw's net console (sourceyaw/netcon.py, as Sens Converter does), which is there only when
the game was started through the kit with Source Yaw installed. The game's answer (its "Paint Utilities: ..."
echo) is read back from yaw.log.

hub.discover() loads this file on every OS before it looks at "os", so the top imports only the
standard library and movekit; the siblings load on the first call through hub.local_import.
"""
import time
from pathlib import Path

from movekit import bindnames, binds, keys, launchopt, modules, paths
from movekit.hub import local_import

TOOL = "paint-utilities"
HUD_MODULE = "paint-hud"
GAME = "momentum"
SOURCEYAW = Path(__file__).resolve().parent.parent / "sourceyaw"  # a sibling module at the kit root
COMMANDS = {"save": "mk_savepaint", "load": "mk_loadpaint", "clear": "mk_clearpaint"}
SAY = "Paint Utilities: "  # the HUD script's and the aliases' echo prefix
REPLY_S = 1.5  # how long to wait for the game's answer in yaw.log
NOT_OPEN = ("The game isn't open through the kit with Source Yaw installed, so the hub can't reach its console. "
            "Type this in the console instead:")


def _install():
    return local_import(__file__, "install")


def _paintlog():
    return local_import(__file__, "paintlog")


def launch_option():
    """The launch options to paste into Steam and the note under them (movekit.launchopt)."""
    return launchopt.offer("momentum")


def saved():
    """[{map, strokes, points, ready, stuck}] from paint.json, by map name. ready: written into the game
    at the last game start, so mk_loadpaint has it; else it comes after the next one."""
    pl = _paintlog()
    data = pl.load(_install().data_file())
    plan = data.get("plan") or {}
    return [{"map": m, "strokes": len(s), "points": sum(len(x["p"]) for x in s), "ready": bool(plan.get(m)),
             "stuck": pl.stuck(s)}
            for m, s in sorted(data.get("maps", {}).items()) if s]


def delete(name):
    """The saved paint list's Delete: drops the map's saved paint (paintlog.drop) and installs again for
    the HUD script's plan. Returns load()'s data."""
    inst, pl = _install(), _paintlog()
    path = inst.data_file()
    data = pl.load(path)
    game = inst.find_game()
    if not isinstance(name, str) or not pl.drop(data, name, game / "yaw.log" if game else None):
        raise ValueError(f"No saved paint on {name}")
    pl.save(path, data)
    if game is not None:
        inst.install(game, quiet=True)
    return load()


def _netcon():
    """Source Yaw's netcon.py and its settings folder, or None when Source Yaw isn't here."""
    if not (SOURCEYAW / "netcon.py").exists():
        return None
    try:
        return local_import(SOURCEYAW / "hub_section.py", "netcon"), paths.config_dir("sourceyaw")
    except Exception:  # noqa: BLE001 - an old or broken Source Yaw only costs the buttons
        return None


def _replies(log, start):
    """The "Paint Utilities: ..." lines yaw.log got after byte `start`."""
    try:
        with open(log, "rb") as f:
            f.seek(start)
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [line.split(SAY, 1)[1].strip() for line in text.splitlines()
            if SAY in line and "echo " not in line]


def run(what):
    """Run mk_savepaint / mk_loadpaint / mk_clearpaint (what: save, load, clear) in the open game.
    Returns {"sent": bool, "messages": [...]}: the game's answer, or why it wasn't sent and the command."""
    command = COMMANDS[what]
    game = _install().find_game()
    net = _netcon()
    if game is None or net is None or not net[0].is_open(GAME, net[1]):
        return {"sent": False, "messages": [NOT_OPEN, command]}
    log = Path(game) / "yaw.log"
    try:
        start = log.stat().st_size
    except OSError:
        start = 0
    if not net[0].send(GAME, command, net[1]):
        return {"sent": False, "messages": [NOT_OPEN, command]}
    end = time.monotonic() + REPLY_S
    while time.monotonic() < end:
        time.sleep(0.1)
        found = _replies(log, start)
        if found:
            return {"sent": True, "messages": found}
    return {"sent": True, "messages": [f"Sent {command}"]}


def _cycle():
    return local_import(__file__, "colorcycle")


def _hud_installed():
    try:
        return HUD_MODULE in modules.Manager().installed()
    except Exception:  # noqa: BLE001 - an unreadable state file: the page offers the install
        return False


def load():
    """What the page shows."""
    inst = _install()
    s = inst.read_settings()
    return {"version": inst.VERSION, "launch": launch_option(), "saved": saved(), "settings": s,
            "keys": key_notes(s), "key_info": bindnames.capture_info(), "hud": {"installed": _hud_installed(),
                                                                                "key": HUD_MODULE},
            "problem": None if inst.find_game() else "Momentum Mod not found in your Steam libraries"}


def _config_text():
    game = _install().find_game()
    return binds.cfg_text(Path(game) / "cfg" / "config.cfg") if game else ""


def key_notes(s):
    """{"cycle_next", "cycle_prev", "own_next", "own_prev", "toggle": {text, warn}, "problems": [...]}:
    what each picked key does in config.cfg now, and what keeps the settings from working. s: the cycle
    settings (colorcycle.clean)."""
    cc = _cycle()
    s = cc.clean(s)
    cfg = _config_text()
    remembered = cc.load_remembered(_install().binds_file())
    others = keys.held_by_others(TOOL, "momentum")
    out = {"problems": cc.problems(s)}

    def note(key, temporary):
        if not key:
            return {"text": "None", "warn": False}
        before = cc.original_for(key, cfg, remembered)
        other = others.get(key.lower())
        if before in ("+paint", "+mkpaint"):
            return {"text": f"⚠ {key} is your paint key. Pick another key", "warn": True}
        if other:
            return {"text": f"⚠ {other} uses {key} too", "warn": True}
        if temporary:
            return {"text": f"Does {before} the rest of the time" if before else "Unbound the rest of the time",
                    "warn": False}
        if before:
            return {"text": f"⚠ Bound to {before} now. This replaces it, until the cycle stops using the key",
                    "warn": True}
        return {"text": "Not bound to anything now", "warn": False}

    for side in ("next", "prev"):
        out[f"cycle_{side}"] = note(s["cycle_keys"][side], True)
        out[f"own_{side}"] = note(s["own_keys"][side], False)
    out["toggle"] = note(s["toggle_key"], False)
    return out


def _save_and_apply(change):
    """Write the settings change, install again (for the next game start), and send the new binds and
    aliases into the open game when the net console reaches it. Returns load()'s data with "live":
    whether the open game has them now."""
    inst = _install()
    before = inst.read_settings()
    inst.write_settings(change)
    game = inst.find_game()
    live = False
    if game is not None:
        inst.install(game, quiet=True)
        net = _netcon()
        if net is not None and net[0].is_open(GAME, net[1]):
            lines = inst.live_commands(game, before, inst.read_settings())
            live = net[0].send(GAME, "\n".join(lines), net[1])
    return {**load(), "live": live}


def apply(save, load_off, cycle):
    """The page's Apply: save the two switches and the colour cycle's settings, install again and send
    the aliases and binds into the open game (_save_and_apply). The HUD script's saving switch needs
    panorama_reload or a game start."""
    if not isinstance(cycle, dict):
        raise TypeError("cycle must be an object")
    return _save_and_apply({**_cycle().clean(cycle), "save": bool(save), "load_off": bool(load_off)})


SECTION = {
    "key": TOOL,
    "title": "Paint Utilities",
    "os": ["linux", "win32"],
    "page": "hub/index.html",
    "api": {"load": load, "apply": apply, "launch_option": launch_option, "run": run, "key_notes": key_notes,
            "delete": delete},
    "order": 40,
}
