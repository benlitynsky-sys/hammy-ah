"""forever_leveling.py - cheapest 1-300 leveling route per profession, built from WoW Forever's own recipe data
(forever_trainer_recipes.txt, pulled from Wowhead's Forever spell lists) and the latest AH prices.

Rules:
- only recipes a Horde player can learn without luck: trainer recipes, the starter recipes every new crafter knows,
  and recipes sold by a Horde-reachable vendor (not reputation vendors)
- recipes on a cooldown (Mooncloth, transmutes) and spells with no materials (Disenchant) are left out
- recipes that need a specialization (Armorsmith, Weaponsmith, Goblin/Gnomish, Dragonscale/Elemental/Tribal) are left out
- skill-up chance per craft: 100% while orange; (gray - skill) / (gray - yellow) once yellow or green; 0 when gray
"""
import csv
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RANGES = ((1, 150), (150, 300))
MERGE_MAX = 500   # copper: fold a 1-2 point recipe switch into its neighbour when that costs under 5s extra

# Wowhead lists no source for these, but classic trainers teach them (checked against the CMaNGOS trainer data)
CLASSIC_TRAINER = {("First Aid", "Heavy Mageweave Bandage"), ("First Aid", "Runecloth Bandage"),
                   ("First Aid", "Heavy Runecloth Bandage"), ("Tailoring", "Brown Linen Shirt"),
                   ("Tailoring", "Simple Linen Pants")}
# recipes that need a specialization (Wowhead Forever 'specialization' field, Nov 28 2026)
SPEC = {
    "Blacksmithing": {"Truesilver Gauntlets", "Truesilver Breastplate", "The Shatterer", "Phantom Blade", "Blight",
                      "Truesilver Champion", "Titanic Leggings", "Heartseeker", "Sageblade", "Persuader"},
    "Engineering": {"Goblin Rocket Boots", "Goblin Rocket Fuel Recipe", "Goblin Mortar", "Goblin Mining Helmet",
                    "Goblin Construction Helmet", "The Big One", "Goblin Bomb Dispenser", "Goblin Rocket Helmet",
                    "Gnomish Death Ray", "Goblin Sapper Charge", "Inlaid Mithril Cylinder Plans", "Gnomish Goggles",
                    "Gnomish Shrink Ray", "Gnomish Net-o-Matic Projector", "Gnomish Harm Prevention Belt",
                    "Gnomish Rocket Boots", "Gnomish Battle Chicken", "Gnomish Mind Control Cap", "Goblin Dragon Gun",
                    "Pet Bombling", "Lil' Smoky", "Dimensional Ripper - Everlook", "Ultrasafe Transporter - Gadgetzan"},
    "Leatherworking": {"Dragonscale Gauntlets", "Wolfshead Helm", "Gauntlets of the Sea", "Helm of Fire",
                       "Feathered Breastplate", "Dragonscale Breastplate", "Stormshroud Pants", "Stormshroud Shoulders",
                       "Living Breastplate", "Blue Dragonscale Leggings", "Green Dragonscale Gauntlets"},
}

COOLDOWN = {"Mooncloth"}   # plus every "Transmute: ..." (alchemy transmutes)


def load():
    out = []
    for ln in open(os.path.join(HERE, "forever_trainer_recipes.txt"), encoding="utf-8").read().splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        prof, name, learn, colors, creates, reag, src = ln.split("|")
        o, y, g, gr = (int(c) for c in colors.split("/"))
        cid, qmin, qmax = (int(c) for c in creates.split("*")) if creates else (None, 0, 0)
        out.append(dict(prof=prof, name=name, learn=int(learn), o=o, y=y, g=g, gr=gr, out=cid, qty=(qmin + qmax) / 2,
                        reagents=[tuple(int(c) for c in r.split("*")) for r in reag.split(",") if r],
                        src=set(src.split(".")) if src else set()))
    return out


