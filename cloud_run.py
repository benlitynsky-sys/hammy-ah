"""cloud_run.py - one GitHub Actions pass (no PC needed): scan Horde AH 113 once; if Blizzard published a new
snapshot, build the report, update the web page and edit the Discord post (hourly.py), then trim old rows.
WoW Forever / US / PvP ruleset / Horde AH 113 only - it refuses to run with any other setting."""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import forever_ah as F

KEEP_DAYS = 13   # the working file keeps 13 days; anything older is moved to the permanent monthly archive first


def prune(cfg):
    """Once a day per AH (Horde 3am, Alliance 4am, Blackwater 5am), copy rows older than KEEP_DAYS into the permanent
    archive (release "archive"), and only then delete them here. If the archive upload fails nothing is deleted.
    At most one AH per run, so a run never gets near GitHub's 30-minute limit."""
    for ah, hour in (("113", 3), ("110", 4), ("116", 5)):
        con = F.db_connect(cfg, ah)
        oldest = con.execute("SELECT MIN(ts) FROM allsnap").fetchone()[0]
        db = con.execute("PRAGMA database_list").fetchone()[2]
        con.close()
        late = oldest and oldest < time.time() - (KEEP_DAYS + 4) * 86400   # missed a day or two - catch up now
        if time.localtime().tm_hour != hour and not late:
            continue
        try:
            import archive
            print(ah, archive.archive(cfg, db, keep_days=KEEP_DAYS, ah=ah))
        except Exception as e:
            print(f"{ah} archive failed, nothing deleted: {e}")
            continue
        return


