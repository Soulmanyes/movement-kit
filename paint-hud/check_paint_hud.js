#!/usr/bin/env node
// Checks paint-hud/panorama/scripts/hud/movekit-paint-hud.ts in node, with Panorama stubbed (types stripped,
// as jhud/check_jhud.js does).
//
// Usage: node paint-hud/check_paint_hud.js   (exits 1 on the first failure)
//
// Covers: the customizer settings (every STYLES row has a DEFAULTS value and sits in one group) against
// install.py's hud_default.kv3 entry (same keys, same values); the hostname values against
// paint-utilities/colorcycle.py's; cssColor, nextState and view; the Panorama side: the panel shows the swatch
// and the state, follows the paint colour and the cycle's state, keeps the state over panorama_reload, and
// the old load's poll stops after it.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { stripTypeScriptTypes } = require('module');

const TS = path.join(__dirname, 'panorama/scripts/hud/movekit-paint-hud.ts');
const INSTALL = path.join(__dirname, 'install.py');
const CYCLE = path.join(__dirname, '..', 'paint-utilities', 'colorcycle.py');

function fail(msg) {
	console.error('FAIL: ' + msg);
	process.exit(1);
}
function expect(got, want, what) {
	const g = JSON.stringify(got);
	const w = JSON.stringify(want);
	if (g !== w) fail(`${what}:\n got  ${g}\n want ${w}`);
}

// ---- Panorama stubs ----
class FakePanel {
	constructor(type, parent, id, props) {
		this.type = type;
		this.id = id;
		this.text = props && props.text;
		this.styleText = (props && props.style) || '';
		this.children = [];
		this.visible = true;
		this.valid = true;
		this.parent = parent;
		if (parent) parent.children.push(this);
	}
	IsValid() { return this.valid; }
	GetParent() { return this.parent; }
	FindChildTraverse(id) {
		for (const c of this.children) {
			if (c.id === id) return c;
			const f = c.FindChildTraverse(id);
			if (f) return f;
		}
		return null;
	}
	RemoveAndDeleteChildren() { this.children = []; }
}
const hud = new FakePanel('Hud', null, 'Hud');
const timer = new FakePanel('MomHudTimer', hud, 'Timer');
let schedules = [];
let loaded = null;
const cvars = { mom_paint_color: '204 0 173 255', hostname: 'Momentum' };
const GLOBAL = { HudCustomizerHandler: { customizerReady: true, loadComponent: (p, props) => { loaded = { p, props }; } } };
const stubs = {
	$: {
		GetContextPanel: () => timer,
		CreatePanel: (type, parent, id, props) => new FakePanel(type, parent, id, props),
		RegisterForUnhandledEvent: () => {},
		Schedule: (s, fn) => { schedules.push({ s, fn }); },
		Msg: () => {}
	},
	GameInterfaceAPI: { GetSettingString: (n) => cvars[n] ?? '' },
	UiToolkitAPI: { GetGlobalObject: () => GLOBAL },
	console
};
const src = stripTypeScriptTypes(fs.readFileSync(TS, 'utf8'), { mode: 'strip' });
function loadScript() {
	const ctx = { ...stubs };
	vm.createContext(ctx);
	vm.runInContext(`${src}
globalThis.__api = { DEFAULTS, STYLES, NONE, HOLD, TOGGLE_ON, TOGGLE_OFF, cssColor, nextState, view, settings };`, ctx);
	return ctx.__api;
}
const tick = () => { const s = schedules; schedules = []; s.forEach((x) => x.fn()); return s.length; };

const api = loadScript();

// ---- settings against install.py's kv3 entry ----
const ids = api.STYLES.filter((r) => r[2] !== api.NONE).map((r) => r[0]);
expect([...ids].sort(), Object.keys(api.DEFAULTS).sort(), 'every setting row has a default and back');
const grouped = api.STYLES.flatMap((r) => r[3] || []);
expect([...grouped].sort(), [...ids].sort(), 'every setting sits under exactly one row');
const entry = /ENTRY = """([\s\S]*?)"""/.exec(fs.readFileSync(INSTALL, 'utf8'));
if (!entry) fail('ENTRY not found in install.py');
const dyn = /dynamicStyles = \s*\{([\s\S]*?)\}/.exec(entry[1]);
const kv = {};
for (const m of dyn[1].matchAll(/^\s*(\w+) = (.+?)\s*$/gm)) {
	const v = m[2];
	kv[m[1]] = v === 'true' ? true : v === 'false' ? false : /^"/.test(v) ? v.slice(1, -1) : Number(v);
}
expect(kv, Object.fromEntries(Object.keys(kv).map((k) => [k, api.DEFAULTS[k]])), 'kv3 values = DEFAULTS');
expect(Object.keys(kv).sort(), Object.keys(api.DEFAULTS).sort(), 'kv3 keys = DEFAULTS keys');
if (!/^    MovekitPaintHud = \n/.test(entry[1])) fail('kv3 entry is not for the panel id MovekitPaintHud');

