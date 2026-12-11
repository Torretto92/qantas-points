#!/usr/bin/env python3
"""Daily Qantas Points deal finder.

Reads public deal feeds, keeps the ones about Woolworths / Everyday Rewards,
the Qantas app and Qantas Points, rates them, saves deals.json for the website
and sends a push alert through ntfy.

Standard library only, so GitHub Actions needs no installs.
Usage: python scripts/fetch_deals.py [--preview] [--no-send] [--feeds-dir DIR]
  --preview  Tuesday-night Woolworths gift card preview instead of the daily alert
"""
import json, os, re, sys, html, datetime, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEALS_FILE = ROOT / "deals.json"
KEEP_DAYS = 14          # how long a deal stays on the site after it was first seen
TZ = datetime.timezone(datetime.timedelta(hours=10))  # Brisbane (no daylight saving)

FEEDS = [
    ("Free Points", "https://www.freepoints.com.au/feed/"),
    ("Point Hacks", "https://www.pointhacks.com.au/feed/"),
    ("OzBargain", "https://www.ozbargain.com.au/tag/everyday-rewards/feed"),
    ("OzBargain", "https://www.ozbargain.com.au/tag/qantas-points/feed"),
    ("OzBargain", "https://www.ozbargain.com.au/tag/gift-card/feed"),
    ("OzBargain", "https://www.ozbargain.com.au/deals/feed"),
]

WOOLIES = re.compile(r"woolworths|woolies|big ?w\b|\bbws\b|ampol|everyday rewards|\bedr\b|everyday extra", re.I)
QAPP = re.compile(r"qantas (marketplace|shopping|wine|hotels|app)|marketplace", re.I)
QANTAS = re.compile(r"qantas|frequent flyer|status credits?|classic reward", re.I)
POINTS = re.compile(r"points?|\d+ ?[x×]\b", re.I)
CARD = re.compile(r"credit card|\bcard\b.*bonus|amex|american express|westpac|anz|nab|commbank|citi", re.I)
VISA_GC = re.compile(r"(visa|mastercard|prepaid).{0,20}gift card|gift card.{0,20}(visa|mastercard)", re.I)
SKIP = re.compile(r"flybuys|velocity|krisflyer|asia miles|accor|marriott|hilton", re.I)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (qantas-points deal feed)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read()


def parse(xml_bytes, source):
    out = []
    root = ET.fromstring(xml_bytes)
    for it in root.iter("item"):
        t = html.unescape((it.findtext("title") or "").strip())
        u = (it.findtext("link") or "").strip()
        if t and u.startswith("http"):
            out.append({"t": t, "u": u, "src": source})
    return out


def relevant(t):
    if SKIP.search(t) and not (WOOLIES.search(t) or QANTAS.search(t)):
        return False
    if QANTAS.search(t):
        return True
    return bool(WOOLIES.search(t) and (POINTS.search(t) or re.search(r"gift card|boost|bonus", t, re.I)))


def category(t):
    if WOOLIES.search(t):
        return "Woolworths & BIG W"
    if QAPP.search(t):
        return "Qantas app"
    if CARD.search(t) and re.search(r"\d{2,3},?000", t):
        return "Cards"
    return "Other"


