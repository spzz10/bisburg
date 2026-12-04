"""Breakpoints: how many frames a cast, hit recovery, block or attack takes per stat value.

Everything comes from the installed build's own files: AnimData.d2 (frames per direction,
animation speed and the attack frame of each COF), PlrType.txt (class tokens), PlrMode.txt (mode
tokens), Weapons.txt (weapon class and speed), CharStats.txt (unarmed weapon class), Skills.txt
(animation, sequence, rollback %, attack-rate flags and penalties, hit caps) and States.txt
(shapeshift forms), MonStats.txt (the form's monster token).
The rates and the frame counter are game code; each constant below cites the D2MOO line
it comes from (ThePhrozenKeep/D2MOO, source/D2Common/... and source/D2Game/...). PD2's own
ProjectDiablo.dll changes some of that code; where it does, the change is taken from PD2's own
patch notes or wiki and cited (wiki.projectdiablo2.com/wiki/Patch_Notes, .../Breakpoints), or, for
Charge and Blade Fury, read from the dll itself (D359.1, D359.2: addresses and what the code does,
never its code).
"""

from __future__ import annotations

import ast
import re
import struct
import weakref

from ..tables import CLASSES, CLASS_CODES, Tables, _int, copied
from .common import best_matches, norm, score

# ---- game code -------------------------------------------------------------------------
# Units.cpp:1262-1268 gaAnimModeStatBasePercentage and the Update*AnimRateAndVelocity
# functions: an item stat F counts as 120*F/(F+120) (integer division).
DIMINISH = 120
# Units.cpp:1567-1571 UNITS_UpdateCastAnimRateAndVelocity: rate = 100 + eFCR, at most 175.
CAST_BASE, CAST_CAP = 100, 175
# Units.cpp:1615 UNITS_UpdateGetHitAnimRateAndVelocity: rate = 50 + eFHR (no cap).
HIT_BASE = 50
# Units.cpp:1508-1515 UNITS_UpdateBlockAnimRateAndVelocity: rate = 50 + eFBR, 100 + eFBR
# with Holy Shield (no cap).
BLOCK_BASE, BLOCK_BASE_HOLY_SHIELD = 50, 100
# PlayerStats.cpp:59 STAT_ATTACKRATE starts at 100; Items.cpp:728 a weapon adds -speed
# (Weapons.txt `speed`); Units.cpp:1424-1474 rate = eIAS + attackrate, clamped 15..175.
ATTACK_BASE, ATTACK_MIN, ATTACK_CAP = 100, 15, 175
# Units.cpp:1451-1454: a player in PLRMODE_SEQUENCE attacks at that rate - 30 (before the clamp).
SEQUENCE_RATE = -30
# AnimTbls.cpp:26-27, 91-104: a mode with no AnimData.d2 record - every SQ sequence - gets the
# default record, animation speed 256.
DEFAULT_ANIM_SPEED = 256
# Units.cpp:2780-2796 gaClassesWeaponFrameBonus: start frame of A1/A2 per weapon class
# (D2Composit.h:29-45 enum order; the table's first row is WEAPONCLASS_HTH), columns
# AMA SOR NEC PAL BAR DRU ASS (tables.CLASSES order). Units.cpp:2816-2840: only A1/A2 (and
# S3/S4 while dual wielding) start late; a shapeshifted unit never does.
FRAME_BONUS = {"hth": (1, 1, 0, 0, 0, 0, 0), "1hs": (2, 2, 0, 0, 0, 0, 0),
               "1ht": (2, 2, 0, 0, 0, 0, 0), "stf": (2, 2, 0, 0, 0, 0, 0),
               "2hs": (2, 2, 0, 0, 0, 0, 0), "2ht": (2, 2, 0, 0, 0, 0, 0)}
BONUS_MODES = {"A1", "A2"}
# Items.cpp:3826-3846 ITEMS_Is1Or2Handed: only PCLASS_BARBARIAN wields a 1or2handed weapon
# two-handed; D2Composit.cpp:362-372 then uses 2handedwclass (wield type 2, D2Inventory.cpp:2476-2491).
BARBARIAN = 4
ASSASSIN = 6
# Units.cpp:3699-3712 UNITS_CanDualWield: only barbarians and assassins.
DUAL_WIELDERS = {BARBARIAN, ASSASSIN}
# D2Composit.cpp:299-349: a barbarian with a weapon in each hand animates with a dual weapon
# class from his primary weapon's class and the other one's (WeaponClass.txt: 1js = "Left Jab
# Right Swing" ...); any other pair is 1ss. (An assassin's two claws are ht2, D2Composit.cpp:352-357.)
DUAL_WCLASS = {("1hs", "1hs"): "1ss", ("1hs", "1ht"): "1js", ("1ht", "1ht"): "1jt",
               ("1ht", "1hs"): "1st"}
DUAL_WCLASS_OTHER = "1ss"
# PlrMsg.cpp:836-843, 887-923: with a weapon in each hand, every other plain Attack (Skills.txt Id 0)
# is swapped for Left Hand Swing (SKILL_LEFTHANDSWING, SkillsIds.h:10 = Skills.txt Id 5), which
# plays that row's `anim` (S3); an assassin's plays PLRMODE_SPECIAL4 instead (D2Skills.cpp:1042-1049).
# Its speed is the same attack rate (Units.cpp:1360-1399: S3/S4 with UseAttackRate).
LEFT_HAND_SWING = 5
ASSASSIN_LEFT_HAND_MODE = "S4"
# PlrMode.txt `Code` of the modes (Units.cpp PLRMODE_CAST/GETHIT/BLOCK/ATTACK1/ATTACK2/SEQUENCE).
CAST, GETHIT, BLOCK, ATTACK1, ATTACK2, SEQUENCE, NEUTRAL = "SC", "GH", "BL", "A1", "A2", "SQ", "NU"
# D2Skills.cpp:49-52 dword_6FDD2BD8 maps these player modes to the same-named monster modes
# (D2Monsters.h:42-60); D2Skills.cpp:2936-2950: a form without the mode falls back.
FORM_FALLBACK = {BLOCK: GETHIT, CAST: ATTACK1, ATTACK2: ATTACK1}
# SequenceTbls.cpp:556-572 gPlayerWeaponsSequenceLightning: 19 frames for every weapon class
# (index 12 of gPlayerWeaponsSequenceTable, SequenceTbls.cpp:1166-1192). The only player
# sequence a Skills.txt `seqtrans` SC row points at, so the only one FCR speeds up
# (Units.cpp:1533-1561).
CAST_SEQUENCE_FRAMES = {12: 19}
# Attack sequences (Skills.txt anim SQ, by `seqnum`), from SequenceTbls.cpp (code, not data:
# the build has no file for them): frame points per weapon class ("*" = every class) and how
# many of them carry an attack event. 11 Double Swing / Frenzy / Berserk (476-535), 15 Double
# Throw (744-800), 16 Dragon Claw (802-870). Only these were checked against PD2's own tables;
# any other sequence is refused.
# 1 Jab is PD2's own (D406.1): its sequence lookup 102FC5F0 (players only) gives seqnum 1 the table
# at 1049A468 in ProjectDiablo.dll (sha256 e7eec256...e903b): 13 points unarmed (the attack event
# at point 8, as stock), 16 one-handed thrusting and 18 two-handed thrusting (3 attack events each,
# as stock), where stock has 13 / 18 / 21 (SequenceTbls.cpp:73-105, the 1.13c D2Common.dll table
# at 6FDEB3F8). S11 patch notes: "Jab: Attack animation speed increased by ~15%".
PD2_SEQUENCES = {1}
ATTACK_SEQUENCES = {
    1: {"hth": (13, 1), "1ht": (16, 3), "2ht": (18, 3)},
    11: {"*": (17, 2)},
    15: {"*": (12, 2)},
    16: {"hth": (12, 1), "ht1": (12, 1), "ht2": (16, 2)},
}
# Sequences whose skill has no Skills.txt `UseAttackRate` (and seqtrans not SC): the speed code
# takes the "other" rate for them (D2Common 6FD8358C: stat 69, which the auras' attackrate and the
# slows feed), but that branch writes only the plain animation speed +0x4C. A unit with a sequence
# moves by the sequence speed +0x3C (frame step 6FD82460), which the sequence start sets to 256
# (6FD82820) and only the cast and attack-rate branches change: one point a frame whatever the item
# IAS, aura or slow (D968.1, superseding D741.1; brain entry leap-attack-fixed-frames). Frame points
# by `seqnum`:
# 13 Leap (SequenceTbls.cpp:597-613, 15 points for every weapon class; PD2's Skills.txt gives Leap
# Attack this one too, not the stock Leap Attack sequence 14).
FIXED_SEQUENCES = {13: {"*": 15}}
# ---- PD2's own code -----------------------------------------------------------------------
# Charge and Blade Fury, read on 2026-11-21 from ProjectDiablo.dll (sha256 e7eec256...e903b, the
# S14 build D274.1 read) beside the stock 1.13c D2Game.dll and D2Common.dll (D359.1, D359.2).
#
# Charge. Skills.txt srvstfunc 72 and srvdofunc 180 are PD2's own (103B6850, 103B48E0), and so is
# the client's function (103AC020). The run is the stock one, at move speed (SkillPal.cpp:620-718).
# When it reaches the target, both sides set the animation speed themselves, to
# min(eIAS + STAT_ATTACKRATE + Skills.txt Param6, 256) (PD2's 102FC1C0: D2Common 6FD823E0, the
# 120*F/(F+120) of item IAS, plus stat 68), with no rate*256/100, no sequence -30 and no 15..175
# clamp, and play the swing: the sequence from point 8. PD2 keeps the stock sequence for seqnum 4
# (its own lookup 102FC5F0 replaces only 1, 6, 18 and 23): SequenceTbls.cpp:179-196, 8 run points
# then 7 swing points, the swing's melee event at point 11. The client (103AC020) sets 7<<8 left
# at the contact; at point 11 it sets the 4 points left again and drops the part of the frame that
# ran past it, so the client's swing is ceil(3*256/speed) + ceil(4*256/speed) frames (D407.1,
# owner 2026-11-22: these frames, not D359.1's ceil(7*256/speed)). The server (PD2's own
# RewindSkillEx, 1037A6E0, as SUnit.cpp:1729-1792) schedules its end ceil(7*256/speed) frames
# after the contact, but ends its side earlier (below). The hit is not the swing's: every run point carries an attack event, the one
# at point 7 is scheduled again at the contact, and the function deals the damage on it, one frame
# after the contact at any speed (as stock, SkillPal.cpp:721-923; PlrModes.cpp:1079-1103); PD2
# then ends the server's side on the next frame.
CHARGE_FUNCS = (72, 180)                  # Skills.txt srvstfunc, srvdofunc
CHARGE_SEQUENCES = {4: (8, 7, 11)}        # seqnum: (run points, swing points, the swing's melee event)
CHARGE_SPEED_PARAM, CHARGE_SPEED_CAP = "Param6", 256
# A held Charge (D407.3). The client repeats it: its held-button handler (D2Client 6FAF4880/6FAF46B0
# -> 6FACA060) starts the next Charge on the first pass after the local player is neutral again,
# and the player goes neutral in the same update the client's swing ends (6FACC150, end type 3), so
# the next Charge starts locally on the frame after the swing; packet 0xA5 only clears the
# skill-move state (6FB5F7F0) and no server packet is waited for. The server takes a Charge on a
# Charge at once (PD2's 10373300), so with a steady connection its hits come as often as the
# client's restarts. The run: the velocity is set once, at the start (103B6850), to CharStats
# RunVelocity << 8 x (Skills.txt Param1 + max(stat 67, 50)) / 100; stat 67 (velocitypercent) is 100
# on a player plus what skills and armour add, and item faster run/walk (stat 96) is not read. Each
# run frame steps the path by v/4096 subtiles (D2Common 6FD5CEB0: ((1024*v) >> 6) * dir >> 12 in
# 16.16 subtiles, |dir| = 4096 in 6FDDD470), then tests contact (PD2's 103049F0). A hit knocks the
# target back (5 >> 1) + 1 = 3 subtiles along the run's main axis (D2Game 6FC95160 distance 5,
# D2Common PATH_Knockback_Server 6FDB7390), when its MonStats2 row has both the GH and KB modes
# (6FCFD012-31, 6FC95160); the paladin stays where it struck, so each repeat runs those 3 subtiles
# back: 3/step frames on average (the contact separation is the same every time), never under 1.
# A target that is not moved is in reach again at the first run frame.
CHARGE_RUN_PARAM, CHARGE_VELOCITY_FLOOR = "Param1", 50
CHARGE_STEP_UNITS = 4096                  # velocity per subtile a frame
CHARGE_KNOCKBACK_SUBTILES = 3
# Where the client's first contact test after the restart falls against its steps (0 = before any
# step, -1 = after the first, +1 = a frame later): -1. The restart (PD2's client start 103ACEC0)
# sets the skill flags to 0x1001 (103AD052), so the running bit is on, and each update of the local
# player (D2Client 6FACC150) steps the path first (6FACC202 -> 6FADA700 -> D2Common 10342) and then
# runs 103AC020, whose run branch tests contact (10304A50 at 103AC0DB); point 0's event is already
# in the unit when the start returns (D2Common 6FD82820 -> 6FD7F100 -> 6FD7E6E0). The swing's frames
# begin with the contact frame, so a hit comes every swing + steps - 1 frames. (The client's reach is
# 2 wider than the server's, 10304A50 against 103049F0; that moves where the run stops, not how far
# it runs back each time.)
CHARGE_FIRST_TEST = -1
# Blade Fury. Skills.txt srvdofunc 48 is PD2's 103AF360: the stock SrvDo048 (SkillAss.cpp:1807-1861)
# plus a pierce stat on the missile. A call throws a blade only if Param1 < the game frame, then
# sets Param1 = frame + prgcalc1 - 1; while the inferno state holds (the button is held: srvstfunc
# 26 is stock and keeps renewing it, SkillAss.cpp:1868-1930) it rewinds the animation by one frame
# (SUnit.cpp:1655-1725), which brings the sequence's event round again. The sequence is PD2's own
# (lookup 102FC5F0, table 1049A510): 11 points for every weapon class with the event at point 3
# (S9 patch notes: "Startup frames reduced from 12 to 3"; stock: 19 points, the event at 12,
# SequenceTbls.cpp:1127-1162). The row has UseAttackRate, so the sequence runs at the attack rate
# and the first blade leaves when the event point is reached (SUnit.cpp:1503-1583).
HELD_DOFUNC = 48
HELD_SEQUENCES = {23: (11, 3)}            # seqnum: (points, the point with the event)
# A monster's Blade Fury (a Shadow's A2, D1034.6): the stock start (srvstfunc 26, D2Game 6FCB5BC0) gives a first cast
# the inferno state until the game frame + 21 (6FCB5C46), and PD2's do-function rewinds a monster as it does a
# player (103AF360 and the stock rewind 6FD02480 test no unit type). A monster's AI casts it once a turn, so the
# blades come while those 21 frames last, Param1's gap (prgcalc1) apart, and the animation then plays out.
HELD_FIRST_STATE_FRAMES = 21
# Inferno and Arctic Blast, the breath (D966.1-D966.4; brain pd2-inferno-and-arctic-blast-sequences, inferno-breath-
# lines-and-held-repeat; ProjectDiablo.dll e7eec256...e903b, the stock 1.13c D2Game, D2Common, D2Client).
# Skills.txt srvstfunc 11 is the stock Inferno start (D2Game 6FC64550 -> 6FC643F0) and srvdofunc 182 PD2's own
# (103B4EB0). The sequences are PD2's (lookup 102FC5F0, tables 1049A660 and 1049A5B8): 8 points for every weapon
# class, the event at point 3. The class entry's first count (+4) is the length the server plans events and the
# mode's end by (PD2's planner 1037A540 reads unit +0x34); the second (+8) is the client's frames left (+0x48);
# they are equal in both tables. Speed: the sequence start (D2Common 6FD82820) sets the sequence speed (+0x3C) to
# 256 and only the speed code's cast and attack branches change it; these rows have neither seqtrans SC nor
# UseAttackRate, so the branch they take (the other rate, 6FD8358C) writes only the plain animation speed (+0x4C):
# 1 point a frame whatever the FCR, IAS, aura or slow.
# The server: the cast gives state 12 (inferno) for 20 frames and fires nothing; each event fires a line of calc3
# missiles and rewinds one frame (PD2's 1037A830, unconditional for a player), which brings the event round on
# the next frame, so a line every frame until the state ends; its removal (6FC62290) sets the unit flag that makes
# the attack event do nothing (6FC99170), and the animation then plays out. Each repeat packet restarts the
# sequence (6FC98840), moves the state's end to now + 6 and fires a line at once (6FC643F0 -> PD2's 103B5090 ->
# 182), whose rewind puts the next event 4 frames on. The client repeats a held breath once its sequence reaches
# Skills.txt seqinput (D2Client 6FB54C50) and rewinds itself to point 1 (cltstfunc 15, PD2's byte at 6FB241EE;
# stock 8). Each pass of the client loop runs the held handler before its one game step (6FAF4B50), and each
# repeat start sends one packet (0x0F, 6FACA060), so a held breath repeats every seqinput - 1 frames (D966.3).
BREATH_FUNCS = (11, 182)                  # Skills.txt srvstfunc, srvdofunc
BREATH_SEQUENCES = {6: (8, 3), 18: (8, 3)}   # seqnum: (points, the point with the event)
SEQUENCE_START_SPEED = 256
BREATH_STATE_FRAMES, BREATH_REPEAT_FRAMES = 20, 6
BREATH_CLIENT_REWIND_POINT = 1
# Units.cpp:1199-1220 gaPlayerModesAnimModulators + 1360-1399 UNITS_CanAnimModeUseAttackRate:
# A1 A2 TH KK always use the attack rate; S1-S4 and SQ only for a skill with Skills.txt
# `UseAttackRate`. Any other mode (SC) is not an attack: IAS does not change it.
ATTACK_RATE_MODES = {"A1", "A2", "TH", "KK"}
SKILL_RATE_MODES = {"S1", "S2", "S3", "S4", "SQ"}
# Skills that rewind their animation after each hit but the last (D2Game 6FD02650: to (100 - pct)% of
# the game frames since the mode's start, D725.1), by Skills.txt `srvdofunc`: 13 Fend/Zeal/Fury rewind by
# Param2 (SkillAma.cpp:882), 12 Strafe by Param6 (SkillAma.cpp:804), 42 Dragon Talon by 100
# (SkillAss.cpp:1347). Hits = the skill's calc1 (SkillAma.cpp:311-344 SrvSt37, 812-883); Strafe's
# min(calc1, max(calc3, targets)) (STRAFE_START, _use_hits).
ROLLBACK = {13: "Param2", 12: "Param6", 42: 100}
# Attack-rate changes a skill makes while it runs (SKILLS_ApplyAttackRateModifier,
# Skills.cpp:4105-4121), by `srvstfunc`: 32 Bash/Double Swing/Concentrate/Berserk add calc3
# (SkillBar.cpp:75; D2Game 6FCBE7B0). Stock 27 (Dragon Tail) added Param4 (SkillAss.cpp:2144),
# but PD2 replaced srvstfunc 27 (ProjectDiablo.dll 103B5F40) with a start that has no such
# modifier: Dragon Tail's -20 comes from its aura stat only (D702.1, D727.1).
SKILL_RATE_FROM = {32: "calc3"}
# PD2's srvstfunc 68 (Poison Dagger, BaalMinionBossBerserk; ProjectDiablo.dll 103B6700) runs slot 32 of the same
# table with its arguments (brain poison-dagger-start-is-the-bash-start), so it changes the attack rate as 32 does
# (brain skill-start-attack-rate-modifier-calc3, D1060.3).
START_AS = {68: 32}
# Skill starts that put the skill's aura state with its aura stats on the user, attackrate also
# into stat 69 with the speed code run at once, so it times the attack (any aura state, not only
# temp_skill_buff): stock 32 (D2Game 6FC4755E, 6FC648E0), PD2's 27 Dragon Tail (ProjectDiablo.dll
# 103B5F40) and 79 Fire Claws/Split Throw (103B6F20), both through 10381AE0 (D702.4, D728.1).
AURA_STAT_STARTS = (32, 27, 79)
# Whirlwind (`srvdofunc` 76). PD2 (wiki Breakpoints, "PD2 changes"): it no longer benefits from
# attack speed and hits every Param3 frames ("damage frame delay"); S14 patch notes: "two handed
# attack frame speed reduced from 5 to 6 to match one handed attack frames".
WHIRLWIND_DOFUNC = 76
# D2Skills.cpp:3630-3653 D2Common_11043, used in place of the animation speed while a player is
# shapeshifted (Units.cpp:1462-1472): (frames of the mode it starts from << 8) / the weapon's
# attack speed, which is 19 unarmed; Items.cpp:4807-4833 ITEMS_GetWeaponAttackSpeed:
# (human A1 frames << 8) / (human A1 speed * (100 - WSM + weapon IAS) / 100).
UNARMED_WERE_SPEED = 19
SCAN_MAX = 1000          # highest stat value looked at (FHR/FBR have no rate cap)
# Plain attacks where PD2's wiki table (Breakpoints, revision 2026-10-01) shows other numbers.
# Checked 2026-11-21: every other class/weapon class there matches. Keyed by weapon class, or
# (weapon class, class id).
WIKI_DIFFERS = {
    "xbw": "PD2's wiki crossbow rows differ: they lack the Season 10 change \"Crossbow "
           "animation speeds updated\" (Patch_Notes: Amazon/Assassin/Barbarian -15%, others "
           "-10%), which the installed AnimData.d2 has (speed 294 or 282 instead of 256); the "
           "frames that patch note lists (17 or 18 at 0 TAS) are what this gives. These "
           "numbers follow the installed files.",
    ("stf", 0): "PD2's wiki lists Amazon staves and polearms with spears (15 frames at 0 TAS). "
                "The installed AnimData.d2 gives the staff animation 20 frames (2 skipped), as "
                "vanilla does, and no PD2 patch note changes it; these numbers follow the file.",
}
# Skill attacks where PD2's wiki shows other numbers and the reason is not known, by Skills.txt
# `skill` (internal name).
WIKI_DIFFERS_SKILL = {
    "Dragon Claw": "PD2's wiki shows Dragon Claw one frame faster than this at every TAS (22 "
                   "frames at 0 TAS where this gives 23); its Frenzy and Double Throw rows "
                   "match this sequence formula (and its Jab rows the stock Jab sequence), so the "
                   "difference is not explained. Check in game before relying on the exact frame.",
    "Fend": "PD2's wiki gives Fend's second hit with a one-handed weapon 4 frames at 67-71 TAS "
            "where this gives 3 (the rewound count lands 0.002 frame under 3 there); every other "
            "Fend row matches.",
    "Dragon Tail": "PD2's wiki starts Dragon Tail's 16-frame step at 0 TAS where this starts it "
                   "at -3 (every other Dragon Tail step matches, and the wiki's 17-frame step "
                   "would then be 7 TAS wide where its neighbours are 3-4).",
    "Jab": "PD2's wiki Jab rows follow the stock Jab sequence (18 points one-handed, 21 "
           "two-handed). PD2's own code does not: ProjectDiablo.dll gives Jab 16 points with a "
           "one-handed thrusting weapon and 18 with a two-handed one (unarmed stays 13), which is "
           "its S11 patch note \"Jab: Attack animation speed increased by ~15%\". These numbers "
           "follow the code, so with a thrusting weapon Jab is faster here than in the wiki's rows.",
    "Blade Fury": "PD2's wiki (Breakpoints, Changes) says Blade Fury has the same IAS breakpoints "
                  "as the other traps (Blade Sentinel's row). The game code does not: attack speed "
                  "only moves the first blade, and a held Blade Fury is paced by Skills.txt "
                  "prgcalc1. PD2's own patch notes say the same (S1: \"attack trigger time is now "
                  "affected by attack speed\"). These numbers follow the code.",
}