def cook_vendors():
    """recipe -> 'Vendor: X (zone)' for cooking recipes a Horde player can buy (cooking_sources.csv)"""
    v = {}
    try:
        for r in csv.DictReader(open(os.path.join(HERE, "cooking_sources.csv"), encoding="utf-8"), delimiter="|"):
            if r["learn"].startswith("Vendor:"):
                v[r["recipe"]] = r["learn"]
    except (OSError, KeyError):
        pass
    return v


def how_learned(r, cv):
    """None if a Horde player can't reliably learn it, else a short note."""
    if r["name"] in SPEC.get(r["prof"], ()) or r["gr"] <= r["learn"] or not r["out"] and r["prof"] != "Enchanting":
        return None
    if not r["reagents"]:
        return None   # Disenchant and other no-material spells: not a craft you can repeat for skill
    if r["name"].startswith("Transmute") or r["name"] in COOLDOWN:
        return None   # on a cooldown - can't be crafted over and over
    if "6" in r["src"]:
        return "trainer"
    if not r["src"] and r["o"] == 0 and 0 < r["y"] <= 80 and r["learn"] <= 80:
        return "starter"   # known as soon as you learn the profession (Wowhead shows orange 0 and no source)
    if (r["prof"], r["name"]) in CLASSIC_TRAINER:
        return "trainer"
    if "5" in r["src"]:
        v = vendor_of(r)
        if v:
            return v
    return None


_VEND = None


def vendor_of(r):
    """'Vendor: NPC (Zone)' if a Horde player can buy this recipe without luck (not limited stock), else None.
    From recipe_vendors.txt: prof|recipe name|npc|zone|horde 1/0|limited 1/0"""
    global _VEND
    if _VEND is None:
        _VEND = {}
        try:
            for ln in open(os.path.join(HERE, "recipe_vendors_alliance.txt" if os.environ.get("HAMMY_AH") == "110" else "recipe_vendors.txt"), encoding="utf-8").read().splitlines():
                if ln and not ln.startswith("#"):
                    p, n, npc, zone, horde, limited = ln.split("|")
                    if horde == "1":
                        _VEND.setdefault((p, n), f"Vendor: {npc}" + (f" ({zone})" if zone else "")
                                         + (" - limited stock, may need to wait for a restock" if limited == "1" else ""))
        except OSError:
            pass
    return _VEND.get((r["prof"], r["name"]))


def learn_at(r, how):
    return 1 if how == "starter" else r["learn"]


def chance(r, s):
    """chance one craft at skill s gives a point"""
    if s >= r["gr"]:
        return 0.0
    if s < r["y"]:
        return 1.0
    return (r["gr"] - s) / (r["gr"] - r["y"])


def route_exact(prof, lo, hi, cost_of, recipes=None, cv=None):
    """[(from, to, crafts, recipe, how, cost_each)] - cheapest expected route from lo to hi.
    cost_of(recipe) -> copper per craft or None (mats not buyable)."""
    recipes = recipes if recipes is not None else load()
    cv = cv if cv is not None else cook_vendors()
    cand = []
    for r in recipes:
        if r["prof"] != prof:
            continue
        how = how_learned(r, cv)
        if not how:
            continue
        c = cost_of(r)
        if c is None:
            continue
        cand.append((r, how, c))
    # per skill point: expected cost of each usable recipe
    def per_point(s):
        return {id(r): (c / p, r, how, c) for r, how, c in cand
                for p in [chance(r, s)] if learn_at(r, how) <= s and p > 0}
    # exact: each skill point is bought independently, so the cheapest route takes the cheapest recipe at every point
    best_at = {}
    for t in range(lo, hi):
        o = per_point(t)
        if o:
            best_at[t] = min(o.values(), key=lambda v: v[0])
    # tidy: a short run (1-2 points) between other recipes is folded into a neighbour if that costs under MERGE_MAX extra
    pts = [(t, best_at.get(t)) for t in range(lo, hi)]
    def runs():
        out = []
        for t, v in pts:
            k = id(v[1]) if v else None
            if out and out[-1][0] == k:
                out[-1][2] = t + 1
            else:
                out.append([k, t, t + 1])
        return out
    changed = True
    while changed:
        changed = False
        rs = runs()
        for i, (k, a0, a1) in enumerate(rs):
            if k is None or a1 - a0 > 2 or len(rs) == 1:
                continue
            for j in (i - 1, i + 1):
                if not 0 <= j < len(rs) or rs[j][0] is None:
                    continue
                nb = next(v for t, v in pts if v and id(v[1]) == rs[j][0])
                r2, how2, c2 = nb[1], nb[2], nb[3]
                extra, ok = 0.0, True
                for t in range(a0, a1):
                    p = chance(r2, t)
                    if p <= 0 or learn_at(r2, how2) > t:
                        ok = False
                        break
                    extra += c2 / p - best_at[t][0]
                if ok and extra <= MERGE_MAX:
                    for t in range(a0, a1):
                        pts[t - lo] = (t, (c2 / chance(r2, t), r2, how2, c2))
                    changed = True
                    break
            if changed:
                break
    steps, gaps = [], []
    for k, a0, a1 in runs():
        if k is None:
            gaps.extend(range(a0, a1))
            continue
        _, r, how, c = pts[a0 - lo][1]
        crafts = sum(1 / chance(r, t) for t in range(a0, a1))
        steps.append((a0, a1, math.ceil(crafts - 1e-9), r, how, c))
    return steps, gaps


