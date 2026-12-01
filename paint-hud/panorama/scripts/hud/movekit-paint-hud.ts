// Paint HUD, part of Soulmanyes's Movement Kit (paint-hud/ in the repo). Loaded next to timer.ts through the
// kit's timer.xml patch (movekit/panorama.py).
//
// Shows the paint colour (mom_paint_color) as a swatch, optionally its numbers, and whether Paint Utilities'
// colour cycle is on. The cycle's state comes through the hostname cvar (paint-utilities/colorcycle.py):
//   mkpaint1h            the paint key held in hold mode: the cycle keys step the colour
//   mkpcol1 / mkpcol0    the toggle switched on / off
//   anything else        no change to the toggle; the hold ends (the paint key's mkpaint0 or one of Paint
//                        Utilities' own values)
// The state is kept in Panorama's global object, so panorama_reload keeps it.
//
// Settings live in Momentum's HUD customizer, as JHUD's do: hud_default.kv3 needs an entry for the panel
// id; install.py hands the kit that entry (ENTRY there), whose dynamicStyles must list every setting in
// STYLES below with the value in DEFAULTS (check_paint_hud.js checks both). No gamemode: paint works in
// every mode.
//
// No imports. The plain functions (above "Panorama") are run in node by check_paint_hud.js.

const ID = 'MovekitPaintHud';
const POLL_S = 0.05; // how often the cvars are read
const HOLD = 'mkpaint1h';
const TOGGLE_ON = 'mkpcol1';
const TOGGLE_OFF = 'mkpcol0';
// CustomizerPropertyType in common/hud-customizer.ts
const NONE = 0;
const NUMBER_ENTRY = 1;
const CHECKBOX = 2;
const COLOR_PICKER = 5;
const FONT_PICKER = 7;

type Settings = Record<string, any>;
type CycleState = { toggle: boolean; hold: boolean };

const DEFAULTS: Settings = {
	font: '$fontPrimary',
	fontSize: 18,
	fontColor: '$fontColor',
	backgroundColor: 'rgba(0, 0, 0, 0)',
	showSwatch: true,
	swatchSize: 28,
	showValue: false,
	showState: true,
	showOff: true,
	onColor: 'rgba(123, 216, 143, 1)',
	offColor: 'rgba(255, 255, 255, 0.6)'
};

// The customizer's rows: [id, name, type, children, extra]; groups (NONE) only fold their children.
type Extra = { range?: { min: number; max: number } };
const STYLES: [string, string, number, string[]?, Extra?][] = [
	['fontStyling', 'Font', NONE, ['font', 'fontSize', 'fontColor', 'backgroundColor']],
	['font', 'Font', FONT_PICKER],
	['fontSize', 'Font size', NUMBER_ENTRY, undefined, { range: { min: 0, max: 99 } }],
	['fontColor', 'Font colour', COLOR_PICKER],
	['backgroundColor', 'Background colour', COLOR_PICKER],
	['swatch', 'Colour', NONE, ['showSwatch', 'swatchSize', 'showValue']],
	['showSwatch', 'Colour swatch', CHECKBOX],
	['swatchSize', 'Swatch size', NUMBER_ENTRY, undefined, { range: { min: 0, max: 200 } }],
	['showValue', 'Colour numbers (r g b)', CHECKBOX],
	['cycle', 'Colour cycle', NONE, ['showState', 'showOff', 'onColor', 'offColor']],
	['showState', 'Cycle on or off', CHECKBOX],
	['showOff', 'Also while it is off', CHECKBOX],
	['onColor', 'On colour', COLOR_PICKER],
	['offColor', 'Off colour', COLOR_PICKER]
];