KINDS = {
    "fcr": "fcr", "cast": "fcr", "cast rate": "fcr", "faster cast rate": "fcr",
    "fhr": "fhr", "hit recovery": "fhr", "faster hit recovery": "fhr", "hit": "fhr",
    "fbr": "fbr", "block": "fbr", "block rate": "fbr", "faster block rate": "fbr",
    "ias": "ias", "attack": "ias", "attack speed": "ias", "increased attack speed": "ias",
}
STAT = {"fcr": "faster cast rate", "fhr": "faster hit recovery", "fbr": "faster block rate",
        "ias": "increased attack speed"}

_ANIM: dict[int, tuple] = {}


# ---- AnimData.d2 -------------------------------------------------------------------------
def _parse_anim(t: Tables) -> tuple[dict, dict]:
    hit = _ANIM.get(id(t))
    if hit and hit[0]() is t:
        return hit[1], hit[2]
    data = t.extra_bytes("AnimData.d2")
    if not data:
        raise ValueError("the table folder has no AnimData.d2")
    recs: dict[str, tuple[int, int]] = {}
    action: dict[str, int] = {}
    o = 0
    try:
        for _ in range(256):
            (n,) = struct.unpack_from("<I", data, o)
            o += 4
            for _ in range(n):
                name = data[o:o + 8].split(b"\0")[0].decode("latin-1").upper()
                frames, speed = struct.unpack_from("<II", data, o + 8)
                if name not in recs:
                    recs[name] = (frames, speed)
                    flags = data[o + 16:o + 16 + min(frames, 144)]
                    first = next((i for i, f in enumerate(flags) if f), None)
                    if first is not None:
                        action[name] = first
                o += 160
    except struct.error:
        raise ValueError("AnimData.d2 is truncated") from None
    _ANIM[id(t)] = (weakref.ref(t), recs, action)
    return recs, action


def anim_records(t: Tables) -> dict[str, tuple[int, int]]:
    """COF name -> (frames per direction, animation speed), parsed once per Tables.
    AnimData.d2: 256 buckets, each a u32 count then 160-byte records (8-byte name, u32 frames,
    u32 speed, 144 frame flags) - AnimTbls.cpp / D2AnimDataRecordStrc."""
    return _parse_anim(t)[0]


def action_frames(t: Tables) -> dict[str, int]:
    """COF name -> the first frame whose AnimData frame flag is set (the attack/missile frame,
    D2AnimDataRecordStrc pFrameFlags, read by SUnit.cpp:1626)."""
    return _parse_anim(t)[1]


# ---- lookups -----------------------------------------------------------------------------
def _class(t: Tables, query: str) -> int:
    best, cid = 0, -1
    for i, (name, code) in enumerate(zip(CLASSES, CLASS_CODES)):
        s = 4 if norm(query) == code else score(query, name)
        if s > best:
            best, cid = s, i
    if cid < 0:
        raise ValueError(f"unknown class {str(query)[:30]!r}")
    return cid


def _class_token(t: Tables, cid: int) -> str:
    rows = [r for r in t.extra("PlrType.txt") if r.get("Token", "").strip()]
    if len(rows) <= cid:
        raise ValueError("the table folder has no PlrType.txt (class animation tokens)")
    return rows[cid]["Token"].strip().upper()


def _mode_token(t: Tables, code: str) -> str:
    for r in t.extra("PlrMode.txt"):
        if r.get("Code", "").strip().upper() == code:
            return r.get("Token", "").strip().upper()
    raise ValueError("the table folder has no PlrMode.txt")


def _weapon(t: Tables, query: str) -> dict | None:
    """The Weapons.txt row for a code or name; None for no weapon or a shield."""
    q = (query or "").strip()
    if not q or norm(q) in ("none", "no weapon", "unarmed", "shield", "hth"):
        return None
    rows = [r for r in t.extra("Weapons.txt") if r.get("code", "").strip()]
    for r in rows:
        if r["code"].strip() == q:
            return r
    item = t.item(q)
    if item is not None and item.kind != "weapon":
        return None
    found, total = best_matches(q, rows, lambda r: (_weapon_name(t, r), r.get("name", "")))
    if not found:
        names, _ = best_matches(q, t.items.values(), lambda d: (d.name, d.code))
        if names and names[0].kind != "weapon":
            return None
        raise ValueError(f"no weapon called {q[:30]!r}")
    if total > 1 and score(q, _weapon_name(t, found[0])) < 4:
        opts = ", ".join(sorted({_weapon_name(t, r) for r in found[:6]}))
        raise ValueError(f"several weapons match {q[:30]!r}: {opts}")
    return found[0]


def _weapon_name(t: Tables, r: dict) -> str:
    key = r.get("namestr", "").strip()
    return t.strings.get(key, r.get("name", key)) if key else r.get("name", "")


