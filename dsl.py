"""dsl.py - Durotar Supply and Logistics guide (WoW Forever, Horde): the cheapest way to the rep and Merchant's Favor
each profession needs for the DSL camp's recipes, priced from AH 113 right now.

Data: dsl_vendor.csv (recipe | standing | Favor), dsl_writs.csv (150 Craftsman's Writ orders), Waylaid Crate bundle
lists from Blizzard item data (dsl_crates.json). Rep/Favor rules from wowcalc / ConquestCapped / wow-professions (Nov 2026):
  writs (Dec 8 2026 hotfix): Journeyman 175, Expert 225, Artisan 300 rep, no Favor; each writ is a one-time quest
  You're Hired! (after Shipping Label): 3 more stocked crates = +3,000 rep, 25 Favor; Special Deliveries: 3 writs = +4,000 rep, 30 Favor
  crates: no rep; Favor Apprentice 5/10, Journeyman 10/20, Expert 15/30 (Textiles/Ore/Herbs/Curiosities vs Fabrics/Ingots/Parts)
  first crate ever: Shipping Label quest +2,000 rep +50 Favor; Friendly: Forged Delivery Receipt (15 Favor) + empty crate = +50 rep
"""
import csv
import json
import os
import re
from collections import defaultdict

import report as R

HERE = os.path.dirname(os.path.abspath(__file__))
STAND = {"Neutral": 0, "Friendly": 3000, "Honored": 9000}   # rep from the start of Neutral
LABEL_REP, LABEL_FAVOR, RECEIPT_FAVOR, RECEIPT_REP = 2000, 50, 15, 50
CRATE_FAVOR = {"Apprentice": (5, 10), "Journeyman": (10, 20), "Expert": (15, 30)}
CRATE_LEVEL = {"Apprentice": 10, "Journeyman": 10, "Expert": 20, "Artisan": 35}
BIG = ("Fabrics", "Ingots", "Parts")
CANT_FILL = {("Linen Cloth", 40)}   # known bug: needs 40 but a stack is 20


def _rows(name):
    return list(csv.DictReader(open(os.path.join(HERE, name), encoding="utf-8"), delimiter="|"))


def live(m, iid):
    """Cheapest listing in the LATEST scan, exactly as listed (no typical-price swap, nothing carried over from an
    older scan) - writs are thin markets, so the page must only show prices you can actually buy right now."""
    r = m.rows.get(iid)
    if r and r[-1][0] >= m.last - 600 and r[-1][1]:
        return r[-1][1]
    g = m.gear.get(iid)
    if g and m.gear_last and g[-1][0] >= m.gear_last - 600 and g[-1][1]:
        return g[-1][1]
    return None


def item_cost(m, iid):
    """Cheapest way to get one right now: AH (commodity or gear), vendor, or crafting it (any profession)."""
    if not iid:
        return None
    opts = [p for p in (live(m, iid), m.vendor(iid)) if p]
    for r in m.by_out.get(iid, []):
        c = m.recipe_cost(r)
        if c is not None:
            opts.append(c / (r.get("qty") or 1))
    return min(opts) if opts else None


def craft_cost(m, iid):
    """Cheapest crafting cost of one (mats at today's prices, any profession), or None."""
    cs = [c / (r.get("qty") or 1) for r in m.by_out.get(iid, []) for c in [m.recipe_cost(r)] if c is not None] if iid else []
    return min(cs) if cs else None


def writs(m):
    """Every writ you can buy right now, priced two ways: buy the writ + buy the item (AH or vendor), and buy the writ +
    craft the item. Sorted by buy + buy per 100 rep (buy + craft when the item isn't for sale)."""
    out = []
    for w in _rows("dsl_writs.csv"):
        wid = m.name_id.get(w["writ"].lower())
        wp = live(m, wid) if wid else None
        iid = m.name_id.get(w["item"].lower())
        buy = min([p for p in (live(m, iid), m.vendor(iid)) if p] or [None]) if iid else None
        craft = craft_cost(m, iid)
        if not wp or (buy is None and craft is None):
            continue
        q, rep = int(w["qty"]), int(w["rep"])
        bb = wp + buy * q if buy is not None else None
        bc = wp + craft * q if craft is not None else None
        tot = bb if bb is not None else bc
        out.append(dict(wid=wid, writ=w["writ"], tier=w["tier"], rep=rep, wp=wp, iid=iid, item=w["item"], q=q,
                        known=w["known"] == "1", buy=buy * q if buy is not None else None,
                        craft=craft * q if craft is not None else None, bb=bb, bc=bc, tot=tot, per=tot / rep))
    out.sort(key=lambda x: (x["bb"] is None, x["per"]))
    return out


