#!/usr/bin/env python3
"""Render public profile activity, including opted-in anonymous private counts.

GraphQL requests only calendar counts that GitHub exposes to viewers of this
profile, using the token scoped to this public profile repository. No personal
access token or private-repository details are requested. REST searches for
public indexed commits and pull requests are intentionally unauthenticated.
"""
import argparse
import datetime as dt
import json
import os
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



def graphql_collections(username, today, token):
    if not token:
        raise RuntimeError("The workflow-scoped GITHUB_TOKEN is required for GraphQL")
    count_fields = "restrictedContributionsCount contributionCalendar { totalContributions }"
    aliases = []
    for year in range(today.year - 4, today.year + 1):
        start = f"{year}-01-01T00:00:00Z"
        end = (
            dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if year == today.year
            else f"{year}-12-31T23:59:59Z"
        )
        aliases.append(
            f"y{year}: contributionsCollection(from: {json.dumps(start)}, "
            f"to: {json.dumps(end)}) {{ {count_fields} }}"
        )
    query = (
        "query($login: String!) { user(login: $login) { "
        "recent: contributionsCollection { restrictedContributionsCount "
        "contributionCalendar { totalContributions weeks { contributionDays { contributionCount } } } } "
        + " ".join(aliases)
        + " } }"
    )
    request = urllib.request.Request(
        API + "/graphql",
        data=json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "Herenildo-profile-dashboard",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub GraphQL returned HTTP {exc.code}") from None
    if payload.get("errors") or not payload.get("data", {}).get("user"):
        # Never log headers, tokens, or raw API data.
        raise RuntimeError("GitHub GraphQL did not return the requested public profile counts")
    return payload["data"]["user"]


def counts(collection):
    total = collection["contributionCalendar"]["totalContributions"]
    anonymous = collection["restrictedContributionsCount"]
    if not all(type(value) is int and value >= 0 for value in (total, anonymous)):
        raise ValueError("Invalid calendar totals returned by GitHub")
    if anonymous > total:
        raise ValueError("Anonymous contributions exceed the calendar total")
    return total, anonymous


def collect(username, today, token):
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", username):
        raise ValueError("Invalid GitHub username")
    data = graphql_collections(username, today, token)
    recent_total, recent_anonymous = counts(data["recent"])
    active_days = sum(
        day["contributionCount"] > 0
        for week in data["recent"]["contributionCalendar"]["weeks"]
        for day in week["contributionDays"]
    )
    recent = {
        "Total contributions": recent_total,
        "Anonymous private": recent_anonymous,
        "Other visible": recent_total - recent_anonymous,
        "Active days": active_days,
    }
    years = {
        year: counts(data[f"y{year}"])
        for year in range(today.year - 4, today.year + 1)
    }
    public = {
        "Indexed commits": search_count("commits", f"author:{username}"),
        "PRs authored": search_count("issues", f"is:pr is:public author:{username}"),
        "PRs merged": search_count("issues", f"is:pr is:public is:merged author:{username}"),
        "PRs reviewed": search_count("issues", f"is:pr is:public reviewed-by:{username}"),
    }
    return recent, years, public


def render(recent, years, public, today):
    colors = ["#5eead4", "#c4b5fd", "#93c5fd", "#fbbf24"]
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 520" width="780" height="520" role="img" aria-labelledby="title desc">',
        '<title id="title">GitHub contributions overview</title>',
        '<desc id="desc">GitHub contribution calendar totals including anonymous contributions opted in by the account owner, a five-year history, and public indexed commit and pull request counts.</desc>',
        '<rect x="1" y="1" width="778" height="518" rx="16" fill="#0d1524" stroke="#34445c" stroke-width="2"/>',
        '<g font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        '<text x="24" y="35" fill="#f1f5f9" font-size="22" font-weight="700">GitHub activity</text>',
        '<text x="756" y="33" fill="#a7b8ce" font-size="12" text-anchor="end">Last 12 months</text>',
    ]
    for i, (label, count) in enumerate(recent.items()):
        x = 24 + i * 184
        svg.extend([
            f'<rect x="{x}" y="54" width="172" height="88" rx="9" fill="#182337" stroke="#304057"/>',
            f'<text x="{x+13}" y="77" fill="#c7d2e2" font-size="12">{label}</text>',
            f'<text x="{x+13}" y="118" fill="{colors[i]}" font-size="26" font-weight="700">{count:,}</text>',
        ])
    svg.extend([
        '<text x="24" y="173" font-size="16" font-weight="600" fill="#f1f5f9">Contribution history</text>',
        '<text x="756" y="173" font-size="12" fill="#a7b8ce" text-anchor="end">Last 5 calendar years</text>',
        '<rect x="25" y="192" width="11" height="11" rx="2" fill="#2dd4bf"/>',
        '<text x="42" y="202" fill="#a7b8ce" font-size="12">Other visible</text>',
        '<rect x="140" y="192" width="11" height="11" rx="2" fill="#a78bfa"/>',
        '<text x="157" y="202" fill="#a7b8ce" font-size="12">Anonymous private</text>',
        '<line x1="40" y1="352" x2="740" y2="352" stroke="#40516a"/>',
    ])
    maximum = max(max(total for total, _ in years.values()), 1)
    for i, (year, (total, anonymous)) in enumerate(years.items()):
        cx = 110 + i * 140
        non_private = total - anonymous
        public_height = round(111 * non_private / maximum, 2)
        private_height = round(111 * anonymous / maximum, 2)
        y = 352 - public_height - private_height
        if public_height > 0:
            svg.append(f'<rect x="{cx-32}" y="{352-public_height}" width="64" height="{public_height}" fill="#2dd4bf"/>')
        if private_height > 0:
            svg.append(f'<rect x="{cx-32}" y="{y}" width="64" height="{private_height}" fill="#a78bfa"/>')
        svg.extend([
            f'<text x="{cx}" y="{y-8}" text-anchor="middle" fill="#e2e8f0" font-size="12" font-weight="600">{total:,}</text>',
            f'<text x="{cx}" y="374" text-anchor="middle" fill="#a7b8ce" font-size="12">{year}</text>',
        ])
    svg.extend([
        '<line x1="24" y1="391" x2="756" y2="391" stroke="#304057"/>',
        '<text x="24" y="414" font-size="15" font-weight="600" fill="#f1f5f9">Public search statistics</text>',
        '<text x="756" y="414" font-size="12" fill="#a7b8ce" text-anchor="end">All time · public only</text>',
    ])
    for i, (label, count) in enumerate(public.items()):
        x = 24 + i * 184
        svg.extend([
            f'<text x="{x}" y="438" fill="#a7b8ce" font-size="12">{label}</text>',
            f'<text x="{x}" y="461" fill="#e2e8f0" font-size="19" font-weight="600">{count:,}</text>',
        ])
    svg.extend([
        '<text x="24" y="490" fill="#a7b8ce" font-size="11">Private contributions are anonymous; no private repo details are collected.</text>',
        '<text x="24" y="507" fill="#a7b8ce" font-size="11">Public commit counts cover indexed default branches.</text>',
        f'<text x="756" y="507" text-anchor="end" fill="#a7b8ce" font-size="11">UTC {today.isoformat()}</text>',
        '</g></svg>',
    ])
    result = "\n".join(svg) + "\n"
    ET.fromstring(result)
    return result


