"""The chat's "best base for X" (Forge #872, D872.1-D872.4): every base a runeword can be made in, or every tier a
unique or set item can be on, ranked, with the numbers that put each base where it is.

A runeword's bases are the runeword reference's (pd2save.gamedata.runewords, D847.1): a base the game drops that can
have the runeword's sockets at some item level, under the Runes.txt row the game makes in it (`runewords.game_row`).
A unique or set item's bases are its own and the higher tiers the cube's upgrade rows reach (forge.upgrade_targets,
D308.1). Each base gets the numbers of the made item at the best rolls and at the worst:

- damage (weapons): sheet.weapon_damage's rule, ethereal-raised base + base x enhanced damage / 100 + flat damage,
  the max end with item_maxdamage_percent and the min end with item_mindamage_percent (D707.4);
- defense (armour, helms, shields): the forge's saved base defense (its maximum, + 1 for each enhanced-defense
  property, forge.defense_bumps; ethereal x 5/4, items.ethereal_defense; an upgraded item's mapped one,
  forge.upgrade_defense) + base x enhanced defense / 100 + flat defense, as sheet.item_defense;
- strength and dexterity needed: the base's, changed by the requirement-percent stat and lowered by 10 when ethereal
  (items.Item.requirements, D2MOO ITEMS_Get*Requirement);
- the base's speed (WSM, lower is faster), its block, the item level its sockets need, its class, and the best
  automagic affix it can have (forge.automagic_ids, AutoMagic.txt: a paladin shield's resistances).

Ranked by one measure (`by`), the best first; weapons and armour are ranked apart. Per-level stats (damage or defense
per character level) are character stats, not the item's, and are left out of the numbers.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from .. import forge
from ..items import ethereal_defense
from ..sheet import _ratio
from ..tables import CLASS_CODES, CLASSES, Tables
from ..tooltip import GEM_SLOTS, clean, gem_stats, stat_lines
from . import items as I
from . import runewords as RW
from .common import best_matches, norm, num, text

TOP_DEFAULT = 5
TOP_MAX = 15
MEASURES = ("damage", "defense", "requirements", "speed", "block")
ETHEREAL_MODES = ("auto", "never", "always")
MAX_LEVEL = 99
NORMAL = 2   # a runeword is made in a normal or superior base; automagic rows are the same for both

RANK_RULE = {
    "damage": "average damage per hit of the made item at the best rolls (two-handed damage where the base has it), "
              "highest first",
    "defense": "defense of the made item at the best rolls, highest first",
    "requirements": "least strength plus dexterity needed, then the lowest level needed",
    "speed": "fastest base first (lowest weapon speed number; the runeword's own attack speed is the same in every "
             "base)",
    "block": "most block first (the base's block plus the item's increased block)",
}
TIE_RULE = "Equal ones: less strength plus dexterity needed first, then a lower level needed, then the name."
ETHEREAL_RULE = {
    "auto": "ethereal (x 5/4 base damage or defense, 10 less strength and dexterity) is counted only where the item "
            "can be ethereal and repairs itself or is indestructible, so the quarter comes free; elsewhere the base "
            "is counted plain and its `ethereal` says whether it could be",
    "never": "every base counted plain, never ethereal",
    "always": "every base that can be ethereal counted ethereal, also where nothing repairs it (no vendor repairs an "
              "ethereal item, so it wears out)",
}


# ---- the property lists ------------------------------------------------------------------------------------------

def _props(t: Tables, row: dict, cols: list[tuple[str, str, str, str]], source: str, skipped: list[str]) -> list:
    out = []
    for c, p, lo, hi in cols:
        code = row.get(c, "").strip()
        if not code or code.startswith("*"):
            continue
        try:
            out.append(forge.Prop(t, code, row.get(p, ""), row.get(lo), row.get(hi), c, source))
        except forge.ForgeError as e:
            if str(e) not in skipped:
                skipped.append(str(e))
    return out


def _worst(t: Tables, p) -> int:
    return p.lo if forge.better_direction(t, p.code) > 0 else p.hi


def _stats(t: Tables, props: list, code: str, best: bool, extra: list[dict] = ()) -> dict[str, int]:
    """The made item's own stats by name (param 0 only) at the best (or worst) rolls, plus `extra` (socketed runes)."""
    bdef = t.item(code)
    weapon = t.is_type(code, "weap")
    raw: dict = {}
    for p in props:
        p.stats(t, bdef, weapon, None if best else _worst(t, p), MAX_LEVEL, raw, {})
    out: dict[str, int] = {}
    for (sid, par), v in raw.items():
        st = t.stat(sid)
        if st and not par:
            out[st.name] = out.get(st.name, 0) + v
    for x in extra:
        if not x.get("param"):
            out[x["stat"]] = out.get(x["stat"], 0) + x["value"]
    return out