def _forms(t: Tables) -> list[tuple[int, dict, dict]]:
    states = {r.get("state", "").strip(): r for r in t.extra("States.txt")}
    if not states:
        raise ValueError("the table folder has no States.txt (shapeshift forms)")
    forms = []
    for sid, r in t.skills.items():
        st = states.get(r.get("aurastate", "").strip())
        if st and _int(st.get("gfxtype", "")) == 1:
            forms.append((sid, r, st))
    return forms


def _form_info(t: Tables, sid: int, st: dict) -> dict:
    mon_id = _int(st.get("gfxclass", ""), -1)
    mon = t.monster_by_class(mon_id)     # States.txt gfxclass is a class id, not hcIdx (D1257.1)
    if not mon or not mon.get("Code", "").strip():
        raise ValueError(f"{t.skill_name(sid)}: its monster #{mon_id} is not in MonStats.txt")
    return {"name": t.skill_name(sid), "token": mon["Code"].strip().upper(),
            "monster": mon.get("Id", ""), "monstatsex": mon.get("MonStatsEx", "").strip(),
            "state": st.get("state", "").strip()}


def _form(t: Tables, query: str) -> dict:
    """A shapeshift form: the skill whose `aurastate` is a States.txt state with gfxtype 1
    (drawn as a monster, D2Skills.cpp:2964-3010) and that monster's MonStats.txt code."""
    forms = _forms(t)
    # Names: the shown one, the internal one (PD2's is "Wearbear"; also tried as "Werebear"
    # since the shown name may be missing from the string tables) and the state's ("bear").
    found, _ = best_matches(query, forms, lambda f: (
        t.skill_name(f[0]), f[1].get("skill", ""), f[1].get("skill", "").replace("Wear", "Were"),
        f[2].get("state", "")))
    if not found:
        names = ", ".join(sorted({t.skill_name(f[0]) for f in forms}))
        raise ValueError(f"no shapeshift form {str(query)[:30]!r} (forms: {names})")
    sid, r, st = found[0]
    return _form_info(t, sid, st)


def _form_of_skill(t: Tables, row: dict) -> dict | None:
    """The form a skill needs (Skills.txt `restrict` 2 with a form state in State1-3), or None."""
    want = {row.get(f"State{i}", "").strip() for i in (1, 2, 3)} - {""}
    if not want:
        return None
    for sid, r, st in _forms(t):
        if st.get("state", "").strip() in want:
            return _form_info(t, sid, st)
    return None


def _skill(t: Tables, query: str) -> tuple[int, dict]:
    key = ("_bp_skill", query)   # kept per Tables: a sheet asks for the same names every time (D357.1)
    if key not in t._extra:
        items = list(t.skills.items())
        found, _ = best_matches(query, items, lambda kv: (t.skill_name(kv[0]), kv[1].get("skill", "")))
        t._extra[key] = found[0] if found else None
    if t._extra[key] is None:
        raise ValueError(f"no skill called {str(query)[:30]!r}")
    return t._extra[key]


# ---- frames ------------------------------------------------------------------------------
def _eff(value: int) -> int:
    return DIMINISH * value // (value + DIMINISH) if value > 0 else 0


def _frames(frames: int, speed: int, bonus: int = 0, sequence: bool = False) -> int:
    """Game frames until the mode ends. Plain modes: the counter starts at bonus<<8
    (Units.cpp:756), grows by speed each frame (Units.cpp:1140) and the mode ends on the frame
    where counter + speed reaches frames<<8 (UNITS_IsAtEndOfFrameCycle, Units.cpp:1847) -
    so ceil((frames - bonus) * 256 / speed) - 1. Sequences: the count starts at frames<<8,
    drops by speed each frame and ends at <= 0 (Units.cpp:1075, 1116, 1843) - ceil(.../speed)."""
    if speed <= 0:
        return 0
    n = -(-((frames - bonus) << 8) // speed)
    return n if sequence else n - 1


def _rate(kind: str, value: int, base: int) -> int:
    e = _eff(value)
    if kind == "fcr":
        return min(CAST_BASE + e, CAST_CAP)
    if kind == "ias":
        return max(ATTACK_MIN, min(e + base, ATTACK_CAP))
    return base + e


def _table(kind: str, rec: tuple[int, int], base: int, bonus: int, seq: bool) -> list[dict]:
    out, last = [], None
    for v in range(SCAN_MAX + 1):
        speed = _rate(kind, v, base) * rec[1] // 100
        if kind == "fbr":
            speed = max(speed, 1)                      # Units.cpp:1517 clamp 1..0x7FFF
        n = _frames(rec[0], speed, bonus, seq)
        if n != last:
            out.append({"from": v, "frames": n})
            last = n
        if (kind == "fcr" and _rate(kind, v, base) >= CAST_CAP) or \
                (kind == "ias" and _rate(kind, v, base) >= ATTACK_CAP):
            break
    return out


def _current(bps: list[dict], value: int) -> dict:
    now = [b for b in bps if b["from"] <= value][-1]
    nxt = next((b for b in bps if b["from"] > value), None)
    cur = {"value": value, "frames": now["frames"]}
    if "per_hit" in now:
        cur["per_hit"] = now["per_hit"]
    if nxt:
        cur["next"] = nxt
    return cur


# ---- skill attacks -----------------------------------------------------------------------
def _rollback_hits(speed: int, frames: int, action: int, bonus: int, pct: int, hits: int) -> list[int]:
    """Frames of each hit of a rewinding skill. Every hit but the last runs from the frame the
    animation restarted at (the first from its start frame) to the attack frame,
    ceil((action - start) * 256 / speed) game frames. Then the do-function rewinds by pct
    (D2Game 6FD02600, PD2's copy 1037A980): it keeps (100 - pct)% of the game frames since the
    mode's start, truncated (6FD02650), moves the start to now - kept and plans the events again
    from animation frame kept (6FD026CA). The mode's start is the game frame it began on
    (6FCFF8FB, PD2 1037A67F), so the first hit's game frames do not count the frame bonus, and
    a later hit's are kept + its own. The replanned events fire one game frame on at the
    earliest and test the frames from kept - 1 on; a restart past the attack frame + 1 shoots
    no more. The last hit plays out like a plain attack (brain entry
    rewind-keeps-a-share-of-the-game-frames-elapsed)."""
    if speed <= 0:
        return [0] * hits
    out, start, elapsed = [], bonus, 0
    for i in range(hits - 1):
        if i and start > action + 1:
            break
        n = -(-((action - start) << 8) // speed)
        if i:
            n = max(n, 1)
        out.append(n)
        start = (elapsed + n) * (100 - pct) // 100
        elapsed = start
    out.append(max(_frames(frames, speed, start), 1))
    return out


def _split(total: int, hits: int) -> list[int]:
    """A sequence's frames shared out over its hits, the later hits taking the odd frames (as
    PD2's wiki gives them per hit)."""
    base, extra = divmod(total, hits)
    return [base + (1 if i >= hits - extra else 0) for i in range(hits)]


def _rate_term(row: dict, raw: str) -> tuple[int, str | None]:
    """One attack-rate term of a skill (a number, a ParN or -ParN), or a note when it is a formula."""
    raw = raw.strip().strip('"').replace(" ", "")
    if not raw:
        return 0, None
    if re.fullmatch(r"-?\d+", raw):
        return int(raw), None
    p = re.fullmatch(r"(-?)par(\d)", raw, re.I)
    if p:
        return (-1 if p.group(1) else 1) * _int(row.get(f"Param{p.group(2)}", "")), None
    return 0, f"the skill changes the attack rate by a formula ({raw[:40]}) that is not counted here"


def _skill_rate(row: dict) -> tuple[int, str | None]:
    """Attack-rate change a skill applies while it runs, and a note if it cannot be read: the
    `attackrate` aurastat of the aura state its start puts on its user (AURA_STAT_STARTS: stock
    srvstfunc 32, PD2's 27 and 79, whatever the state is called: PD2's Double Swing +50, Dragon
    Tail -20, Split Throw +10), plus the srvst function's own modifier (srvstfunc 32's calc3),
    added together as the game does (D728.1). PD2's Dragon Tail start (srvstfunc 27) has no
    Param4 modifier, so its -20 is the aura stat's alone."""
    func = _int(row.get("srvstfunc", ""), -1)
    func = START_AS.get(func, func)
    terms = []
    if func in AURA_STAT_STARTS and row.get("aurastate", "").strip():
        for i in range(1, 7):
            if row.get(f"aurastat{i}", "").strip() == "attackrate":
                terms.append(row.get(f"aurastatcalc{i}", ""))
                break
    src = SKILL_RATE_FROM.get(func)
    if src:
        terms.append(row.get(src, ""))
    total, notes = 0, []
    for raw in terms:
        n, note = _rate_term(row, raw)
        total += n
        if note:
            notes.append(note)
    return total, "; ".join(notes) or None


def _max_hits(t: Tables, row: dict) -> int | None:
    """The most hits a rewinding skill makes: its calc1 when that is a number, or the cap of a
    "min(..., cap)" formula (a number or a ParN)."""
    calc = row.get("calc1", "").strip().strip('"').replace(" ", "")
    if re.fullmatch(r"\d+", calc):
        return int(calc)
    m = re.fullmatch(r"min\((.*),(\w+)\)", calc)
    if m:
        cap = m.group(2)
        if re.fullmatch(r"\d+", cap):
            return int(cap)
        p = re.fullmatch(r"par(\d)", cap, re.I)
        if p:
            return _int(row.get(f"Param{p.group(1)}", ""), 0) or None
    return None


# Strafe's start (stock srvstfunc 8, D2Game 6FC6C870, build d966904eb5022c2e): calc3 (+0x140) and
# calc1 (+0x138) at the skill's level and the targets in range give min(calc1, max(calc3, targets))
# shots a use (6FC6C95F-6FC6C997; brain entry rewinding-skills-hit-calc1-times-a-use, D726.1).
STRAFE_START = 8


def _calc_at(row: dict, col: str, level: int) -> int | None:
    """A Skills.txt calc of numbers, ParN, lvl, + - * / (integer, toward zero), min() and max(),
    worked at skill level `level`; None for anything else (another function, a blank)."""
    src = (row.get(col, "") or "").strip().strip('"').strip()
    if not src:
        return None
    try:
        node = ast.parse(src.lower(), mode="eval").body
    except SyntaxError:
        return None

    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, int):
            return n.value
        if isinstance(n, ast.Name):
            if n.id == "lvl":
                return level
            p = re.fullmatch(r"par(\d)", n.id)
            if p:
                return _int(row.get(f"Param{p.group(1)}", ""), 0)
            raise ValueError(n.id)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if b == 0:
                return 0
            q = abs(a) // abs(b)
            return q if (a >= 0) == (b > 0) else -q
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("min", "max")
                and len(n.args) == 2 and not n.keywords):
            a, b = ev(n.args[0]), ev(n.args[1])
            return min(a, b) if n.func.id == "min" else max(a, b)
        raise ValueError(type(n).__name__)

    try:
        return ev(node)
    except ValueError:
        return None


def _use_hits(t: Tables, row: dict, level: int | None, targets: int | None) -> tuple[int, dict]:
    """The hits (shots) one use of a rewinding skill makes, at least 2, and what they came from.

    calc1 at the user's level of the skill (rewinding-skills-hit-calc1-times-a-use); with no level,
    the most it gives (_max_hits: a number or its min() cap), 3 if unreadable. Strafe's start
    (STRAFE_START) makes min(calc1, max(calc3, targets)) with the targets in range, 1 when not
    given (D726.1); with no level it keeps calc1's most, which one target gets from the level where
    calc3 reaches it."""
    info: dict = {}
    c1 = _calc_at(row, "calc1", level) if level else None
    hits = c1 if c1 is not None else (_max_hits(t, row) or 3)
    if level:
        info["level"] = level
    if _int(row.get("srvstfunc", ""), -1) == STRAFE_START:
        n = 1 if targets is None else max(1, int(targets))
        info["targets"] = n
        c3 = _calc_at(row, "calc3", level) if level else None
        if c3 is not None:
            info["calc1"], info["calc3"] = hits, c3
            hits = min(hits, max(c3, n))
        else:
            info["assumed"] = ("no skill level given: calc1's most shots, which one target gets "
                               "once calc3 reaches it")
    return max(hits, 2), info


# ---- main --------------------------------------------------------------------------------
_KEPT_SIZE = 4096


def kept(t: Tables, char_class: str, kind: str, **kw) -> dict:
    """breakpoints(), its answers kept per Tables: a pure function of the tables and its arguments (D288.6),
    asked again for every candidate change the min-max planner measures (the sheet's BH frames line and the
    damage simulator's rate, D890.1). A copy goes out; an error is raised again each time, not kept."""
    memo = t._extra.setdefault("_bp_kept", {})
    key = (char_class, kind, tuple(sorted(kw.items())))
    hit = memo.get(key)
    if hit is None or hit[0] is not breakpoints:   # (a test may replace it)
        if len(memo) >= _KEPT_SIZE:
            memo.clear()
        hit = (breakpoints, breakpoints(t, char_class, kind, **kw))
        memo[key] = hit
    return copied(hit[1])


def merc_kept(t: Tables, hire_class: int, act: int, kind: str, **kw) -> dict:
    """merc_breakpoints(), its answers kept per Tables as kept() keeps breakpoints() (D894.3): the mercenary
    sheet asks it for every candidate change the min-max planner measures. A copy goes out; an error is raised
    again each time, not kept."""
    memo = t._extra.setdefault("_merc_bp_kept", {})
    key = (hire_class, act, kind, tuple(sorted(kw.items())))
    hit = memo.get(key)
    if hit is None or hit[0] is not merc_breakpoints:   # (a test may replace it)
        if len(memo) >= _KEPT_SIZE:
            memo.clear()
        hit = (merc_breakpoints, merc_breakpoints(t, hire_class, act, kind, **kw))
        memo[key] = hit
    return copied(hit[1])


def own_skill_timing(srow: dict) -> str | None:
    """The skill rows the IAS tables time by a rule of their own, not by the attack animation: "whirlwind"
    (srvdofunc WHIRLWIND_DOFUNC), "charge" (CHARGE_FUNCS), "held" (Blade Fury, HELD_DOFUNC), "breath" (Inferno, Arctic Blast:
    BREATH_FUNCS, D966.1) or "fixed" (a sequence
    without UseAttackRate in FIXED_SEQUENCES: Leap, Leap Attack); None for any other row. The class pages list a
    skill with one of these beside the attack-rate skills (D943.1)."""
    st, do = _int(srow.get("srvstfunc", ""), -1), _int(srow.get("srvdofunc", ""), -1)
    if do == WHIRLWIND_DOFUNC:
        return "whirlwind"
    if (st, do) == CHARGE_FUNCS:
        return "charge"
    if do == HELD_DOFUNC:
        return "held"
    if (st, do) == BREATH_FUNCS:
        return "breath"
    if ((srow.get("anim", "") or "").strip().upper() == SEQUENCE and not _int(srow.get("UseAttackRate", ""))
            and _int(srow.get("seqnum", "")) in FIXED_SEQUENCES):
        return "fixed"
    return None


