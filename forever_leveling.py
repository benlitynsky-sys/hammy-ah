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
SLACK = 1.10   # keep using the current recipe while it costs at most 10% more per skill point than the cheapest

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


def route(prof, lo, hi, cost_of, recipes=None, cv=None):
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
        # run length each recipe can keep while within SLACK of the cheapest
        pick, pick_len, pick_cost = None, 0, 0
        for k, (e, r, how, c) in opts.items():
            if e > best * SLACK + 1:
                continue
            t, tot = s, 0.0
            while t < hi:
                o2 = per_point(t)
                if k not in o2 or o2[k][0] > min(v[0] for v in o2.values()) * SLACK + 1:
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
