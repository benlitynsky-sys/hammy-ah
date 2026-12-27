#!/usr/bin/env python3
"""onepage.py - one-page Horde AH market report (WoW Forever, US, PvP ruleset, AH 113 only).

Sections: 1 Raid consumables + their materials (daily high/low, last 7 days)
          2 Flip list (items 1g+ that go up AND down every day, best flip profit first)
          3 Profession cooldowns (outputs, inputs, daily high/low)
          4 Cheapest 1-150 route per profession
Writes output/Hammys <Morning|Mid Day|Evening> Market Report.pdf (by the time it's built), auto-shrinking until it fits on one letter page."""
import base64
import csv
import json
import math
import os
import re
import statistics
import subprocess
import time
from collections import defaultdict
from datetime import date, datetime

import report as R

HERE = R.HERE
DAYS = 14   # day-by-day columns shown (data for these is kept in the working file; older days live in the archive)
PRICE_BADGES = [(1.20, "sell", "Sell"), (1.10, "mup", "Moving up"), (0.80, "buy", "Buy"), (0.90, "mdn", "Moving down")]
POT_DIP = 0.85         # Potential flip only when the price is at least 15% under its weekly usual
FLIP_MIN = 10000         # 1g each
FLIP_SWING = 0.07        # a leg must be 7%+ to count (what a flip needs to beat the 5% cut)
FLIP_MIN_LEGS = 4        # up-down-up-down over the week (no fixed days)
FLIP_RECENT_H = 48       # and it turned within the last 2 days
FLIP_PAY_SHARE = 2 / 3   # 2 of every 3 up-swings pay 5%+ after the cut
FLIP_DRIFT = 1.25        # swing lows stay within 25% of each other (steady base)
FLIP_TREND = 0.12        # last 2 days' usual price within 12% of the start of the week's (no fallers / risers - Hammy 12-01)
RAID_MAT_MIN = 500       # leave out materials under 5s (vials, spices, cheap fish)
TOP_FLIPS = 20
# One-time-buy items (tools) never go on the lists - their price only rises on stock buyouts:
DURABLE = {"salt shaker", "sewing machine", "spinning wheel", "molten foundry", "delicate arcanite converter"}   # tools: bought once, never used up

# camp features: their BLUEPRINTS drop in dungeons (checked on Wowhead Forever Nov 29 2026; Spinning Wheel + Fishing not yet). (profession, (mid item, boss, place), (end-game item, boss, place))
CAMP = [
    ("Alchemy", ("Fermenter", "Rath'mael", "Ruins of Lordaeron"), ("Alchemy Laboratory", "Ras Frostwhisper", "Scholomance")),
    ("Blacksmithing", ("Anvil", "Gilnid", "Deadmines"), ("Master Forge", "Golem Lord Argelmach", "Blackrock Depths")),
    ("Cooking", ("Cookie's Feast", "Cookie", "Deadmines"), ("Iron Oven", "Quartermaster Zigris", "Blackrock Spire")),
    ("Enchanting", ("Arcane Salvager", "Charlga Razorflank", "Razorfen Kraul"), ("Arcane Forge", "Nanaya", "Shapers Terrace")),
    ("Engineering", ("Repair Bot", "Sneed", "Deadmines"), ("Anarchist's Workbench", "Ezra Grimm", "Stratholme")),
    ("First Aid", ("Toxin Study", "Commander Springvale", "Shadowfang Keep"), ("Plague Doctor's Laboratory", "Doctor Theolen Krastinov", "Scholomance")),
    ("Fishing", ("Fishing Rack", "", "Blackfathom Deeps"), ("Fishing Hut", "Jammal'an the Prophet", "Sunken Temple")),
    ("Herbalism", ("Greenhouse", "Shadetooth", "Wetlands excavation"), ("Seed Hybridizer", "Tendris Warpwood", "Dire Maul")),
    ("Leatherworking", ("Tanning Rack", "Razorclaw the Butcher", "Shadowfang Keep"), ("Sewing Machine", "Vectus", "Scholomance")),
    ("Mining", ("Rock Garden", "Relic Guardian", "Wetlands excavation"), ("Molten Foundry", "Ambassador Flamelash", "Blackrock Depths")),
    ("Skinning", ("Field Guide", "Lady Anacondra", "Wailing Caverns"), ("Trapper's Workbench", "", "")),
    ("Tailoring", ("Spinning Wheel", "Unstable Sentinel", "Dalaran"), ("Loom", "Baroness Anastari", "Stratholme")),
]
CAMP_FEATURES = {x[0].lower() for _, *tiers in CAMP for x in tiers} - DURABLE   # hand-listed tools (Sewing Machine, Molten Foundry...) stay tools
DURABLE |= CAMP_FEATURES   # camp features are tools too (but Top crafts keeps ones that sell 100+ a day - they get used up)
DURABLE |= {"flint and tinder", "blacksmith hammer", "mining pick", "skinning knife", "arclight spanner",
            "gyromatic micro-adjustor", "runed copper rod", "runed silver rod", "runed golden rod", "runed truesilver rod",
            "runed arcanite rod", "thieves' tools", "simple fishing pole", "elegant writing tool"}   # profession tools: kept and reused


FLIP_STACK_MIN = 10000   # a flip has to make 1g+ on one full stack
FLIP_SOLD_SHARE = 0.20   # 20%+ of the units sold this week went at a price that pays (buy low + 5% after the cut)
FLIP_SOLD_DAYS = 4       # ... on 4+ different days (fewer if we have fewer days of sales yet)
STACK_CSV = os.path.join(HERE, "stack_sizes.csv")          # your overrides: item,stack
STACK_CACHE = os.path.join(HERE, "stackable_cache.json")   # Blizzard's is_stackable flag per item
_stackable = None


def stack_size(m, iid):
    """Classic stack size by item type; non-stackable = 1; stack_sizes.csv wins."""
    global _stackable
    it = m.items.get(iid) or {}
    name = (it.get("name") or "").lower()
    if os.path.exists(STACK_CSV):
        for r in csv.DictReader(open(STACK_CSV, encoding="utf-8")):
            if r["item"].strip().lower() == name:
                return int(r["stack"])
    if _stackable is None:
        _stackable = json.load(open(STACK_CACHE)) if os.path.exists(STACK_CACHE) else {}
    if str(iid) not in _stackable:
        try:
            import forever_ah as f
            d, _ = f.Api(f.load_config()).get(f"/data/wow/item/{iid}", "static-forever-us")
            _stackable[str(iid)] = bool(d.get("is_stackable"))
        except Exception:
            _stackable[str(iid)] = True
        json.dump(_stackable, open(STACK_CACHE, "w"))
    if not _stackable[str(iid)]:
        return 1
    sub, cls = it.get("sub") or "", it.get("cls") or ""
    if sub in ("Potion", "Elixir"):
        return 5
    if sub == "Flask":
        return 1
    if sub == "Elemental" or (sub == "Enchanting" and "essence" in name):
        return 10
    if sub == "Metal & Stone" and name.endswith(" ore"):
        return 10
    if name.startswith("bolt of") or name.startswith("cured "):
        return 10
    return 20


def one_time_buy(m, iid):
    """Tools: a character buys one and never needs another, so the price only jumps on buyouts."""
    it = m.items.get(iid) or {}
    return (it.get("name") or "").lower() in DURABLE or it.get("sub") == "Device"
USED_UP_SOLD = 100      # a 'device' that sells this many a day is used up, not a one-time tool
TOP_RAID = 20           # consumables and materials shown in section 1 (the top players only)


def part_of_day(h):
    return "Morning" if h < 12 else "Mid Day" if h < 17 else "Evening"


# --------------------------------------------------------------------------- helpers

def sm(c):
    """Short money: 16.6g, 9.99g, 85s, 4.6s, 45c."""
    if c is None:
        return "-"
    c = round(c)
    if c >= 100000:
        return f"{c / 10000:.1f}g"
    if c >= 9950:   # 99.5s+ would round to "100s" - show it as gold
        return f"{c / 10000:.2f}g"
    if c >= 1000:
        return f"{c / 100:.0f}s"
    if c >= 100:
        return f"{c / 100:.1f}s"
    return f"{c}c"


def clean(m, iid):
    """Hourly series with one-hour listing gaps removed (points 2.5x above / 0.4x below the item's median)."""
    s = m.series(iid)
    if len(s) < 3:
        return s
    med = statistics.median(p for _, p in s)
    return [(t, p) for t, p in s if 0.4 * med <= p <= 2.5 * med]


def by_day(s):
    d = defaultdict(list)
    for t, p in s:
        d[datetime.fromtimestamp(t).date()].append(p)
    return d


def day_cols(m):
    last = datetime.fromtimestamp(m.last).date()
    first = datetime.fromtimestamp(min(m.first, m.all_first)).date()   # watchlist scans began Saturday
    out = []
    for k in range(DAYS - 1, -1, -1):
        d = date.fromordinal(last.toordinal() - k)
        if d >= first:
            out.append(d)
    return out


def half_days(m, iid, cols):
    """One entry per half-day (Morning = midnight-noon, Evening = noon-midnight) for the shown days:
    (date, is_evening, price, sign). Shows whichever is further from the item's usual price:
    its HIGHEST (sign +1) or its LOWEST (sign -1); within 3% of usual sign 0; no scans None."""
    s = clean(m, iid)
    usual = statistics.median(p for _, p in s) if s else None   # the weekly usual (7 days)
    halves = defaultdict(list)
    sl = m.series(iid, long=True)
    if len(sl) >= 3 and usual:
        sl = [(t, p) for t, p in sl if 0.4 * usual <= p <= 2.5 * usual]   # same one-hour-gap filter, over all 14 days
    for t, p in sl:
        dt = datetime.fromtimestamp(t)
        halves[(dt.date(), dt.hour >= 12)].append(p)
    out = []
    for c in cols:
        for pm in (False, True):
            v = halves.get((c, pm))
            if not v:
                out.append((c, pm, None, None))
                continue
            up, dn = max(v) / usual - 1, 1 - min(v) / usual   # biggest spike vs biggest dip in this half-day
            if up >= dn:
                out.append((c, pm, max(v), 1 if up >= 0.03 else 0))
            else:
                out.append((c, pm, min(v), -1 if dn >= 0.03 else 0))
    return out


def hilo_cells(m, iid, cols):
    """Two cells per day: Morning and Evening - green up arrow = its high, red down arrow = its low."""
    cells = []
    for c, pm, p, sign in half_days(m, iid, cols):
        cls = "d" + ("" if pm else " first")
        if p is None:
            cells.append(f'<td class="{cls} mut">-</td>')
        elif sign == 1:
            cells.append(f'<td class="{cls} hi">{sm(p)}<span class="ar">&#9650;</span></td>')
        elif sign == -1:
            cells.append(f'<td class="{cls} lo">{sm(p)}<span class="ar">&#9660;</span></td>')
        else:
            cells.append(f'<td class="{cls} mut">{sm(p)}</td>')
    return "".join(cells)


LIFT_UP, LIFT_HOURS, LIFT_BACK, LIFT_MIN = 0.10, 3, 0.03, 4   # Certified flip rule (see flip_lifts)


def flip_lifts(m, iid):
    """Price lifts you can actually sell into, from the hourly scans of the last 7 days: the price rises to 10%+ over
    its weekly usual and STAYS there for 3+ hourly scans in a row (the rise hour + 2 more), then comes back to near
    usual (within 3%) before the next lift counts. A one-hour spike is not a lift. Returns [(start ts, hours)]."""
    s = clean(m, iid)
    if len(s) < 30:
        return []
    usual = statistics.median(p for _, p in s)
    out, cur, armed, pt = [], [], True, None
    def close():
        nonlocal armed
        if len(cur) >= LIFT_HOURS:
            out.append((cur[0], len(cur)))
            armed = False
    for t, p in s:
        if pt and t - pt > 5400:   # a missing scan breaks the run
            close()
            cur = []
        pt = t
        if p >= usual * (1 + LIFT_UP):
            if armed:
                cur.append(t)
        else:
            close()
            cur = []
            if p <= usual * (1 + LIFT_BACK):
                armed = True
    close()
    return out


def flip_status(m, iid, cols):
    """Certified flip = 4+ lifts (flip_lifts) this week on 4+ different days; Potential = a lift in the last 3 days."""
    lifts = flip_lifts(m, iid)
    days = {datetime.fromtimestamp(t).date() for t, _ in lifts}
    if len(lifts) >= LIFT_MIN and len(days) >= LIFT_MIN:
        return 2, "Certified flip", len(lifts)
    if any(t >= m.last - 3 * 86400 for t, _ in lifts):
        return 1, "Potential flip", len(lifts)
    return 0, "Not flippable yet", len(lifts)


def thead(left, cols, last):
    """Two header rows: the left columns span both; each day gets 'Monday 11/23' over Morning | Evening."""
    r1 = "".join(f'<th rowspan="2" class="{c}">{t}</th>' for t, c in left)
    r1 += "".join(f'<th colspan="2" class="dh">{c:%A} {c.month}/{c.day}{" (today)" if c == last else ""}</th>' for c in cols)
    r2 = "".join('<th class="d first">Morning</th><th class="d">Evening</th>' for _ in cols)
    return f'<thead><tr>{r1}</tr><tr>{r2}</tr></thead>'


def zig_legs(v, th):
    """Number of zigzag legs of at least th (up-down-up = 3 legs)."""
    if not v:
        return 0
    piv, trend, ext, n = v[0], 0, v[0], 0
    for p in v[1:]:
        if trend == 0:
            if p >= piv * (1 + th):
                trend, ext = 1, p
            elif p <= piv * (1 - th):
                trend, ext = -1, p
            else:
                continue
            n = 1
        elif trend == 1:
            if p > ext:
                ext = p
            elif p <= ext * (1 - th):
                trend, ext, n = -1, p, n + 1
        else:
            if p < ext:
                ext = p
            elif p >= ext * (1 + th):
                trend, ext, n = 1, p, n + 1
    return n


def zig_pivots(v, th):
    """Turning points of the price, ignoring moves under th: [(index, price, +1 high / -1 low)], oldest first.
    Each listed pivot is confirmed (the price has since moved th the other way); the last one is the open extreme."""
    if not v:
        return []
    out, trend, ext, ei = [], 0, v[0], 0
    lo_i = hi_i = 0
    for i, p in enumerate(v[1:], 1):
        if trend == 0:
            if p < v[lo_i]:
                lo_i = i
            if p > v[hi_i]:
                hi_i = i
            if p >= v[lo_i] * (1 + th):
                out.append((lo_i, v[lo_i], -1)); trend, ext, ei = 1, p, i
            elif p <= v[hi_i] * (1 - th):
                out.append((hi_i, v[hi_i], 1)); trend, ext, ei = -1, p, i
        elif trend == 1:
            if p > ext:
                ext, ei = p, i
            elif p <= ext * (1 - th):
                out.append((ei, ext, 1)); trend, ext, ei = -1, p, i
        else:
            if p < ext:
                ext, ei = p, i
            elif p >= ext * (1 + th):
                out.append((ei, ext, -1)); trend, ext, ei = 1, p, i
    if trend:
        out.append((ei, ext, trend))
    return out


# --------------------------------------------------------------------------- cooldown items

ALWAYS_CD = {"Cured Rugged Hide"}   # always shown in Cooldowns, even at a loss


def cooldowns(m):
    out = []
    for r in csv.DictReader(open(os.path.join(HERE, "recipes.csv"), encoding="utf-8")):
        cd = float(r["cooldown_hours"] or 0)
        if cd <= 0:
            continue
        oid = m.name_id.get(r["output"].lower())
        ins = [(m.name_id.get(n.strip().lower()), n.strip(), float(q))
               for n, q in (p.rsplit(":", 1) for p in r["inputs"].split("|"))]
        oq = float(r["output_qty"] or 1)
        price = m.ah(oid)[0] if oid else None
        costs = [(i, n, q, m.cost(i)[0] if i else None) for i, n, q in ins]
        if not price or any(c is None for *_, c in costs):
            continue
        profit = price * oq * (1 - R.CUT) - sum(c * q for *_, q, c in costs)
        out.append(dict(recipe=r["recipe"], prof=r.get("profession") or "", cd=cd, oid=oid, oname=r["output"],
                        ins=ins, profit=profit, per_day=profit * 24 / cd))
    out.sort(key=lambda c: -c["per_day"])
    return [c for c in out if c["profit"] >= R.MIN_PROFIT or c["recipe"] in ALWAYS_CD]   # 1g+ cooldowns, plus ones Hammy tracks


# --------------------------------------------------------------------------- sections

def sold_day(m, iid, hours=168):
    """Estimated units sold per day over the last 7 days (listings that vanished before expiring, scan to scan)."""
    rows = [x for x in m.rows.get(iid, []) if x[0] >= m.last - hours * 3600]
    if len(rows) < 6:
        return None
    sold, prev_q = [], None
    for ts, _, q, s in rows:
        s = s or 0                               # no vanished listings that hour = nothing sold
        if prev_q and s >= 50 and s > 0.5 * prev_q:
            s = 0                                # half the market gone at once = mass cancel / bulk buyout, not normal sales
        sold.append(s)
        prev_q = q
    return sum(sold) / len(sold) * 24


def listed_day(m, iid, hours=168):
    """Estimated units newly put up per day over the last 7 days: stock change scan to scan plus what left (sold) in between."""
    rows = [x for x in m.rows.get(iid, []) if x[0] >= m.last - hours * 3600]
    if len(rows) < 6:
        return None
    new = [max(0, q - pq + (s or 0)) for (_, _, pq, _), (_, _, q, s) in zip(rows, rows[1:])]
    return sum(new) / len(new) * 24


def listed_today(m, iid):
    """Estimated units newly put up since midnight PST - same method as Listed/day (stock change scan to scan plus
    what left in between), so the two columns compare. None if unknown (gear)."""
    mid = (m.last - 7 * 3600) // 86400 * 86400 + 7 * 3600   # midnight UTC-7
    rows = m.rows.get(iid)
    if not rows:
        return None
    return sum(max(0, q - pq + (s or 0)) for (_, _, pq, _), (ts, _, q, s) in zip(rows, rows[1:]) if ts >= mid)


def sold_today(m, iid):
    """Best estimate of units sold since midnight PST - same method as Sold/day (listings that vanished before
    expiring, scan to scan, ignoring a mass cancel), so the two columns compare. None if unknown (gear)."""
    mid = (m.last - 7 * 3600) // 86400 * 86400 + 7 * 3600   # midnight UTC-7
    rows = m.rows.get(iid)
    if rows:
        sold, prev_q = 0, None
        for ts, _, q, s in rows:
            s = s or 0
            if ts >= mid and not (prev_q and s >= 50 and s > 0.5 * prev_q):
                sold += s
            prev_q = q
        return sold
    return None   # gear: no reliable sold count (relists look like sales)


def tc(m, iid):
    v = sold_today(m, iid) if iid else None
    return '<td class="r mut">-</td>' if v is None else f'<td class="r">{v:,.0f}</td>'


def mover_badge(m, iid):
    """Blue M: a 'mover' - on average more sell per day than get posted per day (7-day averages)."""
    if not hasattr(m, "_mover"):
        m._mover = {}
    if iid not in m._mover:
        s, p = sold_day(m, iid), listed_day(m, iid)
        m._mover[iid] = bool(s and p is not None and s > p)
    return (' <span class="badge mv" title="Mover: more sell per day than get posted per day (7-day avg)">M</span>'
            if m._mover[iid] else '')


def add_movers(m, html):
    """Put the blue M after every item name that qualifies."""
    return re.sub(r'(<td class="nm[^"]*" data-iid="(\d+)">)([^<]*)',
                  lambda x: x.group(1) + x.group(3) + ('' if 'badge mv' in x.group(0) else mover_badge(m, int(x.group(2)))), html)


def lc(m, iid):
    v = listed_day(m, iid)
    return '<td class="r mut">-</td>' if v is None else f'<td class="r">{v:,.0f}</td>'


_VENDOR = None


def vendor_price(iid):
    """Copper per unit if a Horde player can buy it from a vendor NPC somewhere (horde_vendor.json), else None."""
    global _VENDOR
    if _VENDOR is None:
        try:
            _VENDOR = json.load(open(os.path.join(HERE, "horde_vendor.json"), encoding="utf-8"))["items"]
        except (OSError, ValueError, KeyError):
            _VENDOR = {}
    v = _VENDOR.get(str(iid))
    return v[0] if v else None


