#!/bin/bash
# Daily refresh (server cron): rebuild the site with fresh reviews and push it.
set -e
cd "$(dirname "$0")"
/home/ubuntu/.local/bin/apify api users/me >/dev/null 2>&1   # refreshes the hourly CLI token
export APIFY_TOKEN=$(python3 -c "import json;d=json.load(open('/home/ubuntu/.apify/auth.json'));print(d['profiles'][d['activeProfile']]['token'])")
python3 build.py
# Publish docs/ as a single-commit gh-pages branch (no history, so daily rebuilds do not bloat the repo).
rm -rf docs/.git
git -C docs init -q -b gh-pages
git -C docs add -A
git -C docs -c user.name="Mohamed Eladly" -c user.email="EladlyDev@users.noreply.github.com" commit -qm "Site build $(date -u +%F)"
git -C docs push -q -f https://github.com/EladlyDev/shopify-app-radar.git gh-pages
rm -rf docs/.git
/usr/bin/gh api -X POST repos/EladlyDev/shopify-app-radar/pages/builds >/dev/null 2>&1 || true   # make sure Pages rebuilds
# Tell IndexNow search engines (Bing, Yandex, ...) that the pages changed.
python3 - <<'PY' || true
import json, urllib.request, re
key = re.search(r"INDEXNOW_KEY = '(\w+)'", open('build.py').read()).group(1)
body = {'host': 'eladlydev.github.io', 'key': key, 'keyLocation': f'https://eladlydev.github.io/shopify-app-radar/{key}.txt', 'urlList': json.load(open('docs/urls.json'))}
req = urllib.request.Request('https://api.indexnow.org/indexnow', data=json.dumps(body).encode(), headers={'Content-Type': 'application/json; charset=utf-8'})
print('indexnow', urllib.request.urlopen(req, timeout=30).status)
PY
