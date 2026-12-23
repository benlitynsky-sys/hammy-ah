"""verify_history.py <folder> - checks every price-history file and reports what it covers, per auction house."""
import glob
import os
import re
import sqlite3
import sys
import time

L = lambda t: time.strftime("%Y-%m-%d %H:%M", time.gmtime(t - 7 * 3600))
seen, bad = {}, False
for p in sorted(glob.glob(os.path.join(sys.argv[1], "ah*.sqlite"))):
    c = sqlite3.connect(p)
    ok = c.execute("PRAGMA quick_check").fetchone()[0]
    ts = [t for (t,) in c.execute("SELECT DISTINCT ts FROM allsnap ORDER BY ts")]
    print(os.path.basename(p), ok, len(ts), "scans", (L(ts[0]) + " to " + L(ts[-1])) if ts else "-",
          {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for (t,) in c.execute(
              "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('allsnap','gearsnap','sales','snap')").fetchall()})
    bad |= ok != "ok"
    seen.setdefault(re.search(r"ah_?(\d+)", os.path.basename(p)).group(1), set()).update(ts)
for ah, s in seen.items():
    s = sorted(s)
    gaps = [(b - a, a) for a, b in zip(s, s[1:]) if b - a > 5400]
    print(f"AH {ah}: {len(s)} scans, {L(s[0])} to {L(s[-1])}, {len(gaps)} gaps over 1.5 h; longest:",
          ", ".join(f"{g / 3600:.1f}h from {L(a)}" for g, a in sorted(gaps, reverse=True)[:6]))
sys.exit(1 if bad else 0)