def rate(t):
    """Return (rating, short rate text). Qantas pts per $1 where it can be worked out."""
    low = t.lower()
    # Card sign-up bonuses: 120k+ Great, 100k Good
    m = re.search(r"(\d{2,3})(?:,?000|k)\s*(bonus\s*)?(qantas\s*)?(frequent flyer\s*)?(points|pts|qff)", low)
    if m and CARD.search(t):
        k = int(m.group(1))
        return ("Great" if k >= 120 else "Good" if k >= 100 else "Normal", f"{k}k pts")
    # Explicit Qantas points per $1
    m = re.search(r"(\d+(?:\.\d+)?)\s*x?\s*(qantas\s*)?(points?|pts)\s*(per|/|a)\s*(\$1|dollar)", low)
    if m and "everyday" not in low:
        p = float(m.group(1))
        return ("Great" if p >= 10 else "Good" if p >= 5 else "Normal", f"{p:g} pts/$")
    # Everyday Rewards multipliers: 20x = 10 Qantas pts/$, 10x = 5
    m = re.search(r"(\d+)\s*[x×]\s*(everyday rewards|edr)", low) or \
        (WOOLIES.search(t) and re.search(r"\b(\d+)\s*[x×]\b", low))
    mq = None if m else re.search(r"(\d+)\s*[x×]\s*(qantas\s*)?points", low)
    if mq and QANTAS.search(t):   # Qantas multipliers are already Qantas pts per $1
        q = max(int(x) for x in re.findall(r"(\d+)\s*[x×]", low))
        return ("Great" if q >= 10 else "Good" if q >= 5 else "Normal", f"up to {q} pts/$" if len(re.findall(r"\d+\s*[x×]", low)) > 1 else f"{q} pts/$")
    if m:
        q = int(m.group(1)) / 2
        if VISA_GC.search(t):
            return ("Normal", f"{q:g} pts/$ (fees)")
        return ("Great" if q >= 10 else "Good" if q >= 5 else "Normal", f"{q:g} pts/$")
    if VISA_GC.search(t):
        return ("Normal", "")
    return ("Normal", "")


def load_existing():
    try:
        return json.loads(DEALS_FILE.read_text())
    except Exception:
        return {"items": []}


ORDER = {"Great": 0, "Good": 1, "Normal": 2}
GIFT = re.compile(r"gift ?cards?", re.I)


def worth_alerting(d):
    """Good/Great deals, plus any Woolworths/BIG W gift card offer. Skips freebies and small product bonuses."""
    if re.search(r"everyday extra|\bfree\b", d["t"], re.I) and d["g"] == "Normal":
        return False
    if d["g"] in ("Great", "Good"):
        return True
    # unrated Woolworths gift card posts (e.g. the weekly round-up), but not "% off" discounts or low multipliers
    return d["cat"] == "Woolworths & BIG W" and bool(GIFT.search(d["t"])) and not d["rate"] and "% off" not in d["t"].lower()


def line(d):
    return f"- [{d['g']}] {d['t']}" + (f" - {d['rate']}" if d["rate"] else "")


def send(title, lines):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    site = os.environ.get("SITE_URL", "").strip()
    if site:
        lines = lines + ["", "All deals: " + site]
    body = "\n".join(lines)[:3900]
    if not topic:
        print("NTFY_TOPIC not set. Would send:\n" + title + "\n" + body)
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{urllib.parse.quote(topic)}", data=body.encode("utf-8"), method="POST",
        headers={"Title": title, "Tags": "airplane", **({"Click": site} if site else {})})
    with urllib.request.urlopen(req, timeout=25) as r:
        print("ntfy:", r.status)


def daily_alert(new, items, today_label, today):
    good_new = sorted([d for d in new if worth_alerting(d)], key=lambda d: ORDER[d["g"]])
    if good_new:
        best = good_new[0]
        lines = [f"Best today: {best['t']}" + (f" ({best['rate']}, {best['g']})" if best["rate"] else f" ({best['g']})"), best["u"]]
        for cat in ["Woolworths & BIG W", "Qantas app", "Cards", "Other"]:
            grp = [d for d in good_new[1:] if d["cat"] == cat][:6]
            if grp:
                lines += ["", cat + ":"] + [line(d) for d in grp]
        skipped = len(new) - len(good_new)
        if skipped:
            lines += ["", f"+{skipped} smaller deals on the website"]
        send(f"Qantas points deals - {today_label}", lines)
    else:
        week_ago = (today - datetime.timedelta(days=7)).isoformat()
        still = sorted([d for d in items if worth_alerting(d) and d["first_seen"] >= week_ago], key=lambda d: ORDER[d["g"]])[:6]
        lines = ["No new big deals today" + (" - still running:" if still else ".")] + [line(d) for d in still]
        send(f"Qantas points - no new big deals ({today_label})", lines)


