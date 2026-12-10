// The Paint Utilities section (paint-utilities/hub_section.py): its two switches and the colour cycle
// (cycle-page.js), saved together by Apply (apply), the saved paint per map and the Steam launch option.
// Shared parts: movekit/web/section.js.
"use strict";

(() => {
	const { $, el, call, copy, toast } = mk;
	let loadOn = false; // mk_loadpaint works: saving on, or loading while it's off
	let dirty = false;

	function setDirty(on) {
		dirty = on;
		$("ps-title").textContent = "Paint Utilities" + (on ? " •" : "");
	}
	const changed = () => setDirty(true);
	psCycle.onChange = changed;

	function showLaunch(l) {
		$("ps-launch").textContent = l.text;
		$("ps-launch-note").textContent = l.note;
	}

	function showSaved(maps) {
		const box = $("ps-saved");
		box.replaceChildren();
		if (!maps.length) {
			box.textContent = "None yet.";
			return;
		}
		box.classList.remove("muted");
		for (const m of maps) {
			const later = m.decals - m.ready;
			const parts = [`${m.decals} decal${m.decals === 1 ? "" : "s"} in ${m.strokes} stroke${m.strokes === 1 ? "" : "s"}`,
				!loadOn ? "loading is off"
					: !later ? "mk_loadpaint brings it back"
					: !m.ready ? "comes back after the next game start"
					: `mk_loadpaint brings back ${m.ready}, the other ${later} after the next game start`];
			if (m.stuck) parts.push(`${m.stuck} points couldn't be placed`);
			box.append(el("div", { className: "ps-map" }, el("b", { textContent: m.map }),
				el("span", { className: "muted", textContent: parts.join(" · ") }),
				el("button", { textContent: "Delete", title: `Delete the saved paint on ${m.map}`,
					onclick: (e) => drop(m.map, e.target) })));
		}
	}

	// one map's Delete in the saved paint list (hub_section.delete), after an are-you-sure
	async function drop(map, btn) {
		if (!confirm(`Are you sure you want to delete the saved paint on ${map}? This can't be undone.\n\n` +
			"A game that is open can still load it until panorama_reload or a restart."))
			return;
		btn.disabled = true;
		try {
			show(await call("delete", { name: map }, "Not deleted"));
			toast(`Deleted the saved paint on ${map}`);
		} finally {
			btn.disabled = false;
		}
	}

	// the decal limit's number field that goes with its mode
	function showDecals() {
		const mode = $("ps-decals-mode").value;
		$("ps-decals-ratio-row").hidden = mode !== "ratio";
		$("ps-decals-number-row").hidden = mode !== "number";
	}

	// the decal limit as apply takes it; a field left empty or bad is kept as saved (install.clean_decals)
	function decalsForm() {
		return { decals_mode: $("ps-decals-mode").value, decals_ratio: Number($("ps-decals-ratio").value),
			decals_number: Number($("ps-decals-number").value) };
	}

	// changes not applied yet stay on the page when it loads again (after the buttons below)
	function show(data) {
		$("ps-sub").textContent = "Version " + data.version;
		$("ps-problem").hidden = !data.problem;
		$("ps-problem").textContent = data.problem || "";
		$("ps-apply").disabled = !!data.problem;
		if (!dirty) {
			$("ps-save").checked = data.settings.save;
			$("ps-load-off").checked = data.settings.load_off;
			$("ps-decals-mode").value = data.settings.decals_mode;
			$("ps-decals-ratio").value = data.settings.decals_ratio;
			$("ps-decals-number").value = data.settings.decals_number;
			showDecals();
		}
		loadOn = data.settings.save || data.settings.load_off;
		showSaved(data.saved);
		showLaunch(data.launch);
		psCycle.show(data, dirty); // the colour cycle and Paint HUD cards (cycle-page.js)
	}

	$("ps-apply").onclick = async () => {
		const btn = $("ps-apply");
		btn.disabled = true;
		try {
			const data = await call("apply", { save: $("ps-save").checked, load_off: $("ps-load-off").checked,
				cycle: psCycle.form(), decals: decalsForm() }, "Not saved");
			setDirty(false);
			show(data);
			toast(data.live ? "Saved. On in the game now (Save paint and the decal limit after panorama_reload)"
				: "Saved. It takes effect at the next game start", false, 6);
		} finally {
			btn.disabled = false;
		}
	};
	// the three buttons: Python sends the command to the open game and reads its answer from yaw.log
	async function run(what) {
		if (what === "clear" && !confirm("Delete the saved paint of the map you are on? Paint on screen stays until the map reloads."))
			return;
		const out = $("ps-run-out");
		const buttons = ["save", "load", "clear"].map((w) => $("ps-run-" + w));
		buttons.forEach((b) => (b.disabled = true));
		out.replaceChildren();
		try {
			const r = await call("run", { what }, "Not sent");
			for (const [i, m] of r.messages.entries()) {
				// not sent: the last line is the command to type, click to copy
				out.append(!r.sent && i === r.messages.length - 1
					? el("div", {}, el("code", { textContent: m, title: "Copy", onclick: () => copy(m) }))
					: el("div", { textContent: m }));
			}
			if (r.sent) call("load", {}, "Couldn't load").then(show);
		} finally {
			buttons.forEach((b) => (b.disabled = false));
		}
	}
	for (const w of ["save", "load", "clear"]) $("ps-run-" + w).onclick = () => run(w);

	// a save typed in the game's console shows in the list when the hub window comes to the front again;
	// only the list, so nothing else on the page (an open colour picker) is redrawn
	window.addEventListener("focus", () => call("load", {}, "Couldn't load").then((data) => showSaved(data.saved)));

	$("ps-save").onchange = changed;
	$("ps-load-off").onchange = changed;
	$("ps-decals-mode").onchange = () => {
		showDecals();
		changed();
	};
	$("ps-decals-ratio").oninput = changed;
	$("ps-decals-number").oninput = changed;
	mk.leaveGuard(() => dirty, "Paint Utilities");

	$("ps-launch-refresh").onclick = async () => showLaunch(await call("launch_option", {}, "Couldn't read Steam"));
	$("ps-launch-copy").onclick = () => copy($("ps-launch").textContent);
	call("load", {}, "Couldn't load").then(show);
})();