def breakpoints(t: Tables, char_class: str, kind: str, weapon: str | None = None,
                form: str | None = None, ias: int | None = None, skill_ias: int = 0,
                skill: str | None = None, shield: bool = False, holy_shield: bool = False,
                value: int | None = None, weapon_ias: int = 0, offhand: str | None = None,
                offhand_ias: int = 0, monster_dual: bool = False, level: int | None = None,
                targets: int | None = None) -> dict:
    """Frames per action at each stat value for one class (and weapon / form / skill).

    kind: fcr | fhr | fbr | ias (or cast / hit recovery / block / attack).
    weapon: Weapons.txt code or name (none = unarmed / shield only). shield: the other hand
    holds a shield (matters for a barbarian's 1-or-2-handed weapon). form: a shapeshift skill
    (Werewolf, Werebear, ...). skill: for fcr, the spell (a cast sequence such as Frozen Orb
    has its own frames); for ias, the attack skill (Zeal, Fury, Strafe, Frenzy, Dragon Talon,
    Whirlwind, ...). skill_ias: IAS from skills (not diminished). weapon_ias: IAS on the weapon
    itself (wereforms: it also speeds up the form). offhand: a second weapon (dual wield), the
    left-arm one; offhand_ias: IAS on it. holy_shield: block with Holy Shield. value (or ias): the
    character's current stat (all item IAS, weapons included), to show where it stands.

    Dual wield (PD2, brain entry dual-wield-attack-rate-uses-faster-weapon): only the weapon with
    the higher own IAS minus WSM counts (the off-hand one on a tie); the other one's WSM and IAS
    do not. The tables are then by the item IAS that counts (value less the other weapon's IAS),
    and out["dual_wield"] says which weapon counts and how much IAS was left out.
    monster_dual: the unit is not a player (a summon drawn as the class, D705.1): two weapons are
    timed by the stock average of their WSMs (monster_dual_wsm, D594.1), not the faster one.
    level: the character's level of the skill (a rewinding skill's hits are its calc1 there);
    targets: for Strafe, the targets in range (1 when not given): its shots are min(calc1,
    max(calc3, targets)) (_use_hits, D726.1).
    """
    k = KINDS.get(norm(kind).replace("_", " "))
    if not k:
        raise ValueError(f"unknown breakpoint kind {str(kind)[:20]!r} (fcr, fhr, fbr or ias)")
    cid = _class(t, char_class)
    try:
        skill_ias = int(skill_ias or 0)
        weapon_ias = int(weapon_ias or 0)
        offhand_ias = int(offhand_ias or 0)
        value = ias if value is None else value
        value = None if value is None else int(value)
    except (TypeError, ValueError):
        raise ValueError("skill_ias, weapon_ias, offhand_ias and the stat value must be whole "
                         "numbers") from None
    if value is not None and not 0 <= value <= 10000:
        raise ValueError("the stat value must be 0-10000")
    if not 0 <= weapon_ias <= 1000:
        raise ValueError("weapon_ias must be 0-1000")
    if not 0 <= offhand_ias <= 1000:
        raise ValueError("offhand_ias must be 0-1000")
    if value is not None and weapon_ias + offhand_ias > value:
        raise ValueError("weapon_ias and offhand_ias are part of the item IAS value, so together "
                         "they cannot be higher")
    recs = anim_records(t)
    notes: list[str] = []
    out: dict = {"class": CLASSES[cid], "kind": k, "stat": STAT[k]}

    w = _weapon(t, weapon) if weapon else None
    w2 = _weapon(t, offhand) if offhand else None
    if offhand and w2 is None:
        notes.append(f"{str(offhand)[:30]} is not a weapon: not dual wielding.")
    if w2 is not None and w is None:
        w, w2 = w2, None
        weapon_ias, offhand_ias = weapon_ias + offhand_ias, 0
    if k == "fbr":
        shield = True                      # blocking needs a shield in the other hand
    if w2 is not None:
        shield = True                      # something in the other hand
    wclass = _wclass(t, cid, w, shield)
    if w is not None:
        out["weapon"] = {"code": w["code"].strip(), "name": _weapon_name(t, w),
                         "wclass": wclass, "speed": _int(w.get("speed", ""))}
    if w2 is not None:
        if k != "ias":
            raise ValueError("a second weapon only matters for attack speed")
        out["offhand"] = {"code": w2["code"].strip(), "name": _weapon_name(t, w2),
                          "wclass": _wclass(t, cid, w2, True), "speed": _int(w2.get("speed", ""))}
        # D2Composit.h:29-45 / D2Composit.cpp:340-372: a claw in each hand is weapon class HT2.
        if wclass == "ht1" and out["offhand"]["wclass"] == "ht1":
            wclass = out["weapon"]["wclass"] = "ht2"
        elif cid == BARBARIAN:
            wclass = out["weapon"]["wclass"] = DUAL_WCLASS.get((wclass, out["offhand"]["wclass"]),
                                                               DUAL_WCLASS_OTHER)
    if w is None and weapon:
        notes.append(f"{str(weapon)[:30]} is not a weapon: unarmed ({wclass}) frames.")

    if k == "ias":
        return _attack(t, cid, out, recs, notes, wclass, w, w2, form, skill, skill_ias,
                       weapon_ias, value, offhand_ias, monster_dual, level, targets)

    mode = {"fcr": CAST, "fhr": GETHIT, "fbr": BLOCK}[k]
    seq_frames = 0
    if k == "fcr" and skill:
        sid, sr = _skill(t, skill)
        out["skill"] = t.skill_name(sid)
        anim = sr.get("anim", "").strip().upper()
        if anim == SEQUENCE:
            if sr.get("seqtrans", "").strip().upper() != CAST:
                raise ValueError(f"{out['skill']} is a sequence FCR does not speed up")
            seq_frames = CAST_SEQUENCE_FRAMES.get(_int(sr.get("seqnum", "")), 0)
            if not seq_frames:
                raise ValueError(f"{out['skill']} uses a cast sequence this tool does not know")
            notes.append(f"{out['skill']} casts through a sequence ({seq_frames} frames, "
                         "D2MOO SequenceTbls.cpp); PD2's dll could change it.")
        elif anim != CAST:
            raise ValueError(f"{out['skill']} does not use the cast animation ({anim or 'none'})")

    if form:
        f = _form(t, form)
        out["form"] = f["name"]
        if seq_frames:
            raise ValueError("cast sequences in a shapeshift form are not covered")
        token, m = f["token"], _mode_token(t, mode)
        wc = _form_wclass(t, f, recs, m)
        while token + m + wc.upper() not in recs and mode in FORM_FALLBACK:
            mode = FORM_FALLBACK[mode]
            m = _mode_token(t, mode)
            wc = _form_wclass(t, f, recs, m)
        if mode != {"fcr": CAST, "fhr": GETHIT, "fbr": BLOCK}[k]:
            raise ValueError(f"{f['name']} has no {out['stat'][7:]} animation (the game uses "
                             f"its {mode} animation instead)")
        wclass = wc
        notes.append("Form frames come from the form's monster animation.")
    else:
        token = _class_token(t, cid)
    name = token + _mode_token(t, mode) + wclass.upper()
    rec = recs.get(name)
    if rec is None:
        raise ValueError(f"{out['class']} has no {mode} animation with {wclass} ({name} "
                         "is not in AnimData.d2)")
    out["anim"] = {"name": name, "frames": rec[0], "speed": rec[1]}
    out["weapon_class"] = wclass

    base = 0
    if k == "fbr":
        base = BLOCK_BASE_HOLY_SHIELD if holy_shield else BLOCK_BASE
        if holy_shield:
            out["holy_shield"] = True
    elif k == "fhr":
        base = HIT_BASE
    if seq_frames:
        bps = _table(k, (seq_frames, rec[1]), base, 0, True)
    else:
        bps = _table(k, rec, base, 0, False)
    out["breakpoints"] = bps
    if value is not None:
        out["current"] = _current(bps, value)
    out["formula"] = _formula(k, base, bool(seq_frames))
    if notes:
        out["notes"] = notes
    return out


def _wclass(t: Tables, cid: int, w: dict | None, shield: bool) -> str:
    """The animation weapon class a class uses with a weapon (CharStats baseWClass unarmed)."""
    if w is None:
        cs = next((r for r in t.extra("CharStats.txt") if norm(r.get("class", "")) == norm(CLASSES[cid])), {})
        wclass = cs.get("baseWClass", "").strip().lower()      # D2Composit.cpp:375-376
        if not wclass:
            raise ValueError("CharStats.txt has no baseWClass for this class")
        return wclass
    # D2Inventory.cpp:2476-2520 INVENTORY_GetWieldType: a barbarian's 1or2handed weapon
    # with something in the other hand is wielded one-handed (wclass); alone, or any
    # 2handed weapon, it is two-handed (2handedwclass, D2Composit.cpp:362-366).
    if cid == BARBARIAN and _int(w.get("1or2handed", "")) == 1:
        two_hand = not shield
    else:
        two_hand = _int(w.get("2handed", "")) == 1
    wclass = (w.get("2handedwclass", "") if two_hand else w.get("wclass", "")).strip().lower()
    if not wclass:
        raise ValueError("that weapon has no weapon class in Weapons.txt")
    return wclass


def faster_weapon(wsm: int, weapon_ias: int, wsm2: int, offhand_ias: int) -> bool:
    """Whether the off-hand (left-arm) weapon is the one that times a player's dual-wield attack.

    PD2 ProjectDiablo+0x2FC0F0 (build d966904eb5022c2e, called in place of the stock average at
    D2Common+0x334AC; brain entry dual-wield-attack-rate-uses-faster-weapon): each weapon scores
    its own stat 68 (minus its WSM) plus its own IAS; the higher one counts, the left one on a tie."""
    return offhand_ias - wsm2 >= weapon_ias - wsm


def _faster_weapon(out: dict, notes: list[str], w: dict, wsm: int, weapon_ias: int, w2: dict,
                   offhand_ias: int, value: int | None) -> tuple:
    """The weapon a dual wielder's attack rate counts, its WSM and its own IAS, and the item IAS
    that counts (value less the other weapon's IAS: PD2 takes both weapons' stats off and puts
    back only the faster one's)."""
    wsm2 = _int(w2.get("speed", ""))
    left = faster_weapon(wsm, weapon_ias, wsm2, offhand_ias)
    left_out = weapon_ias if left else offhand_ias
    out["dual_wield"] = {"counts": "offhand" if left else "weapon",
                         "weapon_score": weapon_ias - wsm, "offhand_score": offhand_ias - wsm2,
                         "ias_left_out": left_out}
    if value is not None:
        value -= left_out
        out["dual_wield"]["ias_counted"] = value
    notes.append("Dual wield: PD2 times the attack by one weapon, the one with the higher own IAS "
                 "minus WSM (the off-hand one on a tie); the other weapon's WSM and IAS do not "
                 "count" + (f", so its {left_out} IAS is left out of the item IAS here"
                            if left_out else "") + ".")
    if left:
        return w2, wsm2, offhand_ias, value
    return w, wsm, weapon_ias, value


