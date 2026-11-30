#!/usr/bin/env python3
"""Generate a self-hosted GitHub contribution chart for the last 90 days."""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

API_URL = "https://api.github.com/graphql"
OUTPUT = Path("assets/activity-90d.svg")
DAYS = 90

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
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


def fetch_contributions(username: str, token: str, start: date, end: date) -> dict[date, int]:
    from_dt = datetime.combine(start, time.min, tzinfo=timezone.utc)
    to_dt = datetime.combine(end, time.max, tzinfo=timezone.utc).replace(microsecond=0)
    payload = {
        "query": QUERY,
        "variables": {
            "login": username,
            "from": from_dt.isoformat().replace("+00:00", "Z"),
            "to": to_dt.isoformat().replace("+00:00", "Z"),
        },
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "JoniLavorat-90-day-activity-graph",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach GitHub GraphQL: {exc.reason}") from exc

    if result.get("errors"):
        messages = "; ".join(item.get("message", "Unknown GraphQL error") for item in result["errors"])
        raise RuntimeError(f"GitHub GraphQL error: {messages}")

    user = (result.get("data") or {}).get("user")
    if user is None:
        raise RuntimeError(f"GitHub user '{username}' was not found or is not accessible.")

    counts: dict[date, int] = {}
    calendar = user["contributionsCollection"]["contributionCalendar"]
    for week in calendar.get("weeks", []):
        for item in week.get("contributionDays", []):
            day = date.fromisoformat(item["date"])
            if start <= day <= end:
                counts[day] = int(item["contributionCount"])
    return counts


def build_svg(username: str, start: date, end: date, daily_counts: list[int]) -> str:
    width, height = 1100, 370
    left, right, top, bottom = 72, 34, 92, 286
    plot_width = width - left - right
    plot_height = bottom - top
    slot = plot_width / len(daily_counts)
    bar_width = slot * 0.68
    peak = max(daily_counts, default=0)
    scale_max = max(peak, 1)
    total = sum(daily_counts)
    active_days = sum(value > 0 for value in daily_counts)

    def y_for(value: float) -> float:
        return bottom - (value / scale_max) * plot_height

    elements = [
        f'<rect width="{width}" height="{height}" rx="16" fill="#0d1117"/>',
        '<text x="38" y="42" fill="#00ff88" font-size="24" font-weight="700" '
        'font-family="Arial, sans-serif">ATIVIDADE NO GITHUB</text>',
        f'<text x="38" y="67" fill="#8b949e" font-size="13" '
        f'font-family="Arial, sans-serif">@{escape(username)} · ÚLTIMOS 90 DIAS · '
        f'{total} contribuições · {start.strftime("%d/%m/%Y")} — {end.strftime("%d/%m/%Y")}</text>',
    ]

    for fraction in (0, 0.25, 0.5, 0.75, 1):
        y = bottom - fraction * plot_height
        value = round(scale_max * fraction)
        elements.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" '
            'stroke="#30363d" stroke-width="1"/>'
        )
        elements.append(
            f'<text x="{left-12}" y="{y+4:.1f}" fill="#8b949e" font-size="11" '
            f'text-anchor="end" font-family="Arial, sans-serif">{value}</text>'
        )

    for index, count in enumerate(daily_counts):
        if count == 0:
            continue
        x = left + index * slot + (slot - bar_width) / 2
        bar_height = (count / scale_max) * plot_height
        y = bottom - bar_height
        opacity = 0.35 + 0.65 * (count / scale_max)
        day = start + timedelta(days=index)
        elements.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_width:.2f}" '
            f'height="{bar_height:.2f}" rx="2" fill="#00ff88" opacity="{opacity:.2f}">'
            f'<title>{day.isoformat()}: {count} contribuições</title></rect>'
        )

    averages = []
    for index in range(len(daily_counts)):
        window = daily_counts[max(0, index - 6):index + 1]
        averages.append(sum(window) / len(window))

    points = []
    for index, average in enumerate(averages):
        x = left + index * slot + slot / 2
        points.append((x, y_for(average)))

    if points:
        polyline = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        area = (
            f"M {points[0][0]:.2f},{bottom} "
            + " ".join(f"L {x:.2f},{y:.2f}" for x, y in points)
            + f" L {points[-1][0]:.2f},{bottom} Z"
        )
        elements.append(f'<path d="{area}" fill="#00ff88" opacity="0.08"/>')
        elements.append(
            f'<polyline points="{polyline}" fill="none" stroke="#00ff88" '
            'stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    label_indices = sorted(set(list(range(0, len(daily_counts), 15)) + [len(daily_counts) - 1]))
    for index in label_indices:
        x = left + index * slot + slot / 2
        day = start + timedelta(days=index)
        elements.append(
            f'<text x="{x:.2f}" y="309" fill="#8b949e" font-size="11" '
            f'text-anchor="middle" font-family="Arial, sans-serif">{day.strftime("%d/%m")}</text>'
        )

    elements.extend([
        '<rect x="38" y="337" width="10" height="10" rx="2" fill="#00ff88"/>',
        '<text x="55" y="346" fill="#c9d1d9" font-size="11" font-family="Arial, sans-serif">'
        'Contribuições por dia</text>',
        '<line x1="207" y1="342" x2="235" y2="342" stroke="#00ff88" stroke-width="2.5"/>',
        '<text x="243" y="346" fill="#c9d1d9" font-size="11" font-family="Arial, sans-serif">'
        'Média móvel de 7 dias</text>',
        f'<text x="{width-right}" y="346" fill="#8b949e" font-size="11" '
        f'text-anchor="end" font-family="Arial, sans-serif">{active_days} dias ativos · pico diário: {peak}</text>',
    ])

    content = "\n  ".join(elements)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">\n'
        f'  <title id="title">Atividade no GitHub de {escape(username)} — últimos 90 dias</title>\n'
        f'  <desc id="desc">Gráfico de barras com contribuições diárias e média móvel de sete dias. '
        f'Total: {total} contribuições.</desc>\n'
        f'  {content}\n'
        '</svg>\n'
    )


def main() -> None:
    username = os.environ.get("GITHUB_USER", "JoniLavorat").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GITHUB_TOKEN is missing.")
    if not username:
        raise RuntimeError("GITHUB_USER is empty.")

    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=DAYS - 1)
    fetched = fetch_contributions(username, token, start, end)
    daily_counts = [fetched.get(start + timedelta(days=index), 0) for index in range(DAYS)]

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(build_svg(username, start, end, daily_counts), encoding="utf-8")
    print(
        f"Generated {OUTPUT} for {username}: {sum(daily_counts)} contributions "
        f"from {start.isoformat()} through {end.isoformat()}."
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise
