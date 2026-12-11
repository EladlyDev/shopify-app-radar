#!/usr/bin/env python3
"""Builds the static "Shopify App Radar" site: ratings, recent reviews, recent complaints and developer reply rates of
popular Shopify apps, read from the public Shopify App Store with the Shopify App Store Reviews Scraper Actor on Apify.

Usage: APIFY_TOKEN=... python3 build.py   -> writes docs/ (published to GitHub Pages)
       python3 build.py --cached          -> rebuild the pages from the last downloaded data (no Actor run)
"""
from __future__ import annotations

import html
import json
import os
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

BASE = 'https://eladlydev.github.io/shopify-app-radar'
ACTOR = 'https://apify.com/eladlydev/shopify-app-reviews-monitor'
INDEXNOW_KEY = '994db8e5b4f4b891bccb4fce9d0ec7c8'  # public by design: IndexNow verifies it from the site
HERE = Path(__file__).parent
APPS = json.loads((HERE / 'apps.json').read_text())
CATS = json.loads((HERE / 'categories.json').read_text())
PER_APP = 40
CHUNK = 30  # apps per Actor run: keeps each run far below the account's per-run charge cap
OUT = HERE / 'docs'
CACHE = HERE / 'data.json'
CSS = """
:root{--bg:#f6f8f7;--card:#fff;--ink:#14211c;--mut:#5c6b65;--line:#dfe6e2;--acc:#007a5a;--tag:#e3f3ec;--bar:#2f9e7a;--low:#b3412c}
@media(prefers-color-scheme:dark){:root{--bg:#0e1412;--card:#161e1b;--ink:#e6efeb;--mut:#96a59f;--line:#25302c;--acc:#5fd3a8;--tag:#14302a;--bar:#3fae88;--low:#f08a75}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:28px 18px 60px}a{color:var(--acc)}h1{font-size:1.9rem;line-height:1.2;margin:.2em 0 .3em}
h2{font-size:1.1rem;margin:2em 0 .6em;color:var(--mut);font-weight:600;border-bottom:1px solid var(--line);padding-bottom:.3em}
.lead{color:var(--mut);margin:0 0 1em}.nav{font-size:.9rem;margin-bottom:1.2em}.nav a{text-decoration:none}
.rv{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:13px 15px;margin:10px 0}
.rv p{margin:.3em 0;white-space:pre-line}.rv .reply{border-left:3px solid var(--line);padding-left:10px;color:var(--mut);font-size:.93rem}
.m{color:var(--mut);font-size:.88rem;margin-top:6px}.st{font-weight:600}.st.low{color:var(--low)}
.facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:1em 0}
.facts div{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 14px}.facts b{display:block;font-size:1.35rem}.facts span{color:var(--mut);font-size:.85rem}
.bars{display:grid;grid-template-columns:auto 1fr auto;gap:4px 10px;align-items:center;font-size:.9rem;max-width:520px}
.bars i{display:block;height:10px;border-radius:4px;background:var(--bar);min-width:2px}.bars .n{color:var(--mut);text-align:right}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:.94rem}
th,td{padding:8px 10px;text-align:right;border-bottom:1px solid var(--line)}th:first-child,td:first-child{text-align:left}th{color:var(--mut);font-weight:600;font-size:.82rem}
td a{text-decoration:none;font-weight:600}tr:last-child td{border-bottom:0}.tw{overflow-x:auto}
.cta{background:var(--tag);border-radius:12px;padding:14px 16px;margin:2em 0 1em}.cta p{margin:.2em 0}
footer{color:var(--mut);font-size:.85rem;margin-top:2.5em;border-top:1px solid var(--line);padding-top:1em}
"""