GREEDY_SLACK = 1.10   # greedy: keep the current recipe while within 10% of the cheapest per point


def route_greedy(prof, lo, hi, cost_of, recipes=None, cv=None):
    """[(from, to, crafts, recipe, how, cost_each)] - cheapest expected route from lo to hi.
    cost_of(recipe) -> copper per craft or None (mats not buyable)."""
    recipes = recipes if recipes is not None else load()
    cv = cv if cv is not None else cook_vendors()
    cand = []
    for r in recipes:
        if r["prof"] != prof:
            continue
        how = how_learned(r, cv)
        if not how:
            continue
        c = cost_of(r)
        if c is None:
            continue
        cand.append((r, how, c))
    # per skill point: expected cost of each usable recipe
    def per_point(s):
        return {id(r): (c / p, r, how, c) for r, how, c in cand
                for p in [chance(r, s)] if learn_at(r, how) <= s and p > 0}
    steps, s, gaps = [], lo, []
    while s < hi:
        opts = per_point(s)
        if not opts:
            gaps.append(s)
            s += 1
            continue
        best = min(v[0] for v in opts.values())
        # run length each recipe can keep while within GREEDY_SLACK of the cheapest
        pick, pick_len, pick_cost = None, 0, 0
        for k, (e, r, how, c) in opts.items():
            if e > best * GREEDY_SLACK + 1:
                continue
            t, tot = s, 0.0
            while t < hi:
                o2 = per_point(t)
                if k not in o2 or o2[k][0] > min(v[0] for v in o2.values()) * GREEDY_SLACK + 1:
                    break
                tot += o2[k][0]
                t += 1
            if t - s > pick_len or (t - s == pick_len and tot < pick_cost):
                pick, pick_len, pick_cost = (r, how, c), t - s, tot
        r, how, c = pick
        crafts = sum(1 / chance(r, t) for t in range(s, s + pick_len))
        steps.append((s, s + pick_len, math.ceil(crafts - 1e-9), r, how, c))
        s += pick_len
    return steps, gaps


def route(prof, lo, hi, cost_of, recipes=None, cv=None):
    """cheapest route at current prices: builds the exact per-point route and the long-run greedy route, keeps whichever
    totals less (crafts rounded up per step, the way the kit shows it). Runs on every update with the latest AH prices."""
    best = None
    for f in (route_exact, route_greedy):
        steps, gaps = f(prof, lo, hi, cost_of, recipes, cv)
        tot = sum(n * c for *_, n, r, how, c in steps)
        if best is None or tot < best[0] - 1:
            best = (tot, steps, gaps)
    return best[1], best[2]
