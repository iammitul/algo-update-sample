"""Builds anomalies.json: dates when Search Console itself reported data wrongly.

The checked list in anomalies_seed.json always ships. The script also reads the public
"Data anomalies in Search Console" help page and adds dated entries it does not know yet,
so a new reporting bug shows up without a code change. Reading the page is best effort:
if it fails or its layout changes, the checked list still ships.

Usage: build_anomalies.py <seed.json> <prev dir> <out dir>
"""
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request

PAGE = "https://support.google.com/webmasters/answer/6211453?hl=en"
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}
HEAD = re.compile(r"<h([23])[^>]*>(.*?)</h\1>", re.S | re.I)
DATE = re.compile(r"([A-Z][a-z]+)\s+(\d{1,2})(?:,\s*(\d{4}))?", re.I)


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def day(month, d, year):
    m = MONTHS.get(month.lower())
    if not m:
        return None
    try:
        return dt.date(int(year), m, int(d)).isoformat()
    except ValueError:
        return None


def guess(heading, body):
    blob = (heading + " " + body).lower()
    surface = "discover" if "discover" in blob and "search" not in heading.lower() else "web"
    metrics = []
    if "generative ai" in blob and surface == "web":
        metrics.append("ai_impressions")
    if "click" in blob:
        metrics.append("clicks")
    if "impression" in blob:
        metrics.append("impressions")
    kind = "logging" if "logging" in blob or "error" in blob else "change"
    return surface, metrics or ["impressions"], kind


def from_page():
    req = urllib.request.Request(PAGE, headers={"User-Agent": "Mozilla/5.0 (compatible; sample-data)"})
    raw = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    found, year = [], None
    heads = list(HEAD.finditer(raw))
    for i, h in enumerate(heads):
        title = text(h.group(2))
        if h.group(1) == "2" and re.fullmatch(r"\d{4}", title):
            year = title
            continue
        if h.group(1) != "3" or not year:
            continue
        dates = DATE.findall(title)
        if not dates:
            continue
        start = day(dates[0][0], dates[0][1], dates[0][2] or year)
        end = day(dates[1][0], dates[1][1], dates[1][2] or year) if len(dates) > 1 else None
        if "onward" in title.lower():
            end = None
        elif end is None:
            end = start
        if not start:
            continue
        stop = heads[i + 1].start() if i + 1 < len(heads) else len(raw)
        body = text(raw[h.end():stop])[:400]
        surface, metrics, kind = guess(title, body)
        found.append({"start": start, "end": end, "surface": surface, "metrics": metrics, "kind": kind,
                      "text": body.split(". ")[0].rstrip(".") + ".", "from": "page"})
    return found


def main():
    seed_path, prev_dir, out_dir = sys.argv[1:4]
    items = json.load(open(seed_path))
    known = {(a["start"], a["surface"]) for a in items}
    ok = True
    try:
        for a in from_page():
            if (a["start"], a["surface"]) not in known:
                items.append(a)
                known.add((a["start"], a["surface"]))
    except Exception as e:
        ok = False
        print("anomalies page not read:", type(e).__name__, e)
        prev = os.path.join(prev_dir, "anomalies.json")
        if os.path.exists(prev):
            for a in json.load(open(prev)).get("items", []):
                if (a["start"], a["surface"]) not in known:
                    items.append(a)
                    known.add((a["start"], a["surface"]))
    items.sort(key=lambda a: a["start"], reverse=True)
    os.makedirs(out_dir, exist_ok=True)
    json.dump({"updated": int(dt.datetime.now(dt.timezone.utc).timestamp()), "pageOk": ok, "items": items},
              open(os.path.join(out_dir, "anomalies.json"), "w"), indent=0)
    print("anomalies:", len(items), "page ok" if ok else "page failed")


if __name__ == "__main__":
    main()