# ---- one base's numbers ------------------------------------------------------------------------------------------

def _damage(t: Tables, code: str, st: dict, eth: bool) -> dict | None:
    """sheet.weapon_damage's arithmetic on the made item's stats: per hand [min, max] and the average of the main one
    (two-handed where the base has it, else one-handed, else thrown)."""
    d = t.item(code)
    if d is None or not t.is_type(code, "weap"):
        return None
    n, den = RW.ETHEREAL if eth else (1, 1)
    ed, ed_min = st.get("item_maxdamage_percent", 0), st.get("item_mindamage_percent", 0)
    out = {}
    for key, lo, hi, flo, fhi in (("two_hand", d.twohandmindam, d.twohandmaxdam, "secondary_mindamage",
                                   "secondary_maxdamage"),
                                  ("one_hand", d.mindam, d.maxdam, "mindamage", "maxdamage"),
                                  ("throw", d.minmisdam, d.maxmisdam, "item_throw_mindamage", "item_throw_maxdamage")):
        if not hi:
            continue
        blo, bhi = lo * n // den, hi * n // den
        out[key] = [blo + _ratio(blo, ed_min, 100) + st.get(flo, 0), bhi + _ratio(bhi, ed, 100) + st.get(fhi, 0)]
    if not out:
        return None
    main = next(iter(out))
    return {"hands": main, "made": out[main], "average": sum(out[main]) / 2, "by_hand": out}


def _defense(t: Tables, code: str, st: dict, bump_props: list, eth: bool, steps: list | None = None,
             own_props: list | None = None) -> int | None:
    """The forge's saved base defense, then sheet.item_defense's total. `bump_props`: the properties that raise the
    base defense as the item is made (a unique's or set item's own; a runeword's are none, forge.plan counts only
    the item's own rows, not the runeword's T1 list). `steps`: the cube upgrade steps of a unique or set item on a
    higher tier (forge.plan: an upgrade applies no property again, its old defense is mapped)."""
    d = t.item(code)
    if d is None or not d.maxac or not t.is_type(code, "armo"):
        return None
    if steps:
        own = steps[0]["from"]
        own_def = t.item(own).maxac + forge.defense_bumps(t, own, own_props or [])
        v = forge.upgrade_defense(t, steps, ethereal_defense(own_def) if eth else own_def, eth)
        v = max(v, 0)
    else:
        v = d.maxac + forge.defense_bumps(t, code, list(bump_props))
    saved = ethereal_defense(v) if eth else v
    return saved + _ratio(saved, st.get("item_armor_percent", 0), 100) + st.get("armorclass", 0)


def _requirements(t: Tables, code: str, st: dict, eth: bool, level: int) -> dict:
    d = t.item(code)
    pct = st.get("item_req_percent", 0)
    out = {"level": max(d.levelreq, level)}
    for key, base in (("str", d.reqstr), ("dex", d.reqdex)):
        v = base + _ratio(base, pct, 100) if base else 0
        if v and eth:
            v -= 10
        out[key] = max(v, 0)
    return out


