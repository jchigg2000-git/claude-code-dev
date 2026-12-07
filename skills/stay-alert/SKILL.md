---
name: stay-alert
description: Keep this session awake on a zero-token timer until a deadline (default 12 hours, or a time passed as an argument, e.g. `/stay-alert --8:00 am`). A small script sleeps in the background and wakes the agent every N minutes, with N chosen by the agent for the job at hand. On each wake the agent does its check (are tokens being spent, is work still moving, is anything waiting on it), acts, and re-arms. Fire on `/stay-alert`, "stay alert", "stay awake until …", "keep yourself awake", "set a timer to wake yourself".
argument-hint: "[--<time> e.g. --8:00 am | --06:00 | --+6h] [what to watch]"
allowed-tools: Bash, Read
---

# /stay-alert

Keeps this session awake until a deadline without spending tokens while it waits. The waiting
is done by `scripts/stay_alert.py`, run as a **background** Bash task. When it exits, the
harness re-invokes the agent. One run is one wait.

## 1. Arm

1. **Deadline.** It comes from the argument. These forms work: `--8:00 am`, `8am`, `06:00`, `18:30`, `+90m` and `+6h`.
   With no argument, it's 12 hours from now. A clock time that has already passed today means
   tomorrow, and times are local.
2. **What to check on each wake.** It comes from the rest of the argument, or from what the session is doing. Examples: "are tokens being spent", "is the build moving", "any replies owed". Write it down in one line before arming. If there's nothing to watch, ask once.
3. **Pick N (minutes)**, judged fresh each time from the job; there's no fixed default.
   - How fast does the watched thing change, and how costly is a late reaction? Tight work
     (a meter you must land on a deadline, a run that can stall) needs a shorter N. Slow work
     needs a longer one.
   - Each wake costs tokens. A main session's prompt cache lives about 1 hour, so a wake after
     more than ~55 min of quiet re-writes the whole context. Prefer an N under 55 unless wakes
     are rare enough that the rewrite doesn't matter.
   - Other wake sources already running (watchers, task notifications, incoming messages)
     cover part of the gap, so N can be longer when they're active.
   - Re-judge N at each wake, and pass a new `--every` when the situation changes (closer to
     the deadline usually means shorter).
4. Run it in the background (`run_in_background: true`), never in the foreground and never in a
   poll loop in your own turn:
   ```
   python3 -I ~/.claude/skills/stay-alert/scripts/stay_alert.py start <UNTIL> --every <N> --name <job>
   ```
   Tell the user in one line: the deadline, N and why, and what you'll check.

## 2. On each wake

- `[stay-alert] tick …`: do the check you wrote down, act on it (and if things are idle that
  should be busy, start or hand out work), then re-arm in the background:
  `stay_alert.py tick --name <job> [--every <new N>]`. Report to the user only when something
  changed or needs them. A quiet tick gets no message.
- `[stay-alert] DEADLINE …`: stop. Don't re-arm. Give a one-line wrap-up of what was kept
  alive.
- **Exit 2:** read the line, fix the argument, re-arm.

`stay_alert.py status --name <job>` shows the deadline and time left. `stop --name <job>`
cancels the deadline, and the next tick exits without waiting. Each `--name` keeps its own deadline, so
two jobs can run side by side.

## Rules

- Only one background stay-alert wait per `--name` at a time. Re-arm only after the last one
  exited.
- The timer only wakes you, and the check is the work. Never sleep in the foreground or poll in a turn.
- If the session has other zero-token watchers (meters, logs, units), keep them. stay-alert is
  the floor that guarantees a wake even when they stay quiet.
