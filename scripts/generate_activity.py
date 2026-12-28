#!/usr/bin/env python3
"""Generate an SVG from public, indexed GitHub activity only.

Reads the unauthenticated GitHub REST Search API; no personal token, secrets,
private repository lookups, commit messages or repository names are collected
into the output. Public search counts can differ from the profile calendar.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "assets" / "github-activity.svg"
USERNAME = "Herenildo"
API = "https://api.github.com"


def search_count(endpoint, query):
    # Intentionally do not send Authorization or reuse any workflow token.
    url = API + "/search/" + endpoint + "?" + urllib.parse.urlencode(
        {"q": query, "per_page": 1}
    )
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Herenildo-public-profile-dashboard",
        },
    )
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                data = json.load(response)
            total = data.get("total_count")
            if (
                data.get("incomplete_results") is False
                and isinstance(total, int)
                and total >= 0
            ):
                return total
            if attempt == 1:
                raise RuntimeError("GitHub returned an incomplete search result")
        except urllib.error.HTTPError as exc:
            # Do not hammer a rate-limited API or manufacture fallback numbers.
            if exc.code not in (502, 503, 504) or attempt == 1:
                raise RuntimeError(f"Public GitHub API returned HTTP {exc.code}") from None
        time.sleep(3)
    raise RuntimeError("Public search unavailable")


def collect(username, today):
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", username):
        raise ValueError("Invalid GitHub username")
    totals = {
        "Indexed commits": search_count("commits", f"author:{username}"),
        "PRs authored": search_count("issues", f"is:pr is:public author:{username}"),
        "PRs merged": search_count("issues", f"is:pr is:public is:merged author:{username}"),
        "PRs reviewed": search_count("issues", f"is:pr is:public reviewed-by:{username}"),
    }
    years = {}
    for year in range(today.year - 4, today.year + 1):
        end = today if year == today.year else dt.date(year, 12, 31)
        years[year] = search_count(
            "commits",
            f"author:{username} author-date:{year}-01-01..{end.isoformat()}",
        )
    return totals, years


def render(totals, years, today):
    # Static color palette remains readable in light and dark GitHub themes.
    palette = ["#5eead4", "#93c5fd", "#c4b5fd", "#fbbf24"]
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 390" width="780" height="390" role="img" aria-labelledby="title desc">',
        '<title id="title">Public GitHub activity dashboard</title>',
        '<desc id="desc">Public indexed commit and pull request counts, plus indexed commit history for the most recent five calendar years.</desc>',
        '<rect x="1" y="1" width="778" height="388" rx="16" fill="#0d1524" stroke="#34445c" stroke-width="2"/>',
        '<g font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        '<text x="24" y="35" fill="#f1f5f9" font-size="22" font-weight="700">GitHub activity</text>',
        '<text x="756" y="33" fill="#a7b8ce" font-size="12" text-anchor="end">Public · all time</text>',
    ]
    for i, (label, count) in enumerate(totals.items()):
        x = 24 + i * 184
        svg.extend([
            f'<rect x="{x}" y="54" width="172" height="85" rx="9" fill="#182337" stroke="#304057"/>',
            f'<text x="{x+13}" y="77" fill="#c7d2e2" font-size="12">{label}</text>',
            f'<text x="{x+13}" y="116" fill="{palette[i]}" font-size="26" font-weight="700">{count:,}</text>',
        ])
    svg.extend([
        '<text x="24" y="173" font-size="16" font-weight="600" fill="#f1f5f9">Public commit history</text>',
        '<text x="756" y="173" font-size="12" fill="#a7b8ce" text-anchor="end">Last 5 calendar years</text>',
        '<line x1="40" y1="322" x2="740" y2="322" stroke="#40516a"/>',
    ])
    maximum = max(max(years.values()), 1)
    for i, (year, count) in enumerate(years.items()):
        cx = 110 + i * 140
        height = round(103 * count / maximum, 2)
        y = 322 - height
        if height > 0:
            svg.append(f'<rect x="{cx-32}" y="{y}" width="64" height="{height}" rx="3" fill="#2dd4bf"/>')
        svg.extend([
            f'<text x="{cx}" y="{y-7}" text-anchor="middle" fill="#e2e8f0" font-size="12" font-weight="600">{count:,}</text>',
            f'<text x="{cx}" y="342" text-anchor="middle" fill="#a7b8ce" font-size="12">{year}</text>',
        ])
    svg.extend([
        '<text x="24" y="368" fill="#a7b8ce" font-size="11">Public search index · commit counts cover indexed default branches</text>',
        f'<text x="756" y="368" text-anchor="end" fill="#a7b8ce" font-size="11">UTC {today.isoformat()}</text>',
        '</g></svg>',
    ])
    result = "\n".join(svg) + "\n"
    ET.fromstring(result)
    return result


def self_test():
    today = dt.date(2026, 12, 28)
    totals = {
        "Indexed commits": 1234,
        "PRs authored": 14,
        "PRs merged": 7,
        "PRs reviewed": 0,
    }
    svg = render(totals, {2022: 0, 2023: 3, 2024: 29, 2025: 150, 2026: 1052}, today)
    assert "1,234" in svg and "1,052" in svg and "UTC 2026-12-28" in svg
    zero = render(dict.fromkeys(totals, 0), dict.fromkeys(range(2022, 2027), 0), today)
    assert "height=\"0\"" not in zero and "nan" not in zero.lower()
    # A failed API response must never replace previously published data.
    print("SVG rendering checks passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    today = dt.datetime.now(dt.timezone.utc).date()
    totals, years = collect(USERNAME, today)
    result = render(totals, years, today)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    temporary = TARGET.with_suffix(".svg.tmp")
    temporary.write_text(result, encoding="utf-8")
    temporary.replace(TARGET)
    print("Public GitHub dashboard generated")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Dashboard update failed: {exc}", file=sys.stderr)
        sys.exit(1)