// mom_paint_color's value ("r g b a", 0-255 each) as a CSS colour, or null
function cssColor(value: string): string | null {
	const p = String(value || '').replace(/"/g, '').trim().split(/\s+/).map(Number);
	if ((p.length !== 3 && p.length !== 4) || p.some((v) => !Number.isFinite(v) || v < 0 || v > 255)) return null;
	const a = p.length === 4 ? p[3] / 255 : 1;
	return `rgba(${p[0]}, ${p[1]}, ${p[2]}, ${+a.toFixed(3)})`;
}

// The cycle's state after the hostname cvar read `host`
function nextState(state: CycleState, host: string): CycleState {
	return {
		toggle: host === TOGGLE_ON ? true : host === TOGGLE_OFF ? false : state.toggle,
		hold: host === HOLD
	};
}

// What the panel shows: {swatch: css colour or null, value: text or '', state: text or '', stateColor}
function view(color: string, state: CycleState, s: Settings) {
	const css = cssColor(color);
	const on = state.toggle || state.hold;
	const showState = s.showState && (on || s.showOff);
	return {
		swatch: s.showSwatch ? css || 'rgba(0, 0, 0, 0)' : null,
		value: s.showValue ? String(color || '').replace(/"/g, '').trim().split(/\s+/).slice(0, 3).join(' ') : '',
		state: showState ? (on ? 'Cycle on' : 'Cycle off') : '',
		stateColor: on ? s.onColor : s.offColor
	};
}

// ---- Panorama ----

// panorama_reload loads this file again with the old copy's scheduled reads still running: each load takes
// a new number in Panorama's global object, and a loop whose number isn't the latest stops.
const GLOBAL = UiToolkitAPI.GetGlobalObject() as Record<string, any>;
const GEN = (GLOBAL['MovekitPaintHudGen'] = (GLOBAL['MovekitPaintHudGen'] || 0) + 1);
const live = () => GLOBAL['MovekitPaintHudGen'] === GEN;
GLOBAL['MovekitPaintCycle'] = GLOBAL['MovekitPaintCycle'] || { toggle: false, hold: false };

const settings: Settings = { ...DEFAULTS };
let panel: GenericPanel | null = null;
let shown = ''; // what was drawn last, so an unchanged frame draws nothing

function setting(name: string) {
	try {
		return GameInterfaceAPI.GetSettingString(name);
	} catch {
		return '';
	}
}

function getPanel(): GenericPanel {
	if (panel && panel.IsValid()) return panel;
	const ctx = $.GetContextPanel();
	const root = ctx.GetParent() ?? ctx;
	const old = root.FindChildTraverse(ID);
	if (old && old.IsValid()) {
		panel = old;
		return panel;
	}
	panel = $.CreatePanel('Panel', root, ID, { style: 'flow-children: right; width: 240px;' });
	return panel;
}

function draw(force = false) {
	const v = view(setting('mom_paint_color'), GLOBAL['MovekitPaintCycle'], settings);
	const key = JSON.stringify([v, settings]);
	if (!force && key === shown) return;
	shown = key;
	const p = getPanel();
	p.RemoveAndDeleteChildren();
	const font = String(settings.font || '').replace(/"/g, '');
	const size = Math.max(6, +settings.fontSize || 18);
	const text = (t: string, color: string) =>
		$.CreatePanel('Label', p, '', {
			text: t,
			style: `${font ? `font-family: "${font}";` : ''} font-size: ${size}px; font-weight: bold; color: ${color};
				vertical-align: center; margin-right: 8px; text-shadow: 0px 1px 4px 2px rgba(0, 0, 0, 0.9);`
		});
	if (v.swatch) {
		const sw = Math.max(4, +settings.swatchSize || 28);
		$.CreatePanel('Panel', p, '', {
			style: `width: ${sw}px; height: ${sw}px; background-color: ${v.swatch}; border: 2px solid rgba(255, 255, 255, 0.8);
				border-radius: 4px; vertical-align: center; margin-right: 8px; box-shadow: 0px 1px 4px 2px rgba(0, 0, 0, 0.7);`
		});
	}
	if (v.value) text(v.value, settings.fontColor);
	if (v.state) text(v.state, v.stateColor);
}

function poll() {
	if (!live()) return;
	GLOBAL['MovekitPaintCycle'] = nextState(GLOBAL['MovekitPaintCycle'], setting('hostname'));
	draw();
	$.Schedule(POLL_S, poll);
}

function customizerProps() {
	const dynamicStyles: Record<string, any> = {};
	for (const [id, name, type, children, extra] of STYLES) {
		if (type === NONE) {
			dynamicStyles[id] = { name, type, expandable: true, children: (children || []).map((styleID) => ({ styleID })) };
		} else if (id === 'backgroundColor') {
			dynamicStyles[id] = { name, type, styleProperty: 'backgroundColor' };
		} else {
			dynamicStyles[id] = {
				name,
				type,
				...(extra?.range ? { settingProps: { ...extra.range } } : {}),
				callbackFunc: (_: unknown, value: unknown) => {
					settings[id] = value;
					draw(true);
				}
			};
		}
	}
	return { name: 'Paint Colour', resizeX: true, resizeY: false, dynamicStyles };
}

// Settings the loaded layout has no value for are left out until the next map load (see JHUD's fitLayout:
// the customizer throws on them after an update and a panorama_reload).
function fitLayout(props: Record<string, any>, values: Record<string, unknown> | null): Record<string, any> {
	if (!values) return props;
	const keep = (id: string) => props.dynamicStyles[id].type === NONE || values[id] !== undefined;
	const dynamicStyles: Record<string, any> = {};
	for (const [id, style] of Object.entries(props.dynamicStyles as Record<string, any>)) {
		if (!keep(id)) continue;
		dynamicStyles[id] = style.children ? { ...style, children: style.children.filter((c: any) => props.dynamicStyles[c.styleID] && keep(c.styleID)) } : style;
	}
	return { ...props, dynamicStyles };
}

function register() {
	const h = GLOBAL['HudCustomizerHandler'];
	if (!h) return;
	const layout = h.constructor?.presetLayout ?? h.presetLayout;
	const values = layout ? (layout[ID]?.dynamicStyles ?? {}) : null;
	try {
		h.loadComponent(getPanel(), fitLayout(customizerProps(), values));
	} catch (e) {
		$.Msg(`${ID}: the HUD customizer refused the panel (${e}); it shows with its defaults`);
	}
	draw(true);
}

$.RegisterForUnhandledEvent('HudCustomizer_Ready', () => {
	if (live()) register();
});
// HudCustomizer_Ready comes only at a map load; after panorama_reload in a map, register now
if (GLOBAL['HudCustomizerHandler']?.customizerReady) register();
poll();
