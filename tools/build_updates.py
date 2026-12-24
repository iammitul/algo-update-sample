"""Builds the sample updates list from the public Google Search Status Dashboard.

Usage: python3 tools/build_updates.py tools/updates_seed.json <previous output dir> <output dir>

The dashboard's incidents.json only holds about the last 12 months, so every run merges it
with the previous output and with a small seed of older, well known updates. Nothing that was
seen once is lost when it drops out of the dashboard.
"""
import sys, os, json, re, time, calendar, urllib.request

SEED, PREV, OUT = sys.argv[1:4]
NOW = int(time.time())
SOURCE = os.environ.get("UPDATES_SOURCE", "https://status.search.google.com/incidents.json")
BASE = "https://status.search.google.com/"
UA = "Mozilla/5.0 (compatible; feed-fetcher/1.0)"


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def ts(s):
    """'2026-12-08T08:29:00+00:00' or '2026-12-08' -> epoch seconds (UTC)."""
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    if len(s) == 10:
        return calendar.timegm(time.strptime(s, "%Y-%m-%d"))
    base, off = s[:19], s[19:]
    t = calendar.timegm(time.strptime(base, "%Y-%m-%dT%H:%M:%S"))
    m = re.match(r"([+-])(\d\d):(\d\d)", off)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        t -= sign * (int(m.group(2)) * 3600 + int(m.group(3)) * 60)
    return t


def kind_of(name, service):
    n = name.lower()
    if service and service != "Ranking":
        return "issue"
    for k, words in (("core", ("core update",)), ("spam", ("spam",)), ("helpful", ("helpful content",)),
                     ("reviews", ("reviews update",)), ("discover", ("discover",)),
                     ("experience", ("page experience", "speed update", "mobile-friendly"))):
        if any(w in n for w in words):
            return k
    if "issue" in n or "outage" in n:
        return "issue"
    return "other"


MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"), 1)}
RELEASED = re.compile(r"^\s*(?:we(?:'ve| have)? )?(?:released|started rolling out|began rolling out)\b", re.I)
ON_DATE = re.compile(r"\bon (" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})", re.I)


def real_start(begin, end, notes):
    """(start, announced, scheduled) for one entry.

    Some entries open with an advance notice, days or weeks before anything rolls out, and the
    entry's own begin time is that notice. The start is then the date in the "Released ... on
    <date>" note, or that note's own time when it names no date. With a notice and no such note
    the entry is only scheduled.
    """
    if not any(re.match(r"\s*pre-?announced\b", n["text"], re.I) for n in notes):
        return begin, None, False
    for n in notes:
        if not RELEASED.match(n["text"]):
            continue
        m = ON_DATE.search(n["text"].split(". ")[0])
        if m:
            # 18:00 UTC falls on the named day in the source's own time zone and in UTC.
            start = calendar.timegm((int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)), 18, 0, 0))
        else:
            start = n["ts"] or begin
        if (not begin or start >= begin - 86400) and (not end or start <= end):
            return start, begin, False
    return begin, begin, end is None


def key(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def main():
    os.makedirs(OUT, exist_ok=True)
    prev = load(os.path.join(PREV, "updates.json"), {})
    items = {i["id"]: i for i in prev.get("items", []) + prev.get("upcoming", [])}
    health = None

    try:
        req = urllib.request.Request(SOURCE, headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            incidents = json.load(r)
        if not isinstance(incidents, list) or not incidents:
            raise ValueError("empty or not a list")
    except Exception as ex:
        incidents, health = [], f"{type(ex).__name__}: {ex}"[:160]

    live = set()
    for x in incidents:
        try:
            name = (x.get("external_desc") or "").strip()
            if not x.get("id") or not name:
                continue
            notes = sorted(({"ts": ts(u.get("when") or u.get("created")), "text": (u.get("text") or "").strip(),
                             "status": u.get("status")} for u in x.get("updates") or [] if u.get("text")),
                           key=lambda n: n["ts"] or 0)
            begin, end = ts(x.get("begin")), ts(x.get("end"))
            begin, announced, scheduled = real_start(begin, end, notes)
            it = {"id": x["id"], "name": name, "service": x.get("service_name") or "Ranking",
                  "kind": kind_of(name, x.get("service_name")), "begin": begin, "end": end,
                  "status": "done" if end else "scheduled" if scheduled else "ongoing",
                  "announced": announced, "severity": x.get("severity"),
                  "modified": ts(x.get("modified")), "notes": [n for n in notes if n["text"]][-12:],
                  "url": BASE + (x.get("uri") or f"incidents/{x['id']}"), "from": "status"}
            old = items.get(x["id"])
            it["seen"] = old.get("seen") if old else NOW
            items[x["id"]] = it
            live.add(x["id"])
        except Exception as ex:
            health = health or f"bad incident: {type(ex).__name__}: {ex}"[:160]

    # Older history: the seed fills in what the dashboard no longer lists.
    names = {(key(i["name"]), time.strftime("%Y-%m", time.gmtime(i["begin"] or 0))) for i in items.values()
             if not i["id"].startswith("seed:")}
    for s in load(SEED, []):
        b = ts(s["begin"])
        if (key(s["name"]), s["begin"][:7]) in names:
            items.pop(s["id"], None)
            continue
        e = ts(s.get("end"))
        items[s["id"]] = {"id": s["id"], "name": s["name"], "service": s.get("service", "Ranking"),
                          "kind": kind_of(s["name"], s.get("service")), "begin": b, "end": e,
                          "status": "done", "url": BASE + "products/rGHU1u87FJnkP6W2GwMi/history"
                          if s.get("from") == "status" else None, "from": s.get("from", "history"),
                          "seen": b}

    out = sorted(items.values(), key=lambda i: i["begin"] or 0, reverse=True)
    for i in out:
        for k in [k for k, v in i.items() if v in (None, "", [])]:
            del i[k]
    # Entries that have only been announced are kept apart: "items" is what has really started.
    upcoming = [i for i in out if i.get("status") == "scheduled"]
    out = [i for i in out if i.get("status") != "scheduled"]
    data = {"updated": NOW, "source": "Google Search Status Dashboard", "sourceUrl": BASE,
            "ok": health is None, "items": out, "upcoming": upcoming}
    if health:
        data["error"] = health
        if prev.get("sourceOkAt"):
            data["sourceOkAt"] = prev["sourceOkAt"]
    else:
        data["sourceOkAt"] = NOW
    with open(os.path.join(OUT, "updates.json"), "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    ongoing = [i["name"] for i in out if i.get("status") == "ongoing"]
    line = (f"Updates: {len(out)} on record, {len(live)} from the dashboard now, "
            f"ongoing: {', '.join(ongoing) or 'none'}, "
            f"scheduled: {', '.join(i['name'] for i in upcoming) or 'none'}. {'Source error: ' + health if health else 'Source ok.'}\n")
    with open(os.path.join(OUT, "updates_report.md"), "w") as f:
        f.write(line)
    print(line)


main()
