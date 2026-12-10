#!/usr/bin/env python3
"""Installs Paint Utilities into Momentum Mod, or takes it out again.

Usage: install.py [--game DIR] [--launch] [--uninstall]

Momentum can't keep paint through a map reload. Paint Utilities records where you paint and paints it again.
Two switches on its hub page (settings.json, read_settings) decide what this install puts in, both off at
first: saving (record paint and bind the paint keys to the alias that does it; off binds them back to
+paint) and loading while saving is off (with saving on, loading always works). They take effect at the
next game start, the one that runs the launch hook.
- The HUD script (panorama/scripts/hud/movekit-paint-utilities.ts) logs each stroke's position and aim to
  yaw.log while the paint key is held. `mk_savepaint` in the console saves every stroke painted on the
  current map this session; `mk_clearpaint` drops the map's saved paint.
- At the next game start (--launch, from the launch hook, while the game is still closed) paintlog.py
  reads the new part of yaw.log into paint.json (paths.data_dir("paint-utilities")), and savedlocs.py writes
  each map's saved paint into momentum/savedlocs.txt as a savestate block of its own, zzpaint_<map>.
  The game reads that file only at launch, which is why saved paint comes back after a restart.
- `mk_loadpaint` on a map with saved paint: the script imports that block, paints at each entry,
  deletes the imported entries again (the player's own savestates stay as they were). Hands off the
  mouse meanwhile: it moves the marks. Before it paints, it raises r_decals to the hub's decal limit
  setting (decals_mode: 3x the map's saved decals at first, a fixed number, or off), never lowering it.
- Paint drawn in noclip near or inside a wall or clip brush can come back off the first time: going to a
  savestate turns noclip off, and a savestate written inside a brush lifts the player less (owner,
  2026-11-27). The replay logs where each point put the player, and the next game start writes the
  missed points higher or lower, or moves them back along their aim, which paints the same mark from a
  spot the body fits (paintlog.py).

The colour cycle (colorcycle.py, its settings on the same page) steps mom_paint_color through a list with
keys: while the paint key is held (+mkpaint swaps the cycle keys' binds), with a toggle key, or with own
keys bound for good. Its aliases go into the same autoexec block; keys it stops using are bound back in
config.cfg to what they did before.

This install also:
- copies the script into custom/movekit-paint-utilities, with the replay plan (per map: each stroke's colour,
  size and entry count) written into it, and hands the kit (movekit/panorama.py) the script's include in
  layout/hud/timer.xml. Type panorama_reload in game after installing.
- writes a `// movekit:paint-utilities` block into cfg/autoexec.cfg: the console log (con_logfile yaw.log),
  MK_ markers hidden in the console, the aliases (+mkpaint sets the hostname cvar the script watches, as
  Panorama can't see the paint key) and a bind of every key bound to +paint in config.cfg to +mkpaint.
- on Linux, registers launch-hook.sh with movekit-run (movekit/launch.py). On Windows the kit's core runs
  module_hooks.launch instead.

--uninstall takes the patch, script, autoexec block and launch hook out, binds those keys back to +paint
in config.cfg and removes the zzpaint_ blocks from savedlocs.txt; paint.json stays (the hub's "Also
delete saved data" removes it). Do it with the game closed: the game writes both files again on exit.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False) and (ROOT.parent / "movekit").is_dir() and str(ROOT.parent) not in sys.path:
    sys.path.insert(0, str(ROOT.parent))  # the kit root (repo or core copy); the core exe bundles movekit
from movekit import (  # after the path above
    binds,
    cfgblock,
    games,
    keys,
    panorama,
    paths,
    steam,
)

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))  # paintlog, savedlocs
import colorcycle  # after the path above
import paintlog  # after the path above
import savedlocs  # after the path above

VERSION = "1.4.0"  # Paint Utilities' (module.json reads it); bump in the same commit as the release tag
TOOL = "paint-utilities"
FOLDER = "movekit-paint-utilities"
HOOK_ORDER = 100  # after the HUD modules (JHUD 40 .. Surf Sound 90); only syncs the kit
TS = "panorama/scripts/hud/movekit-paint-utilities.ts"
PLAN_MARK = "/*MK_PLAN*/ {}"
STUCK_MARK = "/*MK_STUCK*/ {}"
SAVE_MARK = "/*MK_SAVE*/ true"
DECALS_MARK = "/*MK_DECALS*/ { mode: 'ratio', ratio: 3, number: 4096 }"
DECALS_MODES = ("ratio", "number", "off")
DECALS_DEFAULTS = {"decals_mode": "ratio", "decals_ratio": 3.0, "decals_number": 4096}
BACKUP = ".bak-paint-utilities"
PAINT, OURS = "+paint", "+mkpaint"
PATCHES = [  # for movekit/panorama.py
    {"file": "panorama/layout/hud/timer.xml", "before": "</scripts>",
     "line": '<include type="module" src="file://{scripts}/hud/movekit-paint-utilities.ts" />'},
]


OFF_SAVE = "Paint Utilities: saving paint is off. Turn it on in Movement Kit's Paint Utilities page"
OFF_LOAD = "Paint Utilities: loading paint is off while saving is. Turn either on in Movement Kit's Paint Utilities page"


def block(paint_keys, save=True, load=True, cycle=None):
    """The autoexec block. save off: the paint keys aren't bound here unless the colour cycle's hold mode
    needs them, the HUD script records nothing (its SAVE flag) and mk_savepaint says it's off.
    mk_clearpaint always works. No ";" in an echo: the alias would split there. cycle: colorcycle.block's
    (lines, plus, minus), or None for no colour cycle."""
    lines_c, plus, minus = cycle or ([], "", "")
    lines = ["// Paint Utilities reads its markers and getpos answers from yaw.log", "con_logfile yaw.log",
             "// the kit's MK_ markers stay out of the console; yaw.log still gets them",
             "con_filter_enable 1", "con_filter_text_out MK_",
             "// the paint key, seen by the HUD scripts through the hostname cvar",
             f'alias +mkpaint "+paint; hostname {colorcycle.STATE_DOWN}{plus}"',
             f'alias -mkpaint "-paint; hostname {colorcycle.STATE_UP}{minus}"']
    if save:
        lines.append('alias mk_savepaint "hostname mkpaintsave"')
    else:
        lines += ["// saving is off (the hub's Paint Utilities page)", f'alias mk_savepaint "echo {OFF_SAVE}"']
    lines += ['alias mk_clearpaint "hostname mkpaintclear"',
              'alias mk_loadpaint "hostname mkpaintrestore"' if load else f'alias mk_loadpaint "echo {OFF_LOAD}"']
    lines += lines_c
    if save or plus:
        lines += [f'bind "{k}" "{OURS}"' for k in paint_keys]
    return lines


def settings_file():
    """The hub page's switches (module.json's "config:paint-utilities")."""
    return paths.config_dir(TOOL) / "settings.json"


def read_settings():
    """{"save": bool, "load_off": bool} and the colour cycle's settings (colorcycle.clean), all off until
    set, and the decal limit (clean_decals). save: record paint and bind the paint keys for it; load_off:
    mk_loadpaint works while save is off (with save on it always does)."""
    out = {"save": False, "load_off": False}
    try:
        saved = json.loads(settings_file().read_text())
    except (OSError, ValueError):
        saved = {}
    if isinstance(saved, dict):
        out.update({k: saved[k] for k in out if isinstance(saved.get(k), bool)})
    out.update(colorcycle.clean(saved))
    out.update(clean_decals(saved))
    return out


def clean_decals(saved, base=None):
    """{"decals_mode", "decals_ratio", "decals_number"} from saved, each checked; a bad or missing one is
    base's (by default DECALS_DEFAULTS). decals_mode: ratio (r_decals goes up to decals_ratio times the
    map's saved decals before mk_loadpaint paints), number (up to decals_number) or off."""
    out = {k: (base or DECALS_DEFAULTS)[k] for k in DECALS_DEFAULTS}
    if not isinstance(saved, dict):
        return out
    if saved.get("decals_mode") in DECALS_MODES:
        out["decals_mode"] = saved["decals_mode"]
    r = saved.get("decals_ratio")
    if isinstance(r, (int, float)) and not isinstance(r, bool) and 0 < r <= 1000:
        out["decals_ratio"] = float(r)
    n = saved.get("decals_number")
    if isinstance(n, (int, float)) and not isinstance(n, bool) and n == int(n) and 1 <= n <= 1_000_000:
        out["decals_number"] = int(n)
    return out