// ---- the hostname values are Paint Utilities' ----
{
	if (!fs.existsSync(CYCLE)) fail('paint-utilities/colorcycle.py not found');
	const py = fs.readFileSync(CYCLE, 'utf8');
	const val = (name) => (new RegExp(`${name}[^\\n]*`).exec(py) || [''])[0];
	if (!val('STATE_DOWN, STATE_UP, STATE_HOLD =').includes(`"${api.HOLD}"`)) fail('HOLD is not colorcycle.STATE_HOLD');
	const t = val('STATE_TOGGLE_ON, STATE_TOGGLE_OFF =');
	if (!t.includes(`"${api.TOGGLE_ON}", "${api.TOGGLE_OFF}"`)) fail('TOGGLE_ON/OFF are not colorcycle\'s');
}

// ---- plain functions ----
expect(api.cssColor('204 0 173 255'), 'rgba(204, 0, 173, 1)', 'cssColor');
expect(api.cssColor('"10 20 30 0"'), 'rgba(10, 20, 30, 0)', 'cssColor, quoted, alpha 0');
expect(api.cssColor('1 2 3'), 'rgba(1, 2, 3, 1)', 'cssColor without alpha');
expect([api.cssColor(''), api.cssColor('1 2 x 4'), api.cssColor('1 2 300 4')], [null, null, null], 'cssColor junk');
let st = { toggle: false, hold: false };
const seq = ['mkpcol1', 'mkpaint1', 'mkpaint0', 'mkpaintsave', 'mkpcol0', 'mkpaint1h', 'mkpaint0'];
const states = seq.map((h) => (st = api.nextState(st, h)));
expect(states.map((x) => [x.toggle, x.hold]),
	[[true, false], [true, false], [true, false], [true, false], [false, false], [false, true], [false, false]],
	'nextState: toggle latches through paint and commands, hold only while mkpaint1h');
const D = { ...api.DEFAULTS };
expect(api.view('1 2 3 255', { toggle: true, hold: false }, D),
	{ swatch: 'rgba(1, 2, 3, 1)', value: '', state: 'Cycle on', stateColor: D.onColor }, 'view: on');
expect(api.view('1 2 3 255', { toggle: false, hold: false }, { ...D, showOff: false, showValue: true, showSwatch: false }),
	{ swatch: null, value: '1 2 3', state: '', stateColor: D.offColor }, 'view: off hidden, numbers, no swatch');

// ---- Panorama side ----
expect(loaded && loaded.props.name, 'Paint Colour', 'registered with the customizer');
expect('gamemode' in loaded.props, false, 'every gamemode');
const panel = hud.FindChildTraverse('MovekitPaintHud');
const swatch = () => panel.children.find((c) => c.type === 'Panel');
const label = () => panel.children.filter((c) => c.type === 'Label').map((c) => c.text);
if (!swatch() || !swatch().styleText.includes('rgba(204, 0, 173, 1)')) fail('swatch in the paint colour');
expect(label(), ['Cycle off'], 'state off at first');
cvars.hostname = 'mkpcol1';
cvars.mom_paint_color = '0 255 0 255';
tick();
expect([swatch().styleText.includes('rgba(0, 255, 0, 1)'), label()], [true, ['Cycle on']], 'colour and toggle followed');
cvars.hostname = 'mkpaint1';
tick();
expect(label(), ['Cycle on'], 'the paint key keeps the toggle');
// panorama_reload: the state stays, the old poll stops
const before = schedules.length;
const api2 = loadScript();
expect(before, 1, 'one poll scheduled');
tick();
expect(schedules.length, 1, 'only the new load polls after a reload');
expect(api2.view(cvars.mom_paint_color, GLOBAL.MovekitPaintCycle, api2.DEFAULTS).state, 'Cycle on', 'state kept over the reload');

console.log('check_paint_hud.js: all passed');
