"""publish_web.py - put the interactive market report on GitHub Pages (as index.html) so Discord can link to it.
Needs two settings you add to config.json yourself:
  "GITHUB_REPO":  "yourname/hammy-ah"
  "GITHUB_TOKEN": "<fine-grained token with Contents: Read and write on that one repo>"
Nothing is uploaded until both are set. The token is never printed.
Run by hand:  python publish_web.py  (uploads the newest Interactive page)"""
import base64
import glob
import json
import os

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
AUTHOR = {"name": "Hammy's Toolchest", "email": "361234135+hammystoolchest@users.noreply.github.com"}   # commits never show a personal name/email


def settings():
    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
    return (cfg.get("GITHUB_REPO") or "").strip().strip("/"), (cfg.get("GITHUB_TOKEN") or "").strip()


def page_url(repo):
    owner, name = repo.split("/", 1)
    if name.lower() == f"{owner.lower()}.github.io":   # an org/user site repo is served at the root
        return f"https://{name.lower()}/"
    return f"https://{owner.lower()}.github.io/{name}/"


def publish_file(local, remote):
    """Upload any file (e.g. lookup.json) next to index.html. Returns a short message."""
    repo, token = settings()
    if not repo or not token or not os.path.exists(local):
        return f"{remote} skipped"
    api = f"https://api.github.com/repos/{repo}/contents/{remote}"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        r = requests.get(api, headers=h, timeout=30)
        body = {"message": f"update {remote}", "author": AUTHOR, "committer": AUTHOR, "content": base64.b64encode(open(local, "rb").read()).decode()}
        if r.status_code == 200:
            body["sha"] = r.json().get("sha")
        requests.put(api, headers=h, json=body, timeout=300).raise_for_status()
        return f"{remote} updated"
    except requests.RequestException as e:
        return f"{remote} upload failed {getattr(e.response, 'status_code', '')}".strip()


def publish(html_path, remote="index.html"):
    """Upload html_path as `remote` (index.html = the Horde page). Returns (url or None, message)."""
    repo, token = settings()
    if not repo or not token:
        return None, "web page skipped: GITHUB_REPO / GITHUB_TOKEN not set in config.json"
    api = f"https://api.github.com/repos/{repo}/contents/{remote}"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        r = requests.get(api, headers=h, timeout=30)
        sha = r.json().get("sha") if r.status_code == 200 else None
        body = {"message": f"report update {os.path.basename(html_path)}", "author": AUTHOR, "committer": AUTHOR,
                "content": base64.b64encode(open(html_path, "rb").read()).decode()}
        if sha:
            body["sha"] = sha
        r = requests.put(api, headers=h, json=body, timeout=60)
        r.raise_for_status()
        return page_url(repo), "web page updated"
    except requests.RequestException as e:
        return None, f"web page upload failed {getattr(e.response, 'status_code', '')}".strip()   # never print the token


if __name__ == "__main__":
    newest = max(glob.glob(os.path.join(HERE, "output", "*Interactive.html")), key=os.path.getmtime)
    url, msg = publish(newest)
    print(msg, url or "")