def fetch() -> dict:
    hdr = {'Content-Type': 'application/json', 'Authorization': f"Bearer {os.environ['APIFY_TOKEN']}"}
    api = 'https://api.apify.com/v2'

    def call(url: str, data: bytes | None = None) -> dict | list:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdr), timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as err:
            if err.code != 401 or data is not None:
                raise
            # The Apify CLI login is an hourly token: let the CLI renew it, then retry this read once.
            import subprocess
            subprocess.run(['/home/ubuntu/.local/bin/apify', 'api', 'users/me'], capture_output=True)
            auth = json.loads(Path('/home/ubuntu/.apify/auth.json').read_text())
            hdr['Authorization'] = f"Bearer {auth['profiles'][auth['activeProfile']]['token']}"
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=120) as r:
                return json.load(r)

    reviews, apps = [], []
    for n, i in enumerate(range(0, len(APPS), CHUNK)):
        body = {'apps': APPS[i:i + CHUNK], 'monitorMode': 'all', 'maxReviewsPerApp': PER_APP, 'monitorName': f'shopify-app-radar-site-{n}', 'maxConcurrency': 4}
        run = call(f'{api}/acts/eladlydev~shopify-app-reviews-monitor/runs?waitForFinish=60', json.dumps(body).encode())['data']
        for _ in range(60):
            if run['status'] not in ('READY', 'RUNNING'):
                break
            run = call(f"{api}/actor-runs/{run['id']}?waitForFinish=60")['data']
        if run['status'] != 'SUCCEEDED':
            print(f"WARNING chunk {n}: run {run['id']} ended {run['status']}")
            continue
        if 'spending limit' in (run.get('statusMessage') or ''):
            print(f"WARNING chunk {n}: {run.get('statusMessage')}")
        reviews += call(f"{api}/datasets/{run['defaultDatasetId']}/items?clean=1&limit=20000")
        apps += call(f"{api}/key-value-stores/{run['defaultKeyValueStoreId']}/records/RUN_STATS").get('apps') or []
    return {'reviews': reviews, 'apps': apps}


def e(s) -> str:
    return html.escape(str(s or ''), quote=True)


def clip(text: str, n: int) -> str:
    text = (text or '').strip()
    return text if len(text) <= n else text[:n].rsplit(' ', 1)[0] + ' …'


def page(path: str, title: str, desc: str, body: str) -> None:
    url = f'{BASE}/{path}'
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{url}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:type" content="website"><meta property="og:url" content="{url}">
<style>{CSS}</style></head><body><main>{body}
<footer>Independent listing for research, not affiliated with Shopify or the app developers shown. Ratings and review excerpts are quoted from the public <a href="https://apps.shopify.com/" rel="nofollow">Shopify App Store</a> and belong to their authors; each review links to its original page. Figures marked "recent" cover only the latest reviews read, not an app's whole history.
Updated daily with <a href="{ACTOR}">Shopify App Store Reviews Scraper</a> on Apify, by <a href="https://apify.com/eladlydev">EladlyDev</a>. See also: <a href="https://eladlydev.github.io/b2b-ads-radar/">B2B Ads Radar</a>, <a href="https://eladlydev.github.io/ai-jobs-radar/">AI Jobs Radar</a> and <a href="https://eladlydev.github.io/events-radar/">AI &amp; Tech Events Radar</a>.</footer></main></body></html>"""
    f = OUT / path / 'index.html'
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(doc, encoding='utf-8')


def cta(app: str | None = None) -> str:
    who = f'{app}, your own app' if app else 'your own app'
    return f"""<div class="cta"><p><strong>Want every review, not a sample, or an alert the moment a new 1-star review lands?</strong></p>
<p>This site is built with <a href="{ACTOR}">Shopify App Store Reviews Scraper</a>. Run it for {e(who)} or any competitor and get every review with rating, text, store country, time using the app and the developer's reply as JSON, CSV or Excel. Schedule it and send only new reviews to Slack, email or Google Sheets. No login needed.</p></div>"""


def review_html(r: dict, app: str | None = None) -> str:
    rating = int(r.get('rating') or 0)
    meta = ' · '.join(e(x) for x in (app, r.get('date'), r.get('storeCountry'), f"used the app: {r['timeUsingApp']}" if r.get('timeUsingApp') else '') if x)
    reply = f"<p class=\"reply\"><strong>Developer reply:</strong> {e(clip(r['developerReply'], 300))}</p>" if r.get('developerReply') else ''
    return f"""<div class="rv"><div class="st{' low' if rating <= 2 else ''}">{'★' * rating}{'☆' * (5 - rating)} <span class="m">{meta}</span></div>
<p>{e(clip(r.get('text'), 450))}</p>{reply}<div class="m"><a href="{e(r.get('reviewUrl'))}" rel="nofollow noopener">Read the full review on the Shopify App Store</a></div></div>"""


def pct(a: int, b: int) -> str:
    return f'{round(100 * a / b)}%' if b else 'n/a'