def crates(m):
    try:
        data = json.load(open(os.path.join(HERE, "dsl_crates.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for cid, c in data.items():
        cid = int(cid)
        name = c["name"]
        tier = next((t for t in CRATE_LEVEL if t in name), None)
        kind = name.split()[-1]
        fav = CRATE_FAVOR.get(tier, (None, None))[1 if kind in BIG else 0]
        price = live(m, cid)
        bbest = cbest = None   # cheapest bundle to buy (AH/vendor) and to craft
        for q, n in c["bundles"]:
            if (n, q) in CANT_FILL:
                continue
            iid = m.name_id.get(n.lower())
            buy = min([p for p in (live(m, iid), m.vendor(iid)) if p] or [None]) if iid else None
            craft = craft_cost(m, iid)
            if buy is not None and (bbest is None or buy * q < bbest[0]):
                bbest = (buy * q, f"{q:g} {n}")
            if craft is not None and (cbest is None or craft * q < cbest[0]):
                cbest = (craft * q, f"{q:g} {n}")
        if not price or not (bbest or cbest):
            continue
        bb = price + bbest[0] if bbest else None
        bc = price + cbest[0] if cbest else None
        main = bbest or cbest
        tot = bb if bb is not None else bc
        out.append(dict(cid=cid, name=name, tier=tier, lvl=CRATE_LEVEL.get(tier), price=price, bundle=main[1],
                        bc=main[0], tot=tot, fav=fav, per=(tot / fav) if fav else None,
                        bb_tot=bb, bc_tot=bc, bbun=bbest, cbun=cbest))
    out.sort(key=lambda x: (x["per"] is None, x["bb_tot"] is None, x["per"] or 0))
    return out


def rep_cost(ws, need):
    """Gold to earn `need` rep using the cheapest writs, each different writ once (a day) - cheapest first."""
    got = gold = 0
    for w in ws:
        if got >= need:
            break
        got += w["rep"]
        gold += w["tot"]
    if got < need and got:   # more than one day of writs: repeat at the same average
        gold *= need / got
    return gold


def sec_dsl(m, sm):
    ws, cs = writs(m), crates(m)
    if not ws or not cs:
        return ""
    fav_c = next((c for c in cs if c["per"]), None)
    empty = min((c for c in cs), key=lambda c: c["price"])
    label = min((c for c in cs if c["tier"] in ("Apprentice", "Journeyman")), key=lambda c: c["tot"], default=None)
    rec_per = (empty["price"] + RECEIPT_FAVOR * fav_c["per"]) / RECEIPT_REP if fav_c else None
    esc = R.esc

    def wrow(w):
        need = f'{w["q"]:g} {esc(w["item"])}' + ('' if w["known"] else ' <span class="mut" title="amount not published - assumed 1">(1?)</span>')
        cell = lambda v: (f'<td class="r"><b>{sm(v)}</b><div class="up">{sm(v / w["rep"] * 100)}/100</div></td>'
                          if v is not None else '<td class="r mut">-</td>')
        best = min((v for v in (w["bb"], w["bc"]) if v is not None), default=None)
        rc = (f'<td class="r" style="white-space:nowrap"><b style="color:#58a6ff">+{w["rep"]}</b> / '
              + (f'<b class="up">{sm(best)}</b>' if best is not None else '<span class="mut">-</span>') + '</td>')
        return (f'<tr>{rc}<td class="nm" data-iid="{w["wid"]}">{esc(w["writ"].replace("Craftsman's Writ: ", "Writ: "))}</td>'
                + cell(w["bb"]) + cell(w["bc"])
                + f'<td class="r">{sm(w["wp"])}</td><td class="mats">{need}</td>'
                f'<td class="r">{sm(w["buy"]) if w["buy"] is not None else "-"}</td>'
                f'<td class="r">{sm(w["craft"]) if w["craft"] is not None else "-"}</td>'
                f'<td class="r">+{w["rep"]}</td><td>{w["tier"]}</td></tr>')

    def crow(c):
        def cell(v, bun):
            if v is None:
                return '<td class="r mut">-</td>'
            pf = f'<div class="up">{sm(v / c["fav"])}/Favor</div>' if c["fav"] else '<div class="mut">Favor ?</div>'
            return f'<td class="r"><b>{sm(v)}</b>{pf}<div class="mut">{esc(bun[1])} {sm(bun[0])}</div></td>'
        best = min((v for v in (c["bb_tot"], c["bc_tot"]) if v is not None), default=None)
        fc = (f'<td class="r" style="white-space:nowrap"><b style="color:#58a6ff">+{c["fav"] if c["fav"] else "?"}</b> / '
              + (f'<b class="up">{sm(best)}</b>' if best is not None else '<span class="mut">-</span>') + '</td>')
        return (f'<tr>{fc}<td class="nm" data-iid="{c["cid"]}">{esc(c["name"].replace("Waylaid Crate: ", "Crate: "))}</td>'
                + cell(c["bb_tot"], c["bbun"]) + cell(c["bc_tot"], c["cbun"])
                + f'<td class="r">{sm(c["price"])}</td><td class="r">{c["fav"] if c["fav"] else "?"}</td>'
                f'<td class="r">{c["lvl"]}</td></tr>')

    H = lambda t: f'<h3 class="cg" style="text-align:center">{t}</h3>'

    wt = (H('Reputation') + '<table class="g"><thead><tr><th class="r">Rep / cost</th><th>Writ</th><th class="r">Buy writ + buy item</th><th class="r">Buy writ + craft item</th><th class="r">Writ price</th><th>Needs</th>'
          '<th class="r">Item on AH</th><th class="r">Craft item</th><th class="r">Rep</th><th>Tier</th></tr></thead><tbody>'
          + "".join(wrow(w) for w in ws[:20]) + '</tbody></table>')
    art = sorted((w for w in ws if w["tier"] == "Artisan"), key=lambda w: min(v for v in (w["bb"], w["bc"]) if v is not None))[:10]
    if art:   # the 10 cheapest Artisan writs to complete right now (+200 rep each)
        wt += (H('Artisan Writs') + '<table class="g"><thead><tr><th class="r">Rep / cost</th><th>Writ</th><th class="r">Buy writ + buy item</th><th class="r">Buy writ + craft item</th><th class="r">Writ price</th><th>Needs</th>'
          '<th class="r">Item on AH</th><th class="r">Craft item</th><th class="r">Rep</th><th>Tier</th></tr></thead><tbody>'
               + "".join(wrow(w) for w in art) + '</tbody></table>')
    ct = (H('Merchant Favor') + '<table class="g"><thead><tr><th class="r">Favor / cost</th><th>Crate</th><th class="r">Buy crate + buy bundle</th><th class="r">Buy crate + craft bundle</th>'
          '<th class="r">Crate price</th><th class="r">Favor</th><th class="r">Level</th></tr></thead><tbody>'
          + "".join(crow(c) for c in cs) + '</tbody></table>')

    # cost to buy your way up after the free 2,000 rep from the first crate (Shipping Label), Dec 8 2026 quests:
    # "You're Hired!" = 3 more stocked crates (+3,000 rep -> Friendly), "Special Deliveries" = 3 writs (+4,000 rep + the writs' rep -> Honored)
    c3 = [min(c["tot"] for c in cs)] * 3   # the same cheapest crate three times
    w3 = sorted(ws, key=lambda w: w["tot"])[:3]
    g_fr = sum(c3)
    g_hon = g_fr + sum(w["tot"] for w in w3)
    plan = (H('Cost to Honored') + '<table class="g"><thead><tr><th>Standing</th><th>How</th><th class="r">Cost now</th></tr></thead><tbody>'
            f'<tr><td class="nm">Friendly</td><td>&ldquo;You&rsquo;re Hired!&rdquo;: 3 more stocked crates (+3,000 rep)</td><td class="r"><b class="up">{sm(g_fr)}</b></td></tr>'
            f'<tr><td class="nm">Honored</td><td>&ldquo;Special Deliveries&rdquo;: 3 writs (+4,000 rep, +{sum(w["rep"] for w in w3):,} from the writs)</td><td class="r"><b class="up">{sm(g_hon)}</b></td></tr>'
            '</tbody></table>')
    return ('<section><div class="sh"><h2>Durotar Supply and Logistics</h2><span class="tag">cheapest way to the rep and '
            'Merchant&rsquo;s Favor for the DSL camp recipes, priced from the Horde PvP ruleset AH now</span></div>'
            + wt + ct + plan + '</section>')
