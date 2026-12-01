"""Paint colour cycling for Paint Utilities: a ring of paint colours stepped with keys.

Three ways to step it, from the hub page's settings (install.read_settings):
- mode "hold": while the paint key is held, the cycle keys (the mouse wheel by default) step the ring;
  released, they do what they did before. The paint key's +mkpaint alias swaps the binds.
- mode "toggle": a toggle key swaps the cycle keys between the ring and what they did before.
- own keys (next, and prev if wanted): bound to the ring for good, with no hold or toggle. They work in
  any mode, off included.

All of it is console aliases in Paint Utilities' autoexec block, so it works without any HUD script.
Source can't nest quotes in an alias, so a colour goes in unquoted (mom_paint_color 255 0 0 255): the
engine sets a cvar from the whole rest of the line.

What the cycle keys did before is read from config.cfg at each install. The game writes its binds
into config.cfg when it quits, so a game quit while cycling saved the ring's aliases there: those are
read as ours, and the binds remembered from an earlier install (orig_file) are used instead. Every game
start puts the keys back first (the "off" alias runs in the block).

The HUD sees the state through the hostname cvar, like Paint Utilities' script sees the paint key:
  mkpaint1 / mkpaint0    paint key down / up (STATE_DOWN, STATE_UP)
  mkpaint1h              paint key down in hold mode: the cycle keys step the ring (STATE_HOLD)
  mkpcol1 / mkpcol0      toggle mode on / off (STATE_TOGGLE_ON, STATE_TOGGLE_OFF)
The paint HUD module (paint-hud) reads these values; keep both in step.
Standard library only, besides movekit.binds.
"""
import json
import re
from pathlib import Path

from movekit import binds

MODES = ("off", "hold", "toggle")
STATE_DOWN, STATE_UP, STATE_HOLD = "mkpaint1", "mkpaint0", "mkpaint1h"
STATE_TOGGLE_ON, STATE_TOGGLE_OFF = "mkpcol1", "mkpcol0"
NEXT, PREV = "mk_pcol_next", "mk_pcol_prev"
TOGGLE = "mk_pcol_toggle"
ON, OFF = "mk_pcol_on", "mk_pcol_off"
ORIG = "mk_pcol_orig_"  # + n: the wrapper alias for a key's earlier bind that has spaces or ;
# the commands this module binds keys to: a key bound to one of these is ours, not the player's
OURS = (NEXT, PREV, TOGGLE)
DEFAULT_KEYS = {"next": "MWHEELUP", "prev": "MWHEELDOWN"}
# white, red, orange, yellow, green, cyan, blue, purple, black
DEFAULT_PALETTE = [[255, 255, 255, 255], [255, 0, 0, 255], [255, 128, 0, 255], [255, 255, 0, 255],
                   [0, 255, 0, 255], [0, 255, 255, 255], [0, 64, 255, 255], [204, 0, 173, 255], [0, 0, 0, 255]]
MAX_COLOURS = 32
_KEY = re.compile(r"^[A-Za-z0-9_]{1,24}$")


def defaults():
    return {"cycle_mode": "off", "cycle_keys": dict(DEFAULT_KEYS), "own_keys": {"next": "", "prev": ""},
            "toggle_key": "", "palette": [list(c) for c in DEFAULT_PALETTE]}


def _key(v):
    """A bind name as the game writes it (upper case), or "" when it isn't one."""
    return v.upper() if isinstance(v, str) and _KEY.match(v) else ""


def _colour(c):
    if not isinstance(c, list) or len(c) != 4:
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255 for v in c):
        return None
    return list(c)


def clean(saved):
    """The cycle settings from saved (a settings.json dict), each one checked; a bad or missing one is
    its default."""
    out = defaults()
    if not isinstance(saved, dict):
        return out
    if saved.get("cycle_mode") in MODES:
        out["cycle_mode"] = saved["cycle_mode"]
    for name in ("cycle_keys", "own_keys"):
        got = saved.get(name)
        if isinstance(got, dict):
            for side in ("next", "prev"):
                if isinstance(got.get(side), str):
                    out[name][side] = _key(got[side])
    if isinstance(saved.get("toggle_key"), str):
        out["toggle_key"] = _key(saved["toggle_key"])
    pal = saved.get("palette")
    if isinstance(pal, list):
        colours = [c for c in (_colour(x) for x in pal[:MAX_COLOURS]) if c]
        if colours:
            out["palette"] = colours
    return out


def problems(s):
    """What keeps the settings from working, as short texts ([] when fine): keys used twice, a mode
    without its keys."""
    out = []
    cycle = [k for k in (s["cycle_keys"]["next"], s["cycle_keys"]["prev"]) if k]
    own = [k for k in (s["own_keys"]["next"], s["own_keys"]["prev"]) if k]
    if s["cycle_mode"] != "off" and not s["cycle_keys"]["next"]:
        out.append("Pick the key that steps to the next colour")
    if s["cycle_mode"] == "toggle" and not s["toggle_key"]:
        out.append("Pick the toggle key")
    used = cycle if s["cycle_mode"] != "off" else []
    used = used + own + ([s["toggle_key"]] if s["cycle_mode"] == "toggle" and s["toggle_key"] else [])
    twice = sorted({k for k in used if used.count(k) > 1})
    if twice:
        out.append(f"{', '.join(twice)} is picked for two things")
    return out


def colour_text(c):
    """[r, g, b, a] as mom_paint_color takes it: "r g b a"."""
    return " ".join(str(v) for v in c)


def parse_colour(text):
    """mom_paint_color's value ("r g b a", or "r g b") as [r, g, b, a], or None."""
    parts = str(text).replace('"', "").split()
    if len(parts) not in (3, 4) or not all(p.isdigit() for p in parts):
        return None
    c = [int(p) for p in parts] + ([255] if len(parts) == 3 else [])
    return c if all(v <= 255 for v in c) else None


def config_colour(config_text):
    """The mom_paint_color config.cfg has, as [r, g, b, a], or None."""
    m = re.search(r'^mom_paint_color "([^"]*)"', config_text, re.MULTILINE)
    return parse_colour(m.group(1)) if m else None


def key_binds(config_text):
    """{KEY: command} for every bind line in config.cfg, keys upper-cased."""
    out = {}
    for line in config_text.splitlines():
        got = binds.parse_bind(line)
        if got:
            out[got[0].strip('"').upper()] = got[1].strip().strip('"')
    return out


def is_ours(command):
    c = command.strip().lower()
    return c in OURS or c.startswith(ORIG)


def original_for(key, config_text, remembered):
    """What `key` did before cycling: config.cfg's bind unless it's ours (the game quit while cycling),
    else the one remembered from the last install, else "" (unbound). remembered: {KEY: command}."""
    cur = key_binds(config_text).get(key)
    if cur is None:
        return ""
    return remembered.get(key, "") if is_ours(cur) else cur


def remember(config_text, remembered, keys):
    """remembered with what each of keys does in config.cfg now (original_for), so it can be put back.
    Keys not in keys keep their entry: their config.cfg bind may still be ours until put back."""
    out = dict(remembered)
    for k in keys:
        out[k] = original_for(k, config_text, remembered)
    return out


def _simple(command):
    """A bind that fits in an alias without quotes: one word, no ; or quotes."""
    return bool(command) and not re.search(r'[\s;"]', command)


def ring(palette, start=None):
    """The ring's aliases: mk_pcol_<n> sets the colour and points next and prev at its neighbours. start:
    the colour the game has now; when it's in the palette, next and prev step from it."""
    n = len(palette)
    lines = []
    for i, c in enumerate(palette, 1):
        nxt, prv = i % n + 1, (i - 2) % n + 1
        lines.append(f'alias mk_pcol_{i} "mom_paint_color {colour_text(c)}; alias {NEXT} mk_pcol_{nxt}; '
                     f'alias {PREV} mk_pcol_{prv}"')
    at = palette.index(start) + 1 if start in palette else 0
    if at:
        lines += [f"alias {NEXT} mk_pcol_{at % n + 1}", f"alias {PREV} mk_pcol_{(at - 2) % n + 1}"]
    else:
        lines += [f"alias {NEXT} mk_pcol_1", f"alias {PREV} mk_pcol_{n}"]
    return lines