def _automagic(t: Tables, code: str) -> dict | None:
    """The best automagic affix the base can have (the highest-level legal AutoMagic row, forge.best_automagic) at its
    best roll, and how many it can have; None for a base with none."""
    d = t.item(code)
    if not d or not d.auto_prefix:
        return None
    ids = forge.automagic_ids(t, code, MAX_LEVEL, NORMAL)
    if not ids:
        return None
    aid = forge.best_automagic(t, ids)
    try:
        props = forge.automagic_props(t, t.automagic_row(aid))
    except forge.ForgeError:
        return None
    raw: dict = {}
    for p in props:
        p.stats(t, d, t.is_type(code, "weap"), None, MAX_LEVEL, raw, {})
    lines = stat_lines(t, [{"id": k[0], "stat": t.stat(k[0]).name, "value": v,
                            "param": k[1] if t.stat(k[0]).param_bits else None} for k, v in raw.items()])
    return {"best": clean(t.automagic_name(aid)), "lines": lines, "of": len(ids)}


def _entry(t: Tables, code: str, props: list, rune_codes: list[str], level: int, eth: bool, eth_class: str,
           sockets: int | None, steps: list | None = None, own_props: list | None = None,
           bump_props: list = ()) -> dict:
    d = t.item(code)
    slot = d.gemapplytype
    weapon = t.is_type(code, "weap")
    extra = [s for x in rune_codes for s in gem_stats(t, x, slot, d, weapon)] if 0 <= slot < len(GEM_SLOTS) else []
    best = _stats(t, props, code, True, extra)
    worst = _stats(t, props, code, False, extra)
    raw = I._raw_base(t, code)
    e: dict = {"code": code, "name": clean(t.item_name(code)), "type": I._type_name(t, d.type),
               "tier": I._tier(raw, code) or "", "ethereal": eth_class, "counted_ethereal": eth}
    dmg = _damage(t, code, best, eth)
    if dmg:
        lo = _damage(t, code, worst, eth)
        e["damage"] = dmg["made"]
        e["hands"] = {"two_hand": "two-handed", "one_hand": "one-handed", "throw": "thrown"}[dmg["hands"]]
        if num(raw.get("1or2handed", "")):
            e["hands"] = "one or two hands (two-handed damage shown)"
        e["average"] = dmg["average"]
        e["average_worst_rolls"] = lo["average"]
        e["base_damage"] = [x * (RW.ETHEREAL[0] if eth else 1) // (RW.ETHEREAL[1] if eth else 1)
                            for x in ((d.twohandmindam, d.twohandmaxdam) if d.twohandmaxdam else
                                      (d.mindam, d.maxdam) if d.maxdam else (d.minmisdam, d.maxmisdam))]
        e["enhanced_damage"] = best.get("item_maxdamage_percent", 0)
        e["speed"] = num(raw.get("speed", ""))
    df = _defense(t, code, best, bump_props, eth, steps, own_props)
    if df is not None:
        e["defense"] = df
        e["defense_worst_rolls"] = _defense(t, code, worst, bump_props, eth, steps, own_props)
        if best.get("item_armor_percent"):
            e["enhanced_defense"] = best["item_armor_percent"]
    if num(raw.get("block", "")) and t.is_type(code, "shld"):
        e["block"] = num(raw.get("block", "")) + best.get("toblock", 0)
    e["needs"] = _requirements(t, code, best, eth, level)
    if sockets:
        e["item_level_for_sockets"] = RW.socket_level(t, code, sockets)
    cls = forge.wear_class(t, code)
    if cls:
        e["class"] = CLASSES[CLASS_CODES.index(cls)] if cls in CLASS_CODES else cls
    am = _automagic(t, code)
    if am:
        e["automagic"] = am
    return e


# ---- a unique's or set item's own numbers (the stat search rows, the item compare and item pages, D1486.1) --------

HANDS = {"two_hand": "two-handed", "one_hand": "one-handed", "throw": "thrown"}