def vnc(iid):
    """Vendor column: cheapest Horde vendor price per unit; blank when no vendor sells it."""
    return ''   # Vendor column dropped from every table (user: mostly useless, wastes space)
    p = vendor_price(iid) if iid else None
    if not p:
        return '<td class="r mut">-</td>'
    ltd = ' <span class="mut">ltd</span>' if _VENDOR.get(str(iid), [0, False])[1] else ''
    return f'<td class="r">{sm(max(1, round(p)))}{ltd}</td>'


def lsc(m, iid):
    """Last sold (highest) cell: highest price paid in its latest hour of sales (3 days), and how long ago."""
    ls = last_sold(m, iid) if iid else None
    return '<td class="r mut">-</td>' if not ls else f'<td class="r">{sm(ls[1])} <span class="mut">{ago(ls[0], m.last)}</span></td>'


def vc(m, iid):
    """Sold/day (7d avg) cell, Sold today cell, then the Vendor cell."""
    v = sold_day(m, iid)
    return ('<td class="r mut">-</td>' if v is None else f'<td class="r">{v:,.0f}</td>') + tc(m, iid) + vnc(iid)


TOP_MOVERS = 20


def sec_movers(m):
    """Top daily movers: the 10 goods with the most gold changing hands in the last 24 hours (units sold x price)."""
    res = []
    for iid in m.rows:
        if m.name(iid).isdigit():
            continue
        sold = sold_day(m, iid, 24)
        now, q = m.ah(iid)
        if sold and now:
            res.append(dict(iid=iid, sold=sold, gold=sold * now, now=now, q=q))
    res.sort(key=lambda x: -x["gold"])
    rows = "".join(
        f'<tr><td class="nm" data-iid="{x["iid"]}">{R.esc(m.name(x["iid"]))}</td><td class="r now">{sm(x["now"])}</td>{lsc(m, x["iid"])}'
        f'<td class="r"><b>{R.chg(m.change_24h(x["iid"]))}</b></td><td class="r">{x["sold"]:,.0f}</td>'
        + (f'<td class="r"><b>{x["gold"] / 10000:,.0f}g</b></td>' if x["gold"] >= 1e7 else f'<td class="r"><b>{sm(x["gold"])}</b></td>')
        + f'<td class="r">{x["q"]:,}</td>{vc(m, x["iid"])}{lc(m, x["iid"])}</tr>'
        for x in res[:TOP_MOVERS])
    return ('<section><div class="sh"><span class="no">2</span><h2>AH Most Active</h2>'
            '<span class="tag">most gold traded in the last 24 hours (estimated)</span></div>'
            '<table class="g"><thead><tr><th>Item</th><th class="r">Now</th><th class="r">Last sold (highest)</th><th class="r">24h</th><th class="r">Sold (24h)</th>'
            '<th class="r">Gold traded (24h)</th><th class="r">Listed</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th class="r">Listed/day (7d avg)</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></section>')


RAID_MAT_MIN, RAID_MAT_MIN_FOOD = 4500, 1400   # copper each: raid materials list floor (45s; 14s for food mats)


def sec_raid(m, cols, skip):
    cons, mats, unlisted, grp = [], defaultdict(set), [], {}
    for r in csv.DictReader(open(os.path.join(HERE, "raid_consumes.csv"), encoding="utf-8")):
        iid = m.name_id.get(r["item"].lower())
        if iid:
            grp.setdefault(iid, r["group"])
        if not iid or iid in {c for _, c in cons}:
            continue
        rec = m.by_out.get(iid, [])
        if not rec:   # can't be crafted (Winterfall Firewater, Dark Rune...) - still a raid consumable
            if m.ah(iid)[0]:
                cons.append((0, iid))
            else:
                unlisted.append(r["item"])
            continue
        for rc in rec:   # every material in every recipe for it, plus what crafted materials are made from
            for rid, _, _ in rc["reagents"]:
                mats[rid].add(iid)
                for sub in m.by_out.get(rid, []):
                    for sid, _, _ in sub["reagents"]:
                        mats[sid].add(rid)
        rec = min(rec, key=lambda x: m.recipe_cost(x) or 1e18)
        price = m.ah(iid)[0]
        if price:
            cost = m.recipe_cost(rec)
            profit = price * (rec.get("qty") or 1) * (1 - R.CUT) - cost if cost is not None else -1e12
            cons.append((profit, iid))
        else:
            unlisted.append(r["item"])
    # every AH-bought material (vendor-sold vials, spices, thread left out), even ones shown in other sections
    mat_ids = [i for i in mats if i not in {c for _, c in cons} and m.ah(i)[0] and not m.vendor(i)]
    turnover = lambda i: sold_day(m, i) or 0                                   # most sold per day first
    cons = sorted((i for _, i in cons), key=turnover, reverse=True)   # all of them - the full high-end raid list
    GROUPS = ["Flasks", "Elixirs", "Potions", "Food", "Weapon buffs", "Explosives", "Other"]   # scrolls left out (Hammy 12-01)
    by_g = {g: [i for i in cons if grp.get(i) == g] for g in GROUPS}
    # only materials worth showing: 45s+ each, or 14s+ each if it goes into raid food (directly or via a crafted part)
    food = {i for i in cons if grp.get(i) == "Food"}
    food_mat = lambda i: any(p in food or (p in mats and any(q in food for q in mats[p])) for p in mats[i])
    mat_ids = [i for i in mat_ids if m.ah(i)[0] >= (RAID_MAT_MIN_FOOD if food_mat(i) else RAID_MAT_MIN)]
    mat_ids = sorted(mat_ids, key=turnover, reverse=True)
    last = cols[-1]

    head = ('<table class="g"><thead><tr><th>Item</th><th class="r">Last sold (highest)</th><th class="r">Cheapest now</th><th class="r">Listed</th>'
            '<th class="r">Listed/day (7d avg)</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th></tr></thead>')

    def rows(title, ids):
        return (f'<h3 class="cg" style="text-align:center">{title}</h3>{head}<tbody>'
                + "".join(f'<tr><td class="nm" data-iid="{i}">{R.esc(m.name(i))}</td>{lsc(m, i)}<td class="r">{sm(m.ah(i)[0])}</td>'
                          f'<td class="r">{m.ah(i)[1]:,}</td>{lc(m, i)}{vc(m, i)}</tr>' for i in ids) + '</tbody></table>')
    days = (R.RAID_DAY - date.today()).days
    note = (f'<div class="fn">Every high-end raid consumable listed right now (flasks, elixirs, potions, food, oils, stones, explosives) and every material that goes into them (and into their crafted parts; '
            f'vendor-sold items left out; materials only if 45s+ each, or 14s+ for food materials), both ranked by units sold per day (7-day average). '
            f'No listings yet: {R.esc(", ".join(unlisted))}.</div>')
    return (f'<section><div class="sh"><span class="no">5</span><h2>Raid consumables</h2>'
            f'<span class="tag">{R.esc(R.RAIDS)} - Dec 9, {days} days</span></div>'
            + "".join(rows(g, ids) for g, ids in by_g.items() if ids)
            + f'{rows("Materials", mat_ids)}'
            f'{note}</section>')


GAP_RATIO, GAP_CHEAP_SHARE = 1.5, 0.3


def top_sale(m, iid):
    """Highest price it has really SOLD at (not listed at): exact sold prices from the sales table, plus older hours
    where units vanished early (they went at the cheaper of that hour's and the previous hour's cheapest price).
    Takes the highest price seen selling in 2+ separate hours, so one odd sale can't set it. None if unknown."""
    if not hasattr(m, "_topsale"):
        m._topsale = {}
        for i, hi in m.con.execute("SELECT item_id, hi FROM sales WHERE qty > 0"):
            m._topsale.setdefault(i, []).append(hi)
        m._sales_t0 = m.con.execute("SELECT MIN(ts) FROM sales").fetchone()[0] or m.last
    c = list(m._topsale.get(iid, []))
    r = m.rows_long.get(iid) or []
    for a, b in zip(r, r[1:]):
        if b[0] < m._sales_t0 and (b[3] or 0) > 0 and a[1] and b[1]:
            c.append(min(a[1], b[1]))
    c.sort(reverse=True)
    return c[1] if len(c) >= 2 else None


