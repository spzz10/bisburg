/* The Character tab (issue #8): the selected character as the game lays it out: worn items, belt, inventory,
   stash, cube, the shared stash's tabs, the mercenary, level and attributes, the skill tree. Item pictures and
   skill icons come from the player's own install (/api/images, /api/skill_icons); a tile without one shows its
   short name in the quality colour.

   Nothing here writes. Every control adds a step to `S.pending`; the whole list is tried on a copy of the Save
   folder (/api/change) and the tab then draws that copy, so the next change is made on what these made. "Do it"
   applies the plan the last trial gave (/api/apply), exactly like a chat request. Uses the page's own api(), $,
   st, poll() and detailsBlock(). */
const CV = (() => {
  const CELL = 36, GAP = 2, PITCH = CELL + GAP, PAD = 7;   // one grid cell in px (character.css --cell, --gap)
  const SLOT_LABEL = { head: "Helm", neck: "Amulet", torso: "Armor", "right hand": "Weapon", "left hand": "Shield",
    "right ring": "Ring", "left ring": "Ring", belt: "Belt", feet: "Boots", gloves: "Gloves" };
  const SWAP_OF = { "right hand": "swap right", "left hand": "swap left" };
  const QLABEL = { inferior: "Inferior", normal: "Normal", superior: "Superior", magic: "Magic", set: "Set", rare: "Rare",
    unique: "Unique", crafted: "Crafted", runeword: "Runeword", tempered: "Tempered" };
  const S = { name: null, view: null, pending: [], plan: null, sel: null, doll: "char", swap: 1, place: "inventory",
    skillTab: null, drag: null, busy: false, note: null, stale: true, skillEdit: null, skT: null, grant: true };
  const PICS = new Map(), WAIT = new Map(), ICONS = new Map();
  let picTimer = null;
  const root = () => $("#view-character");

  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "style") Object.assign(e.style, v);
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids.flat(Infinity)) if (c !== null && c !== undefined && c !== false) e.append(c);
    return e;
  }
  const clean = (s) => String(s ?? "").replace(/(?:Ã¿|ÿ)c./g, "");
  const fmt = (n) => (n === null || n === undefined || n === "" ? "–" : Number(n).toLocaleString("en-US"));
  const initials = (s) => String(s || "?").split(/\s+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 3).toUpperCase();
  const qcls = (it) => (it.runeword ? "runeword" : QLABEL[it.quality] ? it.quality : "normal");
  const size = (it) => [it.w || 1, it.h || 1];
  function names(it) {
    const n = clean(it.name || it.code), base = clean(it.base || "");
    if (base && n.endsWith(` (${base})`)) return [n.slice(0, -(base.length + 3)), base];
    return [n, base && !n.includes(base) ? base : ""];
  }
  function tileLabel(it, w) {
    const [title] = names(it);
    if (w > 1) return title;
    const base = clean(it.base || title);
    if (/ Rune$/.test(base)) return base.replace(/ Rune$/, "");
    return base.split(/\s+/).length === 1 ? base.slice(0, 5) : initials(base);
  }

  /* ---- pictures: asked for in batches, kept for the session */
  function pic(it, cls) {
    if (!it.inv) return null;
    const name = String(it.inv).toLowerCase();
    if (PICS.get(name) === null) return null;
    const im = h("img", { class: cls || "pic", alt: "", draggable: "false" });
    im.addEventListener("load", () => im.parentElement && im.parentElement.classList.add("has-img"));
    im.addEventListener("error", () => im.remove());
    if (PICS.has(name)) { im.src = PICS.get(name); return im; }
    if (!WAIT.has(name)) WAIT.set(name, []);
    WAIT.get(name).push(im);
    clearTimeout(picTimer); picTimer = setTimeout(loadPics, 30);
    return im;
  }
  async function loadPics() {
    const all = Array.from(WAIT.keys()).filter((n) => !PICS.has(n)).sort();
    for (let i = 0; i < all.length; i += 64) {
      const chunk = all.slice(i, i + 64);
      let got = {};
      try { got = (await api("/api/images", { names: chunk })).images || {}; } catch (e) { continue; }
      for (const n of chunk) {
        PICS.set(n, got[n] ? `data:image/png;base64,${got[n]}` : null);
        for (const im of WAIT.get(n) || []) { if (got[n]) im.src = PICS.get(n); else im.remove(); }
        WAIT.delete(n);
      }
    }
  }
  function skillIcons(cls) {
    if (!ICONS.has(cls)) {
      ICONS.set(cls, api("/api/skill_icons", { class: cls }).then((r) => { ICONS.set(cls, r.icons || {}); drawSkills(); })
        .catch(() => ICONS.set(cls, {})));
    }
    const v = ICONS.get(cls);
    return v && typeof v.then !== "function" ? v : {};
  }

  /* ---- loading and the pending changes */
  async function load() {
    if (!S.name) { S.view = null; render(); return; }
    S.busy = true;
    let r;
    try { r = await api("/api/character", { name: S.name }); } catch (e) { r = { error: "BISburg did not answer." }; }
    S.busy = false; S.stale = false;
    if (r.error) { S.view = null; S.note = { text: r.error, cls: "err" }; render(); return; }
    S.view = r.view; S.pending = []; S.plan = null; S.skillEdit = null;
    render();
  }
  /* Try `steps` on a copy. `kept`: how many of them the last good trial already held; when a later one is
     refused the tab stays as it was and says why, when an earlier one is (the files changed underneath)
     everything unsaved is dropped. */
  async function replan(steps, kept) {
    if (!steps.length) return load();
    if (S.busy) return;
    S.busy = true; busyMark();
    let r;
    try { r = await api("/api/change", { name: S.name, steps }); } catch (e) { r = { error: "BISburg did not answer." }; }
    S.busy = false;
    if (r.error) {
      if (r.failed !== undefined && r.failed < kept) {
        S.note = { text: `${r.error} The changes that were not saved yet are dropped.`, cls: "err" };
        return load();
      }
      S.note = { text: r.error, cls: "err" }; S.skillEdit = null; render(); return;
    }
    S.pending = steps; S.plan = r; S.view = r.view; S.sel = null; S.note = null; S.skillEdit = null;
    render();
  }
  const push = (...steps) => replan(S.pending.concat(steps), S.pending.length);
  async function doIt() {
    if (!S.plan || !S.plan.id || S.busy) return;
    S.busy = true; busyMark("Saving (a backup is kept)…");
    let res;
    try { res = await api("/api/apply", { id: S.plan.id }); } catch (e) { res = { error: "BISburg did not answer." }; }
    S.busy = false;
    const n = (res.done || []).length;
    if (!n && /no longer waiting/.test(res.error || "")) {   // a chat request took the plan's place: try again
      await replan(S.pending, S.pending.length);
      S.note = { text: "The plan was worked out again. Check it and press Do it once more.", cls: "warn" }; render(); return;
    }
    S.note = res.error ? { text: (n ? `${n} saved, then: ` : "") + res.error, cls: "err" }
      : { text: `Saved ${n} change${n === 1 ? "" : "s"}. A backup was kept: "Undo last change" puts it back.`, cls: "done" };
    await load(); poll();
  }

  /* ---- item tiles and the tooltip */
  const isSel = (owner, it) => !!S.sel && S.sel.owner === owner && S.sel.key === it.key;
  function tile(owner, it, w, hh) {
    const t = h("div", { class: `it q-${qcls(it)}${w === 1 ? " tiny" : ""}${isSel(owner, it) ? " sel" : ""}`, draggable: "true",
      tabindex: "0", role: "button", "aria-label": `${names(it)[0]}, ${it.where || ""}` });
    const p = pic(it);
    if (p) t.append(p);
    t.append(h("span", { class: "lbl", text: tileLabel(it, w) }));
    if (it.ethereal && w * hh > 1) t.append(h("span", { class: "eth", text: "eth" }));
    if (it.quantity > 1) t.append(h("span", { class: "qty", text: it.quantity }));
    const pick = () => { S.sel = isSel(owner, it) ? null : { owner, key: it.key }; hideTip(); render(); };
    t.addEventListener("click", pick);
    t.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    t.addEventListener("mouseenter", (e) => showTip(it, e));
    t.addEventListener("mousemove", moveTip);
    t.addEventListener("mouseleave", hideTip);
    t.addEventListener("dragstart", (e) => {
      const r = t.getBoundingClientRect();
      S.drag = { owner, key: it.key, it, w, h: hh,
        gx: Math.min(w - 1, Math.max(0, Math.floor((e.clientX - r.left) / PITCH))),
        gy: Math.min(hh - 1, Math.max(0, Math.floor((e.clientY - r.top) / PITCH))) };
      e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", it.key);
      hideTip(); t.classList.add("dragging");
    });
    t.addEventListener("dragend", endDrag);
    return t;
  }
  function endDrag() {
    S.drag = null;
    document.querySelectorAll(".cv .drop-ghost").forEach((g) => g.remove());
    document.querySelectorAll(".cv .dragging, .cv .drop-on").forEach((x) => x.classList.remove("dragging", "drop-on"));
  }
  function tipBox(it, foot) {
    const [title, sub] = names(it), q = qcls(it);
    const box = h("div", { class: "tt" });
    const big = pic(it, "tt-pic");
    if (big) box.append(h("div", { class: "tt-art" }, big));
    box.append(h("div", { class: `tt-name q-${q}`, text: title }));
    if (sub) box.append(h("div", { class: "tt-base", text: sub }));
    const tags = [QLABEL[q], it.ethereal ? "Ethereal" : "", it.unidentified ? "Unidentified" : "", it.ilvl ? `ilvl ${it.ilvl}` : ""].filter(Boolean);
    box.append(h("div", { class: "tt-tags", text: tags.join(" · ") }));
    const core = [];
    if (it.defense !== undefined && it.defense !== null) core.push(["Defense", fmt(it.defense)]);
    if (it.damage && it.damage.one) core.push(["One-hand damage", `${it.damage.one[0]}–${it.damage.one[1]}`]);
    if (it.damage && it.damage.two) core.push(["Two-hand damage", `${it.damage.two[0]}–${it.damage.two[1]}`]);
    if (it.durability) core.push(["Durability", String(it.durability)]);
    if (it.quantity !== undefined && it.quantity !== null) core.push(["Quantity", fmt(it.quantity)]);
    if (core.length) box.append(h("dl", { class: "tt-core" }, core.map(([k, v]) => [h("dt", { text: k }), h("dd", { text: v })])));
    const apart = Array.isArray(it.socket_lines);
    const lines = (apart ? it.own_lines : it.lines) || [];
    const lr = (apart ? it.own_line_rolls : it.line_rolls) || [], lm = (apart ? it.own_line_marks : it.line_marks) || [];
    const gc = (n) => ([1, 4, 8, 10, 11].includes(n) ? `gc-${n}` : null);
    if (lines.length) box.append(h("ul", { class: "tt-lines" }, lines.map((l, i) => h("li", { class: gc(lm[i] && lm[i].color) }, l,
      lr[i] && lr[i].range ? h("span", { class: `rr${lr[i].mark ? ` rr-${lr[i].mark}` : ""}`, text: ` [${lr[i].range}]` }) : null))));
    if (it.gem_lines) for (const [k, label] of [["weapon", "Weapons"], ["helm", "Armor and helms"], ["shield", "Shields"]]) {
      const g = it.gem_lines[k];
      if (g && g.length) box.append(h("div", { class: "tt-gem" }, h("span", { text: label }), h("ul", { class: "tt-lines" }, g.map((l) => h("li", { text: l })))));
    }
    if (it.sockets) {
      const s = it.socketed || [];
      box.append(h("div", { class: "tt-socks", text: `Sockets ${s.length}/${it.sockets}${s.length && !apart ? ` · ${s.map(clean).join(", ")}` : ""}` }));
      if (apart) for (const sk of it.socket_lines) box.append(h("div", { class: "tt-sock" },
        h("span", { class: `q-${sk.quality || "normal"}`, text: clean(sk.name) }),
        (sk.lines || []).length ? h("ul", { class: "tt-lines" }, sk.lines.map((l) => h("li", { text: l }))) : null));
    }
    const rq = it.req || {}, reqs = [["Level", rq.level], ["Strength", rq.str], ["Dexterity", rq.dex]].filter((r) => r[1]);
    if (reqs.length) box.append(h("div", { class: "tt-req", text: "Requires " + reqs.map(([k, v]) => `${k} ${v}`).join(", ") }));
    if (foot !== false) box.append(h("div", { class: "tt-foot", text: `${it.where || ""} · ${size(it).join("×")}` }));
    return box;
  }
  const tip = () => $("#cv-tip") || document.body.appendChild(h("div", { id: "cv-tip", hidden: true }));
  function showTip(it, e) { if (S.drag) return; const t = tip(); t.replaceChildren(tipBox(it)); t.hidden = false; moveTip(e); }
  function moveTip(e) {
    const t = tip();
    if (t.hidden) return;
    const w = t.offsetWidth, hh = t.offsetHeight;
    let x = e.clientX + 16, y = e.clientY + 14;
    if (x + w > innerWidth - 8) x = Math.max(8, e.clientX - w - 14);
    if (y + hh > innerHeight - 8) y = Math.max(8, innerHeight - hh - 8);
    t.style.left = `${x}px`; t.style.top = `${y}px`;
  }
  function hideTip() { const t = $("#cv-tip"); if (t) t.hidden = true; }

  /* ---- grids */
  const stashOwner = () => (S.view.stash || {}).owner || "shared";
  function placeItems(v, place) {
    if (place.startsWith("shared:")) { const tab = Number(place.slice(7)); return (v.stash.items || []).filter((i) => i.mode === 0 && i.location === tab); }
    return v.items.filter((i) => i.mode === 0 && String(i.where || "").startsWith(`${place} (`));
  }
  function placeDims(v, place) { return place.startsWith("shared:") ? v.stash.grid : (v.grids || {})[place]; }
  function grid(owner, where, dims, items) {
    const [cols, rows] = dims;
    const g = h("div", { class: "grid", style: { gridTemplateColumns: `repeat(${cols}, var(--cell))`, gridTemplateRows: `repeat(${rows}, var(--cell))` } });
    for (let i = 0; i < cols * rows; i++) g.append(h("div", { class: "cell", style: { gridColumn: `${(i % cols) + 1}`, gridRow: `${Math.floor(i / cols) + 1}` } }));
    for (const it of items) {
      const [w, hh] = size(it), t = tile(owner, it, w, hh);
      t.style.gridColumn = `${it.x + 1} / span ${w}`; t.style.gridRow = `${it.y + 1} / span ${hh}`;
      g.append(t);
    }
    let ghost = null;
    const at = (e) => {
      const r = g.getBoundingClientRect(), d = S.drag;
      const x = Math.floor((e.clientX - r.left - PAD) / PITCH) - d.gx, y = Math.floor((e.clientY - r.top - PAD) / PITCH) - d.gy;
      const inside = x >= 0 && y >= 0 && x + d.w <= cols && y + d.h <= rows;
      const hit = items.some((o) => !(d.owner === owner && o.key === d.key) && o.x < x + d.w && x < o.x + (o.w || 1) && o.y < y + d.h && y < o.y + (o.h || 1));
      return { x, y, ok: inside && !hit };
    };
    g.addEventListener("dragover", (e) => {
      if (!S.drag) return;
      const p = at(e);
      if (!ghost) { ghost = h("div", { class: "drop-ghost" }); g.append(ghost); }
      const cx = Math.max(0, Math.min(cols - S.drag.w, p.x)), cy = Math.max(0, Math.min(rows - S.drag.h, p.y));
      ghost.classList.toggle("no", !p.ok);
      ghost.style.gridColumn = `${cx + 1} / span ${S.drag.w}`; ghost.style.gridRow = `${cy + 1} / span ${S.drag.h}`;
      if (p.ok) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }
    });
    g.addEventListener("dragleave", (e) => { if (!g.contains(e.relatedTarget) && ghost) { ghost.remove(); ghost = null; } });
    g.addEventListener("drop", (e) => {
      e.preventDefault();
      if (!S.drag) return;
      const p = at(e), d = S.drag;
      endDrag(); ghost = null;
      if (!p.ok) return;
      if (d.owner === "merc") return push({ op: "merc_unequip", args: { name: S.name, slot: slotOf(d.it), where, x: p.x, y: p.y } });
      if (d.owner === owner && d.it.mode === 0 && d.it.x === p.x && d.it.y === p.y && items.includes(d.it)) return;
      const args = { owner: d.owner, key: d.key, where, x: p.x, y: p.y };
      if (owner !== d.owner) args.to_owner = owner;
      push({ op: "item_move", args });
    });
    return g;
  }
  function gridCol(v) {
    const places = [["inventory", "Inventory"], ["stash", "Stash"], ["cube", "Cube"]].filter(([k]) => (v.grids || {})[k]);
    const tabs = v.stash && v.stash.grid ? v.stash.tabs || 0 : 0;
    if (!places.some(([k]) => k === S.place) && !(S.place.startsWith("shared:") && tabs)) S.place = places.length ? places[0][0] : "inventory";
    const seg = h("div", { class: "seg" }, places.map(([k, label]) => h("button", { type: "button", class: S.place === k ? "on" : "",
      onclick: () => { S.place = k; render(); } }, label, h("small", { text: ` ${placeItems(v, k).length}` }))));
    const shared = tabs ? h("div", { class: "seg tabs9", title: v.summary.hardcore ? "The hardcore shared stash" : "The shared stash: every softcore character's" },
      h("span", { class: "seg-k", text: "Shared" }), Array.from({ length: tabs }, (_, i) => {
        const k = `shared:${i + 1}`, n = placeItems(v, k).length;
        return h("button", { type: "button", class: (S.place === k ? "on" : "") + (n ? " used" : ""), title: `Shared stash tab ${i + 1}: ${n} item${n === 1 ? "" : "s"}`,
          onclick: () => { S.place = k; render(); } }, String(i + 1));
      })) : null;
    const dims = placeDims(v, S.place);
    const owner = S.place.startsWith("shared:") ? stashOwner() : v.name;
    return h("div", { class: "cv-col fit" }, h("div", { class: "cv-bar" }, seg, shared),
      dims ? grid(owner, S.place, dims, placeItems(v, S.place)) : h("div", { class: "hint", text: "The game's tables give no size for this grid." }),
      v.stash && v.stash.note ? h("div", { class: "hint", text: `Shared stash: ${v.stash.note}` }) : null);
  }

  /* ---- paper doll, belt, mercenary */
  const slotOf = (it) => String(it.where || "").replace(/^equipped /, "");
  function doll(owner, lay, items, merc) {
    const k = PITCH / ((lay.cell && lay.cell[0]) || 29), TABS = merc ? 0 : 22;
    const px = (n) => `${Math.round(n)}px`;
    const by = {};
    for (const it of items) if (it.mode === 1) by[slotOf(it)] = it;
    const kids = [];
    for (const [key, [x, y, w, hh]] of Object.entries(lay.slots)) {
      const name = !merc && S.swap === 2 && SWAP_OF[key] ? SWAP_OF[key] : key;
      const style = { left: px(x * k), top: px(y * k + TABS), width: px(w * k), height: px(hh * k) };
      const it = by[name];
      let box;
      if (it) {
        box = tile(owner, it, ...size(it));
        box.classList.add("dslot"); box.classList.toggle("tiny", w * k < 44);
        if (w * k < 44) box.querySelector(".lbl").textContent = initials(names(it)[0]);
      } else box = h("div", { class: "dslot vacant" }, h("span", { text: SLOT_LABEL[key] || key }));
      box.title = SLOT_LABEL[key] || key;
      Object.assign(box.style, style);
      if (!merc) {   // a stored item dropped on a slot is put on there; the hands follow the I/II tabs
        const ok = () => S.drag && S.drag.owner !== "merc" && S.drag.it.mode === 0;
        box.addEventListener("dragover", (e) => { if (!ok()) return; e.preventDefault(); e.dataTransfer.dropEffect = "move"; box.classList.add("drop-on"); });
        box.addEventListener("dragleave", () => box.classList.remove("drop-on"));
        box.addEventListener("drop", (e) => {
          if (!ok()) return;
          e.preventDefault(); e.stopPropagation();
          const d = S.drag; endDrag();
          const args = { name: S.name, owner: d.owner, key: d.key, slot: key };
          if (SWAP_OF[key]) args.weapon_set = S.swap;
          push({ op: "equip_item", args });
        });
      }
      kids.push(box);
    }
    if (!merc) {
      const used = !!(by["swap right"] || by["swap left"]);
      for (const key of ["right hand", "left hand"]) {
        if (!lay.slots[key]) continue;
        const [x, y, w] = lay.slots[key];
        kids.push(h("div", { class: "swap", style: { left: px(x * k), top: px(y * k + TABS - 22), width: px(w * k) } }, [1, 2].map((n) =>
          h("button", { type: "button", class: (S.swap === n ? "on" : "") + (n === 2 && used ? " used" : ""),
            title: n === 1 ? "Weapon set I" : `Weapon set II${used ? "" : " (empty)"}`, onclick: () => { S.swap = n; render(); } }, n === 1 ? "I" : "II"))));
      }
    }
    const box = h("div", { class: "doll", style: { width: px(lay.width * k), height: px(lay.height * k + TABS) } }, kids);
    if (merc) {   // a stored item of the character or the shared stash, dropped anywhere on the mercenary
      const ok = () => S.drag && S.drag.owner !== "merc" && S.drag.it.mode === 0;
      box.addEventListener("dragover", (e) => { if (!ok()) return; e.preventDefault(); box.classList.add("drop-on"); });
      box.addEventListener("dragleave", (e) => { if (!box.contains(e.relatedTarget)) box.classList.remove("drop-on"); });
      box.addEventListener("drop", (e) => { if (!ok()) return; e.preventDefault(); const d = S.drag; endDrag();
        push({ op: "merc_equip", args: { name: S.name, owner: d.owner, key: d.key } }); });
    }
    return box;
  }
  function dollCol(v) {
    const m = v.mercenary || {};
    const seg = h("div", { class: "seg" }, [["char", "Equipped"], ["merc", `Mercenary${m.dead ? " †" : ""}`]].map(([k, label]) =>
      h("button", { type: "button", class: S.doll === k ? "on" : "", onclick: () => { S.doll = k; render(); } }, label)));
    const out = [h("div", { class: "cv-bar" }, seg)];
    if (S.doll === "merc") {
      if (!m.present) out.push(h("div", { class: "hint", text: m.note || "No mercenary hired. Hire one in the game first." }));
      else {
        out.push(h("div", { class: "merc-head" }, h("b", { text: m.name || "Mercenary" }),
          h("span", { class: "hint", text: ` ${m.hireling} · ${m.variant} · level ${m.level}${m.dead ? " · dead" : ""}` })));
        if (m.panel && m.panel.slots) out.push(doll("merc", m.panel, m.items || [], true));
        out.push(h("div", { class: "hint", text: m.dead ? "Dead: say \"revive my mercenary\" in the chat to change its gear."
          : "Drop an item here to give it; drag one out to take it off." }));
      }
    } else {
      if (v.equip_layout && v.equip_layout.slots) out.push(doll(v.name, v.equip_layout, v.items, false));
      else out.push(h("div", { class: "hint", text: "The game's tables give no layout for the worn items." }));
      const belt = v.items.filter((i) => i.mode === 2).sort((a, b) => a.x - b.x);
      out.push(h("div", { class: "belt-row" }, h("span", { class: "seg-k", text: "Belt" }),
        belt.length ? h("div", { class: "belt" }, belt.map((it) => tile(v.name, it, 1, 1))) : h("span", { class: "hint", text: "empty" })));
    }
    return h("div", { class: "cv-col" }, out);
  }

  /* ---- the selected item: what it is, and where it can go */
  function selected(v) {
    if (!S.sel) return null;
    const list = S.sel.owner === "merc" ? (v.mercenary || {}).items || [] : S.sel.owner === v.name ? v.items : (v.stash || {}).items || [];
    return list.find((i) => i.key === S.sel.key) || null;
  }
  function inspector(v) {
    const it = selected(v);
    if (!it) return h("div", { class: "cv-col cv-insp" }, h("div", { class: "hint", text: "Click an item to see it and choose where it goes. " +
      "Or drag: between the grids, onto a slot to put it on, onto the mercenary to give it." }));
    const owner = S.sel.owner, m = v.mercenary || {}, tabs = v.stash && v.stash.grid ? v.stash.tabs || 0 : 0;
    const btn = (label, step, title, cls) => h("button", { type: "button", class: cls || "", title, onclick: () => push(step) }, label);
    const rows = [];
    const row = (k, ...kids) => rows.push(h("div", { class: "act-row" }, h("span", { class: "seg-k", text: k }), kids));
    if (owner === "merc") {
      const off = (where) => ({ op: "merc_unequip", args: { name: v.name, slot: slotOf(it), where } });
      row("Take off into", btn("Inventory", off("inventory")), btn("Stash", off("stash")), btn("Cube", off("cube")));
      if (tabs) row("Shared tab", Array.from({ length: tabs }, (_, i) => btn(String(i + 1), off(`shared:${i + 1}`), `Shared stash tab ${i + 1}`, "sq")));
    } else {
      const go = (where, to) => { const args = { owner, key: it.key, where }; if (to !== owner) args.to_owner = to; return { op: "item_move", args }; };
      row(it.mode === 1 ? "Take off into" : "Move to", btn("Inventory", go("inventory", v.name)), btn("Stash", go("stash", v.name)), btn("Cube", go("cube", v.name)));
      if (tabs) row("Shared tab", Array.from({ length: tabs }, (_, i) => btn(String(i + 1), go(`shared:${i + 1}`, stashOwner()), `Shared stash tab ${i + 1}`, "sq")));
      const wear = it.mode === 0 && (it.kind === "armor" || it.kind === "weapon" || /^(ring|amul)/.test(it.type || ""));
      if (wear) row("Wear", btn(`Put on ${v.name}`, { op: "equip_item", args: { name: v.name, owner, key: it.key } }, "What is in that slot comes back to where this item was"),
        m.present && !m.dead && it.kind ? btn("Give to mercenary", { op: "merc_equip", args: { name: v.name, owner, key: it.key } }) : null);
      row("", btn("Delete item", { op: "item_remove", args: { owner, key: it.key } }, "Removes it for good (the backup keeps it until then)", "danger"));
    }
    return h("div", { class: "cv-col cv-insp" }, tipBox(it), h("div", { class: "acts" }, rows));
  }

  /* ---- level, attributes, gold */
  function statsCard(v) {
    const st = v.stats || {}, sm = v.summary;
    const num = (val, min, max) => h("input", { type: "number", min, max, value: val ?? 0 });
    const lvl = num(sm.level, 1, 99), grant = h("input", { type: "checkbox" });
    grant.checked = S.grant; grant.addEventListener("change", () => { S.grant = grant.checked; });
    const attrs = { strength: num(st.strength, 0, 1023), dexterity: num(st.dexterity, 0, 1023), vitality: num(st.vitality, 0, 1023),
      energy: num(st.energy, 0, 1023), statpts: num(st.statpts, 0, 1023), newskills: num(st.newskills, 0, 255) };
    const gold = num(sm.gold, 0, 2000000000), sgold = num(sm.stash_gold, 0, 2000000000);
    const noStashGold = sm.stash_gold === null || sm.stash_gold === undefined;
    if (noStashGold) { sgold.disabled = true; sgold.value = ""; }
    const whole = (inp) => { const n = Number(inp.value); return Number.isInteger(n) ? Math.max(Number(inp.min), Math.min(Number(inp.max), n)) : null; };
    const apply = () => {
      const steps = [], L = whole(lvl);
      if (L !== null && L !== sm.level) steps.push({ op: "set_level", args: { name: v.name, level: L, grant_points: grant.checked } });
      const ch = {};
      for (const [k, inp] of Object.entries(attrs)) { const n = whole(inp); if (n !== null && n !== Number(st[k] ?? 0)) ch[k] = n; }
      if (Object.keys(ch).length) steps.push({ op: "set_stats", args: { name: v.name, ...ch } });
      const g = {}, G = whole(gold), SG = noStashGold ? null : whole(sgold);
      if (G !== null && G !== Number(sm.gold ?? 0)) g.gold = G;
      if (SG !== null && SG !== Number(sm.stash_gold ?? 0)) g.stash_gold = SG;
      if (Object.keys(g).length) steps.push({ op: "set_gold", args: { name: v.name, ...g } });
      if (!steps.length) { S.note = { text: "Nothing changed in the numbers.", cls: "warn" }; render(); return; }
      push(...steps);
    };
    const f = (label, inp, title) => h("label", { class: "f", title }, h("span", { text: label }), inp);
    const form = h("form", { class: "card", onsubmit: (e) => { e.preventDefault(); apply(); } },
      h("h3", { text: "Level, attributes, gold" }),
      h("div", { class: "fgrid" }, f("Level", lvl), f("Strength", attrs.strength, "Base value, without items"), f("Dexterity", attrs.dexterity, "Base value, without items"),
        f("Vitality", attrs.vitality, "Base value, without items"), f("Energy", attrs.energy, "Base value, without items"),
        f("Stat points to spend", attrs.statpts), f("Skill points to spend", attrs.newskills), f("Gold", gold),
        f("Stash gold", sgold, "The shared stash's gold: every character's of this mode")),
      h("div", { class: "card-foot" }, h("label", { class: "chk" }, grant, "A new level adds its stat and skill points"),
        h("span", { class: "hint", text: `Life ${fmt(st.maxhp)} · Mana ${fmt(st.maxmana)} (base, without items)` }),
        h("button", { type: "submit", class: "primary" }, "Try these numbers")));
    return form;
  }

  /* ---- the skill tree: click +1, right-click -1, Shift for 10 */
  function skillsCard(v) {
    const card = h("div", { class: "card", id: "cv-skills" });
    fillSkills(card, v);
    return card;
  }
  function drawSkills() { const c = $("#cv-skills"); if (c && S.view) fillSkills(c, S.view); }
  function fillSkills(card, v) {
    const tabs = (v.tabs || []).slice().sort((a, b) => a.page - b.page);
    if (!tabs.length) { card.replaceChildren(h("h3", { text: "Skills" }), h("div", { class: "hint", text: "The game's tables give no skill tree for this class." })); return; }
    if (!tabs.some((t) => t.page === S.skillTab)) S.skillTab = tabs[0].page;
    const icons = skillIcons(v.summary.class), edit = S.skillEdit || {};
    const pts = (s) => (edit[s.id] !== undefined ? edit[s.id] : s.points);
    const total = (page) => v.skills.filter((s) => s.page === page).reduce((a, s) => a + pts(s), 0);
    const seg = h("div", { class: "seg" }, tabs.map((t) => h("button", { type: "button", class: S.skillTab === t.page ? "on" : "",
      onclick: () => { S.skillTab = t.page; drawSkills(); } }, t.name, h("small", { text: ` ${total(t.page)}` }))));
    const mine = v.skills.filter((s) => s.page === S.skillTab);
    const rows = Math.max(1, ...mine.map((s) => s.row)), cols = Math.max(3, ...mine.map((s) => s.col));
    const tree = h("div", { class: "tree", style: { gridTemplateColumns: `repeat(${cols}, 96px)`, gridTemplateRows: `repeat(${rows}, auto)` } });
    for (const s of mine) {
      const p = pts(s), src = icons[String(s.icon)];
      const b = h("button", { type: "button", class: `sk${p ? " has" : ""}${edit[s.id] !== undefined ? " edited" : ""}`,
        title: `${s.name}: level ${s.reqlevel}. Click +1, right-click -1, Shift for 10.`, style: { gridColumn: String(s.col), gridRow: String(s.row) } },
        src ? h("img", { src: `data:image/png;base64,${src}`, alt: "" }) : h("span", { class: "noicon", text: initials(s.name) }),
        h("b", { text: String(p) }), h("span", { class: "sk-n", text: s.name }));
      const bump = (e, d) => { e.preventDefault(); skillSet(s, Math.max(0, Math.min(d > 0 ? Math.max(20, p) : 99, p + d * (e.shiftKey ? 10 : 1)))); };
      b.addEventListener("click", (e) => bump(e, 1));
      b.addEventListener("contextmenu", (e) => bump(e, -1));
      tree.append(b);
    }
    card.replaceChildren(h("h3", { text: "Skills" }), h("div", { class: "cv-bar" }, seg,
      h("span", { class: "hint", text: `Skill points to spend: ${fmt((v.stats || {}).newskills ?? 0)} · click +1, right-click −1, Shift for 10` })), tree);
  }
  function skillSet(s, p) {
    if (p === s.points && !(S.skillEdit && S.skillEdit[s.id] !== undefined)) return;
    S.skillEdit = S.skillEdit || {}; S.skillEdit[s.id] = p;
    drawSkills();
    clearTimeout(S.skT); S.skT = setTimeout(flushSkills, 450);
  }
  function flushSkills() {
    const edit = S.skillEdit;
    if (!edit || S.busy) { if (edit) S.skT = setTimeout(flushSkills, 200); return; }
    const mine = {};
    for (const [id, p] of Object.entries(edit)) mine[String(id)] = p;
    const steps = S.pending.slice(), last = steps[steps.length - 1];
    if (last && last.op === "set_skills" && last.args.name === S.name) {   // more clicks: one step, not one per click
      steps[steps.length - 1] = { op: "set_skills", args: { name: S.name, skills: { ...last.args.skills, ...mine } } };
      return replan(steps, steps.length - 1);
    }
    steps.push({ op: "set_skills", args: { name: S.name, skills: mine } });
    return replan(steps, steps.length - 1);
  }

  /* ---- the whole tab */
  function head(v) {
    const sm = v.summary;
    return h("div", { class: "cv-head" },
      h("div", {}, h("h2", { text: sm.name }), h("span", { class: "hint", text: `Level ${sm.level} ${sm.class} · ${sm.difficulty_unlocked || ""}${sm.hardcore ? " · hardcore" : ""}${sm.died ? " · has died" : ""}` })),
      h("div", { class: "kvs" }, h("span", {}, "Gold ", h("b", { text: fmt(sm.gold) })), h("span", {}, "Stash gold ", h("b", { text: fmt(sm.stash_gold) })),
        h("span", {}, "Items ", h("b", { text: fmt(sm.items) }))),
      h("button", { type: "button", class: "ghost", title: "Read the files again", onclick: () => (S.pending.length ? replan(S.pending, S.pending.length) : load()) }, "Reload"));
  }
  function pendingBar() {
    const out = [];
    if (S.note) out.push(h("div", { class: `cv-note ${S.note.cls || ""}`, text: S.note.text }));
    if (!S.pending.length || !S.plan) return out;
    const n = S.plan.lines.length;
    const det = S.plan.details && S.plan.details.length ? detailsBlock(S.plan.details) : null;
    if (det) det.open = false;
    out.push(h("div", { class: "cv-pending" },
      h("div", { class: "cv-p-head" },
        h("div", {}, h("b", { text: `${n} change${n === 1 ? "" : "s"} not saved yet` }), h("span", { class: "hint", text: " The tab shows them as they would be." })),
        h("div", { class: "acts-r" },
          h("button", { type: "button", class: "primary", id: "cv-do", onclick: doIt }, "Do it"),
          h("button", { type: "button", title: "Take back the last change made here", onclick: () => replan(S.pending.slice(0, -1), S.pending.length - 1) }, "Step back"),
          h("button", { type: "button", onclick: () => { S.note = null; load(); } }, "Discard all"))),
      h("ol", {}, S.plan.lines.map((l) => h("li", { text: l }))), det,
      h("div", { class: "hint warn", id: "cv-game", hidden: !(st && st.game_running), text: "The game is running: close it before pressing Do it." })));
    return out;
  }
  function busyMark(text) { const b = $("#cv-busy"); if (b) { b.hidden = false; if (text) b.textContent = text; } }
  function render() {
    const r = root();
    if (!r) return;
    const top = r.scrollTop;
    hideTip();
    if (!S.view) {
      r.replaceChildren(h("div", { class: "hint cv-empty", text: (S.note && S.note.text) || (S.busy ? "Reading the character…" : "Pick a character on the left.") }));
      return;
    }
    const v = S.view;
    r.replaceChildren(head(v), ...pendingBar(), h("div", { class: "hint", id: "cv-busy", hidden: true, text: "Trying it on a copy of your save…" }),
      h("div", { class: "cv-top" }, dollCol(v), gridCol(v), inspector(v)), statsCard(v), skillsCard(v));
    r.scrollTop = top;
  }

  /* ---- what the page calls */
  function refresh() {   // read again: the unsaved changes stay and are tried again on the files as they are now
    S.stale = false;
    if (S.pending.length) replan(S.pending, S.pending.length); else { render(); load(); }
  }
  function follow(name) { if (name !== S.name) { S.name = name; S.sel = null; S.stale = true; if (!S.pending.length) S.view = null; } }
  function show() { follow(st && st.selected); if (S.stale) refresh(); else render(); }   // the tab was opened
  function select(name) { follow(name); if (S.stale && !root().hidden) refresh(); }       // another character in the list
  function stale(note) { S.stale = true; if (note) S.note = note; if (!root().hidden) refresh(); }   // the files changed elsewhere (chat, Undo)
  function tick() { const g = $("#cv-game"); if (g && st) g.hidden = !st.game_running; }
  return { show, select, stale, tick };
})();