def name_gear(cfg, api, budget=300, ah="113"):
    """Look up the name of every item seen on this AH (gear and commodities) that we don't have a name for yet, so the
    search tile can find it. Cached in iteminfo, so each item is only ever looked up once."""
    from concurrent.futures import ThreadPoolExecutor
    import urllib.error
    con = F.db_connect(cfg, ah)
    todo = [i for (i,) in con.execute("SELECT item_id FROM (SELECT item_id FROM gearsnap UNION SELECT item_id FROM allsnap) WHERE item_id NOT IN "
                                      "(SELECT item_id FROM iteminfo WHERE name NOT LIKE 'item %')")]
    if not todo:
        con.close()
        return
    api._token()
    stop = time.time() + budget

    def one(iid):
        if time.time() > stop:
            return None
        it = {}
        # Forever's own item list first; older items missing there come from Blizzard's Classic Era list (names only -
        # prices still only ever come from AH 113)
        for ns in ("static-forever-us", "static-classic1x-us"):
            try:
                it, _ = api.get(f"/data/wow/item/{iid}", ns)
                break
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    return None   # rate limit / outage: try again next hour
            except Exception:
                return None
        s = lambda v: v.get("name", "") if isinstance(v, dict) else (v or "")
        sell = it.get("sell_price")
        sell = sell if isinstance(sell, int) else (sell or {}).get("value", 0) if isinstance(sell, dict) else 0
        return (iid, s(it.get("name")) or f"item {iid}", s(it.get("item_class")), s(it.get("item_subclass")),
                it.get("required_level") or 0, sell or 0)

    with ThreadPoolExecutor(30) as ex:
        rows = [r for r in ex.map(one, todo) if r]
    con.executemany("INSERT OR REPLACE INTO iteminfo VALUES (?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    print(f"gear names: {len(rows)} looked up, {len(todo) - len(rows)} left for next time")


def in_window(cfg):
    """True when Blizzard's next hourly snapshot is close. Its minute moves around (:26, :04, :32, :16 so far), so this
    goes by the last one: watch from 12 minutes before an hour has passed until 15 minutes after."""
    from email.utils import parsedate_to_datetime
    con = F.db_connect(cfg, "113")
    lm = F.meta_get(con, "last_modified")
    con.close()
    if not lm:
        return False
    age = time.time() - parsedate_to_datetime(lm).timestamp()
    return 48 * 60 <= age <= 75 * 60


RUN_BUDGET = 21 * 60  # GitHub stops a run at 30 min - a run that starts at :05 still watches past :26 and has ~7 min to build


def wait_for_snapshot(cfg, api, started):
    """Watch for Blizzard's next snapshot with a cheap 'changed since?' check every 15 s (no download). Returns True
    when new data is out; False when it's well overdue or this run is out of time."""
    import urllib.error
    con = F.db_connect(cfg, "113")
    lm = F.meta_get(con, "last_modified")
    con.close()
    path = f"/data/wow/ruleset/{cfg['RULESET']}/auctions/113/commodities"
    while time.time() - started < RUN_BUDGET and in_window(cfg):
        try:
            api.get(path, cfg["NAMESPACE"], {"If-Modified-Since": lm} if lm else None)
            return True                      # 200 = something new
        except urllib.error.HTTPError as e:
            if e.code != 304:
                print(f"watch: Blizzard said {e.code}")
        except Exception as e:
            print(f"watch: {e}")
        time.sleep(15)
    return False


def start_next_run(cfg):
    """Hand the watch to a fresh run (GitHub caps a run at 30 min); it starts the moment this one saves."""
    import requests
    try:
        requests.post(f"https://api.github.com/repos/{cfg['GITHUB_REPO']}/actions/workflows/scan.yml/dispatches",
                      headers={"Authorization": f"Bearer {cfg['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"},
                      json={"ref": "main"}, timeout=30).raise_for_status()
        print("watch: handed off to a new run")
    except Exception as e:
        print(f"watch: could not start the next run ({e})")


def page_code():
    """Fingerprint of the files the web page is built from (code and its fixed lists), not the saved prices or built pages."""
    import glob
    import hashlib
    import cloud_state
    skip = set(cloud_state.FILES) | {"config.json", "pick.json"}
    h = hashlib.sha1()
    for p in sorted(glob.glob("*.py") + glob.glob("*.json") + glob.glob("*.txt")):
        if p not in skip and not p.startswith("lookup"):
            h.update(p.encode() + open(p, "rb").read())
    return h.hexdigest()


def code_changed(cfg, code):
    """True once per change: the page files differ from the ones the last page was built with."""
    con = F.db_connect(cfg, "113")
    old = F.meta_get(con, "page_code")
    if old != code:
        F.meta_set(con, "page_code", code)
        con.commit()
    con.close()
    return old != code


def main():
    cfg = F.load_config()
    if (str(cfg.get("AUCTION_HOUSE")) != "113" or str(cfg.get("RULESET")) != "1"
            or cfg.get("NAMESPACE") != "dynamic-forever-us"):
        sys.exit("cloud scan is for WoW Forever US PvP Horde AH 113 only")
    api = F.Api(cfg)
    started = time.time()
    F.check_market(cfg, api)
    new = F.poll_once(cfg, "113", api)
    if code_changed(cfg, page_code()) and not new:   # page edited since the last build - rebuild it from the saved prices
        print("page files changed: rebuilding the page without waiting for new prices")
        try:
            import archive
            archive.fetch_all(cfg)
        except Exception as e:
            print(f"archive download skipped: {e}")
        subprocess.run([sys.executable, "-u", os.path.join(HERE, "hourly.py")], timeout=1500)
        return
    if not new and in_window(cfg):
        # GitHub often starts scheduled runs late, so rather than miss the snapshot, wait for it right here
        print("watch: waiting for the next snapshot")
        if wait_for_snapshot(cfg, api, started):
            new = F.poll_once(cfg, "113", api)
        elif in_window(cfg):
            start_next_run(cfg)
    if new:
        try:   # Alliance and Blackwater auction houses on the same ruleset (web page tabs)
            F.check_faction_ahs(cfg, api)
            for ah in ("110", "116"):
                try:
                    F.poll_once(cfg, ah, api)
                except Exception as e:
                    print(f"AH {ah} scan skipped: {e}")
        except SystemExit as e:
            print(f"faction scans skipped: {e}")
        try:   # older history for the item charts (they show everything since tracking began)
            import archive
            archive.fetch_all(cfg)
        except Exception as e:
            print(f"archive download skipped: {e}")
        for ah in ("113", "110", "116"):   # every tab's search needs names for the gear seen on its AH
            try:
                name_gear(cfg, api, ah=ah)
            except Exception as e:
                print(f"gear names ({ah}) skipped: {e}")
        subprocess.run([sys.executable, "-u", os.path.join(HERE, "hourly.py")], timeout=1500)
        prune(cfg)


if __name__ == "__main__":
    main()
