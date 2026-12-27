import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("America/Chicago")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def strip_html(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r"<[^>]+>", "", text)
    return unescape(clean).strip()


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def parse_date(date_str: str) -> datetime | None:
    if not date_str:
        return None
    try:
        dt = parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(LOCAL_TZ)
    except Exception:
        return None


def classify_edition(pub_dt: datetime, now: datetime) -> str | None:
    today_date = now.date()
    yesterday_date = (now - timedelta(days=1)).date()
    morning_cutoff = datetime(
        today_date.year, today_date.month, today_date.day, 6, 0, tzinfo=LOCAL_TZ
    )

    if pub_dt.date() == today_date:
        if pub_dt >= morning_cutoff:
            return "live"
        return "today"
    elif pub_dt.date() == yesterday_date:
        # Late evening yesterday belongs to Today's Morning Edition
        if pub_dt.hour >= 17:
            return "today"
        return "yesterday"
    elif pub_dt.date() == (now - timedelta(days=2)).date() and pub_dt.hour >= 17:
        return "yesterday"
    return None


def fetch_rss(url: str):
    req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=8) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    items = []
    for item in root.findall(".//item"):
        title = strip_html(item.findtext("title", ""))
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description", ""))
        pub_raw = item.findtext("pubDate", "")
        if title and link:
            items.append(
                {
                    "title": title,
                    "link": link,
                    "summary": desc[:260] + ("..." if len(desc) > 260 else ""),
                    "pub_raw": pub_raw,
                }
            )
    return items


def main():
    with open("feeds.json", "r", encoding="utf-8") as f:
        config = json.load(f)

    now = datetime.now(LOCAL_TZ)
    articles = []
    seen_pub_title = set()
    title_to_pubs = {}

    for pub in config["publications"]:
        pub_id = pub["id"]
        pub_name = pub["shortName"]
        for section, url in pub["sections"].items():
            try:
                raw_items = fetch_rss(url)
            except Exception as exc:
                print(f"Skipping {pub_name} / {section}: {exc}")
                continue

            for item in raw_items:
                pub_dt = parse_date(item["pub_raw"])
                if not pub_dt:
                    continue

                edition = classify_edition(pub_dt, now)
                if not edition:
                    continue

                norm = normalize_title(item["title"])
                key = (pub_id, norm)
                if key in seen_pub_title:
                    continue
                seen_pub_title.add(key)

                title_to_pubs.setdefault(norm, set()).add(pub_id)

                articles.append(
                    {
                        "id": f"{pub_id}-{abs(hash(norm))}",
                        "pubId": pub_id,
                        "pubName": pub_name,
                        "section": section,
                        "edition": edition,
                        "title": item["title"],
                        "summary": item["summary"],
                        "url": item["link"],
                        "publishedAt": pub_dt.isoformat(),
                        "displayTime": pub_dt.strftime("%I:%M %p").lstrip("0"),
                        "displayDate": pub_dt.strftime("%b %d"),
                        "normTitle": norm,
                    }
                )

    # Flag syndicated stories shared across multiple publications
    for a in articles:
        pubs = sorted(title_to_pubs.get(a["normTitle"], set()))
        a["syndicated"] = len(pubs) > 1
        a["syndicatedWith"] = pubs
        del a["normTitle"]

    # Sort newest first
    articles.sort(key=lambda x: x["publishedAt"], reverse=True)

    output = {
        "updatedAt": now.isoformat(),
        "updatedDisplay": now.strftime("%a, %b %d • %I:%M %p").replace(" 0", " "),
        "publications": [
            {
                "id": p["id"],
                "name": p["name"],
                "shortName": p["shortName"],
                "sections": list(p["sections"].keys()),
            }
            for p in config["publications"]
        ],
        "articles": articles,
    }

    with open("news_data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(articles)} articles to news_data.json")


if __name__ == "__main__":
    main()
