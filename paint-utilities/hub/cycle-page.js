// The colour cycle and Paint HUD cards of the Paint Utilities section (colorcycle.py). paint-page.js loads the
// section's data, hands it to psCycle.show, marks the page changed through psCycle.onChange and sends
// psCycle.form() with the page's Apply (hub_section.apply). paint-page.js loads
// the section's data and hands it to psCycle.show. Shared parts: movekit/web/section.js.
"use strict";

const psCycle = (() => {
	const { $, el, call, note, toast } = mk;
	let s = null; // the cycle settings on the page: cycle_mode, cycle_keys, own_keys, toggle_key, palette
	let onChange = () => {};
	let keyInfo = null;
	let hudKey = "paint-hud";
	const DEFAULT = [[255, 255, 255, 255], [255, 0, 0, 255], [255, 128, 0, 255], [255, 255, 0, 255],
		[0, 255, 0, 255], [0, 255, 255, 255], [0, 64, 255, 255], [204, 0, 173, 255], [0, 0, 0, 255]]; // colorcycle.DEFAULT_PALETTE

	const hex = (c) => "#" + c.slice(0, 3).map((v) => v.toString(16).padStart(2, "0")).join("");
	const fromHex = (h, a) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)).concat(a);

	function showKeys(notes) {
		const name = (k) => k || "None";
		$("pc-cycle-next").textContent = name(s.cycle_keys.next);
		$("pc-cycle-prev").textContent = name(s.cycle_keys.prev);
		$("pc-toggle").textContent = name(s.toggle_key);
		$("pc-own-next").textContent = name(s.own_keys.next);
		$("pc-own-prev").textContent = name(s.own_keys.prev);
		$("pc-cycle-prev-clear").hidden = !s.cycle_keys.prev;
		$("pc-toggle-clear").hidden = !s.toggle_key;
		$("pc-own-next-clear").hidden = !s.own_keys.next;
		$("pc-own-prev-clear").hidden = !s.own_keys.prev;
		for (const id of ["cycle_next", "cycle_prev", "own_next", "own_prev", "toggle"])
			note(`pc-${id.replace("_", "-")}-note`, notes[id]);
		$("pc-problems").textContent = notes.problems.length ? "⚠ The cycle is off until this is fixed: " + notes.problems.join(". ") : "";
	}

	function showMode() {
		$("pc-mode").value = s.cycle_mode;
		document.querySelectorAll("[data-cycle]").forEach((r) => (r.hidden = s.cycle_mode === "off"));
		document.querySelectorAll("[data-toggle]").forEach((r) => (r.hidden = s.cycle_mode !== "toggle"));
		$("pc-mode-note").textContent = {
			off: "Only the own keys below step the colour",
			hold: "Hold the paint key and use the keys below; let go and they do what they did before",
			toggle: "The toggle key switches the keys below between colours and what they did before",
		}[s.cycle_mode];
	}

	function showPalette() {
		const box = $("pc-palette");
		box.replaceChildren(...s.palette.map((c, i) => {
			const pick = el("input", { type: "color", value: hex(c), title: c.join(" ") });
			pick.onchange = () => {
				s.palette[i] = fromHex(pick.value, c[3]);
				save();
			};
			const drop = el("button", { textContent: "×", title: "Remove", disabled: s.palette.length < 2 });
			drop.onclick = () => {
				s.palette.splice(i, 1);
				save();
			};
			return el("div", { className: "pc-swatch" }, pick, drop);
		}));
	}

	function showHud(hud) {
		hudKey = hud.key;
		$("pc-hud-state").textContent = hud.installed
			? "Installed. Set it up in the HUD customizer (Paint Colour)"
			: "Not installed";
		$("pc-hud-install").hidden = hud.installed;
	}

	const copy = (all) => ({ cycle_mode: all.cycle_mode, cycle_keys: { ...all.cycle_keys }, own_keys: { ...all.own_keys },
		toggle_key: all.toggle_key, palette: all.palette.map((c) => [...c]) });

	// data: load()'s. keep: the page has changes not applied yet, which stay
	function show(data, keep = false) {
		keyInfo = data.key_info;
		showHud(data.hud);
		if (keep) return;
		s = copy(data.settings);
		showMode();
		showKeys(data.keys);
		showPalette();
	}

	// an edit: shown at once, the page marked changed, what the picked keys do now asked again
	async function save() {
		showMode();
		showPalette();
		onChange();
		try {
			showKeys(await call("key_notes", { s }, "Couldn't check the keys"));
		} catch {
			/* the old notes stay */
		}
	}

	function pickKey(title, set) {
		mk.keys.open(title, keyInfo, (name) => {
			set(name.toUpperCase());
			save();
		});
	}

	$("pc-mode").onchange = () => {
		s.cycle_mode = $("pc-mode").value;
		save();
	};
	$("pc-cycle-next-change").onclick = () => pickKey("Next colour key", (k) => (s.cycle_keys.next = k));
	$("pc-cycle-prev-change").onclick = () => pickKey("Previous colour key", (k) => (s.cycle_keys.prev = k));
	$("pc-cycle-prev-clear").onclick = () => { s.cycle_keys.prev = ""; save(); };
	$("pc-toggle-change").onclick = () => pickKey("Toggle key", (k) => (s.toggle_key = k));
	$("pc-toggle-clear").onclick = () => { s.toggle_key = ""; save(); };
	$("pc-own-next-change").onclick = () => pickKey("Own next colour key", (k) => (s.own_keys.next = k));
	$("pc-own-next-clear").onclick = () => { s.own_keys.next = ""; save(); };
	$("pc-own-prev-change").onclick = () => pickKey("Own previous colour key", (k) => (s.own_keys.prev = k));
	$("pc-own-prev-clear").onclick = () => { s.own_keys.prev = ""; save(); };
	$("pc-add").onclick = () => {
		s.palette.push([255, 255, 255, 255]);
		save();
	};
	$("pc-reset").onclick = () => {
		if (!confirm("Go back to the default colours?")) return;
		s.palette = DEFAULT.map((c) => [...c]);
		save();
	};
	// the Modules page's install, from here: the module comes from its GitHub release
	$("pc-hud-install").onclick = async () => {
		const b = $("pc-hud-install");
		b.disabled = true;
		$("pc-hud-state").textContent = "Installing…";
		try {
			const reply = await hub.modules("install", { key: hudKey });
			if (!reply.ok) throw new Error(reply.error);
			toast("Paint HUD installed. Type panorama_reload in the game's console, or restart it");
		} catch (e) {
			toast("Not installed: " + e.message, true, 8);
		} finally {
			b.disabled = false;
			call("load", {}, "Couldn't load").then((data) => show(data, true));
		}
	};

	return { show, form: () => s, set onChange(fn) { onChange = fn; } };
})();
