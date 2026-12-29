/* The Character tab (issue #8): the selected character as the game lays it out: worn items, belt, inventory,
   stash, cube, the shared stash's tabs, the mercenary, level and attributes, the skill tree. Item pictures and
   skill icons come from the player's own install (/api/images, /api/skill_icons); a tile without one shows its
   short name in the quality colour.

   Nothing here writes. Every control adds a step to `S.pending`; the whole list is tried on a copy of the Save
   folder (/api/change) and the tab then draws that copy, so the next change is made on what these made. "Do it"
   applies the plan the last trial gave (/api/apply), exactly like a chat request. Uses the page's own api(), $,
   st, poll(), say() and detailsBlock(). */
const CV = (() => {
  const CELL = 36, GAP = 2, PITCH = CELL + GAP, PAD = 7;   // one grid cell in px (character.css --cell, --gap)
  const CHARM_FIRST_ROW = 4;   // PD2 counts an inventory charm only from this row (0 = top) down (pd2save.sheet)
  const SLOT_LABEL = { head: "Helm", neck: "Amulet", torso: "Armor", "right hand": "Weapon", "left hand": "Shield",
    "right ring": "Ring", "left ring": "Ring", belt: "Belt", feet: "Boots", gloves: "Gloves" };
  const SWAP_OF = { "right hand": "swap right", "left hand": "swap left" };
  const QLABEL = { inferior: "Inferior", normal: "Normal", superior: "Superior", magic: "Magic", set: "Set", rare: "Rare",
    unique: "Unique", crafted: "Crafted", runeword: "Runeword", tempered: "Tempered" };
  const S = { copy: false, name: null, view: null, pending: [], groups: [], plan: null, sel: null, doll: "char", swap: 1, swapFor: null, place: "inventory",
    skillTab: null, drag: null, busy: false, note: null, stale: true, skillEdit: null, skT: null, grant: true,
    stats: false, statsPos: null, diff: null, sheetRetry: false, progOpen: null,
    // swap: the doll's I/II tab (1 or 2); swapFor: the character it was set for (null: open it on its saved active set).
    // busy: false, or what runs ("try", "read", "save", "plan"). queue: the push()es made meanwhile, each tried next as its
    // own Step back. skillEdit: {name, pts} untried skill clicks and the character they were made on. gen: bumped when
    // another character is picked or the files change; drop: bumped by Discard all. folded: skill clicks were put
    // into `pending` and not tried yet. skSent: the clicks a skill trial now running has sent. "plan": the Gear row's
    // step (Perfect rolls, Min-max gear) being worked out by the app.
    queue: [], gen: 0, drop: 0, folded: false, skSent: null };
  const PICS = new Map(), WAIT = new Map(), ICONS = new Map();
  let picTimer = null;
  const root = () => $("#view-character");
  // the character drawn: a step made on its doll or grids names them, even while another one is being picked
  const drawn = () => (S.view ? S.view.name : S.name);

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
  /* a control that keeps what was typed in it across redraws until it is tried: render() carries it over */
  const draft = (el, key, base) => { el.dataset.draft = key; el.dataset.base = String(base); return el; };
  let ran = null;       // the last st.game_running tick() saw (null until the first poll)
  let gen = null;       // the last st.tables_gen tick() saw (null until the first poll): a change is a new read
  let reread = false;   // Diablo II was closed, or the app read the game's new tables: a re-read of the files is owed
  let why = "";         // what the owed re-read says when nothing is pending ("" says nothing)
  let closed = false;   // the owed re-read is for a Diablo II close: it opens I/II on the set the game saved in use
  let forget = false;   // the next render() does not carry drafts over (another character, saved, discarded)
  let switching = false;   // another Save folder was opened: its first read of the tables is not a PD2 update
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
  /* Anya's personalization goes first, with the game's English possessive ("Hammy's", "Bess'"); tiles keep the bare title */
  function persTitle(it, title) {
    const p = clean(it.personalized);
    return p ? `${p}${/[sS]$/.test(p) ? "'" : "'s"} ${title}` : title;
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
    if (S.busy) { S.gen++; return; }   // read again once what is being tried or saved answers
    const g = S.gen;
    S.busy = "read"; busyMark();
    S.pending = []; S.groups = []; S.plan = null; S.folded = false;
    let r;
    try { r = await api("/api/character", { name: S.name, stats: S.stats }); } catch (e) { r = { error: "BISburg did not answer." }; }
    S.busy = false; later();
    if (S.gen !== g) return refresh();   // another character was picked, or the files changed, meanwhile: not drawn
    S.stale = false;
    if (r.error) { S.view = null; S.note = { text: r.error, cls: "err", read: S.name }; render(); return; }
    S.view = r.view; syncSwap(r.view);
    if (S.note && S.note.read) S.note = null;
    if (wantSheet()) return load();
    render();
  }
  // a character shown the first time opens its I/II tab on the weapon set it was saved with; after that the tab
  // stays where it was put (I/II clicks, Find in saves) through the trials and saves on that character
  function syncSwap(v) {
    if (!v || S.swapFor === v.name) return;
    S.swap = v.weapon_set === 2 ? 2 : 1; S.swapFor = v.name;
  }
  // the stats window was opened while an answer without its numbers was on the way: ask once more
  function wantSheet() {
    const again = S.stats && S.view && !S.view.sheet && !S.sheetRetry;
    S.sheetRetry = again;
    return again;
  }
  /* Which item stays selected after a trial: the same one (owner, key) in the new view `v`, the edited one
     found again by where it sits, or none when it was removed or left this character. */
  /* The one item a step just made (a new item, or one taken off a shared-stash counter) in `v` and not in `prev`, so
     the inspector shows it at once; null when the step makes none or more than one. item_copy keeps the source. */
  function madeItem(v, prev, st) {
    const a = st.args || {};
    const one = st.op === "forge_item" || st.op === "stash_take" ||
      (st.op === "item_add" && !a.fill && (a.count ?? 1) === 1 && a.where !== "belt");
    if (!one || prev.name !== v.name) return null;
    const sOwner = (v.stash || {}).owner || "shared";
    const list = (w) => a.owner === v.name ? w.items || [] : a.owner === sOwner ? (w.stash || {}).items || [] : null;
    const now = list(v), before = list(prev);
    if (!now || !before) return null;
    const had = new Set(before.map((i) => i.key)), fresh = now.filter((i) => !had.has(i.key));
    return fresh.length === 1 ? { owner: a.owner, key: fresh[0].key } : null;
  }
  function reselect(v, prevView, sel, was, added) {
    const made = prevView && added.length === 1 ? madeItem(v, prevView, added[0]) : null;
    if (made) return made;
    if (!sel) return null;
    const lists = (owner) => owner === "merc" ? (v.mercenary || {}).items || [] : owner === v.name ? v.items || [] : (v.stash || {}).items || [];
    const sOwner = (v.stash || {}).owner || "shared";
    const all = [{ owner: v.name, items: v.items || [] }, { owner: sOwner, items: (v.stash || {}).items || [] }, { owner: "merc", items: (v.mercenary || {}).items || [] }];
    const mine = (a) => a && a.key === sel.key && (sel.owner === "merc" ? !!a.merc : a.owner === sel.owner);
    if (added.some((st) => st.op === "item_remove" && mine(st.args))) return null;
    const mm = (st) => st.op === "minmax_apply" && (st.args.steps || []).some((x) => x.key === sel.key &&
      (sel.owner === "merc" ? !!x.merc : !x.merc && st.args.name === sel.owner));
    if (added.some((st) => (st.op === "item_edit" && mine(st.args)) || mm(st))) {
      if (!was) return null;
      const list = lists(sel.owner), same = (i) => i.where === was.where && i.mode === was.mode && i.location === was.location &&
        (was.mode !== 0 || (i.page === was.page && i.x === was.x && i.y === was.y));
      const hits = list.filter(same);
      return hits.length === 1 ? { owner: sel.owner, key: hits[0].key } : null;
    }
    const first = all.find((g) => g.owner === sel.owner) || null;
    for (const g of (first ? [first] : []).concat(all.filter((x) => x !== first))) {
      if (g.items.some((i) => i.key === sel.key)) return { owner: g.owner, key: sel.key };
    }
    return null;
  }
  /* Try `steps` on a copy. `kept`: how many of them the last good trial already held; when a later one is
     refused the tab stays as it was and says why. When an earlier one is (the files changed underneath), the
     steps before it are kept and tried again, and it and the ones after it are dropped; if the first step is
     the one refused, everything unsaved is dropped. An answer that comes after another character was picked or
     the files changed is not drawn: its steps are kept and tried again for the character picked now. */
  async function replan(steps, kept) {
    if (S.busy) return;   // never two at once: push() queues, the other callers wait for the answer first
    if (!steps.length) return load();
    const was = S.view && S.sel ? selected(S.view) : null, sel0 = S.sel ? { owner: S.sel.owner, key: S.sel.key } : null;
    const g = S.gen, d = S.drop, note0 = S.note;
    S.busy = "try"; busyMark();
    let r;
    try { r = await api("/api/change", { name: S.name, steps, stats: S.stats }); } catch (e) { r = { error: "BISburg did not answer." }; }
    S.busy = false; later();
    if (S.drop !== d) return refresh();   // Discard all was pressed meanwhile: none of it is kept
    const moved = S.gen !== g;   // another character was picked, or the files changed, while it was tried
    if (r.error) {
      if (r.failed !== undefined && r.failed < kept) {
        const k = r.failed, prev = S.note && S.note.cls === "done" ? S.note.text + " " : "";
        if (k > 0) {   // keep the changes before the one that fails; it and the ones after it may depend on each other
          await replan(steps.slice(0, k), k);
          if (S.plan && S.plan.id && S.pending.length === k) {
            S.note = { text: `${prev}${r.error} That change no longer works on the files as they are now, so it and the changes after it are dropped; the ones before it still work and are kept below.`, cls: "err" };
            render();
          }
          return;
        }
        S.note = { text: `${prev}${r.error} The changes that were not saved yet are dropped.`, cls: "err" };
        return load();
      }
      S.note = { text: r.error, cls: "err" }; render();
      if (moved) return redo(S.note);
      return;
    }
    let cap = Math.min(kept, steps.length);
    while (S.groups.length && S.groups.reduce((a, b) => a + b, 0) > cap) {
      const over = S.groups.reduce((a, b) => a + b, 0) - cap, k = S.groups.length - 1;
      if (S.groups[k] > over) S.groups[k] -= over; else S.groups.pop();
    }
    if (steps.length > kept) S.groups.push(steps.length - kept);
    S.pending = steps; S.plan = r; S.folded = false;
    // the steps name their characters: tried again for the one picked now, or on the files as they are now, and drawn then
    if (moved) return redo(S.note !== note0 ? S.note : null);
    const prevView = S.view;
    S.view = r.view; syncSwap(r.view); S.sel = reselect(r.view, prevView, sel0, was, steps.slice(kept)); if (!S.sel) S.copy = false;
    S.edit = null; S.note = null;
    if (wantSheet()) return replan(steps, steps.length);
    render();
  }
  // read again for the character picked now, or the files as they are now; `note` stays shown when that goes through
  async function redo(note) {
    S.note = note || null;
    await refresh();
    if (note && !S.note) { S.note = note; render(); }
  }
  // one change made here: tried now, or, while another is tried or saved, queued and tried after it as its own Step back.
  // The promise settles once it was tried.
  function push(...steps) {
    if (!steps.length) return Promise.resolve();
    if (S.busy) return new Promise((done) => { steps.done = done; S.queue.push(steps); busyMark(); });
    return replan(S.pending.concat(steps), S.pending.length);
  }
  function later() { if (S.queue.length) setTimeout(next, 0); }
  function unqueue() { for (const q of S.queue) if (q.done) q.done(); S.queue = []; }   // the queued changes go, untried
  const notTried = (n, how) => `${n} later change${n === 1 ? "" : "s"} made while it was ${how} ${n === 1 ? "was" : "were"} not tried: make ${n === 1 ? "it" : "them"} again.`;
  async function next() {   // the oldest queued change; when it is refused, the ones after it (they may build on it) go
    if (S.busy || !S.queue.length) return;
    const steps = S.queue.shift();
    try { await replan(S.pending.concat(steps), S.pending.length); } finally { if (steps.done) steps.done(); }
    if (S.pending.includes(steps[steps.length - 1]) || !S.queue.length) return;
    const n = S.queue.length;
    unqueue();
    S.note = { text: (S.note && S.note.text ? S.note.text + " " : "") + notTried(n, "tried"), cls: "err" };
    render();
  }
  async function doIt() {
    if (!S.plan || !S.plan.id || S.busy || S.queue.length) return;   // the button is off meanwhile (busyMark)
    if (clicks() || S.folded) {   // skill clicks not tried yet: a plan without them is never saved
      const p0 = S.plan;
      if (clicks()) await flushSkills(); else await replan(S.pending, S.pending.length);
      if (S.plan !== p0 && S.plan && S.plan.id && !S.note) { S.note = { text: "Your last skill clicks were added to the plan: check it and press Do it again.", cls: "warn" }; render(); }
      return;
    }
    const g = S.gen, d = S.drop;
    S.busy = "save"; busyMark();
    let res;
    try { res = await api("/api/apply", { id: S.plan.id }); } catch (e) { res = { error: "BISburg did not answer." }; }
    S.busy = false; later();
    const n = (res.done || []).length;
    if (S.drop === d) {   // (after a Discard all the files are read again whatever the answer)
      if (res.game_running || res.retry) {   // nothing written: the edits and the plan stay to try again
        S.note = { text: res.error, cls: "err" }; render(); poll();
        if (S.gen !== g) await redo(S.note);
        return;
      }
      if (!n && (res.stale || /no longer waiting/.test(res.error || ""))) {   // the game saved, or a chat request took the plan's place
        const said = res.stale ? res.error + " " : "", old = S.plan.id;
        const before = S.pending.length;
        await replan(S.pending, S.pending.length);
        if (S.plan && S.plan.id && S.plan.id !== old) {
          if (S.pending.length === before) S.note = { text: said + "The plan was worked out again on the files as they are now. Check it and press Do it once more.", cls: "warn" };
          else S.note = { text: said + (S.note && S.note.text ? S.note.text : "") + " Check the plan and press Do it once more.", cls: "err" };
        }
        render(); return;
      }
      if (res.error && Number.isInteger(res.unsaved_from) && res.unsaved_from >= 0 && res.unsaved_from < S.pending.length) {
        // stopped partway: keep what was not saved and try it again on the files as they are now
        const k = res.unsaved_from, rest = S.pending.slice(k);
        let drop = k;
        while (drop > 0 && S.groups.length && S.groups[0] <= drop) drop -= S.groups.shift();
        if (drop > 0 && S.groups.length) S.groups[0] -= drop;
        S.pending = rest; S.plan = null;
        const said = (n ? `${n} saved, then: ` : "") + res.error;
        await replan(rest, rest.length);
        if (S.plan && S.plan.id) {
          if (S.pending.length === rest.length) S.note = { text: said + ` The ${rest.length} change${rest.length === 1 ? "" : "s"} not saved yet ${rest.length === 1 ? "is" : "are"} kept below: press Do it again once that is sorted out.`, cls: "err" };
          else S.note = { text: said + " " + (S.note && S.note.text ? S.note.text : "") + " Press Do it again once that is sorted out.", cls: "err" };
        }
        else S.note = { text: said + (S.note && S.note.text ? " " + S.note.text : ""), cls: "err" };
        render(); poll(); return;
      }
    }
    // saved: a fresh start, so what was made while it saved is not kept (and is said)
    const lost = res.error ? 0 : S.queue.length + (clicks() ? 1 : 0);
    if (!res.error) { unqueue(); clearTimeout(S.skT); S.skillEdit = null; }
    S.note = res.error ? { text: (n ? `${n} saved, then: ` : "") + res.error, cls: "err" }
      : { text: `Saved ${n} change${n === 1 ? "" : "s"}. A backup was kept: "Undo last change" puts it back.` + (lost ? " " + notTried(lost, "saved") : ""), cls: "done" };
    forget = true; await load(); poll();
  }

  /* Perfect rolls / Min-max gear: one press, no model. The app works out one minmax_apply step on the character as the
     tab shows it (/api/minmax, with the unsaved changes), and it is tried as its own Step back. It holds S.busy
     ("plan") while it is worked out, so nothing is tried, saved or read meanwhile; changes made then are queued. */
  async function runMinmax(who, mode) {
    if (S.busy || S.queue.length) return;   // the buttons are off meanwhile
    const d0 = S.drop, g0 = S.gen;
    if (clicks() || S.folded) {   // untried skill clicks first: Min-max builds around the skills the tab shows
      for (let k = 0; k < 2 && (clicks() || S.folded); k++) { if (clicks()) await flushSkills(); else await replan(S.pending, S.pending.length); }
      if (S.drop !== d0 || S.gen !== g0 || S.busy || S.queue.length || drawn() !== who || clicks() || S.folded || (S.note && S.note.cls === "err")) return;
    }
    const g = S.gen, d = S.drop, steps0 = S.pending.slice(), swap = S.swap;
    S.busy = "plan"; render();
    let r;
    try { r = await api("/api/minmax", { name: who, mode, ...(mode === "minmax" ? { weapon_set: swap } : {}), steps: steps0 }); } catch (e) { r = { error: "BISburg did not answer." }; }
    S.busy = false;
    if (S.drop !== d) { unqueue(); return refresh(); }   // Discard all was pressed meanwhile: read again
    // another character was picked, Reload pressed or the files changed meanwhile: the step was for what was shown
    if (S.gen !== g || drawn() !== who || S.pending.length !== steps0.length) { later(); return refresh(); }
    if (r.error || r.noop || !r.step) { S.note = { text: r.error || r.noop || "BISburg did not answer.", cls: r.noop ? "warn" : "err" }; render(); later(); return; }
    // tried at once, on exactly the changes it was worked out on (replan takes S.busy before a queued change can)
    return replan(S.pending.concat([r.step]), S.pending.length);
  }

  /* ---- item tiles and the tooltip */
  const isSel = (owner, it) => !!S.sel && S.sel.owner === owner && S.sel.key === it.key;
  /* why the game does not count a worn item or inventory charm ("" = it counts), for the weapon set shown (`set`, or the
     doll's I / II tab): the server marks Set II's own answer on a body item or charm only where it differs */
  function inactiveWhy(owner, it, set) {
    if (owner !== "merc" && (set || S.swap) === 2 && it.inactive_set2 !== undefined) return it.inactive_set2 || "";
    return it.inactive || "";
  }
  function tile(owner, it, w, hh, locked) {
    const t = h("div", { class: `it q-${qcls(it)}${w === 1 ? " tiny" : ""}${isSel(owner, it) ? " sel" : ""}${inactiveWhy(owner, it) ? " inactive" : ""}`, draggable: locked ? "false" : "true",
      tabindex: "0", role: "button", "aria-label": `${names(it)[0]}, ${it.where || ""}` });
    const p = pic(it);
    if (p) t.append(p);
    t.append(h("span", { class: "lbl", text: tileLabel(it, w) }));
    if (it.ethereal && w * hh > 1) t.append(h("span", { class: "eth", text: "eth" }));
    if (it.quantity > 1) t.append(h("span", { class: "qty", text: it.quantity }));
    if (it.sockets > 0) {
      const full = (it.socketed || []).length;
      t.append(h("span", { class: "socks", title: `${it.sockets} socket${it.sockets === 1 ? "" : "s"}, ${full} filled` },
        Array.from({ length: it.sockets }, (_, i) => h("i", { class: i < full ? "on" : "" }))));
    }
    const pick = () => { S.sel = isSel(owner, it) ? null : { owner, key: it.key }; S.edit = null; hideTip(); render(); };
    t.addEventListener("click", pick);
    t.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    t.addEventListener("mouseenter", (e) => showTip(it, e, owner));
    t.addEventListener("mousemove", moveTip);
    t.addEventListener("mouseleave", hideTip);
    t.addEventListener("dragstart", (e) => {
      if (locked) { e.preventDefault(); return; }   // a dead mercenary's gear: selectable, never dragged off
      const r = t.getBoundingClientRect();
      S.drag = { owner, key: it.key, it, w, h: hh,
        gx: Math.min(w - 1, Math.max(0, Math.floor((e.clientX - r.left) / PITCH))),
        gy: Math.min(hh - 1, Math.max(0, Math.floor((e.clientY - r.top) / PITCH))) };
      e.dataTransfer.effectAllowed = "copyMove"; e.dataTransfer.setData("text/plain", it.key);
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
  function tipBox(it, foot, owner) {
    const [title, sub] = names(it), q = qcls(it);
    const box = h("div", { class: "tt" });
    const big = pic(it, "tt-pic");
    if (big) box.append(h("div", { class: "tt-art" }, big));
    box.append(h("div", { class: `tt-name q-${q}`, text: persTitle(it, title) }));
    if (sub) box.append(h("div", { class: "tt-base", text: sub }));
    const tags = [QLABEL[q], it.ethereal ? "Ethereal" : "", it.unidentified ? "Unidentified" : "", it.ilvl ? `ilvl ${it.ilvl}` : ""].filter(Boolean);
    box.append(h("div", { class: "tt-tags", text: tags.join(" · ") }));
    const core = [];
    const rrSpan = (r) => (r && r.range ? h("span", { class: `rr${r.mark ? ` rr-${r.mark}` : ""}`, text: ` [${r.range}]` }) : null);
    /* the game's header: defense, damage and max durability with the item's own and socketed stats counted in;
       the saved base defense (what the roll range is of) follows the total when they differ */
    if (it.defense !== undefined && it.defense !== null) {
      const tot = it.total_defense;
      if (tot !== undefined && tot !== null && tot !== it.defense) {
        core.push(["Defense", fmt(tot), h("span", { class: "rr" }, ` (base ${fmt(it.defense)}`, rrSpan(it.defense_roll), ")")]);
      } else core.push(["Defense", fmt(it.defense), rrSpan(it.defense_roll)]);
    }
    if (it.damage && it.damage.one) core.push(["One-hand damage", `${it.damage.one[0]}–${it.damage.one[1]}`]);
    if (it.damage && it.damage.two) core.push(["Two-hand damage", `${it.damage.two[0]}–${it.damage.two[1]}`]);
    if (it.damage && it.damage.throw) core.push(["Throw damage", `${it.damage.throw[0]}–${it.damage.throw[1]}`]);
    if (it.durability && !it.indestructible) core.push(["Durability", String(it.durability)]);
    if (it.quantity !== undefined && it.quantity !== null) core.push(["Quantity", fmt(it.quantity)]);
    if (core.length) box.append(h("dl", { class: "tt-core" }, core.map(([k, v, x]) => [h("dt", { text: k }), h("dd", { text: v }, x)])));
    /* The lines are the game's: what the item gives with its sockets counted in (a weapon with 60% attack speed
       and five Shael runes reads 160%, as in the game). What each socket adds is listed under the socket count. */
    const apart = Array.isArray(it.socket_lines);
    const lines = it.lines || [];
    const lr = it.line_rolls || [], lm = it.line_marks || [];
    const gc = (n) => ([1, 4, 8, 10, 11].includes(n) ? `gc-${n}` : null);
    /* BH's '*' after a line a desecration (gold) and/or a corruption (red) gave, in its colours (line_marks stars) */
    const stars = (m) => (m && Array.isArray(m.stars) ? m.stars.map((c) => h("span", { class: gc(c) || "", text: "*" })) : null);
    if (lines.length) box.append(h("ul", { class: "tt-lines" }, lines.map((l, i) => h("li", { class: gc(lm[i] && lm[i].color) }, l, stars(lm[i]),
      lr[i] && lr[i].range ? h("span", { class: `rr${lr[i].mark ? ` rr-${lr[i].mark}` : ""}`, text: ` [${lr[i].range}]` }) : null))));
    /* the set item's own partial-set bonuses, in the game's green, each list with what turns it on ("(2 Items)") */
    if (Array.isArray(it.set_lines) && it.set_lines.length) {
      const sr = it.set_line_rolls || [], req = it.set_requires || [];
      box.append(h("ul", { class: "tt-lines" }, it.set_lines.flatMap((lst, k) => (lst || []).map((l, j) => h("li", { class: "gc-10" }, l,
        rrSpan(sr[k] && sr[k][j]), req[k] ? ` ${req[k]}` : null)))));
    }
    if (it.gem_lines) for (const [k, label] of [["weapon", "Weapons"], ["helm", "Armor and helms"], ["shield", "Shields"]]) {
      const g = it.gem_lines[k];
      if (g && g.length) box.append(h("div", { class: "tt-gem" }, h("span", { text: label }), h("ul", { class: "tt-lines" }, g.map((l) => h("li", { text: l })))));
    }
    if (it.sockets) {
      const s = it.socketed || [];
      box.append(h("div", { class: "tt-socks", text: `Sockets ${s.length}/${it.sockets}${s.length && !apart ? ` · ${s.map(clean).join(", ")}` : ""}` +
        (apart && s.length ? ", already counted in the lines above:" : "") }));
      if (apart) for (const sk of it.socket_lines) box.append(h("div", { class: "tt-sock" },
        h("span", { class: `q-${sk.quality || "normal"}`, text: clean(sk.name) }),
        (sk.lines || []).length ? h("ul", { class: "tt-lines" }, sk.lines.map((l) => h("li", { text: l }))) : null));
    }
    const why = inactiveWhy(owner, it);
    if (why) box.append(h("div", { class: "tt-bad", text: `Not active in game: ${why}` }));
    const rq = it.req || {}, reqs = [["Level", rq.level], ["Strength", rq.str], ["Dexterity", rq.dex]].filter((r) => r[1]);
    if (reqs.length) box.append(h("div", { class: "tt-req", text: "Requires " + reqs.map(([k, v]) => `${k} ${v}`).join(", ") }));
    if (foot !== false) box.append(h("div", { class: "tt-foot", text: `${it.where || ""} · ${size(it).join("×")}` }));
    return box;
  }
  const tip = () => $("#cv-tip") || document.body.appendChild(h("div", { id: "cv-tip", hidden: true }));
  function showTip(it, e, owner) { if (S.drag) return; const t = tip(); t.replaceChildren(tipBox(it, undefined, owner)); t.hidden = false; moveTip(e); }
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
    // PD2 counts an inventory charm only in the bottom four of the 8 rows (pd2save.sheet CHARM_FIRST_ROW): a line marks where they start
    const charmRow = where === "inventory" && rows === 8 ? CHARM_FIRST_ROW : -1;
    for (let i = 0; i < cols * rows; i++) g.append(h("div", { class: `cell${Math.floor(i / cols) === charmRow ? " charm-top" : ""}`,
      style: { gridColumn: `${(i % cols) + 1}`, gridRow: `${Math.floor(i / cols) + 1}` } }));
    for (const it of items) {
      const [w, hh] = size(it), t = tile(owner, it, w, hh);
      t.style.gridColumn = `${it.x + 1} / span ${w}`; t.style.gridRow = `${it.y + 1} / span ${hh}`;
      g.append(t);
    }
    let ghost = null;
    const copying = (e) => !!S.drag && S.drag.owner !== "merc" && (e.ctrlKey || (S.copy && !!S.sel && S.sel.owner === S.drag.owner && S.sel.key === S.drag.key));
    const at = (e) => {
      const r = g.getBoundingClientRect(), d = S.drag, cp = copying(e);
      const x = Math.floor((e.clientX - r.left - PAD) / PITCH) - d.gx, y = Math.floor((e.clientY - r.top - PAD) / PITCH) - d.gy;
      const inside = x >= 0 && y >= 0 && x + d.w <= cols && y + d.h <= rows;
      const hit = items.some((o) => (cp || !(d.owner === owner && o.key === d.key)) && o.x < x + d.w && x < o.x + (o.w || 1) && o.y < y + d.h && y < o.y + (o.h || 1));
      return { x, y, ok: inside && !hit };
    };
    g.addEventListener("dragover", (e) => {
      if (!S.drag) return;
      const p = at(e);
      if (!ghost) { ghost = h("div", { class: "drop-ghost" }); g.append(ghost); }
      const cx = Math.max(0, Math.min(cols - S.drag.w, p.x)), cy = Math.max(0, Math.min(rows - S.drag.h, p.y));
      ghost.classList.toggle("no", !p.ok);
      ghost.style.gridColumn = `${cx + 1} / span ${S.drag.w}`; ghost.style.gridRow = `${cy + 1} / span ${S.drag.h}`;
      if (p.ok) { e.preventDefault(); e.dataTransfer.dropEffect = copying(e) ? "copy" : "move"; }
    });
    g.addEventListener("dragleave", (e) => { if (!g.contains(e.relatedTarget) && ghost) { ghost.remove(); ghost = null; } });
    g.addEventListener("drop", (e) => {
      e.preventDefault();
      if (!S.drag) return;
      const p = at(e), d = S.drag, cp = copying(e);
      endDrag(); ghost = null;
      if (!p.ok) return;
      if (d.owner === "merc") return push({ op: "merc_unequip", args: { name: drawn(), slot: slotOf(d.it), where, x: p.x, y: p.y } });
      if (cp) {
        const a = { owner: d.owner, key: d.key, where, x: p.x, y: p.y };
        if (owner !== d.owner) a.to_owner = owner;
        return push({ op: "item_copy", args: a });
      }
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
    const here = placeItems(v, S.place);
    const noCube = S.place === "cube" && !v.items.some((i) => i.code === "box") ? h("div", { class: "act-row" },
      h("span", { class: "hint", text: here.length > 0 ? `${v.name} has no Horadric Cube: add one so the game can open these items.`
        : `${v.name} has no Horadric Cube, so nothing can be put in here.` }),
      h("button", { type: "button", onclick: () => push({ op: "item_add", args: { owner: v.name, code: "box", where: "inventory" } }) },
        "Add a Horadric Cube")) : null;
    return h("div", { class: "cv-col fit" }, h("div", { class: "cv-bar" }, seg, shared), noCube,
      dims ? grid(owner, S.place, dims, here) : h("div", { class: "hint", text: "The game's tables give no size for this grid." }),
      v.stash && v.stash.note ? h("div", { class: "hint", text: `Shared stash: ${v.stash.note}` }) : null,
      dims && here.length ? allRow(v, owner, tabs, here.length) : null, dims ? adder(v.name) : null);
  }
  /* ---- every item of the open grid at once: moved to another place, or deleted, as one change (one Step back) */
  function allRow(v, owner, tabs, n) {
    const ownerOf = (place) => (place.startsWith("shared:") ? stashOwner() : v.name);
    const cube = v.items.some((i) => i.code === "box");
    const opts = [["inventory", "Inventory"], ["stash", "Stash"], ["cube", "Cube"]].filter(([k]) => (v.grids || {})[k] && (k !== "cube" || cube))
      .concat(Array.from({ length: tabs }, (_, i) => [`shared:${i + 1}`, `Shared tab ${i + 1}`])).filter(([k]) => k !== S.place);
    const to = h("select", { "aria-label": "Move all to" }, opts.map(([k, label]) => h("option", { value: k, text: label })));
    if (opts.some(([k]) => k === S.allTo)) to.value = S.allTo;   // else the first: S.allTo stays for when it is offered again
    to.addEventListener("change", () => { S.allTo = to.value; });
    const move = h("button", { type: "button", title: "Moves every item in this grid there as one change", onclick: () => {
      const args = { owner, from_where: S.place, where: to.value }, dest = ownerOf(to.value);
      if (dest !== owner) args.to_owner = dest;
      push({ op: "items_move_all", args });
    } }, "Move all");
    const del = h("button", { type: "button", class: "danger", onclick: () => push({ op: "items_remove_all", args: { owner, where: S.place } }),
      title: "Removes every item in this grid (a Horadric Cube and quest items stay). Nothing is written until Do it; Step back takes it back." }, "Delete all");
    // the plain runes, gems, keys... of this grid onto the shared stash's counters (the rest stays), as one change
    const counters = v.stash && v.stash.writable !== false && v.stash.counters && placeItems(v, S.place).some((i) => i.counter)
      ? h("button", { type: "button", title: "Puts every plain rune, gem, key, essence, potion and white map here onto the shared stash's counters; the other items stay",
        onclick: () => push({ op: "stash_put", args: { owner, from_where: S.place, ...(v.summary.hardcore ? { hardcore: true } : {}) } }) }, "To counters") : null;
    return h("div", { class: "act-row" }, h("span", { class: "seg-k", text: `All ${n} item${n === 1 ? "" : "s"} here` }), opts.length ? [to, move] : null, counters, del);
  }
  /* ---- a new item: search the game's items by name, a click makes it (perfect rolls) in the open grid */
  let addTimer = null;
  function adder(who) {
    const list = h("div", { class: "cv-add-list", hidden: true });
    const where = S.place.startsWith("shared:") ? `shared tab ${S.place.slice(7)}` : S.place;
    const q = h("input", { type: "search", id: "cv-add-q", placeholder: `Add a new item to the ${where}: type its name`, autocomplete: "off", spellcheck: "false" });
    draft(q, `add:${who}`, "");
    const make = async (n, base) => {   // while a change is tried, the new item waits its turn (push queues it)
      let r;
      try { r = await api("/api/make", { name: who, n, where: S.place, steps: S.pending, base }); } catch (e) { r = { error: "BISburg did not answer." }; }
      if (r.error) { S.note = { text: r.error, cls: "err" }; render(); return; }
      q.value = ""; list.hidden = true; clearTimeout(addTimer); push(...r.steps);
    };
    const find = async () => {
      const text = q.value.trim();
      if (text.length < 2) { list.hidden = true; return; }
      let r;
      try { r = await api("/api/find_items", { q: text }); } catch (e) { r = { items: [] }; }
      if (q.value.trim() !== text) return;
      const items = r.error ? [] : r.items || [];
      list.replaceChildren(...(items.length ? items.map((i) => h("button", { type: "button", class: `k-${i.kind}`, onclick: () => make(i.n, i.base) }, i.label))
        : [h("div", { class: "hint", text: "No item of the game has that name." })]));
      list.hidden = false;
    };
    q.addEventListener("input", () => { clearTimeout(addTimer); addTimer = setTimeout(find, 180); });
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); const b = list.querySelector("button"); if (b) b.click(); } });
    return h("div", { class: "cv-add" }, q, list,
      h("div", { class: "hint", text: "Uniques, set items, runewords (in the best base the character can use, or add a base's name to choose it: spirit monarch) and plain items. Made with perfect rolls: select it to change them." }),
      h("button", { type: "button", class: "ghost cv-build-open", onclick: () => openBuild() }, "Magic, rare or crafted: choose the affixes…"));
  }

  /* ---- a magic, rare or crafted item with the affixes the player picks (issue #10): only what the game's
     tables let roll on the base at the item level, the count PD2 gives at that level; the forge checks it again */
  const QWORD = { magic: "magic", rare: "rare", crafted: "crafted" };
  let buildTimer = null;
  function openBuild() {
    if (!S.build) S.build = { quality: "rare", base: null, q: "", hits: null, opts: null, recipe: null, ilvl: null, pre: [], suf: [], name: null, am: null, filter: "", err: null };
    render();
    const c = $("#cv-build"); if (c) c.scrollIntoView({ block: "nearest" });
  }
  async function buildLoad(keepIlvl) {
    const b = S.build;
    if (!b || !b.base) return;
    const ask = { quality: b.quality, base: b.base.code, recipe: b.recipe, ilvl: keepIlvl ? b.ilvl : null };
    b.loading = true; render();
    let r;
    try { r = await api("/api/build/options", ask); } catch (e) { r = { error: "BISburg did not answer." }; }
    if (S.build !== b || b.quality !== ask.quality || !b.base || b.base.code !== ask.base) return;
    b.loading = false;
    if (r.error) { b.opts = null; b.err = r.error; render(); return; }
    const o = r.build;
    b.opts = o; b.err = null; b.recipe = o.recipe ?? null; b.ilvl = o.ilvl;
    const ids = (list) => new Set(list.map((a) => a.id));
    const pi = ids(o.prefixes), si = ids(o.suffixes);
    const lost = b.pre.filter((i) => !pi.has(i)).length + b.suf.filter((i) => !si.has(i)).length;
    b.pre = b.pre.filter((i) => pi.has(i)).slice(0, o.each); b.suf = b.suf.filter((i) => si.has(i)).slice(0, o.each);
    b.dropped = lost ? `${lost} chosen affix${lost > 1 ? "es" : ""} cannot roll at item level ${o.ilvl} and ${lost > 1 ? "were" : "was"} taken off.` : null;
    if (o.names) {
      const pick = (list, cur) => (list.some((n) => n.id === cur) ? cur : list.length ? list[Math.floor(Math.random() * list.length)].id : null);
      b.name = [pick(o.names[0], b.name && b.name[0]), pick(o.names[1], b.name && b.name[1])];
    } else b.name = null;
    if (!(o.automagic || []).some((a) => a.id === b.am)) b.am = null;
    render();
  }
  async function buildFind(text) {
    const b = S.build;
    if (text.length < 2) { b.hits = null; render(); return; }
    let r;
    try { r = await api("/api/build/bases", { q: text, quality: b.quality }); } catch (e) { r = { bases: [] }; }
    if (S.build !== b || b.q !== text) return;
    b.hits = r.error ? [] : r.bases || [];
    render();
    const inp = $("#cv-build-q"); if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
  }
  function buildCard(v) {
    const b = S.build;
    if (!b) return null;
    const owner = S.place.startsWith("shared:") ? stashOwner() : v.name;
    const where = S.place.startsWith("shared:") ? `shared stash tab ${S.place.slice(7)}` : `${v.name}'s ${S.place}`;
    const body = [];
    body.push(h("div", { class: "act-row" }, h("span", { class: "seg-k", text: "Quality" }),
      h("div", { class: "seg" }, Object.keys(QWORD).map((k) => h("button", { type: "button", class: b.quality === k ? "on" : "",
        onclick: () => { if (b.quality === k) return; b.quality = k; b.hits = null; b.recipe = null; if (b.base) buildLoad(true); else render(); } }, k[0].toUpperCase() + k.slice(1))))));
    if (!b.base || b.changing) {
      const q = h("input", { type: "search", id: "cv-build-q", value: b.q, placeholder: `The base: type its name (ring, monarch, grand charm…)`, autocomplete: "off", spellcheck: "false" });
      q.addEventListener("input", () => { b.q = q.value.trim(); clearTimeout(buildTimer); buildTimer = setTimeout(() => buildFind(b.q), 180); });
      q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); const x = (b.hits || [])[0]; if (x) choose(x); } });
      const choose = (x) => { b.base = x; b.changing = false; b.hits = null; b.opts = null; b.pre = []; b.suf = []; b.recipe = null; b.am = null; b.name = null; buildLoad(false); };
      body.push(h("div", { class: "cv-add" }, q, b.hits ? h("div", { class: "cv-add-list" },
        b.hits.length ? b.hits.map((x) => h("button", { type: "button", onclick: () => choose(x) }, x.name))
          : h("div", { class: "hint", text: `No base of that name can be ${QWORD[b.quality]}.` })) : null));
    } else body.push(h("div", { class: "act-row" }, h("span", { class: "seg-k", text: "Base" }), h("b", { text: b.base.name }),
      h("button", { type: "button", class: "ghost", onclick: () => { b.changing = true; b.hits = null; render(); } }, "Change")));
    if (b.err) body.push(h("div", { class: "cv-note err", text: b.err }));
    const o = b.base && !b.changing ? b.opts : null;
    if (b.base && !b.changing && !o && !b.err) body.push(h("div", { class: "hint", text: "Reading what this base can roll…" }));
    if (o) body.push(...buildBody(b, o, owner, where));
    return h("div", { class: "card bld", id: "cv-build" },
      h("div", { class: "cv-p-head" }, h("h3", { text: "Make a magic, rare or crafted item" }),
        h("button", { type: "button", class: "ghost", onclick: () => { S.build = null; render(); } }, "Close")),
      h("div", { class: "hint", text: `Goes into ${where} (the grid open above). Only affixes the game can roll on the base at the item level are listed, with perfect rolls: select the item afterwards to change them.` }),
      body);
  }
  function buildBody(b, o, owner, where) {
    const out = [];
    const top = h("div", { class: "fgrid" });
    if (o.recipes) {
      const sel = h("select", { "aria-label": "Recipe" }, o.recipes.map((r) => h("option", { value: String(r.id), text: r.name })));
      sel.value = String(o.recipe);
      sel.addEventListener("change", () => { b.recipe = Number(sel.value); buildLoad(false); });
      top.append(h("label", { class: "f" }, h("span", { text: "Crafting recipe" }), sel));
    }
    const lv = h("input", { type: "number", min: 1, max: o.ilvl_max, value: o.ilvl });
    lv.addEventListener("change", () => { if (lv.value.trim() === "") return; const n = Math.round(Number(lv.value)); if (!Number.isFinite(n)) return; b.ilvl = Math.max(1, Math.min(o.ilvl_max, n)); buildLoad(true); });
    top.append(h("label", { class: "f" }, h("span", { text: `Item level (1 to ${o.ilvl_max})` }), lv));
    if (o.names && o.names[0].length && o.names[1].length) {
      const mk = (i, label) => {
        const s = h("select", { "aria-label": label }, o.names[i].map((n) => h("option", { value: String(n.id), text: n.name })));
        s.value = String(b.name[i]); s.addEventListener("change", () => { b.name[i] = Number(s.value); });
        return s;
      };
      top.append(h("label", { class: "f" }, h("span", { text: "Name" }), h("div", { class: "bld-name" }, mk(0, "First name word"), mk(1, "Second name word"))));
    }
    const chosen = [...b.pre.map((i) => o.prefixes.find((a) => a.id === i)), ...b.suf.map((i) => o.suffixes.find((a) => a.id === i))].filter(Boolean);
    const groups = new Map(chosen.filter((a) => a.group).map((a) => [a.group, a.name]));
    let am = null;
    if (o.automagic && o.automagic.length) {
      const fits = o.automagic.filter((a) => !a.group || !groups.has(a.group));
      am = fits.find((a) => a.id === b.am) || fits.find((a) => a.id === o.automagic_best) || fits[0] || null;
      if (am) {
        const s = h("select", { "aria-label": "Automod" }, fits.map((a) => h("option", { value: String(a.id), text: `${clean(a.name)}: ${a.lines.map(clean).join(", ")}` })));
        s.value = String(am.id); s.addEventListener("change", () => { b.am = Number(s.value); render(); });
        top.append(h("label", { class: "f wide" }, h("span", { text: "Automod (this base always rolls one)" }), s));
      }
    }
    out.push(top);
    if (o.fixed && o.fixed.length) out.push(h("div", { class: "hint", text: `The recipe adds: ${o.fixed.map(clean).join("; ")}.` }));
    const [lo, hi] = o.count, n = chosen.length;
    const cnt = lo === hi ? String(lo) : `${lo} to ${hi}`;
    out.push(h("div", { class: "hint", text: `A ${QWORD[b.quality]} ${o.base_name} at item level ${o.ilvl} has ${cnt} affix${hi > 1 ? "es" : ""}${o.each === 1 ? " (one prefix, one suffix)" : " (at most 3 prefixes and 3 suffixes)"}.` }));
    if (b.dropped) out.push(h("div", { class: "hint warn", text: b.dropped }));
    const filt = h("input", { type: "search", class: "bld-filter", value: b.filter, placeholder: "Find an affix by its name or stat (life, resist, skills, faster…)", autocomplete: "off", spellcheck: "false" });
    const cols = h("div", { class: "bld-cols" });
    const words = () => b.filter.toLowerCase().split(/\s+/).filter(Boolean);
    const col = (title, list, mine, suffix) => {
      const ws = words();
      const rows = list.filter((a) => mine.includes(a.id) || ws.every((w) => `${a.name} ${a.lines.join(" ")}`.toLowerCase().includes(w)));
      rows.sort((x, y) => (mine.includes(y.id) - mine.includes(x.id)));
      return h("div", { class: "bld-col" }, h("div", { class: "seg-k", text: `${title} ${mine.length}/${o.each}` }),
        h("div", { class: "bld-list" }, rows.length ? rows.map((a) => {
          const on = mine.includes(a.id);
          const clash = !on && a.group && groups.has(a.group) ? groups.get(a.group) : null;
          const full = !on && (mine.length >= o.each || n >= hi);
          const btn = h("button", { type: "button", class: `bld-a${on ? " on" : ""}`, "aria-pressed": on ? "true" : "false",
            title: clash ? `Cannot roll together with ${clean(clash)}` : full ? "No room for another one" : `Affix level ${a.level}`,
            onclick: () => { const arr = suffix ? b.suf : b.pre; const i = arr.indexOf(a.id); if (i >= 0) arr.splice(i, 1); else arr.push(a.id); b.dropped = null; render(); } },
            h("span", { class: "bld-n", text: clean(a.name) }), h("span", { class: "bld-l", text: a.lines.map(clean).join(", ") || "–" }));
          btn.disabled = !!clash || full;
          return btn;
        }) : h("div", { class: "hint", text: "None that fits." })));
    };
    const draw = () => cols.replaceChildren(col("Prefixes", o.prefixes, b.pre, false), col("Suffixes", o.suffixes, b.suf, true));
    filt.addEventListener("input", () => { b.filter = filt.value; draw(); });
    draw();
    out.push(filt, cols);
    let status = null, ok = n >= lo && n <= hi;
    if (!n) status = h("span", { class: "hint", text: "Choose the affixes." });
    else if (!ok) {
      const L = o.level_for[n];
      status = h("span", { class: "hint warn" }, n < lo ? `You chose ${n}: choose ${lo - n} more` : `You chose ${n}`,
        L ? h("span", {}, ", or ", h("button", { type: "button", style: { marginLeft: "4px", marginRight: "2px" }, onclick: () => { b.ilvl = L; buildLoad(true); } }, `Use item level ${L}`), ` (it allows ${n}).`) : ".");
    } else status = h("span", { class: "hint", text: `${n} affix${n > 1 ? "es" : ""} chosen.` });
    const make = async () => {
      const spec = { quality: b.quality, base: o.base, ilvl: o.ilvl, prefixes: b.pre.slice(), suffixes: b.suf.slice() };
      if (o.recipes) spec.id = o.recipe;
      if (b.name && b.name[0] != null && b.name[1] != null) spec.rare_name = b.name.slice();
      if (am) spec.automagic = am.id;
      const step = { op: "forge_item", args: { owner, spec, where: S.place } };
      await push(step);
      if (S.pending.includes(step) && S.build === b) { S.build = null; render(); }
    };
    const go = h("button", { type: "button", class: "primary", onclick: make }, "Make it");
    go.disabled = !ok || b.loading;
    out.push(h("div", { class: "card-foot" }, status, go));
    return out;
  }

  /* ---- paper doll, belt, mercenary */
  const slotOf = (it) => String(it.where || "").replace(/^equipped /, "");
  function doll(owner, lay, items, merc, dead) {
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
        box = tile(owner, it, ...size(it), merc && !!dead);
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
          const args = { name: drawn(), owner: d.owner, key: d.key, slot: key };
          if (SWAP_OF[key]) args.weapon_set = S.swap;
          push({ op: "equip_item", args });
        });
      }
      kids.push(box);
    }
    if (!merc) {
      const used = !!(by["swap right"] || by["swap left"]);
      // a worn item of the set the game does not count: Set I's hands are 4/5, Set II's 11/12, the body is in both
      const bad = (n) => items.some((i) => i.mode === 1 && !(n === 1 ? [11, 12] : [4, 5]).includes(i.location) && inactiveWhy(owner, i, n));
      const bad1 = bad(1), bad2 = bad(2);
      for (const key of ["right hand", "left hand"]) {
        if (!lay.slots[key]) continue;
        const [x, y, w] = lay.slots[key];
        kids.push(h("div", { class: "swap", style: { left: px(x * k), top: px(y * k + TABS - 22), width: px(w * k) } }, [1, 2].map((n) =>
          h("button", { type: "button", class: (S.swap === n ? "on" : "") + (n === 2 && used ? " used" : "") + ((n === 1 ? bad1 : bad2) ? " bad" : ""),
            title: (n === 1 ? "Weapon set I" : `Weapon set II${used ? "" : " (empty)"}`) + ((n === 1 ? bad1 : bad2) ? " — inactive item" : ""),
            onclick: () => { S.swap = n; S.swapFor = S.view ? S.view.name : null; render(); } }, n === 1 ? "I" : "II"))));
      }
    }
    const box = h("div", { class: "doll", style: { width: px(lay.width * k), height: px(lay.height * k + TABS) } }, kids);
    if (merc) {   // a stored item of the character or the shared stash, dropped anywhere on the mercenary
      const ok = () => !dead && S.drag && S.drag.owner !== "merc" && S.drag.it.mode === 0;
      box.addEventListener("dragover", (e) => { if (!ok()) return; e.preventDefault(); e.dataTransfer.dropEffect = "move"; box.classList.add("drop-on"); });
      box.addEventListener("dragleave", (e) => { if (!box.contains(e.relatedTarget)) box.classList.remove("drop-on"); });
      box.addEventListener("drop", (e) => { if (!ok()) return; e.preventDefault(); const d = S.drag; endDrag();
        push({ op: "merc_equip", args: { name: drawn(), owner: d.owner, key: d.key } }); });
    }
    return box;
  }
  function dollCol(v) {
    const m = v.mercenary || {};
    const mercBad = !!m.present && (m.items || []).some((i) => i.inactive);
    const seg = h("div", { class: "seg" }, [["char", "Equipped"], ["merc", `Mercenary${m.dead ? " †" : ""}`]].map(([k, label]) =>
      h("button", { type: "button", class: (S.doll === k ? "on" : "") + (k === "merc" && mercBad ? " bad" : ""),
        title: k === "merc" && mercBad ? "Mercenary — inactive item" : null, onclick: () => { S.doll = k; render(); } }, label)));
    const out = [h("div", { class: "cv-bar" }, seg)];
    if (S.doll === "merc") {
      if (!m.present) out.push(h("div", { class: "hint", text: m.note || "No mercenary hired." }));
      else {
        out.push(h("div", { class: "merc-head" }, h("b", { text: m.name || "Mercenary" }),
          h("span", { class: "hint", text: ` ${m.hireling} · ${m.variant} · level ${m.level}${m.dead ? " · dead" : ""}` })));
        if (m.panel && m.panel.slots) out.push(doll("merc", m.panel, m.items || [], true, !!m.dead));
        out.push(h("div", { class: "hint", text: m.dead ? "Dead: revive it below to change its gear."
          : "Drop an item here to give it; drag one out to take it off." }));
      }
      const mc = mercCard(v, m);
      if (mc) out.push(mc);
    } else {
      if (v.equip_layout && v.equip_layout.slots) out.push(doll(v.name, v.equip_layout, v.items, false));
      else out.push(h("div", { class: "hint", text: "The game's tables give no layout for the worn items." }));
      const belt = v.items.filter((i) => i.mode === 2).sort((a, b) => a.x - b.x);
      const cap = typeof v.belt_boxes === "number" ? v.belt_boxes : null;
      const full = cap !== null && belt.length >= cap;
      const beltRow = h(
        "div",
        { class: "belt-row", title: "What is in the belt's potion slots" },
        h("span", { class: "seg-k", text: cap !== null ? `Potions ${belt.length}/${cap}` : "Potions" }),
        belt.length ? h("div", { class: "belt" }, belt.map((it) => tile(v.name, it, 1, 1))) : h("span", { class: "hint", text: "none" }),
        h("button", {
          type: "button",
          disabled: full,
          title: "Fill empty belt slots with Full Rejuvenation Potions",
          onclick: () => push({ op: "item_add", args: { owner: v.name, code: "rvl", where: "belt", fill: true } }),
        }, "Fill Rejuvs"),
        belt.length > 0 ? h("button", {
          type: "button",
          class: "ghost",
          title: "Remove all items from the belt",
          onclick: () => push({ op: "items_remove_all", args: { owner: v.name, where: "belt" } }),
        }, "Clear") : null,
      );
      const copying = (e) => !!S.drag && S.drag.owner !== "merc" && (e.ctrlKey || (S.copy && !!S.sel && S.sel.owner === S.drag.owner && S.sel.key === S.drag.key));
      const ok = () => !!(S.drag && S.drag.owner !== "merc" && S.drag.it.beltable);
      beltRow.addEventListener("dragover", (e) => {
        if (!ok()) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = copying(e) ? "copy" : "move";
        beltRow.classList.add("drop-on");
      });
      beltRow.addEventListener("dragleave", (e) => {
        if (!beltRow.contains(e.relatedTarget)) beltRow.classList.remove("drop-on");
      });
      beltRow.addEventListener("drop", (e) => {
        if (!ok()) return;
        e.preventDefault();
        const d = S.drag, cp = copying(e);
        endDrag();
        if (!cp && d.owner === v.name && d.it.mode === 2) return;
        const args = { owner: d.owner, key: d.key, where: "belt" };
        if (v.name !== d.owner) args.to_owner = v.name;
        push({ op: cp ? "item_copy" : "item_move", args });
      });
      out.push(beltRow);
      const mi = m.present ? (m.items || []).filter((i) => i.mode === 1).length : 0;
      const gear = v.items.filter((i) => i.mode === 1).length + (v.charms || 0) + mi;
      const off = !!S.busy || S.queue.length > 0 || !gear;
      const why = gear ? "" : " (nothing worn, no charms in the inventory and no mercenary gear)";
      out.push(h("div", { class: "act-row", id: "cv-gear" }, h("span", { class: "seg-k", text: "Gear" }),
        h("button", { type: "button", disabled: off, onclick: () => runMinmax(v.name, "perfect"),
          title: "Every variable roll on the worn items (both weapon sets), the inventory charms and the mercenary's gear set to its best. Nothing else changes, and no skill points are needed. Shown as a change below: press Do it to save it (a backup is kept)." + why }, "Perfect rolls"),
        h("button", { type: "button", disabled: off, onclick: () => runMinmax(v.name, "minmax"),
          title: `The best the worn items (weapon set ${S.swap === 2 ? "II" : "I"}), the inventory charms and the mercenary's gear can be for your main skill when mapping: upgraded bases, perfect rolls, the best corruptions and socket fillers (gems, runes, jewels). What comes out of a socket goes to the stash. Needs skill points in your main skill. Shown as a change below: press Do it to save it (a backup is kept).` + why }, "Min-max gear"),
        gearStatsButton(v)));
    }
    return h("div", { class: "cv-col" }, out);
  }

  function mercCard(v, m) {
    const types = m.types || [];
    if (!types.length) return null;
    const cur = m.present ? m.type : null;
    const sel = h("select", { "aria-label": "Mercenary type" }, m.present ? null : h("option", { value: "", text: "Choose one to hire" }));
    const groups = new Map();
    for (const t of types) {
      const k = `Act ${t.act} · ${t.hireling}`;
      if (!groups.has(k)) groups.set(k, sel.appendChild(h("optgroup", { label: k })));
      groups.get(k).append(h("option", { value: String(t.id), text: `${t.variant} · ${t.difficulty}` }));
    }
    sel.value = cur === null || cur === undefined ? "" : String(cur);
    const lvl = h("input", { type: "number", min: 1, max: m.max_level || 98, value: m.present ? m.level : "" , "aria-label": "Mercenary level" });
    if (!m.present) lvl.placeholder = "its own";
    draft(sel, `merc:${v.name}:type`, cur ?? ""); draft(lvl, `merc:${v.name}:level`, m.present ? m.level : "");
    const go = () => {
      const args = { name: v.name }, t = sel.value === "" ? null : Number(sel.value), L = lvl.value === "" ? null : Number(lvl.value);
      if (t !== null && t !== cur) args.type = t;
      if (L !== null && Number.isInteger(L) && L !== m.level) args.level = Math.max(1, Math.min(Number(lvl.max), L));
      if (Object.keys(args).length < 2) { S.note = { text: m.present ? "Nothing changed on the mercenary." : "Choose a mercenary to hire.", cls: "warn" }; render(); return; }
      push({ op: "set_mercenary", args });
    };
    return h("form", { class: "merc-edit", onsubmit: (e) => { e.preventDefault(); go(); } },
      h("label", { class: "f" }, h("span", { text: m.present ? "Type" : "Hire" }), sel),
      h("label", { class: "f lv" }, h("span", { text: `Level (1 to ${m.max_level || 98})` }), lvl),
      h("div", { class: "acts-r" }, h("button", { type: "submit" }, m.present ? "Try it" : "Hire"),
        m.present && m.dead ? h("button", { type: "button", onclick: () => push({ op: "set_mercenary", args: { name: v.name, revive: true } }) }, "Revive") : null));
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
      "Or drag: between the grids, onto a slot to put it on, onto the mercenary to give it. Hold Ctrl while dropping to copy instead of moving." }));
    const owner = S.sel.owner, m = v.mercenary || {}, tabs = v.stash && v.stash.grid ? v.stash.tabs || 0 : 0;
    const btn = (label, step, title, cls, disabled) => h("button", { type: "button", class: cls || "", title, disabled: !!disabled, onclick: () => push(step) }, label);
    const rows = [];
    const row = (k, ...kids) => rows.push(h("div", { class: "act-row" }, h("span", { class: "seg-k", text: k }), kids));
    if (owner === "merc") {
      const off = (where) => ({ op: "merc_unequip", args: { name: v.name, slot: slotOf(it), where } });
      const dead = !!m.dead;
      const why = dead ? "Revive the mercenary first to take its gear off" : undefined;
      row("Take off into", btn("Inventory", off("inventory"), why, "", dead), btn("Stash", off("stash"), why, "", dead), btn("Cube", off("cube"), why, "", dead));
      if (tabs) row("Shared tab", Array.from({ length: tabs }, (_, i) => btn(String(i + 1), off(`shared:${i + 1}`), why || `Shared stash tab ${i + 1}`, "sq", dead)));
      if (dead) rows.push(h("div", { class: "act-row" },
        h("span", { class: "hint", text: "Mercenary is dead: revive it to take off or swap its gear." }),
        btn("Revive", { op: "set_mercenary", args: { name: v.name, revive: true } })));
    } else {
      const cp = S.copy;
      rows.push(h("div", { class: "act-row" }, h("label", { class: "chk" },
        h("input", { type: "checkbox", checked: cp, onchange: (e) => { S.copy = e.target.checked; render(); } }), "Copy (this one stays where it is)")));
      const go = (where, to) => { const args = { owner, key: it.key, where }; if (to !== owner) args.to_owner = to; return { op: cp ? "item_copy" : "item_move", args }; };
      row(
        cp ? "Copy into" : it.mode === 1 ? "Take off into" : "Move to",
        btn("Inventory", go("inventory", v.name)),
        btn("Stash", go("stash", v.name)),
        btn("Cube", go("cube", v.name)),
        it.beltable && (cp || it.mode !== 2) ? btn("Belt", go("belt", v.name)) : null,
        !cp && it.counter && v.stash && v.stash.writable !== false && v.stash.counters
          ? btn("Shared counter", { op: "stash_put", args: { owner, key: it.key, ...(v.summary.hardcore ? { hardcore: true } : {}) } },
            it.counter_qty > 1 ? "Add all " + it.counter_qty + " to the shared stash's counter" : "Move onto the shared stash's counter") : null,
      );
      if (tabs) row("Shared tab", Array.from({ length: tabs }, (_, i) => btn(String(i + 1), go(`shared:${i + 1}`, stashOwner()), `Shared stash tab ${i + 1}`, "sq")));
      const slots = it.slots || [];
      const wear = !cp && it.mode === 0 && slots.length > 0;
      if (wear) {
        const eqArgs = { name: v.name, owner, key: it.key };
        const hand = slots.includes("right hand") || slots.includes("left hand");
        const set2 = hand && S.swap === 2;
        if (hand) eqArgs.weapon_set = S.swap;   // the open I/II tab, as a drop on the doll does (else the save's active set)
        if (slots.length === 2 && slots.includes("right ring") && slots.includes("left ring")) {
          const worn = new Set(v.items.filter((x) => x.mode === 1).map(slotOf));
          if (worn.has("right ring") && !worn.has("left ring")) eqArgs.slot = "left ring";
        }
        row("Wear", btn(`Put on ${v.name}${set2 ? " (set II)" : ""}`, { op: "equip_item", args: eqArgs }, "What is in that slot comes back to where this item was"),
          m.present && !m.dead && (it.merc_acts || []).includes(m.act) ? btn("Give to mercenary", { op: "merc_equip", args: { name: v.name, owner, key: it.key } }) : null);
      }
      const others = ((st && st.characters) || []).filter((c) => c.editable !== false).map((c) => c.name).filter((n) => n && n !== v.name);
      if (others.length) {
        const who = h("select", { "aria-label": "Another character" }, others.map((n) => h("option", { value: n, text: n })));
        if (others.includes(S.other)) who.value = S.other;
        who.addEventListener("change", () => { S.other = who.value; });
        const send = (where) => h("button", { type: "button", title: cp ? "A copy goes to that character; this one stays" : "Moves it to that character", onclick: () => push(go(where, who.value)) }, where === "inventory" ? "Inventory" : "Stash");
        row(cp ? "Copy to" : "Give to", who, send("inventory"), send("stash"));
      }
    }
    const merc = owner === "merc";
    row("", h("button", { type: "button", onclick: () => openEdit(v, it, merc) }, "Edit item"),
      merc ? null : btn("Delete item", { op: "item_remove", args: { owner, key: it.key } }, "Removes it for good (the backup keeps it until then)", "danger"));
    const ed = S.edit && S.edit.key === it.key && S.edit.merc === merc ? editor(v, it) : null;
    return h("div", { class: "cv-col cv-insp" }, tipBox(it, true, S.sel.owner), ed || h("div", { class: "acts" }, rows));
  }

  /* ---- the item editor: rolls, sockets, ethereal, corruption (only what the game's tables allow for it) */
  async function openEdit(v, it, merc) {
    S.edit = { key: it.key, merc, owner: merc ? v.name : S.sel.owner, opts: null };
    render();
    let r;
    try { r = await api("/api/item", { steps: S.pending, owner: S.edit.owner, key: it.key, merc }); } catch (e) { r = { error: "BISburg did not answer." }; }
    if (!S.edit || S.edit.key !== it.key) return;
    if (r.error) { S.edit = null; S.note = { text: r.error, cls: "err" }; } else S.edit.opts = r.item;
    render();
  }
  function editor(v, it) {
    const o = S.edit.opts;
    if (!o) return h("div", { class: "card ed" }, h("div", { class: "hint", text: "Reading what this item can be…" }));
    const num = (val, min, max) => h("input", { type: "number", min, max, value: val });
    const whole = (inp) => {
      if (inp.value === "") return null;
      const n = Number(inp.value);
      if (!Number.isInteger(n)) return null;
      if (inp.tagName === "SELECT") return n;
      const lo = inp.min !== "" && inp.min !== undefined ? Number(inp.min) : -Infinity;
      const hi = inp.max !== "" && inp.max !== undefined ? Number(inp.max) : Infinity;
      return Math.max(lo, Math.min(hi, n));
    };
    const dp = `ed:${S.edit.owner}:${it.key}:${S.edit.merc ? "m" : ""}`;
    const ups = o.upgrades || [];
    const so = o.sockets || {}, eo = o.ethereal || {};
    let usel = null, eth = null;
    /* the defense roll is the base's picked under Upgrade: this one's, or the new base's (its range, the cube's
       place of D524.1 and its top); none when that base's defense does not roll (fixed, or D595.1) */
    const baseDef = o.rolls.find((r) => r.key === "def") || null;
    const hasUpDef = ups.some((u) => u && (u.defense_roll || u.eth_defense_roll));
    const ethFlipped = () => !!(eth && eth.checked !== !!eo.current);
    const activeDef = () => {
      const u = usel ? ups.find((x) => x.base === usel.value) : null;
      if (!u) return baseDef;
      return ethFlipped() && "eth_defense_roll" in u ? (u.eth_defense_roll || null) : (u.defense_roll || null);
    };
    const live = (r) => (r.key === "def" && activeDef()) || r;   // a roll as it is on the base picked now
    const rolls = o.rolls.map((r) => {
      if (Array.isArray(r.choices) && r.choices.length) {
        const sel = h("select", { "aria-label": clean(r.line) || r.key, style: { gridColumn: "2 / -1", width: "100%" } },
          r.choices.map((c) => h("option", { value: String(c.value), text: c.label })));
        sel.value = String(r.value);
        return { r, inp: draft(sel, `${dp}:roll:${r.key}`, r.value) };
      }
      // a roll saved outside its range whose value cannot be told shows blank (never "null"), and stays as it is
      const init = r.value === null || r.value === undefined ? "" : r.value;
      const inp = num(init, r.min, r.max);
      if (r.outside && init === "") inp.placeholder = "saved";
      if (r.outside && r.note) inp.title = r.note;
      return { r, inp: draft(inp, `${dp}:roll:${r.key}`, init) };
    });
    // a base with a fixed defense (a Belt) gets a defense row for the upgrades whose new base's defense rolls
    if (!baseDef && hasUpDef) rolls.push({ r: { key: "def", line: "" }, inp: draft(num(""), `${dp}:roll:def`, "") });
    const defR = rolls.find(({ r }) => r.key === "def") || null;
    let defRow = null, defLine = null, defHint = null;
    // a corruption's or desecration's rolls: each starts at its perfect value (the better end: -30% of
    // requirements -30 to -20, not -20) and is labelled with the line it gives
    const bestOf = (r) => r.perfect_value ?? r.max;
    const outcomeInputs = (list, key) => (list || []).map((r, i) => ({ r, inp: draft(num(bestOf(r), r.min, r.max), `${key}:${i}`, bestOf(r)) }));
    const outcomeRows = (list) => list.map(({ r, inp }, i) => h("label", { class: "ed-roll" },
      h("span", { class: "ed-line", text: clean(r.line) || (list.length > 1 ? `Its roll ${i + 1}` : "Its roll") }), inp,
      h("span", { class: "hint", text: `${r.min} to ${r.max}` })));
    const body = [];
    const rn = o.rare_name, rnIds = rn ? [rn.prefixes.map(([id]) => id), rn.suffixes.map(([id]) => id)] : null;
    const rnSel = rn ? [0, 1].map((i) => {
      const cur = (rn.current || [])[i], list = i ? rn.suffixes : rn.prefixes;
      const opts = cur != null && !rnIds[i].includes(cur) ? [[cur, "(current)"], ...list] : list;   // an outside save's word stays as it is
      const s = h("select", { "aria-label": i ? "Second name word" : "First name word" }, opts.map(([id, n]) => h("option", { value: String(id), text: n })));
      s.value = String(cur ?? list[0][0]);
      return draft(s, `${dp}:rn:${i}`, s.value);
    }) : null;
    if (rnSel) body.push(h("label", { class: "f" }, h("span", { text: "Name" }), h("div", { class: "bld-name" }, rnSel)));
    let perfBtn = null, randBtn = null, noneHint = null;
    if (rolls.length) {   // also when only an upgrade's new base has a defense roll
      perfBtn = h("button", { type: "button", onclick: () => {
        rolls.forEach(({ r, inp }) => {
          const x = live(r), pv = x.perfect_value;
          // a roll saved outside its range moves only when its best is better (never lowered, never guessed)
          if (x.outside && !x.below_best) return;
          if (!inp.disabled && pv !== null && pv !== undefined) inp.value = String(pv);
        });
        for (const { r, inp } of [...cin, ...din]) if (!inp.disabled) inp.value = String(bestOf(r));   // the picked corruption's and desecration's too
      } }, "All perfect");
      randBtn = h("button", { type: "button", onclick: () => {
        rolls.forEach(({ r, inp }) => {
          if (inp.disabled) return;
          if (Array.isArray(r.choices) && r.choices.length) {
            inp.value = String(r.choices[Math.floor(Math.random() * r.choices.length)].value);
          } else { const x = live(r); inp.value = x.min + Math.floor(Math.random() * (x.max - x.min + 1)); }
        });
        for (const { r, inp } of [...cin, ...din]) if (!inp.disabled) inp.value = String(r.min + Math.floor(Math.random() * (r.max - r.min + 1)));
      } }, "Random");
      noneHint = h("div", { class: "hint", text: "This item has no rolls that vary." });
      body.push(h("div", { class: "ed-rolls" }, rolls.map(({ r, inp }) => {
        const line = h("span", { class: "ed-line", text: clean(r.line) });
        const hint = Array.isArray(r.choices) && r.choices.length ? null : h("span", { class: "hint", text: `${r.min} to ${r.max}` });
        const row = h("label", { class: "ed-roll" }, line, inp, hint);
        if (defR && inp === defR.inp) { defRow = row; defLine = line; defHint = hint; }
        return row;
      })), noneHint, h("div", { class: "act-row" }, perfBtn, randBtn));
    } else body.push(h("div", { class: "hint", text: "This item has no rolls that vary." }));
    let defAt = "";   // the base (and ethereal flip) the defense row is on: "" (this one) or an upgrade's
    let cin = [], din = [];   // the picked corruption's and desecration's roll inputs
    const syncDef = () => {   // the defense row follows the base picked under Upgrade (and Ethereal); the buttons follow the rows
      if (defR) {
        const u = usel ? ups.find((x) => x.base === usel.value) : null;
        const flipped = !!(u && ethFlipped() && "eth_defense_roll" in u);
        const d = activeDef();
        const at = u ? `${u.base}${flipped ? ":eth" : ""}` : "";
        defRow.hidden = !d;
        defR.inp.disabled = !d;   // the kept base's own defense: emptying a runeword's sockets keeps it
        if (d) {
          defR.inp.min = String(d.min);
          defR.inp.max = String(d.max);
          defLine.textContent = clean(d.line);
          defHint.textContent = `${d.min} to ${d.max}`;
          if (at !== defAt) {   // another base or ethereal flip: its own draft, from its own value (the old one may be out of its range)
            defR.inp.dataset.draft = at ? `${dp}:up:${at}:def` : `${dp}:roll:def`;
            defR.inp.dataset.base = String(d.value);
            defR.inp.value = String(d.value);
          }
        }
        defAt = at;
      }
      if (perfBtn) {
        const shown = rolls.some(({ r }) => r.key !== "def" || !!activeDef());
        perfBtn.hidden = randBtn.hidden = !shown;
        perfBtn.disabled = randBtn.disabled = ![...rolls, ...cin, ...din].some(({ inp }) => !inp.disabled);
        noneHint.hidden = shown;
      }
    };
    const sock = so.changeable ? draft(num(so.current, 0, so.max), `${dp}:sock`, so.current) : null;
    let manualSock = sock ? String(so.current) : "";
    if (sock) sock.addEventListener("input", () => { if (!sock.disabled) manualSock = sock.value; });
    const isShared = S.edit.owner === "shared" || S.edit.owner === "hc shared";
    const box = (on, key) => (on ? draft(h("input", { type: "checkbox" }), `${dp}:${key}`, false) : null);
    const idBox = box(o.identify, "id"), repBox = box(o.repair, "rep"), rechBox = box(o.recharge, "rech");
    const clearRwBox = box(o.clear_runeword, "clear_rw");
    const unid = !!(o.unidentified || o.identify || o.identify_why);
    const canFill = () => !unid || !!(idBox && idBox.checked);
    const fill = sock && o.gems ? fillPicker(o, sock, dp, isShared, canFill) : null;
    if (idBox && fill) idBox.addEventListener("change", () => fill.draw());
    eth = eo.can_set || eo.can_clear ? h("input", { type: "checkbox" }) : null;
    if (eth) { eth.checked = !!eo.current; draft(eth, `${dp}:eth`, !!eo.current); }
    const qo = o.quantity, qty = qo && qo.max > 1 ? draft(num(qo.current, 1, qo.max), `${dp}:qty`, qo.current) : null;
    const qtyLabel = qty ? h("span", { text: `Quantity (1 to ${qo.max})` }) : null;
    const sockLabel = sock ? h("span", { text: `Sockets (0 to ${so.max})` }) : null;
    const more = h("div", { class: "fgrid" });
    if (qty) more.append(h("label", { class: "f" }, qtyLabel, qty));
    if (sock) more.append(h("label", { class: "f" }, sockLabel, sock));
    if (eth) more.append(h("label", { class: "chk" }, eth, "Ethereal"));
    const du = o.durability;
    if (idBox) more.append(h("label", { class: "chk" }, idBox, "Identify"));
    if (repBox) more.append(h("label", { class: "chk" }, repBox, `Repair (${du ? `${du.current}/${du.max}${du.broken ? ", broken" : ""}` : "durability"})`));
    if (rechBox) more.append(h("label", { class: "chk" }, rechBox, "Recharge skills"));
    const syncRep = () => {   // D2 never repairs an ethereal item or a nodurability upgrade (e.g. Phase Blade)
      if (repBox) repBox.disabled = !!(eth && eth.checked) || !!(usel && (ups.find((x) => x.base === usel.value) || {}).has_durability === false);
    };
    if (eth) eth.addEventListener("change", () => { syncRep(); syncDef(); });
    syncRep();
    if (more.childNodes.length) body.push(more);
    if (clearRwBox) {
      const syncRw = () => {
        for (const { r, inp } of rolls) if (r.list === "rw") inp.disabled = clearRwBox.checked;   // the base's own rolls stay
        if (rechBox) rechBox.disabled = clearRwBox.checked && !o.recharge_after_clear;
        syncDef();   // a defense roll the picked base does not have stays off; the buttons follow
      };
      clearRwBox.addEventListener("change", syncRw);
      syncRw();
      body.push(h("label", { class: "chk" }, clearRwBox,
        "Empty sockets (the Hel + Town Portal recipe: removes the runeword and destroys its runes, keeping the base)"));
    }
    if (!o.identify && o.identify_why) body.push(h("div", { class: "hint", text: `Identify: ${o.identify_why}.` }));
    if (fill) body.push(fill.el);
    if (!sock && so.why) body.push(h("div", { class: "hint", text: `Sockets: ${so.why}.` }));
    if (!eth && eo.why) body.push(h("div", { class: "hint", text: `Ethereal: ${eo.why}.` }));
    /* Anya's personalization: a name of 2 to 15 letters, or none. An item the game no longer lets be personalized
       keeps its name read-only, and Clear still takes it off. */
    const pWas = o.personalized || "";
    let persInp = null;
    if (o.personalize || o.personalized) {
      persInp = draft(h("input", { type: "text", maxlength: "15", placeholder: "Not personalized", value: pWas,
        "aria-label": "Personalized name", readonly: !o.personalize && !!o.personalized }), `${dp}:pers`, pWas);
      const useBtn = o.personalize && v.name ? h("button", { type: "button", onclick: () => { persInp.value = v.name; syncPers(); } }, `Use ${v.name}`) : null;
      const clrBtn = h("button", { type: "button", onclick: () => { persInp.value = ""; syncPers(); } }, "Clear");
      const syncPers = () => { clrBtn.hidden = !(pWas || persInp.value.trim()); };
      persInp.addEventListener("input", syncPers);
      syncPers();
      body.push(h("label", { class: "f" }, h("span", { text: "Personalize (Anya's quest)" }), persInp),
        h("div", { class: "act-row" }, useBtn, clrBtn));
      if (!o.personalize) body.push(h("div", { class: "hint", text: "This item cannot be personalized again; Clear takes its name off." }));
    }
    if (ups.length) {
      const uhint = h("div", { class: "hint" });
      usel = draft(h("select", { "aria-label": "Upgrade" }, h("option", { value: "", text: `Keep ${names(it)[1] || clean(it.base || "") || "this base"}` }),
        ups.map((u) => h("option", { value: u.base, text: `${u.name} (base needs level ${u.levelreq}${u.reqstr ? `, ${u.reqstr} Strength` : ""}${u.reqdex ? `, ${u.reqdex} Dexterity` : ""})` }))), `${dp}:up`, "");
      usel.addEventListener("change", () => {
        const u = ups.find((x) => x.base === usel.value);
        syncDef();
        syncRep();
        if (qty) {
          const maxQ = u && u.quantity ? u.quantity.max : qo.max;
          qty.max = maxQ;
          qtyLabel.textContent = `Quantity (1 to ${maxQ})`;
          if (!qty.disabled && qty.value !== "" && Number(qty.value) > maxQ) qty.value = String(maxQ);
        }
        if (sock) {
          const maxS = u && u.sockets ? u.sockets.max : so.max;
          sock.max = maxS;
          sockLabel.textContent = `Sockets (0 to ${maxS})`;
          if (!sock.disabled) {
            if (sock.value !== "" && Number(sock.value) > maxS) sock.value = String(maxS);
            if (manualSock !== "" && Number(manualSock) > maxS) manualSock = String(maxS);
          }
          if (fill) fill.draw();
        }
        if (csel) {
          const prev = csel.value;
          const list = u && u.corruptions ? u.corruptions : cor;
          csel.replaceChildren(...corOpts(list));
          if (prev && list.some((x) => String(x.id) === prev)) {
            csel.value = prev;
            csel.dispatchEvent(new Event("change"));
          } else {
            csel.value = "";
            cin = [];
            cbox.replaceChildren();
            if (prev) csel.dispatchEvent(new Event("change"));
          }
          const left = u && u.corruption_left !== undefined ? u.corruption_left : o.corruption_left;
          chint.textContent = left || "";
          chint.hidden = !chint.textContent;
        }
        const out = [];
        if (u) {
          for (const st of u.steps || []) {
            out.push(`Cube: ${(st.ingredients || []).map((i) => (i.qty > 1 ? `${i.qty} × ` : "") + clean(String(i.name))).join(" + ")}`);
            if ((st.lines || []).length) out.push(`The recipe adds: ${st.lines.join("; ")}`);
          }
          out.push("Every roll is kept; the defense keeps its place in the new base's range.");
        }
        uhint.textContent = out.join(". ").replace(/\.\./g, ".");
      });
      body.push(h("label", { class: "f" }, h("span", { text: "Upgrade (the cube's upgrade recipe)" }), usel), uhint);
    } else if (o.upgrade_why) body.push(h("div", { class: "hint", text: `Upgrade: ${o.upgrade_why}.` }));
    syncDef();
    syncRep();
    const cor = o.corruptions || [];
    let csel = null; const cbox = h("div", { class: "ed-rolls" });
    const chint = h("div", { class: "hint", text: o.corruption_left || "" });
    chint.hidden = !chint.textContent;
    const corOpts = (list) => [
      h("option", { value: "", text: "Not corrupted" }),
      ...list.map((c) => h("option", { value: String(c.id), text: `${c.lines.map(clean).join("; ") || "nothing extra"}${c.chance ? ` (${c.chance}%)` : ""}` })),
    ];
    const activeCor = () => {
      const u = usel ? ups.find((x) => x.base === usel.value) : null;
      return u && u.corruptions ? u.corruptions : cor;
    };
    const corSocks = () => {
      if (!csel || csel.value === "") return null;
      const c = activeCor().find((x) => String(x.id) === csel.value);
      return c && Number.isInteger(c.sockets) ? c.sockets : null;
    };
    const syncSock = () => {
      if (!sock) return;
      const cs = corSocks();
      if (cs !== null) {
        if (!sock.disabled) manualSock = sock.value;
        sock.disabled = true;
        sock.value = String(cs);
        if (fill) fill.draw();
      } else if (sock.disabled) {
        sock.disabled = false;
        const maxS = Number(sock.max);
        const n = manualSock !== "" ? Number(manualSock) : NaN;
        sock.value = Number.isInteger(n) ? String(Math.max(0, Math.min(maxS, n))) : manualSock;
        if (fill) fill.draw();
      }
    };
    if (cor.length) {
      csel = draft(h("select", { "aria-label": "Corruption" }, corOpts(cor)), `${dp}:cor`, "");
      csel.addEventListener("change", () => {
        const c = activeCor().find((x) => String(x.id) === csel.value);
        cin = c ? outcomeInputs(c.rolls, `${dp}:cor:${c.id}`) : [];
        cbox.replaceChildren(...outcomeRows(cin));
        syncSock();
        syncDef();
      });
      body.push(h("label", { class: "f" }, h("span", { text: "Corrupt it (it cannot be corrupted again)" }), csel), cbox, chint);
    } else if (o.corruption_why) body.push(h("div", { class: "hint", text: `Corruption: ${o.corruption_why}.` }));
    const des = o.desecrations || [];
    let dsel = null; const dbox = h("div", { class: "ed-rolls" });
    if (des.length && (o.desecration_can || o.desecration_after_corrupt)) {
      const later = !o.desecration_can;   // only while a corruption is picked above
      const desOpts = (list) => [
        h("option", { value: "", text: "Not desecrated" }),
        ...list.map((d) => h("option", { value: String(d.id), text: `${d.lines.map(clean).join("; ") || "nothing extra"}${d.chance != null ? ` (${d.chance}%)` : ""}` })),
      ];
      const activeDes = () => {
        const c = csel && csel.value !== "" ? activeCor().find((x) => String(x.id) === csel.value) : null;
        return (c && c.desecrations) || des;
      };
      dsel = draft(h("select", { "aria-label": "Desecration" }, desOpts(des)), `${dp}:des`, "");
      dsel.addEventListener("change", () => {
        const d = activeDes().find((x) => String(x.id) === dsel.value);
        din = d ? outcomeInputs(d.rolls, `${dp}:des:${d.id}`) : [];
        dbox.replaceChildren(...outcomeRows(din));
        syncDef();
      });
      if (later) {
        const sync = () => {
          const prev = dsel.value;
          dsel.disabled = !csel || csel.value === "";
          const list = activeDes();
          dsel.replaceChildren(...desOpts(list));
          const match = !dsel.disabled && prev !== "" ? list.find((x) => String(x.id) === prev) : null;
          if (match) {
            dsel.value = prev;
            const nextRolls = match.rolls || [];
            const changed = din.length !== nextRolls.length || din.some(({ r }, i) => {
              const nr = nextRolls[i];
              return r.key !== nr.key || r.min !== nr.min || r.max !== nr.max || bestOf(r) !== bestOf(nr) || clean(r.line) !== clean(nr.line);
            });
            if (changed) {
              const prevByKey = new Map(din.map(({ r, inp }) => [r.key, inp]));
              din = outcomeInputs(nextRolls, `${dp}:des:${match.id}`);
              for (const { r: nr, inp } of din) {
                const oldInp = prevByKey.get(nr.key);
                if (oldInp && oldInp.value !== oldInp.dataset.base) {
                  const raw = oldInp.value.trim();
                  const n = raw !== "" ? Number(raw) : NaN;
                  if (Number.isInteger(n)) inp.value = String(Math.max(nr.min, Math.min(nr.max, n)));
                }
              }
              dbox.replaceChildren(...outcomeRows(din));
              syncDef();
            }
          } else {
            dsel.value = "";
            din = [];
            dbox.replaceChildren();
            syncDef();
          }
        };
        if (csel) csel.addEventListener("change", sync);
        sync();
      }
      body.push(h("label", { class: "f" }, h("span", { text: "Desecrate it (an amulet is desecrated once)" }), dsel), dbox);
      if (later) body.push(h("div", { class: "hint", text: "Corrupt it in the same change first: only a corrupted amulet is desecrated." }));
      if (o.desecration_odds) body.push(h("div", { class: "hint", text: o.desecration_odds }));
    } else if (o.desecration_why) body.push(h("div", { class: "hint", text: `Desecration: ${o.desecration_why}.` }));
    const go = () => {
      const ch = {}, rr = {};
      // the defense against the picked base's: left as it is, an upgrade keeps the cube's place (D524.1)
      // a roll left as it was is never sent: one saved outside its range is not clamped into it unasked
      for (const { r, inp } of rolls) {
        if (inp.disabled || inp.value.trim() === "") continue;
        const typed = Number(inp.value.trim());
        if (!Number.isInteger(typed)) continue;
        const x = live(r);
        if (x.value !== null && x.value !== undefined && typed === x.value) continue;
        const n = whole(inp);
        if (n !== null && (x.outside || n !== x.value)) rr[r.key] = n;
      }
      if (usel && usel.value !== "") ch.upgrade = usel.value;
      if (csel && csel.value !== "") { ch.corrupt = Number(csel.value); for (const { r, inp } of cin) { const n = whole(inp); if (n !== null) rr[r.key] = n; } }
      if (dsel && dsel.value !== "") { ch.desecrate = Number(dsel.value); for (const { r, inp } of din) { const n = whole(inp); if (n !== null) rr[r.key] = n; } }
      if (Object.keys(rr).length) ch.rolls = rr;
      const sn = sock && corSocks() === null ? whole(sock) : null;
      if (sn !== null && sn !== so.current) ch.sockets = sn;
      if (eth && eth.checked !== !!eo.current) ch.ethereal = eth.checked;
      const qn = qty ? whole(qty) : null;
      if (qn !== null && qn !== qo.current) ch.quantity = qn;
      if (rnSel) {
        const [p, x] = rnSel.map((s) => Number(s.value)), cur = rn.current || [];
        if (p !== cur[0] || x !== cur[1]) {
          if (!rnIds[0].includes(p) || !rnIds[1].includes(x)) { S.note = { text: "Pick both name words from their lists to rename the item.", cls: "warn" }; render(); return; }
          ch.rare_name = [p, x];
        }
      }
      if (idBox && idBox.checked) ch.identify = true;
      if (repBox && repBox.checked && !repBox.disabled) ch.repair = true;
      if (rechBox && rechBox.checked && !rechBox.disabled) ch.recharge = true;
      if (clearRwBox && clearRwBox.checked) ch.clear_runeword = true;
      if (persInp) {
        const pNow = persInp.value.trim();
        if (pNow !== pWas) ch.personalize = pNow === "" ? null : pNow;
      }
      if (fill) {
        const f = fill.value();
        if (f.error) { S.note = { text: f.error, cls: "warn" }; render(); return; }
        if (f.fillers) {
          ch.fillers = f.fillers;
          if (f.out) {
            if (isShared) {
              const loc = Number(o.location);
              const tabs = Number.isInteger(loc) && loc >= 1 && loc <= 9 ? [loc] : [];
              for (let t = 1; t <= 9; t++) if (t !== loc) tabs.push(t);
              ch.unsocket_to = tabs.map((t) => `shared:${t}`).join(",");
            } else ch.unsocket_to = "inventory,stash,cube";
          }
        }
      }
      if (!Object.keys(ch).length) { S.note = { text: "Nothing changed on the item.", cls: "warn" }; render(); return; }
      const args = { owner: S.edit.owner, key: it.key, changes: ch };
      if (S.edit.merc) args.merc = true;
      push({ op: "item_edit", args });
    };
    return h("form", { class: "card ed", novalidate: true, onsubmit: (e) => { e.preventDefault(); go(); } }, h("h3", { text: "Edit this item" }), body,
      h("div", { class: "card-foot" }, h("button", { type: "button", onclick: () => { S.edit = null; render(); } }, "Back"),
        h("button", { type: "submit", class: "primary" }, "Try this")));
  }

  /* one picker per socket: keep what is in it, a new gem or rune by name, one the owner holds, or one off a rune or gem stack */
  function fillPicker(o, sock, dp, isShared, canFill = () => true) {
    const now = o.socketed || [], stacks = o.stacks || [], rws = o.runewords || [];
    const stackOf = (v) => stacks.find((x) => `stack:${x.key}` === v);
    const runeLabel = (c) => {
      const g = o.gems.find((x) => x.code === c);
      return g ? g.name.replace(/ Rune$/, "") : c;
    };
    const box = h("div", { class: "ed-socks" }), hint = h("div", { class: "hint" });
    const emptyText = isShared ? "Empty (it stays in the shared stash)" : "Empty (it goes to the inventory, or stash/cube if full)";
    const rwSel = rws.length ? h("select", { "aria-label": "Make runeword" }) : null;
    const rwWrap = rwSel ? h("label", { class: "f" }, h("span", { text: "Make runeword" }), rwSel) : null;
    const sameBtn = h("button", { type: "button", onclick: () => canFill() && sels.length && all(sels[0].value) }, "Same as socket 1 in all");
    const emptyBtn = h("button", { type: "button", onclick: () => all("") }, "Empty all");
    let sels = [];
    const choices = (i) => {
      const allow = canFill();
      const sel = h("select", { "aria-label": `Socket ${i + 1}` });
      sel.append(i < now.length ? h("option", { value: `from:${i}`, text: `Keep ${clean(now[i])}` }) : h("option", { value: "", text: "Empty" }));
      if (i < now.length) sel.append(h("option", { value: "", text: emptyText }));
      if (allow) {
        if (o.owned.length) sel.append(h("optgroup", { label: "Yours (taken from where it is)" },
          o.owned.map((x) => h("option", { value: `key:${x.key}`, text: `${x.name} (${x.where})` }))));
        for (const [kind, label] of [["rune", "One off your rune stacks"], ["gem", "One off your gem stacks"]]) {
          const of = stacks.filter((x) => (x.kind || "rune") === kind);
          if (of.length) sel.append(h("optgroup", { label },
            of.map((x) => h("option", { value: `stack:${x.key}`, text: `${x.name}, from your stack of ${x.quantity} (${x.where})` }))));
        }
        sel.append(h("optgroup", { label: "New gem or rune" }, o.gems.map((g) => h("option", { value: `code:${g.code}`, text: g.name }))));
      } else if (i >= now.length) {
        sel.disabled = true;
      }
      const baseVal = i < now.length ? `from:${i}` : "";
      draft(sel, `${dp}:fill:${i}`, baseVal);
      if (![...sel.options].some((opt) => opt.value === sel.value)) sel.value = baseVal;
      sel.addEventListener("change", spell);
      return sel;
    };
    function syncRwList() {
      if (!rwSel) return;
      const maxS = Number(sock.max) || 0;
      const locked = sock.disabled;
      const curS = Number(sock.value) || 0;
      const avail = rws.filter((w) => (locked ? w.runes.length === curS : w.runes.length <= maxS));
      rwSel.replaceChildren(
        h("option", { value: "", text: "Choose a runeword to fill its runes…" }),
        ...avail.map((w) => h("option", { value: String(rws.indexOf(w)), text: `${w.name} (${w.runes.map(runeLabel).join(" + ")})` }))
      );
      rwSel.value = "";
      rwSel.disabled = !canFill();
      rwWrap.hidden = !avail.length;
    }
    function spell() {   // the runes, in order, that form a runeword in this plain base
      const allow = canFill();
      sameBtn.disabled = !allow;
      emptyBtn.disabled = !allow && !now.length;
      if (!allow && sels.length) {
        hint.textContent = "Identify this item first to put gems, runes or jewels in its sockets.";
        hint.className = "hint";
        return;
      }
      const n = sels.length, picked = sels.map((s) => s.value);
      const codes = picked.map((v) => v.startsWith("code:") ? v.slice(5)
        : v.startsWith("key:") ? (o.gems.find((g) => g.name === (o.owned.find((x) => `key:${x.key}` === v) || {}).name) || {}).code
        : v.startsWith("stack:") ? (stackOf(v) || {}).code
        : v.startsWith("from:") ? (o.gems.find((g) => g.name === clean(now[Number(v.slice(5))])) || {}).code : null);
      const rw = n && codes.every(Boolean) ? rws.find((w) => w.runes.length === n && w.runes.every((c, i) => c === codes[i])) : null;
      hint.textContent = rw ? `Makes the runeword ${rw.name} in this base (perfect rolls; the base's own stats stay).` : "";
      hint.className = "hint";
    }
    const draw = () => {
      const n = Math.max(0, Math.min(Number(sock.max), Number(sock.value) || 0));
      const was = sels.map((s) => s.value);
      sels = Array.from({ length: n }, (_, i) => {
        const s = choices(i);
        if (i < was.length && [...s.options].some((opt) => opt.value === was[i])) s.value = was[i];
        return s;
      });
      box.replaceChildren(...sels.map((s, i) => h("label", { class: "f" }, h("span", { text: `Socket ${i + 1}` }), s)));
      syncRwList();
      spell();
    };
    if (rwSel) {
      rwSel.addEventListener("change", () => {
        if (!canFill() || rwSel.value === "") return;
        const rw = rws[Number(rwSel.value)];
        if (!rw) return;
        if (!sock.disabled && Number(sock.value) !== rw.runes.length) {
          sock.value = String(rw.runes.length);
          sock.dispatchEvent(new Event("input", { bubbles: true }));
        } else {
          draw();
        }
        const hasOpt = (sel, val) => [...sel.options].some((opt) => opt.value === val);
        const usedKeys = new Set();
        const usedStacks = new Map();
        rw.runes.forEach((code, i) => {
          const sel = sels[i];
          if (!sel) return;
          const gem = o.gems.find((g) => g.code === code);
          const gname = gem ? gem.name : null;
          let pick = "";
          if (i < now.length && gname && clean(now[i]) === gname && hasOpt(sel, `from:${i}`)) {
            pick = `from:${i}`;
          } else {
            const own = gname ? o.owned.find((x) => x.name === gname && !usedKeys.has(x.key)) : null;
            if (own) {
              usedKeys.add(own.key);
              pick = `key:${own.key}`;
            } else {
              const st = stacks.find((x) => x.code === code && (usedStacks.get(x.key) || 0) < x.most);
              if (st) {
                usedStacks.set(st.key, (usedStacks.get(st.key) || 0) + 1);
                pick = `stack:${st.key}`;
              } else {
                pick = `code:${code}`;
              }
            }
          }
          if (hasOpt(sel, pick)) sel.value = pick;
        });
        rwSel.value = "";
        spell();
      });
    }
    sock.addEventListener("input", draw);
    draw();
    const all = (v) => {   // match socket 1 across every socket: keep matching fillers, then stacks/owned, then new gems/runes
      const hasOpt = (sel, val) => [...sel.options].some((opt) => opt.value === val);
      if (v === "" || v.startsWith("code:")) {
        sels.forEach((s) => { if (hasOpt(s, v)) s.value = v; });
        spell();
        return;
      }
      let targetName = "", code = null, st0 = null;
      if (v.startsWith("from:")) {
        const j = Number(v.slice(5));
        targetName = clean(now[j] || "");
        const gem = o.gems.find((g) => g.name === targetName);
        code = (gem && gem.code) || null;
      } else if (v.startsWith("key:")) {
        const own0 = o.owned.find((x) => `key:${x.key}` === v);
        targetName = own0 ? own0.name : "";
        const gem = o.gems.find((g) => g.name === targetName);
        code = (gem && gem.code) || null;
      } else if (v.startsWith("stack:")) {
        st0 = stackOf(v) || null;
        targetName = st0 ? st0.name : "";
        code = (st0 && st0.code) || null;
      }
      if (!targetName || !sels.length) return;
      if (hasOpt(sels[0], v)) sels[0].value = v;
      const usedKeys = new Set(v.startsWith("key:") ? [v.slice(4)] : []);
      const usedStacks = new Map(st0 ? [[st0.key, 1]] : []);
      for (let i = 1; i < sels.length; i++) {
        const sel = sels[i];
        let pick = null;
        if (i < now.length && clean(now[i]) === targetName && hasOpt(sel, `from:${i}`)) {
          pick = `from:${i}`;
        } else if (st0 && (usedStacks.get(st0.key) || 0) < st0.most) {
          usedStacks.set(st0.key, (usedStacks.get(st0.key) || 0) + 1);
          pick = `stack:${st0.key}`;
        } else {
          const own = o.owned.find((x) => x.name === targetName && !usedKeys.has(x.key));
          if (own) {
            usedKeys.add(own.key);
            pick = `key:${own.key}`;
          } else {
            const st = code ? stacks.find((x) => x.code === code && (usedStacks.get(x.key) || 0) < x.most) : null;
            if (st) {
              usedStacks.set(st.key, (usedStacks.get(st.key) || 0) + 1);
              pick = `stack:${st.key}`;
            } else if (code) {
              pick = `code:${code}`;
            }
          }
        }
        if (pick !== null) {
          if (hasOpt(sel, pick)) sel.value = pick;
        } else if (sel.value.startsWith("key:") && usedKeys.has(sel.value.slice(4))) {
          const fallback = i < now.length && hasOpt(sel, `from:${i}`) ? `from:${i}` : "";
          if (hasOpt(sel, fallback)) sel.value = fallback;
        }
      }
      spell();
    };
    const el = h("div", { class: "ed-fill" }, h("div", { class: "hint", text: "What goes in each socket" }), rwWrap, box,
      h("div", { class: "act-row" }, sameBtn, emptyBtn), hint);
    return { el, draw, value: () => {
      const picked = sels.map((s) => s.value).filter((v) => v !== "");
      const keys = picked.filter((v) => v.startsWith("key:"));
      if (new Set(keys).size !== keys.length) return { error: "One of your gems, runes or jewels is picked for two sockets." };
      for (const x of stacks) {
        const n = picked.filter((v) => v === `stack:${x.key}`).length;
        if (n > x.most) return { error: `Your stack of ${x.quantity} ${x.name} gives at most ${x.most}` + (x.most < x.quantity ? " (the game keeps a stack's last one)" : "") + `; ${n} sockets take from it.` };
      }
      const kept = picked.filter((v) => v.startsWith("from:"));
      const same = kept.length === now.length && picked.length === now.length && picked.every((v, i) => v === `from:${i}`);
      if (same) return {};
      const fillers = picked.map((v) => v.startsWith("from:") ? { from: Number(v.slice(5)) } : v.startsWith("key:") ? { key: v.slice(4) } : v.startsWith("stack:") ? { key: v.slice(6) } : v.slice(5));
      return { fillers, out: kept.length < now.length };
    } };
  }

  /* ---- the shared stash's counters (runes, gems, keys... kept as numbers, not items): each one, set to a number */
  function countersCard(v) {
    const st = v.stash || {}, c = st.counters;
    if (!c || !c.list.length) return null;
    const ro = st.writable === false;
    // Take: one off the counter into the grid open now (a character's, or a tab of this shared stash), as one change
    const open = !ro && placeDims(v, S.place);
    const whereLabel = S.place.startsWith("shared:") ? `shared stash tab ${S.place.slice(7)}` : `${v.name}'s ${S.place}`;
    const takeOwner = S.place.startsWith("shared:") ? stashOwner() : v.name;
    const rows = c.list.map((x) => {
      const inp = h("input", { type: "number", min: 0, max: c.max, value: x.count, "aria-label": x.name });
      inp.disabled = ro;
      draft(inp, `cnt:${v.summary.hardcore ? "hc" : ""}:${x.code}`, x.count);
      const take = open && x.count > 0 ? h("button", { type: "button", class: "cnt-take", title: `Take 1 ${x.name} off this counter into ${whereLabel}`,
        onclick: () => push({ op: "stash_take", args: { owner: takeOwner, code: x.code, where: S.place, ...(v.summary.hardcore ? { hardcore: true } : {}) } }) }, "Take") : null;
      return { x, inp, el: h("div", { class: "f" + (x.count ? " has" : "") }, h("div", { class: "cnt-h" }, h("span", { text: x.name }), take), inp) };
    });
    const box = h("div", { class: "fgrid cnt" }, rows.map((r) => r.el));
    const q = h("input", { type: "search", id: "cv-cnt-q", placeholder: "Find a counter: ber, skull, key…", autocomplete: "off", spellcheck: "false" });
    draft(q, `cnt:${v.summary.hardcore ? "hc" : ""}:q`, "");
    q.addEventListener("input", () => { const t = q.value.trim().toLowerCase(); rows.forEach((r) => { r.el.hidden = !!t && !r.x.name.toLowerCase().includes(t); }); });
    const apply = () => {
      const counts = {};
      for (const { x, inp } of rows) {
        const n = Number(inp.value);
        if (inp.value === "" || !Number.isInteger(n)) continue;
        const m = Math.max(0, Math.min(c.max, n));
        if (m !== x.count) counts[x.code] = m;
      }
      if (!Object.keys(counts).length) { S.note = { text: "No counter changed.", cls: "warn" }; render(); return; }
      push({ op: "stash_counters", args: { counts, ...(v.summary.hardcore ? { hardcore: true } : {}) } });
    };
    const have = c.list.filter((x) => x.count).length;
    return h("form", { class: "card", onsubmit: (e) => { e.preventDefault(); if (!ro) apply(); } },
      h("h3", { text: `${v.summary.hardcore ? "Hardcore shared" : "Shared"} stash counters` }),
      h("div", { class: "hint", text: `Runes, gems, keys and the rest the shared stash keeps as a number, not as items: ${have} of ${c.list.length} hold some. At most ${fmt(c.max)} each.` }),
      q, box,
      h("div", { class: "card-foot" }, ro ? h("span", { class: "hint", text: "This stash's format is read-only here." }) : null,
        ro ? null : h("button", { type: "submit", class: "primary" }, "Try these counts")));
  }

  /* ---- quests and waypoints, per difficulty */
  function progressCard(v) {
    const p = v.progress;
    if (!p) return null;
    const btn = (label, step, off) => { const b = h("button", { type: "button", onclick: () => push(step) }, label); b.disabled = !!off; return b; };
    const rows = DIFFS3.map((d) => {
      const x = p[d] || {};
      const q = (done) => ({ op: "set_quests", args: { name: v.name, difficulty: d, done } }), w = (on) => ({ op: "set_waypoints", args: { name: v.name, difficulty: d, on } });
      const open = S.progOpen === d;
      const more = h("button", { type: "button", class: "prog-more", "aria-expanded": String(open),
        onclick: () => { S.progOpen = open ? null : d; render(); } }, open ? "Hide quests and waypoints" : "Each quest and waypoint");
      return [h("div", { class: "prog-row" }, h("b", { text: d[0].toUpperCase() + d.slice(1) }),
        h("span", { class: "prog-k" }, "Quests ", h("b", { text: `${x.quests ?? "–"}/${x.quests_of ?? "–"}` })),
        btn("All done", q(true), x.quests === x.quests_of), btn("None", q(false), x.quests === 0),
        h("span", { class: "prog-k" }, "Waypoints ", h("b", { text: `${x.waypoints ?? "–"}/${x.waypoints_of ?? "–"}` })),
        btn("All on", w(true), x.waypoints === x.waypoints_of), btn("All off", w(false), x.waypoints === 0), more),
        open ? progActs(v, d, x.acts || []) : null];
    });
    const un = (label, difficulty, title) => h("button", { type: "button", title, onclick: () => push({ op: "set_progress", args: { name: v.name, difficulty } }) }, label);
    return h("div", { class: "card" }, h("h3", { text: "Quests and waypoints" }), rows,
      h("div", { class: "prog-row" }, h("b", { text: "Unlock" }), un("Nightmare", "nightmare", "As after beating Normal"), un("Hell", "hell", "As after beating Nightmare"),
        un("Every difficulty finished", "done", "As after beating Hell")));
  }

  /* one difficulty's acts: a toggle per act (all its quests), per quest (with its reward) and per waypoint */
  function progActs(v, d, acts) {
    const ROMAN = ["I", "II", "III", "IV", "V"];
    const tick = (label, checked, onchange, title, mixed, off) => {
      const c = h("input", { type: "checkbox" });
      c.checked = checked; c.indeterminate = !!mixed; c.disabled = !!off;
      c.addEventListener("change", () => onchange(c.checked));
      return h("label", { class: "prog-tick", title }, c, h("span", { text: label }));
    };
    const quests = (args) => push({ op: "set_quests", args: { name: v.name, difficulty: d, ...args } });
    return h("div", { class: "prog-acts" }, acts.map((a) => {
      const n = a.quests.filter((x) => x.done).length, all = n === a.quests.length;
      return h("div", { class: "prog-act" },
        tick(`Act ${ROMAN[a.act - 1]}`, all, () => quests({ acts: [a.act], done: !all }),
          all ? "Every quest of this act not done (their rewards taken back)" : "Every quest of this act done, with their rewards", n > 0 && !all),
        h("div", { class: "prog-list" }, a.quests.map((x) => tick(x.name, x.done, (on) => quests({ quests: [{ act: a.act, quest: x.quest }], done: on }),
          x.state === "pending" ? `Done, its reward still waits in the game (${x.waiting || "reward waiting"}): ticking it marks the reward as taken`
            : x.done ? "Done: unticking it takes its reward back" : "Not done: ticking it gives its reward", x.state === "pending"))),
        a.waypoints.length ? h("div", { class: "prog-list wps" }, h("span", { class: "prog-sub", text: "Waypoints" }),
          a.waypoints.map((x) => tick(x.name, x.on, (on) => push({ op: "set_waypoints", args: { name: v.name, difficulty: d, waypoints: [x.no], on } }),
            x.no === 0 ? "The game always keeps this waypoint" : null, false, x.no === 0 && x.on))) : null);
    }));
  }

  /* ---- level, attributes, gold */
  function statsCard(v) {
    const st = v.stats || {}, sm = v.summary;
    const num = (val, min, max) => h("input", { type: "number", min, max, value: val ?? 0 });
    const lvl = num(sm.level, 1, 99), grant = h("input", { type: "checkbox" });
    grant.checked = S.grant; grant.addEventListener("change", () => { S.grant = grant.checked; });
    const base = v.base || {};   // the class's starting attributes (CharStats): a respec never goes below them
    const floor = (k) => Math.min(base[k] ?? 0, Number(st[k] ?? 0));   // a save already below the base keeps its number
    const attrs = { strength: num(st.strength, floor("strength"), 1023), dexterity: num(st.dexterity, floor("dexterity"), 1023),
      vitality: num(st.vitality, floor("vitality"), 1023), energy: num(st.energy, floor("energy"), 1023),
      statpts: num(st.statpts, 0, 1023), newskills: num(st.newskills, 0, 255) };
    const ATTRS = ["strength", "dexterity", "vitality", "energy"];
    const gold = num(sm.gold, 0, 33554431), sgold = num(sm.stash_gold, 0, 2147483647);
    const noStashGold = sm.stash_gold === null || sm.stash_gold === undefined;
    if (noStashGold) { sgold.disabled = true; sgold.value = ""; }
    const dk = (k) => `stats:${v.name}:${k}`;
    draft(lvl, dk("level"), sm.level ?? 0); draft(gold, dk("gold"), sm.gold ?? 0);
    if (!noStashGold) draft(sgold, dk("stash_gold"), sm.stash_gold ?? 0);
    for (const [k, inp] of Object.entries(attrs)) draft(inp, dk(k), st[k] ?? 0);
    // an empty or untouched box is left as it is: no step for it (even if the save holds an out-of-range value)
    const changedWhole = (inp, was) => {
      if (inp.value.trim() === "") return null;
      const n = Number(inp.value);
      if (!Number.isInteger(n) || n === was) return null;
      const clamped = Math.max(Number(inp.min), Math.min(Number(inp.max), n));
      return clamped === was ? null : clamped;
    };
    const apply = () => {
      const low = ATTRS.filter((k) => { const n = Number(attrs[k].value); return attrs[k].value.trim() !== "" && Number.isInteger(n) && n < (base[k] ?? 0) && n < Number(st[k] ?? 0); });
      if (low.length) {
        S.note = { text: low.map((k) => `${k[0].toUpperCase()}${k.slice(1)} can't go below the ${sm.class || "class"}'s base of ${base[k]}.`).join(" "), cls: "warn" };
        render(); return;
      }
      const steps = [], L = changedWhole(lvl, Number(sm.level ?? 0));
      if (L !== null) steps.push({ op: "set_level", args: { name: v.name, level: L, grant_points: grant.checked } });
      // an attribute brought down is the game's respec of it: the points come back to spend, life or mana drop with it
      const ch = {}, lower = {};
      for (const [k, inp] of Object.entries(attrs)) {
        const was = Number(st[k] ?? 0), n = changedWhole(inp, was);
        if (n === null) continue;
        if (ATTRS.includes(k) && n < was) lower[k] = was - n; else ch[k] = n;
      }
      if (Object.keys(lower).length) steps.push({ op: "respec", args: { name: v.name, lower } });
      if (Object.keys(ch).length) steps.push({ op: "set_stats", args: { name: v.name, ...ch } });
      const g = {}, G = changedWhole(gold, Number(sm.gold ?? 0)), SG = noStashGold ? null : changedWhole(sgold, Number(sm.stash_gold ?? 0));
      if (G !== null) g.gold = G;
      if (SG !== null) g.stash_gold = SG;
      if (Object.keys(g).length) steps.push({ op: "set_gold", args: { name: v.name, ...g } });
      if (!steps.length) { S.note = { text: "Nothing changed in the numbers.", cls: "warn" }; render(); return; }
      push(...steps);
    };
    const f = (label, inp, title) => h("label", { class: "f", title }, h("span", { text: label }), inp);
    const form = h("form", { class: "card", novalidate: true, onsubmit: (e) => { e.preventDefault(); apply(); } },
      h("h3", { text: "Level, attributes, gold" }),
      h("div", { class: "fgrid" }, f("Level", lvl), f("Strength", attrs.strength, "Base value, without items"), f("Dexterity", attrs.dexterity, "Base value, without items"),
        f("Vitality", attrs.vitality, "Base value, without items"), f("Energy", attrs.energy, "Base value, without items"),
        f("Stat points to spend", attrs.statpts), f("Skill points to spend", attrs.newskills),
        f("Gold", gold, "Gold carried: a save holds up to 33,554,431 (PD2 caps carried gold at 5,000,000 in play)"),
        f("Stash gold", sgold, "The shared stash's gold (every character's of this mode): a stash holds up to 2,147,483,647 (PD2 caps stash gold at 25,000,000 in play)")),
      h("div", { class: "card-foot" }, h("label", { class: "chk" }, grant, "A new level adds its stat and skill points"),
        h("span", { class: "hint", text: `Life ${fmt(st.maxhp)} · Mana ${fmt(st.maxmana)} (base, without items)` }),
        gearStatsButton(v), vitButton(v),
        h("button", { type: "button", title: "Every attribute back to the class's base: the points come back to spend",
          onclick: () => push({ op: "respec", args: { name: v.name, stats: true } }) }, "Reset stats"),
        h("button", { type: "submit", class: "primary" }, "Try these numbers")));
    return form;
  }
  /* one press: the fewest Strength and Dexterity points that put on the worn items those keep off (worked out by the
     server, v.gear_stats, the lower item first so its own +Strength counts for the next) */
  function gearStatsButton(v) {
    const gs = v.gear_stats;
    if (!gs) return null;
    const parts = [gs.spend_str ? `+${fmt(gs.spend_str)} Str` : "", gs.spend_dex ? `+${fmt(gs.spend_dex)} Dex` : ""].filter(Boolean);
    const args = { name: v.name, statpts: gs.statpts };
    if (gs.spend_str) args.strength = gs.strength;
    if (gs.spend_dex) args.dexterity = gs.dexterity;
    // never queued against an old view: off while a change is tried or saved (busyMark), back on at the next render
    return h("button", { type: "button", class: "cv-pts", disabled: !!S.busy || S.queue.length > 0,
      title: "Spend the stat points the worn items the game does not count need: Strength and Dexterity only, the fewest that put every one on. Shown as a change below: press Do it to save it (a backup is kept).",
      onclick: () => push({ op: "set_stats", args }) }, `Stats for gear (${parts.join(", ")})`);
  }
  /* one press: the stat points left go to Vitality, up to its 1,023 */
  function vitButton(v) {
    const st = v.stats || {}, pts = Number(st.statpts || 0), vit = Number(st.vitality || 0);
    const addVit = Math.min(pts, Math.max(0, 1023 - vit));
    if (!(addVit > 0)) return null;
    return h("button", { type: "button", class: "cv-pts", disabled: !!S.busy || S.queue.length > 0,
      title: "Spend the stat points left on Vitality (up to 1,023): life rises with it",
      onclick: () => push({ op: "set_stats", args: { name: v.name, vitality: vit + addVit, statpts: pts - addVit } }) },
      addVit === pts ? `All ${fmt(addVit)} → Vitality` : `+${fmt(addVit)} → Vitality`);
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
    const icons = skillIcons(v.summary.class), edit = S.skillEdit && S.skillEdit.name === v.name ? S.skillEdit.pts : {};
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
      const bump = (e, d) => { e.preventDefault(); skillSet(v.name, s, Math.max(0, Math.min(d > 0 ? Math.max(20, p) : 99, p + d * (e.shiftKey ? 10 : 1)))); };
      b.addEventListener("click", (e) => bump(e, 1));
      b.addEventListener("contextmenu", (e) => bump(e, -1));
      tree.append(b);
    }
    card.replaceChildren(h("h3", { text: "Skills" }), h("div", { class: "cv-bar" }, seg,
      h("span", { class: "hint", text: `Skill points to spend: ${fmt((v.stats || {}).newskills ?? 0)} · click +1, right-click −1, Shift for 10` }),
      h("button", { type: "button", title: "Every skill to 0: the points come back to spend",
        onclick: () => { if (S.skillEdit && S.skillEdit.name === v.name) { clearTimeout(S.skT); S.skillEdit = null; } push({ op: "respec", args: { name: v.name, skills: true } }); } }, "Reset skills")), tree);
  }
  const clicks = () => !!S.skillEdit && Object.keys(S.skillEdit.pts).length > 0;   // skill clicks not tried yet
  function skillSet(who, s, p) {
    if (S.skillEdit && S.skillEdit.name !== who) foldSkills();   // another character's clicks: theirs go into the plan first
    if (p === s.points && !(S.skillEdit && S.skillEdit.pts[s.id] !== undefined)) return;
    if (!S.skillEdit) S.skillEdit = { name: who, pts: {} };
    S.skillEdit.pts[s.id] = p;
    drawSkills();
    clearTimeout(S.skT); S.skT = setTimeout(flushSkills, 450);
  }
  /* Try the skill clicks as one set_skills step of the character they were made on. The clicks it sent leave
     `skillEdit` once tried (or refused: the note says why); a skill clicked again meanwhile waits for the next try. */
  async function flushSkills() {
    const edit = S.skillEdit;
    clearTimeout(S.skT);
    if (!edit) return;
    if (S.busy) { S.skT = setTimeout(flushSkills, 200); return; }
    const who = edit.name, sent = { ...edit.pts };
    const steps = S.pending.slice(), last = steps[steps.length - 1];
    if (last && last.op === "set_skills" && last.args.name === who) {   // more clicks: one step, not one per click
      steps[steps.length - 1] = { op: "set_skills", args: { name: who, skills: { ...last.args.skills, ...sent } } };
    } else steps.push({ op: "set_skills", args: { name: who, skills: sent } });
    S.skSent = { edit, sent };
    try { await replan(steps, steps.length - 1); } finally { S.skSent = null; }
    if (S.skillEdit === edit) {
      for (const [id, p] of Object.entries(sent)) if (edit.pts[id] === p) delete edit.pts[id];
      clearTimeout(S.skT);
      if (!Object.keys(edit.pts).length) S.skillEdit = null; else S.skT = setTimeout(flushSkills, 450);
      drawSkills();
    }
  }
  /* Untried skill clicks become a set_skills step of the character they were made on: added to the plan (merged
     into a trailing one of theirs, else its own Step back), or queued while something is tried or saved. */
  function foldSkills() {
    const e = S.skillEdit;
    clearTimeout(S.skT); S.skillEdit = null;
    if (!e) return;
    const on = S.skSent && S.skSent.edit === e ? S.skSent.sent : {}, skills = {};
    for (const [id, p] of Object.entries(e.pts)) if (on[id] !== p) skills[id] = p;   // not the ones being tried already
    if (!Object.keys(skills).length) return;
    const step = { op: "set_skills", args: { name: e.name, skills } };
    if (S.busy) { S.queue.push([step]); busyMark(); return; }
    const last = S.pending[S.pending.length - 1];
    if (last && last.op === "set_skills" && last.args.name === e.name) {
      S.pending = S.pending.slice(0, -1).concat({ op: "set_skills", args: { name: e.name, skills: { ...last.args.skills, ...skills } } });
    } else { S.pending = S.pending.concat(step); S.groups.push(1); }
    S.folded = true;
  }

  /* ---- the advanced stats page (the game's 8 key) in a window that floats over the tab and can be moved. The lines
     are the ones BH.dll draws (its StatsDisplay), each as segments of [the game's colour code, text]; the numbers are
     pd2save's sheet of the save with the unsaved changes on it. A click on a line shows where its number comes from. */
  const BH_TONE = { 0: "g-white", 1: "g-red", 2: "g-green", 3: "g-blue", 4: "g-gold", 5: "g-grey", 7: "g-tan", 8: "g-orange", 9: "g-yellow", ":": "g-dkgreen", ";": "g-purple" };
  const bhSeg = ([c, t]) => h("span", { class: BH_TONE[c] || "", text: t });
  const SOCKET_WHY = "The socketed rune's, gem's or jewel's own bonus (the game's Gems.txt, or the jewel's own lines). A runeword's runes keep giving theirs: the runeword's own list does not hold these.";
  const bhSrc = (src) => h("ul", { class: "bh-src" }, src.map((x) => h("li", x.kind === "socket" ? { title: SOCKET_WHY } : {}, h("span", { text: clean(x.from) }),
    h("b", { text: typeof x.value === "string" ? x.value : (x.value > 0 && x.kind !== "base" ? "+" : "") + fmt(x.value) }))));
  function bhLine(segs, src) {
    const kids = segs.map(bhSeg);
    if (!src || !src.length) return h("div", { class: "bh-l" }, kids);
    return h("details", { class: "bh-l" }, h("summary", {}, kids), bhSrc(src));
  }
  /* the IAS (Frames) line: the right mouse skill's list, item IAS where the frames change; only the reached entry
     carries its frames, in orange. BH cuts a long line after its last "/" within 300 / 4 - 8 bytes (the next lines
     start 13 spaces in), counting a colour code as 4. */
  const BH_C = (c) => `\x01\x01c${c}`;
  const BH_WRAP = 300 / 4 - 8, BH_INDENT = " ".repeat(13);
  function bhWrap(s) {
    const cut = (x, n) => x.slice(0, n).lastIndexOf("/");
    let p = s.length > BH_WRAP ? cut(s, BH_WRAP) : -1;
    if (p < 0) return [s];
    const out = [s.slice(0, p + 1)];
    s = s.slice(p + 1);
    while (s.length > BH_WRAP - 16 && (p = cut(s, BH_WRAP - 16)) >= 0) { out.push(BH_INDENT + s.slice(0, p + 1)); s = s.slice(p + 1); }
    out.push(BH_INDENT + s);
    return out;
  }
  function bhCoded(line) {   // segments of [colour, text]; a drawn line starts in gold (4)
    const segs = []; let c = 4;
    line.split(/\x01\x01c(.)/).forEach((part, i) => { if (i % 2) c = part; else if (part) segs.push([c, part]); });
    return segs;
  }
  function bhIasLines(f) {
    if (f.na) return [[[4, "IAS (Frames): N/A"]]];
    if (f.fixed !== undefined) return [[[4, "IAS (Frames):"], [8, ` 0 (${f.fixed})`]]];
    if (!f.table) return [[[4, "IAS (Frames):"], [0, " –"]]];
    const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
    const parts = f.table.map((e) => {
      const now = e.per_hit && f.current_hits ? same(e.per_hit, f.current_hits) : e.frames === f.current;
      return now ? `${BH_C(8)}${e.at} (${e.per_hit ? e.per_hit.join("|") : e.frames})${BH_C(0)}` : `${e.at}`;
    });
    return bhWrap(`IAS (Frames):${BH_C(0)} ${parts.join(" / ")}`).map(bhCoded);
  }
  /* the Added Damage block: three rows in the page's two columns. Every range is drawn, 0-0 too, each damage plus
     its mastery % (cut toward 0); poison as min x length / 256 over length / 25 seconds. */
  const ADD_MASTERY = ["passive_mag_mastery", "passive_fire_mastery", "passive_cold_mastery", "passive_ltng_mastery", "passive_pois_mastery"];
  function bhAddedDamage(v, src) {
    const up = (x, m) => x + Math.min(Math.trunc((x * m) / 100), 2147483647);
    const rng = (mn, mx, m) => `${up(v(mn), v(m))}-${up(v(mx), v(m))}`;
    const len = v("skill_poison_override_length") > 0 ? v("skill_poison_override_length") : v("poisonlength");
    const pois = (s) => Math.trunc((up(v(s), v("passive_pois_mastery")) * len) / 256);
    const rows = [
      [[[4, "Added Damage:"], [0, ` ${v("item_normaldamage")}`]], [[8, rng("magicmindam", "magicmaxdam", "passive_mag_mastery")]]],
      [[[1, rng("firemindam", "firemaxdam", "passive_fire_mastery")]], [[3, rng("coldmindam", "coldmaxdam", "passive_cold_mastery")]]],
      [[[9, rng("lightmindam", "lightmaxdam", "passive_ltng_mastery")]], [[2, `${pois("poisonmindam")}-${pois("poisonmaxdam")} over ${(len / 25).toFixed(1)}s`]]],
    ];
    const kids = rows.map((cols) => h("div", { class: "bh-r" }, cols.map((segs) => h("span", { class: "bh-c" }, segs.map(bhSeg)))));
    if (!src || !src.length) return h("div", { class: "bh-l bh-2" }, kids);
    return h("details", { class: "bh-l bh-2" }, h("summary", {}, kids), bhSrc(src));
  }
  // two lines of BH's that share a row of the page's two columns; `gap`: its 8 px more above; `right`: the Level line
  const bhPair = (a, b, gap = false, right = false) => h("div", { class: `bh-r${gap ? " bh-g" : ""}${right ? " bh-rr" : ""}` }, a, b);
  const bhGap = (el) => { if (el) el.classList.add("bh-g"); return el; };
  const BH_CRIT = ["bh_crit_252", "bh_crit_135", "bh_crit_128", "passive_critical_strike", "item_crit_chance"];
  function bhPage(r, diff, merc) {
    const A = r.advanced || {};
    const v = (s) => ((A[s] || {}).value || 0);
    const RAW = { poisonmindam: "Poison damage, minimum (in 1/256 a frame, as the save holds it)", poisonmaxdam: "Poison damage, maximum (in 1/256 a frame)",
      poisonlength: "Poison length (in frames, 25 a second)", skill_poison_override_length: "Poison length set by a skill (in frames)" };
    const src = (...ss) => ss.flatMap((s) => ((A[s] || {}).sources || []).map((x) => ({ ...x, from: `${RAW[s] || (A[s] || {}).label || s}: ${x.from}` })));
    // a resistance line shows the number after the difficulty's penalty: that penalty is one of its rows
    const DIFF_NAME = { normal: "Normal", nightmare: "Nightmare", hell: "Hell" };
    const resSrc = (...ss) => src(...ss).concat(p ? [{ from: `${DIFF_NAME[diff] || diff} difficulty's penalty`, kind: "base", value: p }] : []);
    const res = r.resistances || {}, pen = ((res.fire || {}).by_difficulty || {})[diff] || {};
    const p = pen.penalty || 0;
    const rv = (k) => (res[k] ? res[k].total + p : 0), rmax = (k) => (res[k] ? res[k].max : 75);
    const L = [];
    L.push(bhPair(bhLine([[4, "Name:"], merc ? [";", " Mercenary"] : [0, ` ${clean(r.name)}`]]), bhLine([[4, "Level:"], [0, ` ${r.level}`]]), false, true));
    L.push(h("div", { class: "bh-l", title: "The game works the first number out from the area you are in; a save does not hold it." },
      h("span", { class: "g-gold", text: "XP: – / Additional XP:" }), h("span", { class: "g-dkgreen", text: ` ${v("item_addexperience")}%` })));
    L.push(bhGap(bhLine([[4, "Fire Resist:"], [1, ` ${rv("fire")}`], [0, ` / ${rmax("fire")}`]], resSrc("fireresist", "maxfireresist"))));
    const coldLen = v("item_cannotbefrozen") > 0 ? 0 : (2 - Math.min(v("item_halffreezeduration"), 2)) * 50;
    L.push(bhLine([[4, "Cold Resist:"], [3, ` ${rv("cold")}`], [0, ` / ${rmax("cold")}`], [4, "  Length:"], [3, ` ${coldLen}%`]], resSrc("coldresist", "maxcoldresist", "item_halffreezeduration", "item_cannotbefrozen")));
    L.push(bhLine([[4, "Lightning Resist:"], [9, ` ${rv("lightning")}`], [0, ` / ${rmax("lightning")}`]], resSrc("lightresist", "maxlightresist")));
    L.push(bhLine([[4, "Poison Resist:"], [2, ` ${rv("poison")}`], [0, ` / ${rmax("poison")}`], [4, "  Length:"], [":", ` ${100 - v("item_poisonlengthresist") - p}%`]], resSrc("poisonresist", "maxpoisonresist", "item_poisonlengthresist")));
    // the game compares both bounds unsigned: a negative value shows 75, a negative length stays
    const ce = v("curse_effectiveness"), cl = 100 - v("curse_resistance");
    L.push(bhLine([[4, "Curse Resist:"], [8, ` ${(ce >>> 0) < 75 ? ce : 75} /`], [0, " 75"], [4, " Length:"], [0, ` ${(cl >>> 0) <= 25 ? 25 : cl}%`]], src("curse_effectiveness", "curse_resistance")));
    const ab = (f, pct, c) => [[c, `${v(f)}`], [0, "/"], [c, `${v(pct)}%`]];
    L.push(bhGap(bhLine([[4, "Absorption: "], ...ab("item_absorbfire", "item_absorbfire_percent", 1), [0, " "], ...ab("item_absorbcold", "item_absorbcold_percent", 3), [0, " "],
      ...ab("item_absorblight", "item_absorblight_percent", 9), [0, " "], ...ab("item_absorbmagic", "item_absorbmagic_percent", 8)],
    src("item_absorbfire", "item_absorbfire_percent", "item_absorbcold", "item_absorbcold_percent", "item_absorblight", "item_absorblight_percent", "item_absorbmagic", "item_absorbmagic_percent"))));
    L.push(bhLine([[4, "Damage Reduction: "], ...ab("normal_damage_reduction", "damageresist", 7), [0, " "], ...ab("magic_damage_reduction", "magicresist", 8)],
      src("normal_damage_reduction", "damageresist", "magic_damage_reduction", "magicresist")));
    L.push(bhLine([[4, "Attacker Takes Damage:"], [0, ` ${v("item_attackertakesdamage")}`], [9, ` ${v("item_attackertakeslightdamage")}`]], src("item_attackertakesdamage", "item_attackertakeslightdamage")));
    const five = (stats) => stats.map((s, i) => [[1, 3, 9, 2, 8][i], ` ${v(s)}%`]);
    const MAST = ["passive_fire_mastery", "passive_cold_mastery", "passive_ltng_mastery", "passive_pois_mastery", "passive_mag_mastery"];
    const PIER = ["passive_fire_pierce", "passive_cold_pierce", "passive_ltng_pierce", "passive_pois_pierce", "passive_mag_pierce"];
    L.push(bhGap(bhLine([[4, "Elemental Mastery:"], ...five(MAST)], src(...MAST))), bhLine([[4, "Elemental Pierce:"], ...five(PIER)], src(...PIER)));
    L.push(bhLine([[4, "Physical Pierce:"], [7, ` ${v("passive_phys_pierce")}%`]], src("passive_phys_pierce")));
    const ar = A.bh_base_ar, arEq = ar ? ar.equip : v("tohit");
    const arDex = ar ? `${ar.dex}` : merc ? "–" : `${r.attack_rating ? r.attack_rating.value - v("tohit") : 0}`;
    L.push(bhLine([[4, "Base AR:"], [5, " dex:"], [0, ` ${arDex}`], [5, " equip:"], [0, arEq < 0 ? `${arEq}` : ` ${arEq}`], [5, " total:"],
      [0, ` ${ar ? ar.total : merc ? "–" : Number(arDex) + arEq}`]],
      ar ? (merc ? ar.sources.map((x) => (/ToHitFactor/.test(x.from) ? { ...x, from: `${x.from}: your class, which the game's page uses for the mercenary too` } : x)) : ar.sources)
        : merc ? null : r.attack_rating ? r.attack_rating.sources : null));
    const defDex = Math.trunc(v("dexterity") / 4), equip = r.defense && r.defense.equip !== undefined ? r.defense.equip : v("armorclass");
    L.push(bhLine([[4, "Base Def:"], [5, " dex:"], [0, ` ${defDex}`], [5, " equip:"], [0, ` ${equip}`], [5, " total:"], [0, ` ${defDex + equip}`]],
      r.defense ? r.defense.sources.filter((x) => !/^[+-]\d+% /.test(x.from) && x.from !== "rounding") : null));
    const bd = A.base_damage || { one_handed: [v("mindamage"), v("maxdamage")], two_handed: [v("secondary_mindamage"), v("secondary_maxdamage")] };
    L.push(bhLine([[4, "Base Damage:"], [5, " 1h:"], [0, ` ${bd.one_handed[0]}-${bd.one_handed[1]}`], [5, " 2h:"], [0, ` ${bd.two_handed[0]}-${bd.two_handed[1]}`]],
      bd.sources || src("mindamage", "maxdamage", "secondary_mindamage", "secondary_maxdamage")));
    const plain = ([l, s]) => bhLine([[4, l], [0, ` ${v(s)}`]], src(s));
    [[["Cast Rate:", "item_fastercastrate"], ["Block Rate:", "item_fasterblockrate"]], [["Hit Recovery:", "item_fastergethitrate"], ["Run/Walk:", "item_fastermovevelocity"]],
      [["Attack Rate:", "attackrate"], ["IAS:", "item_fasterattackrate"]]].forEach(([a, b], i) => L.push(bhPair(plain(a), plain(b), i === 0)));
    const bpLine = (label, value, tab) => {
      if (!tab || !tab.length) return null;
      const reached = tab.filter((x) => x.at <= value).pop();
      const segs = [[4, label]];
      tab.forEach((x, i) => { segs.push([x === reached ? 8 : 0, `${i ? " / " : " "}${x.at}`]); });
      return bhLine(segs);
    };
    const bbp = A.bh_breakpoints;
    if (bbp) {
      L.push(bhGap(bhLine([[4, "Breakpoints ("], [0, bbp.header], [4, "):"]])));
      L.push(bpLine("FCR:", v("item_fastercastrate"), bbp.fcr), bpLine("FHR:", v("item_fastergethitrate"), bbp.fhr));
      if (A.ias_frames) L.push(bhIasLines(A.ias_frames).map((segs, i) => (i ? bhLine(segs) : bhLine(segs, src("item_fasterattackrate")))));
    }
    // the game's own sums on these lines, not the plain totals (pd2save's sheet works the extra parts out)
    const cb = v("item_crushingblow") + v("bh_crushingblow_134") + v("bh_smite");
    const cbe = v("item_crushingblow_efficiency") + v("bh_crushingblow_efficiency_134") + 100;
    L.push(bhPair(bhLine([[4, "Crushing Blow:"], [0, ` ${cb} / ${cbe}%`]], src("item_crushingblow", "bh_crushingblow_134", "bh_smite", "item_crushingblow_efficiency", "bh_crushingblow_efficiency_134")),
      bhLine([[4, "Open Wounds: "], [0, `${v("item_openwounds")}%/+${v("deep_wounds") + v("bh_openwounds_level")}`]], src("item_openwounds", "deep_wounds", "bh_openwounds_level")), true));
    const uMin = (x, cap) => ((x >>> 0) >= (cap >>> 0) ? cap : x);
    const dsMax = uMin(v("item_maxdeadlystrike") + 75, 100);
    L.push(bhPair(bhLine([[4, "Deadly Strike:"], [0, ` ${uMin(v("item_deadlystrike"), dsMax)} / ${dsMax} / ${v("item_ds_multiplier") + 150}%`]], src("item_deadlystrike", "item_maxdeadlystrike", "item_ds_multiplier")),
      bhLine([[4, "Critical Strike: "], [0, `${Math.min(BH_CRIT.reduce((n, s) => n + v(s), 0), 75)} / 75 / ${v("item_crit_multiplier") + 200 + v("bh_crit_multiplier_19")}%`]],
        src(...BH_CRIT, "item_crit_multiplier", "bh_crit_multiplier_19"))));
    L.push(bhPair(bhLine([[4, "Life Leech:"], [1, ` ${v("lifedrainmindam")}`]], src("lifedrainmindam")), bhLine([[4, "Mana Leech:"], [3, ` ${v("manadrainmindam")}`]], src("manadrainmindam"))));
    L.push(bhPair(bhLine([[4, "Projectile Pierce:"], [0, ` ${v("item_pierce") + v("skill_pierce")}`]], src("item_pierce", "skill_pierce")),
      bhLine([[4, "HP/MP per Kill:"], [1, ` ${v("item_healafterkill")}`], [0, " /"], [3, ` ${v("item_manaafterkill")}`]], src("item_healafterkill", "item_manaafterkill"))));
    L.push(bhAddedDamage(v, src("item_normaldamage", "magicmindam", "magicmaxdam", "firemindam", "firemaxdam", "coldmindam", "coldmaxdam",
      "lightmindam", "lightmaxdam", "poisonmindam", "poisonmaxdam", "poisonlength", "skill_poison_override_length", ...ADD_MASTERY)));
    L.push(bhPair(bhLine([[4, "Magic Find:"], [3, ` ${v("item_magicbonus")}`]], src("item_magicbonus")), bhLine([[4, "Gold Find:"], [9, ` ${v("item_goldbonus")}`]], src("item_goldbonus"))));
    if (!merc) L.push(bhLine([[4, "Stash Gold:"], [9, ` ${v("goldbank")}`]], src("goldbank")));
    return h("div", { class: "bh" }, L.flat(Infinity).filter(Boolean));
  }
  const DIFFS3 = ["normal", "nightmare", "hell"];
  const statsDiff = (v) => S.diff || ((v.summary.progression || 0) >= 10 ? "hell" : (v.summary.progression || 0) >= 5 ? "nightmare" : "normal");
  function statsPos() {
    if (!S.statsPos) {
      try { S.statsPos = JSON.parse(localStorage.getItem("bisburg.statsPos") || "null"); } catch (_) { S.statsPos = null; }
      if (!S.statsPos || typeof S.statsPos.x !== "number" || typeof S.statsPos.y !== "number") S.statsPos = { x: window.innerWidth - 500, y: 104 };
    }
    S.statsPos = { x: Math.max(0, Math.min(window.innerWidth - 120, S.statsPos.x)), y: Math.max(0, Math.min(window.innerHeight - 60, S.statsPos.y)) };
    return S.statsPos;
  }
  function moveStats(e) {
    if (e.button !== 0 || e.target.closest("button")) return;
    const win = e.currentTarget.parentNode, r = win.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    e.preventDefault();
    const move = (ev) => {
      S.statsPos = { x: Math.max(0, Math.min(window.innerWidth - 120, ev.clientX - dx)), y: Math.max(0, Math.min(window.innerHeight - 60, ev.clientY - dy)) };
      win.style.left = `${S.statsPos.x}px`; win.style.top = `${S.statsPos.y}px`;
    };
    const up = () => {
      removeEventListener("pointermove", move); removeEventListener("pointerup", up);
      try { localStorage.setItem("bisburg.statsPos", JSON.stringify(S.statsPos)); } catch (_) { /* private mode: not kept */ }
    };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  }
  function statsWin(v) {
    const merc = S.doll === "merc", diff = statsDiff(v), pos = statsPos();
    const sheets = v.sheet || {}, set2 = !merc && S.swap === 2;
    const sh = merc ? sheets.mercenary : (set2 && sheets.character_set2) || sheets.character;   // the I/II tab's set
    const body = !v.sheet ? h("div", { class: "hint", text: "Working out the numbers…" })
      : !sh || !sh.advanced ? h("div", { class: "hint", text: merc && !(v.mercenary || {}).present ? "No mercenary hired." : (sh && sh.note) || "No numbers for this one." })
        : bhPage(sh, diff, merc);
    return h("div", { class: "bhwin", id: "cv-stats", role: "dialog", "aria-label": "Advanced stats", style: { left: `${pos.x}px`, top: `${pos.y}px` } },
      h("div", { class: "bhwin-bar", title: "Drag to move", onpointerdown: moveStats },
        h("span", { class: "bhwin-t", text: merc ? "Mercenary stats" : set2 ? "Character stats (II)" : "Character stats" }),
        h("div", { class: "bhwin-d", title: "The game shows the resistances of the difficulty you are in" }, DIFFS3.map((d) =>
          h("button", { type: "button", class: d === diff ? "on" : "", onclick: () => { S.diff = d; render(); } }, d[0].toUpperCase() + d.slice(1)))),
        h("button", { type: "button", class: "bhwin-x", title: "Close (8 or Esc)", "aria-label": "Close", onclick: () => toggleStats(false) }, "×")),
      body,
      h("div", { class: "bhwin-foot", text: (S.pending.length ? "With the changes not saved yet. " : "") + "Click a line to see where its number comes from." }));
  }
  function toggleStats(on) {
    S.stats = on === undefined ? !S.stats : !!on;
    if (!S.view) return;
    if (S.stats && !S.view.sheet && !S.busy) { S.sheetRetry = true; refresh(); } else render();
  }
  document.addEventListener("keydown", (e) => {
    const r = root();
    if (!r || r.hidden || e.ctrlKey || e.altKey || e.metaKey) return;
    const t = e.target, typing = t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ""));
    if (e.key === "8" && !typing) { e.preventDefault(); toggleStats(); } else if (e.key === "Escape" && S.stats) toggleStats(false);
  });

  /* ---- the whole tab */
  function head(v) {
    const sm = v.summary;
    return h("div", { class: "cv-head" },
      h("div", {}, h("h2", { text: sm.name }), h("span", { class: "hint", text: `Level ${sm.level} ${sm.class} · ${sm.difficulty_unlocked || ""}${sm.hardcore ? " · hardcore" : ""}${sm.died ? (sm.hardcore ? " · dead (hardcore)" : " · has died") : ""}` })),
      h("div", { class: "kvs" }, h("span", {}, "Gold ", h("b", { text: fmt(sm.gold) })), h("span", {}, "Stash gold ", h("b", { text: fmt(sm.stash_gold) })),
        h("span", {}, "Items ", h("b", { text: fmt(sm.items) }))),
      h("button", { type: "button", class: `ghost${S.stats ? " on" : ""}`, id: "cv-stats-btn", title: "The game's advanced stats page (the 8 key), in a window you can move", onclick: () => toggleStats() }, "Stats (8)"),
      h("button", { type: "button", class: `ghost${S.bk ? " on" : ""}`, title: "Earlier copies of this character and of the shared stash, kept before each change: put one back", onclick: () => toggleBackups() }, "Backups"),
      h("button", { type: "button", class: `ghost${S.copyOpen ? " on" : ""}`, title: "Make a second character from this one, under a new name", onclick: () => toggleCopy() }, "Copy"),
      sm.hardcore && sm.died ? h("button", { type: "button", class: "ghost", disabled: true, title: "Revive it first" }, "Make softcore")
        : h("button", { type: "button", class: "ghost", title: sm.hardcore
          ? "Make this character softcore: it plays with the softcore shared stash and its stash gold. Nothing else changes."
          : "Make this character hardcore: it plays with the hardcore shared stash and its stash gold. Nothing else changes.",
        onclick: () => push({ op: "set_hardcore", args: { name: v.name, hardcore: !sm.hardcore } }) }, sm.hardcore ? "Make softcore" : "Make hardcore"),
      sm.hardcore && sm.died ? h("button", { type: "button", class: "ghost", title: "Make this dead hardcore character playable again", onclick: () => push({ op: "revive_character", args: { name: v.name } }) }, "Revive") : null,
      h("button", { type: "button", class: "ghost", title: "Read the files again", onclick: () => { forget = true; refresh(); } }, "Reload"));
  }
  /* ---- Copy: a second character made from the saved file, under a name the player types, in one press */
  function toggleCopy(on) {
    S.copyOpen = on === undefined ? !S.copyOpen : !!on;
    render();
    const i = S.copyOpen && $("#cv-copy-name");
    if (i) i.focus();
  }
  async function copyIt(v) {
    const new_name = (S.copyName || "").trim();
    if (S.copyBusy || S.busy || unsaved() > 0 || !new_name) return;
    S.copyBusy = true; render();
    let r;
    try { r = await api("/api/copy_character", { name: v.name, new_name }); } catch (e) { r = { error: "BISburg did not answer." }; }
    S.copyBusy = false;
    if (r.error) { S.note = { text: r.error, cls: "err" }; render(); return; }   // the typed name stays in the row
    S.copyOpen = false; S.copyName = "";
    S.note = { text: `${r.done}.`, cls: "done" };
    say("bot done", r.done);
    st.selected = r.name; await poll(); select(r.name);
  }
  function copyRow(v) {
    if (!S.copyOpen) return null;
    const held = unsaved() > 0;
    const inp = h("input", { id: "cv-copy-name", maxlength: 15, autocomplete: "off", spellcheck: "false", placeholder: "New name (2-15 letters)",
      oninput: (e) => { S.copyName = e.target.value; },
      onkeydown: (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); toggleCopy(false); } } });
    inp.value = S.copyName || ""; draft(inp, "copy:name", "");   // the focus stays in it across redraws
    const go = h("button", { type: "submit", class: "primary" }, S.copyBusy ? "Copying…" : "Make the copy");
    go.disabled = held || !!S.copyBusy || !!S.busy;
    return h("form", { class: "cv-copy", onsubmit: (e) => { e.preventDefault(); copyIt(v); } }, inp, go,
      h("button", { type: "button", onclick: () => toggleCopy(false) }, "Cancel"),
      h("div", { class: held ? "hint warn" : "hint", text: held ? "Do it or Discard all the unsaved changes first: the copy is made from the saved file."
        : "A new save with everything this character has; this one is not changed. Its items get new ids, as Copy to gives one item." }));
  }
  function corpseLine(v) {   // a character that died: what it wore lies on its corpse, not on the slots
    const c = v.corpse;
    if (!c || !c.count) return null;
    const n = c.count, names = (c.names || []).join(", ") + (n > (c.names || []).length ? " and more" : "");
    return h("div", { class: "cv-note warn", id: "cv-corpse" },
      `Died: ${n} item${n === 1 ? " lies" : "s lie"} on its corpse (what it wore). The game gives ${n === 1 ? "it" : "them"} back when the corpse is picked up in town. `,
      h("button", { type: "button", class: "ghost", title: `Take back now: ${names}`, onclick: () => push({ op: "corpse_take", args: { name: v.name } }) }, n === 1 ? "Take it back" : "Take them back"));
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
          h("button", { type: "button", id: "cv-back", title: "Take back the last change made here (every line it added)", onclick: () => {
            if (S.busy || S.queue.length) return;   // off meanwhile (busyMark)
            if (clicks()) { clearTimeout(S.skT); S.skillEdit = null; drawSkills(); return; }   // the last change: skill clicks not tried yet
            const n =S.groups.length ? S.groups[S.groups.length - 1] : 1; replan(S.pending.slice(0, -n), S.pending.length - n); } }, "Step back"),
          h("button", { type: "button", onclick: discard }, "Discard all"))),
      h("ol", {}, S.plan.lines.map((l) => h("li", { text: l }))), det,
      h("div", { class: "hint warn", id: "cv-game", hidden: !(st && st.game_running), text: "The game is running: close it before pressing Do it." })));
    return out;
  }
  /* ---- backups: the copies kept before each change, listed with a plain label; any one can be put back */
  async function toggleBackups(on, stash) {
    if (on === undefined) on = !S.bk;
    if (!on) { S.bk = null; render(); return; }
    const bk = S.bk = { name: S.name, stash: !!stash, list: null, warn: null, err: null }; render();
    let r;
    try { r = await api("/api/backups", { name: S.name, stash: bk.stash }); } catch (e) { r = { error: "BISburg did not answer." }; }
    if (S.bk !== bk || bk.name !== S.name) return;   // closed, switched or another character meanwhile
    bk.list = r.backups || []; bk.played = !!r.played; bk.file = r.file || ""; bk.gone = !!r.gone; bk.err = r.error || null; render();
  }
  async function putBack(id, force) {
    const bk = S.bk;
    if (!bk || bk.busy || S.busy) return;
    bk.busy = id; bk.warn = null; bk.err = null; render();
    let r;
    try { r = await api("/api/restore", { name: bk.name, id, force: !!force, stash: bk.stash }); } catch (e) { r = { error: "BISburg did not answer." }; }
    bk.busy = null;
    if (r.warn) { bk.warn = { id, text: r.warn }; render(); return; }
    if (r.error) { bk.err = r.error; render(); poll(); return; }
    const many = (r.files || []).length > 1;
    S.note = { text: r.brought ? `${r.done}.`   // the file was not there: there is no earlier one for Undo to bring back
      : `${r.done}. ${many ? "The files as they were are" : "The file as it was is"} kept too: "Undo last change" brings ${many ? "them" : "it"} back.`, cls: "done" };
    S.bk = null; forget = true; await load(); await poll();
    if (r.brought && !bk.stash) select(bk.name);   // the character is in the list again: it opens as any other
  }
  function backupsCard(v) {
    const bk = S.bk;
    if (!bk || bk.name !== S.name) return null;
    const stashWord = v && v.summary.hardcore ? "the hardcore shared stash" : "the shared stash";
    const when = (t) => (t ? new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "");
    let body;
    if (!bk.list) body = h("div", { class: "hint", text: bk.err || "Reading the backups…" });
    else if (!bk.list.length) body = h("div", { class: "hint", text: bk.gone ? `No copies of ${bk.stash ? stashWord : bk.name} are left in BISburg's backups.`
      : `No backups of ${bk.stash ? stashWord : "this character"} yet: one is kept each time BISburg saves a change.` });
    else body = h("ol", { class: "bk-list" }, bk.list.map((b) => {
      const btn = h("button", { type: "button", onclick: () => putBack(b.id) }, bk.busy === b.id ? "Putting back…" : "Put back");
      btn.disabled = !!bk.busy || !!S.pending.length || b.same || !!S.busy;
      const warn = bk.warn && bk.warn.id === b.id ? h("div", { class: "bk-warn" }, h("div", { class: "hint warn", text: bk.warn.text }),
        h("div", { class: "acts-r" }, h("button", { type: "button", onclick: () => putBack(b.id, true) }, "Put back anyway"),
          h("button", { type: "button", onclick: () => { bk.warn = null; render(); } }, "Keep my play"))) : null;
      const also = (b.also || []).length ? h("div", { class: "hint", text: bk.gone ? `That change also wrote (left as they are now): ${b.also.join(", ")}` : `Also puts back: ${b.also.join(", ")}` }) : null;
      const gone = (b.gone || []).length ? h("div", { class: "hint", text: `Not put back (no longer in the Save folder): ${b.gone.join(", ")}` }) : null;
      return h("li", {}, h("div", { class: "bk-row" }, h("span", { class: "bk-t", text: when(b.time) }),
        h("span", { class: "bk-l" }, "Before: ", h("b", { text: b.label })),
        b.more > 0 ? h("span", { class: "hint", text: `and ${b.more} more change${b.more === 1 ? "" : "s"} saved with it` }) : null,
        b.same ? h("span", { class: "hint", text: "same as now" }) : null, btn), also, gone, warn);
    }));
    const shown = !!v && !!v.stash && (!v.stash.note || v.stash.present || v.stash.backed_up);   // a damaged or missing stash file with copies kept
    const seg = shown ? h("div", { class: "seg" }, [[false, v.summary.name], [true, v.summary.hardcore ? "Hardcore shared stash" : "Shared stash"]].map(([st, label]) =>
      h("button", { type: "button", class: bk.stash === st ? "on" : "", onclick: () => { if (bk.stash !== st && !bk.busy) toggleBackups(true, st); } }, label))) : null;
    const file = bk.stash ? stashWord : "this character";
    return h("div", { class: "card bk" },
      h("div", { class: "cv-p-head" }, h("h3", { text: "Backups" }), seg,
        h("button", { type: "button", class: "ghost", onclick: () => toggleBackups(false) }, "Close")),
      h("div", { class: "hint", text: bk.gone ? `${bk.stash ? stashWord.replace(/^t/, "T") : bk.name} is no longer in the Save folder. Put back brings this one file back as it was just before that Do it; the other files that press wrote stay as they are now.`
        : `Each copy is ${file} as it was just before one Do it (every change that press saved). Putting it back also puts back the other files that press wrote, so an item it moved is neither lost nor doubled. Putting one back keeps a copy of the files as they are now, so Undo can bring them back.` }),
      S.pending.length ? h("div", { class: "hint warn", text: "Do it or Discard all the unsaved changes first." }) : null,
      bk.played ? h("div", { class: "hint warn", text: `The game has saved ${bk.file || file} since BISburg last did: putting a copy back loses that play.` }) : null,
      bk.err && bk.list ? h("div", { class: "cv-note err", text: bk.err }) : null, body);
  }
  /* what runs now, and how many changes wait their turn; Do it, Step back and the Gear row are off until the next render() */
  const BUSY = { try: "Trying it on a copy of your save…", save: "Saving (a backup is kept)…", read: "Reading the character…",
    plan: "Working out the gear changes…" };
  function busyMark() {
    if (!S.busy) return;
    const b = $("#cv-busy"), n = S.queue.length;
    if (b) { b.hidden = false; b.textContent = (BUSY[S.busy] || BUSY.try) + (n ? ` (${n} more change${n === 1 ? "" : "s"} waiting)` : ""); }
    for (const id of ["#cv-do", "#cv-back"]) { const x = $(id); if (x) x.disabled = true; }
    for (const x of document.querySelectorAll("#cv-gear button, .cv .cv-pts")) x.disabled = true;
  }
  function discard() {   // Discard all: the unsaved changes, the queued ones and untried skill clicks; then read again
    clearTimeout(S.skT); S.skillEdit = null; unqueue(); S.note = null; forget = true;
    S.pending = []; S.groups = []; S.plan = null; S.folded = false;
    if (S.busy) { S.drop++; render(); return; }   // what is tried now is thrown away when it answers, then read again
    load();
  }
  function render() {
    const r = root();
    if (!r) return;
    const top = r.scrollTop;
    const drafts = forget ? null : captureDrafts(r);
    if (forget) S.copy = false;
    forget = false;
    hideTip();
    if (!S.view) {
      if (S.name && !S.busy && S.note && S.note.read === S.name) {   // the read failed: say why, and keep the way back
        r.replaceChildren(...[h("div", { class: "card" }, h("div", { class: "hint cv-empty", text: S.note.text }),
          h("div", { class: "acts-r" }, h("button", { type: "button", onclick: () => toggleBackups() }, "Backups"),
            h("button", { type: "button", onclick: () => { S.note = null; forget = true; refresh(); } }, "Read again"))), backupsCard(null)].filter(Boolean));
        return;
      }
      r.replaceChildren(h("div", { class: "hint cv-empty", text: (S.note && S.note.text) || (S.busy ? "Reading the character…" : "Pick a character on the left.") }));
      return;
    }
    const v = S.view, j = S.jump && !S.busy && S.jump.name === v.name ? S.jump.hit : null;
    if (j) { S.jump = null; aim(v, j); }
    r.replaceChildren(...[head(v), copyRow(v), corpseLine(v), ...pendingBar(), h("div", { class: "hint", id: "cv-busy", hidden: true, text: "Trying it on a copy of your save…" }), backupsCard(v),
      h("div", { class: "cv-top" }, dollCol(v), gridCol(v), inspector(v)), buildCard(v), statsCard(v), countersCard(v), progressCard(v), skillsCard(v), S.stats ? statsWin(v) : null]
      .filter((c) => c !== null && c !== undefined && c !== false));   // a card with nothing to show is left out, not written as "null"
    r.scrollTop = top;
    if (drafts) restoreDrafts(r, drafts);
    if (j) land(r, j);
    busyMark();
  }
  // Find in saves: the hit's grid, doll and item on the character it opened, then what to bring into view
  function aim(v, hit) {
    const c = hit.container, sel = hit.key ? { owner: hit.owner, key: hit.key } : null;
    S.edit = null; S.copy = false;
    if (c === "shared") { S.place = `shared:${hit.tab}`; S.sel = sel; }
    else if (c === "inventory" || c === "stash" || c === "cube") { S.place = c; S.sel = sel; }
    else if (c === "equipped" || c === "belt") { S.doll = "char"; if (c === "equipped") { S.swap = /^swap /.test(hit.slot || "") ? 2 : 1; S.swapFor = v.name; } S.sel = sel; }
    else if (c === "mercenary") {
      const its = (v.mercenary || {}).items || [], f = its.find((i) => i.where === `equipped ${hit.slot}`) || its.find((i) => i.name === hit.name);
      S.doll = "merc"; S.sel = f ? { owner: "merc", key: f.key } : null;
    }
    else { S.sel = null; }
  }
  function land(r, hit) {
    let to = r.querySelector(".cv-top");
    if (hit.container === "currency") {   // the counters card, filtered to the hit's counter
      const q = r.querySelector("#cv-cnt-q");
      if (q) { q.value = String(hit.name || "").replace(/\s+/g, " ").trim(); q.dispatchEvent(new Event("input", { bubbles: true })); to = q.closest(".card"); }
    } else if (hit.container === "corpse") to = r.querySelector("#cv-corpse") || to;
    if (to) to.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
  // what was typed or picked and not tried yet, from the outgoing page: {key: {cur, base}} and the focused key
  function captureDrafts(r) {
    const keep = new Map(), a = document.activeElement;
    for (const el of r.querySelectorAll("[data-draft]")) {
      if (el.disabled) continue;
      const cur = el.type === "checkbox" ? String(el.checked) : el.value;
      if (cur !== el.dataset.base) keep.set(el.dataset.draft, { cur, base: el.dataset.base });
    }
    return { keep, focus: a && a.dataset ? a.dataset.draft || null : null };
  }
  function restoreDrafts(r, d) {
    const done = new Set();
    for (let pass = 0; pass < 3 && d.keep.size > done.size; pass++) {
      let did = false;
      for (const el of r.querySelectorAll("[data-draft]")) {
        const k = el.dataset.draft, x = d.keep.get(k);
        if (!x || done.has(k)) continue;
        if (!el.isConnected) continue;
        done.add(k);
        if (x.base !== el.dataset.base) continue;   // the saved number under it changed: the draft is dropped
        const box = el.type === "checkbox", sel = el.tagName === "SELECT";
        if (box) el.checked = x.cur === "true"; else el.value = x.cur;
        if (sel && el.value !== x.cur) { el.value = el.dataset.base; continue; }   // that option is gone
        el.dispatchEvent(new Event(sel || box ? "change" : "input", { bubbles: true }));
        did = true;
      }
      if (!did) break;
    }
    if (d.focus) {
      try { const f = [...r.querySelectorAll("[data-draft]")].find((e) => e.dataset.draft === d.focus); if (f) f.focus({ preventScroll: true }); } catch (e) { /* no focus to give back */ }
    }
  }

  /* ---- what the page calls */
  function refresh() {   // read again: the unsaved changes stay and are tried again on the files as they are now
    S.stale = false;
    if (S.busy) { S.gen++; render(); return; }   // what is tried or read now is done again when it answers
    if (S.pending.length) return replan(S.pending, S.pending.length);
    render(); return load();
  }
  function follow(name) {
    if (name === S.name) return;
    if (S.jump && S.jump.name !== name) S.jump = null;
    if (!S.pending.length && S.busy !== "try") unqueue();   // it ends in a fresh read: what waited on the old view goes
    foldSkills();   // untried skill clicks stay with the character they were made on: a step of theirs in the plan
    forget = true; S.copy = false; S.name = name; S.sel = null; S.bk = null; S.copyOpen = false; S.stale = true; S.gen++;
    S.swap = 1; S.swapFor = null;   // its first read opens I/II on its saved active set
    if (S.note && S.note.read && S.note.read !== name) S.note = null;
    if (!S.pending.length) S.view = null;
  }
  function show(name) {   // the tab was opened; a name opens that character's Backups (one that does not open)
    if (name && name !== S.name && unsaved() > 0) {
      S.note = { text: "Do it or Discard all the unsaved changes first, then open that character's Backups.", cls: "err" };
      render(); return;
    }
    follow(name || (st && st.selected));
    if (name) toggleBackups(true, false);
    if (S.stale) refresh(); else render();
  }
  function select(name) { follow(name); if (S.stale && !root().hidden) refresh(); }       // another character in the list
  function stale(note) { S.stale = true; S.gen++; if (note) S.note = note; if (!root().hidden) refresh(); }   // the files changed elsewhere (chat, Undo)
  function switched() {   // another Save folder (or game folder) is open: nothing of the old one's characters stays
    clearTimeout(S.skT); S.skillEdit = null; unqueue();
    S.pending = []; S.groups = []; S.plan = null; S.folded = false; S.sel = null; S.edit = null; S.build = null;
    S.bk = null; S.copyOpen = false; S.note = null; S.copy = false; S.name = null; S.view = null; S.jump = null;
    S.swap = 1; S.swapFor = null;
    forget = true; S.stale = true; S.gen++; reread = false; why = ""; closed = false; switching = true;
    render();
  }
  function tick() {
    const g = $("#cv-game"); if (g && st) g.hidden = !st.game_running;
    const on = !!(st && st.game_running);
    if (ran === true && !on) { reread = true; closed = true; why = "Diablo II was closed: the tab now shows the character as the game saved it."; }
    ran = on;
    if (switching) {   // the new folder's characters are read once its tables are: then its selected one is shown
      if (!st || st.tables === "loading") return;
      switching = false; gen = st.tables_gen;
      if (st.selected) select(st.selected); else render();
      return;
    }
    if (st && st.tables_gen != null) {   // a page opened mid-session only records it; the start-up read (0->1) is quiet
      if (gen !== null && st.tables_gen !== gen) {
        reread = true;
        why = gen >= 1
          ? "Project Diablo 2 was updated: the tab now reads the character with the game's new tables." : "";
      }
      gen = st.tables_gen;
    }
    if (!reread) return;
    if (!S.name) { reread = false; closed = false; return; }
    if (S.busy || S.queue.length || clicks() || (S.bk && S.bk.busy)) return;   // each clears by itself: a later tick retries
    reread = false;
    // a weapon swap (W) made in the game shows: nothing unsaved, so the re-read opens I/II on the set it saved in use
    if (closed && S.pending.length === 0) { S.swap = 1; S.swapFor = null; }
    closed = false;
    stale(S.pending.length === 0 && why ? { text: why, cls: "done" } : undefined);
    if (S.bk && !S.bk.busy && S.bk.name === S.name) toggleBackups(true, S.bk.stash);
  }
  // How many change lines are tried or clicked but not saved yet (0 when nothing is pending).
  function unsaved() {
    const n = S.pending.length ? (S.plan ? S.plan.lines.length + (S.folded ? 1 : 0) : S.pending.length) : 0;
    return n + (clicks() ? 1 : 0) + S.queue.length;
  }
  // Find in saves: a hit opens its character here (a shared stash's: the selected character or the first of that
  // stash's mode), the unsaved changes kept as a click in the list keeps them; drawn once that character is read
  function jump(hit) {
    const hc = hit.owner === "hc shared", fits = (c) => !!c && c.editable && !!c.hardcore === hc, chars = (st && st.characters) || [];
    let name = hit.owner;
    if (hc || hit.owner === "shared") {
      const c = [chars.find((x) => x.name === st.selected), ...chars].find(fits);
      if (!c) {
        const l = $("#find-list");
        l.replaceChildren(el("div", "hint", `No ${hc ? "hardcore" : "softcore"} character in this Save folder to open the ${hc ? "hardcore " : ""}shared stash with.`));
        l.hidden = false;
        return;
      }
      name = c.name;
    }
    S.jump = { name, hit };
    st.selected = name; renderState();
    select(name);
    if (root().hidden) showTab("character");
    else if (!S.busy && S.view && S.view.name === name) render();
  }
  const pendingSteps = () => S.pending.slice();
  return { show, select, stale, switched, tick, pic, unsaved, jump, pendingSteps };   // pic: the chat's item cards show the same pictures
})();