def main() -> None:
    if '--cached' in sys.argv:
        data = json.loads(CACHE.read_text())
    else:
        data = fetch()
        CACHE.write_text(json.dumps(data))
    today = datetime.now(timezone.utc)
    stamp = today.strftime('%B %-d, %Y')
    by: dict[str, list[dict]] = defaultdict(list)
    for r in data['reviews']:
        if r.get('appHandle') and r.get('rating') and r.get('reviewUrl'):
            by[r['appHandle']].append(r)
    OUT.mkdir(exist_ok=True)
    (OUT / '.nojekyll').write_text('')
    urls, rows, skipped = [f'{BASE}/'], [], []
    for a in data['apps']:
        h, revs = a.get('appHandle'), by.get(a.get('appHandle')) or []
        name = (a.get('appName') or '').strip()
        if a.get('error') or not name or not a.get('appRating') or len(revs) < 10:
            skipped.append(h)
            continue
        short = name.split(':')[0].split(' ‑ ')[0].split(' - ')[0].strip() or name
        total, br = int(a.get('appReviewCount') or 0), {k: int(v) for k, v in (a.get('appRatingBreakdown') or {}).items()}
        btotal = sum(br.values())
        low = [r for r in revs if int(r['rating']) <= 2]
        texts = [r for r in revs if (r.get('text') or '').strip()]
        low_texts = [r for r in low if (r.get('text') or '').strip()]
        recent_avg = sum(int(r['rating']) for r in revs) / len(revs)
        replied_low = sum(1 for r in low if r.get('developerReply'))
        replied = sum(1 for r in revs if r.get('developerReply'))
        bars = ''.join(f'<span>{k} star</span><i style="width:{max(1, round(100 * br.get(k, 0) / btotal))}%"></i><span class="n">{br.get(k, 0):,} ({pct(br.get(k, 0), btotal)})</span>' for k in '54321') if btotal else ''
        facts = f"""<div class="facts"><div><b>{a['appRating']}</b><span>overall rating</span></div><div><b>{total:,}</b><span>reviews in total</span></div>
<div><b>{recent_avg:.1f}</b><span>average of the latest {len(revs)} reviews</span></div><div><b>{len(low)}</b><span>of the latest {len(revs)} are 1 or 2 stars</span></div>
<div><b>{pct(replied_low, len(low))}</b><span>of those low reviews got a developer reply</span></div></div>"""
        trend = 'in line with' if abs(recent_avg - float(a['appRating'])) < 0.15 else ('below' if recent_avg < float(a['appRating']) else 'above')
        dev = f" by {e(a['appDeveloper'])}" if a.get('appDeveloper') else ''
        body = f"""<div class="nav"><a href="../">← All apps</a></div><h1>{e(short)} Shopify App Reviews: Rating, Recent Complaints and Developer Replies</h1>
<p class="lead">{e(name)}{dev} has a {a['appRating']} rating from {total:,} reviews on the Shopify App Store. Its latest {len(revs)} reviews average {recent_avg:.1f} stars, {trend} its overall rating. Updated {stamp}.</p>
{facts}{f'<h2>Star breakdown</h2><div class="bars">{bars}</div>' if bars else ''}
{f'<h2>Recent 1 and 2 star reviews of {e(short)}</h2>' + ''.join(review_html(r) for r in low_texts[:10]) if low_texts else ''}
<h2>Latest reviews of {e(short)}</h2>{''.join(review_html(r) for r in texts[:15])}
<p class="m">Source: <a href="{e(a.get('appUrl'))}" rel="nofollow noopener">{e(name)} on the Shopify App Store</a>.</p>{cta(short)}"""
        page(f'{h}/', f'{short} Shopify App Reviews: {a["appRating"]} Stars, Recent Complaints and Replies',
             f'{short} on the Shopify App Store: {a["appRating"]} stars from {total:,} reviews, star breakdown, the latest reviews, recent 1 and 2 star complaints and how often the developer replies. Updated daily.', body)
        rows.append({'h': h, 'short': short, 'rating': float(a['appRating']), 'total': total, 'recent': recent_avg, 'n': len(revs), 'low': len(low), 'replied': replied,
                     'lowshare': br.get('1', 0) + br.get('2', 0), 'btotal': btotal})
        urls.append(f'{BASE}/{h}/')
    rows.sort(key=lambda x: -x['total'])

    def table_of(xs: list[dict], up: str = '') -> str:
        return '<div class="tw"><table><tr><th>App</th><th>Rating</th><th>Reviews</th><th>Latest reviews avg.</th><th>1–2 star share</th><th>Recent reviews answered</th></tr>' + ''.join(
            f"<tr><td><a href=\"{up}{x['h']}/\">{e(x['short'])}</a></td><td>{x['rating']}</td><td>{x['total']:,}</td><td>{x['recent']:.1f}</td><td>{pct(x['lowshare'], x['btotal'])}</td><td>{pct(x['replied'], x['n'])}</td></tr>" for x in xs) + '</table></div>'

    cat_cards = []
    for cs, (label, handles) in CATS.items():
        xs = [x for x in rows if x['h'] in handles]
        if len(xs) < 3:
            continue
        best = max(xs, key=lambda x: (x['rating'], x['total']))
        most = xs[0]
        lows = sorted((r for x in xs for r in by[x['h']] if int(r['rating']) <= 2 and (r.get('text') or '').strip()), key=lambda r: r.get('date') or '', reverse=True)[:8]
        names = ', '.join(x['short'] for x in xs[:3])
        lead2 = (f"{most['short']} has both the most reviews ({most['total']:,}) and the highest rating ({most['rating']})." if most is best else
                 f"{most['short']} has the most reviews ({most['total']:,}); {best['short']} has the highest rating ({best['rating']}).")
        lead2 = e(lead2)
        cbody = f"""<div class="nav"><a href="../../">← All apps</a></div><h1>{e(label[0].upper() + label[1:])} for Shopify Compared: Ratings and Recent Complaints</h1>
<p class="lead">{len(xs)} {e(label.lower())} compared by Shopify App Store rating, number of reviews, the average of their latest reviews, share of 1 and 2 star reviews and how often the developer replies. {lead2} Updated {stamp}.</p>
{table_of(xs, '../../')}{'<h2>Newest 1 and 2 star reviews in this category</h2>' + ''.join(review_html(r, r.get('appName')) for r in lows) if lows else ''}{cta()}"""
        page(f'compare/{cs}/', f'{label[0].upper() + label[1:]} for Shopify Compared: {names} and More', f'Compare {len(xs)} {label.lower()} for Shopify, including {names}: rating, review count, latest review trend, share of 1 and 2 star reviews and developer reply rate. Updated daily.', cbody)
        cat_cards.append(f'<li><a href="compare/{cs}/">{e(label[0].upper() + label[1:])}</a> ({len(xs)} apps)</li>')
        urls.append(f'{BASE}/compare/{cs}/')
    table = '<div class="tw"><table><tr><th>App</th><th>Rating</th><th>Reviews</th><th>Latest reviews avg.</th><th>1–2 star share</th><th>Recent reviews answered</th></tr>' + ''.join(
        f"<tr><td><a href=\"{x['h']}/\">{e(x['short'])}</a></td><td>{x['rating']}</td><td>{x['total']:,}</td><td>{x['recent']:.1f}</td><td>{pct(x['lowshare'], x['btotal'])}</td><td>{pct(x['replied'], x['n'])}</td></tr>" for x in rows) + '</table></div>'
    all_low = sorted((r for h in (x['h'] for x in rows) for r in by[h] if int(r['rating']) <= 2 and (r.get('text') or '').strip()), key=lambda r: r.get('date') or '', reverse=True)[:12]
    total_reviews = sum(x['total'] for x in rows)
    body = f"""<h1>Shopify App Radar</h1><p class="lead">Ratings, latest reviews, recent complaints and developer reply rates for {len(rows)} popular Shopify apps, covering {total_reviews:,} reviews on the Shopify App Store. "Latest reviews avg." shows where an app's rating is heading; "answered" shows how often the developer replies. Free, refreshed every day. Updated {stamp}.</p>
<h2>Compare by category</h2><ul>{''.join(cat_cards)}</ul><h2>All apps</h2>{table}<h2>Newest 1 and 2 star reviews across all apps</h2>{''.join(review_html(r, r.get('appName')) for r in all_low)}{cta()}"""
    page('', f'Shopify App Radar: Ratings, Recent Complaints and Reply Rates of {len(rows)} Shopify Apps',
         f'Compare {len(rows)} popular Shopify apps by rating, review count, latest review trend, share of 1 and 2 star reviews and developer reply rate. Updated daily.', body)
    (OUT / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' +
                                     ''.join(f'<url><loc>{u}</loc><lastmod>{today:%Y-%m-%d}</lastmod><changefreq>daily</changefreq></url>' for u in urls) + '</urlset>')
    (OUT / f'{INDEXNOW_KEY}.txt').write_text(INDEXNOW_KEY)
    (OUT / 'urls.json').write_text(json.dumps(urls))
    (OUT / 'robots.txt').write_text(f'User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n')
    print(f'{len(data["reviews"])} reviews read, {len(rows)} app pages; skipped: {skipped}')


if __name__ == '__main__':
    main()
