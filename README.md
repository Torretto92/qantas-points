# Qantas Points toolkit

A free, phone-friendly toolkit for earning Qantas Points in Australia: a daily deal feed (Woolworths and BIG W first, then the Qantas app), an earn plan, redemption calculators, and trackers for card bonuses, points expiry and Status Credits.

**Website:** https://torretto92.github.io/qantas-points/

## Get the daily alert on your phone
1. Install the free **ntfy** app ([iPhone](https://apps.apple.com/app/ntfy/id1625396347) · [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)).
2. Tap **+** and subscribe to `qtk-qantas-deals`.
3. The best new deals arrive at about 6:45am Brisbane time (smaller ones stay on the website), plus a Woolworths gift card preview on Tuesday evenings before the Wednesday offers start.

## How it works
- `.github/workflows/daily-deals.yml` runs every morning on GitHub Actions.
- `scripts/fetch_deals.py` reads public deal feeds (Free Points, Point Hacks, OzBargain), keeps the Qantas Points / Everyday Rewards deals, rates them from the headline, saves `deals.json` for the website and sends the ntfy alert.
- Ratings: about 10+ Qantas points per $1 or a 120k+ card bonus = Great; about 5 per $1 or 100k = Good. 2 Everyday Rewards points = 1 Qantas Point, so 20× = 10 pts/$.
- Your tracker data stays in your own browser and is never uploaded.

Run it by hand from the **Actions** tab → Daily deals → Run workflow.

Unofficial and fan-made; not affiliated with Qantas, Woolworths or any partner. Not financial advice.