def write_settings(s):
    """Saves what s has over what is saved: a caller may hand only the switches or only the cycle."""
    merged = read_settings()
    merged.update({k: bool(s[k]) for k in ("save", "load_off") if k in s})
    merged.update({k: v for k, v in colorcycle.clean({**merged, **s}).items()})
    merged.update(clean_decals(s, merged))
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged) + "\n")
    tmp.replace(path)


def game_running():
    """Whether Momentum runs on this PC, by process name (as Sens Converter checks it)."""
    if sys.platform == "win32":
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq momentum.exe", "/NH"], capture_output=True,
                                 text=True, timeout=5, check=False,
                                 creationflags=0x08000000).stdout  # CREATE_NO_WINDOW
        except (OSError, subprocess.SubprocessError):
            return False
        return "momentum.exe" in out.lower()
    for proc in Path("/proc").iterdir():
        try:
            if proc.name.isdigit() and (proc / "comm").read_text().strip() == games.MOMENTUM.process:
                return True
        except OSError:
            continue
    return False


def find_game():
    """Momentum's game folder as a Path, or None when it isn't there."""
    game = steam.game_dir(games.MOMENTUM)
    return game if game and (game / "cfg").is_dir() else None


def data_file():
    return paths.data_dir(TOOL) / "paint.json"


