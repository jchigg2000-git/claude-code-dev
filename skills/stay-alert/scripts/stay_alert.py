#!/usr/bin/env python3
"""Zero-token wake timer for /stay-alert.

One run = one wait. It sleeps until the next tick (or the deadline, whichever is sooner),
prints one line, and exits, so the agent's background task finishes and re-invokes it.
The deadline is kept in a state file, so each re-arm keeps the same end time.

  stay_alert.py start [UNTIL] --every N [--name NAME]   set the deadline, then wait one tick
  stay_alert.py tick [--every N] [--name NAME]          wait one more tick (re-arm)
  stay_alert.py status [--name NAME]                    print the deadline and time left
  stay_alert.py stop [--name NAME]                      clear the deadline

UNTIL forms: "8:00 am", "8am", "06:00", "18:30", "+90m", "+6h". A leading "--" is ignored,
so "--8:00 am" works. The default is 12 hours from now. A clock time that has already
passed today means tomorrow. Times are local.

Exit 0 with "[stay-alert] tick ..." means do the check and re-arm. Exit 0 with
"[stay-alert] DEADLINE ..." means stop: don't re-arm.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

STATE_DIR = os.path.expanduser("~/.claude/state/stay-alert")


def parse_until(text, now):
    if not text:
        return now + timedelta(hours=12)
    s = text.strip().lower().lstrip("-").strip().replace(" ", "")
    m = re.fullmatch(r"\+(\d+(?:\.\d+)?)(m|min|h|hr|hours?)", s)
    if m:
        n = float(m.group(1))
        return now + (timedelta(hours=n) if m.group(2).startswith("h") else timedelta(minutes=n))
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm|a|p)?", s)
    if not m:
        raise ValueError(f"can't read time {text!r}; try '8:00 am', '06:00' or '+6h'")
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap:
        if not 1 <= h <= 12:
            raise ValueError(f"bad hour in {text!r}")
        h = h % 12 + (12 if ap.startswith("p") else 0)
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        raise ValueError(f"bad time {text!r}")
    t = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    return t if t > now else t + timedelta(days=1)


def state_path(name):
    return os.path.join(STATE_DIR, f"{re.sub(r'[^A-Za-z0-9_.-]', '_', name)}.json")


def load(name):
    p = state_path(name)
    return json.load(open(p)) if os.path.exists(p) else None


def save(name, st):
    os.makedirs(STATE_DIR, exist_ok=True)
    json.dump(st, open(state_path(name), "w"))


def fmt_left(td):
    mins = max(0, int(td.total_seconds() // 60))
    return f"{mins // 60}h{mins % 60:02d}m"


def wait_one(name, every):
    st = load(name)
    if not st:
        print(f"[stay-alert] no deadline set for {name!r}; run 'start' first")
        return 2
    deadline = datetime.fromisoformat(st["deadline"])
    every = every or st["every"]
    now = datetime.now()
    if now >= deadline:
        print(f"[stay-alert] DEADLINE {deadline:%H:%M} reached ({name}); stop and don't re-arm")
        return 0
    wake = min(now + timedelta(minutes=every), deadline)
    time.sleep(max(0, (wake - now).total_seconds()))
    st["ticks"] = st.get("ticks", 0) + 1
    st["every"] = every
    save(name, st)
    now = datetime.now()
    if now >= deadline:
        print(f"[stay-alert] DEADLINE {deadline:%H:%M} reached ({name}); stop and don't re-arm")
    else:
        print(f"[stay-alert] tick {st['ticks']} at {now:%H:%M} ({name}) | {fmt_left(deadline - now)} "
              f"left until {deadline:%a %H:%M} | every {every:g}m | do your check, then re-arm with 'tick'")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("start", "tick", "status", "stop"))
    ap.add_argument("until", nargs="*")
    ap.add_argument("--every", type=float)
    ap.add_argument("--name", default="default")
    a, extra = ap.parse_known_args()
    until = " ".join(a.until + [e for e in extra if not e.startswith("--name")]).strip() or None
    now = datetime.now()
    if a.cmd == "start":
        if not a.every:
            print("[stay-alert] --every N (minutes) is required at start; the agent picks N")
            return 2
        try:
            deadline = parse_until(until, now)
        except ValueError as e:
            print(f"[stay-alert] {e}")
            return 2
        save(a.name, {"deadline": deadline.isoformat(), "every": a.every, "ticks": 0,
                      "started": now.isoformat()})
        print(f"[stay-alert] armed ({a.name}) until {deadline:%a %H:%M}, every {a.every:g}m",
              flush=True)
        return wait_one(a.name, a.every)
    if a.cmd == "tick":
        return wait_one(a.name, a.every)
    if a.cmd == "status":
        st = load(a.name)
        if not st:
            print(f"[stay-alert] none ({a.name})")
            return 0
        d = datetime.fromisoformat(st["deadline"])
        print(f"[stay-alert] {a.name}: until {d:%a %H:%M} ({fmt_left(d - now)} left), "
              f"every {st['every']:g}m, {st.get('ticks', 0)} ticks")
        return 0
    if a.cmd == "stop":
        p = state_path(a.name)
        if os.path.exists(p):
            os.remove(p)
        print(f"[stay-alert] stopped ({a.name})")
        return 0


if __name__ == "__main__":
    sys.exit(main())