def gap_setups(m):
    """Potential to be manipulated (Hammy's rule): right now a small cheap layer sits under a big wall priced 1.5x+
    higher, so one buyer could clear the cheap ones and relist them just under the wall. Uses every live listing from
    the latest scan (prev_all_113.json). Returns [dict] sorted by what the buyout + relist would make."""
    from collections import defaultdict
    try:
        cur = json.load(open(os.path.join(HERE, f"prev_all_{R.AH}.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    book = defaultdict(lambda: defaultdict(int))
    for v in cur.values():
        if len(v) > 3 and v[3]:
            book[v[0]][v[3]] += v[1]
    out, tools = [], DURABLE_IDS(m)
    for iid, lv in book.items():
        lv = sorted(lv.items())
        total = sum(q for _, q in lv)
        if total < 20 or iid in tools or (m.items.get(iid) or {}).get("cls") in ("Armor", "Weapon") or one_time_buy(m, iid):
            continue
        r = sorted(x[1] for x in m.rows.get(iid, []) if x[1])
        if len(r) < 12 or r[len(r) // 2] < MANIP_MIN:
            continue
        cum = cost = 0
        best = None
        for k in range(len(lv) - 1):
            cum += lv[k][1]
            cost += lv[k][0] * lv[k][1]
            if cum > GAP_CHEAP_SHARE * total:
                break
            p, nxt = lv[k][0], lv[k + 1][0]
            if nxt >= GAP_RATIO * p and nxt >= FLIP_MIN:
                wall = sum(q for pp, q in lv[k + 1:] if pp <= 1.1 * nxt)
                if wall >= max(2 * cum, 0.2 * total) and (not best or nxt / p > best["ratio"]):
                    best = dict(iid=iid, cheap=cum, cost=cost, top=p, low=lv[0][0], wall_p=nxt, wall=wall, total=total,
                                ratio=nxt / p, usual=r[len(r) // 2])
        if best:   # what the buyer makes reposting the cheap ones 1c under the highest price it has actually sold at
            ts = top_sale(m, iid)
            if not ts or ts - 1 <= best["top"]:
                continue
            best["relist"] = ts - 1
            best["gain"] = best["cheap"] * best["relist"] * (1 - R.CUT) - best["cost"]
            if best["gain"] > 0:
                out.append(best)
    return sorted(out, key=lambda x: -x["gain"])


def flip_sales(m):
    """{item: [(ts, lowest price sold that hour, qty)]} for the last 7 days, plus how many days of sales we have."""
    by, days = defaultdict(list), set()
    for ts, i, lo, q in m.con.execute("SELECT ts, item_id, lo, qty FROM sales WHERE ts >= ? AND qty > 0", (m.last - 7 * 86400,)):
        by[i].append((ts, lo, q))
        days.add(datetime.fromtimestamp(ts).date())
    return by, len(days)


DAILY_MIN_PRICE = 1000    # 10s+ each
DAILY_MIN_GOLD = 200000   # 20g+ a day a flipper could take (buy the cheap hours, sell the dear ones)
DAILY_MIN_SOLD = 200      # 200+ sold a day
DAILY_SHOW = 15


def daily_flips(m):
    """Items flippers make gold on every day (Hammy 12-16): on 70%+ of the last two weeks' days (8+ days), units sold in
    the day's cheap hours (bottom 30% of that day's prices) and dear hours (top 30%) were 5%+ apart after the 5% cut,
    with 5+ sold at each end. Not sliding week over week, not a fresh pump (now under 1.3x the typical dear price).
    Gold/day = units matched across both ends x the spread, averaged over every day (0 on days it didn't pay)."""
    out = []
    for iid, rows in (getattr(m, "rows_long", None) or m.rows).items():
        it = m.items.get(iid) or {}
        if it.get("cls") in ("Armor", "Weapon"):
            continue
        days = defaultdict(list)
        for t, p, q, sold in rows:
            if p and sold:
                days[(t - 7 * 3600) // 86400].append((t, p, sold))
        if len(days) < 10:
            continue
        gains, lows, highs, rel = [], [], [], defaultdict(list)
        for k in sorted(days):
            v = days[k]
            if len(v) < 8:
                continue
            ps = sorted(p for _, p, _ in v)
            lo_c, hi_c = ps[len(ps) * 3 // 10], ps[len(ps) * 7 // 10]
            dm = statistics.median(ps)
            for t, p, _ in v:
                rel[((t - 7 * 3600) % 86400) // 3600].append(p / dm)
            L = [(p, q) for _, p, q in v if p <= lo_c]
            H = [(p, q) for _, p, q in v if p >= hi_c]
            pl, ph = statistics.median(p for p, _ in L), statistics.median(p for p, _ in H)
            q = min(sum(x for _, x in L), sum(x for _, x in H))
            ok = ph * (1 - R.CUT) >= pl * 1.05 and q >= 5
            gains.append((ph * (1 - R.CUT) - pl) * q if ok else 0)
            if k >= (m.last - 7 * 3600) // 86400 - 7:
                lows.append(pl)
                highs.append(ph)
        good = sum(1 for g in gains if g > 0)
        if not gains or good < max(8, 0.7 * len(gains)) or not lows:
            continue
        avg = sum(gains) / len(gains)
        lo, hi = statistics.median(lows), statistics.median(highs)
        now = m.ah(iid)[0]
        sd = sold_day(m, iid) or 0
        if avg < DAILY_MIN_GOLD or lo < DAILY_MIN_PRICE or sd < DAILY_MIN_SOLD or not now or now > 1.3 * hi or sliding(m, iid):
            continue
        hrs = sorted((statistics.median(v), h) for h, v in rel.items() if len(v) >= 5)
        out.append(dict(iid=iid, avg=avg, lo=lo, hi=hi, now=now, good=good, n=len(gains), sd=sd,
                        cheap_h=hrs[0][1] if hrs else None, dear_h=hrs[-1][1] if hrs else None))
    out.sort(key=lambda x: -x["avg"])
    return out[:DAILY_SHOW]


def sec_daily_flips(m):
    hr = lambda h: "-" if h is None else f"{h % 12 or 12} {'AM' if h < 12 else 'PM'}"
    rows = ""
    for x in daily_flips(m):
        be = x["lo"] / (1 - R.CUT)
        zone = ('<span class="badge buy">Buy zone</span>' if x["now"] <= x["lo"] * 1.05
                else '<span class="badge sell">Sell zone</span>' if x["now"] >= x["hi"] * 0.95 else '')
        rows += (f'<tr><td class="nm" data-iid="{x["iid"]}">{R.esc(m.name(x["iid"]))} {zone}</td><td class="r now">{sm(x["now"])}</td>'
                 f'<td class="r">{sm(x["lo"])}</td><td class="r">{sm(x["hi"])}</td><td class="r">{sm(be)}</td>'
                 f'<td class="r up">+{(x["hi"] * (1 - R.CUT) / x["lo"] - 1):.0%}</td>'
                 f'<td class="r">{hr(x["cheap_h"])}</td><td class="r">{hr(x["dear_h"])}</td>'
                 f'<td class="r">{x["good"]}/{x["n"]}</td><td class="r">{x["sd"]:,.0f}</td><td class="r">{sm(x["avg"])}</td></tr>')
    return ('<h3 class="cg" style="text-align:center">Daily flips</h3>'
            '<table class="g"><thead><tr><th>Item</th><th class="r">Now</th><th class="r">Buy around (typical low)</th>'
            '<th class="r">Sell around (typical high)</th><th class="r">Break-even</th><th class="r">Spread after cut</th>'
            '<th class="r">Cheapest (PST)</th><th class="r">Dearest (PST)</th><th class="r">Days it paid</th>'
            '<th class="r">Sold/day (7d avg)</th><th class="r">Flipper gold/day</th></tr></thead><tbody>'
            + (rows or '<tr><td colspan="11" class="mut">Nothing right now.</td></tr>') + '</tbody></table>')


def sec_flips(m, skip, cols):
    res = []
    fs, fs_days = flip_sales(m)
    for iid in m.rows:
        it = m.items.get(iid) or {}
        if it.get("cls") in ("Armor", "Weapon") or one_time_buy(m, iid):   # cooldown mats count too (Hammy 12-01)
            continue
        s = clean(m, iid)
        v = [p for _, p in s]
        if len(v) < 15 or statistics.median(v) < FLIP_MIN:
            continue
        # smooth over 3-hour windows so a lone one-hour blip can't pass as a swing, then look at the whole week as one
        # line (not day by day): it has to keep going up-down-up-down, each swing 7%+, at a steady base price
        ts = [t for t, _ in s]
        sv = [statistics.median(v[max(0, i - 1):i + 2]) for i in range(len(v))]
        pv = zig_pivots(sv, FLIP_SWING)
        if len(pv) < FLIP_MIN_LEGS + 1:   # 4+ legs = up, down, up, down
            continue
        if ts[pv[-2][0]] < m.last - FLIP_RECENT_H * 3600:   # still swinging: a turn in the last 2 days
            continue
        real = pv[1:]   # the first point is just where tracking starts, not a real turn
        lows, highs = [p for _, p, k in real if k < 0], [p for _, p, k in real if k > 0]
        if not lows or not highs:
            continue
        ups = [(a[1], b[1]) for a, b in zip(real, real[1:]) if a[2] < 0]   # each low -> the high after it
        if not ups or sum(h * (1 - R.CUT) >= l * 1.05 for l, h in ups) < FLIP_PAY_SHARE * len(ups):   # most swings pay 5%+ after the cut
            continue
        if max(lows) > FLIP_DRIFT * min(lows):   # the lows creeping up or sliding down = a trend, not a flip
            continue
        early = [p for t, p in s if t < m.last - 4 * 86400]
        late = [p for t, p in s if t >= m.last - 2 * 86400]
        if early and late and abs(statistics.median(late) / statistics.median(early) - 1) > FLIP_TREND:   # falling or climbing all week
            continue
        lo, hi = statistics.median(lows), statistics.median(highs)   # a typical swing, so one spike can't inflate it
        profit = hi * (1 - R.CUT) - lo
        if profit <= 0:
            continue
        stack = stack_size(m, iid)
        if profit * stack < FLIP_STACK_MIN:
            continue
        if sliding(m, iid):   # long trend is down (week over week) - not a flip, whatever the swings look like
            continue
        # only things that really sell at a price that pays: a price that's pushed up but barely sells there doesn't count
        target = lo * 1.05 / (1 - R.CUT)
        sold = fs.get(iid, [])
        good = [(t, q) for t, p, q in sold if p >= target]   # whole hour sold at or above it (its lowest sale did)
        n_all, n_good = sum(q for _, _, q in sold), sum(q for _, q in good)
        if (not n_all or (n_good < FLIP_SOLD_SHARE * n_all and n_good < 7 * stack)   # 20%+ of sales, or a full stack a day, at a price that pays
                or len({datetime.fromtimestamp(t).date() for t, _ in good}) < min(FLIP_SOLD_DAYS, fs_days)):
            continue
        now, qty = m.ah(iid)
        res.append(dict(iid=iid, lo=lo, hi=hi, profit=profit, now=now, qty=qty, n=len(pv) - 1, usual=statistics.median(v),
                        stack=stack, per_stack=profit * stack, good=n_good, share=n_good / n_all))
    for x in res:
        x["rank"], x["status"], x["streaks"] = flip_status(m, x["iid"], cols)
        x["badge"] = ("", "pot", "cert")[x["rank"]]
        if x["rank"] == 1:   # only Certified flip gets a badge
            x["badge"] = ""
        if not x["badge"]:
            x["status"] = ""
    res.sort(key=lambda x: (-x["rank"], -x["per_stack"]))
    head = thead([("Item", "nm"), ("Now", "r"), ("Last sold (highest)", "r"), ("24h", "r"), ("Listed", "r"), ("Sold/day (7d avg)", "r"), ("Sold at a profit (7d)", "r"), ("Sold today", "r")], cols, cols[-1])
    lists = {"low": [], "high": []}
    for x in res[:TOP_FLIPS]:
        pos = (x["now"] - x["lo"]) / max(1, x["hi"] - x["lo"]) if x["now"] else 0.5
        zone = "up" if pos <= 0.3 else "dn" if pos >= 0.7 else ""
        badge = x["badge"]
        mf = manip_flag(m, x["iid"])
        mb = f' <span class="badge manip">{mf}</span>' if mf else ''
        lists["low" if pos < 0.5 else "high"].append(
            f'<tr class="row-{badge}"><td class="nm" data-iid="{x["iid"]}">{R.esc(m.name(x["iid"]))}{f' <span class="badge {badge}">{x["status"]}</span>' if badge else ''}{mb}</td><td class="r now {zone}">{sm(x["now"])}</td>{lsc(m, x["iid"])}'
            f'<td class="r"><b>{R.chg(m.change_24h(x["iid"]))}</b></td><td class="r">{x["qty"]}</td>'
            + ('<td class="r mut">-</td>' if sold_day(m, x["iid"]) is None else f'<td class="r">{sold_day(m, x["iid"]):,.0f}</td>')
            + f'<td class="r">{x["good"]:,} <span class="mut">({x["share"]:.0%})</span></td>' + tc(m, x["iid"]) + vnc(x["iid"]) +
            f'{hilo_cells(m, x["iid"], cols)}</tr>')
    empty = f'<tr><td colspan="{9 + 2 * len(cols)}" class="mut">Nothing right now.</td></tr>'
    out = sec_daily_flips(m)
    for k, title, note in (("low", "Priced low", "now in the bottom half of its usual daily range - buy here"),
                           ("high", "Priced high", "now in the top half of its usual daily range - sell here")):
        out += (f'<h3 class="cg">{title} <span class="mut cgn">{note}</span></h3>'
                f'<table class="g">{head}<tbody>' + ("".join(lists[k]) or empty) + '</tbody></table>')
    gs = gap_setups(m)
    grow = "".join(
        f'<tr><td class="nm" data-iid="{g["iid"]}">{R.esc(m.name(g["iid"]))}</td><td class="r">{sm(g["low"])}</td>{lsc(m, g["iid"])}'
        f'<td class="r">{g["cheap"]:,} <span class="mut">up to {sm(g["top"])}</span></td><td class="r">{sm(g["cost"])}</td>'
        f'<td class="r"><b>{sm(g["wall_p"])}</b> <span class="mut">({g["ratio"]:.1f}x)</span></td><td class="r">{g["wall"]:,}</td>'
        f'<td class="r">{g["total"]:,}</td>{lc(m, g["iid"])}'
        + (f'<td class="r">{sold_day(m, g["iid"]):,.0f}</td>' if sold_day(m, g["iid"]) is not None else '<td class="r mut">-</td>') + tc(m, g["iid"])
        + f'<td class="r">{sm(g["usual"])}</td><td class="r">{sm(g["relist"])}</td><td class="r up">+{sm(g["gain"])}</td></tr>' for g in gs[:15])
    out += ('<h3 class="cg">Potential to be manipulated <span class="mut cgn">a few cheap ones sit under a big wall priced 1.5x+ higher - '
            'someone could buy the cheap ones and relist them just under the highest price it has actually sold at (after the 5% cut)</span></h3>'
            '<table class="g"><thead><tr><th>Item</th><th class="r">Cheapest</th><th class="r">Last sold (highest)</th><th class="r">Cheap ones</th><th class="r">Cost to buy them</th>'
            '<th class="r">Next price up (gap)</th><th class="r">Listed there</th><th class="r">Total listed</th><th class="r">Listed/day (7d avg)</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th class="r">Usual</th>'
            '<th class="r">Relist at (top sale)</th><th class="r">Buy + relist makes</th></tr></thead><tbody>'
            + (grow or '<tr><td colspan="14" class="mut">No big price gaps right now.</td></tr>') + '</tbody></table>')
    return ('<section><div class="sh"><span class="no">1</span><h2>AH Deviation Watchlist</h2>'
            '<span class="tag">1g+ each, keeps swinging up-down-up-down (7%+ swings, most paying 5%+ after the cut) at a steady base price - no fixed days. '
            'Only items where 20%+ of this week&rsquo;s sales went at a price that pays, on 4+ days</span></div>'
            + out + '</section>')


MANIP_MIN = 500   # 5s usual price - ignore trash
TOP_MANIP = 20


def manip_flag(m, iid):
    """'Manipulated' or None. Two patterns count (Hammy's rules):
    - buyout + relist: the cheap stock is bought out, then MORE stock is posted at a much higher price (see relisted);
    - crash & scoop on a high-volume mat (see crash_scoop).
    Stock cleared and the price rising while listings STAY low is demand, not manipulation - no badge."""
    r = m.rows.get(iid)
    if not r or r[-1][0] < m.last - 2 * 3600:
        return None
    if crash_scoop(m, iid) or relisted(m, iid):
        return "Manipulated"
    return None


CRASH_DROP, CRASH_BACK, CRASH_CALM, CRASH_HOURS, CRASH_PILE = 0.35, 0.75, 0.75, 24, 1000


def crash_scoop(m, iid):
    """Crash-and-scoop: someone dumps a pile at a silly low price, other sellers' auto-undercut posts just under it,
    and the dumper buys all the cheap stock back. Shows as one or two hours at 35% of its weekly usual or less (a normal dip to half is just noise) (right
    after a normal hour, and well under anything it normally sells for) only on very high-volume mats (1,000+ normally listed, 1,000+ during the crash - not one stray cheap
    listing), back to 75%+ of usual within 3 hours. Stays flagged until the price has stayed at 75%+ of usual for
    24 hours straight at some point since the crash. Returns (crash time, crash price, usual) or None."""
    if not hasattr(m, "_crash"):
        m._crash = {}
    if iid in m._crash:
        return m._crash[iid]
    m._crash[iid] = res = None
    r = [x for x in m.rows.get(iid) or [] if x[1]]
    if len(r) < 24 or r[-1][0] < m.last - 2 * 3600:
        return None
    ps = sorted(x[1] for x in r)
    usual = ps[len(ps) // 2]
    uq = sorted(x[2] for x in r)[len(r) // 2]
    if usual < 100 or uq < CRASH_PILE or iid in DURABLE_IDS(m):   # 1s+ - cheap high-volume mats get crashed too
        return None
    for j in range(1, len(r) - 1):
        if r[j][0] - r[0][0] < 2 * 86400:   # needs 2+ days of history first, so "usual" means something
            continue
        before = sorted(x[1] for x in r[max(0, j - 6):j])
        level = before[len(before) // 2]     # its own price in the 6 hours just before - a slow slide isn't a crash
        low = sorted(x[1] for x in r[:j])[j // 10]   # its normal low (10th percentile so far) - must go well under it
        if (r[j][1] <= CRASH_DROP * min(usual, level) and r[j][1] < 0.8 * low and r[j - 1][1] >= 0.8 * usual and r[j][2] >= max(CRASH_PILE, uq / 2)
                and any(x[1] >= CRASH_BACK * level for x in r[j + 1:j + 4])):
            res = (r[j][0], r[j][1], usual)   # keep the latest crash
    if res:
        start = None   # any 24h stretch after the crash with no hour under 75% of usual clears it
        for x in r:
            if x[0] <= res[0]:
                continue
            if x[1] < CRASH_CALM * usual:
                start = None
            elif start is None:
                start = x[0]
            elif x[0] - start >= CRASH_HOURS * 3600:
                res = None
                break
    m._crash[iid] = res
    return res


RELIST_BACK = 0.5   # still flagged only while the price holds over half of the manipulated markup


def relisted(m, iid):
    """Buyout + relist in the last 2 days: the price sat near its weekly usual (under 1.3x) with 20+ listed, half or
    more of the listings went in one hour (bought out), then within 6 hours the stock went back UP (1.5x the low point
    after the buyout and 20+ more) while the price was 1.8x usual or more - the buyer reposting at their price. Stays
    flagged while it's still 1.5x usual or more AND holds over half of the markup from usual to the peak. Returns (buyout time, relist time, relist price, relist qty, usual) or None."""
    if not hasattr(m, "_relist"):
        m._relist = {}
    if iid in m._relist:
        return m._relist[iid]
    m._relist[iid] = res = None
    r = [x for x in m.rows.get(iid) or [] if x[1]]
    if len(r) < 12 or iid in DURABLE_IDS(m):
        return None
    ps = sorted(x[1] for x in r)
    usual = ps[len(ps) // 2]
    if usual < MANIP_MIN or r[-1][1] < 1.5 * usual:
        return None
    w = [x for x in r if x[0] >= m.last - 2 * 86400]
    for j in range(1, len(w)):
        prev, cur = w[j - 1], w[j]
        if not (prev[1] <= 1.3 * usual and prev[2] >= 20 and cur[2] <= 0.5 * prev[2]):
            continue
        after = [x for x in w[j:] if x[0] <= cur[0] + 6 * 3600]
        lo = cur[2]
        for x in after:
            lo = min(lo, x[2])
            if x[1] >= 1.8 * usual and x[2] >= max(1.5 * lo, lo + 20):
                res = (cur[0], x[0], x[1], x[2], usual)
                break
    if res:   # over once the price has come back down more than halfway from the manipulated peak toward usual
        peak = max(y[1] for y in r if y[0] >= res[1])
        if r[-1][1] < usual + RELIST_BACK * (peak - usual):
            res = None
    m._relist[iid] = res
    return res


def bought_out(r, usual, last):
    """A buyout in the last 2 days: the price sat near usual, half or more of the listings vanished in one hour, and
    within 3 hours the price was 1.8x usual or more (whether or not the buyer has relisted lots since)."""
    w = [x for x in r if x[0] >= last - 2 * 86400]
    for j in range(1, len(w)):
        prev, cur = w[j - 1], w[j]
        if prev[1] and prev[1] <= 1.3 * usual and prev[2] >= 10 and (cur[3] or 0) >= 0.5 * prev[2]:
            if any(x[1] and x[1] >= 1.8 * usual for x in w[j:j + 4]):
                return True
    return False


def sec_manip(m):
    """AH Manipulation: buyout + relist (relisted) and crash & scoop (crash_scoop). A price rising while stock stays
    low is demand and is left out."""
    res = []
    for iid, r in m.rows.items():
        if not r or r[-1][0] < m.last - 2 * 3600:
            continue
        hist = [x for x in r if x[0] >= m.last - 3 * 86400 and x[1]]
        if len(hist) < 12:
            continue
        ps, qs = sorted(x[1] for x in hist), sorted(x[2] for x in hist)
        usual, uq = ps[len(ps) // 2], qs[len(qs) // 2]
        now, q = r[-1][1], r[-1][2]
        cr = crash_scoop(m, iid)
        if not cr and (usual < MANIP_MIN or uq < 50 or q < 20 or iid in DURABLE_IDS(m)):
            continue
        if cr:
            when = R.pacific(cr[0], fmt="%a {h}:%M %p")
            why = (f'crash &amp; scoop: dumped to {sm(cr[1])} {when} ({round(cr[1] / cr[2] * 100)}% of usual) so '
                   f'auto-posts undercut it, then the cheap stock was bought up - flagged until it sits near usual for 24h')
        elif relisted(m, iid):
            rl = relisted(m, iid)
            why = (f'bought out {R.pacific(rl[0], fmt="%a {h}:%M %p")}, then relisted: stock back up to {rl[3]:,} at '
                   f'{sm(rl[2])} ({rl[2] / rl[4]:.1f}x usual) by {R.pacific(rl[1], fmt="{h}:%M %p")}')
        else:
            continue
        res.append(dict(iid=iid, now=now, usual=usual, q=q, uq=uq, man=True, why=why))
    res.sort(key=lambda x: (-x["man"], -abs(x["now"] / x["usual"] - 1)))
    rows = "".join(
        f'<tr><td class="nm" data-iid="{x["iid"]}">{R.esc(m.name(x["iid"]))}</td>'
        f'<td class="r now">{sm(x["now"])}</td>{lsc(m, x["iid"])}<td class="r">{sm(x["usual"])}</td>'
        f'<td class="r"><b class="{"up" if x["now"] >= x["usual"] else "dn"}">{round((x["now"] / x["usual"] - 1) * 100):+d}%</b></td>'
        f'<td class="r">{x["q"]:,} <span class="mut">of {x["uq"]:,}</span></td>'
        f'<td class="r"><b class="{"dn" if x["q"] < x["uq"] else "up"}">{round((x["q"] / x["uq"] - 1) * 100):+d}%</b></td>{vc(m, x["iid"])}'
        f'<td class="mut" style="font-size:11px">{x["why"]}</td></tr>'
        for x in res[:TOP_MANIP])
    if not rows:
        rows = '<tr><td colspan="10" class="mut">nothing looks manipulated right now</td></tr>'
    return ('<section><div class="sh"><span class="no">3</span><h2>AH Manipulation</h2>'
            '<span class="tag">bought out then relisted higher, or fake price crashes used to scoop up auto-undercut stock (Horde PvP ruleset)</span></div>'
            '<table class="g"><thead><tr><th>Item</th><th class="r">Now</th><th class="r">Last sold (highest)</th><th class="r">Usual</th><th class="r">vs usual</th>'
            '<th class="r">Listed (of usual)</th><th class="r">Stock</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th>What happened</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>'
            '<div class="fn"><span class="badge manip">Manipulated</span> <b>buyout + relist</b>: the cheap stock is bought out, then '
            '<b>more</b> stock is posted at 1.8x usual or more within a few hours - the buyer reposting at their price. Sell into it, '
            'don&rsquo;t buy; the badge drops once the price falls back more than halfway from the manipulated peak toward usual. Not flagged: stock clears and the price rises '
            'while listings <b>stay low</b> - that&rsquo;s real demand. Also given to a <b>crash &amp; scoop</b>: someone '
            'posts a pile of a high-volume mat (1,000+ usually listed, like Runecloth) at a silly low price, sellers&rsquo; auto-undercut posts follow it down, and they buy all the cheap stock - '
            'if you see a sudden crash on one of these, don&rsquo;t post into it. The badge stays until the price has been back near '
            'usual for 24 hours straight.</div></section>')


def DURABLE_IDS(m):
    if not hasattr(m, "_durable"):
        m._durable = {i for i, v in m.items.items() if (v.get("name") or "").lower() in DURABLE}
    return m._durable


def sec_campfire(m, profs=None):
    """Small table: each profession's camp feature drops, where they drop, and what they sell for now."""
    def row(p, x):
        item, boss, place = x
        iid = m.name_id.get(item.lower())
        now, qty = m.ah(iid) if iid else (None, 0)
        where = " - ".join(w for w in (boss, place) if w) or "drop location unknown"
        price = f'{sm(now)} <span class="mut">({qty})</span>' if now else '<span class="mut">not listed</span>'
        name = f'<span data-iid="{iid}">{R.esc(item)}</span>' if iid and now else R.esc(item)
        return (f'<tr><td><b>{name}</b> <span class="mut">{p}</span><br><span class="mut" style="font-size:.85em">{R.esc(where)}</span></td>'
                f'<td class="r">{price}</td>' + (lsc(m, iid) if iid else '<td class="r mut">-</td>')
                + (vc(m, iid) if iid else '<td class="r mut">-</td>' * 3) + '</tr>')
    use = [c for c in CAMP if profs is None or c[0] in profs]
    head = ('<table class="g"><thead><tr><th>Camp feature</th><th class="r">Now (listed)</th><th class="r">Last sold (highest)</th>'
            '<th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th></tr></thead><tbody>')
    return ('<section><div class="sh"><span class="no">6</span><h2>Campfire drops</h2>'
            '<span class="tag">camp features whose blueprint drops in a dungeon - price of the finished item now (listed)</span></div>'
            '<h3 class="cg">End-game <span class="mut cgn">blueprint drop, skill 300</span></h3>' + head
            + "".join(row(p, end) for p, mid, end in use) + '</tbody></table>'
            '<h3 class="cg">Mid-level <span class="mut cgn">blueprint drop, skill 140</span></h3>' + head
            + "".join(row(p, mid) for p, mid, end in use) + '</tbody></table>'
            '<div class="fn">Placed at a campfire for an hourly group buff. Tradeable, so you can buy one instead of farming the boss. '
            'Mid / end-game split is by dungeon level.</div></section>')


GUIDE_SKIP_TYPES = {"Everyday Meals", "Miscellaneous Cuisines", "SEASON OF DISCOVERY", "Winter Veil Treats"}


EASY_PLACES = (("Stormwind City", "Ironforge", "Darnassus", "Elwynn Forest", "Dun Morogh", "Teldrassil") if R.FACTION == "Alliance"
               else ("Orgrimmar", "Thunder Bluff", "Undercity", "Durotar", "Mulgore", "Tirisfal Glades"))


def guide_kind(learn):
    """Which 'hard to get' group a recipe source belongs in, or None if any trainer / a home-city vendor has it."""
    l = learn.lower()
    if l.startswith("cooking trainer"):
        return None
    if "alliance" in l or "horde vendor only" in l:   # the other faction's vendor (the Alliance page's file says Horde)
        return "alliance"
    if l.startswith("drop"):
        return "drop"
    if l.startswith("quest"):
        return "quest"
    if "merchant's favor" in l:
        return "favor"
    if "alliance" in l:
        return "alliance"
    if any(p.lower() in l for p in EASY_PLACES) and " or " not in l and "," not in l.split(":", 1)[-1]:
        return None   # sold in a Horde city / starting zone - easy
    if any(p.lower() in l for p in EASY_PLACES):
        return None   # at least one easy vendor
    return "far"


def sec_cook_guide(m):
    """Hard-to-get cooking recipes only: drops, quests, faraway vendors, Merchant's Favor and Alliance-only recipes,
    with where a Horde cook gets each one (cooking_sources.csv - from wow.gg / method.gg, Nov 2026). Anything any cooking
    trainer teaches, or a vendor in a Horde city / starting zone sells, is left out."""
    src = list(csv.DictReader(open(os.path.join(HERE, R.fdata("cooking_sources.csv")), encoding="utf-8"), delimiter="|"))
    groups = {k: [] for k in ("drop", "quest", "far", "favor", "alliance")}
    try:   # Wowhead's Forever database beats the guides: the recipe item's real source (drop / vendor / quest)
        import wowhead_src
        wh = wowhead_src.load()
        fr = json.load(open(os.path.join(HERE, "forever_recipes.json"), encoding="utf-8"))
        wh_by_name = {r["name"][len("Recipe: "):].lower(): wh[int(rid)][1] for rid, r in fr.items()
                      if r.get("prof") == "Cooking" and int(rid) in wh and r["name"].startswith("Recipe: ")}
    except Exception:
        wh_by_name = {}
    for x in src:
        if x["recipe"].lower() in wh_by_name and "merchant's favor" not in x["learn"].lower():
            x = dict(x, learn=wh_by_name[x["recipe"].lower()])
        kind = guide_kind(x["learn"])
        if not kind:
            continue
        name, skill = x["recipe"], int(x["skill"])
        r = (m.by_name.get(("Cooking", name.lower())) or [None])[0]
        oid = r.get("item_id") if r else None
        now = m.ah(oid)[0] if oid else None
        farm = None
        if r and now:
            sell = now * (r.get("qty") or 1) * (1 - R.CUT)
            farm = sell - sum((m.vendor(i) or 0) * q for i, _, q in r["reagents"])
        cat = (r or {}).get("category") or ""
        eff = x["effect"] or (cat if cat and cat not in GUIDE_SKIP_TYPES else "")
        groups[kind].append(dict(name=name, skill=skill, learn=x["learn"], eff=eff, oid=oid if now else None, farm=farm))
    for v in groups.values():
        v.sort(key=lambda x: (x["skill"], x["name"]))

    def tr(x):
        nm = (f'<td class="nm" data-iid="{x["oid"]}">' if x["oid"] else '<td class="nm">') + R.esc(x["name"]) + '</td>'
        pf = f'<b class="up">{sm(x["farm"])}</b>' if x["farm"] and x["farm"] > 0 else '<span class="mut">-</span>'
        return (f'<tr>{nm}<td class="r">{x["skill"]}</td><td>{R.esc(x["eff"]) or "<span class=mut>-</span>"}</td>'
                f'<td>{R.esc(x["learn"])}</td><td class="r">{pf}</td>{lsc(m, x["oid"])}'
                + (vc(m, x["oid"]) if x["oid"] else '<td class="r mut">-</td>' * 3) + '</tr>')

    def grp(title, rows):
        return f'<tr class="grp"><td colspan="9"><b>{title}</b></td></tr>' + "".join(tr(x) for x in rows) if rows else ""

    camp_tbl = sec_campfire(m, CAMP_COOKING).replace('<span class="no">6</span>', '')
    return ('<h3 class="cg">Hard-to-get cooking recipes (Horde)</h3>'
            '<div class="mut cgn">Drops, quests, faraway vendors and rep recipes only - anything a cooking trainer teaches or a '
            'Horde city vendor sells is left out. Cooking cap: Expert Cookbook at 125 from Wulan (Desolace); 225-300 from the quest '
            'Clamlette Surprise, Dirge Quikcleave in Gadgetzan (character level 35). Trainers out in the world: Mudduk '
            '(Stranglethorn), Duhng (Barrens), Ortak Lomgok (Mount Hyjal), Gorg (Riverglades). Profit each = farm your own meat/fish. '
            'Sources: Wowhead&rsquo;s Forever database, wow.gg and method.gg (Nov 2026).</div>'
            '<table class="g"><thead><tr><th>Recipe</th><th class="r">Skill</th><th>Buff / use</th><th>Where to get it</th>'
            '<th class="r">Profit each</th><th class="r">Last sold (highest)</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th></tr></thead><tbody>'
            + grp("Drops", groups["drop"])
            + grp("Quests", groups["quest"])
            + grp("Faraway vendors", groups["far"])
            + grp("Merchant&rsquo;s Favor (Aza&rsquo;bek, near the Crossroads)", groups["favor"])
            + grp("Alliance-only vendors - look for the recipe on the AH", groups["alliance"])
            + '</tbody></table>' + camp_tbl)


TOP_COOK = 20


def sec_cooking(m):
    """Top cooking recipes by profit per craft, buying every mat - same columns as Top crafts."""
    best = {}
    for r in m.recipes:
        if r["prof"] != "Cooking" or not r.get("item_id"):
            continue
        oid = r["item_id"]
        now, qty = m.ah(oid)
        cost = m.recipe_cost(r)
        if not now or cost is None:
            continue
        ls = last_sold(m, oid)
        price = ls[1] if ls else now   # the highest price it really sold for in its latest hour of sales
        profit = price * (r.get("qty") or 1) * (1 - R.CUT) - cost
        if profit <= 0 or (oid in best and best[oid]["profit"] >= profit):
            continue
        mats = ", ".join(f'{q:g} {n}' for _, n, q in r["reagents"])
        best[oid] = dict(skill=craft_skill().get(str(r["id"])), oid=oid, makes=r.get("qty") or 1, now=now, qty=qty, cost=cost,
                         profit=profit, mats=mats, gear=False, price=price, ls=ls)
    res = sorted(best.values(), key=lambda x: -x["profit"])[:TOP_COOK]
    head = ('<table class="g"><thead><tr><th class="r">Profit per craft</th><th class="r">Mats cost</th><th>Makes</th><th class="r" title="profession skill needed to learn the recipe">Skill needed</th><th class="r">Last sold (highest)</th><th class="r">Cheapest now</th><th class="r">Listed</th>'
            '<th class="r">Listed/day (7d avg)</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th>Mats</th></tr></thead>')
    rows = "".join(craft_row(m, x) for x in res) or '<tr><td colspan="12" class="mut">nothing profitable right now</td></tr>'
    return ('<section><div class="sh"><span class="no">6</span><h2>Cooking</h2>'
            f'<span class="tag">top {TOP_COOK} recipes by profit per craft, buying all mats, after the 5% cut</span></div>'
            f'{head}<tbody>{rows}</tbody></table>'
            + sec_cook_guide(m) + '</section>')

TOP_CRAFTS = 10   # per profession
TOP_CRAFTS_MAX = 30   # 'Show top 30' button extends each list to this
XR_JS = ("var o=this.dataset.o!=='1';this.parentNode.previousElementSibling.querySelectorAll('tr.xr')"
         ".forEach(function(r){r.style.display=o?'':'none'});this.dataset.o=o?'1':'0';this.textContent=o?this.dataset.b:this.dataset.a")
CRAFT_MIN_SOLD = 10   # output must sell 10+ a day so you can list it right after crafting
GEAR_MIN_LISTED = 3   # crafted gear: 3+ on the AH right now
GEAR_MAX_MARKUP = 6   # and priced at most 6x its mats - above that it is a lone silly ask, not a market
GEAR_MIN_HOURS = 54   # and seen in 54+ of the last 72 hourly scans


_SOLD = None


def last_sold(m, iid):
    """(ts, highest unit price) from the most recent hour this item really sold, within 3 days; else None.
    Sales = listings that vanished early priced at or under the new cheapest (see forever_ah.save_sales)."""
    global _SOLD
    if _SOLD is None:
        _SOLD = {}
        try:
            import sqlite3
            con = sqlite3.connect(os.path.join(HERE, f"ah_{R.AH}.sqlite"))
            for ts, i, hi in con.execute("SELECT ts, item_id, hi FROM sales WHERE ts >= ? ORDER BY ts", (m.last - 3 * 86400,)):
                _SOLD[i] = (ts, hi)
            con.close()
        except Exception:
            pass
    return _SOLD.get(iid)


def ago(ts, now):
    h = max(0, round((now - ts) / 3600))
    return "this hour" if h == 0 else f"{h}h ago" if h < 48 else f"{h // 24}d ago"


_CS = None


def craft_skill():
    """{recipe id: profession skill needed to learn it} - craft_skill.json (Forever + classic recipe items, trainers)."""
    global _CS
    if _CS is None:
        try:
            _CS = json.load(open(os.path.join(HERE, "craft_skill.json"), encoding="utf-8"))
        except (OSError, ValueError):
            _CS = {}
    return _CS


def craft_row(m, x):
    makes = f' <span class="mut">x{x["makes"]:g}</span>' if x["makes"] > 1 else ''
    if x["ls"]:
        sold = f'<td class="r">{sm(x["price"])} <span class="mut">{ago(x["ls"][0], m.last)}</span></td>'
    else:
        sold = f'<td class="r mut" title="no sale seen yet - using the cheapest listing">~{sm(x["price"])}</td>'
    vol = ('<td class="r mut" title="gear: Blizzard gives no sold count">gear</td>' + tc(m, x["oid"]) + vnc(x["oid"])) if x["gear"] else vc(m, x["oid"])
    sk = f'<td class="r">{x["skill"]}</td>' if x.get("skill") else '<td class="r mut">-</td>'
    return (f'<tr><td class="r"><b class="up">{sm(x["profit"])}</b></td><td class="r">{sm(x["cost"])}</td><td class="nm" data-iid="{x["oid"]}">{R.esc(m.name(x["oid"]))}{makes}</td>{sk}{sold}'
            f'<td class="r">{sm(x["now"])}</td><td class="r">{x["qty"]}</td>{lc(m, x["oid"])}{vol}'
            f'<td class="mats">{R.esc(x["mats"])}</td></tr>')


RECIPE_PREFIX = ("Recipe: ", "Pattern: ", "Plans: ", "Schematic: ", "Formula: ", "Manual: ")
RG_GROUPS = (("drop", "Boss & mob drops"), ("world", "World drops - random, easiest to buy on the AH"), ("quest", "Quest rewards"),
             ("far", "Faraway vendors"), ("rep", "Reputation vendors"), ("alliance", "Alliance-only - buy on the AH"), ("horde", "Horde-only - buy on the AH"),
             ("forever", "New in Forever"))


def sec_recipe_guides(m):
    """Hard-to-get recipes for every crafting profession (cooking has its own in the Cooking section), Horde view:
    drops, quests, vendors outside the home cities/zones, reputation, Alliance-only. Data: recipe_sources.json
    (CMaNGOS classic DB + Questie NPC zones)."""
    try:
        src = json.load(open(os.path.join(HERE, R.fdata("recipe_sources.json")), encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    by = defaultdict(lambda: defaultdict(list))
    for rid, r in src.items():
        if r["prof"] == "Cooking":
            continue
        k = r["kind"]
        if k == "city" or (k == "far" and all(any(p in part for p in EASY_PLACES) for part in r["where"].split("; "))):
            continue   # a home-city / starting-zone vendor sells it - not hard to get
        if k == "drop" and r["where"].startswith("world drop"):
            k = "world"
        by[r["prof"]][k].append((int(rid), r))
    try:   # recipes new in Forever (not in the classic database) - Blizzard item data: skill, binds on pickup, output
        fr = json.load(open(os.path.join(HERE, "forever_recipes.json"), encoding="utf-8"))
    except (OSError, ValueError):
        fr = {}
    try:   # where each Forever recipe comes from, per Wowhead's Forever database
        import wowhead_src
        wh = wowhead_src.load()
    except Exception:
        wh = {}
    seen = set()
    for rid, r in sorted(fr.items(), key=lambda x: int(x[0])):
        if r["prof"] in (None, "Cooking") or rid in src or (r["prof"], r["name"]) in seen:
            continue
        seen.add((r["prof"], r["name"]))
        whs = wh.get(int(rid))
        by[r["prof"]]["forever"].append((int(rid), dict(r, where=(
            (whs[1] + ("; binds on pickup" if r.get("bop") else "")) if whs else
            "binds on pickup - learn it yourself; source not documented yet" if r.get("bop")
            else "tradeable - check the AH; source not documented yet"))))
    out = ""
    for prof in sorted(by):
        rows = ""
        for k, title in RG_GROUPS:
            lst = sorted(by[prof].get(k, []), key=lambda x: (x[1]["skill"] or 0, x[1]["name"]))
            if not lst:
                continue
            rows += f'<tr class="grp"><td colspan="5"><b>{title}</b> <span class="mut">{len(lst)}</span></td></tr>'
            for rid, r in lst:
                name = r["name"]   # the recipe itself ("Recipe: Caustic Smog Potion"), charted as the recipe item
                now = m.ah(rid)[0] or m.gear_now(rid)[0]
                seen_ah = rid in m.rows or rid in m.gear
                nm = (f'<td class="nm" data-iid="{rid}">{R.esc(name)}</td>' if seen_ah else f'<td class="nm">{R.esc(name)}</td>')
                rows += (f'<tr>{nm}<td class="r">{r["skill"] or "-"}</td>'
                         f'<td class="r">{sm(now) if now else "-"}</td>{lsc(m, rid)}<td class="mats">{R.esc(r["where"])}</td></tr>')
        n = sum(len(v) for v in by[prof].values())
        out += (f'<h3 class="cg" style="text-align:center">Hard-to-get {R.esc(prof)} recipes (Horde) <span class="mut cgn">{n}</span></h3>'
                '<table class="g"><thead><tr><th>Recipe</th><th class="r">Skill</th><th class="r">Recipe on AH</th><th class="r">Last sold (highest)</th>'
                f'<th>Where to get it</th></tr></thead><tbody>{rows}</tbody></table>')
    if out:
        out = ('<h3 class="cg" style="margin-top:22px;text-align:center">Hard-to-get recipes by profession</h3>'
               '<div class="mut cgn">Drops, quests, vendors outside the Horde cities and starting zones, reputation and '
               'Alliance-only recipes. Anything a trainer teaches or a home vendor sells is left out. Recipe on AH = cheapest '
               'copy of the recipe itself listed right now. Source: CMaNGOS classic database + Questie NPC zones; '
               'New in Forever = recipes added by Forever (Blizzard item data, sources from Wowhead&rsquo;s Forever database), listed even when none are on the AH.</div>') + out
    return out


def dsl_section(m):
    try:
        import dsl
        return dsl.sec_dsl(m, sm)
    except Exception as e:   # the guide must never break the hourly report
        print("DSL guide skipped:", e)
        return ""


UTIL_GROUPS = ["PvP and combat tricks", "Getting around", "Weapons and gear with cool procs", "Fun and toys"]


def sec_utility(m):
    """Cool utility items: PvP tricks, movement, camp/leveling tools, fun - classic and Forever. utility_items.json
    (hand-picked; ability text from Blizzard item data). Price = cheapest on AH 113 now, else when it was last seen."""
    try:
        items = json.load(open(os.path.join(HERE, "utility_items.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    def price_cells(x):
        iid = x["id"]
        if True:
            now, qty = m.ah(iid)
            gear = not now
            if gear:
                now, qty = m.gear_now(iid)
            hist = m.series(iid, gear=gear) if (m.rows.get(iid) or m.gear.get(iid)) else []
            hist = [(t, p) for t, p in hist if t >= m.last - 7 * 86400 and p]
            usual = statistics.median(p for _, p in hist) if hist else None
            if x["bop"]:
                price = (f'<td class="mut" colspan="2" style="white-space:normal;text-align:right">{R.esc(x["src"])}</td>' if x.get("src")   # where to get it (Wowhead Forever)
                         else '<td class="r mut" colspan="2">binds on pickup - source not checked yet</td>')
            elif now:
                price = f'<td class="r">{sm(now)}</td><td class="r">{qty}</td>'
            elif hist:
                price = f'<td class="r mut">not listed <span title="last seen">({ago(hist[-1][0], m.last)})</span></td><td class="r">0</td>'
            else:
                price = '<td class="r mut">not seen yet</td><td class="r">0</td>'
            return price + lsc(m, iid) + f'<td class="r">{sm(usual) if usual and not x["bop"] else "-"}</td>'

    def row(x, extra=""):
        return (f'<tr><td class="nm" data-iid="{x["id"]}">{R.esc(x["name"])}</td>{price_cells(x)}{extra}'
                f'<td class="mats" style="white-space:normal;min-width:260px">{R.esc(x["what"])}</td></tr>')
    crafted = lambda x: "(crafted" in x["what"]
    made_by = lambda x: f'<td>{R.esc(", ".join(sorted({r["prof"] for r in m.by_out.get(x["id"], [])})) or "-")}</td>'
    rows = crows = ""
    for g in UTIL_GROUPS:
        lst = [x for x in items if x["group"] == g and not crafted(x)]
        if lst:
            rows += f'<tr class="grp"><td colspan="6"><b>{R.esc(g)}</b> <span class="mut">{len(lst)}</span></td></tr>' + "".join(row(x) for x in lst)
        lst = [dict(x, what=re.sub(r"\s*\(crafted[^)]*\)", "", x["what"])) for x in items if x["group"] == g and crafted(x)]
        if lst:
            crows += f'<tr class="grp"><td colspan="7"><b>{R.esc(g)}</b> <span class="mut">{len(lst)}</span></td></tr>' + "".join(row(x, made_by(x)) for x in lst)
    prow = ""
    try:   # every new-in-Forever craft with a Use or special passive effect, by profession - no other filters
        prof = [x for x in json.load(open(os.path.join(HERE, "forever_prof_items.json"), encoding="utf-8")) if not is_camp_item(x)]
    except (OSError, ValueError):
        prof = []
    for pn in sorted({x["prof"] for x in prof}):
        lst = [x for x in prof if x["prof"] == pn]
        prow += f'<tr class="grp"><td colspan="7"><b>{R.esc(pn)}</b> <span class="mut">{len(lst)}</span></td></tr>' + "".join(
            row(x, f'<td class="r">{R.esc(x["use_req"]) if x["use_req"] else "-"}</td>') for x in lst)
    return ('<section><div class="sh"><h2>Far Away Recipes &amp; Items</h2><span class="tag">new in Forever, crafts, profession items and hard-to-get recipes</span></div>'
            '<div class="lk hgf"><input type="search" placeholder="Search this section, e.g. Arcanite or Alchemy" autocomplete="off"></div>'
            '<h3 class="cg" style="margin-top:12px;text-align:center">New in Forever</h3>'
            '<div class="mut cgn">Hand-picked items added in WoW Forever (not in classic) that anyone can get - no crafting or '
            'profession skill - with cool Use abilities or passive effects. Ability text is from Blizzard&rsquo;s Forever item data.</div>'
            '<table class="g"><thead><tr><th>Item</th><th class="r">Cheapest now</th><th class="r">Listed</th><th class="r">Last sold (highest)</th>'
            f'<th class="r">Usual (7d)</th><th>What it does</th></tr></thead><tbody>{rows}</tbody></table>'
            + (f'<div class="mut cgn">Crafts added in Forever with cool Use abilities - anyone can use them, buy them on the AH.</div>'
               '<table class="g"><thead><tr><th>Item</th><th class="r">Cheapest now</th><th class="r">Listed</th><th class="r">Last sold (highest)</th>'
               f'<th class="r">Usual (7d)</th><th>Made by</th><th>What it does</th></tr></thead><tbody>{crows}</tbody></table>'
               if crows else '')
            + (f'<h3 class="cg" style="margin-top:18px;text-align:center">New profession items</h3>'
               '<div class="mut cgn">Crafts added in Forever for level 50+ (needs level 50+ or skill 250+) that have a Use ability or a special passive effect, by the '
               'profession that makes it - including ones that need a profession to use or bind on pickup.</div>'
               '<table class="g"><thead><tr><th>Item</th><th class="r">Cheapest now</th><th class="r">Listed</th><th class="r">Last sold (highest)</th>'
               f'<th class="r">Usual (7d)</th><th class="r">Needs to use</th><th>What it does</th></tr></thead><tbody>{prow}</tbody></table>'
               if prow else '') + sec_recipe_guides(m) + '</section>')


_CANDS = {}


def craft_candidates(m):
    """Every profitable craft whose output really sells (the Top crafts rules), one dict per recipe. Cached per Market."""
    if id(m) in _CANDS:
        return _CANDS[id(m)]
    cd = set()
    for r in csv.DictReader(open(os.path.join(HERE, "recipes.csv"), encoding="utf-8")):
        if float(r["cooldown_hours"] or 0) > 0:
            cd |= {r["recipe"].strip().lower(), r["output"].strip().lower()}
    cand = []
    for r in m.recipes:
        oid = r.get("item_id")
        if not oid or r["name"].lower() in cd or r["name"].lower().startswith("transmute") or m.name(oid).lower() in cd:
            continue
        if one_time_buy(m, oid) and (m.name(oid).lower() in DURABLE - CAMP_FEATURES or (sold_day(m, oid) or 0) < USED_UP_SOLD):   # a device selling 100+ a day gets used up (camp features like Fishing Hut) - keep it
            continue
        now, qty = m.ah(oid)
        gear = False
        if now:
            v = [p for _, p in clean(m, oid)]
            price = min(now, statistics.median(v)) if len(v) >= 15 else now   # a spike right now doesn't count
            sold = sold_day(m, oid)
            if not sold or sold < CRAFT_MIN_SOLD:
                continue
        else:   # crafted gear (one per listing): Blizzard gives no sold count, so ask for a steady market instead
            now, qty = m.gear_now(oid)
            if not now or qty < GEAR_MIN_LISTED:
                continue
            hist = [(t, p) for t, p in m.series(oid, gear=True) if t >= m.last - 3 * 86400]
            if len(hist) < GEAR_MIN_HOURS:   # listed most hours of the last 3 days = people keep buying and relisting it
                continue
            price = min(now, statistics.median(p for _, p in hist))   # cheapest ask, never above its usual
            gear = True
        cost = m.recipe_cost(r)
        if cost is None:
            continue
        ls = last_sold(m, oid)
        if ls:   # what it really sold for: the highest price paid in its latest hour of sales
            price = ls[1]
        if gear and price > GEAR_MAX_MARKUP * cost:
            continue
        profit = price * (r.get("qty") or 1) * (1 - R.CUT) - cost
        if profit <= 0:
            continue
        mats = ", ".join(f'{q:g} {n}' for _, n, q in r["reagents"])
        cand.append(dict(skill=craft_skill().get(str(r["id"])), oid=oid, prof=r["prof"], makes=r.get("qty") or 1, now=now, qty=qty, cost=cost, profit=profit, mats=mats, gear=gear, price=price, ls=ls,
                         reagents=r["reagents"]))
    _CANDS[id(m)] = cand
    return cand


def sec_crafts(m, shown=()):
    """Top 10 crafts per profession by profit per craft (buying every mat at today's cheapest), cooldown recipes left out."""
    cand = craft_candidates(m)
    best = {}
    for x in cand:   # one line per item, its most profitable recipe
        if x["oid"] not in best or best[x["oid"]]["profit"] < x["profit"]:
            best[x["oid"]] = x
    byprof = defaultdict(list)
    for x in best.values():
        byprof[x["prof"]].append(x)
    for v in byprof.values():
        v.sort(key=lambda x: -x["profit"])
    head = ('<table class="g"><thead><tr><th class="r">Profit per craft</th><th class="r">Mats cost</th><th>Makes</th><th class="r" title="profession skill needed to learn the recipe">Skill needed</th><th class="r">Last sold (highest)</th><th class="r">Cheapest now</th><th class="r">Listed</th>'
            '<th class="r">Listed/day (7d avg)</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th>Mats</th></tr></thead>')
    out = ""
    for prof in sorted(byprof, key=lambda p: -byprof[p][0]["profit"]):   # profession with the best craft first
        top = byprof[prof][:TOP_CRAFTS]
        more = byprof[prof][TOP_CRAFTS:TOP_CRAFTS_MAX]
        rows = "".join(craft_row(m, x) for x in top)
        rows += "".join(craft_row(m, x).replace("<tr>", '<tr class="xr" style="display:none">', 1) for x in more)
        n1, n2 = len(top), len(top) + len(more)
        btn = ('<div style="text-align:center;margin:6px 0 14px"><button type="button" style="cursor:pointer;padding:4px 14px;'
               'border-radius:6px;border:1px solid #30363d;background:#161b22;color:#c9d1d9" '
               f'data-a="Show top {n2}" data-b="Show top {n1} only" onclick="{XR_JS}">Show top {n2}</button></div>') if more else ''
        out += f'<h3 class="cg">{R.esc(prof)} <span class="mut cgn">top {len(top)} by profit per craft</span></h3>{head}<tbody>{rows}</tbody></table>{btn}'
    out = out or '<div class="mut">nothing profitable right now</div>'
    return ('<section><div class="sh"><span class="no">7</span><h2>Top crafts</h2>'
            f'<span class="tag">top {TOP_CRAFTS} per profession by profit per craft, buying all mats - no cooldowns. Manipulated items stay in with their badge. Profit uses the highest price it actually sold for in its latest hour of sales (~ = no sale seen yet, cheapest listing used). Gear must be listed 3+ and steadily on the AH</span></div>'
            + out + '</section>')


WOOD_NOTE = {"Thick Logs": "cooking supply vendors (Xen'to Orgrimmar, Ronald Burch Undercity, Aza'bek Barrens) about 20g; vendor buys back at 5g",
             "Star Wood": "trade supplies vendors", "Simple Wood": "trade supplies vendors"}
CAMP_BUY = {"Thick Logs": 130000, "Expert Campfire Kit": 150000}   # buy alert at or under (copper)


def camp_buys(m):
    """[(name, now, target)] for campfire goods priced at or under their buy target right now."""
    out = []
    for n, tgt in CAMP_BUY.items():
        iid = m.name_id.get(n.lower())
        now = m.ah(iid)[0] if iid else None
        if now and now <= tgt:
            out.append((n, now, tgt))
    return out


def sec_camp_cooking(m, oven=True):
    """Cooking's camping craftables (campfire kits, oven, feast) plus the woods they need - lives inside the Cooking section."""
    def usual(iid):
        r = sorted(x[1] for x in m.rows.get(iid, []) if x[0] >= m.last - 3 * 86400 and x[1])
        return r[len(r) // 2] if r else None
    buys = {n for n, _, _ in camp_buys(m)}
    def nm(iid, extra=""):
        n = m.name(iid)
        return (f'<td class="nm" data-iid="{iid}">{R.esc(n)}{extra}'
                + (' <span class="badge tgt">Buy target</span>' if n in buys else '') + '</td>')
    rows = []
    for r in (r for r in m.recipes if r["prof"] == "Cooking" and (r.get("category") or "") == "Camping" and r.get("item_id")
              and (m.name(r["item_id"]) in CAMP_COOK_KEEP) == oven):
        oid = r["item_id"]
        now, q = m.ah(oid)
        cost = m.recipe_cost(r)
        ls = last_sold(m, oid)
        price = ls[1] if ls else now   # same as Top crafts: the highest price it really sold for in its latest hour of sales
        sell = price * (r.get("qty") or 1) * (1 - R.CUT) if price else None
        prof = None if sell is None or cost is None else sell - cost
        sk = re.search(r"\((\d+)\)", (m.items.get(oid) or {}).get("skill") or "")
        mats = ", ".join(f"{q_:g} {n}" for _, n, q_ in r["reagents"])
        pc = '<span class="mut">-</span>' if prof is None else f'<b class="{"up" if prof > 0 else "dn"}">{"" if prof > 0 else "-"}{sm(abs(prof))}</b>'
        rows.append((-(prof if prof is not None else -1e15),
                     f'<tr><td class="r">{pc}</td><td class="r">{sm(cost) if cost else "-"}</td>{nm(oid)}<td class="r">{sk.group(1) if sk else "-"}</td>'
                     f'{lsc(m, oid)}<td class="r">{sm(now) if now else "-"}</td><td class="r">{q}</td>{vc(m, oid)}'
                     f'<td class="mats">{R.esc(mats)}</td></tr>'))
    rows = [x for _, x in sorted(rows, key=lambda x: x[0])]   # most profit per craft first
    wood = []
    for n in (() if oven else ("Thick Logs", "Star Wood", "Simple Wood")):
        iid = m.name_id.get(n.lower())
        if not iid:
            continue
        now, q = m.ah(iid)
        it = m.items.get(iid) or {}
        tgt = CAMP_BUY.get(n)
        note = WOOD_NOTE.get(n, "") + (f" &middot; buy at {sm(tgt)} or less" if tgt else "")
        wood.append(f'<tr><td class="r mut">-</td><td class="r mut">vendor {sm(it["buy"]) if it.get("buy") else "-"}</td>{nm(iid, " <span class=mut>(wood)</span>")}<td class="r">-</td>'
                    f'{lsc(m, iid)}<td class="r">{sm(now) if now else "-"}</td><td class="r">{q}</td>{vc(m, iid)}'
                    f'<td class="mats mut">{note}</td></tr>')
    if not rows and not wood:
        return ""
    return (f'<h3 class="sub">{"Iron Oven (camp feature)" if oven else "Campfire craftables"}</h3>'
            '<table class="g"><thead><tr><th class="r">Profit per craft</th><th class="r">Mats cost</th><th>Makes</th><th class="r" title="profession skill needed to learn the recipe">Skill needed</th><th class="r">Last sold (highest)</th><th class="r">Cheapest now</th><th class="r">Listed</th>'
            '<th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th>Mats</th></tr></thead>'
            f'<tbody>{"".join(rows)}{"".join(wood)}</tbody></table>'
            '<div class="fn">Profit per craft = the highest price it last sold for (else the cheapest listing) after the 5% cut minus buying the mats at today&rsquo;s cheapest. '
            'Thick Logs cost about 20g at cooking supply vendors - more than a kit sells for - so only AH logs under ~15g pay. '
            '<span class="badge tgt">Buy target</span> = at or under the buy target (Thick Logs 13g, Expert Campfire Kit 15g).</div>')


CAMP_COOKING = ("Cooking", "Fishing")   # their camp features stay in the Cooking section
CAMP_COOK_KEEP = {"Iron Oven", "Fishing Rack", "Fishing Hut", "Fish Bowl"}
CAMP_RE = re.compile(r"campfire|camp feature|cooking fire", re.I)


def is_camp_item(x):
    return bool(CAMP_RE.search(x.get("what") or "")) and x["name"] not in CAMP_COOK_KEEP and x["prof"] != "Fishing"


def sec_campfires(m):
    """Campfires tile: every camp feature (crafted or dropped) except the Iron Oven and fishing ones, plus the campfire kits, logs and dungeon drops."""
    try:
        allp = json.load(open(os.path.join(HERE, "forever_prof_items.all.json"), encoding="utf-8"))
    except (OSError, ValueError):
        allp = []
    feats = [x for x in allp if is_camp_item(x)]
    try:
        camp_rc = json.load(open(os.path.join(HERE, "camp_recipes.json"), encoding="utf-8"))
    except (OSError, ValueError):
        camp_rc = {}
    drop = {}
    for p, mid, end in CAMP:
        for item, boss, place in (mid, end):
            drop[item] = " - ".join(w for w in (boss, place) if w)
    rec = {}
    for r in m.recipes:
        if r.get("item_id"):
            rec.setdefault(r["item_id"], r)
    def row(x):
        iid = x["id"]
        now, qty = m.ah(iid)
        r = rec.get(iid)
        cost = m.recipe_cost(r) if r else None
        ls = last_sold(m, iid)
        price = ls[1] if ls else now
        profit = price * (r.get("qty") or 1) * (1 - R.CUT) - cost if (r and price and cost is not None) else None
        cr = camp_rc.get(str(iid))
        sk = (r and craft_skill().get(str(r["id"]))) or (cr or {}).get("sk")
        pc = ('<td class="r mut">-</td>' if profit is None else
              f'<td class="r"><b class="{"up" if profit > 0 else "dn"}">{"" if profit > 0 else "-"}{sm(abs(profit))}</b></td>')
        if ls:
            sold = f'<td class="r">{sm(ls[1])} <span class="mut">{ago(ls[0], m.last)}</span></td>'
        else:
            sold = '<td class="r mut">-</td>'
        mats = ", ".join(f'{q:g} {n}' for _, n, q in r["reagents"]) if r else (
            f'blueprint drops: {drop[x["name"]]}' if drop.get(x["name"]) else "not craftable")
        return (f'<tr>{pc}<td class="r">{sm(cost) if cost is not None else "-"}</td><td class="nm" data-iid="{iid}">{R.esc(x["name"])}</td>'
                f'<td class="r">{sk or "-"}</td>{sold}<td class="r">{sm(now) if now else "-"}</td><td class="r">{qty if now else 0}</td>'
                f'{vc(m, iid)}<td class="mats">{R.esc(mats)}</td></tr>')
    head = ('<table class="g"><thead><tr><th class="r">Profit per craft</th><th class="r">Mats cost</th><th>Makes</th><th class="r" title="profession skill needed to learn the recipe">Skill needed</th><th class="r">Last sold (highest)</th><th class="r">Cheapest now</th><th class="r">Listed</th>'
            '<th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th>Mats</th></tr></thead>')
    out = ""
    for pn in sorted({x["prof"] for x in feats}):
        lst = [x for x in feats if x["prof"] == pn]
        out += f'<h3 class="cg">{R.esc(pn)} <span class="mut cgn">{len(lst)} camp items</span></h3>{head}<tbody>' + "".join(row(x) for x in lst) + '</tbody></table>'
    return ('<section><div class="sh"><h2>Campfires</h2><span class="tag">campfire kits, camp features, logs and the dungeon drops</span></div>'
            '<div class="mut cgn">Everything you place at a campfire in WoW Forever, by profession. The Iron Oven and fishing camp features '
            'are in the Cooking section.</div>'
            + out
            + sec_camp_cooking(m, oven=False)
            + sec_campfire(m, [p for p, _, _ in CAMP if p != "Cooking"]).replace('<span class="no">6</span>', '').replace('<section>', '', 1).replace('</section>', '')
            + '</section>')


BUY_MIN_DAYS = 4   # need 4+ days of history before calling anything a Buy
SLIDE_WEEK = 0.90   # this week's middle price under 90% of last week's = sliding (Hammy 12-16: never call a falling item a buy)


def sliding(m, iid):
    """True when the long trend is down: this week's median price is under 90% of last week's, or two weeks in a row
    each lower than the one before. A 'cheap vs usual' price inside a slide is not a dip."""
    rows = [(t, p) for t, p, *_ in (getattr(m, "rows_long", None) or m.rows).get(iid, []) if p]
    wk = {}
    for t, p in rows:
        wk.setdefault((m.last - t) // (7 * 86400), []).append(p)
    med = [statistics.median(wk[k]) if len(wk.get(k, [])) >= 12 else None for k in range(3)]
    w0, w1, w2 = med
    if w0 and w1 and w0 < SLIDE_WEEK * w1:
        return True
    return bool(w0 and w1 and w2 and w0 < 0.97 * w1 and w1 < 0.97 * w2)


def fresh_dip(m, cs, usual, iid=None):
    """Buy = a fresh dip under a steady price. Not when: too new to know, the last day has been low all day, or the price
    has been stepping down day after day (each day's middle price lower than the day before - a slide, not a dip)."""
    if cs[0][0] > m.last - BUY_MIN_DAYS * 86400:
        return False
    if iid and sliding(m, iid):
        return False
    days = []
    for k in range(3):   # middle price of the last 24h, the 24h before that, and the 24h before that
        v = [p for t, p in cs if m.last - (k + 1) * 86400 < t <= m.last - k * 86400]
        days.append(statistics.median(v) if len(v) >= 4 else None)
    d0, d1, d2 = days
    if d0 and d0 <= 0.85 * usual:
        return False
    if d0 and d1 and d0 < 0.92 * d1:                       # dropped 8%+ day over day
        return False
    if d0 and d1 and d2 and d0 < 0.97 * d1 and d1 < 0.97 * d2:   # two down days in a row
        return False
    return True


def fresh_peak(m, cs, usual, now):
    """Sell = a fresh spike at its highs over a steady price. Not when: too new to know, it's not near its 7-day high,
    the last day has been high all day (a new level), or the price has been stepping up day after day (a climb, not a spike)."""
    if cs[0][0] > m.last - BUY_MIN_DAYS * 86400:
        return False
    if now < 0.9 * max(p for t, p in cs if t >= m.last - 7 * 86400):
        return False
    days = []
    for k in range(3):
        v = [p for t, p in cs if m.last - (k + 1) * 86400 < t <= m.last - k * 86400]
        days.append(statistics.median(v) if len(v) >= 4 else None)
    d0, d1, d2 = days
    if d0 and d0 >= 1.15 * usual:
        return False
    if d0 and d1 and d0 > 1.08 * d1:                       # up 8%+ day over day
        return False
    if d0 and d1 and d2 and d0 > 1.03 * d1 and d1 > 1.03 * d2:   # two up days in a row
        return False
    return True


def price_badge(m, iid):
    """Where the price is now vs its weekly usual (median of the last 7 days, listing gaps removed)."""
    cs = clean(m, iid)
    s = [p for _, p in cs]
    now = m.ah(iid)[0]
    if len(s) < 15 or not now:
        return ""
    usual = statistics.median(s)
    r = now / usual
    for lo, cls, label in PRICE_BADGES:
        if (lo >= 1 and r >= lo) or (lo < 1 and r <= lo):
            if cls == "buy" and not fresh_dip(m, cs, usual, iid):
                cls, label = "mdn", "Moving down"
            if cls == "sell" and not fresh_peak(m, cs, usual, now):
                cls, label = "mup", "Moving up"
            return f' <span class="badge {cls}">{label}</span>'
    return ""


def flip_badge(m, iid, cols):
    """Flip-list style badge for items kept out of the flip list (cooldown items): same streak rule and price check."""
    rank, status, _ = flip_status(m, iid, cols)
    s = [p for _, p in clean(m, iid)]
    if not rank or len(s) < 15 or statistics.median(s) < FLIP_MIN:
        return ""
    if rank < 2:   # only Certified flip gets a badge
        return ""
    return f' <span class="badge cert">{status}</span>'


def sec_cooldowns(m, cds, cols):
    rows, seen = [], set()
    last = cols[-1]
    for c in cds:
        rows.append(f'<tr class="grp"><td colspan="{6 + 2 * len(cols)}"><b>{R.esc(c["recipe"])}</b> '
                    f'<span class="mut">{R.esc(c["prof"])} {c["cd"]:.0f}h</span>'
                    + (f'<span class="pr">+{sm(c["profit"])} ({sm(c["per_day"])}/day)</span></td></tr>' if c["profit"] >= 0 else
                     f'<span class="pr dn">loses {sm(-c["profit"])} - sell the inputs instead</span></td></tr>'))
        for iid, nm, lab, note in ([(c["oid"], c["oname"], "", "")] + [(i, n, "in", "") for i, n, _ in c["ins"]]):
            if not iid or not m.ah(iid)[0]:
                continue
            rows.append(f'<tr><td class="nm {lab}" data-iid="{iid}">{R.esc(m.name(iid))}<span class="mut">{note}</span>{flip_badge(m, iid, cols)}</td><td class="r now">{sm(m.ah(iid)[0])}</td>{lsc(m, iid)}{lc(m, iid)}{vc(m, iid)}'
                        f'{hilo_cells(m, iid, cols)}</tr>')
    return ('<section><div class="sh"><span class="no">4</span><h2>Profession Cooldowns</h2>'
            '<span class="tag">1g+ profit, best per day first - flip badges use the same rules as the flip list</span></div>'
            f'<table class="g">{thead([("Makes / uses", "nm"), ("Now", "r"), ("Last sold (highest)", "r"), ("Listed/day (7d avg)", "r"), ("Sold/day (7d avg)", "r"), ("Sold today", "r")], cols, last)}'
            '<tbody>' + "".join(rows) + '</tbody></table></section>')


def kit_cost(m, r):
    """(cost of one craft, [notes]) for the kit totals: every mat counts. A mat that's not on the AH or at a vendor
    (rods are made by blacksmiths) is priced at its mats via any profession's recipe; still unknown = None."""
    tot, notes = 0, []
    for iid, x, q in r["reagents"]:
        c, _ = m.cost(iid, r["prof"])
        if c is None:
            for r2 in m.by_out.get(iid, []):
                c2 = m.recipe_cost(r2)
                if c2 is not None and (c is None or c2 / (r2.get("qty") or 1) < c):
                    c = c2 / (r2.get("qty") or 1)
                    how = f"{x}: not on the AH - made by {r2['prof'].lower()} from " + ", ".join(f"{qq:g} {n2}" for _, n2, qq in r2["reagents"]) + f" (~{sm(c)})"
            if c is None:
                return None, []
            notes.append(how)
        tot += c * q
    return tot, notes


PLAYS_MAPS = [("plays_azshara_water.webp", "Patch of Elemental Water pools in Azshara (Bay of Storms)")]   # shown at the bottom of Hammy's Plays


def plays_maps():
    out = ""
    for fn, alt in PLAYS_MAPS:
        try:
            b = base64.b64encode(open(os.path.join(HERE, fn), "rb").read()).decode()
        except OSError:
            continue
        out += (f'<div style="margin-top:18px;text-align:center"><img src="data:image/webp;base64,{b}" alt="{R.esc(alt)}" '
                'style="max-width:100%;height:auto;border-radius:8px"></div>')
    return out




def plays_future(m):
    """Future crafts: ingredients already in the world that we expect to at least 2.5x once a craft that isn't out yet
    releases (our own research, future_crafts.txt: ingredient|goes into|expected rise|why), priced from the latest scan."""
    rows = []
    try:
        lines = open(os.path.join(HERE, "future_crafts.txt"), encoding="utf-8").read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        if line.startswith("#") or line.count("|") < 3:
            continue
        nm, goes, when, why, now_use = ([x.strip() for x in line.split("|", 4)] + [""])[:5]
        dt = re.search(r"\d{4}-\d{2}-\d{2}", when)   # a play stays listed until its release date has passed
        if dt and datetime.strptime(dt.group(), "%Y-%m-%d").date() < date.today():
            continue
        hit = m.con.execute("SELECT item_id FROM iteminfo WHERE name=? COLLATE NOCASE", (nm,)).fetchone()
        if not hit:
            continue
        iid = hit[0]
        now = m.ah(iid)[0]
        wk = sorted(x[1] for x in m.rows.get(iid, []) if x[1])
        usual = wk[len(wk) // 2] if wk else None
        sd = sold_day(m, iid)
        rows.append(f'<div class="fc"><div class="fct"><span class="fcn" data-iid="{iid}">{R.esc(m.name(iid))}</span>'
                    f'<span class="badge kitp">{R.esc(when)}</span></div>'
                    f'<div class="fcp"><div><span>Cheapest now</span><b>{sm(now) if now else "-"}</b></div>'
                    f'<div><span>Usual (7d)</span><b>{sm(usual) if usual else "-"}</b></div>'
                    f'<div><span>2.5x usual</span><b class="up">{sm(2.5 * usual) if usual else "-"}</b></div>'
                    f'<div><span>Sold/day (7d avg)</span><b>{f"{sd:,.0f}" if sd is not None else "-"}</b></div></div>'
                    + (f'<div class="fcl"><span class="mut">Current main use:</span> {R.esc(now_use)}</div>' if now_use else '')
                    + f'<div class="fcl mut">Goes into (not out yet):</div>'
                    + "".join(f'<div class="fcu"><b>{R.esc(c.partition(":")[0].strip())}</b>'
                              + (f' - {R.esc(c.partition(":")[2].strip())}' if c.partition(":")[2].strip() else '') + '</div>'
                              for c in goes.split(";") if c.strip())
                    + f'<div class="fcl mut">{R.esc(why)}</div></div>')
    css = ('<style>.fcw{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:10px;margin-top:6px}'
           '.fc{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--band);white-space:normal}'
           '.fct{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}'
           '.fcn{font-size:1.25em;font-weight:700}.fct .badge.kitp{margin-left:0}'
           '.fcp{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:8px 0}'
           '.fcp div{display:flex;flex-direction:column}.fcp span{color:var(--mut);font-size:.85em}.fcp b{font-size:1.1em}'
           '.fcl{margin-top:4px;line-height:1.4}.fcu{margin:3px 0 0 10px;line-height:1.4}'
           '@media(max-width:520px){.fcp{grid-template-columns:repeat(2,1fr)}}</style>')
    return (css + '<h3 class="cg" style="margin-top:18px;text-align:center">Long Holds</h3>'
            '<div class="fcw">' + ("".join(rows) or '<div class="mut" style="text-align:center">No long holds right now.</div>') + '</div>'
            '<div class="mut" style="text-align:center;margin-top:4px">Tap a name for its price chart. Dates are estimates.</div>')

FARM_MIN_KILLS = 100   # Wowhead needs 100+ recorded kills of a mob before its drop rates count
FARM_MIN_LEVEL = 50    # level 50+ mobs (new Forever dungeons list no level - they get their own row)
FARM_MIN_GOLD = 1000   # a spot must make 10s+ a kill to be listed
FARM_CLOSE = 0.6       # other mobs in a level band are listed when they make 60%+ of the band's best
FARM_PER_BAND = 3
FARM_RAIDS = {2717, 2677, 1977, 3428, 3429, 3456, 2159}   # raid instances - not a farm spot
FARM_SKIP = {"Goraluk Anvilcrack", "Jaz"}   # one-per-run dungeon bosses Wowhead doesn't flag as bosses


def plays_farm(m):
    """Farm Spots: the best level 50+ mobs per 2-level band by average AH gold per kill, in three lists (open-world
    non-elites, open-world elites, dungeons). Drop rates are Wowhead WoW Forever's recorded loot (farm_drops.json, from its item pages'
    Dropped by lists); prices are the usual (7-day median) AH price after the cut."""
    try:
        fd = json.load(open(os.path.join(HERE, "farm_drops.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    def usual(iid):
        r = sorted(x[1] for x in m.rows.get(iid, []) if x[1]) or sorted(x[1] for x in m.gear.get(iid, []) if x[1])
        return r[len(r) // 2] if r else None
    price = {i: usual(i) for n in fd["npcs"].values() for i, _, _ in n[7]}
    zones, dung = fd.get("zones", {}), set(fd.get("dungeons", []))
    groups = defaultdict(lambda: defaultdict(list))   # 0 open-world non-elite / 1 open-world elite / "d" dungeon -> band -> rows
    for nid, (name, cls, boss, loc, lo, hi, kills, drops) in fd["npcs"].items():
        if boss or cls not in (0, 1) or kills < FARM_MIN_KILLS or loc in FARM_RAIDS or name in FARM_SKIP                 or (lo and lo < FARM_MIN_LEVEL):
            continue
        per = sorted(((c / kills * st * price[i] * (1 - R.CUT), i, c / kills) for i, c, st in drops if price.get(i)), reverse=True)
        gold = sum(x[0] for x in per)
        band = min(60, lo // 2 * 2) if lo else 0
        groups["d" if loc in dung else cls][band].append((gold, int(nid), name, loc, lo, hi, per))
    out = ""
    for key, title in ((0, "Non-elites - open world"), (1, "Elites - open world"), ("d", "Dungeons")):
        rows = []
        for band in sorted(groups[key], key=lambda b: (b == 0, b)):
            rs = sorted(groups[key][band], reverse=True)
            if not rs or rs[0][0] < FARM_MIN_GOLD:
                continue
            pick = [r for r in rs[:FARM_PER_BAND] if r[0] >= max(FARM_MIN_GOLD, FARM_CLOSE * rs[0][0])]
            lab = "60+" if band == 60 else f"{band}-{band + 2}" if band else "not listed"
            for k, (gold, nid, name, loc, lo, hi, per) in enumerate(pick):
                best = ", ".join(f'<span data-iid="{i}">{R.esc(m.name(i))}</span> <span class="mut">{pc * 100:.2g}%</span>' for _, i, pc in per[:3])
                rows.append(f'<tr{"" if k else " class=fb"}><td class="r">{f"<b>{lab}</b>" if not k else ""}</td><td class="r"><b class="up">{sm(gold)}</b></td>'
                            f'<td><a href="https://www.wowhead.com/forever/npc={nid}" target="_blank" rel="noopener">{R.esc(name)}</a></td>'
                            f'<td class="r">{"-" if not lo else lo if lo == hi else f"{lo}-{hi}"}</td><td>{R.esc(zones.get(str(loc), ""))}</td><td>{best}</td></tr>')
        out += (f'<h3 class="cg" style="margin-top:18px;text-align:center">{title}</h3>'
                '<table class="g fbt"><thead><tr><th class="r">Levels</th><th class="r">Gold per kill (avg)</th><th>Mob</th><th class="r">Level</th><th>Where</th>'
                '<th>Best drops (chance per kill)</th></tr></thead><tbody>'
                + ("".join(rows) or '<tr><td colspan="6" class="mut">nothing worth farming</td></tr>') + '</tbody></table>')
    return ('<style>.fbt tr.fb td{border-top:2px solid var(--line)}</style>'
            '<h3 class="cg" style="margin-top:18px;text-align:center">Farm Spots</h3>'
            '<div class="mut" style="text-align:center">Best level 50+ mobs in each 2-level band by average AH gold per kill. Drop rates from Wowhead WoW Forever; '
            'prices are the usual (7-day) price after the 5% AH cut. Tap a drop for its price chart.</div>' + out)


def sec_plays(m):
    """Hammy's Plays: what Hammy holds now (holdings.json) priced from the latest scan, then every logged buy and sell
    (trades.json), newest first."""
    ld = lambda n: json.load(open(os.path.join(HERE, n), encoding="utf-8")) if os.path.exists(os.path.join(HERE, n)) else []
    try:
        hold, trades = ld("holdings.json"), ld("trades.json")
    except ValueError:
        hold, trades = [], []
    when = lambda ts: R.pacific(ts, fmt="%a %b %d, {h}:%M %p") if ts else "-"
    bought = {}
    for t in trades:
        if t["kind"] == "buy":
            bought[t["item_id"]] = max(bought.get(t["item_id"], 0), t["ts"])
    rows = []
    for h in sorted(hold, key=lambda h: -(h.get("bought_ts") or bought.get(h["item_id"]) or 0)):
        iid, q, paid = h["item_id"], h["qty"], h["paid"]
        now = m.ah(iid)[0]
        wk = sorted(x[1] for x in m.rows.get(iid, []) if x[1])
        usual = wk[len(wk) // 2] if wk else None
        tgt = usual if h.get("target") == "usual" else h.get("target")
        great = h.get("great") or (tgt * 1.1 if tgt else None)
        pl = int(round((now * (1 - R.CUT) - paid) * q)) if now else None
        even = paid / (1 - R.CUT)
        plc = f'<td class="r">{f"<b class={chr(34)}{"up" if pl >= 0 else "dn"}{chr(34)}>{"+" if pl >= 0 else "-"}{sm(abs(pl))}</b>" if pl is not None else "-"}</td>'
        rows.append('<tr>' + plc + f'<td class="nm" data-iid="{iid}">{R.esc(h["name"])}</td><td class="r">{q:,}</td><td class="r">{sm(paid)}</td>'
                    f'<td class="r now">{sm(now) if now else "-"}</td>{lsc(m, iid)}<td class="r">{sm(usual) if usual else "-"}</td>'
                    f'<td class="r">{sm(even)}</td>{lc(m, iid)}'
                    + (f'<td class="r">{sold_day(m, iid):,.0f}</td>' if sold_day(m, iid) is not None else '<td class="r mut">-</td>') + tc(m, iid)
                    + f'<td class="r">{sm(tgt) if tgt else "-"}{" <span class=mut>(usual)</span>" if h.get("target") == "usual" else ""}'
                    f'{f" &middot; {sm(great)}" if great else ""}</td>'
                    f'<td class="r mut">{when(h.get("bought_ts") or bought.get(iid))}</td></tr>')
    hold_t = ('<table class="g"><thead><tr><th class="r">If sold now</th><th>Item</th><th class="r">Qty</th><th class="r">Paid each</th><th class="r">Cheapest now</th><th class="r">Last sold (highest)</th>'
              '<th class="r">Usual (7d)</th><th class="r">Break-even</th><th class="r">Posted/day (7d avg)</th><th class="r">Sold/day (7d avg)</th><th class="r">Sold today</th><th class="r">Sell alerts at</th>'
              '<th class="r">Bought</th></tr></thead><tbody>'
              + ("".join(rows) or '<tr><td colspan="13" class="mut">not holding anything right now</td></tr>') + '</tbody></table>')
    hist = []
    for t in sorted(trades, key=lambda t: -t["ts"]):
        sell = t["kind"] == "sell"
        res = ""
        if sell and t.get("profit") is not None:
            res = f'<b class="{"up" if t["profit"] >= 0 else "dn"}">{"+" if t["profit"] >= 0 else "-"}{sm(abs(t["profit"]))}</b>'
        elif t.get("note"):
            res = f'<span class="mut">{R.esc(t["note"])}</span>'
        hist.append(f'<tr><td><span class="badge {"sell" if sell else "buy"}">{"Sold" if sell else "Bought"}</span></td>'
                    f'<td class="nm" data-iid="{t["item_id"]}">{R.esc(t["name"])}</td><td class="r">{t["qty"]:,}</td>'
                    f'<td class="r">{sm(t["price"])}</td><td class="r">{sm(t["price"] * t["qty"])}</td><td class="r">{res}</td><td class="r mut">{when(t["ts"])}</td></tr>')
    total = sum(t.get("profit") or 0 for t in trades if t["kind"] == "sell")
    hist_t = ('<table class="g"><thead><tr><th></th><th>Item</th><th class="r">Qty</th><th class="r">Each</th>'
              '<th class="r">Total</th><th class="r">Profit (after 5% cut)</th><th class="r">When</th></tr></thead><tbody>'
              + ("".join(hist) or '<tr><td colspan="7" class="mut">no trades logged yet</td></tr>') + '</tbody></table>')
    # holdings and the buy/sell log stay private (user, Dec 16 2026): the public page shows only the plays below
    return ('<section><div class="sh"><h2>Hammy&#39;s Plays</h2></div>'
            + plays_future(m) + plays_farm(m) + plays_maps() + '</section>')


LEVEL_PROFS = ("Alchemy", "Blacksmithing", "Enchanting", "Engineering", "Leatherworking", "Tailoring", "Cooking", "First Aid")
LEVEL_TOOLS = {   # tools the crafts need in your bags (not used up)
    "Blacksmithing": "Tools: a Blacksmith Hammer (trade supplies vendor).",
    "Engineering": "Tools: a Blacksmith Hammer and an Arclight Spanner; later recipes also need a Gyromatic Micro-Adjustor.",
    "Enchanting": "Tools: enchants need a runed rod in your bags - make a Runed Copper Rod first, then Runed Silver Rod at 100, "
                  "Runed Golden Rod at 150 and Runed Truesilver Rod at 200 (each also gives a skill point).",
}
_ROUTES = {}


def level_routes(m, lo, hi):
    """{prof: (steps, gaps)} - cheapest route at current prices from Forever's own recipe data (forever_leveling.py)"""
    import forever_leveling as FL
    if (lo, hi) not in _ROUTES:
        rec = FL.load()
        cost_of = lambda r: kit_cost(m, {"prof": r["prof"], "reagents": [(i, m.name(i), q) for i, q in r["reagents"]]})[0]
        _ROUTES[(lo, hi)] = {p: FL.route(p, lo, hi, cost_of, rec) for p in LEVEL_PROFS}
    return _ROUTES[(lo, hi)]


def kit_resale(m, r, n):
    """copper back from selling n crafts of recipe r on the AH after the cut: the lower of today's cheapest and the 3-day usual
    (a lone low or high listing doesn't count); nothing for items that never sell."""
    oid = r.get("out")
    if not oid:
        return 0
    now = m.ah(oid)[0]
    hist = sorted(p for t, p in (m.series(oid) if m.rows.get(oid) else []) if t >= m.last - 3 * 86400 and p)
    usual = hist[len(hist) // 2] if hist else None
    price = min(x for x in (now, usual) if x) if (now or usual) else 0
    return n * (r.get("qty") or 1) * price * (1 - R.CUT)


def kit_blocks(m, rng=(1, 150), mirror=False, label=""):
    """{profession: kit block html}. mirror=True flips it for the right-hand side of the web page:
    columns run Cost | Crafts | Recipe | Skill, everything right-aligned, price badge to the LEFT of the title."""
    blocks = {}
    for prof, (steps, gaps) in level_routes(m, *rng).items():
        rows, total, back = [], 0, 0
        for lo, hi, n, r, how, c in steps:
            back += kit_resale(m, r, n)
            rg = {"prof": prof, "reagents": [(i, m.name(i), q) for i, q in r["reagents"]]}
            c, nts = kit_cost(m, rg)
            total += c * n
            learn = ("known from the start" if how == "starter" else f"learn at {r['learn']}: "
                     + ("trainer" if how == "trainer" else how.replace("Vendor: ", "vendor ")))
            mats = (R.esc(", ".join(f"{q:g} {x}" for _, x, q in rg["reagents"])) + "".join(f"<br>{R.esc(t)}" for t in nts)
                    + f"<br><i>{R.esc(learn)}</i>")
            cells = [f'<td class="r">{lo}-{hi}</td>', f'<td class="rcp{" r" if mirror else ""}"><b>{R.esc(r["name"])}</b><div class="mut">{mats}</div></td>',
                     f'<td class="r">x{n}</td>', f'<td class="r">{sm(c * n)}</td>']
            rows.append("<tr>" + "".join(cells[::-1] if mirror else cells) + "</tr>")
        if gaps:
            g = (f'<td class="r">{gaps[0]}-{rng[1]}</td><td class="rcp{" r" if mirror else ""}" colspan="3"><b>No trainer or {"Alliance" if R.FACTION == "Alliance" else "Horde"} vendor recipe</b>'
                 f'<div class="mut">Forever has none that gives skill here - the rest needs a recipe from a drop, a quest or a reputation vendor</div></td>')
            rows.append(f"<tr>{g}</tr>")
        if prof in LEVEL_TOOLS and rng[0] == 1:
            rows.append(f'<tr><td colspan="4" class="mut{" r" if mirror else ""}">{R.esc(LEVEL_TOOLS[prof])}</td></tr>')
        red = f'<span class="badge kitr" title="Gold to buy every mat for this kit at today&rsquo;s prices">-{sm(total)}</span>'
        if back >= 100:
            blue = f'<span class="badge kitp" title="About what you get back selling everything you crafted on the AH, after the 5% cut">+{sm(back)}</span>'
            net = total - back
            green = (f'<span class="badge kitb" title="Cost minus what you get back selling the crafts">{sm(net)}</span>' if net >= 0 else
                     f'<span class="badge kitb" title="Selling the crafts brings back more than the mats cost">+{sm(-net)}</span>')
        else:
            blue = green = ""
        badge = f'{red}{blue}{green}'   # red - cost, then + crafts sold on AH (shown green), then potential cost (shown blue)
        heads = ['<th class="r">Skill</th>', f'<th{" class=r" if mirror else ""}>Recipe / each needs</th>', '<th class="r">Crafts</th>', '<th class="r">Cost</th>']
        title = (f'{badge} {R.esc(prof)} Kit' if mirror else f'{R.esc(prof)} Kit {badge}')
        top = f'<div class="kitlbl">{label}</div>' if label else ""
        blocks[prof] = (f'<section{" class=mir" if mirror else ""}>{top}<div class="sh"><h2>{title}</h2></div>'
                        f'<table class="g lv{" mir" if mirror else ""}"><thead><tr>' + "".join(heads[::-1] if mirror else heads)
                        + '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></section>')
    return blocks


def sec_leveling(m):
    """Cheapest 1-150 route per profession, one block each."""
    blocks = list(kit_blocks(m).values())
    if not blocks:
        return ""
    half = (len(blocks) + 1) // 2
    return (f'<div class="cols"><div class="col">{"".join(blocks[:half])}</div><div class="col">{"".join(blocks[half:])}</div></div>'
            '<div class="fn">Cost = buying every material at today&rsquo;s cheapest price. Where a range has several good recipes '
            'the cheapest one right now is picked. Skill brackets and recipes come from WoW Forever&rsquo;s own recipe data.</div>')


CSS = """
:root{--bg:#0f1216;--ink:#e6e9ee;--ink2:#aab2bd;--mut:#7d8692;--line:#262c34;--band:#1a1f26;--acc:#58a6ff;--up:#3fb950;--dn:#f85149;--rule:#3a424d}
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--ink);font:7.4px/1.3 "Segoe UI",system-ui,sans-serif}
.wrap{width:100%;zoom:__ZOOM__}
header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:2px solid var(--ink);padding-bottom:3px;margin-bottom:4px}
header h1{font-size:15px;margin:0}
header .scope{color:var(--ink2);}
header .when{text-align:right;color:var(--ink2);}
header .when b{color:var(--ink);}
section{margin-top:5px;break-inside:avoid}
.sh{display:flex;align-items:center;gap:5px;margin-bottom:2px}
.sh .no{background:var(--ink);color:var(--bg);font-weight:700;width:13px;height:13px;border-radius:3px;display:flex;align-items:center;justify-content:center;font-size:8px}
.sh h2{font-size:10.5px;margin:0}
.sh .tag{margin-left:auto;color:var(--ink2);}
.two{display:flex;gap:8px;align-items:flex-start}
.two>table{flex:1}
.cols{display:flex;gap:8px;align-items:flex-start}
.cols>section,.cols>.col{flex:1;min-width:0}
.lv{table-layout:fixed}.lv td{white-space:normal;overflow-wrap:anywhere}
.lv th:nth-child(1){width:15%}.lv th:nth-child(3){width:11%}.lv th:nth-child(4){width:13%}
table.g{width:100%;border-collapse:collapse}
.g th{text-align:left;text-transform:uppercase;letter-spacing:.03em;color:var(--mut);font-weight:600;border-bottom:1px solid var(--ink);padding:1px 2px}
.g td{border-bottom:1px solid var(--line);padding:.6px 2px;vertical-align:middle;white-space:nowrap}
.g tr{break-inside:avoid}
.g .r{text-align:right}
.g .nm{max-width:118px;overflow:hidden;text-overflow:ellipsis}
.g .nm.hb{white-space:normal;overflow:visible;line-height:1.35}
.g .nm .badge{display:inline-block;margin:1px 0}
.g .now{font-weight:600}
.g .d{text-align:center;padding:.6px 1px}
.g th.d{text-align:center}
.g td.hi{color:var(--up)}.g td.lo{color:var(--dn)}
.g .first{border-left:1px solid var(--rule)}
.g .ar{font-size:.8em;margin-left:1px}
.badge{border-radius:3px;padding:0 3px;font-weight:700;white-space:nowrap}
.badge.mv{background:#2f81f7;color:#fff;padding:0 4px}.badge.cert{background:#1f6feb;color:#fff}.badge.pot{background:#0d2d5e;color:#79c0ff;box-shadow:inset 0 0 0 1px #388bfd}.badge.buy{background:#238636;color:#fff}.badge.sell{background:#da3633;color:#fff}.badge.mup{background:#db6d28;color:#fff}.badge.mdn{background:#d29922;color:#1b1300}.badge.tgt{background:#2ea043;color:#fff}.legend{margin:0 0 8px;padding:5px 8px;border:1px solid #2a3038;border-radius:6px;line-height:1.9}.badge.wait{background:#1f6feb;color:#fff}.row-wait td{background:#0f1d33}.badge.dip{background:#3a3220;color:#e3b341}.badge.nope{background:#2a3038;color:#9aa3ad}.badge.manip{background:#8957e5;color:#fff}.badge.kitp{display:inline-block;background:#238636;color:#fff;border-radius:4px;padding:1px 9px;margin-left:6px;font-size:.9em;vertical-align:1px;box-shadow:inset 0 0 0 1px #2ea043}.kitl{font-size:.62em;font-weight:600;margin-left:4px;vertical-align:2px}.kitl.kg{color:#3fb950}.kitl.kr{color:#f85149}.kitl.kb{color:#58a6ff}.mir .kitl{margin-left:0;margin-right:4px}.badge.kitr{display:inline-block;background:#da3633;color:#fff;border-radius:4px;padding:1px 9px;margin-left:6px;font-size:.9em;vertical-align:1px;box-shadow:inset 0 0 0 1px #f85149}.badge.kitb{display:inline-block;background:#1f6feb;color:#fff;border-radius:4px;padding:1px 9px;margin-left:6px;font-size:.9em;vertical-align:1px;box-shadow:inset 0 0 0 1px #58a6ff}.sub{font-size:1em;margin:8px 0 3px;color:var(--ink)}.badge.watch{background:#3d2a5c;color:#d2b8ff}
.row-cert td{background:#0f1d33}.row-pot td{background:#2a2410}
.g th.dh{text-align:center;border-left:1px solid var(--rule);border-bottom:none;color:var(--ink);text-transform:none;letter-spacing:0}
.g .in{padding-left:9px;color:var(--ink2)}
.grp td{background:var(--band);padding:1px 2px}
.grp .pr{margin-left:12px;color:var(--up);font-weight:700}.grp .pr.dn{color:var(--dn)}
.g .mats{white-space:normal;color:var(--ink2)}
h3.cg{margin:14px 0 2px;font-size:13px}.cgn{font-size:10px;margin-bottom:4px;white-space:normal}
.lv .route{white-space:normal;color:var(--ink2);}
.lv .st b{color:var(--ink)}
.up{color:var(--up)}.dn{color:var(--dn)}.mut{color:var(--mut)}
.fn{color:var(--mut);margin-top:1px}
.legend{color:var(--mut);margin-bottom:2px}
@page{size:letter;margin:0}
body{padding:.3in}
"""


def render(title, body):
    """Write output/<title>.pdf, shrinking the text until it fits on one letter page."""
    name = title.replace("'", "")
    os.makedirs(R.OUT, exist_ok=True)
    hp, pdf = (os.path.join(R.OUT, f"{name}.{e}") for e in ("html", "pdf"))
    edge = next(e for e in R.EDGE if os.path.exists(e))
    for zoom in (1.5, 1.42, 1.35, 1.28, 1.21, 1.15, 1.08, 1.0, 0.94, 0.88, 0.82, 0.76, 0.7, 0.64):
        if os.path.exists(pdf):
            os.remove(pdf)
        page = (f'<!doctype html><html><head><meta charset="utf-8"><title>{title}</title>'
                f'<style>{CSS.replace("__ZOOM__", str(zoom))}</style></head><body><div class="wrap">{body}</div></body></html>')
        open(hp, "w", encoding="utf-8").write(page)
        subprocess.run([edge, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf}",
                        "file:///" + hp.replace("\\", "/")], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        for _ in range(30):
            if os.path.exists(pdf) and os.path.getsize(pdf) > 0:
                break
            time.sleep(1)
        if len(re.findall(rb"/Type\s*/Page[^s]", open(pdf, "rb").read())) <= 1:
            break
    return pdf


def snapshot(pdf):
    """Picture of the page (PNG) next to the PDF, for Discord to show inline: rendered at 2x, blank space trimmed."""
    from PIL import Image, ImageChops, ImageOps
    hp, png = pdf[:-4] + ".html", pdf[:-4] + ".png"
    if os.path.exists(png):
        os.remove(png)
    edge = next(e for e in R.EDGE if os.path.exists(e))
    subprocess.run([edge, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                    "--window-size=816,1056", f"--screenshot={png}", "file:///" + hp.replace("\\", "/")],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    for _ in range(30):
        if os.path.exists(png) and os.path.getsize(png) > 0:
            break
        time.sleep(1)
    im = Image.open(png).convert("RGB")
    box = ImageChops.difference(im, Image.new("RGB", im.size, (15, 18, 22))).getbbox()
    if box:
        im = im.crop(box)
    ImageOps.expand(im, border=28, fill=(15, 18, 22)).save(png, optimize=True)
    return png


SECTION_ORDER = ["cooldowns", "raid", "manip", "movers", "crafts", "flips", "cooking"]
PIC_GROUPS = [(0,), (1,), (2, 3), (4, 5), (6,)]   # sections per Discord picture, in page order   # sections per Discord picture: flips+movers+manipulation, cooldowns, raid, campfire+cooking


def snapshot_parts(pdf, body):
    """Readable Discord pictures: the market report split into a few images at normal text size (the one-page PDF
    shrinks the text to fit, which is unreadable on a phone). Returns the PNG paths in order."""
    from PIL import Image, ImageChops, ImageOps
    import glob
    for old in glob.glob(glob.escape(pdf[:-4]) + " part*.png"):
        os.remove(old)
    head, *secs = body.split("<section>")
    secs = ["<section>" + x for x in secs]
    edge = next(e for e in R.EDGE if os.path.exists(e))
    out = []
    for n, grp in enumerate(PIC_GROUPS, 1):
        part = (head if n == 1 else "") + "".join(secs[i] for i in grp if i < len(secs))
        if not part:
            continue
        hp, png = f"{pdf[:-4]} part{n}.html", f"{pdf[:-4]} part{n}.png"
        open(hp, "w", encoding="utf-8").write(
            f'<!doctype html><html><head><meta charset="utf-8"><style>{CSS.replace("__ZOOM__", "1")}</style></head>'
            f'<body><div class="wrap">{part}</div></body></html>')
        subprocess.run([edge, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                        "--window-size=900,4000", f"--screenshot={png}", "file:///" + hp.replace("\\", "/")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        for _ in range(30):
            if os.path.exists(png) and os.path.getsize(png) > 0:
                break
            time.sleep(1)
        im = Image.open(png).convert("RGB")
        box = ImageChops.difference(im, Image.new("RGB", im.size, (15, 18, 22))).getbbox()
        if box:
            im = im.crop(box)
        ImageOps.expand(im, border=28, fill=(15, 18, 22)).save(png, optimize=True)
        os.remove(hp)
        out.append(png)
    return out


LEGEND = ('<div class="legend"><b>Badges</b> (price now vs its weekly usual): '
          '<span class="badge buy">Buy</span> 20%+ under usual &middot; '
          '<span class="badge mdn">Moving down</span> 10-20% under &middot; '
          '<span class="badge mup">Moving up</span> 10-20% over &middot; '
          '<span class="badge sell">Sell</span> 20%+ over and at its 7-day highs as a fresh spike (a steady climb stays Moving up) &middot; no badge = near usual<br>'
          '<span class="badge manip">Manipulated</span> bought out then relisted higher with more stock (a price rising while stock stays low is demand, not this) - '
          'sell into it, don&rsquo;t buy (or a crash &amp; scoop: a fake price crash to buy up undercut stock - don&rsquo;t post into a sudden crash) &middot; '
          '<span class="badge cert">Certified flip</span> 4+ times this week (on 4+ days) the price rose 10%+ over usual and held there 3+ hours, then came back down &middot; '
          '<span class="badge mv">M</span> mover: more sell per day than get posted per day (7-day avg)</div>')


def header(title, last, extra):
    return (f'<header><div><h1>{title}</h1>'
            f'<div class="scope">WoW Forever - US - PvP ruleset - {R.FACTION} auction house</div></div>'
            f'<div class="when">Blizzard prices as of <b>{R.pacific(last.timestamp())}</b>' + ('. ' + extra if extra.startswith('Prices are') else '<br>' + extra) + '</div></header>')


PICK_MIN_SOLD = 20   # sold per day (7d avg) - enough to actually buy a stack into


def stock_pick(m):
    """Raid-prep pick of the hour: a raid consumable (raid_consumes.csv) or one of its mats that sells steadily, is at or
    under its 7-day usual, isn't manipulated and isn't sliding day after day. Best = deepest discount, weighted by volume."""
    ids = set()
    for r in csv.DictReader(open(os.path.join(HERE, "raid_consumes.csv"), encoding="utf-8")):
        iid = m.name_id.get(r["item"].lower())
        if not iid:
            continue
        ids.add(iid)
        for rec in m.by_out.get(iid, [])[:1]:
            ids |= {rid for rid, _, _ in rec["reagents"] if not m.vendor(rid)}
    best = None
    for iid in ids:
        now = m.ah(iid)[0]
        cs = clean(m, iid)
        sold = sold_day(m, iid) or 0
        if not now or len(cs) < 48 or sold < PICK_MIN_SOLD or now < 2000 or manip_flag(m, iid):
            continue
        wk = [p for t, p in cs if t >= m.last - 7 * 86400]
        usual = statistics.median(wk)
        if now > usual:
            continue
        days = []
        for k in range(3):
            v = [p for t, p in cs if m.last - (k + 1) * 86400 < t <= m.last - k * 86400]
            days.append(statistics.median(v) if len(v) >= 4 else None)
        if all(days) and days[0] < 0.95 * days[1] < 0.95 * 0.95 * days[2]:   # still sliding - wait
            continue
        score = (1 - now / usual + 0.02) * math.log10(sold + 10)
        if not best or score > best["score"]:
            best = dict(iid=iid, name=m.name(iid), now=now, usual=usual, low=min(wk), sold=sold, score=score)
    return best


KIT_ICON = {"Alchemy": "⚗️", "Blacksmithing": "⚒️", "Cooking": "🍳", "Enchanting": "✨", "Engineering": "⚙️", "First Aid": "🩹",
            "Leatherworking": "🧥", "Tailoring": "🧵", "Mining": "⛏️", "Herbalism": "🌿", "Skinning": "🔪", "Fishing": "🎣", "Jewelcrafting": "💎"}


KIT_SHORT = {"Alchemy": "Alchemy", "Blacksmithing": "Smithing", "Cooking": "Cooking", "Enchanting": "Enchant", "Engineering": "Engineer", "First Aid": "First Aid",
             "Leatherworking": "Leather", "Tailoring": "Tailoring", "Mining": "Mine", "Herbalism": "Herb", "Skinning": "Skin", "Fishing": "Fish"}


ENCH_TOP_NAMES = {"Enchant Weapon - Fiery Weapon"}   # top enchants with cheap mats and a drop formula
ENCH_TOP_MATS = {14343, 14344, 16202, 16203, 16204, 20725, 12811, 248819, 248820, 248822}   # endgame enchanting mats = top-tier enchant
ENCH_SLOTS = ("Weapon", "2H Weapon", "Chest", "Necklace", "Cloak", "Bracer", "Gloves", "Boots", "Shield", "Off-Hand")
ENCH_PREFIX = re.compile(r"^Permanently (?:enchants?|adds?) .*?(?: to | so that | so they | so it |, )", re.I)
ENCH_SRC = {"6": "Trainer", "5": "Vendor", "4": "Quest", "2": "Drop"}


def ench_sources():
    """How each enchant is learned in WoW Forever (the Wowhead Forever spell list, else a Forever formula item) and its skill."""
    src, skill = {}, {}
    try:
        for l in open(os.path.join(HERE, "forever_trainer_recipes.txt"), encoding="utf-8"):
            p = l.rstrip("\n").split("|")
            if len(p) > 6 and p[0] == "Enchanting":
                if p[2].isdigit():
                    skill[p[1]] = int(p[2])
                if p[6]:
                    src[p[1]] = " / ".join(ENCH_SRC.get(c, "") for c in p[6].split(".") if c in ENCH_SRC)
    except OSError:
        pass
    try:
        for v in json.load(open(os.path.join(HERE, "forever_recipes.json"), encoding="utf-8")).values():
            n = v["name"]
            if v["prof"] == "Enchanting" and n.startswith("Formula: "):
                n = n[9:].replace("Off Hand", "Off-Hand")
                src.setdefault(n, "Formula" + (" (BoP)" if v.get("bop") else ""))
                if v.get("skill"):
                    skill.setdefault(n, v["skill"])
    except (OSError, ValueError, KeyError):
        pass
    return src, skill


def sec_enchants(m):
    """Enchants tile: every top-tier enchant (endgame mats, or learned at 250+) in Blizzard's Forever recipe data, priced at today's AH mat costs."""
    src, skill = ench_sources()
    try:   # what each enchant does: the recipe description in Blizzard's Forever data
        eff = json.load(open(os.path.join(HERE, "enchant_effects.json"), encoding="utf-8"))
    except (OSError, ValueError):
        eff = {}
    by_slot = defaultdict(list)
    for r in m.recipes:
        if r["prof"] != "Enchanting" or not r["name"].startswith("Enchant ") or " - " not in r["name"]:
            continue
        if (r["name"] not in ENCH_TOP_NAMES and not r["name"].startswith("Enchant Necklace")   # Forever's necklace enchants (all of them)
                and not any(i in ENCH_TOP_MATS for i, _, _ in r["reagents"]) and skill.get(r["name"], 0) < 250):
            continue
        by_slot[r["name"][8:].split(" - ")[0]].append(r)
    head = ('<table class="g"><thead><tr><th class="r">Mat cost</th><th>Enchant</th><th>Effect</th><th>Mats</th></tr></thead>')
    out = ""
    for slot in sorted(by_slot, key=lambda s: ENCH_SLOTS.index(s) if s in ENCH_SLOTS else 99):
        lst = []
        for r in by_slot[slot]:
            cost, _ = kit_cost(m, r)
            gone = [] if cost is not None else [n for i, n, _ in r["reagents"] if kit_cost(m, dict(r, reagents=[(i, n, 1)]))[0] is None]
            lst.append((cost, r, gone))
        lst.sort(key=lambda x: (x[0] is None, x[0] or 0))   # cheapest first, the ones we can't price last
        rows = ""
        for cost, r, gone in lst:
            cc = f'<td class="r"><b class="up">{sm(cost)}</b></td>' if cost is not None else '<td class="r mut" title="a mat is not on the AH">-</td>'
            ef = ENCH_PREFIX.sub("", eff.get(str(r["id"])) or "-").strip()
            ef = ef[:1].upper() + ef[1:]
            mats = ", ".join(f'{q:g} <span data-iid="{i}">{R.esc(n)}</span>' for i, n, q in r["reagents"])   # hover a mat for its chart
            note = f' <span class="mut">({R.esc(", ".join(gone))} not on the AH)</span>' if gone else ''
            rows += (f'<tr>{cc}<td class="nm">{R.esc(r["name"][8:].split(" - ", 1)[-1])}</td><td class="mats">{R.esc(ef)}</td>'
                     f'<td class="mats">{mats}{note}</td></tr>')
        out += f'<h3 class="cg">{R.esc(slot)} <span class="mut cgn">{len(lst)} enchants, cheapest first</span></h3>{head}<tbody>{rows}</tbody></table>'
    return ('<section><div class="sh"><h2>Enchant Price Check</h2><span class="tag">top-tier enchants, priced from current AH mat costs</span></div>'
            + out + '</section>')


ENG_SRC = {6: "trainer", 2: "schematic drop", 5: "vendor", 4: "quest", 16: "fished up", 21: "pickpocketed"}
ENG_BRACKETS = ((1, 75), (76, 150), (151, 225), (226, 300), (301, 999))


ENG_HARD = (("rep", "Reputation locked"), ("boss", "Boss and raid drops"), ("mob", "Drops from one kind of mob"), ("world", "Rare world drops"), ("no", "Can&rsquo;t get yet"))


def eng_hard(m):
    """Hard-to-get Engineering schematics (drops and reputation) and where each comes from. eng_hard.json: sources and
    drop rates from Wowhead Forever's schematic list and item pages, standing and Favor from dsl_vendor.csv."""
    try:
        rec = json.load(open(os.path.join(HERE, "eng_hard.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return ""

    def price(rid, bop):
        if bop:
            return '<td class="r mut">binds on pickup</td>'
        now = m.ah(rid)[0] or m.gear_now(rid)[0]
        if now:
            return f'<td class="r"><b class="up">{sm(now)}</b></td>'
        hist = m.series(rid) if m.rows.get(rid) else m.series(rid, gear=True) if m.gear.get(rid) else []
        return f'<td class="r mut">{sm(hist[-1][1])}, {ago(hist[-1][0], m.last)}</td>' if hist else '<td class="r mut">not seen yet</td>'

    rows, n = "", 0
    for g, title in ENG_HARD:
        lst = sorted((x for x in rec if (x["g"] if x["g"] in ("rep", "boss", "mob", "world") else "no") == g), key=lambda x: (x["skill"], x["name"]))
        if not lst:
            continue
        n += len(lst)
        rows += f'<tr class="grp"><td colspan="6"><b>{title}</b> <span class="mut">{len(lst)}</span></td></tr>'
        for x in lst:
            iid, odds = x["item"], "-"
            if g == "rep":
                where = f'Durotar Supply and Logistics vendor: <b>{x["stand"]}</b>, {x["favor"]} Merchant&rsquo;s Favor'
            elif g == "world":
                where = "World drop from many mobs"
            elif g == "no":
                where = R.esc(x.get("why") or "No source listed on Wowhead Forever yet")
            else:
                where = " or ".join(f"<b>{R.esc(a)}</b> ({R.esc(z)})" for a, z, _ in x["w"])
                odds = " / ".join(f"{p:g}%" for *_, p in x["w"] if p) or "-"
            if x.get("also"):
                where += f' <span class="mut">{R.esc(x["also"])}</span>'
            nm_ = m.name(iid) if iid and not m.name(iid).isdigit() else x["makes"]
            cell = (f'<td class="nm" data-iid="{iid}">' if iid else '<td class="nm">') + R.esc(nm_) + '</td>'
            now = (m.ah(iid)[0] or m.gear_now(iid)[0]) if iid else None
            rows += (f'<tr>{price(x["rid"], x["bop"])}{cell}<td class="r">{x["skill"]}</td><td class="mats">{where}</td>'
                     f'<td class="r">{odds}</td><td class="r">{sm(now) if now else "-"}</td></tr>')
    return (f'<h3 class="cg" style="text-align:center">Hard to get recipes <span class="mut cgn">{n} schematics: drops and reputation</span></h3>'
            '<table class="g"><thead><tr><th class="r">Schematic on AH</th><th>Teaches</th><th class="r">Skill needed</th><th>Where to get it</th>'
            f'<th class="r">Drop chance</th><th class="r">Item on AH</th></tr></thead><tbody>{rows}</tbody></table>')


def sec_bis(m):
    """Pre-Raid BiS: links to the gear trackers (bis_pages.json: class, color, specs with their page)."""
    try:
        pages = json.load(open(os.path.join(HERE, "bis_pages.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    rows = "".join(
        f'<div class="bisr" style="--k:{R.esc(c["c"])}"><b>{R.esc(c["cls"])}</b><span>'
        + "".join(f'<a href="{R.esc(x["u"])}">{R.esc(x["n"])}</a>' for x in c["specs"]) + '</span></div>' for c in pages)
    return ('<section><div class="sh"><h2>Pre-Raid BiS</h2><span class="tag">pick your spec, choose targets, tick off what you have</span></div>'
            '<style>.bisg{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(min(100%,290px),1fr));padding:4px 0 8px}'
            '.bisr{border:1px solid #2a3038;border-left:4px solid var(--k);border-radius:8px;padding:10px 12px}'
            '.bisr>b{display:block;color:var(--k);font-size:17px;margin-bottom:8px}.bisr>span{display:flex;flex-wrap:wrap;gap:8px}'
            '.bisr a{display:inline-flex;align-items:center;min-height:44px;padding:0 14px;border-radius:8px;border:1px solid var(--k);color:#e6edf3;'
            'text-decoration:none;font-weight:600;font-size:15px}.bisr a:hover,.bisr a:focus-visible{background:var(--k);color:#0d1117}</style>'
            f'<div class="bisg">{rows}</div></section>')


def sec_gnomes(m):
    """Gnomes & Goblins: every Gnomish and Goblin Engineering recipe in WoW Forever (eng_spec.json: recipe data from
    Wowhead Forever, binding / use requirements from Blizzard's Forever item data) - craft the Gnomish ones, then switch."""
    try:
        rec = json.load(open(os.path.join(HERE, "eng_spec.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    head = ('<table class="g"><thead><tr><th class="r">Mats cost</th><th class="r">Price on AH</th><th>Makes</th><th class="r">Skill needed</th><th>Learn it from</th>'
            '<th>After you switch</th><th>Binds</th><th class="r">Last sold (highest)</th><th>Mats</th></tr></thead>')
    out, tot = "", {}
    for spec in ("Gnomish", "Goblin"):
        rows = ""
        lst = sorted((x for x in rec if x["spec"] == spec), key=lambda x: (x["skill"], x["name"]))
        for x in lst:
            iid = x["item"]
            r = dict(prof="Engineering", reagents=[(i, m.name(i), q) for i, q in x["reagents"]])
            cost, _ = kit_cost(m, r)
            if cost is not None and not x["spec_only"]:
                tot[spec] = tot.get(spec, 0) + cost
            now = m.ah(iid)[0] or m.gear_now(iid)[0]
            how = " or ".join(ENG_SRC.get(c, "?") for c in x["src"]) or "not listed on Wowhead Forever yet"
            if "trainer" in how:
                how = how.replace("trainer", f"{spec} Engineering trainer")
            if spec == "Gnomish":
                aft = ('<b class="dn">stops working - Gnomish only</b>' if x["spec_only"] else
                       f'<b class="up">keeps working</b> <span class="mut">({R.esc(x["use_skill"] or "no skill needed")})</span>')
            else:
                aft = ('<span class="mut">Goblin only</span>' if x["spec_only"] else
                       f'<span class="mut">anyone: {R.esc(x["use_skill"] or "no skill needed")}</span>')
            makes = f' <span class="mut">x{x["makes"]}</span>' if x["makes"] > 1 else ""
            iname = m.name(iid) if not m.name(iid).isdigit() else x["name"]
            wa, wb = (set(re.findall(r"[a-z]+", t.lower())) - {"recipe", "plans", "schematic"} for t in (x["name"], iname))
            if not (wa <= wb or wb <= wa):   # e.g. The Mortar: Reloaded refills a Goblin Mortar
                makes += f' <span class="mut">(recipe: {R.esc(x["name"])})</span>'
            mats = ", ".join(f"{q} {m.name(i)}" for i, q in x["reagents"])
            rows += (f'<tr><td class="r">{sm(cost) if cost is not None else "-"}</td><td class="r">{sm(now) if now else "-"}</td><td class="nm" data-iid="{iid}">{R.esc(iname)}{makes}</td>'
                     f'<td class="r">{x["skill"]}</td><td>{R.esc(how)}</td><td>{aft}</td><td class="mut">{R.esc(x["bind"] or "-")}</td>'
                     f'{lsc(m, iid)}<td class="mats">{R.esc(mats)}</td></tr>')
        step = ("1. Gnomish first - craft these" if spec == "Gnomish" else "2. Then switch to Goblin - learn these")
        out += (f'<h3 class="cg" style="text-align:center">{step} <span class="mut cgn">{len(lst)} recipes, by skill</span></h3>'
                f'{head}<tbody>{rows}</tbody></table>')
    try:   # every other Engineering recipe in WoW Forever - no specialization needed to make or use them
        shared = json.load(open(os.path.join(HERE, "eng_shared.json"), encoding="utf-8"))
    except (OSError, ValueError):
        shared = []
    if shared:
        rows = ""
        for lo, hi in ENG_BRACKETS:
            lst = sorted((x for x in shared if lo <= x["skill"] <= hi), key=lambda x: (x["skill"], x["name"]))
            if not lst:
                continue
            rows += f'<tr class="grp"><td colspan="9"><b>Skill {f"{lo}-{hi}" if hi < 999 else f"{lo}+"}</b> <span class="mut">{len(lst)}</span></td></tr>'
            for x in lst:
                iid = x["item"]
                r = dict(prof="Engineering", reagents=[(i, m.name(i), q) for i, q in x["reagents"]])
                cost, _ = kit_cost(m, r)
                nm_ = (m.name(iid) if iid and not m.name(iid).isdigit() else None) or x.get("iname") or x["name"]
                now = (m.ah(iid)[0] or m.gear_now(iid)[0]) if iid else None
                how = " or ".join(ENG_SRC.get(c, "?") for c in x["src"]) or "not listed on Wowhead Forever yet"
                makes = f' <span class="mut">x{x["makes"]}</span>' if x["makes"] > 1 else ""
                cell = (f'<td class="nm" data-iid="{iid}">' if iid else '<td class="nm">') + R.esc(nm_) + makes + '</td>'
                mats = ", ".join(f"{q} {m.name(i)}" for i, q in x["reagents"])
                rows += (f'<tr><td class="r">{sm(cost) if cost is not None else "-"}</td><td class="r">{sm(now) if now else "-"}</td>{cell}<td class="r">{x["skill"]}</td>'
                         f'<td>{R.esc(how)}</td><td class="mut">{R.esc(x.get("use_skill") or "-")}</td><td class="mut">{R.esc(x.get("bind") or "-")}</td>'
                         f'{lsc(m, iid) if iid else "<td class=r>-</td>"}<td class="mats">{R.esc(mats)}</td></tr>')
        out += (f'<h3 class="cg" style="text-align:center">3. Every other Engineering recipe - Gnomish and Goblin can both make these '
                f'<span class="mut cgn">{len(shared)} recipes, by skill</span></h3>'
                '<table class="g"><thead><tr><th class="r">Mats cost</th><th class="r">Price on AH</th><th>Makes</th><th class="r">Skill needed</th><th>Learn it from</th>'
                '<th>To use</th><th>Binds</th><th class="r">Last sold (highest)</th><th>Mats</th></tr></thead>'
                f'<tbody>{rows}</tbody></table>')
    g = tot.get("Gnomish")
    return ('<section><div class="sh"><h2>Gnomes &amp; Goblins</h2><span class="tag">level Engineering, take Gnomish, craft its gadgets, then switch to Goblin</span></div>'
            '<div class="mut cgn">Every Gnomish and Goblin Engineering recipe in WoW Forever. Only the Ultrasafe Transporter: Gadgetzan and the World Enlarger '
            'need you to stay a Gnomish Engineer - every other Gnomish gadget only needs an Engineering skill level, so it keeps working after you switch. '
            'Bind on pickup items have to be crafted by the character who will use them.'
            + (f' Mats for every Gnomish craft that keeps working: <b>{sm(g)}</b> at today&rsquo;s prices.' if g else '')
            + ' Recipes and mats from Wowhead&rsquo;s Forever database; binding and use requirements from Blizzard&rsquo;s Forever item data.</div>'
            + eng_hard(m) + out + '</section>')


def kits_section(m):
    """1-150 / 150-300 profession kits tile for the web page (campfire drops underneath)."""
    lo_k, hi_k = kit_blocks(m, label="1-150"), kit_blocks(m, (150, 300), mirror=True, label="150-300")
    profs = list(lo_k) + [p for p in hi_k if p not in lo_k]
    slug = lambda p: "kit-" + re.sub(r"[^a-z]+", "-", p.lower()).strip("-")
    pairs = "".join(f'<div class="kitpair" id="{slug(p)}"><div class="kl">{lo_k.get(p, "")}</div><div class="kr">{hi_k.get(p, "")}</div></div>'
                    for p in profs)
    jump = ('<div class="kitjump">' + "".join(
        f'<button type="button" data-k="{slug(p)}" onclick="document.getElementById(this.dataset.k).scrollIntoView({{behavior:&quot;smooth&quot;,block:&quot;start&quot;}})">'
        f'<span class="ki">{KIT_ICON.get(p, "🛠️")}</span><span class="kn">{R.esc(p)}</span><span class="ks">{KIT_SHORT.get(p, R.esc(p))}</span></button>' for p in profs) + '</div>')
    kits = ('<section><div class="sh"><h2>1-150, 150-300 Profession Kits</h2><span class="tag">cheapest route at current prices'
            '</span></div>'
            '<div class="mut cgn" style="text-align:center">Kit costs are estimates based on current auction house prices, used to find the most cost-efficient path to 300.</div>'
            '<div class="kitleg"><span class="badge kitr">Buy</span> mats and <span class="badge kitp">Sell</span> crafts for <span class="badge kitb">Cost</span></div>'
            '<style>.kitpair table.lv{width:100%}section.card .kitpair .g.lv td.rcp{white-space:normal;overflow-wrap:break-word;width:100%}section.card .kitpair .g.lv td:not(.rcp),section.card .kitpair .g.lv th{width:1%}.kitpair{display:flex;align-items:stretch;margin-top:14px}.kitpair>div{flex:1;min-width:0}'
            '.kl{padding-right:12px}.kr{padding-left:12px;border-left:2px solid #2a3038;text-align:right}'
            '.kitlbl{font-size:11px;font-weight:700;letter-spacing:.06em;color:#39c5cf}'
            '.mir .badge.kitp,.mir .badge.kitb,.mir .badge.kitr{margin-left:0;margin-right:6px}.mir .sh{justify-content:flex-end}.mir .sh h2{text-align:right}'
            '.lv.mir th:nth-child(1){width:13%}.lv.mir th:nth-child(2){width:11%}.lv.mir th:nth-child(3){width:auto}.lv.mir th:nth-child(4){width:15%}'
            '@media(max-width:760px){.kitpair{flex-direction:column}.kl{padding-right:0}.kr{padding-left:0;border-left:0;'
            'border-top:2px solid #2a3038;margin-top:10px;padding-top:6px}}'
            '.kitleg{text-align:center;margin:8px 0 2px;color:var(--ink2);font-size:1.05em}.kitleg .badge{margin:0 4px}'
            '.kitjump{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:6px;margin:10px 0 4px}.kitjump .ks{display:none}@media(max-width:760px){.kitjump{grid-template-columns:repeat(4,minmax(0,1fr));gap:5px}.kitjump button{aspect-ratio:auto;height:46px;font-size:8.5px;padding:3px;gap:3px;border-radius:6px}.kitjump .ki{font-size:17px}.kitjump .kn{display:none}.kitjump .ks{display:block}}'
            '.kitjump button{aspect-ratio:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;padding:4px;'
            'border-radius:8px;border:1px solid #2f6f74;background:linear-gradient(160deg,#0f4a50,#0b2a2e);color:#e6e9ee;font:600 10px/1.15 inherit;cursor:pointer;text-align:center}'
            '.kitjump button:hover{border-color:#39c5cf}.kitjump .ki{font-size:22px;line-height:1}.kitjump button{max-height:96px;min-width:0;overflow:hidden}.kitpair{scroll-margin-top:10px}</style>' + jump + pairs + '</section>')
    return kits


WEB_SECTIONS = {"110": ["cooldowns", "raid", "manip", "movers", "crafts", "flips", "cooking"],   # Alliance: everything (Alliance view)
                "116": ["manip", "movers", "flips"]}                                 # Blackwater: AH sections only


def build_web():
    """Alliance / Blackwater tab (HAMMY_AH=110 / 116): the web page only - no PDF, pictures or Discord. Returns its path."""
    m = R.Market()
    cols = day_cols(m)
    keep = WEB_SECTIONS[R.AH]
    cds = cooldowns(m) if "cooldowns" in keep else []
    skip = set()
    for c in cds:
        skip.add(c["oid"])
        skip |= {i for i, _, _ in c["ins"] if i}
    last = datetime.fromtimestamp(m.last)
    try:
        from email.utils import parsedate_to_datetime
        lm = m.con.execute("SELECT v FROM meta WHERE k='last_modified'").fetchone()
        last = datetime.fromtimestamp(parsedate_to_datetime(lm[0]).timestamp()) if lm and lm[0] else last
    except Exception:
        pass
    title = f"Hammy's Toolchest - {R.FACTION}"
    body = header(title, last, 'Prices are updated once every hour.')
    make = dict(cooldowns=lambda: sec_cooldowns(m, cds, cols), raid=lambda: sec_raid(m, cols, skip), manip=lambda: sec_manip(m),
                movers=lambda: sec_movers(m), flips=lambda: sec_flips(m, skip, cols),
                cooking=lambda: (lambda c: c[:c.rindex("</section>")] + sec_camp_cooking(m) + c[c.rindex("</section>"):])(sec_cooking(m)))
    parts = {}
    for k in keep:
        if k in make:
            try:
                parts[k] = make[k]()
            except Exception as e:   # a young market (few scans) can't fill every section yet
                print(f"{R.FACTION} {k} skipped: {e}")
                parts[k] = ""
    if "crafts" in keep:
        try:
            parts["crafts"] = sec_crafts(m, {int(i) for i in re.findall(r'data-iid="(\d+)"', "".join(parts.values()))})
        except Exception as e:
            print(f"{R.FACTION} crafts skipped: {e}")
    body += "".join(parts.get(k, "") for k in SECTION_ORDER)
    n = iter(range(1, 99))
    body = re.sub(r'<span class="no">\d+</span>', lambda _: f'<span class="no">{next(n)}</span>', body)
    body = re.sub(r'(<td class="nm[^"]*" data-iid="(\d+)">.*?)(</td>)',
                  lambda x: x.group(1) + (' <span class="badge manip">Manipulated</span>' if 'badge manip' not in x.group(1) and manip_flag(m, int(x.group(2))) == "Manipulated" else '')
                  + price_badge(m, int(x.group(2))) + x.group(3), body)
    body = add_movers(m, body)
    body = re.sub(r'<div class="fn">(?:(?!</?div).)*</div>', '', body, flags=re.S)
    body = re.sub(r'<td class="(nm[^"]*)"([^>]*>(?:(?!</td>).)*?class="badge )', r'<td class="\1 hb"\2', body)
    extra = ""
    if R.FACTION == "Alliance":   # kits, the Alliance commerce camp and New in Forever, like the Horde page (no Hammy's Plays)
        for f in (sec_bis, kits_section, dsl_section, sec_utility, sec_enchants, sec_gnomes):
            try:
                extra += f(m)
            except Exception as e:
                print(f"Alliance {f.__name__} skipped: {e}")
        extra = add_movers(m, extra)
    else:
        extra = sec_bis(m)
    page = body + extra
    if R.FACTION == "Alliance":
        page = alliance_words(page)
    import interactive
    os.makedirs(R.OUT, exist_ok=True)
    path = os.path.join(R.OUT, f"Hammys Toolchest {R.FACTION} Interactive.html")
    return interactive.make(m, title, page, path)


ALLIANCE_WORDS = [   # Horde wording -> the Alliance version (the data behind it is already the Alliance view)
    ("Hard-to-get cooking recipes (Horde)", "Hard-to-get cooking recipes (Alliance)"),
    ("Horde city vendor sells is left out", "Alliance city vendor sells is left out"),
    ("Expert Cookbook at 125 from Wulan (Desolace)", "Expert Cookbook at 125 from Shandrina (Ashenvale)"),
    ("Merchant&rsquo;s Favor (Aza&rsquo;bek, near the Crossroads)", "Merchant&rsquo;s Favor (the Azeroth Commerce Authority camp)"),
    ("Alliance-only vendors - look for the recipe on the AH", "Horde-only vendors - look for the recipe on the AH"),
    ("recipes (Horde) <span", "recipes (Alliance) <span"),
    ("vendors outside the Horde cities and starting zones", "vendors outside the Alliance cities and starting zones"),
    ("reputation and Alliance-only recipes", "reputation and Horde-only recipes"),
    ("Durotar Supply and Logistics", "Azeroth Commerce Authority"),
    ("the DSL camp sits just outside the west gate of the Crossroads (The Barrens).",
     "the Azeroth Commerce Authority is the Alliance version of the Horde&rsquo;s Durotar Supply and Logistics camp "
     "(same writs and crates - check its recipe list in game)."),
    ("DSL camp", "ACA camp"),
    ("Horde PvP ruleset", "Alliance PvP ruleset"),
]


def alliance_words(html):
    html = re.sub(r"Trainers out in the world: [^.]*\. ", "", html)   # the Horde-side world cooking trainers
    for a, b in ALLIANCE_WORDS:
        html = html.replace(a, b)
    return html


def build():
    m = R.Market()
    cols = day_cols(m)
    cds = cooldowns(m)
    skip = set()
    for c in cds:
        skip.add(c["oid"])
        skip |= {i for i, _, _ in c["ins"] if i}
    last = datetime.fromtimestamp(m.last)
    when = part_of_day(datetime.now().hour)
    # market report: flips, then cooldowns, then raid consumables (the biggest) across the bottom half - all full width
    title = "Hammy's Toolchest"
    try:   # show when Blizzard posted this snapshot (about :26 past), not when our scan ran
        from email.utils import parsedate_to_datetime
        lm = m.con.execute("SELECT v FROM meta WHERE k='last_modified'").fetchone()
        last = datetime.fromtimestamp(parsedate_to_datetime(lm[0]).timestamp()) if lm and lm[0] else last
    except Exception:
        pass
    body = header(title, last, 'Prices are updated once every hour.')
    parts = dict(cooldowns=sec_cooldowns(m, cds, cols), raid=sec_raid(m, cols, skip), manip=sec_manip(m), movers=sec_movers(m),
                 flips=sec_flips(m, skip, cols), cooking=(lambda c: c[:c.rindex("</section>")] + sec_camp_cooking(m) + c[c.rindex("</section>"):])(sec_cooking(m)))
    parts["crafts"] = sec_crafts(m, {int(i) for i in re.findall(r'data-iid="(\d+)"', "".join(parts.values()))})   # nothing listed elsewhere
    body += "".join(parts[k] for k in SECTION_ORDER)
    n = iter(range(1, 99))
    body = re.sub(r'<span class="no">\d+</span>', lambda _: f'<span class="no">{next(n)}</span>', body)   # number in page order
    body = re.sub(r'(<td class="nm[^"]*" data-iid="(\d+)">.*?)(</td>)',   # "Manipulated" badge on bought-out items
                  lambda x: x.group(1) + (' <span class="badge manip">Manipulated</span>' if 'badge manip' not in x.group(1) and manip_flag(m, int(x.group(2))) == "Manipulated" else '')
                  + price_badge(m, int(x.group(2))) + x.group(3), body)   # price badges on every item in every section
    body = add_movers(m, body)
    body = re.sub(r'<div class="fn">(?:(?!</?div).)*</div>', '', body, flags=re.S)   # no explanation notes under sections
    body = re.sub(r'<td class="(nm[^"]*)"([^>]*>(?:(?!</td>).)*?class="badge )',   # name cells with a badge may wrap so the badge isn't cut off
                  r'<td class="\1 hb"\2', body)
    market = render(title, body)
    try:   # web-page version: hover an item for its hour-by-hour 7-day chart
        import interactive
        strip = lambda h: re.sub(r'<div class="fn">(?:(?!</?div).)*</div>', '', h, flags=re.S)
        kits = kits_section(m)
        interactive.make(m, title, body + sec_bis(m) + add_movers(m, kits + dsl_section(m) + sec_utility(m) + sec_campfires(m) + sec_enchants(m) + sec_gnomes(m) + sec_plays(m)), market[:-4] + " Interactive.html")
        try:   # raid-prep pick for the Discord post
            pk = stock_pick(m)
            json.dump({k: v for k, v in pk.items() if k != "score"} if pk else {}, open(os.path.join(os.path.dirname(market), "pick.json"), "w"))
        except Exception as e:
            print(f"stock pick failed: {e}")   # kits tile at the bottom of the web page
    except Exception as e:
        print(f"interactive page failed: {e}")
    # profession routes: its own page
    title2 = f"Hammy's {when} Profession Routes 1-150"
    routes = render(title2, re.sub(r'<div class="fn">(?:(?!</?div).)*</div>', '',
                                   header(title2, last, "cheapest route at current prices") + sec_leveling(m)
                                   + sec_campfire(m).replace('<span class="no">6</span>', ''), flags=re.S))   # campfire drops at the bottom of the routes page
    for p in (market, routes):
        try:
            snapshot(p)
        except Exception as e:
            print(f"snapshot failed for {os.path.basename(p)}: {e}")
    try:
        snapshot_parts(market, body)
    except Exception as e:
        print(f"picture split failed: {e}")
    return market, routes


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["web"]:   # HAMMY_AH=110 / 116 python onepage.py web
        print(build_web())
    else:
        print(build())
