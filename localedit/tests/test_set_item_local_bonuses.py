"""Active partial-set bonus lists on worn armour and weapons count on the item itself:
armour enhanced/flat defense (item_defense, sheet defense, merc defense), weapon enhanced/flat
damage (weapon_damage, BH advanced base_damage without double-counting, damage.compute local
ED% vs non-weapon off-hand shield ED%, throw_hit), weapon IAS (weapon_own_ias), and dual-wield
exclusion of the off-hand set weapon's active damagerelated bonuses (including per-level damage
and two set weapons sharing one name in _lists_off)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from pd2save import d2s, forge
from pd2save import damage as damagemod
from pd2save import sheet as sheetmod
from pd2save.items import FLAG_IDENTIFIED, MODE_EQUIPPED, MODE_SOCKET, Item, build_item
from pd2save.tables import ItemDef, StatDef, Tables

try:
    from localedit.tests.support import EEEEE, TABLES
except unittest.SkipTest as e:
    EEEEE, TABLES, NO_DATA = None, None, str(e)
else:
    NO_DATA = ""


def _stat(sid: int, name: str, val_shift: int = 0) -> StatDef:
    return StatDef(sid, name, 10, val_shift, 10, 0, 0, 0, 0)


def _base(
    code: str,
    itype: str,
    kind: str = "armor",
    mindam: int = 0,
    maxdam: int = 0,
    twohandmindam: int = 0,
    twohandmaxdam: int = 0,
    minmisdam: int = 0,
    maxmisdam: int = 0,
    twohanded: bool = False,
) -> ItemDef:
    return ItemDef(
        code=code,
        name=code,
        kind=kind,
        type=itype,
        type2="",
        width=2,
        height=2,
        stackable=False,
        maxstack=0,
        compactsave=False,
        minac=10,
        maxac=10,
        durability=20,
        nodurability=False,
        gemsockets=6,
        namestr=code,
        levelreq=0,
        twohanded=twohanded,
        mindam=mindam,
        maxdam=maxdam,
        twohandmindam=twohandmindam,
        twohandmaxdam=twohandmaxdam,
        minmisdam=minmisdam,
        maxmisdam=maxmisdam,
    )


def _st(stat: str, value: int, param: int = 0) -> dict:
    d = {"stat": stat, "value": value}
    if param:
        d["param"] = param
    return d


def _mini_tables() -> Tables:
    """Minimal pure-Python Tables covering armour/weapon/shield/throwing bases, damagerelated
    stats, per-level maxdamage op, and test sets for add func 0, 1, and 2."""
    t = Tables()
    stat_defs = [
        (0, "strength", 0),
        (1, "energy", 0),
        (2, "dexterity", 0),
        (3, "vitality", 0),
        (7, "maxhp", 8),
        (9, "maxmana", 8),
        (11, "maxstamina", 8),
        (12, "level", 0),
        (16, "item_armor_percent", 0),
        (17, "item_maxdamage_percent", 0),
        (18, "item_mindamage_percent", 0),
        (19, "tohit", 0),
        (20, "toblock", 0),
        (21, "mindamage", 0),
        (22, "maxdamage", 0),
        (23, "secondary_mindamage", 0),
        (24, "secondary_maxdamage", 0),
        (25, "damagepercent", 0),
        (31, "armorclass", 0),
        (39, "fireresist", 0),
        (41, "lightresist", 0),
        (43, "coldresist", 0),
        (45, "poisonresist", 0),
        (48, "firemindam", 0),
        (49, "firemaxdam", 0),
        (93, "item_fasterattackrate", 0),
        (119, "item_tohit_percent", 0),
        (141, "item_deadlystrike", 0),
        (159, "item_throw_mindamage", 0),
        (160, "item_throw_maxdamage", 0),
        (218, "item_maxdamage_perlevel", 0),
    ]
    for sid, name, shift in stat_defs:
        sd = _stat(sid, name, shift)
        t.stats_by_id[sid] = sd
        t.stats_by_name[name] = sd

    damagerelated = {
        "item_maxdamage_percent",
        "item_mindamage_percent",
        "tohit",
        "mindamage",
        "maxdamage",
        "secondary_mindamage",
        "secondary_maxdamage",
        "damagepercent",
        "firemindam",
        "firemaxdam",
        "item_fasterattackrate",
        "item_tohit_percent",
        "item_deadlystrike",
        "item_throw_mindamage",
        "item_throw_maxdamage",
        "item_maxdamage_perlevel",
    }
    isc = []
    for _sid, name, _shift in stat_defs:
        row = {"Stat": name, "damagerelated": "1" if name in damagerelated else ""}
        if name == "item_maxdamage_perlevel":
            row.update(
                {
                    "op": "4",
                    "op param": "3",
                    "op base": "level",
                    "op stat1": "maxdamage",
                    "op stat2": "secondary_maxdamage",
                }
            )
        isc.append(row)
    t._extra[("ItemStatCost.txt", False)] = isc

    t.charstats = [
        {
            "class": cls,
            "ToHitFactor": "0",
            "BlockFactor": "20",
            "LifePerVitality": "2",
            "ManaPerMagic": "2",
            "StaminaPerVitality": "1",
        }
        for cls in (
            "Amazon",
            "Sorceress",
            "Necromancer",
            "Paladin",
            "Barbarian",
            "Druid",
            "Assassin",
        )
    ]
    t.type_equiv = {
        "tors": ("armo",),
        "belt": ("armo",),
        "helm": ("armo",),
        "glov": ("armo",),
        "shie": ("shld", "armo"),
        "swor": ("mele", "weap"),
        "axe": ("mele", "weap"),
        "jave": ("thro", "mele", "weap"),
        "jewl": ("misc",),
        "char": ("misc",),
    }
    t.type_row = {
        "jave": {"Code": "jave", "ItemType": "Javelin", "Throwable": "1"},
        "thro": {"Code": "thro", "ItemType": "Thrown", "Throwable": "1"},
        "swor": {"Code": "swor", "ItemType": "Sword", "Throwable": ""},
        "axe": {"Code": "axe", "ItemType": "Axe", "Throwable": ""},
        "shie": {"Code": "shie", "ItemType": "Shield", "Throwable": ""},
        "tors": {"Code": "tors", "ItemType": "Armor", "Throwable": ""},
        "belt": {"Code": "belt", "ItemType": "Belt", "Throwable": ""},
        "helm": {"Code": "helm", "ItemType": "Helm", "Throwable": ""},
        "glov": {"Code": "glov", "ItemType": "Gloves", "Throwable": ""},
    }
    t.items = {
        "arm": _base("arm", "tors", "armor"),
        "blt": _base("blt", "belt", "armor"),
        "hlm": _base("hlm", "helm", "armor"),
        "glv": _base("glv", "glov", "armor"),
        "shd": _base("shd", "shie", "armor"),
        "sw1": _base(
            "sw1",
            "swor",
            "weapon",
            mindam=20,
            maxdam=40,
            twohandmindam=30,
            twohandmaxdam=60,
        ),
        "ax1": _base("ax1", "axe", "weapon", mindam=10, maxdam=20),
        "jv1": _base(
            "jv1",
            "jave",
            "weapon",
            mindam=10,
            maxdam=20,
            minmisdam=10,
            maxmisdam=30,
        ),
        "jew": _base("jew", "jewl", "misc"),
        "chm": _base("chm", "char", "misc"),
    }
    t._extra[("Armor.txt", False)] = [
        {"code": "arm", "block": "0", "speed": "0"},
        {"code": "blt", "block": "0", "speed": "0"},
        {"code": "hlm", "block": "0", "speed": "0"},
        {"code": "glv", "block": "0", "speed": "0"},
        {"code": "shd", "block": "40", "speed": "0"},
    ]
    t._extra[("Weapons.txt", False)] = [
        {
            "code": "sw1",
            "StrBonus": "0",
            "DexBonus": "0",
            "1or2handed": "1",
            "speed": "0",
            "wclass": "1hs",
        },
        {
            "code": "ax1",
            "StrBonus": "0",
            "DexBonus": "0",
            "1or2handed": "",
            "speed": "0",
            "wclass": "1hs",
        },
        {
            "code": "jv1",
            "StrBonus": "0",
            "DexBonus": "0",
            "1or2handed": "",
            "speed": "0",
            "wclass": "1ht",
        },
    ]
    t._extra[("DifficultyLevels.txt", False)] = [
        {"Name": "Normal", "ResistPenalty": "0"},
        {"Name": "Nightmare", "ResistPenalty": "-40"},
        {"Name": "Hell", "ResistPenalty": "-100"},
    ]
    t._extra[("States.txt", False)] = []
    t._extra[("SkillDesc.txt", False)] = []
    t._extra[("Missiles.txt", False)] = []
    t._extra[("Hireling.txt", False)] = []
    t.properties = {
        "ac": {"code": "ac", "func1": "1", "stat1": "armorclass"},
        "dmg-min": {"code": "dmg-min", "func1": "1", "stat1": "mindamage"},
        "dmg-max": {"code": "dmg-max", "func1": "1", "stat1": "maxdamage"},
    }
    t.skills = {
        0: {"skill": "Attack", "anim": "A1", "range": "h2h", "SrcDam": "128"},
        2: {
            "skill": "Throw",
            "anim": "TH",
            "range": "rng",
            "itypea1": "thro",
            "SrcDam": "128",
        },
    }
    t.sets = [
        # Set A (add func 2): 3 pieces — armour, belt, weapon
        {"index": "IK Cage", "set": "IK Set", "item": "arm", "add func": "2"},
        {"index": "IK Detail", "set": "IK Set", "item": "blt", "add func": "2"},
        {"index": "IK Axe", "set": "IK Set", "item": "ax1", "add func": "2"},
        # Set B (add func 1): 3 pieces — specific partner bonuses
        {"index": "F1 Helm", "set": "Func1 Set", "item": "hlm", "add func": "1"},
        {"index": "F1 Weapon", "set": "Func1 Set", "item": "sw1", "add func": "1"},
        {"index": "F1 Belt", "set": "Func1 Set", "item": "blt", "add func": "1"},
        # Set C (add func 0): always on
        {"index": "F0 Weapon", "set": "Func0 Set", "item": "ax1", "add func": "0"},
        # Set D (add func 2): Orphan's Call-style shield + 2 pieces
        {"index": "Orphan Shield", "set": "Orphan Set", "item": "shd", "add func": "2"},
        {"index": "Orphan Helm", "set": "Orphan Set", "item": "hlm", "add func": "2"},
        {"index": "Orphan Gloves", "set": "Orphan Set", "item": "glv", "add func": "2"},
        # Set E (add func 2): dual-wield swords (BK-style)
        {"index": "BK Charge", "set": "BK Set", "item": "sw1", "add func": "2"},
        {"index": "BK Guardian", "set": "BK Set", "item": "sw1", "add func": "2"},
        # Set F (add func 2): throwing weapon set
        {"index": "Throw Jav", "set": "Throw Set", "item": "jv1", "add func": "2"},
        {"index": "Throw Helm", "set": "Throw Set", "item": "hlm", "add func": "2"},
    ]
    t._extra[("Sets.txt", False)] = [
        {
            "index": "IK Set",
            "PCode2a": "ac",
            "PMin2a": "50",
            "PMax2a": "50",
            "PCode2b": "dmg-max",
            "PMin2b": "7",
            "PMax2b": "7",
        },
        {"index": "Func1 Set"},
        {"index": "Func0 Set"},
        {"index": "Orphan Set"},
        {"index": "BK Set"},
        {"index": "Throw Set"},
    ]
    return t


def _item(
    code: str,
    loc: int,
    stats: list[dict] | None = None,
    *,
    quality: int = 2,
    set_id: int = -1,
    defense: int | None = None,
    set_bonus_stats: list[list[dict]] | None = None,
    set_bonus_slots: list[int] | None = None,
    children: list[Item] | None = None,
) -> Item:
    own = list(stats or [])
    bonus_lists = [list(lst) for lst in (set_bonus_stats or [])]
    all_stats = own + [s for lst in bonus_lists for s in lst]
    it = Item(
        raw=bytearray(32),
        code=code,
        flags=1 << FLAG_IDENTIFIED,
        quality=quality,
        set_id=set_id,
        defense=defense,
        stats=all_stats,
        set_bonus_stats=bonus_lists,
        set_bonus_slots=list(set_bonus_slots or []),
        children=list(children or []),
    )
    it.set_position(MODE_EQUIPPED, loc, 0, 0, 0)
    return it


def _socket_jewel(stats: list[dict]) -> Item:
    ch = Item(
        raw=bytearray(16),
        code="jew",
        flags=1 << FLAG_IDENTIFIED,
        quality=4,
        stats=list(stats),
    )
    ch.set_position(MODE_SOCKET, 0, 0, 0, 0)
    return ch


def _fake_char(class_id: int, level: int, items: list[Item], dex: int = 20):
    return SimpleNamespace(
        name="Tester",
        class_id=class_id,
        level=level,
        attrs=[(0, 100), (2, dex), (3, 50), (1, 20), (7, 100 << 8), (12, level)],
        skills=[],
        items=SimpleNamespace(items=items),
        quests=None,
        quests_view=lambda: {},
        raw=bytearray(256),
        active_arms=0,
        get_stat=lambda _name: 0,
    )


class TestSetItemLocalBonuses(unittest.TestCase):
    def setUp(self) -> None:
        self.t = _mini_tables()

    def test_item_set_lists_add_funcs_and_guards(self):
        # add func 2: range(n - 1) for n distinct set members worn
        cage = _item(
            "arm",
            3,
            quality=5,
            set_id=0,
            set_bonus_stats=[[_st("item_armor_percent", 50)], [_st("armorclass", 100)]],
            set_bonus_slots=[0, 1],
        )
        detail = _item("blt", 8, quality=5, set_id=1)
        axe = _item("ax1", 4, quality=5, set_id=2)
        w_cage = sheetmod.Worn(cage, "torso", "IK Cage")
        w_detail = sheetmod.Worn(detail, "waist", "IK Detail")
        w_axe = sheetmod.Worn(axe, "right hand", "IK Axe")

        self.assertEqual(sheetmod.item_set_lists(self.t, None, [w_cage]), [])
        self.assertEqual(sheetmod.item_set_lists(self.t, w_cage, ()), [])
        self.assertEqual(sheetmod.item_set_lists(self.t, w_cage, [w_cage]), [])

        # duplicate copy of the same set_id does not increment n
        dup = sheetmod.Worn(_item("arm", 3, quality=5, set_id=0), "torso", "IK Cage")
        self.assertEqual(sheetmod.item_set_lists(self.t, w_cage, [w_cage, dup]), [])

        self.assertEqual(
            sheetmod.item_set_lists(self.t, w_cage, [w_cage, w_detail]),
            [[_st("item_armor_percent", 50)]],
        )
        self.assertEqual(
            sheetmod.item_set_lists(self.t, w_cage, [w_cage, w_detail, w_axe]),
            [[_st("item_armor_percent", 50)], [_st("armorclass", 100)]],
        )

        # inactive or charm or non-set returns []
        inactive = sheetmod.Worn(cage, "torso", "IK Cage", active=False)
        self.assertEqual(
            sheetmod.item_set_lists(self.t, inactive, [inactive, w_detail]), []
        )
        charm = sheetmod.Worn(cage, "charm", "IK Cage")
        self.assertEqual(sheetmod.item_set_lists(self.t, charm, [charm, w_detail]), [])
        plain = sheetmod.Worn(_item("arm", 3, quality=2), "torso", "Plain")
        self.assertEqual(sheetmod.item_set_lists(self.t, plain, [plain, w_detail]), [])

        # add func 1: slot index by each other worn member's position
        f1_w = _item(
            "sw1",
            4,
            quality=5,
            set_id=4,  # pos 1 in Func1 Set (0=hlm, 1=sw1, 2=blt)
            set_bonus_stats=[[_st("mindamage", 5)], [_st("maxdamage", 15)]],
            set_bonus_slots=[0, 1],
        )
        f1_h = _item("hlm", 1, quality=5, set_id=3)  # pos 0 -> slot 0
        f1_b = _item("blt", 8, quality=5, set_id=5)  # pos 2 -> slot 1
        ww, wh, wb = (
            sheetmod.Worn(f1_w, "right hand", "F1 Weapon"),
            sheetmod.Worn(f1_h, "head", "F1 Helm"),
            sheetmod.Worn(f1_b, "waist", "F1 Belt"),
        )
        self.assertEqual(sheetmod.item_set_lists(self.t, ww, [ww]), [])
        self.assertEqual(
            sheetmod.item_set_lists(self.t, ww, [ww, wh]), [[_st("mindamage", 5)]]
        )
        self.assertEqual(
            sheetmod.item_set_lists(self.t, ww, [ww, wb]), [[_st("maxdamage", 15)]]
        )
        self.assertEqual(
            sheetmod.item_set_lists(self.t, ww, [ww, wh, wb]),
            [[_st("mindamage", 5)], [_st("maxdamage", 15)]],
        )

        # add func 0: always on when worn is non-empty
        f0 = _item(
            "ax1",
            4,
            quality=5,
            set_id=6,
            set_bonus_stats=[[_st("maxdamage", 9)]],
            set_bonus_slots=[0],
        )
        wf0 = sheetmod.Worn(f0, "right hand", "F0 Weapon")
        self.assertEqual(sheetmod.item_set_lists(self.t, wf0, ()), [])
        self.assertEqual(
            sheetmod.item_set_lists(self.t, wf0, [wf0]), [[_st("maxdamage", 9)]]
        )

    def test_armour_set_bonus_defense_sheet_and_merc(self):
        # IK Cage: base 600, own +400 flat AC, 2-piece +50% ED (+300) and +100 flat AC
        # IK Detail: base 80, own +36 flat AC, 2-piece +105 flat AC
        # IK Set (Sets.txt 2-piece): +50 flat AC
        cage = _item(
            "arm",
            3,
            [_st("armorclass", 400)],
            quality=5,
            set_id=0,
            defense=600,
            set_bonus_stats=[[_st("item_armor_percent", 50), _st("armorclass", 100)]],
            set_bonus_slots=[0],
        )
        detail = _item(
            "blt",
            8,
            [_st("armorclass", 36)],
            quality=5,
            set_id=1,
            defense=80,
            set_bonus_stats=[[_st("armorclass", 105)]],
            set_bonus_slots=[0],
        )
        w_cage = sheetmod.Worn(cage, "torso", "IK Cage")
        w_detail = sheetmod.Worn(detail, "waist", "IK Detail")
        worn = [w_cage, w_detail]

        # 2-arg item_defense stays compatible (own + sockets only)
        d2 = sheetmod.item_defense(self.t, w_cage)
        self.assertEqual(d2["total"], 1000)
        self.assertEqual(d2["enhanced"], 0)

        # 3-arg item_defense counts active partial-set ED% and flat AC
        d_cage = sheetmod.item_defense(self.t, w_cage, worn)
        self.assertEqual(
            d_cage,
            {
                "base": 600,
                "enhanced": 50,
                "from_enhanced": 300,
                "flat": 500,
                "total": 1400,
            },
        )
        d_detail = sheetmod.item_defense(self.t, w_detail, worn)
        self.assertEqual(
            d_detail,
            {
                "base": 80,
                "enhanced": 0,
                "from_enhanced": 0,
                "flat": 141,
                "total": 221,
            },
        )

        # sheet.compute: equip = 1400 + 221 + 50 (Sets.txt) = 1671, dex 20 // 4 = 5 -> value = 1676
        ch = _fake_char(4, 80, [cage, detail], dex=20)
        sh = sheetmod.compute(ch, self.t)
        df = sh["defense"]
        self.assertEqual(df["equip"], 1671)
        self.assertEqual(df["value"], 1676)
        self.assertEqual(sum(s["value"] for s in df["sources"]), df["value"])
        other_src = [s for s in df["sources"] if s["kind"] == "other"]
        self.assertEqual(len(other_src), 1)
        self.assertEqual(
            other_src[0]["value"], 50
        )  # only Sets.txt bonus, not double-counted set-item flat AC

        # sheet.compute_merc: same defense accounting on a mercenary
        merc_info = {
            "act": 2,
            "class": 338,
            "rows": [
                {
                    "Level": "1",
                    "HP": "100",
                    "HP/Lvl": "10",
                    "Str": "50",
                    "Str/Lvl": "8",
                    "Dex": "40",
                    "Dex/Lvl": "0",
                    "Defense": "100",
                    "Def/Lvl": "0",
                    "AR": "100",
                    "AR/Lvl": "0",
                    "Resist": "0",
                    "Resist/Lvl": "0",
                    "Dmg-Min": "5",
                    "Dmg-Max": "10",
                    "Dmg/Lvl": "0",
                }
            ],
        }
        ms = sheetmod.compute_merc(self.t, merc_info, 1, [cage, detail])
        mdf = ms["defense"]
        # merc base AC 100 + equip (1400 + 221 + 50) = 1771; dex 40 // 4 = 10 -> 1781
        self.assertEqual(mdf["equip"], 1771)
        self.assertEqual(mdf["value"], 1781)
        self.assertEqual(sum(s["value"] for s in mdf["sources"]), mdf["value"])
        m_other = [s for s in mdf["sources"] if s["kind"] == "other"]
        self.assertEqual([s["value"] for s in m_other], [50])

    def test_weapon_set_bonus_damage_local_and_base_damage(self):
        # IK Axe: base 10-20, own +2 min, socketed jewel +3 min/+4 max,
        # active 2-piece set bonus: +50% ED (min & max) and +5 min/+8 max
        # IK Detail worn to activate 2-piece; IK Set (Sets.txt) gives +7 maxdamage
        jewel = _socket_jewel([_st("mindamage", 3), _st("maxdamage", 4)])
        axe = _item(
            "ax1",
            4,
            [_st("mindamage", 2)],
            quality=5,
            set_id=2,
            set_bonus_stats=[
                [
                    _st("item_mindamage_percent", 50),
                    _st("item_maxdamage_percent", 50),
                    _st("mindamage", 5),
                    _st("maxdamage", 8),
                ]
            ],
            set_bonus_slots=[0],
            children=[jewel],
        )
        detail = _item("blt", 8, [_st("mindamage", 1)], quality=5, set_id=1)
        w_axe = sheetmod.Worn(axe, "right hand", "IK Axe")
        w_detail = sheetmod.Worn(detail, "waist", "IK Detail")
        worn = [w_axe, w_detail]

        # 2-arg weapon_damage ignores set bonus: base 10-20 + own/socket (5, 4) = [15, 24]
        self.assertEqual(sheetmod.weapon_damage(self.t, w_axe)["one_handed"], [15, 24])
        # 3-arg weapon_damage includes +50% ED -> base 15-30 + flat (2+3+5=10, 4+8=12) = [25, 42]
        wd = sheetmod.weapon_damage(self.t, w_axe, worn)
        self.assertEqual(wd["enhanced_damage"], 50)
        self.assertEqual(wd["one_handed"], [25, 42])

        ch = _fake_char(4, 80, [axe, detail], dex=20)
        sh = sheetmod.compute(ch, self.t)
        self.assertEqual(sh["weapon"]["damage"], [25, 42])
        self.assertEqual(sh["weapon"]["enhanced_damage"], 50)

        # advanced["base_damage"]: weapon [25, 42] + detail (+1 min) + Sets.txt (+7 max) = [26, 49]
        # (own +2, socket +3/+4, set bonus +5/+8 are NOT double-counted!)
        bd = sh["advanced"]["base_damage"]
        self.assertEqual(bd["one_handed"], [26, 49])

        # damage.compute: +50% ED scaled weapon base (15-30) and did NOT leak into off-weapon ED%
        att = sh["damage_per_hit"]["attack"]
        self.assertEqual(att["percent"]["value"], 0)
        self.assertEqual(att["physical"], [26, 49])

    def test_throw_hit_uses_active_weapon_set_bonuses(self):
        # Throw Jav: throw base 10-30, active 2-piece +100% ED and +6/+10 throw damage
        jav = _item(
            "jv1",
            4,
            quality=5,
            set_id=12,
            set_bonus_stats=[
                [
                    _st("item_mindamage_percent", 100),
                    _st("item_maxdamage_percent", 100),
                    _st("item_throw_mindamage", 6),
                    _st("item_throw_maxdamage", 10),
                ]
            ],
            set_bonus_slots=[0],
        )
        hlm = _item("hlm", 1, quality=5, set_id=13)
        ch = _fake_char(4, 50, [jav, hlm])
        sh = sheetmod.compute(ch, self.t)
        # base 10-30 x 2 = 20-60, +6/+10 = 26-70, 0% off-weapon ED
        thr = next(
            s for s in sh["damage_per_hit"]["skills"] if s.get("skill") == "Throw"
        )
        self.assertEqual(thr["percent"]["value"], 0)
        self.assertEqual(thr["physical"], [26, 70])

    def test_non_weapon_offhand_set_shield_ed_stays_off_weapon(self):
        # Plain sword base 20-40 + Orphan Shield (+150% dmg% at 3 items) + Helm + Gloves
        sword = _item("sw1", 4, quality=2)
        shield = _item(
            "shd",
            5,
            quality=5,
            set_id=7,
            set_bonus_stats=[
                [],
                [
                    _st("item_mindamage_percent", 150),
                    _st("item_maxdamage_percent", 150),
                ],
            ],
            set_bonus_slots=[0, 1],
        )
        helm = _item("hlm", 1, quality=5, set_id=8)
        gloves = _item("glv", 10, quality=5, set_id=9)
        ch = _fake_char(4, 80, [sword, shield, helm, gloves])
        sh = sheetmod.compute(ch, self.t)
        # Weapon itself has 0% ED (base 20-40); shield +150% stays off-weapon ED% -> 50-100
        self.assertEqual(sh["weapon"]["enhanced_damage"], 0)
        self.assertEqual(sh["weapon"]["damage"], [20, 40])
        att = sh["damage_per_hit"]["attack"]
        self.assertEqual(att["percent"]["value"], 150)
        self.assertTrue(
            any(
                "items other than the weapon" in s["from"] and s["value"] == 150
                for s in att["percent"]["sources"]
            )
        )
        self.assertEqual(att["physical"], [50, 100])

    def test_weapon_set_bonus_ias_and_assemble_speed_args(self):
        charge = _item(
            "sw1",
            4,
            [_st("item_fasterattackrate", 20)],
            quality=5,
            set_id=10,
            set_bonus_stats=[[_st("item_fasterattackrate", 30)]],
            set_bonus_slots=[0],
        )
        guardian = _item(
            "sw1",
            5,
            [_st("item_fasterattackrate", 10)],
            quality=5,
            set_id=11,
            set_bonus_stats=[[_st("item_fasterattackrate", 15)]],
            set_bonus_slots=[0],
        )
        w1 = sheetmod.Worn(charge, "right hand", "BK Charge")
        w2 = sheetmod.Worn(guardian, "left hand", "BK Guardian")
        worn = [w1, w2]

        self.assertEqual(sheetmod.weapon_own_ias(self.t, w1), 20)
        self.assertEqual(sheetmod.weapon_own_ias(self.t, w1, worn), 50)
        self.assertEqual(sheetmod.weapon_own_ias(self.t, w2, worn), 25)

        ch = _fake_char(4, 80, [charge, guardian])
        keep: dict = {}
        sheetmod.compute(ch, self.t, options=sheetmod.Options(keep=keep))
        self.assertEqual(keep["speed_args"]["weapon_ias"], 50)
        self.assertEqual(keep["speed_args"]["offhand_ias"], 25)

    def test_dual_wield_offhand_set_weapon_excluded_and_same_name_lists_off(self):
        # Main hand: BK Charge (base 20-40, own +10 max)
        # Off hand: BK Guardian (base 20-40, active set bonus: +20% DS, +100% ED, +10-20 fire,
        #           and item_maxdamage_perlevel=8 at level 80 -> +80 maxdamage)
        charge = _item("sw1", 4, [_st("maxdamage", 10)], quality=5, set_id=10)
        guardian = _item(
            "sw1",
            5,
            [],
            quality=5,
            set_id=11,
            set_bonus_stats=[
                [
                    _st("item_deadlystrike", 20),
                    _st("item_mindamage_percent", 100),
                    _st("item_maxdamage_percent", 100),
                    _st("firemindam", 10),
                    _st("firemaxdam", 20),
                    _st("item_maxdamage_perlevel", 8),
                ]
            ],
            set_bonus_slots=[0],
        )
        ctx = sheetmod.Ctx(
            t=self.t,
            level=80,
            class_id=4,
            ops=sheetmod._op_table(self.t),
            base={("level", 0): 80},
        )
        worn = sheetmod.gather(self.t, [charge, guardian], 1)
        sheetmod._build_parts(self.t, ctx, worn, 0)

        dm = damagemod.Damage(self.t, ctx, sheetmod, worn, {}, {}, 4)
        # Main-hand hit excludes ALL of off-hand weapon's active set-bonus damagerelated stats
        self.assertEqual(dm.tot("item_deadlystrike"), 0)
        self.assertEqual(dm.tot("firemindam"), 0)
        self.assertEqual(dm.tot("firemaxdam"), 0)
        self.assertEqual(dm.tot("item_maxdamage_percent"), 0)
        self.assertEqual(
            dm.tot("maxdamage"), 10
        )  # only charge's own +10, not guardian's +80 per-level

        hit_main = dm.weapon_hit(0, 128, "Attack")
        self.assertEqual(hit_main["percent"]["value"], 0)
        self.assertEqual(hit_main["physical"], [20, 50])
        self.assertNotIn("fire", hit_main["elements"])

        # Off-hand hit includes guardian's own active set bonuses and excludes charge's +10 max
        off_dm = dm.hand(dm.other)
        self.assertEqual(off_dm.tot("item_deadlystrike"), 20)
        self.assertEqual(off_dm.tot("firemindam"), 10)
        self.assertEqual(off_dm.tot("firemaxdam"), 20)
        self.assertEqual(off_dm.tot("maxdamage"), 80)
        hit_off = off_dm.weapon_hit(0, 128, "Attack")
        # guardian base 20-40 x (1 + 100%) = 40-80, + 80 per-level max = 40-160; 0% off-weapon ED
        self.assertEqual(hit_off["percent"]["value"], 0)
        self.assertEqual(hit_off["physical"], [40, 160])
        self.assertEqual(hit_off["elements"]["fire"]["min"], 10)
        self.assertEqual(hit_off["elements"]["fire"]["max"], 20)

        # Two worn set weapons sharing the exact same w.name: _lists_off removes ONLY w1's parts,
        # and _unit_damage preserves w2's flat damage while excluding w1's own flat/set damage.
        s1 = _item(
            "ax1",
            4,
            [_st("tohit", 40), _st("mindamage", 3), _st("strength", 15)],
            quality=5,
            set_id=6,  # Func0 Set (always on)
            set_bonus_stats=[[_st("tohit", 60), _st("maxdamage", 9)]],
            set_bonus_slots=[0],
        )
        s2 = _item(
            "ax1",
            5,
            [_st("tohit", 40), _st("mindamage", 3), _st("strength", 15)],
            quality=5,
            set_id=6,
            set_bonus_stats=[[_st("tohit", 60), _st("maxdamage", 9)]],
            set_bonus_slots=[0],
        )
        same_worn = [
            sheetmod.Worn(s1, "right hand", "F0 Weapon"),
            sheetmod.Worn(s2, "left hand", "F0 Weapon"),
        ]
        ctx2 = sheetmod.Ctx(
            t=self.t, level=80, class_id=4, ops=sheetmod._op_table(self.t)
        )
        sheetmod._build_parts(self.t, ctx2, same_worn, 0)
        set_origins = {
            p.origin for p in ctx2.parts if p.source == "F0 Weapon: set bonus"
        }
        self.assertEqual(set_origins, {id(s1), id(s2)})

        off1 = sheetmod._lists_off(self.t, ctx2, same_worn, [same_worn[0]])
        # w1's 40 + 60 tohit removed; w2's 40 + 60 tohit kept; both +15 strength kept
        self.assertEqual(sheetmod.total(off1, "tohit"), 100)
        self.assertEqual(sheetmod.total(off1, "strength"), 30)

        # _unit_damage for s1 on ctx2: s1 weapon [10+3, 20+9] = [13, 29], plus s2's flat [+3, +9] = [16, 38]
        ud = sheetmod._unit_damage(self.t, ctx2, same_worn[0], same_worn)
        self.assertEqual(ud["one_handed"], [16, 38])

    def test_lists_off_removes_origin_tagged_own_and_socket_damagerelated_parts(self):
        # _lists_off must remove origin-tagged own and socket damagerelated parts (tohit, item_tohit_percent)
        # while keeping non-damagerelated stats (strength) and other worn items' stats.
        sock = _socket_jewel([_st("tohit", 25), _st("item_tohit_percent", 15)])
        wpn = _item(
            "ax1",
            4,
            [_st("tohit", 40), _st("item_tohit_percent", 20), _st("strength", 12)],
            children=[sock],
        )
        helm = _item("hlm", 1, [_st("tohit", 10), _st("item_tohit_percent", 5)])
        worn = [
            sheetmod.Worn(wpn, "right hand", "Axe"),
            sheetmod.Worn(helm, "head", "Helm"),
        ]
        ctx = sheetmod.Ctx(
            t=self.t, level=80, class_id=4, ops=sheetmod._op_table(self.t)
        )
        sheetmod._build_parts(self.t, ctx, worn, 0)
        self.assertEqual(sheetmod.total(ctx, "tohit"), 75)
        self.assertEqual(sheetmod.total(ctx, "item_tohit_percent"), 40)

        off = sheetmod._lists_off(self.t, ctx, worn, [worn[0]])
        self.assertEqual(sheetmod.total(off, "tohit"), 10)
        self.assertEqual(sheetmod.total(off, "item_tohit_percent"), 5)
        self.assertEqual(sheetmod.total(off, "strength"), 12)


@unittest.skipIf(NO_DATA, NO_DATA)
class TestSeason14SetItemLocalBonuses(unittest.TestCase):
    """Verify real Season 14 SetItems.txt items against sheet.compute, compute_merc, and damage.compute."""

    def _forge_set(self, index: str, loc: int) -> Item:
        ids = [
            i for i, r in enumerate(TABLES.sets) if r.get("index", "").strip() == index
        ]
        self.assertTrue(ids, f"no SetItems.txt row {index!r}")
        it, _ = forge.build(TABLES, {"quality": "set", "id": ids[0]})
        it.set_position(MODE_EQUIPPED, loc, 0, 0, 0)
        return it

    def _char(self, class_id: int = 4, level: int = 90):
        ch = d2s.Character.parse(EEEEE.read_bytes(), TABLES)
        ch.prefix[d2s.OFF_CLASS] = class_id
        ch.set_level(level, grant_points=False)
        ch.set_stat("strength", 300)
        ch.set_stat("dexterity", 200)
        return ch

    def test_immortal_king_armour_defense_in_sheet_and_merc(self):
        cage = self._forge_set("Immortal King's Soul Cage", 3)
        detail = self._forge_set("Immortal King's Detail", 8)
        forge_glv = self._forge_set("Immortal King's Forge", 10)
        pillar = self._forge_set("Immortal King's Pillar", 9)
        will = self._forge_set("Immortal King's Will", 1)
        maul = self._forge_set("Immortal King's Stone Crusher", 4)
        items = [cage, detail, forge_glv, pillar, will, maul]
        worn = sheetmod.gather(TABLES, items, 1)
        w_cage = next(w for w in worn if w.item is cage)
        w_detail = next(w for w in worn if w.item is detail)
        w_forge = next(w for w in worn if w.item is forge_glv)
        w_pillar = next(w for w in worn if w.item is pillar)

        self.assertEqual(sheetmod.item_defense(TABLES, w_cage)["total"], 1280)
        self.assertEqual(
            sheetmod.item_defense(TABLES, w_cage, worn),
            {
                "base": 730,
                "enhanced": 50,
                "from_enhanced": 365,
                "flat": 550,
                "total": 1645,
            },
        )
        self.assertEqual(sheetmod.item_defense(TABLES, w_detail)["total"], 108)
        self.assertEqual(
            sheetmod.item_defense(TABLES, w_detail, worn),
            {
                "base": 52,
                "enhanced": 100,
                "from_enhanced": 52,
                "flat": 161,
                "total": 265,
            },
        )
        self.assertEqual(sheetmod.item_defense(TABLES, w_forge)["total"], 143)
        self.assertEqual(sheetmod.item_defense(TABLES, w_forge, worn)["total"], 263)
        self.assertEqual(sheetmod.item_defense(TABLES, w_pillar)["total"], 138)
        self.assertEqual(sheetmod.item_defense(TABLES, w_pillar, worn)["total"], 298)

        ch = self._char(class_id=4, level=90)
        sh = sheetmod.compute(ch, TABLES, items=items)
        df = sh["defense"]
        self.assertEqual(sum(s["value"] for s in df["sources"]), df["value"])
        self.assertEqual([s for s in df["sources"] if s["kind"] == "other"], [])
        by_name = {s["from"]: s["value"] for s in df["sources"]}
        self.assertEqual(by_name[w_cage.name], 1645)
        self.assertEqual(by_name[w_detail.name], 265)
        self.assertEqual(by_name[w_forge.name], 263)
        self.assertEqual(by_name[w_pillar.name], 298)

        from pd2save import merc as mercmod

        merc_info = next(v for v in mercmod.types(TABLES).values() if v.get("act") == 2)
        merc_items = [detail, forge_glv, pillar]
        merc_worn = sheetmod.gather(TABLES, merc_items, 1)
        mw_detail = next(w for w in merc_worn if w.item is detail)
        mw_forge = next(w for w in merc_worn if w.item is forge_glv)
        mw_pillar = next(w for w in merc_worn if w.item is pillar)
        self.assertEqual(
            sheetmod.item_defense(TABLES, mw_detail, merc_worn)["total"], 213
        )
        self.assertEqual(
            sheetmod.item_defense(TABLES, mw_forge, merc_worn)["total"], 263
        )
        self.assertEqual(
            sheetmod.item_defense(TABLES, mw_pillar, merc_worn)["total"], 138
        )
        ms = sheetmod.compute_merc(TABLES, merc_info, 90, merc_items)
        mdf = ms["defense"]
        self.assertEqual(sum(s["value"] for s in mdf["sources"]), mdf["value"])
        self.assertEqual([s for s in mdf["sources"] if s["kind"] == "other"], [])
        m_by_name = {s["from"]: s["value"] for s in mdf["sources"]}
        self.assertEqual(m_by_name[mw_detail.name], 213)
        self.assertEqual(m_by_name[mw_forge.name], 263)
        self.assertEqual(m_by_name[mw_pillar.name], 138)

    def test_weapon_set_ed_and_wihtstans_guard_shield(self):
        hatchet = self._forge_set("Berserker's Hatchet", 4)
        hauberk = self._forge_set("Berserker's Hauberk", 3)
        worn = sheetmod.gather(TABLES, [hatchet, hauberk], 1)
        w_hatchet = next(w for w in worn if w.item is hatchet)
        alone = sheetmod.weapon_damage(TABLES, w_hatchet)
        paired = sheetmod.weapon_damage(TABLES, w_hatchet, worn)
        self.assertEqual(alone["enhanced_damage"], 0)
        self.assertEqual(paired["enhanced_damage"], 50)
        self.assertEqual(paired["one_handed"], [7, 19])

        ch = self._char(class_id=4, level=90)
        sh = sheetmod.compute(ch, TABLES, items=[hatchet, hauberk])
        self.assertEqual(sh["weapon"]["damage"], [7, 19])
        self.assertEqual(sh["weapon"]["enhanced_damage"], 50)
        self.assertEqual(sh["advanced"]["base_damage"]["one_handed"], [7, 19])
        bd_sources = sh["advanced"]["base_damage"]["sources"]
        self.assertFalse(
            any(f"{w_hatchet.name}: set bonus" in s["from"] for s in bd_sources)
        )
        att = sh["damage_per_hit"]["attack"]
        self.assertEqual(att["percent"]["value"], 300)
        self.assertEqual(att["physical"], [28, 76])
        off_ed = [
            s
            for s in att["percent"]["sources"]
            if "enhanced damage on items other than the weapon" in s["from"]
        ]
        self.assertEqual(off_ed, [])

        # Wihtstan's Guard (+150% dmg% at 3 Orphan's Call pieces) remains off-weapon ED%
        shield = self._forge_set("Wihtstan's Guard", 5)
        helm = self._forge_set("Guillaume's Face", 1)
        gloves = self._forge_set("Magnus' Skin", 10)
        plain_sword = build_item(TABLES, "crs")
        plain_sword.set_position(MODE_EQUIPPED, 4, 0, 0, 0)
        sh2 = sheetmod.compute(ch, TABLES, items=[plain_sword, shield, helm, gloves])
        self.assertEqual(sh2["weapon"]["enhanced_damage"], 0)
        off_ed2 = [
            s
            for s in sh2["damage_per_hit"]["attack"]["percent"]["sources"]
            if "enhanced damage on items other than the weapon" in s["from"]
        ]
        self.assertEqual([s["value"] for s in off_ed2], [150])

    def test_bulkathos_ias_and_dual_wield_deadly_strike(self):
        charge = self._forge_set("Bul-Kathos' Sacred Charge", 4)
        guardian = self._forge_set("Bul-Kathos' Tribal Guardian", 5)
        worn = sheetmod.gather(TABLES, [charge, guardian], 1)
        w_charge = next(w for w in worn if w.item is charge)
        self.assertEqual(sheetmod.weapon_own_ias(TABLES, w_charge), 20)
        self.assertEqual(sheetmod.weapon_own_ias(TABLES, w_charge, worn), 50)

        ctx = sheetmod.Ctx(
            t=TABLES,
            level=90,
            class_id=4,
            ops=sheetmod._op_table(TABLES),
            base={("level", 0): 90},
        )
        sheetmod._build_parts(TABLES, ctx, worn, 0)
        dm = damagemod.Damage(TABLES, ctx, sheetmod, worn, {}, {}, 4)
        # Tribal Guardian's set-bonus Deadly Strike (+20%) does not apply to Sacred Charge's hits
        self.assertEqual(dm.oloc["item_deadlystrike"], 20)
        self.assertEqual(dm.tot("item_deadlystrike"), 0)


if __name__ == "__main__":
    unittest.main()
