# Paint Utilities

Paint tools for [Momentum Mod](https://momentum-mod.org/): saves the paint you put on a map and paints it again after a map reload or a game restart, and steps your paint colour through a list with keys of your choice. It was called Paint Saver up to 1.0.0; the kit's update moves an installed Paint Saver over, settings and saved paint included.

## How it works

1. **Recording.** While you hold the paint key, a HUD script notes where you stand and where you look, every 15 ms, with the paint's colour and size. Install binds your paint keys to an alias that also tells the script about the key, as the game's HUD can't see it. `mk_savepaint` keeps the strokes of the map you are on.
2. **Making savestates.** At the next game start through the kit, before the game opens, Paint Utilities writes each spot of the saved paint into `momentum/savedlocs.txt` as a savestate, in a list of its own named `zzpaint_<map>`. The game reads that file only when it starts, which is why saved paint comes back only after a restart.
3. **Painting.** `mk_loadpaint` imports that list to the end of your savestates and goes to each of them in turn with paint held, so each one paints where you looked from that spot, in its stroke's colour and size.
4. **Cleaning up.** It then deletes those savestates again from the end of the list. Your own savestates are never touched: if one changes during a load, it stops there and says so, and the leftovers go at the next game start. Your paint colour, size and paint sound settings are put back after a load (the paint sound is off during it).

## Switches

The Paint Utilities section of the hub has two switches and a decal limit. Both switches are off after install, so your paint key stays as it is until you turn saving on. **Apply** at the top of the page saves the changes. When the game was started through the kit with Source Yaw installed, they work in the open game at once (the Save paint switch after `panorama_reload`); otherwise from the next game start.

- **Save paint.** On: your paint key is bound to Paint Utilities' alias, which paints as before and also notes each stroke, and `mk_savepaint` saves them. Off: your paint key goes back to plain paint, and nothing is noted or saved. Paint already saved stays.
- **Load paint while saving is off.** With saving on, `mk_loadpaint` always works. With saving off, it works only while this is on, for paint you saved before.
- **Decal limit on load.** Before `mk_loadpaint` paints, it raises the game's decal limit (`r_decals`) so newer decals don't push the restored paint out: to 3 times the map's saved decals at first, another ratio, or a fixed number. It never lowers the limit, and the game keeps the new limit afterwards. Off leaves the limit alone. Like Save paint, a change works in an open game after `panorama_reload`.

## Paint colour cycle

Steps your paint colour through a list of colours with keys, set up in the Paint Utilities section of the hub. It works with saving on or off, and is saved with the page's **Apply** too.

- **While the paint key is held** (the hold mode): hold the paint key and use the next and previous colour keys (the mouse wheel by default). Let go and those keys do what they did before, so the wheel can keep `mom_savestate_next` and `mom_savestate_prev`. You paint while you choose.
- **With a toggle key**: a press switches the next and previous colour keys to the colours, the next press switches them back. Nothing is painted while you choose.
- **Own keys**: one or two keys that always step the colour, with no holding or toggling, for anyone who doesn't want the wheel for it. With only a next key, it wraps around.

The colours are a list on the hub page (click one to change it, drag it to another place in the order, add or remove them). A colour change in the middle of a stroke starts a new stroke, so saved paint comes back in the right colours.

What the picked keys did before is read from `config.cfg` and put back: when you let go of the paint key, when you switch the toggle off, at every game start, and in `config.cfg` when the cycle stops using a key or Paint Utilities is uninstalled.

[Paint HUD](../paint-hud/), a module of its own, shows the colour and whether the cycle is on. The Paint Utilities page can install it.

## How to use it

The hub's Paint Utilities section also has **Save paint**, **Load paint** and **Delete saved paint** buttons that run these commands in the open game, on the map you are on. They reach the game only when it was started through the kit with [Source Yaw](../sourceyaw/) installed; otherwise they show the command to type.

1. Turn on **Save paint**, and start the game with the kit's Steam launch option (the Paint Utilities section shows it, with a Copy button). A key you bind to paint later is picked up at the next game start.
2. `mk_savepaint` saves all paint you made on this map since the game started, map reloads included. Save before you quit the game: paint you didn't save is gone after it. The hub shows how many decals were saved before you restart the game: the **Save paint** button's answer says how many that save added, and the saved paint list has each map's count.
3. After the next game start, on that map, type `mk_loadpaint`. Keep the mouse still until the console says `paint restored`: moving it moves the marks.
4. `mk_clearpaint` drops this map's saved paint. What is on screen stays until the map reloads.

## For paint that comes back right

- **Don't paint from inside walls, floors or clip brushes** (in noclip). Loading paint can't use noclip, so it can't stand where you stood, and that paint comes back in the wrong place.
- If some paint still comes back off, load it once, restart the game and load it again. Each load notes where each spot ended up, and the next game start corrects the ones that were off: it writes them higher or lower, or moves them back along your aim, which paints the same mark. A spot that comes out too low at one height and too high at the next (the game places it differently near a floor or a crease) gets the height halfway between at each later start, until it settles on the closest one. Spots it can't place after a few tries are counted in the console message.
- Don't paint from inside teleports, boosters or other triggers that move you, or from moving platforms and doors.

The Paint Utilities section in the hub lists the maps with saved paint and how many decals each has, paint saved since the last game start included, and how many of them `mk_loadpaint` can paint now (the rest come after the next game start). The list is read again when the hub window comes to the front, so a save typed in the console shows there too. Each map has a **Delete** button that deletes that map's saved paint after you confirm, from any map and with the game open or closed. A game that is open can still load it until `panorama_reload` or a restart.

## What it changes in the game folder

- `custom/movekit-paint-utilities`: its HUD script, with the saved paint's plan written in.
- `custom/0-movekit`: the kit's copy of `layout/hud/timer.xml`, with one line added (the script's include).
- `cfg/autoexec.cfg`: a `// movekit:paint-utilities` block with the console log, the commands, the colour cycle's aliases and keys, and, while saving or the cycle's hold mode is on, your paint keys bound to its alias.
- `cfg/config.cfg`: with saving and the hold mode off, your paint keys bound back to `+paint` at the next game start; keys the colour cycle no longer uses bound back to what they did before.
- `savedlocs.txt`: the `zzpaint_<map>` lists.

Uninstall takes all of these out, binds your paint keys back to `+paint` and the colour cycle's keys back to what they did before. The saved paint stays unless you tick **Also delete saved data**.

## Install

Install [Soulmanyes's Movement Kit](../README.md#install) (Windows or Linux) and click **Install** on the Paint Utilities card of its Modules page. It needs hub 1.18.0 or newer. Then restart the game through the kit's launch option.

## Checks

- `python paint-utilities/check_paint_utilities.py`: the log reader, the savedlocs.txt editor, install and uninstall on a fake game folder, the colour cycle's binds, the live commands Apply sends to a running game, the module hooks and the replay feedback.
- `node paint-utilities/check_paint_utilities.js`: the Panorama script that records strokes and paints them again, with Panorama and the savestate list stubbed.
- `paint-utilities/probe/`: the throwaway probe used to find how the game's paint works (`python paint-utilities/probe/probe.py`, `--uninstall`). Not part of the module.

### Licence

CC0 1.0 (see `LICENSE`).