def own_numbers(t: Tables, kind: str, idx: int) -> dict | None:
    """A unique's or set item's own damage and defense on its own base as it drops, at its worst rolls and at its best,
    by _damage's and _defense's arithmetic (sheet.weapon_damage, sheet.item_defense): {"d": [[hands, [min, max] worst,
    [min, max] best], ...], "a": [worst, best]}, either left out where the base has none; None for neither.
    Counted ethereal only where the item always is (an "ethereal" property, func 23). A base's one-handed damage
    columns of a two-handed base (a bow's, a crossbow's) are its two-handed damage. Per-level stats are left out
    (character stats, as rank_bases says). An armour's base defense at the worst rolls is the base's minac, at the
    best its maxac, unless a property raises it (forge.defense_bumps: then maxac + n at every roll)."""
    rows, col, cols = (t.uniques, "code", I._U_COLS) if kind == "unique" else (t.sets, "item", I._S_COLS)
    if not 0 <= idx < len(rows):
        return None
    r = rows[idx]
    code = r.get(col, "").strip()
    d = t.item(code)
    if d is None:
        return None
    props = _props(t, r, cols, f"{kind} {idx}", [])
    eth = any(f == 23 for p in props for f, _s, _v in p.funcs)
    best, worst = _stats(t, props, code, True), _stats(t, props, code, False)
    out: dict = {}
    hi, lo = _damage(t, code, best, eth), _damage(t, code, worst, eth)
    if hi and lo:
        raw = I._raw_base(t, code)
        two = num(raw.get("2handed", "")) and not num(raw.get("1or2handed", ""))
        dmg = []
        for key, made in hi["by_hand"].items():
            word = "two-handed" if key == "one_hand" and two else HANDS[key]
            if all(x[0] != word for x in dmg):
                dmg.append([word, lo["by_hand"][key], made])
        out["d"] = dmg
    top = _defense(t, code, best, props, eth)
    if top is not None:
        low = _defense(t, code, worst, props, eth)
        if not forge.defense_bumps(t, code, props) and d.minac < d.maxac:
            saved = ethereal_defense(d.minac) if eth else d.minac
            low = saved + _ratio(saved, worst.get("item_armor_percent", 0), 100) + worst.get("armorclass", 0)
        out["a"] = [low, top]
    return out or None


# ---- ranking -----------------------------------------------------------------------------------------------------

def _key(by: str, e: dict) -> tuple:
    n = e["needs"]
    tie = (n.get("str", 0) + n.get("dex", 0), n.get("level", 0), e["name"], e["code"])
    if by == "damage":
        return (-e.get("average", 0),) + tie
    if by == "defense":
        return (-e.get("defense", 0),) + tie
    if by == "speed":
        return (e.get("speed", 0),) + tie
    if by == "block":
        return (-e.get("block", 0),) + tie
    return tie


def _measure_text(by: str, e: dict) -> str:
    n = e["needs"]
    need = f"needs {n.get('str', 0)} strength, {n.get('dex', 0)} dexterity, level {n.get('level', 0)}"
    if by == "damage":
        lo, hi = e["damage"]
        return f"{e['average']:g} average damage ({lo}-{hi}, {e['hands']}) at the best rolls; {need}"
    if by == "defense":
        return f"{e.get('defense', 0)} defense at the best rolls; {need}"
    if by == "speed":
        return f"weapon speed {e.get('speed', 0)}; {need}"
    if by == "block":
        return f"{e.get('block', 0)}% block; {need}"
    return need


def _why(by: str, e: dict, i: int, ranked: list[dict]) -> str:
    """The reason for a base's place: its number on the measure, and what it beats or loses to."""
    w = _measure_text(by, e)
    if e.get("counted_ethereal"):
        w += "; ethereal"
    f = {"damage": "average", "defense": "defense", "block": "block", "speed": "speed"}.get(by)
    other = (ranked[1] if len(ranked) > 1 else None) if i == 0 else ranked[0]
    if other is not None and other is not e and f:
        diff = e.get(f, 0) - other.get(f, 0)
        if by == "speed":
            w += f"; {other['name']} is {other.get('speed', 0)}"
        elif diff:
            w += f"; {abs(diff):g} {'more' if diff > 0 else 'less'} than {other['name']}"
        else:
            w += f"; ties {other['name']}"
    if other is not None and other is not e and by != "requirements":
        on, en = other["needs"], e["needs"]
        lighter = (on.get("str", 0) + on.get("dex", 0)) - (en.get("str", 0) + en.get("dex", 0))
        if lighter:
            w += f", {abs(lighter)} {'less' if lighter > 0 else 'more'} strength and dexterity needed"
    if e.get("automagic"):
        a = e["automagic"]
        w += (f"; its automagic affix: {', '.join(a['lines'])}" if a["of"] == 1 else
              f"; can have an automagic affix ({a['of']} kinds, best: {', '.join(a['lines'])})")
    if e.get("class"):
        w += f"; {e['class']} only"
    return w