def swap_aliases(cycle_keys, orig):
    """mk_pcol_on (the cycle keys step the ring) and mk_pcol_off (they do what they did before), plus a
    wrapper alias for a before-bind that has spaces or ;. orig: {KEY: command or ""}."""
    keys = [(k, side) for side, k in (("next", cycle_keys["next"]), ("prev", cycle_keys["prev"])) if k]
    on = [f"bind {k} {NEXT if side == 'next' else PREV}" for k, side in keys]
    lines, off = [], []
    for n, (k, _) in enumerate(keys, 1):
        before = orig.get(k, "")
        if not before:
            off.append(f"unbind {k}")
        elif _simple(before):
            off.append(f"bind {k} {before}")
        else:
            lines.append(f'alias {ORIG}{n} "{before.replace(chr(34), "")}"')
            off.append(f"bind {k} {ORIG}{n}")
    lines += [f'alias {ON} "{"; ".join(on)}"', f'alias {OFF} "{"; ".join(off)}"']
    return lines


def block(s, start=None, orig=None):
    """The cycle's autoexec lines (after Paint Utilities' own), and what +mkpaint / -mkpaint add in hold mode.
    s: clean() settings; start: the game's colour now; orig: {KEY: command} the cycle keys did before.
    Returns (lines, plus_extra, minus_extra): the extras go into the +mkpaint and -mkpaint aliases."""
    mode = s["cycle_mode"] if not problems(s) else "off"
    own = s["own_keys"]
    if mode == "off" and not own["next"] and not own["prev"]:
        return [], "", ""
    lines = ["// paint colour cycle (the hub's Paint Utilities page)"] + ring(s["palette"], start)
    plus = minus = ""
    if mode != "off":
        lines += swap_aliases(s["cycle_keys"], orig or {})
    if mode == "hold":
        plus, minus = f"; {ON}; hostname {STATE_HOLD}", f"; {OFF}; hostname {STATE_UP}"
        lines.append(f"{OFF}  // the cycle keys as before, also after a game quit while painting")
    elif mode == "toggle":
        lines += [f'alias mk_pcol_t1 "{ON}; hostname {STATE_TOGGLE_ON}; alias {TOGGLE} mk_pcol_t0"',
                  f'alias mk_pcol_t0 "{OFF}; hostname {STATE_TOGGLE_OFF}; alias {TOGGLE} mk_pcol_t1"',
                  "mk_pcol_t0  // off at every game start, the cycle keys as before",
                  f'bind "{s["toggle_key"]}" "{TOGGLE}"']
    for side, cmd in (("next", NEXT), ("prev", PREV)):
        if own[side]:
            lines.append(f'bind "{own[side]}" "{cmd}"')
    return lines, plus, minus


def bound_keys(s):
    """Every key the cycle binds now or while cycling, for movekit.keys.record."""
    mode = s["cycle_mode"] if not problems(s) else "off"
    keys = [s["own_keys"]["next"], s["own_keys"]["prev"]]
    if mode != "off":
        keys += [s["cycle_keys"]["next"], s["cycle_keys"]["prev"]]
    if mode == "toggle":
        keys.append(s["toggle_key"])
    return sorted({k for k in keys if k})


def load_remembered(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} \
        if isinstance(data, dict) else {}


def save_remembered(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def put_back(config_text, remembered, keep=()):
    """config.cfg's text with every key bound to one of ours bound back to what it did before
    (remembered; unbound when nothing is), except the keys in keep (still in use). Returns
    (text, [keys put back])."""
    out, changed = [], []
    for line in config_text.splitlines(keepends=True):
        got = binds.parse_bind(line.rstrip("\r\n"))
        if got and is_ours(got[1].strip().strip('"')) and got[0].strip('"').upper() not in keep:
            key = got[0].strip('"')
            before = remembered.get(key.upper(), "")
            changed.append(key)
            if before:
                end = line[len(line.rstrip("\r\n")):]
                out.append(f'bind "{key}" "{before}"{end}')
            continue  # unbound: the line goes
        out.append(line)
    return "".join(out), changed