def _attack(t: Tables, cid: int, out: dict, recs: dict, notes: list[str], wclass: str,
            w: dict | None, w2: dict | None, form: str | None, skill: str | None,
            skill_ias: int, weapon_ias: int, value: int | None, offhand_ias: int = 0,
            monster_dual: bool = False, level: int | None = None,
            targets: int | None = None) -> dict:
    """IAS: a plain attack or an attack skill, as a person or in a shapeshift form."""
    acts = action_frames(t)
    wsm = _int(w.get("speed", "")) if w else 0
    if w2 is not None and monster_dual:
        wsm2 = _int(w2.get("speed", ""))
        wsm = monster_dual_wsm(wsm, wsm2)
        out["dual_wield"] = {"counts": "average", "wsm": wsm}
        notes.append(f"Dual wield, not a player: the stock average of the two WSMs ({wsm}) times the "
                     "attack, not the faster weapon.")
    elif w2 is not None:
        w, wsm, weapon_ias, value = _faster_weapon(out, notes, w, wsm, weapon_ias, w2,
                                                   offhand_ias, value)
    sid, srow = (None, None)
    if skill:
        sid, srow = _skill(t, skill)
        out["skill"] = t.skill_name(sid)
    f = _form(t, form) if form else (_form_of_skill(t, srow) if srow else None)
    if f is not None:
        out["form"] = f["name"]
    own = own_skill_timing(srow) if srow is not None else None
    if own == "whirlwind":
        return _whirlwind(srow, out, notes, value)
    if own == "charge":
        return _charge(srow, out, notes, wclass, wsm, f, skill_ias, value)
    if own == "held":
        return _held_blades(srow, out, notes, wclass, wsm, f, skill_ias, value)
    if own == "breath":
        return _breath(srow, out, notes, f, value)
    if own == "fixed" and f is None:
        return _fixed_sequence(srow, out, notes, wclass, skill_ias, value)

    # Which animation the attack plays.
    if srow is None:
        mode = ATTACK1
    else:
        mode = (srow.get("anim", "") or "").strip().upper()
        if f is not None and mode == SEQUENCE:
            raise ValueError(f"{out['skill']} cannot be used in a shapeshift form")
        if mode == CAST:
            raise ValueError(f"{out['skill']} uses the cast animation: its speed is faster cast "
                             "rate (kind fcr), not attack speed")
        if mode not in ATTACK_RATE_MODES | SKILL_RATE_MODES:
            raise ValueError(f"{out['skill']} has no attack animation ({mode or 'none'})")
        if mode in SKILL_RATE_MODES and not _int(srow.get("UseAttackRate", "")):
            raise ValueError(f"{out['skill']} does not use the attack rate (Skills.txt "
                             "UseAttackRate is off): IAS does not change its speed")
    rate_add, rate_note = _skill_rate(srow) if srow is not None else (0, None)
    if rate_note:
        notes.append(rate_note)
    if rate_add:
        out["skill_attack_rate"] = rate_add

    seq = None
    if mode == SEQUENCE:
        seqnum = _int(srow.get("seqnum", ""))
        table = ATTACK_SEQUENCES.get(seqnum)
        if table is None:
            raise ValueError(f"{out['skill']} uses attack sequence {seqnum}, which this tool does "
                             "not know (D2MOO SequenceTbls.cpp)")
        seq = table.get(wclass) or table.get("*")
        if seq is None:
            raise ValueError(f"{out['skill']} has no sequence for weapon class {wclass}")

    # Animation record and its speed.
    if f is not None:
        token = f["token"]
        m = _mode_token(t, mode)
        wc = _form_wclass(t, f, recs, m)
        if token + m + wc.upper() not in recs and mode in FORM_FALLBACK:
            mode = FORM_FALLBACK[mode]
            m = _mode_token(t, mode)
            wc = _form_wclass(t, f, recs, m)
        name = token + m + wc.upper()
        bonus = 0
    else:
        token = _class_token(t, cid)
        wc = wclass
        name = token + _mode_token(t, mode) + wc.upper()
        bonus = FRAME_BONUS.get(wc, (0,) * 7)[cid] if mode in BONUS_MODES else 0
    if seq is not None:
        rec = (seq[0], DEFAULT_ANIM_SPEED)
        out["sequence"] = {"frames": seq[0], "hits": seq[1], "speed": DEFAULT_ANIM_SPEED}
    else:
        rec = recs.get(name)
        if rec is None:
            raise ValueError(f"{out['class']} has no {mode} animation with {wc} ({name} "
                             "is not in AnimData.d2)")
        out["anim"] = {"name": name, "frames": rec[0], "speed": rec[1]}
        if bonus:
            out["anim"]["start_frame"] = bonus
    out["weapon_class"] = wc
    speed = rec[1]
    if f is not None:
        speed = _were_speed(t, cid, f, recs, w, wclass, weapon_ias, out, notes)

    # The rolled-back hits.
    rollback = None
    if srow is not None and seq is None:
        rb = ROLLBACK.get(_int(srow.get("srvdofunc", ""), -1))
        if rb is not None:
            pct = rb if isinstance(rb, int) else _int(srow.get(rb, ""))
            hits, how = _use_hits(t, srow, level, targets)
            act = acts.get(name)
            if act is None:
                raise ValueError(f"{name} has no attack frame in AnimData.d2")
            rollback = (pct, hits, act)
            out["rollback"] = {"percent": pct, "hits": hits, "attack_frame": act, **how}

    # The off-hand swing of a plain dual-wield attack (every other attack, PlrMsg.cpp).
    off = None
    if srow is None and f is None and w2 is not None and cid in DUAL_WIELDERS:
        lhs = t.skills.get(LEFT_HAND_SWING) or {}
        om = ASSASSIN_LEFT_HAND_MODE if cid == ASSASSIN else (lhs.get("anim", "") or "").strip().upper()
        oname = token + _mode_token(t, om) + wc.upper()
        orec = recs.get(oname)
        if orec is None:
            raise ValueError(f"{out['class']} has no off-hand swing with {wc} ({oname} is not in "
                             "AnimData.d2)")
        # Units.cpp:2816-2840: S3/S4 start late only while dual wielding, by the same table as A1.
        obonus = FRAME_BONUS.get(wc, (0,) * 7)[cid]
        off = (orec, obonus)
        out["offhand_swing"] = {"mode": om, "anim": {"name": oname, "frames": orec[0], "speed": orec[1]}}

    base = ATTACK_BASE - wsm + skill_ias + rate_add + (SEQUENCE_RATE if seq else 0)

    def frames_at(v: int):
        sp = _rate("ias", v, base) * speed // 100
        if off is not None:
            main = _frames(rec[0], sp, bonus)
            return main, [main, _frames(off[0][0], sp, off[1])]
        if rollback:
            hits = _rollback_hits(sp, rec[0], rollback[2], bonus, rollback[0], rollback[1])
            return hits[1], hits
        if seq is not None:
            total = _frames(rec[0], sp, 0, True)
            return total, (_split(total, seq[1]) if seq[1] > 1 else None)
        return _frames(rec[0], sp, bonus), None

    bps, last = [], None
    for v in range(SCAN_MAX + 1):
        n, per = frames_at(v)
        if (n, per) != last:
            row = {"from": v, "frames": n}
            if per:
                row["per_hit"] = per
            bps.append(row)
            last = (n, per)
        if _rate("ias", v, base) >= ATTACK_CAP:
            break
    for b in bps:
        b["tas"] = _eff(b["from"]) + skill_ias - wsm
    out["breakpoints"] = bps
    if off is not None:
        out["frames_mean"] = ("frames = the main-hand swing; per_hit = [main hand, off hand]: plain "
                              "attacks alternate, every other one is the off-hand's swing")
    elif rollback:
        out["frames_mean"] = ("frames = each middle hit (after the first, before the last); "
                              "per_hit = every hit in order, the last one playing out")
    elif seq is not None:
        out["frames_mean"] = ("frames = the whole sequence" + (
            f" ({seq[1]} hits); per_hit = shared out per hit as PD2's wiki gives them"
            if seq[1] > 1 else ""))

    if srow is None and f is None:
        a2n = token + _mode_token(t, ATTACK2) + wc.upper()
        a2 = recs.get(a2n)
        if a2 and a2 != rec:
            a2b = FRAME_BONUS.get(wc, (0,) * 7)[cid]
            out["a2"] = {"anim": {"name": a2n, "frames": a2[0], "speed": a2[1]},
                         "breakpoints": _table("ias", a2, base, a2b, False)}
        if off is not None:
            notes.append(f"Plain dual-wield attacks alternate hands: every other attack is the "
                         f"off-hand's Left Hand Swing ({out['offhand_swing']['anim']['name']}, game "
                         "code PlrMsg.cpp), at the same attack speed.")
        elif w2 is not None:
            notes.append(f"Only barbarians and assassins dual wield: a {out['class']}'s "
                         "second weapon only sets the speed here.")
    if srow is None:
        notes.append("Plain attack. Give `skill` for Zeal, Fury, Strafe, Fend, Jab, Frenzy, "
                     "Berserk, Double Swing, Double Throw, Dragon Talon, Dragon Tail, Dragon "
                     "Claw, Whirlwind, Leap Attack, Smite, kicks and the like.")
    if seq is None:
        why = WIKI_DIFFERS.get(wc) if f is None else None
        why = why or (WIKI_DIFFERS.get((wc, cid)) if f is None else None)
        if f is not None and wclass == "xbw":
            why = WIKI_DIFFERS["xbw"]
        if why:
            notes.append(why)
    if srow is not None:
        why = WIKI_DIFFERS_SKILL.get(srow.get("skill", "").strip())
        if why:
            notes.append(why)
    if seq is not None and _int(srow.get("seqnum", "")) in PD2_SEQUENCES:
        notes.append("Sequence frames come from PD2's own sequence table in ProjectDiablo.dll.")
    elif seq is not None:
        notes.append("Sequence frames come from the game code (D2MOO SequenceTbls.cpp); PD2's dll "
                     "could change them.")
    if value is not None:
        out["current"] = _current(bps, value)
    out["formula"] = _attack_formula(base, bool(seq), rollback is not None, f is not None)
    if notes:
        out["notes"] = notes
    return out


def _were_speed(t: Tables, cid: int, f: dict, recs: dict, w: dict | None, wclass: str,
                weapon_ias: int, out: dict, notes: list[str]) -> int:
    """Animation speed of a shapeshifted attack (D2Common_11043): the form's neutral frames << 8
    over the weapon's attack speed (19 unarmed), the latter from the person's own A1 animation
    with that weapon, its WSM and its own IAS (ITEMS_GetWeaponAttackSpeed)."""
    nu = recs.get(f["token"] + _mode_token(t, NEUTRAL) + _form_wclass(t, f, recs, _mode_token(t, NEUTRAL)).upper())
    if nu is None:
        raise ValueError(f"{f['name']} has no neutral animation in AnimData.d2")
    if w is None:
        was = UNARMED_WERE_SPEED
        human = None
    else:
        human = _class_token(t, cid) + _mode_token(t, ATTACK1) + wclass.upper()
        hrec = recs.get(human)
        if hrec is None:
            raise ValueError(f"{human} is not in AnimData.d2")
        div = hrec[1] * (100 - _int(w.get("speed", "")) + weapon_ias) // 100
        was = (hrec[0] << 8) // div if div > 0 else 0
    if was <= 0:
        return out.get("anim", {}).get("speed", DEFAULT_ANIM_SPEED)
    speed = (nu[0] << 8) // was
    out["wereform"] = {"neutral_frames": nu[0], "weapon_attack_speed": was,
                       "anim_speed": speed, "human_anim": human, "weapon_ias": weapon_ias}
    notes.append("Wereform: the attack speed also depends on the weapon itself (its WSM and its "
                 "own IAS, `weapon_ias`) through the person's attack animation with it "
                 "(D2Common_11043). Assumes the attack starts from standing; out of a run it is "
                 "timed from the run animation instead.")
    return speed


def _par(row: dict, calc: str) -> int | None:
    """A Skills.txt calc that is a plain number or a ParN, else None."""
    c = (calc or "").strip().strip('"').replace(" ", "")
    if re.fullmatch(r"\d+", c):
        return int(c)
    p = re.fullmatch(r"par(\d)", c, re.I)
    if p is None:
        return None
    return _int(row.get(f"Param{p.group(1)}", ""), 0) or None