def _default_by(kind: str) -> str:
    return {"weapons": "damage", "armour": "defense"}.get(kind, "requirements")


def _group(entries: list[dict], kind: str, by: str | None, top: int | None) -> dict:
    b = by or _default_by(kind)
    if b in ("damage", "defense") and kind != {"damage": "weapons", "defense": "armour"}[b]:
        b = _default_by(kind)
    elif b == "speed" and kind != "weapons":
        b = "requirements"
    elif b == "block" and not any("block" in e for e in entries):
        b = _default_by(kind)
    ranked = sorted(entries, key=lambda e: _key(b, e))
    shown = []
    for i, e in enumerate(ranked[:top]):
        shown.append({"rank": i + 1, **e, "why": _why(b, e, i, ranked)})
    picks = {}
    measures = [m for m in (_default_by(kind),) if m != "requirements"] + ["requirements"]
    measures += ["speed"] if kind == "weapons" else []
    measures += ["block"] if any("block" in e for e in entries) else []
    for m in measures:
        if m == b:
            continue
        p = sorted(entries, key=lambda e: _key(m, e))[0]
        picks[m] = {"name": p["name"], "code": p["code"], "why": _measure_text(m, p)
                    + ("; ethereal" if p.get("counted_ethereal") else "")}
    out = {"kind": kind, "by": b, "rule": RANK_RULE[b] + ". " + TIE_RULE, "bases": len(entries), "ranked": shown}
    f = "enhanced_damage" if kind == "weapons" else "enhanced_defense"
    pct = max((e.get(f, 0) for e in entries), default=0)
    if kind in ("weapons", "armour"):
        out["scales_with_base"] = (
            f"the item raises the base's {'damage' if kind == 'weapons' else 'defense'} by up to {pct}%, so a bigger "
            "base counts that much more" if pct else
            f"the item adds no enhanced {'damage' if kind == 'weapons' else 'defense'}: the base's own number counts "
            "once, and its requirements may matter more")
    if picks:
        out["best_by_other_measures"] = picks
    return out


def _class_code(char_class: str | None) -> str | None:
    if not char_class:
        return None
    q = norm(char_class)
    for name, code in zip(CLASSES, CLASS_CODES):
        if q in (norm(name), code) or (len(q) >= 3 and norm(name).startswith(q)):
            return code
    raise ValueError(f"unknown class {char_class[:20]!r} ({', '.join(c.lower() for c in CLASSES)})")


# ---- what the player names ---------------------------------------------------------------------------------------

def _candidates(t: Tables) -> list[tuple[str, object, tuple]]:
    """Runewords (one per name, enabled rows only) first, then uniques and set items, as the lookup names them."""
    out: list[tuple[str, object, tuple]] = []
    seen: dict[str, list[int]] = {}
    for i, r in enumerate(t.runes):
        if RW.enabled(r):
            seen.setdefault(I._rw_name(t, r), []).append(i)
    for name, rows in seen.items():
        out.append(("runeword", rows, (name, t.runes[rows[0]].get("Rune Name", ""))))
    for i, r in enumerate(t.uniques):
        if r.get("code", "").strip() and num(r.get("enabled", "")) == 1:
            out.append(("unique", i, (text(t, r.get("index", "")), r.get("index", ""))))
    for i, r in enumerate(t.sets):
        if r.get("item", "").strip():
            out.append(("set", i, (text(t, r.get("index", "")), r.get("index", ""))))
    return out


