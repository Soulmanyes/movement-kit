# Paint HUD

Shows your paint colour in [Momentum Mod](https://momentum-mod.org/) as a swatch on the HUD, and whether [Paint Utilities](../paint-utilities/)'s colour cycle is on.

## What it shows

- **The colour swatch.** Your paint colour (`mom_paint_color`) as it is now. It follows every change, from the colour cycle, the console or the settings.
- **The colour numbers** (off by default). The colour's red, green and blue values.
- **Cycle on / Cycle off.** Whether Paint Utilities' colour cycle is on: its toggle key switched on, or, in its hold mode, the paint key held. Without Paint Utilities it says off.

## Setting it up

Its position, size, font, colours and what it shows are set in Momentum Mod's own HUD customizer, where it is listed as **Paint Colour**, and saved with your HUD preset. Turn it off there too. It shows in every gamemode.

## Install

Install [Soulmanyes's Movement Kit](../README.md#install) (Windows or Linux) and click **Install** on the Paint HUD card of its Modules page, or **Install Paint HUD** on the Paint Utilities page. Then type `panorama_reload` in the game's console, or restart the game.

## What it changes in the game folder

- `custom/movekit-paint-hud`: its HUD script.
- `custom/0-movekit`: the kit's copies of `layout/hud/timer.xml` (one line added: the script's include) and `cfg/hud/hud_default.kv3` (the panel's entry, which the HUD customizer needs).

Uninstall takes these out again.

### Licence

CC0 1.0 (see `LICENSE`).
