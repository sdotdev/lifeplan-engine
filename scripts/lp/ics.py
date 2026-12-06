"""Export daily notes to an RFC 5545 .ics file (floating local times, with alarms)."""
import hashlib

from .model import Day, Vault
from .util import fmt_time

PRODID = "-//lifeplan-engine//EN"


def _esc(s):
    return (str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\n", "\\n"))


def _fold(line):
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    out, cur = [], b""
    for ch in line:
        c = ch.encode("utf-8")
        if len(cur) + len(c) > (75 if not out else 74):
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += c
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def _dt(date, minutes):
    d = date.strftime("%Y%m%d")
    if minutes >= 1440:
        import datetime as dt
        d = (date + dt.timedelta(days=1)).strftime("%Y%m%d")
        minutes -= 1440
    return f"{d}T{minutes // 60:02d}{minutes % 60:02d}00"


def _all_day_events(day):
    import datetime as dt
    lines = []
    for title, kv in day.all_day():
        uid = hashlib.sha1(f"{day.date}|allday|{title}".encode()).hexdigest()[:16] + "@lifeplan"
        busy = kv.get("mode", "info") in ("away", "off", "busy")
        lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{_dt(day.date, 0)}Z",
                  f"DTSTART;VALUE=DATE:{day.date.strftime('%Y%m%d')}",
                  f"DTEND;VALUE=DATE:{(day.date + dt.timedelta(days=1)).strftime('%Y%m%d')}",
                  f"SUMMARY:{_esc(title)}", f"TRANSP:{'OPAQUE' if busy else 'TRANSPARENT'}", "END:VEVENT"]
    return lines


def day_events(day, lead=10, include_travel=True):
    lines = _all_day_events(day)
    for b in sorted(day.blocks, key=lambda b: b.start):
        if b.status not in ("planned", "done") or b.end <= b.start:
            continue
        uid = hashlib.sha1(f"{day.date}|{b.title}|{b.start}".encode()).hexdigest()[:16] + "@lifeplan"
        stamp = _dt(day.date, 0)
        desc = (f"tier={b.tier}; status={b.status}" + (f"; with={b.with_}" if b.with_ else "") +
                (f"; goal={b.extra['goal']}" if b.extra.get("goal") else ""))
        lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}Z",
                  f"DTSTART:{_dt(day.date, b.eff_start)}", f"DTEND:{_dt(day.date, b.eff_end)}",
                  f"SUMMARY:{_esc(b.title)}", f"DESCRIPTION:{_esc(desc)}",
                  f"CATEGORIES:{_esc(b.tier)}"]
        if b.location:
            lines.append(f"LOCATION:{_esc(b.location)}")
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(b.title)}",
                  f"TRIGGER:-PT{int(lead)}M", "END:VALARM", "END:VEVENT"]
        for c in sorted(b.children, key=lambda c: (c.start, c.end)):
            if c.status not in ("planned", "done") or c.end <= c.start:
                continue
            cuid = hashlib.sha1(f"{uid}|{c.title}|{c.start}".encode()).hexdigest()[:16] + "@lifeplan"
            delta = b.start - b._orig_start
            lines += ["BEGIN:VEVENT", f"UID:{cuid}", f"DTSTAMP:{stamp}Z",
                      f"DTSTART:{_dt(day.date, c.start + delta)}", f"DTEND:{_dt(day.date, c.end + delta)}",
                      f"SUMMARY:{_esc(c.title)}",
                      f"DESCRIPTION:{_esc('inside ' + b.title + '; status=' + c.status)}",
                      f"CATEGORIES:{_esc(c.tier)}"]
            if b.location:
                lines.append(f"LOCATION:{_esc(b.location)}")
            lines.append("END:VEVENT")
        if include_travel and b.travel_buffer > 0:
            tuid = hashlib.sha1(f"{uid}|travel".encode()).hexdigest()[:16] + "@lifeplan"
            lines += ["BEGIN:VEVENT", f"UID:{tuid}", f"DTSTAMP:{stamp}Z",
                      f"DTSTART:{_dt(day.date, max(0, b.eff_start - b.travel_buffer))}",
                      f"DTEND:{_dt(day.date, b.eff_start)}",
                      f"SUMMARY:{_esc('Travel to ' + (b.location or b.title))}",
                      "TRANSP:TRANSPARENT", "END:VEVENT"]
    return lines


def build_ics(days, lead=10):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN",
             "X-WR-CALNAME:lifeplan"]
    for d in days:
        lines += day_events(d, lead)
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


def export_vault(vault_path, out_path=None, dates=None):
    v = Vault(vault_path)
    lead = v.config.get("nudge_lead_minutes", 10)
    days = [Day.load(f) for f in v.day_files()]
    if dates:
        days = [d for d in days if d.date.isoformat() in dates]
    text = build_ics(days, lead if isinstance(lead, int) else 10)
    if out_path:
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return text


def parse_ics(text):
    """Minimal parser used by tests: returns list of event dicts. Raises ValueError if malformed."""
    raw = text.replace("\r\n ", "").replace("\n ", "")
    if "\r\n" not in text:
        raise ValueError("ICS must use CRLF line endings")
    lines = raw.split("\r\n")
    if not lines or lines[0] != "BEGIN:VCALENDAR" or "END:VCALENDAR" not in lines:
        raise ValueError("missing VCALENDAR wrapper")
    events, cur, stack = [], None, []
    for ln in lines:
        if not ln:
            continue
        if ln.startswith("BEGIN:"):
            stack.append(ln[6:])
            if ln == "BEGIN:VEVENT":
                cur = {}
        elif ln.startswith("END:"):
            name = ln[4:]
            if not stack or stack.pop() != name:
                raise ValueError(f"unbalanced {ln}")
            if name == "VEVENT":
                for req in ("UID", "DTSTART", "DTEND", "SUMMARY"):
                    if req not in cur:
                        raise ValueError(f"event missing {req}")
                if cur["DTEND"] <= cur["DTSTART"]:
                    raise ValueError("event ends before it starts")
                events.append(cur)
                cur = None
        elif cur is not None and stack and stack[-1] == "VEVENT":
            k, _, val = ln.partition(":")
            cur[k.split(";")[0]] = val
        elif cur is not None and stack and stack[-1] == "VALARM":
            k, _, val = ln.partition(":")
            if k == "TRIGGER":
                cur["TRIGGER"] = val
    if stack:
        raise ValueError("unterminated component")
    return events