def _resolve(t: Tables, query: str) -> tuple[tuple, list[str]]:
    key = ("_baserank_candidates",)
    if key not in t._extra:
        t._extra[key] = _candidates(t)
    found, _total = best_matches(query, t._extra[key], lambda c: c[2], 4)
    if not found:
        raise ValueError(f"no runeword, unique or set item matches {query[:40]!r}")
    return found[0], [f"{c[2][0]} ({c[0]})" for c in found[1:]]


def _ethereal_choice(mode: str, eth_ok: bool, repairs: bool) -> tuple[bool, str]:
    cls = ("yes" if repairs else "wears") if eth_ok else "no"
    if mode == "never" or not eth_ok:
        return False, cls
    return (repairs or mode == "always"), cls


def _runeword(t: Tables, name: str, rows: list[int], mode: str, cls: str | None, max_str: int | None,
              skipped: list[str]) -> tuple[dict, list[dict], list[dict], list[str]]:
    cands = RW.candidate_bases(t)
    weapons, armour, versions, dropped = [], [], [], []
    by_runes = RW.by_runes(t)
    for idx in rows:
        r = t.runes[idx]
        runes = forge.runes_of(r)
        n = len(runes)
        rw = I._runeword(t, idx)
        props = _props(t, r, [(f"T1Code{i}", f"T1Param{i}", f"T1Min{i}", f"T1Max{i}") for i in range(1, 8)],
                       f"runeword {name}", skipped)
        fits = [c for c in cands if forge.runeword_bases_ok(t, r, c) and RW.socket_level(t, c, n) is not None
                and RW.game_row(t, runes, c, by_runes) == idx]
        repairs = RW._self_repairs(t, r, runes, {t.item(c).gemapplytype for c in fits})
        versions.append({"row": idx, "types": rw["allowed"], "excluded": rw.get("excluded", []),
                         "runes": rw["runes"], "sockets": n, "req_level": rw["req_level"], "bases": len(fits)})
        for c in fits:
            item_cls = forge.wear_class(t, c)
            if cls and item_cls and item_cls != cls:
                dropped.append(c)
                continue
            eth, ecls = _ethereal_choice(mode, forge.can_be_ethereal(t, c), repairs.get(t.item(c).gemapplytype, False))
            e = _entry(t, c, props, runes, rw["req_level"], eth, ecls, n)
            if max_str is not None and e["needs"].get("str", 0) > max_str:
                dropped.append(c)
                continue
            if len(rows) > 1:
                e["version"] = ", ".join(rw["allowed"])
            (weapons if t.is_type(c, "weap") else armour).append(e)
    return {"kind": "runeword", "name": name, "versions": versions}, weapons, armour, dropped


def _tiered(t: Tables, kind: str, idx: int, cls: str | None, max_str: int | None,
            skipped: list[str]) -> tuple[dict, list[dict], list[dict], list[str]]:
    rows, col, cols, q = ((t.uniques, "code", I._U_COLS, 7) if kind == "unique" else (t.sets, "item", I._S_COLS, 5))
    r = rows[idx]
    code = r.get(col, "").strip()
    name = text(t, r.get("index", ""))
    props = _props(t, r, cols, f"{kind} {name}", skipped)
    level = max(num(r.get("lvl req", "")), 0)
    it = {"code": code, "quality": q, "unique_id": idx if q == 7 else -1, "set_id": idx if q == 5 else -1,
          "sockets": 0, "ethereal": False, "runeword": False}
    eth = any(f == 23 for p in props for f, _s, _v in p.funcs)   # an "ethereal" property (func 23): always ethereal
    it["ethereal"] = eth
    tiers = [(code, [])] + [(e["base"], e["steps"]) for e in forge.upgrade_targets(t, it)]
    weapons, armour, dropped = [], [], []
    for c, steps in tiers:
        up = [p for s in steps for p in s["props"]]
        e = _entry(t, c, props + up, [], level, eth, "always" if eth else "", None, steps or None, props, props)
        if steps:
            e["upgrade"] = [{"from": clean(t.item_name(s["from"])), "to": clean(t.item_name(s["to"])),
                             "recipe": s["label"], "ingredients": [f"{x['qty']} x {x['name']}" if x["qty"] > 1
                                                                   else x["name"] for x in s["ingredients"]]}
                            for s in steps]
        else:
            e["upgrade"] = "its own base, as it drops"
        if max_str is not None and e["needs"].get("str", 0) > max_str:
            dropped.append(c)
            continue
        (weapons if t.is_type(c, "weap") else armour).append(e)
    head = {"kind": kind, "name": name, "base": clean(t.item_name(code)), "code": code,
            "note": (f"A {kind} item's base is fixed: it drops on {clean(t.item_name(code))} only. The bases ranked "
                     "are that one and the higher tiers the cube's upgrade recipes take it to (the item keeps its "
                     "stats; an armour's defense keeps its place in the new base's range, its enhanced defense is not "
                     "applied again).")}
    return head, weapons, armour, dropped


