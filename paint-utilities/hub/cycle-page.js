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

	// A colour edit never redraws the palette: WebKitGTK fires change at the first press in its picker, and a
	// redraw then would throw away the input the open picker is bound to, so the rest of a drag in it was lost
	// and the first press's colour kept. Add, remove, reset and reorder redraw, with no picker open.
	function showPalette() {
		const box = $("pc-palette");
		box.replaceChildren(...s.palette.map((c, i) => {
			const pick = el("input", { type: "color", value: hex(c), title: c.join(" ") + ". Drag to reorder" });
			pick.oninput = pick.onchange = () => {
				s.palette[i] = fromHex(pick.value, c[3]);
				pick.title = s.palette[i].join(" ") + ". Drag to reorder";
				onChange();
			};
			const drop = el("button", { textContent: "×", title: "Remove", disabled: s.palette.length < 2 });
			drop.onclick = () => {
				s.palette.splice(i, 1);
				save();
			};
			const swatch = el("div", { className: "pc-swatch" }, pick, drop);
			swatch.dataset.i = i;
			return swatch;
		}));
	}

	// The colours can be dragged into another order, with pointer events as hub.js's dragOrder (HTML5 drag and
	// drop didn't work in the hub's WebKitGTK window). A press becomes a drag once it moves a few pixels, so a
	// plain click still opens the picker; the dragged colour takes the place of the one under the pointer.
	// Escape puts it back.
	function dragPalette(box) {
		let swatch = null;    // the swatch pressed
		let startX = 0, startY = 0;
		let dragging = false;
		let eatClick = false; // the click a drag's release makes must not open the picker or remove a colour

		const stop = (keep) => {
			if (!swatch) return;
			const was = dragging;
			swatch.classList.remove("dragging");
			box.classList.remove("pc-dragging");
			swatch = null;
			dragging = false;
			if (!was) return;
			eatClick = true;
			setTimeout(() => { eatClick = false; }, 0);
			const order = [...box.children].map((n) => Number(n.dataset.i));
			if (!keep || order.every((v, i) => v === i)) return showPalette(); // put back, or nothing moved
			s.palette = order.map((i) => s.palette[i]);
			save();
		};

		box.addEventListener("dragstart", (e) => e.preventDefault());
		box.addEventListener("pointerdown", (e) => {
			const sw = e.target.closest(".pc-swatch");
			if (!sw || e.button !== 0) return;
			swatch = sw;
			startX = e.clientX;
			startY = e.clientY;
		});
		box.addEventListener("pointermove", (e) => {
			if (!swatch) return;
			if (!(e.buttons & 1)) return stop(false); // let go outside the window
			if (!dragging) {
				if (Math.hypot(e.clientX - startX, e.clientY - startY) < 5) return;
				dragging = true;
				swatch.setPointerCapture(e.pointerId);
				swatch.classList.add("dragging");
				box.classList.add("pc-dragging");
			}
			const over = [...box.children].find((n) => {
				if (n === swatch) return false;
				const r = n.getBoundingClientRect();
				return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
			});
			if (!over) return;
			const kids = [...box.children];
			box.insertBefore(swatch, kids.indexOf(over) > kids.indexOf(swatch) ? over.nextSibling : over);
		});
		box.addEventListener("pointerup", () => stop(true));
		box.addEventListener("pointercancel", () => stop(false));
		box.addEventListener("lostpointercapture", () => stop(true));
		box.addEventListener("click", (e) => {
			if (!eatClick) return;
			e.preventDefault();
			e.stopPropagation();
		}, true);
		document.addEventListener("keydown", (e) => {
			if (e.key === "Escape" && dragging) stop(false);
		});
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
	dragPalette($("pc-palette"));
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
