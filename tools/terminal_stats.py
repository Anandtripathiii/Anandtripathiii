#!/usr/bin/env python3
"""
Refresh the live "Commits" and "Langs" rows of assets/terminal.svg.

Runs in GitHub Actions right after tools/profile.py.
Usage:  python3 tools/terminal_stats.py <github-username>
Env:    GITHUB_TOKEN  (provided automatically in Actions)

The two rows sit between marker comments inside the SVG:
    <!--COMMITS--> ... <!--/COMMITS-->
    <!--LANGS-->   ... <!--/LANGS-->
Only the text between the markers is rewritten. Nothing else is touched.
"""
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

SVG = Path(__file__).resolve().parent.parent / "assets" / "terminal.svg"

CHAR_W = 8.4      # width of one 14px monospace character
LEG_W = 6.6       # width of one 11px monospace character
COLORS = {
    "TypeScript": "#3178C6", "HTML": "#E34C26", "Python": "#3572A5",
    "JavaScript": "#F1E05A", "CSS": "#8B5CF6", "SQL": "#E38C00",
    "C++": "#F34B7D", "C": "#8E8E8E", "Shell": "#89E051",
    "Jupyter Notebook": "#DA5B0B",
}
OTHER = "#6E7681"


# ---------- GitHub ----------

def _open(req):
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def rest(url, token):
    return _open(urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "terminal-stats",
    }))


def gql(query, variables, token):
    data = _open(urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}",
                 "Content-Type": "application/json",
                 "User-Agent": "terminal-stats"},
    ))
    if "errors" in data:
        raise RuntimeError(data["errors"])
    return data["data"]["user"]


def fetch_langs(login, token):
    totals, page = {}, 1
    while True:
        repos = rest(f"https://api.github.com/users/{login}/repos"
                     f"?per_page=100&type=owner&page={page}", token)
        for r in repos:
            if r["fork"]:
                continue
            for lang, n in rest(r["languages_url"], token).items():
                totals[lang] = totals.get(lang, 0) + n
        if len(repos) < 100:
            return totals
        page += 1


COMMITS_Q = """query($login:String!,$from:DateTime!,$to:DateTime!){
  user(login:$login){ createdAt
    contributionsCollection(from:$from,to:$to){ totalCommitContributions } } }"""


def _commits(login, token, a, b):
    u = gql(COMMITS_Q, {"login": login, "from": a.isoformat(), "to": b.isoformat()}, token)
    return u["contributionsCollection"]["totalCommitContributions"], u["createdAt"]


def fetch_commits(login, token):
    now = datetime.now(timezone.utc)
    last_year, created = _commits(login, token, now - timedelta(days=364), now)
    start = datetime.fromisoformat(created.replace("Z", "+00:00"))
    total = 0
    while start < now:
        end = min(start + timedelta(days=364), now)
        total += _commits(login, token, start, end)[0]
        start = end
    return last_year, max(total, last_year)


# ---------- SVG fragments ----------

def render_commits(last_year, total):
    text = f"{last_year:,} last year · {total:,} all time"
    tl = len(text) * CHAR_W
    return (
        '<!--COMMITS-->\n'
        '<text x="340" y="338" fill="#F8FAFC">·</text>\n'
        f'<rect x="354" y="323" width="{tl + 16:.0f}" height="22" rx="6" fill="#E13838" '
        'fill-opacity=".16" stroke="#E13838" stroke-opacity=".8" filter="url(#glow)"/>\n'
        f'<text x="362" y="338" textLength="{tl:.0f}" lengthAdjust="spacing" fill="#F8FAFC">'
        f'<tspan fill="#FFC9C9" font-weight="700">{last_year:,}</tspan> last year · '
        f'<tspan fill="#FFC9C9" font-weight="700">{total:,}</tspan> all time</text>\n'
        '<!--/COMMITS-->'
    )


def render_langs(totals):
    items = sorted(totals.items(), key=lambda kv: -kv[1])
    grand = sum(v for _, v in items) or 1
    segs = items[:5]
    rest_sum = sum(v for _, v in items[5:])
    if rest_sum:
        segs.append(("Other", rest_sum))
    x0, width, y = 340, 600, 350
    out = ['<!--LANGS-->',
           f'<clipPath id="langClip"><rect x="{x0}" y="{y}" width="{width}" height="10" rx="5"/></clipPath>',
           '<g clip-path="url(#langClip)">']
    x = float(x0)
    for name, v in segs:
        w = width * v / grand
        out.append(f'<rect x="{x:.1f}" y="{y}" width="{w + 0.5:.1f}" height="10" '
                   f'fill="{COLORS.get(name, OTHER)}"/>')
        out.append(f'<rect x="{x:.1f}" y="{y}" width="1.5" height="10" fill="#050308"/>')
        x += w
    out.append('</g>')
    lx = float(x0)
    for name, v in segs:
        label = f"{name} {max(1, round(100 * v / grand))}%"
        out.append(f'<circle cx="{lx + 4:.1f}" cy="378" r="4" fill="{COLORS.get(name, OTHER)}"/>')
        out.append(f'<text x="{lx + 14:.1f}" y="382" font-size="11" fill="#C084FC">{label}</text>')
        lx += 14 + len(label) * LEG_W + 16
    out.append('<!--/LANGS-->')
    return "\n".join(out)


def patch(svg_text, tag, fragment):
    pattern = re.compile(rf"<!--{tag}-->.*?<!--/{tag}-->", re.S)
    if not pattern.search(svg_text):
        raise RuntimeError(f"marker <!--{tag}--> not found in {SVG}")
    return pattern.sub(lambda _m: fragment, svg_text)


def write(last_year, total, langs):
    svg = SVG.read_text(encoding="utf-8")
    svg = patch(svg, "COMMITS", render_commits(last_year, total))
    svg = patch(svg, "LANGS", render_langs(langs))
    SVG.write_text(svg, encoding="utf-8")


def main():
    login = sys.argv[1] if len(sys.argv) > 1 else "Anandtripathiii"
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        sys.exit("GITHUB_TOKEN is not set")
    last_year, total = fetch_commits(login, token)
    langs = fetch_langs(login, token)
    write(last_year, total, langs)
    print(f"commits: {last_year} last year, {total} all time; languages: {len(langs)}")


if __name__ == "__main__":
    main()