def rank_bases(t: Tables, item: str, by: str | None = None, ethereal: str = "auto", char_class: str | None = None,
               max_str: int | None = None, top: int | None = TOP_DEFAULT) -> dict:
    """Every base for a runeword (or every tier of a unique or set item), ranked by `by` with the reason for each
    base's place. See the module doc. `top` cuts each group's ranking to its first 1..TOP_MAX bases; None keeps
    every base (for code that filters the ranking afterwards; the base_rank op still takes 1..TOP_MAX only)."""
    q = str(item or "").strip()
    if not norm(q):
        raise ValueError("give a runeword, unique or set item name")
    if len(q) > 80:
        raise ValueError("item name too long (80 characters at most)")
    if by is not None and by not in MEASURES:
        raise ValueError(f"by must be one of {', '.join(MEASURES)}")
    if ethereal not in ETHEREAL_MODES:
        raise ValueError(f"ethereal must be one of {', '.join(ETHEREAL_MODES)}")
    if top is not None and (not isinstance(top, int) or isinstance(top, bool) or not 1 <= top <= TOP_MAX):
        raise ValueError(f"top must be a whole number from 1 to {TOP_MAX}")
    if max_str is not None and (not isinstance(max_str, int) or isinstance(max_str, bool) or max_str < 0):
        raise ValueError("max_str must be a whole number, 0 or more")
    cls = _class_code(char_class)
    (kind, ref, names), others = _resolve(t, q)
    skipped: list[str] = []
    if kind == "runeword":
        head, weapons, armour, dropped = _runeword(t, names[0], ref, ethereal, cls, max_str, skipped)
    else:
        head, weapons, armour, dropped = _tiered(t, kind, ref, cls, max_str, skipped)
    rest = [e for e in armour if not t.is_type(e["code"], "armo")]   # quivers (D298.1)
    armour = [e for e in armour if t.is_type(e["code"], "armo")]
    groups = [_group(g, k, by, top) for k, g in (("weapons", weapons), ("armour", armour), ("other", rest)) if g]
    out = {"item": head, "ethereal_rule": ETHEREAL_RULE[ethereal], "groups": groups,
           "left_out_of_numbers": ["per-level stats (damage or defense per character level: character stats)",
                                   "the automagic affix (random; shown per base, not counted)",
                                   "a superior base's bonus (random)"]}
    if kind == "runeword":
        out["what_bases"] = ("every base the game drops that can have the runeword's sockets at some item level, "
                             "under the runeword row the game makes in it")
    if cls:
        out["class"] = CLASSES[CLASS_CODES.index(cls)]
    if max_str is not None:
        out["max_str"] = max_str
    if dropped:
        out["filtered_out"] = len(dropped)
    if not groups:
        out["none"] = "no base is left after the filters" if dropped else "no base the game drops takes it"
    if skipped:
        out["not_counted"] = skipped[:4]
    if others:
        out["also_close"] = others
    return out