def preview_alert(items, now):
    """Tuesday evening: Woolworths / BIG W gift card offers, flagging any dated for tomorrow."""
    tom = now.date() + datetime.timedelta(days=1)
    keys = [f"{tom.day}-{tom.strftime('%b').lower()}", f"{tom.day} {tom.strftime('%b').lower()}",
            f"{tom.day}-{tom.strftime('%B').lower()}", f"{tom.day} {tom.strftime('%B').lower()}"]
    week_ago = (now.date() - datetime.timedelta(days=7)).isoformat()
    gc = [d for d in items if d["cat"] == "Woolworths & BIG W" and GIFT.search(d["t"]) and d["first_seen"] >= week_ago]
    tomorrow = [d for d in gc if any(k in (d["u"] + " " + d["t"]).lower() for k in keys)]
    other = [d for d in gc if d not in tomorrow]
    lines = []
    if tomorrow:
        lines += ["Starting tomorrow:"] + [line(d) + "\n  " + d["u"] for d in sorted(tomorrow, key=lambda d: ORDER[d["g"]])]
    if other:
        lines += ([""] if lines else []) + ["Gift card offers posted this week (may be this week's or tomorrow's):"]
        lines += [line(d) for d in sorted(other, key=lambda d: ORDER[d["g"]])[:6]]
    if not lines:
        lines = ["No Woolworths or BIG W gift card offer has been posted yet. Check again tomorrow morning."]
    lines += ["", "Tip: Boost your Everyday Rewards offers before you shop."]
    send(f"Woolworths gift cards preview - {tom.strftime('%a %-d %b')}", lines)


def main():
    send_alert = "--no-send" not in sys.argv
    feeds_dir = None
    if "--feeds-dir" in sys.argv:
        feeds_dir = Path(sys.argv[sys.argv.index("--feeds-dir") + 1])
    now = datetime.datetime.now(TZ)
    today = now.date().isoformat()

    found = []
    if feeds_dir:  # offline testing
        for f in sorted(feeds_dir.glob("*.xml")):
            found += parse(f.read_bytes(), f.stem)
    else:
        for name, url in FEEDS:
            try:
                found += parse(fetch(url), name)
            except Exception as e:
                print(f"Feed failed: {url}: {e}")

    old = {d["u"]: d for d in load_existing().get("items", [])}
    seen_titles = {d["t"].lower() for d in old.values()}
    new = []
    for d in found:
        if d["u"] in old or d["t"].lower() in seen_titles or not relevant(d["t"]):
            continue
        g, r = rate(d["t"])
        d.update(cat=category(d["t"]), g=g, rate=r, first_seen=today)
        new.append(d)
        old[d["u"]] = d
        seen_titles.add(d["t"].lower())

    cutoff = (now.date() - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    items = [d for d in old.values() if d["first_seen"] >= cutoff]
    items.sort(key=lambda d: (d["first_seen"], {"Great": 2, "Good": 1, "Normal": 0}[d["g"]]), reverse=True)
    if "--preview" not in sys.argv:  # the Tuesday preview doesn't save, so Wednesday's alert still treats these as new
        DEALS_FILE.write_text(json.dumps({"updated": now.isoformat(timespec="minutes"), "items": items}, indent=1, ensure_ascii=False))
    print(f"{len(found)} feed items, {len(new)} new relevant deals, {len(items)} on the site")

    if not send_alert:
        os.environ.pop("NTFY_TOPIC", None)  # print the alert instead of sending it
    if "--preview" in sys.argv:
        preview_alert(items, now)
    else:
        daily_alert(new, items, now.strftime("%a %-d %b"), now.date())


if __name__ == "__main__":
    main()
