#!/usr/bin/env python3
"""Generate self-hosted Midnight Slate & Cyan GitHub telemetry SVGs.

Fetches live metrics from the GitHub GraphQL API using GITHUB_TOKEN (in CI)
or the authenticated `gh` CLI (locally), then renders:
  - assets/github-stats.svg  (GitHub Metrics + Language Distribution)
  - assets/github-streak.svg (Total Contributions, Current & Longest Streak)
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

USERNAME = os.environ.get("GITHUB_USERNAME", "m-shayan1")
REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      totalCount
      nodes {
        name
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
              color
            }
          }
        }
      }
    }
    pullRequests {
      totalCount
    }
    issues {
      totalCount
    }
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_github_data(username: str) -> dict:
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        payload = json.dumps(
            {"query": GRAPHQL_QUERY, "variables": {"login": username}}
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "m-shayan1-telemetry-generator",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    else:
        raw = subprocess.check_output(
            [
                "gh",
                "api",
                "graphql",
                "-f",
                f"query={GRAPHQL_QUERY}",
                "-F",
                f"login={username}",
            ],
            text=True,
        )
        data = json.loads(raw)

    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL error: {data['errors']}")
    return data["data"]["user"]


def fmt_date(iso_date: str) -> str:
    return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%b %d, %Y")


def fmt_short_date(iso_date: str) -> str:
    return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%b %d")


def compute_streaks(days: list[dict]) -> dict:
    """Compute current streak, longest streak, and their date ranges."""
    if not days:
        return {
            "current": 0,
            "current_range": "No recent activity",
            "longest": 0,
            "longest_range": "No activity yet",
            "first_active": None,
            "last_date": None,
        }

    first_active = next((d["date"] for d in days if d["contributionCount"] > 0), days[0]["date"])
    last_date = days[-1]["date"]

    # Longest streak
    longest = 0
    longest_start = None
    longest_end = None
    run = 0
    run_start = None
    for d in days:
        if d["contributionCount"] > 0:
            if run == 0:
                run_start = d["date"]
            run += 1
            if run >= longest:
                longest = run
                longest_start = run_start
                longest_end = d["date"]
        else:
            run = 0
            run_start = None

    # Current streak (allow today to be 0 if yesterday had activity)
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    curr = 0
    curr_end = None
    curr_start = None
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        if curr == 0:
            curr_end = days[idx]["date"]
        curr_start = days[idx]["date"]
        curr += 1
        idx -= 1

    if curr > 0 and curr_start and curr_end:
        curr_range = (
            fmt_date(curr_start)
            if curr_start == curr_end
            else f"{fmt_short_date(curr_start)} - {fmt_date(curr_end)}"
        )
    else:
        curr_range = "Ready for next commit"

    if longest > 0 and longest_start and longest_end:
        longest_range = (
            fmt_date(longest_start)
            if longest_start == longest_end
            else f"{fmt_short_date(longest_start)} - {fmt_date(longest_end)}"
        )
    else:
        longest_range = "No activity yet"

    return {
        "current": curr,
        "current_range": curr_range,
        "longest": longest,
        "longest_range": longest_range,
        "first_active": first_active,
        "last_date": last_date,
    }


def render_stats_svg(user: dict) -> str:
    repos = user["repositories"]
    repo_count = repos["totalCount"]
    stars = sum(n["stargazerCount"] for n in repos["nodes"])
    prs = user["pullRequests"]["totalCount"]
    issues = user["issues"]["totalCount"]
    contrib = user["contributionsCollection"]
    commits = contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]
    total_contribs = contrib["contributionCalendar"]["totalContributions"]

    # Aggregate language bytes
    lang_sizes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for repo in repos["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#38BDF8"
            lang_sizes[name] = lang_sizes.get(name, 0) + edge["size"]
            lang_colors[name] = color

    total_bytes = sum(lang_sizes.values())
    sorted_langs = sorted(lang_sizes.items(), key=lambda kv: kv[1], reverse=True)[:6]
    if not sorted_langs:
        sorted_langs = [("Python", 1)]
        lang_colors["Python"] = "#3572A5"
        total_bytes = 1

    # Build segmented progress bar (width 398, x=479..877)
    bar_x = 479.0
    bar_w = 398.0
    bar_rects = []
    curr_x = bar_x
    for i, (lang, size) in enumerate(sorted_langs):
        frac = size / total_bytes
        seg_w = max(frac * bar_w, 4.0) if i < len(sorted_langs) - 1 else (bar_x + bar_w - curr_x)
        if curr_x + seg_w > bar_x + bar_w:
            seg_w = max(0.0, bar_x + bar_w - curr_x)
        color = escape(lang_colors.get(lang, "#38BDF8"))
        bar_rects.append(
            f'    <rect x="{curr_x:.1f}" y="60" width="{seg_w:.1f}" height="10" fill="{color}"/>'
        )
        curr_x += seg_w

    # Build 2-column language legend (up to 6 items)
    legend_items = []
    for idx, (lang, size) in enumerate(sorted_langs):
        col = idx % 2
        row = idx // 2
        lx = 479 + col * 204
        ly = 98 + row * 28
        pct = (size / total_bytes) * 100
        color = escape(lang_colors.get(lang, "#38BDF8"))
        legend_items.append(
            f'  <circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{color}"/>\n'
            f'  <text x="{lx + 18}" y="{ly}" class="sans" font-size="12.5" font-weight="600" fill="#E2E8F0">{escape(lang)}</text>\n'
            f'  <text x="{lx + 188}" y="{ly}" text-anchor="end" class="mono" font-size="11.5" fill="#94A3B8">{pct:.1f}%</text>'
        )

    # Ring progress for contributions (visually scaled nicely)
    radius = 38
    circumference = 2 * 3.14159265 * radius
    fill_ratio = min(max(total_contribs / 100.0, 0.25), 1.0) if total_contribs > 0 else 0.15
    dash_offset = circumference * (1.0 - fill_ratio)

    return f"""<svg width="900" height="196" viewBox="0 0 900 196" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="card-bg" x1="0" y1="0" x2="0" y2="196" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0F172A"/>
      <stop offset="100%" stop-color="#0B0F17"/>
    </linearGradient>
    <linearGradient id="ring-grad" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="100%" stop-color="#10B981"/>
    </linearGradient>
    <clipPath id="bar-clip">
      <rect x="479" y="60" width="398" height="10" rx="5"/>
    </clipPath>
    <clipPath id="left-clip">
      <rect x="1" y="1" width="442" height="194" rx="12"/>
    </clipPath>
    <clipPath id="right-clip">
      <rect x="457" y="1" width="442" height="194" rx="12"/>
    </clipPath>
  </defs>

  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Roboto, Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
  </style>

  <!-- LEFT CARD: GitHub Metrics -->
  <g clip-path="url(#left-clip)">
    <rect x="1" y="1" width="442" height="194" fill="url(#card-bg)"/>
    <rect x="1" y="1" width="442" height="3" fill="#38BDF8"/>
  </g>
  <rect x="1" y="1" width="442" height="194" rx="12" stroke="#1E293B" stroke-width="1.4"/>
  <circle cx="22" cy="24" r="3.5" fill="#38BDF8"/>
  <text x="34" y="28" class="mono" font-size="11" font-weight="700" fill="#E2E8F0" letter-spacing="0.8">GITHUB METRICS</text>
  <text x="424" y="28" text-anchor="end" class="mono" font-size="10" fill="#64748B">@{escape(USERNAME)}</text>
  <line x1="20" y1="42" x2="424" y2="42" stroke="#1E293B" stroke-width="1"/>

  <!-- Metric Rows -->
  <text x="24" y="70" class="sans" font-size="12.5" fill="#94A3B8">Commits (Last 12M)</text>
  <text x="274" y="70" text-anchor="end" class="mono" font-size="13" font-weight="700" fill="#F8FAFC">{commits}</text>

  <text x="24" y="100" class="sans" font-size="12.5" fill="#94A3B8">Pull Requests</text>
  <text x="274" y="100" text-anchor="end" class="mono" font-size="13" font-weight="700" fill="#38BDF8">{prs}</text>

  <text x="24" y="130" class="sans" font-size="12.5" fill="#94A3B8">Public Repositories</text>
  <text x="274" y="130" text-anchor="end" class="mono" font-size="13" font-weight="700" fill="#10B981">{repo_count}</text>

  <text x="24" y="160" class="sans" font-size="12.5" fill="#94A3B8">Stars &amp; Issues</text>
  <text x="274" y="160" text-anchor="end" class="mono" font-size="13" font-weight="700" fill="#A5B4FC">{stars} ★ · {issues} iss</text>

  <!-- Right Contribution Ring -->
  <circle cx="362" cy="112" r="{radius}" stroke="#1E293B" stroke-width="6.5"/>
  <circle cx="362" cy="112" r="{radius}" stroke="url(#ring-grad)" stroke-width="6.5" stroke-linecap="round"
    stroke-dasharray="{circumference:.1f}" stroke-dashoffset="{dash_offset:.1f}" transform="rotate(-90 362 112)"/>
  <text x="362" y="110" text-anchor="middle" class="mono" font-size="20" font-weight="800" fill="#F8FAFC">{total_contribs}</text>
  <text x="362" y="127" text-anchor="middle" class="mono" font-size="9" font-weight="600" fill="#94A3B8" letter-spacing="0.6">CONTRIBS</text>

  <!-- RIGHT CARD: Top Languages -->
  <g clip-path="url(#right-clip)">
    <rect x="457" y="1" width="442" height="194" fill="url(#card-bg)"/>
    <rect x="457" y="1" width="442" height="3" fill="#10B981"/>
  </g>
  <rect x="457" y="1" width="442" height="194" rx="12" stroke="#1E293B" stroke-width="1.4"/>
  <circle cx="478" cy="24" r="3.5" fill="#10B981"/>
  <text x="490" y="28" class="mono" font-size="11" font-weight="700" fill="#E2E8F0" letter-spacing="0.8">TOP LANGUAGES</text>
  <text x="880" y="28" text-anchor="end" class="mono" font-size="10" fill="#64748B">BY REPO BYTES</text>
  <line x1="476" y1="42" x2="880" y2="42" stroke="#1E293B" stroke-width="1"/>

  <!-- Segmented Language Bar -->
  <g clip-path="url(#bar-clip)">
    <rect x="479" y="60" width="398" height="10" fill="#1E293B"/>
{chr(10).join(bar_rects)}
  </g>

  <!-- Language Legend -->
{chr(10).join(legend_items)}
</svg>
"""


def render_streak_svg(user: dict) -> str:
    cal = user["contributionsCollection"]["contributionCalendar"]
    total = cal["totalContributions"]
    days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    streaks = compute_streaks(days)

    total_range = (
        f"{fmt_short_date(streaks['first_active'])} - Present"
        if streaks["first_active"]
        else "Last 12 Months"
    )

    return f"""<svg width="900" height="128" viewBox="0 0 900 128" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="streak-bg" x1="0" y1="0" x2="900" y2="128" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0B0F17"/>
      <stop offset="50%" stop-color="#0F172A"/>
      <stop offset="100%" stop-color="#0B0F17"/>
    </linearGradient>
    <linearGradient id="streak-ring" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="100%" stop-color="#10B981"/>
    </linearGradient>
  </defs>

  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Roboto, Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
  </style>

  <rect x="1" y="1" width="898" height="126" rx="12" fill="url(#streak-bg)" stroke="#1E293B" stroke-width="1.4"/>

  <!-- Dividers -->
  <line x1="300" y1="22" x2="300" y2="106" stroke="#1E293B" stroke-width="1.2"/>
  <line x1="600" y1="22" x2="600" y2="106" stroke="#1E293B" stroke-width="1.2"/>

  <!-- Column 1: Total Contributions -->
  <text x="150" y="54" text-anchor="middle" class="mono" font-size="30" font-weight="800" fill="#F8FAFC">{total}</text>
  <text x="150" y="78" text-anchor="middle" class="mono" font-size="11" font-weight="700" fill="#38BDF8" letter-spacing="0.8">TOTAL CONTRIBUTIONS</text>
  <text x="150" y="99" text-anchor="middle" class="sans" font-size="11.5" fill="#64748B">{escape(total_range)}</text>

  <!-- Column 2: Current Streak (Highlighted) -->
  <circle cx="450" cy="46" r="27" fill="#064E3B" fill-opacity="0.2" stroke="url(#streak-ring)" stroke-width="2.5"/>
  <text x="450" y="54" text-anchor="middle" class="mono" font-size="24" font-weight="800" fill="#F8FAFC">{streaks['current']}</text>
  <text x="450" y="90" text-anchor="middle" class="mono" font-size="11" font-weight="700" fill="#34D399" letter-spacing="0.8">CURRENT STREAK</text>
  <text x="450" y="109" text-anchor="middle" class="sans" font-size="11.5" fill="#94A3B8">{escape(streaks['current_range'])}</text>

  <!-- Column 3: Longest Streak -->
  <text x="750" y="54" text-anchor="middle" class="mono" font-size="30" font-weight="800" fill="#F8FAFC">{streaks['longest']}</text>
  <text x="750" y="78" text-anchor="middle" class="mono" font-size="11" font-weight="700" fill="#A5B4FC" letter-spacing="0.8">LONGEST STREAK</text>
  <text x="750" y="99" text-anchor="middle" class="sans" font-size="11.5" fill="#64748B">{escape(streaks['longest_range'])}</text>
</svg>
"""


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    user = fetch_github_data(USERNAME)
    (ASSETS_DIR / "github-stats.svg").write_text(render_stats_svg(user), encoding="utf-8")
    (ASSETS_DIR / "github-streak.svg").write_text(render_streak_svg(user), encoding="utf-8")
    print("Generated assets/github-stats.svg and assets/github-streak.svg")


if __name__ == "__main__":
    main()