def _charge(srow: dict, out: dict, notes: list[str], wclass: str, wsm: int, f: dict | None,
            skill_ias: int, value: int | None) -> dict:
    """PD2's Charge (CHARGE_FUNCS): the frames of the swing that follows the run, per IAS."""
    if f is not None:
        raise ValueError(f"{out['skill']} cannot be used in a shapeshift form")
    seqnum = _int(srow.get("seqnum", ""))
    seq = CHARGE_SEQUENCES.get(seqnum) if (srow.get("anim", "") or "").strip().upper() == SEQUENCE else None
    if seq is None:
        raise ValueError(f"{out['skill']} plays sequence {seqnum or 'none'}, which was not read from PD2's "
                         "code: no frames are given rather than a guess")
    run, swing, event = seq
    first, rest = event - run, run + swing - event   # points to the melee event, points left after it
    add = _int(srow.get(CHARGE_SPEED_PARAM, ""))
    base = ATTACK_BASE - wsm + skill_ias

    def speed_at(v: int) -> int:
        return min(_eff(v) + base + add, CHARGE_SPEED_CAP)

    if speed_at(0) <= 0:
        raise ValueError(f"{out['skill']}: the swing has no speed left with this weapon and skill IAS")
    bps, last = [], None
    for v in range(SCAN_MAX + 1):
        n = -(-(first << 8) // speed_at(v)) - (-(rest << 8) // speed_at(v))
        if n != last:
            bps.append({"from": v, "frames": n, "tas": _eff(v) + skill_ias - wsm})
            last = n
        if speed_at(v) >= CHARGE_SPEED_CAP:
            break
    out["weapon_class"] = wclass
    out["sequence"] = {"frames": swing, "run_frames": run, "event": event, "speed_add": add,
                       "speed_cap": CHARGE_SPEED_CAP}
    out["swing_only"] = True
    out["frames_of"] = "swing"
    out["breakpoints"] = bps
    out["frames_mean"] = ("frames = the swing after the run has reached the target; the run before it is "
                          "not counted (move speed), and the hit lands at the start of the swing. Hits per "
                          "second of a held Charge are the simulator's: this swing plus the run back")
    notes.append(f"{out['skill']} in PD2, read from the game code (ProjectDiablo.dll): the run is not changed "
                 f"by attack speed. When it reaches the target the swing plays, the last {swing} points of the "
                 f"Charge sequence at min(effective IAS + attack rate + {add}, {CHARGE_SPEED_CAP}) per "
                 f"{DEFAULT_ANIM_SPEED} (the {add} is Skills.txt {CHARGE_SPEED_PARAM}); the client starts the "
                 f"count again at the swing's melee event (point {event}), so the swing is the {first} points "
                 f"up to it and the {rest} after it, each rounded up to whole frames: {bps[0]['frames']} "
                 f"frames at {bps[0]['from']} IAS here, {bps[-1]['frames']} at best.")
    notes.append("The hit itself is dealt one frame after the run reaches the target, whatever the attack "
                 "speed, and the server ends its side the frame after that. A held Charge starts again when "
                 "this swing ends (the client repeats it then, D407.3), so attack speed sets the time between "
                 "hits with the run back to the target, which is move speed only: these frames are the "
                 "swing's length, not attacks per second; the simulator gives those.")
    notes.append("PD2's wiki has no Charge row to check this against.")
    if value is not None:
        out["current"] = _current(bps, value)
    out["formula"] = (f"X = increased attack speed; speed = min(120*X/(X+120) + {base} + {add}, "
                      f"{CHARGE_SPEED_CAP}); frames = ceil(256*{first}/speed) + ceil(256*{rest}/speed)")
    out["notes"] = notes
    return out


def charge_held(t: Tables, cls: str, skill: str, swing: int, velocity_pct: int) -> dict:
    """A held Charge on one target (CHARGE_START_FRAMES and the notes above them, D407.3): frames
    per hit = the client's swing + the restart + the run back to the target, for a target the hit
    knocks back and for one it does not move. velocity_pct is stat 67 (100 on a player, plus skills
    and armour). Raises ValueError where the row or the class is not the one read."""
    from fractions import Fraction
    sid, srow = _skill(t, skill)
    if (_int(srow.get("srvstfunc", ""), -1), _int(srow.get("srvdofunc", ""), -1)) != CHARGE_FUNCS:
        raise ValueError(f"{t.skill_name(sid)} does not use PD2's Charge functions")
    if CHARGE_FIRST_TEST is None:
        raise ValueError("when a held Charge starts again is not worked out")
    cid = _class(t, cls)
    run_velocity = _int(t.charstat(cid).get("RunVelocity", ""))
    param = _int(srow.get(CHARGE_RUN_PARAM, ""))
    v = (run_velocity << 8) * (param + max(velocity_pct, CHARGE_VELOCITY_FLOOR)) // 100
    if v <= 0:
        raise ValueError(f"{t.skill_name(sid)}: the run has no speed")
    step = Fraction(v, CHARGE_STEP_UNITS)

    def case(steps: Fraction) -> dict:
        # steps the run needs; a target that has not moved needs none, but no test comes before the
        # first step when CHARGE_FIRST_TEST is -1, and none on the first frame when it is +1
        after = steps + CHARGE_FIRST_TEST if steps else Fraction(max(0, CHARGE_FIRST_TEST))
        frames = swing + after
        return {"run_steps": round(float(steps), 4), "run_frames": round(float(after), 4),
                "frames": round(float(frames), 4), "per_second": round(float(Fraction(25) / frames), 4)}

    # each repeat runs back the knockback: the client's contact separation is the same every time,
    # so the steps average knockback / step (at least one, as a step is under 3 subtiles)
    return {"velocity": v, "velocity_pct": velocity_pct, "run_param": param, "run_velocity": run_velocity,
            "step": round(float(step), 4), "swing": swing, "knockback_subtiles": CHARGE_KNOCKBACK_SUBTILES,
            "knocked_back": case(max(Fraction(1), CHARGE_KNOCKBACK_SUBTILES / step)),
            "not_moved": case(Fraction(0))}


def _held_loop(points: int, event: int, speed: int, gap: int) -> tuple[int | None, int | None]:
    """A held one-event sequence skill whose function rewinds one frame per call (Blade Fury):
    (frames from the cast to the first blade, frames between blades), each None if it never comes.

    The server's own bookkeeping, frame by frame. SUNIT_ScheduleAnimationEvents (SUnit.cpp:1503-1583)
    puts the event on the first frame the animation, `speed` per frame, has reached its point.
    Each call throws a blade if `gap` frames have passed since the last one (Param1), then
    SUNIT_RewindAnimationByFrames(1) (SUnit.cpp:1655-1725) restarts the count one frame short of
    the frames elapsed since the animation began and schedules what lies ahead from there."""
    if speed <= 0:
        return None, None
    count = points << 8

    def ahead(frame: int, index: int, pos: int) -> int | None:
        while pos < count:
            frame += 1
            if index <= event <= pos >> 8:
                return frame
            index = max(index, (pos >> 8) + 1)
            pos += speed
        return None

    due, began, ready, blades = ahead(0, 0, speed), 0, 0, []
    while due is not None and len(blades) < 3:
        if ready < due:
            blades.append(due)
            ready = due + gap - 1
        elapsed = due - began - 1
        began = due - elapsed
        due = ahead(due, elapsed - 1, (elapsed << 8) + speed)
    if not blades:
        return None, None
    if len(blades) < 3 or blades[2] - blades[1] != blades[1] - blades[0]:
        return blades[0], None
    return blades[0], blades[1] - blades[0]


def _held_window(points: int, event: int, speed: int, gap: int, window: int) -> tuple[list[int], int]:
    """One cast of a held one-event skill with no repeat (a monster's Blade Fury, D1034.6): (the frames of its
    blades from the cast, the frame its mode ends). The same bookkeeping as `_held_loop`; an event at or after
    `window` (the state's end) still throws if Param1 allows but no longer rewinds, and the animation then runs
    to its end, the frame where counter + speed reaches its length (`_frames`)."""
    count = points << 8
    if speed <= 0:
        return [], 0

    def ahead(frame: int, index: int, pos: int) -> tuple[int | None, int]:
        """(the frame of the next event or None, that frame or the mode's last)."""
        while True:
            frame += 1
            if index <= event <= pos >> 8:
                return frame, pos
            if pos + speed >= count:
                return None, frame
            index = max(index, (pos >> 8) + 1)
            pos += speed

    due, pos = ahead(0, 0, speed)
    began, ready, blades = 0, 0, []
    while due is not None:
        if ready < due:
            blades.append(due)
            ready = due + gap - 1
        if due >= window:
            return blades, due + max(0, -(-(count - pos) // speed) - 1)
        elapsed = due - began - 1
        began = due - elapsed
        due, pos = ahead(due, elapsed - 1, (elapsed << 8) + speed)
    return blades, pos


def _held_blades(srow: dict, out: dict, notes: list[str], wclass: str, wsm: int, f: dict | None,
                 skill_ias: int, value: int | None) -> dict:
    """PD2's Blade Fury (HELD_DOFUNC): frames between blades while held, and to the first one."""
    if f is not None:
        raise ValueError(f"{out['skill']} cannot be used in a shapeshift form")
    seqnum = _int(srow.get("seqnum", ""))
    seq = HELD_SEQUENCES.get(seqnum) if (srow.get("anim", "") or "").strip().upper() == SEQUENCE else None
    gap = _par(srow, srow.get("prgcalc1", ""))
    if seq is None or not gap or not _int(srow.get("UseAttackRate", "")):
        raise ValueError(f"{out['skill']} is not set up as the code that was read expects (sequence "
                         f"{seqnum or 'none'}, prgcalc1 {srow.get('prgcalc1', '') or 'none'}): no frames "
                         "are given rather than a guess")
    points, event = seq
    rate_add, rate_note = _skill_rate(srow)
    if rate_note:
        notes.append(rate_note)
    if rate_add:
        out["skill_attack_rate"] = rate_add
    base = ATTACK_BASE - wsm + skill_ias + rate_add + SEQUENCE_RATE
    held, start, last = [], [], (None, None)
    for v in range(SCAN_MAX + 1):
        first, every = _held_loop(points, event, _rate("ias", v, base) * DEFAULT_ANIM_SPEED // 100, gap)
        tas = _eff(v) + skill_ias - wsm
        if every != last[1] and every is not None:
            held.append({"from": v, "frames": every, "tas": tas})
        if first != last[0] and first is not None:
            start.append({"from": v, "frames": first, "tas": tas})
        last = (first, every)
        if _rate("ias", v, base) >= ATTACK_CAP:
            break
    if not held:
        raise ValueError(f"{out['skill']}: with this weapon the animation is too slow for the game code's "
                         "hold loop at any IAS, and what it does then is not worked out")
    out["weapon_class"] = wclass
    out["sequence"] = {"frames": points, "event": event, "speed": DEFAULT_ANIM_SPEED}
    out["hit_every_frames"] = held[-1]["frames"]
    out["frames_of"] = "per blade"
    out["breakpoints"] = held
    out["startup"] = {"breakpoints": start}
    out["frames_mean"] = ("frames = between blades while the button is held; startup = frames from the cast "
                          "to the first blade")
    every = held[-1]["frames"]
    notes.append(f"Held, {out['skill']} throws one blade every {every} frames ({FRAMES_PER_SECOND / every:.2f} "
                 f"a second) whatever the attack speed. Read from the game code (ProjectDiablo.dll): it "
                 f"allows a blade only {gap} frames after the last one (Skills.txt prgcalc1) and comes round "
                 "to it every frame while the button is held.")
    notes.append(f"Attack speed only moves the first blade: it leaves {start[0]['frames']} frames after the "
                 f"cast at {start[0]['from']} IAS here and {start[-1]['frames']} at best (`startup`). PD2's "
                 f"sequence for it has {points} frames with the throw at frame {event}.")
    if held[0]["from"] > 0:
        notes.append(f"Under {held[0]['from']} IAS with this weapon the animation is too slow for that loop "
                     "(attack rate under 61); what a held Blade Fury does then is not worked out.")
    notes.append(WIKI_DIFFERS_SKILL.get(srow.get("skill", "").strip(), ""))
    if value is not None:
        if value >= held[0]["from"]:
            out["current"] = _current(held, value)
        else:
            out["current"] = {"value": value, "frames": None, "next": held[0]}
        if start and value >= start[0]["from"]:
            out["startup"]["current"] = _current(start, value)
    out["formula"] = (f"X = increased attack speed; rate = clamp(120*X/(X+120) + {base}, {ATTACK_MIN}, "
                      f"{ATTACK_CAP}); speed = rate * {DEFAULT_ANIM_SPEED} / 100; first blade = "
                      f"ceil({DEFAULT_ANIM_SPEED}*{event}/speed) frames; then one every {gap} frames")
    out["notes"] = [n for n in notes if n]
    return out


def breath_timeline(points: int, event: int, speed: int = SEQUENCE_START_SPEED, packets: tuple = (),
                    first: int = BREATH_STATE_FRAMES, repeat: int = BREATH_REPEAT_FRAMES,
                    horizon: int = 250) -> dict:
    """The server's frames of a player's breath (Inferno, Arctic Blast) cast on frame 0: the frames with a
    missile line, the frame state 12 ends and the frame the mode ends. `packets` are the frames a repeat
    packet of the held skill comes on (D966.2).

    Each plan steps one frame a step (PD2's planner 1037A540 and rewind 1037A830): the event comes on the first
    frame the position has reached its point, the mode's end one frame after the last step. A rewind on frame F
    makes e = F - began - 1, moves the start one frame on and plans again from point e - 1, position
    (e << 8) + speed. A repeat packet restarts the sequence from point 0 (6FC98840), moves the state's end to
    F + `repeat`, fires a line at once and rewinds. The state ends first in its frame (its event is older), and
    then the attack event does nothing (unit flag 0x40, 6FC62290, 6FC99170). Where a packet and an event fall on
    one frame the packet is taken first here (not read, D966.4)."""
    count = points << 8

    def plan(frame: int, index: int, pos: int) -> tuple[int | None, int]:
        due = None
        while pos < count:
            frame += 1
            if due is None and index <= event <= pos >> 8:
                due = frame
            index = max(index, (pos >> 8) + 1)
            pos += speed
        return due, frame + 1

    began, (due, end) = 0, plan(0, 0, speed)
    state_end, on, lines, packets = first, True, [], set(packets)

    def rewind(f: int) -> tuple[int, tuple]:
        e = f - began - 1
        return f - e, plan(f, e - 1, (e << 8) + speed)

    for f in range(1, horizon):
        if on and f >= state_end:
            on = False
        if f in packets and on:
            began, (due, end) = f, plan(f, 0, speed)
            state_end = f + repeat
            lines.append(f)
            began, (due, end) = rewind(f)
        elif due == f and on:
            lines.append(f)
            began, (due, end) = rewind(f)
        if f == end:
            return {"lines": lines, "state_end": state_end, "end": f}
    return {"lines": lines, "state_end": state_end, "end": None}


def breath_repeat_frames(seqinput: int, speed: int = SEQUENCE_START_SPEED) -> int:
    """Game frames between the client's repeats of a held breath: from its rewind to point
    BREATH_CLIENT_REWIND_POINT until its sequence reaches Skills.txt seqinput (D2Client 6FB54C50), when the held
    handler, which runs before the game step in each pass of the client loop, starts it again (D966.3)."""
    return -(-((seqinput - BREATH_CLIENT_REWIND_POINT) << 8) // speed)


def _breath(srow: dict, out: dict, notes: list[str], f: dict | None, value: int | None) -> dict:
    """Inferno and Arctic Blast (BREATH_FUNCS): frames to the first missile line, frames between lines while the
    button is held, and what a tap gives; no speed stat changes any of it (D966.1)."""
    if f is not None:
        raise ValueError(f"{out['skill']} cannot be used in a shapeshift form")
    seqnum = _int(srow.get("seqnum", ""))
    seq = BREATH_SEQUENCES.get(seqnum) if (srow.get("anim", "") or "").strip().upper() == SEQUENCE else None
    seqinput = _int(srow.get("seqinput", ""))
    if (seq is None or _int(srow.get("UseAttackRate", "")) or not _int(srow.get("repeat", ""))
            or (srow.get("seqtrans", "") or "").strip().upper() == CAST or not 0 < seqinput < seq[0]
            or seqinput <= BREATH_CLIENT_REWIND_POINT):
        raise ValueError(f"{out['skill']} is not set up as the code that was read expects (sequence "
                         f"{seqnum or 'none'}, seqinput {srow.get('seqinput', '') or 'none'}): no frames are given "
                         "rather than a guess")
    points, event = seq
    speed = SEQUENCE_START_SPEED
    tap = breath_timeline(points, event, speed)
    every = breath_repeat_frames(seqinput, speed)
    first = tap["lines"][0]
    out["sequence"] = {"points": points, "event": event, "speed": speed, "seqinput": seqinput}
    out["ias_independent"] = True
    out["hit_every_frames"] = every
    out["frames_of"] = "per line"
    out["breakpoints"] = [{"from": 0, "frames": every}]
    out["startup"] = {"breakpoints": [{"from": 0, "frames": first}]}
    out["tap"] = {"lines": len(tap["lines"]), "first": first, "last": tap["lines"][-1], "ends": tap["end"]}
    out["frames_mean"] = ("frames = between missile lines while the button is held; startup = frames from the "
                          "cast to the first line; tap = a cast let go at once")
    if value is not None:
        out["current"] = {"value": value, "frames": every}
        out["startup"]["current"] = {"value": value, "frames": first}
    notes.append(f"No speed stat changes {out['skill']}: its sequence ({seqnum}, PD2's own, {points} points with the "
                 f"event on point {event}) runs at {speed}, one point a frame, whatever the faster cast rate, attack "
                 "speed or aura (D2Common 6FD82820, 6FD8358C).")
    notes.append(f"The first line of missiles leaves {first} frames after the cast. Held, the client casts it "
                 f"again every {every} frames ({FRAMES_PER_SECOND / every:.1f} a second), and each repeat fires one "
                 "line at once and starts the sequence again (ProjectDiablo.dll 103B5090, D2Client 6FB241EE).")
    notes.append(f"Let go at once, it fires a line on every frame from {first} to {tap['lines'][-1]} "
                 f"({len(tap['lines'])} lines) and ends {tap['end']} frames after the cast, when the inferno state "
                 f"of {BREATH_STATE_FRAMES} frames is over (D2Game 6FC643F0, 6FC62290).")
    out["formula"] = (f"speed = {speed} (no stat); first line = ceil({event}*256/speed) frames; held: a line every "
                      f"ceil((seqinput {seqinput} - {BREATH_CLIENT_REWIND_POINT})*256/speed) frames")
    out["notes"] = notes
    return out


def _fixed_sequence(srow: dict, out: dict, notes: list[str], wclass: str, skill_ias: int,
                    value: int | None) -> dict:
    """A sequence skill without UseAttackRate (Leap, Leap Attack): the sequence runs at 256, so the same
    frames at any item IAS, aura attack rate (the skill IAS) or slow (D968.1)."""
    seqnum = _int(srow.get("seqnum", ""))
    table = FIXED_SEQUENCES[seqnum]
    points = table.get(wclass) or table.get("*")
    speed = DEFAULT_ANIM_SPEED
    frames = _frames(points, speed, 0, True)
    out["sequence"] = {"frames": frames, "points": points, "speed": speed}
    out["ias_independent"] = True
    notes.append(f"{out['skill']} is not changed by any speed stat: Skills.txt gives it no UseAttackRate, so "
                 f"its sequence ({seqnum}, {points} points) runs at one point a frame, {frames} frames with any "
                 "item attack speed, aura attack rate (Fanaticism, Frenzy) or slow. The game works out the other "
                 "animation rate for it, but that rate never reaches a sequence (D2Common 6FD8358C, 6FD82460).")
    out["breakpoints"] = [{"from": 0, "frames": frames}]
    if value is not None:
        out["current"] = {"value": value, "frames": frames}
    out["formula"] = f"speed = {speed} (no stat); frames = ceil({points}*256/speed)"
    out["notes"] = notes
    return out


def _whirlwind(srow: dict, out: dict, notes: list[str], value: int | None) -> dict:
    delay = _int(srow.get("Param3", ""))
    out["hit_every_frames"] = delay
    notes.append(f"Whirlwind is not changed by attack speed in PD2 (Skills.txt UseAttackRate is "
                 f"off): it hits every {delay} frames (Skills.txt Param3, \"damage frame delay\"); "
                 "dual wielding, both weapons hit each time (PD2 wiki, Breakpoints). The S14 "
                 "patch notes made two-handed weapons 6 frames like one-handed.")
    out["breakpoints"] = [{"from": 0, "frames": delay}]
    if value is not None:
        out["current"] = {"value": value, "frames": delay}
    out["notes"] = notes
    return out


def _form_wclass(t: Tables, f: dict, recs: dict, mode_token: str) -> str:
    """The form's weapon class: MonStats2.txt `BaseW` (D2Composit.cpp:376-397), or the only
    AnimData row of the form for that mode when MonStats2.txt is not in the folder."""
    ex = f.get("monstatsex")
    for r in t.extra("MonStats2.txt"):
        if r.get("Id", "").strip() == ex and r.get("BaseW", "").strip():
            return r["BaseW"].strip().lower()
    prefix = f["token"] + mode_token
    rows = sorted(n[len(prefix):] for n in recs if n.startswith(prefix) and len(n) == len(prefix) + 3)
    return rows[0].lower() if len(rows) == 1 else "hth"


def _formula(k: str, base: int, sequence: bool) -> str:
    e = "120*X/(X+120)"
    if k == "fcr":
        rate = f"min(100+{e}, 175)"
    else:
        rate = f"{base}+{e}"
    frames = "ceil(256*frames/speed)" if sequence else "ceil(256*(frames-start)/speed) - 1"
    return f"X = {STAT[k]}; speed = ({rate}) * anim speed / 100; frames = {frames}"


def _attack_formula(base: int, sequence: bool, rollback: bool, were: bool) -> str:
    rate = f"clamp(120*X/(X+120) + {base}, 15, 175)"
    anim = "wereform speed" if were else "anim speed"
    if sequence:
        frames = "ceil(256*sequence frames/speed)"
    elif rollback:
        frames = ("hits before the last: ceil(256*(attack frame - rewound frame)/speed); last: "
                  "ceil(256*(frames - rewound frame)/speed) - 1")
    else:
        frames = "ceil(256*(frames-start)/speed) - 1"
    return f"X = increased attack speed; speed = {rate} * {anim} / 100; frames = {frames}"


# ---- mercenaries -------------------------------------------------------------------------
# A hireling is a monster. Hireling.txt `Class` is its MonStats.txt class id (the row, D1257.1), whose `Code` is the
# animation token and whose MonStatsEx row in MonStats2.txt gives the weapon class (`BaseW`). Its
# speeds use the player's rates (FCR 100 + eFCR capped 175, FHR 50 + eFHR, IAS 100 + eIAS + skill
# IAS - WSM clamped 15..175) and no start-frame bonus (Units.cpp:2816-2840 gives that to players
# only). PD2 gives each merc one table for every weapon, IAS by Total Attack Speed (wiki
# Breakpoints, revision 2026-10-01: its FCR, FHR and IAS mercenary rows). This reproduces every one
# of those rows from AnimData.d2 except Act 4's, whose animations are not in the file (checked
# 2026-11-21, pd2save/tests/test_merc_breakpoints.py).
MERC_SOURCE = "PD2 wiki Breakpoints (revision 2026-10-01), mercenary rows"
# Act 5 Barbarian: the wiki's one IAS row and Amazon Basin's (Barbarian (mercenary), oldid 70457,
# "Attack", one table for one- and two-handed swords) are both the 16-frame 2HS attack
# (0AA12HS/0AA22HS); the 17-frame 1HS records (0AA11HS/0AA21HS) give neither, so 2HS counts.
MERC_WCLASS = {5: "2hs"}
# Act 4 Ascendant (minion5throne, token XX): its XX records give neither of the wiki's rows (XXGHHTH
# 9 frames at 0 FHR, the wiki 13), so PD2 plays animations that are not in AnimData.d2. Its rows
# are the wiki's, as {first stat value: frames}; it has no attack row (wiki: Act 3 and 4 mercs cast
# instead of attacking).
MERC_WIKI = {
    4: {"fcr": ((0, 15), (9, 14), (18, 13), (30, 12), (48, 11), (75, 10), (125, 9)),
        "fhr": ((0, 13), (3, 12), (7, 11), (13, 10), (20, 9), (32, 8), (48, 7), (75, 6), (120, 5),
                (280, 4))},
}
MERC_NOTES = {
    (3, "ias"): "PD2's wiki gives no Act 3 attack row (Iron Wolves cast instead of attacking); these "
                "frames are AnimData.d2's IWA11HS alone, not checked against a table.",
}


def merc_breakpoints(t: Tables, hire_class: int, act: int, kind: str, value: int = 0,
                     weapon: str | None = None, skill_ias: int = 0) -> dict:
    """Frames per stat value for a mercenary (Hireling.txt `Class` hire_class, act `act`).

    kind: fcr | fhr | ias. value: its item stat (IAS: all item IAS, the weapon's own included).
    weapon: its weapon's code (IAS: the weapon's speed counts). skill_ias: IAS from skills.
    Returns the same shape as breakpoints(): breakpoints [{from, frames}] by item stat value,
    current {value, frames, next}, anim, notes; or `none` with the reason when the merc has no
    such animation (that stat does nothing for it)."""
    k = KINDS.get(norm(kind).replace("_", " "))
    if k not in ("fcr", "fhr", "ias"):
        raise ValueError("mercenary breakpoints are fcr, fhr or ias")
    value, skill_ias = max(0, int(value or 0)), int(skill_ias or 0)
    out: dict = {"kind": k, "stat": STAT[k], "act": act, "source": MERC_SOURCE}
    notes: list[str] = []
    if MERC_NOTES.get((act, k)):
        notes.append(MERC_NOTES[(act, k)])
    wiki = MERC_WIKI.get(act)
    if wiki is not None:
        if k not in wiki:
            out["none"] = "does nothing: it casts instead of attacking (PD2 wiki)"
            return out
        bps = [{"from": v, "frames": n} for v, n in wiki[k]]
        notes.append("Frames from PD2's wiki table: this mercenary's animations are not in "
                     "AnimData.d2.")
    else:
        ms = _hire_row(t, hire_class)
        if ms is None:
            raise ValueError(f"no MonStats.txt row for hireling class {hire_class}")
        ex = t._index("MonStats2.txt", "Id").get(ms.get("MonStatsEx", "").strip().lower()) or {}
        token = ms.get("Code", "").strip().upper()
        wclass = MERC_WCLASS.get(act) or ex.get("BaseW", "").strip().lower() or "hth"
        mode = {"fcr": CAST, "fhr": GETHIT, "ias": ATTACK1}[k]
        name = token + _mode_token(t, mode) + wclass.upper()
        rec = anim_records(t).get(name)
        # MonStats2.txt m<mode> = the monster has that mode (Act 5's mGH is off: no hit recovery,
        # though AnimData.d2 holds 0AGH records)
        if ex.get("m" + mode, "").strip() != "1":
            rec = None
        if rec is None:
            what = {"fcr": "cast", "fhr": "hit recovery", "ias": "attack"}[k]
            out["none"] = f"does nothing: no {what} animation (MonStats2.txt m{mode}, AnimData.d2 {name})"
            return out
        out["anim"] = {"name": name, "frames": rec[0], "speed": rec[1]}
        out["weapon_class"] = wclass
        if k == "ias":
            w = _weapon(t, weapon) if weapon else None
            wsm = _int(w.get("speed", "")) if w else 0
            out["wsm"] = wsm
            bps = _table("ias", rec, ATTACK_BASE - wsm + skill_ias, 0, False)
            for b in bps:
                b["tas"] = _eff(b["from"]) + skill_ias - wsm
        else:
            bps = _table(k, rec, HIT_BASE if k == "fhr" else 0, 0, False)
    out["breakpoints"] = bps
    out["current"] = _current(bps, value)
    if notes:
        out["notes"] = notes
    return out


# ---- mercenary attack skills (Forge #292, D292.1) -----------------------------------------
# D2MOO D2Monsters.h:44-59 MONMODE_*: the monster mode numbers of Hireling.txt `Mode<n>` (the mode
# the hireling AI plays the skill in).
MON_MODES = ("DT", "NU", "WL", "GH", "A1", "A2", "BL", "SC", "S1", "S2", "S3", "S4", "DD", "KB", "SQ", "RN")
# The skills this card covers, by Skills.txt `skill` (internal name): the Act 2 merc's Jab, the Act 1
# merc's Strafe, the Act 5 merc's Bash and Whirlwind (its Hireling.txt row names MonWhirlwind).
MERC_SKILL_SPEEDS = ("Jab", "Strafe", "Bash", "MonWhirlwind")
# Tables these frames were checked against, by internal name. Jab: PD2's wiki Breakpoints (revision
# 2026-10-01), "Multi-Hit Skills", Act 2 Merc Desert Guard, Jab hit 1 and hit 2 by TAS; its whole
# sequence also equals Amazon Basin's Desert Mercenary page (oldid 70413), "Jab", Total column. Bash:
# Amazon Basin's Barbarian (mercenary) page (oldid 70457), "Bash and Stun", Total column by EIAS.
# PD2's wiki leaves the merc's Strafe row empty ("?") and has no Bash or Whirlwind row.
MERC_SKILL_CHECKED = {
    "Jab": "PD2 wiki Breakpoints (revision 2026-10-01), Act 2 merc Jab per hit; Amazon Basin "
           "Desert Mercenary (oldid 70413), Jab total",
    "Bash": "Amazon Basin Barbarian (mercenary) (oldid 70457), Bash and Stun total",
}
FRAMES_PER_SECOND = 25   # the game's frames (as skillinfo.FRAMES_PER_SECOND)
# Whirlwind's strikes are read from the game code, not from a table (D351.1).
MERC_WHIRLWIND_SOURCE = ("worked out from the game code (ProjectDiablo.dll S14, D2Game.dll 1.13c, D2MOO) and "
                         "Skills.txt / MonSeq.txt")
MERC_SKILL_UNCHECKED = "not checked against any table: PD2's wiki and Amazon Basin give no row for it"


def _merc_skill_mode(t: Tables, hire_class: int, name: str) -> int | None:
    for r in t.extra("Hireling.txt"):
        if _int(r.get("Class", "")) != hire_class:
            continue
        for n in range(1, 7):
            if r.get(f"Skill{n}", "").strip() == name:
                return _int(r.get(f"Mode{n}", ""), -1)
    return None


def _hire_row(t: Tables, hire_class: int) -> dict | None:
    """The MonStats.txt row of a hireling: Hireling.txt `Class` is a class id, the row number without the
    "Expansion" divider, not hcIdx (D1257.1)."""
    return t.monster_by_class(int(hire_class))


def _mon_sequence(t: Tables, hire_class: int, name: str) -> tuple[str, int, int] | None:
    """The MonSeq.txt sequence a hireling plays a skill in: MonStats.txt Skill<n> / Sk<n>mode
    names it; its frames are the rows of that sequence and its hits the rows with `event` 1."""
    ms = _hire_row(t, hire_class) or {}
    seqname = None
    for n in range(1, 9):
        if ms.get(f"Skill{n}", "").strip() == name:
            seqname = ms.get(f"Sk{n}mode", "").strip()
            break
    if not seqname:
        return None
    rows = [r for r in t.extra("MonSeq.txt") if r.get("sequence", "").strip() == seqname]
    if not rows:
        return None
    return seqname, len(rows), sum(1 for r in rows if _int(r.get("event", "")) == 1)


def _mon_whirlwind_period(t: Tables, seqname: str, srow: dict) -> int | None:
    """Game frames between a monster's (mercenary's) Whirlwind strikes in PD2, or None (D351.1).

    The monster's sequence runs its skill at each row with `event` 1 (D2Game 6FC96F20 =
    D2MOO MONSTERMODE_UpdateSequence), and the Whirlwind code puts a monster's sequence back to
    row 0 at every strike (D2Game 6FC48CCF-6FC48CD7 = SKILLS_SrvDo076_Whirlwind,
    UNITS_SetAnimationFrame(pUnit, 0)); the sequence then steps one row in the same frame, so
    the first event row is reached again that many frames later (row 3: every 3 frames). PD2
    replaces the stock count of strikes (a monster's 50% roll) with its own for every kind of
    unit (ProjectDiablo.dll 1036C780, called from D2Game 6FC48CE4): no strike until Skills.txt
    Param3 frames after the last one, else one, or two with a melee weapon in each hand."""
    rows = [r for r in t.extra("MonSeq.txt") if r.get("sequence", "").strip() == seqname]
    first = next((i for i, r in enumerate(rows) if _int(r.get("event", "")) == 1), 0)
    if _int(srow.get("srvdofunc", ""), -1) != WHIRLWIND_DOFUNC or first <= 0:
        return None
    delay = max(1, _int(srow.get("Param3", "")))
    return first * -(-delay // first)


def merc_skill_breakpoints(t: Tables, hire_class: int, act: int, skill: str, value: int = 0,
                           weapon: str | None = None, skill_ias: int = 0,
                           level: int | None = None, dual: bool = False,
                           targets: int | None = None) -> dict:
    """IAS frames of one of a mercenary's attack skills (MERC_SKILL_SPEEDS), the same shape as
    merc_breakpoints (breakpoints by item IAS, each with its TAS; current; anim or sequence; notes);
    `per_hit` on each row for a skill with several hits; `none` when IAS does not change it.
    Whirlwind then carries `hit_every_frames` and `strikes` (2 with `dual`: a melee weapon in each
    hand), from the game code (D351.1).

    The skill plays in the monster mode Hireling.txt gives it (Mode<n>). A1/A2 always use the
    attack rate; a sequence (SQ) only for a skill with Skills.txt UseAttackRate (D2MOO Units.cpp
    UNITS_CanAnimModeUseAttackRate, gaMonModesAnimModulatorsExpansion). The rate is the player's
    (100 + eIAS + skill IAS - WSM, clamped 15..175) without the player's sequence -30
    (Units.cpp UNITS_UpdateAttackAnimRateAndVelocity: `!pUnit->dwUnitType`, players only) and
    without a start-frame bonus (players only, Units.cpp:2816-2840)."""
    sid, srow = _skill(t, skill)
    name = srow.get("skill", "").strip()
    if name not in MERC_SKILL_SPEEDS:
        raise ValueError(f"mercenary skill frames cover {', '.join(MERC_SKILL_SPEEDS)}, not {name}")
    value, skill_ias = max(0, int(value or 0)), int(skill_ias or 0)
    out: dict = {"kind": "ias", "stat": STAT["ias"], "act": act, "skill": t.skill_name(sid),
                 "source": MERC_SKILL_CHECKED.get(name, "worked out from the game files")}
    notes: list[str] = []
    if name not in MERC_SKILL_CHECKED:
        notes.append(f"{t.skill_name(sid)}: {MERC_SKILL_UNCHECKED}.")
    mode_n = _merc_skill_mode(t, hire_class, name)
    if mode_n is None or not 0 <= mode_n < len(MON_MODES):
        raise ValueError(f"{t.skill_name(sid)} is not a skill of this mercenary (Hireling.txt)")
    mode = MON_MODES[mode_n]
    out["mode"] = mode
    w = _weapon(t, weapon) if weapon else None
    wsm = _int(w.get("speed", "")) if w else 0
    out["wsm"] = wsm
    rate_add, rate_note = _skill_rate(srow)
    if rate_note:
        notes.append(rate_note)
    if rate_add:
        out["skill_attack_rate"] = rate_add
    base = ATTACK_BASE - wsm + skill_ias + rate_add

    if mode == SEQUENCE:
        seq = _mon_sequence(t, hire_class, name)
        if seq is None:
            raise ValueError(f"no MonSeq.txt sequence for the mercenary's {t.skill_name(sid)}")
        seqname, frames, hits = seq
        out["sequence"] = {"name": seqname, "frames": frames, "hits": hits, "speed": DEFAULT_ANIM_SPEED}
        if not _int(srow.get("UseAttackRate", "")):
            out["none"] = ("does nothing: IAS does not change it (Skills.txt UseAttackRate is off, and "
                           "a monster's sequence uses the attack rate only for a skill with it)")
            every = _mon_whirlwind_period(t, seqname, srow)
            if every:
                out["hit_every_frames"] = every
                out["strikes"] = 2 if dual else 1
                out["source"] = MERC_WHIRLWIND_SOURCE
                notes.append(
                    f"It strikes every {every} frames while it whirls ({FRAMES_PER_SECOND / every:.1f} times a "
                    "second), twice each time with a melee weapon in each hand. PD2's Whirlwind code waits "
                    f"Skills.txt Param3 ({_int(srow.get('Param3', ''))}) frames between strikes for a mercenary "
                    f"as for a player, and the mercenary's sequence {seqname} (MonSeq.txt) reaches its hit "
                    f"event every {every} frames, because the game rewinds it at each strike. Vanilla's 50% "
                    "roll per event is gone. Read from the game code (ProjectDiablo.dll, D2Game.dll, D2MOO). "
                    "Each strike is at one monster in reach and still rolls to hit.")
            else:
                notes.append(f"Its sequence {seqname} (MonSeq.txt) is {frames} frames with {hits} hit "
                             "events at a fixed speed; how often it strikes is not worked out.")
            out["notes"] = notes
            return out

        def frames_at(v: int):
            sp = _rate("ias", v, base) * DEFAULT_ANIM_SPEED // 100
            total = _frames(frames, sp, 0, True)
            return total, (_split(total, hits) if hits > 1 else None)
        out["frames_mean"] = ("frames = the whole sequence" + (
            f" ({hits} hits); per_hit = shared out per hit as PD2's wiki gives them" if hits > 1 else ""))
    else:
        if mode not in (ATTACK1, ATTACK2):
            raise ValueError(f"the mercenary's {t.skill_name(sid)} plays in mode {mode}, not an attack")
        ms = _hire_row(t, hire_class) or {}
        ex = t._index("MonStats2.txt", "Id").get(ms.get("MonStatsEx", "").strip().lower()) or {}
        wclass = MERC_WCLASS.get(act) or ex.get("BaseW", "").strip().lower() or "hth"
        anim = ms.get("Code", "").strip().upper() + _mode_token(t, mode) + wclass.upper()
        rec = anim_records(t).get(anim)
        if rec is None or ex.get("m" + mode, "").strip() != "1":
            raise ValueError(f"the mercenary has no {mode} animation ({anim})")
        out["anim"] = {"name": anim, "frames": rec[0], "speed": rec[1]}
        out["weapon_class"] = wclass
        rollback = None
        rb = ROLLBACK.get(_int(srow.get("srvdofunc", ""), -1))
        if rb is not None:
            pct = rb if isinstance(rb, int) else _int(srow.get(rb, ""))
            # calc1 at the merc's level of the skill; Strafe min(calc1, max(calc3, targets)) (D726.1)
            hits, how = _use_hits(t, srow, level, targets)
            act_frame = action_frames(t).get(anim)
            if act_frame is None:
                raise ValueError(f"{anim} has no attack frame in AnimData.d2")
            rollback = (pct, hits, act_frame)
            out["rollback"] = {"percent": pct, "hits": hits, "attack_frame": act_frame, **how}
            out["frames_mean"] = ("frames = the whole attack (every hit); per_hit = every hit in "
                                  "order, the last one playing out")

        def frames_at(v: int):
            sp = _rate("ias", v, base) * rec[1] // 100
            if rollback:
                per = _rollback_hits(sp, rec[0], rollback[2], 0, rollback[0], rollback[1])
                return sum(per), per
            return _frames(rec[0], sp, 0), None

    bps, last = [], None
    for v in range(SCAN_MAX + 1):
        n, per = frames_at(v)
        if (n, per) != last:
            row = {"from": v, "frames": n, "tas": _eff(v) + skill_ias - wsm + rate_add}
            if per:
                row["per_hit"] = per
            bps.append(row)
            last = (n, per)
        if _rate("ias", v, base) >= ATTACK_CAP:
            break
    out["breakpoints"] = bps
    out["current"] = _current(bps, value)
    if notes:
        out["notes"] = notes
    return out


# ---- a monster drawn as a player: the Shadows (Forge card #417, D417.2) --------------------------
# Read 2026-11-22 in ProjectDiablo.dll (sha256 e7eec256...e903b) with the stock 1.13c D2Common.dll
# and D2Game.dll (the standing copy, D422.1). A unit wearing a States.txt state of gfxtype 2 is drawn
# as the player class `gfxclass` (D2Common #10350, 6FDA01E0): a monster's mode becomes the player
# mode of the same name (table 6FDE30D8), except that a monster drawn as the Assassin plays the
# player's KK (kick) for its A1 (6FDA02EC). The speed code (#10819, 6FD83110) then works on that
# class and mode, so the rates are a player's: A1 A2 TH KK at the attack rate, S1-S4 and SQ at it
# with Skills.txt UseAttackRate, SC at the cast rate. Its -30 for a sequence is a player's only
# (6FD834CD tests the unit's own type and mode), and a monster's sequence is its MonSeq.txt one
# (6FD7E840 keys the sequence on the unit's own type). PD2 patches none of these.
DISGUISED_A1 = {ASSASSIN: "KK"}
OTHER_RATE = 100   # STAT_OTHER_ANIMRATE: a mode that uses neither rate (D292.1 took a monster's as 100)


def monster_skill_mode(t: Tables, mon: dict, sid: int) -> tuple[str, str | None, str]:
    """(the monster mode a skill plays in, its MonSeq.txt sequence or None, where that is from).

    MonStats.txt Sk<n>mode for a skill in the monster's Skill<n> (D2Common's parser 6FDA4130: a
    code of up to three letters that is a MonMode other than SQ is that mode; anything else is SQ
    with the MonSeq.txt sequence of that name; D2Game 6FCD01F9 sets it on the skill at the
    monster's creation), else Skills.txt monanim (SKILLS_AddSkill, D2Common 6FDA27E8: a monster's
    new skill takes monanim, a player's anim). The AI passes the skill's mode on when it uses it
    (D2Game 6FCC6B50 for the Shadow Master, PD2's 10360499 for the Shadow Warrior, both to the stock
    6FD12380)."""
    row = t.skills.get(sid) or {}
    name = row.get("skill", "").strip()
    for n in range(1, 9):
        if name and mon.get(f"Skill{n}", "").strip() == name:
            m = mon.get(f"Sk{n}mode", "").strip()
            if len(m) <= 3 and m.upper() in MON_MODES and m.upper() != SEQUENCE:
                return m.upper(), None, f"MonStats.txt Sk{n}mode"
            return SEQUENCE, m, f"MonStats.txt Sk{n}mode"
    return row.get("monanim", "").strip().upper(), None, "Skills.txt monanim"


def disguised_mode(cid: int, mode: str) -> str:
    """The player mode a monster drawn as class `cid` plays for its monster mode (D2Common 6FDA02EC)."""
    return DISGUISED_A1.get(cid, mode) if mode == ATTACK1 else mode


def monster_dual_wsm(wsm: int, wsm2: int) -> int:
    """The WSM that times a unit that is not a player with a weapon in each arm: the stock average
    of the two weapons' stat 68 (minus their WSM), halved as C does, toward zero (PD2's dual-wield
    rate keeps the stock for any unit but a player: rate + (right + left) / 2 - right, C signed
    division, ProjectDiablo+0x2FC1A5, build d966904eb5022c2e; brain entry
    dual-wield-attack-rate-uses-faster-weapon, D594.1). A player's pick is faster_weapon (D519.1)."""
    s = -(wsm + wsm2)              # the two weapons' stat 68
    half = abs(s) // 2 * (1 if s >= 0 else -1)
    return -half


def disguised_frames(t: Tables, cid: int, mode: str, sequence: str | None, srow: dict,
                     weapon: str | None, offhand: str | None = None, skill_ias: int = 0,
                     most_hits: int = 0) -> dict:
    """Frames of one use of a skill by a monster drawn as player class `cid`, in monster mode
    `mode` (monster_skill_mode), with no item IAS: {"frames", "per_hit" (a rewinding skill),
    "player_mode" or "sequence", "rate"}. The weapon class and the attack rate are a player's
    with those weapons (two weapons: the stock average of their WSMs, monster_dual_wsm); no start frame (the
    Assassin has none). `most_hits`: the hits a rewinding skill makes at the user's level of it."""
    w = _weapon(t, weapon) if weapon else None
    w2 = _weapon(t, offhand) if offhand else None
    wclass = _wclass(t, cid, w, w2 is not None)
    wsm = _int(w.get("speed", "")) if w else 0
    if w2 is not None:
        if wclass == "ht1" and _wclass(t, cid, w2, True) == "ht1":
            wclass = "ht2"
        wsm = monster_dual_wsm(wsm, _int(w2.get("speed", "")))
    rate_add, _ = _skill_rate(srow)
    attack = _rate("ias", 0, ATTACK_BASE - wsm + skill_ias + rate_add)
    use_ar = bool(_int(srow.get("UseAttackRate", "")))
    if mode == SEQUENCE:
        rows = [r for r in t.extra("MonSeq.txt") if r.get("sequence", "").strip() == (sequence or "")]
        if not rows:
            raise ValueError(f"no MonSeq.txt sequence {str(sequence)[:40]!r}")
        rate = attack if use_ar else OTHER_RATE
        return {"sequence": sequence, "rows": len(rows), "rate": rate,
                "events": sum(1 for r in rows if _int(r.get("event", "")) == 1),
                "frames": _frames(len(rows), rate * DEFAULT_ANIM_SPEED // 100, 0, True)}
    if mode not in MON_MODES:
        raise ValueError(f"its mode {mode or 'none'} is not a monster mode")
    pm = disguised_mode(cid, mode)
    name = _class_token(t, cid) + _mode_token(t, pm) + wclass.upper()
    rec = anim_records(t).get(name)
    if rec is None:
        raise ValueError(f"{name} is not in AnimData.d2")
    if pm in ATTACK_RATE_MODES or (pm in SKILL_RATE_MODES and use_ar):
        rate = attack
    elif pm == CAST:
        rate = CAST_BASE
    else:
        rate = OTHER_RATE
    sp = rate * rec[1] // 100
    out = {"player_mode": pm, "anim": name, "rate": rate}
    rb = ROLLBACK.get(_int(srow.get("srvdofunc", ""), -1))
    if rb is not None:
        pct = rb if isinstance(rb, int) else _int(srow.get(rb, ""))
        act = action_frames(t).get(name)
        if act is None:
            raise ValueError(f"{name} has no attack frame in AnimData.d2")
        per = _rollback_hits(sp, rec[0], act, 0, pct, max(_max_hits(t, srow) or 3, 2))
        if 0 < most_hits < len(per):
            per = per[:most_hits - 1] + per[-1:]   # the last hit plays out
        return {**out, "per_hit": per, "frames": sum(per)}
    if _int(srow.get("srvdofunc", ""), -1) == HELD_DOFUNC:   # Blade Fury: its blades while its state lasts (D1034.6)
        act, gap = action_frames(t).get(name), _par(srow, srow.get("prgcalc1", ""))
        if act is None or not gap:
            raise ValueError(f"{name} has no attack frame in AnimData.d2" if act is None
                             else f"prgcalc1 {srow.get('prgcalc1', '') or 'none'} is not the gap the code reads")
        blades, end = _held_window(rec[0], act, sp, gap, HELD_FIRST_STATE_FRAMES)
        if not blades:
            raise ValueError(f"{name} never reaches its attack frame")
        per = [b - a for a, b in zip([0] + blades[:-1], blades)]
        per[-1] += end - blades[-1]
        return {**out, "per_hit": per, "frames": end, "blades": blades}
    return {**out, "frames": _frames(rec[0], sp, 0)}