def binds_file():
    """What the keys the colour cycle binds did before (colorcycle.remember), {KEY: command}."""
    return paths.data_dir(TOOL) / "cycle-binds.json"


def report(result):
    for w in result["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    skipped = [r for r in result["patches"] if r["state"] == "skipped"]
    for row in skipped:
        print(f"warning: {row['tool']}'s patch to {row['file']} is left out ({row['reason']})", file=sys.stderr)
    return [r for r in skipped if r["tool"] == TOOL]


def paint_keys(game):
    """Keys config.cfg binds to +paint, or to +mkpaint (written by the game after an earlier install)."""
    text = binds.cfg_text(game / "cfg" / "config.cfg")
    found = binds.keys_bound_to(text, PAINT) + binds.keys_bound_to(text, OURS)
    return sorted(set(found), key=str.lower)


def update_paint(game, launch, quiet, load=True):
    """The replay plan for the HUD script. paint.json is read and updated from yaw.log (only at launch, or a
    first bookmark), and savedlocs.txt rewritten from it (only at launch, with the game closed). The plan
    is paint.json's "plan": what the last successful rewrite put in savedlocs.txt, so the script never
    expects a block other than the one the game has. load off: no paint blocks in savedlocs.txt and an
    empty plan; paint.json keeps the paint."""
    path = data_file()
    data = paintlog.load(path)
    # the paint as the last write put it in savedlocs.txt: a cut-short replay leaves those entries behind
    written = {m: paintlog.samples(s) for m, s in data["maps"].items()}
    for d in data.get("drops") or []:  # deleted in the hub since: still in savedlocs.txt until this rewrite
        if isinstance(d, dict) and isinstance(d.get("strokes"), list):
            written.setdefault(d.get("map"), paintlog.samples(d["strokes"]))
    if launch or "offset" not in data["log"]:
        rep = paintlog.read_log(game / "yaw.log", data)
        if rep and not quiet:
            print(f"yaw.log: {rep['strokes']} strokes, saved on {rep['saved'] or 'no map'}, "
                  f"cleared on {rep['cleared'] or 'no map'}, {rep['dropped']} never saved, "
                  f"{rep['moved']} blocked points moved, {rep['stuck']} given up on")
        if not launch:
            save_data(path, data)  # the bookmark; at launch the save below has it
    if launch:
        by_map = {m: paintlog.samples(s) for m, s in data["maps"].items()} if load else {}
        data["plan"] = {}  # until the rewrite is done: a failed one restores nothing
        save_data(path, data)
        try:
            rep = savedlocs.rewrite(game / "savedlocs.txt", by_map, leftovers=written)
        except (OSError, ValueError) as e:
            print(f"warning: couldn't update savedlocs.txt ({e}); saved paint won't come back this time",
                  file=sys.stderr)
            return {}
        for name, n in rep["removed"].items():
            print(f"removed {n} leftover paint savestates from {name}", file=sys.stderr)
        data["plan"] = paintlog.replay_plan(data["maps"]) if load else {}
        if not save_data(path, data):
            return {}
    plan = data.get("plan")
    return plan if load and isinstance(plan, dict) else {}


def save_data(path, data):
    try:
        paintlog.save(path, data)
    except OSError as e:
        print(f"warning: couldn't write {path} ({e})", file=sys.stderr)
        return False
    return True


def install(game, quiet=False, launch=False):
    """Returns this tool's skipped patches (see report). The hub page's switches (read_settings) decide
    what goes in; a change takes effect at the next game start."""
    game = Path(game)
    opts = read_settings()
    save, load = opts["save"], opts["save"] or opts["load_off"]
    plan = update_paint(game, launch, quiet, load)
    dest = game / "custom" / FOLDER
    shutil.rmtree(dest, ignore_errors=True)
    (dest / TS).parent.mkdir(parents=True)
    src = (ROOT / TS).read_text(encoding="utf-8")
    for mark in (PLAN_MARK, STUCK_MARK):
        if mark not in src:
            raise RuntimeError(f"{TS} has no {mark}")
    stuck = {m: n for m in plan if (n := paintlog.stuck(paintlog.load(data_file())["maps"].get(m, [])))}
    for mark in (SAVE_MARK, DECALS_MARK):
        if mark not in src:
            raise RuntimeError(f"{TS} has no {mark}")
    src = src.replace(PLAN_MARK, json.dumps(plan, separators=(",", ":")), 1)
    src = src.replace(SAVE_MARK, "true" if save else "false", 1)
    decals = {"mode": opts["decals_mode"], "ratio": opts["decals_ratio"], "number": opts["decals_number"]}
    src = src.replace(DECALS_MARK, json.dumps(decals, separators=(",", ":")), 1)
    (dest / TS).write_text(src.replace(STUCK_MARK, json.dumps(stuck, separators=(",", ":")), 1), encoding="utf-8")
    found = paint_keys(game)
    g = game_block(game, opts, store=True)
    cycle_keys, remembered, paint_bound = g["cycle_keys"], g["remembered"], g["paint_bound"]
    cfgblock.set_block(game / "cfg" / "autoexec.cfg", TOOL, g["lines"], True, BACKUP)
    keys.record(TOOL, games.MOMENTUM.key, g["keys"])
    if launch or not game_running():  # a running game would write its binds back over config.cfg when it quits
        if not paint_bound:
            unbind(game)
        put_back(game, remembered, keep=cycle_keys)
    skipped = report(panorama.install(game, FOLDER, TOOL, PATCHES))
    if not quiet:
        print(f"installed to {dest} (patched files in {panorama.KIT_FOLDER}); saving "
              f"{'on' if save else 'off'}, loading {'on' if load else 'off'}; saved paint on "
              f"{', '.join(plan) or 'no map yet'}")
        for p in colorcycle.problems(opts):
            print(f"warning: colour cycle off: {p}", file=sys.stderr)
        if save and not found:
            print(f"warning: no key is bound to {PAINT} in config.cfg, so no paint gets recorded", file=sys.stderr)
    link_launcher(add=True, quiet=quiet)
    return skipped


def game_block(game, opts, store=False):
    """What install writes for the settings opts (read_settings): {"lines": the autoexec block,
    "keys": every key it binds, "cycle_keys", "paint_keys", "paint_bound", "remembered": what the
    cycle's keys did before}. store: save remembered to binds_file()."""
    game = Path(game)
    save, load = opts["save"], opts["save"] or opts["load_off"]
    found = paint_keys(game)
    config = binds.cfg_text(game / "cfg" / "config.cfg")
    cycle_keys = colorcycle.bound_keys(opts)
    remembered = colorcycle.remember(config, colorcycle.load_remembered(binds_file()), cycle_keys)
    if store:
        try:
            colorcycle.save_remembered(binds_file(), remembered)
        except OSError as e:
            print(f"warning: couldn't write {binds_file()} ({e})", file=sys.stderr)
    cycle = colorcycle.block(opts, colorcycle.config_colour(config), remembered)
    paint_bound = save or bool(cycle[1])
    return {"lines": block(found, save, load, cycle), "cycle_keys": cycle_keys, "paint_keys": found,
            "paint_bound": paint_bound, "remembered": remembered,
            "keys": sorted(set((found if paint_bound else []) + cycle_keys))}


def live_commands(game, before, after):
    """Console commands that make the open game match the settings `after` (read_settings), so a
    change in the hub works without a game restart: the new autoexec block, then every key the
    settings `before` bound and `after` doesn't, bound back (a paint key to +paint, a colour cycle
    key to what it did before the cycle, or unbound)."""
    old, new = game_block(game, before), game_block(game, after)
    lines = [ln for ln in new["lines"] if ln.strip() and not ln.lstrip().startswith("//")]
    paint = {k.upper() for k in new["paint_keys"]}
    for k in sorted(set(old["keys"]) - set(new["keys"])):
        if k.upper() in paint:
            lines.append(f'bind "{k}" "{PAINT}"')
        else:
            was = new["remembered"].get(k.upper(), "")
            lines.append(f'bind "{k}" "{was}"' if was else f'unbind "{k}"')
    return lines


def unbind(game):
    """config.cfg's +mkpaint binds back to +paint."""
    path = game / "cfg" / "config.cfg"
    text = binds.cfg_text(path)
    if not text:
        return
    new = text
    for k in binds.keys_bound_to(text, OURS):
        new = new.replace(f'bind "{k}" "{OURS}"', f'bind "{k}" "{PAINT}"')
    if new != text:
        path.write_text(new, encoding="utf-8")
        print(f"bound {', '.join(binds.keys_bound_to(text, OURS))} back to {PAINT}")


def put_back(game, remembered, keep=()):
    """config.cfg's keys bound to the colour cycle (other than keep) back to what they did before."""
    path = game / "cfg" / "config.cfg"
    text = binds.cfg_text(path)
    if not text:
        return
    new, changed = colorcycle.put_back(text, remembered, {k.upper() for k in keep})
    if changed:
        path.write_text(new, encoding="utf-8")
        print(f"bound {', '.join(changed)} back to what they did before the paint colour cycle")


def uninstall(game):
    if game is not None:
        game = Path(game)
        try:
            report(panorama.uninstall(game, FOLDER))
            synced = True
        except OSError as e:
            print(f"warning: couldn't update custom/{panorama.KIT_FOLDER} ({e}), so the script stays",
                  file=sys.stderr)
            synced = False
        cfgblock.set_block(game / "cfg" / "autoexec.cfg", TOOL, [], False, BACKUP)
        unbind(game)
        put_back(game, colorcycle.load_remembered(binds_file()))
        try:
            savedlocs.rewrite(game / "savedlocs.txt", {})
        except (OSError, ValueError) as e:
            print(f"warning: couldn't take the paint blocks out of savedlocs.txt ({e})", file=sys.stderr)
        dest = game / "custom" / FOLDER
        if synced and dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
            print(f"removed {dest}")
    keys.forget(TOOL)
    link_launcher(add=False)


def link_launcher(add, quiet=False):
    """Linux, not frozen: the launch hook that installs again at each Momentum start."""
    if sys.platform == "win32" or getattr(sys, "frozen", False):
        return
    from movekit import launch  # Linux only, so the exe doesn't carry it
    if add:
        launch.register(TOOL, HOOK_ORDER, ROOT / "launch-hook.sh")
        if not quiet:
            print(f"linked {launch.bin_link()}; Steam launch options: movekit-run %command%")
    else:
        launch.unregister(TOOL)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--game", type=Path, help="Momentum's game folder (holds cfg/ and custom/)")
    ap.add_argument("--launch", action="store_true",
                    help="the game is about to start: read yaw.log and write savedlocs.txt (the launch hook)")
    ap.add_argument("--uninstall", action="store_true", help="take Paint Utilities out again")
    ap.add_argument("--quiet", action="store_true", help="print only warnings (the launch hook)")
    args = ap.parse_args()
    game = args.game if args.game and (args.game / "cfg").is_dir() else None if args.game else find_game()
    if args.uninstall:
        uninstall(game)
        if game is None:
            print("Momentum Mod not found, so nothing was removed from the game")
        return
    if game is None:
        sys.exit("Momentum Mod not found in any Steam library; pass --game with its momentum folder")
    install(game, quiet=args.quiet, launch=args.launch)


if __name__ == "__main__":
    main()