def self_test():
    today = dt.date(2026, 12, 28)
    recent = {"Total contributions": 1234, "Anonymous private": 1000, "Other visible": 234, "Active days": 123}
    years = {2022: (0, 0), 2023: (3, 0), 2024: (29, 20), 2025: (150, 120), 2026: (1052, 987)}
    public = {"Indexed commits": 14, "PRs authored": 7, "PRs merged": 3, "PRs reviewed": 0}
    svg = render(recent, years, public, today)
    assert "1,234" in svg and "1,052" in svg and "UTC 2026-12-28" in svg
    assert "Anonymous private" in svg and "Public search statistics" in svg
    zero = render(dict.fromkeys(recent, 0), dict.fromkeys(years, (0, 0)), dict.fromkeys(public, 0), today)
    assert 'height="0"' not in zero
    assert counts({"contributionCalendar": {"totalContributions": 42}, "restrictedContributionsCount": 40}) == (42, 40)
    try:
        counts({"contributionCalendar": {"totalContributions": 0}, "restrictedContributionsCount": 1})
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid counts accepted")
    print("SVG rendering and data validation checks passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    today = dt.datetime.now(dt.timezone.utc).date()
    recent, years, public = collect(USERNAME, today, os.environ.get("GITHUB_TOKEN"))
    result = render(recent, years, public, today)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    temporary = TARGET.with_suffix(".svg.tmp")
    temporary.write_text(result, encoding="utf-8")
    temporary.replace(TARGET)
    print("GitHub dashboard generated from public profile counts")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Dashboard update failed: {exc}", file=sys.stderr)
        sys.exit(1)
