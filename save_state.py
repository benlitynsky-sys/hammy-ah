"""save_state.py - safely store state.zip (the live price history) in the GitHub release "data". Runs on GitHub only.
The old way deleted the saved copy before the new one had finished uploading. This never does:
  1. upload the new copy beside the old one and check its size   2. only then swap the names
  3. keep the replaced copy as state-prev.zip and, once a day, as state-day-<weekday>.zip (7 daily backups)
python save_state.py save | recover     needs GH_TOKEN and GITHUB_REPOSITORY"""
import os
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.github.com/repos/" + os.environ.get("GITHUB_REPOSITORY", "")
H = {"Authorization": "Bearer " + os.environ.get("GH_TOKEN", ""), "Accept": "application/vnd.github+json"}


def call(method, url, **kw):
    for n in range(4):
        try:
            r = requests.request(method, url, headers=H, timeout=60, **kw)
            if r.status_code < 500:
                r.raise_for_status()
                return r
        except (requests.ConnectionError, requests.Timeout):
            pass
        time.sleep(5 * (n + 1))
    raise RuntimeError(f"GitHub did not answer: {method}")


def assets():
    rel = call("GET", API + "/releases/tags/data").json()
    return rel, {a["name"]: a for a in rel["assets"]}


def rename(a, name):
    call("PATCH", f"{API}/releases/assets/{a['id']}", json={"name": name})


def delete(a):
    call("DELETE", f"{API}/releases/assets/{a['id']}")


def recover():
    """If a save was cut off between the two renames, put a good copy back as state.zip."""
    _, have = assets()
    if "state.zip" not in have:
        for n in ("state_new.zip", "state-prev.zip"):
            if n in have and have[n]["state"] == "uploaded":
                rename(have[n], "state.zip")
                return print("recovered state.zip from", n)
        sys.exit("no saved state found")


def save():
    path = os.path.join(HERE, "state.zip")
    size = os.path.getsize(path)
    rel, have = assets()
    old = have.get("state.zip")
    if "state_new.zip" in have:
        delete(have["state_new.zip"])
    for n in range(3):
        try:
            with open(path, "rb") as f:
                r = requests.post(rel["upload_url"].split("{")[0] + "?name=state_new.zip", data=f, timeout=900,
                                  headers={**H, "Content-Type": "application/zip"})
            r.raise_for_status()
            break
        except requests.RequestException as e:
            print(f"upload try {n + 1} failed: {type(e).__name__}")
            time.sleep(10)
            _, have = assets()
            if "state_new.zip" in have:
                delete(have["state_new.zip"])
    _, have = assets()
    new = have.get("state_new.zip")
    if not new or new["size"] != size or new["state"] != "uploaded":
        sys.exit("new copy not complete - old copy kept")
    if old:
        day = time.strftime("state-day-%a.zip")
        prev, d = have.get("state-prev.zip"), have.get(day)
        if prev:   # the first save of each day turns the previous copy into that weekday's backup
            if not d or time.time() - _age(d) > 2 * 86400:
                if d:
                    delete(d)
                rename(prev, day)
            else:
                delete(prev)
        rename(have["state.zip"], "state-prev.zip")
    rename(new, "state.zip")
    print(f"state saved safely ({size / 1e6:.0f} MB)")


def _age(a):
    import calendar
    return calendar.timegm(time.strptime(a["updated_at"], "%Y-%m-%dT%H:%M:%SZ"))


if __name__ == "__main__":
    {"save": save, "recover": recover}[sys.argv[1]]()
