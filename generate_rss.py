#!/usr/bin/env python3
"""Create one rolling RSS feed of 1990-present films and series episodes."""
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree as ET
import html
import re
import sys
import unicodedata

import yt_dlp

OUTPUT = Path("rss.xml")
MAX_ITEMS = 100
MIN_SECONDS = 90 * 60  # Films and individual series episodes must be at least 90 minutes.
PER_SEARCH = 40
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
ET.register_namespace("content", CONTENT_NS)

# Searches cover 1990 through 2026, Turkish dubbing, full-length uploads and HD.
# Official-channel wording is intentional; search results still require rights review.
SEARCHES = [
    ("1990..2026 foreign movie full movie Turkish dubbed official HD", "Film"),
    ("1990 2026 yabancı film Türkçe dublaj full film resmi kanal HD 1080p", "Film"),
    ("1990..2026 foreign TV series full episode Turkish dubbed official HD", "Dizi"),
    ("1990 2026 yabancı dizi Türkçe dublaj full bölüm resmi kanal HD", "Dizi"),
]

NOISE = re.compile(
    r"\b(1080p|720p|4k|hd|full hd|full movie|full episode|full bölüm|"
    r"full film|turkish dubbed|türkçe dublaj|türkçe altyazılı|"
    r"english subtitles|official video|remastered|restored|yüksek kalite)\b",
    re.IGNORECASE,
)
SPACE = re.compile(r"\s+")


def utc_date(info):
    ts = info.get("release_timestamp") or info.get("timestamp")
    if ts:
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            pass
    raw = info.get("upload_date")
    if raw and re.fullmatch(r"\d{8}", str(raw)):
        try:
            return datetime.strptime(str(raw), "%Y%m%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def seo_title(raw_title, kind):
    """Clean noisy upload labels; keep a readable Turkish title within 60 chars."""
    title = html.unescape(raw_title or "").replace("_", " ")
    title = re.sub(r"\[[^\]]*(?:1080|720|HD|DUB|FULL)[^\]]*\]", " ", title, flags=re.I)
    title = NOISE.sub(" ", title)
    title = re.sub(r"[|•◆▶►]+", " ", title)
    title = SPACE.sub(" ", title).strip(" -–—|:·")
    if not title:
        title = (raw_title or "Nostalji Yapımı").strip()
    # Remove duplicate category/episode labels without deleting episode numbers.
    title = SPACE.sub(" ", title)
    suffix = "Türkçe Dublaj"
    if suffix.casefold() not in title.casefold():
        candidate = f"{title} | {suffix}"
        if len(candidate) <= 60:
            title = candidate
        elif len(title) > 60:
            title = title[:57].rsplit(" ", 1)[0].rstrip(" -|:") + "…"
    elif len(title) > 60:
        title = title[:57].rsplit(" ", 1)[0].rstrip(" -|:") + "…"
    return title[:60]


def norm_title(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^a-z0-9]+", "", value)
    # Strip common SEO suffix for film duplicate detection.
    value = value.replace("turkcedublaj", "")
    return value


def parse_existing():
    if not OUTPUT.exists():
        return []
    try:
        root = ET.parse(OUTPUT).getroot()
    except ET.ParseError:
        print("Existing rss.xml is invalid; refusing to overwrite it.", file=sys.stderr)
        raise
    channel = root.find("channel")
    if channel is None:
        return []
    saved = []
    for item in channel.findall("item"):
        guid = item.findtext("guid") or item.findtext("link") or ""
        vid = extract_video_id(guid)
        if not vid:
            continue
        title = item.findtext("title") or ""
        category = item.findtext("category") or "Film"
        pub = item.findtext("pubDate")
        try:
            date = parsedate_to_datetime(pub).astimezone(timezone.utc) if pub else datetime.now(timezone.utc)
        except Exception:
            date = datetime.now(timezone.utc)
        content = item.findtext(f"{{{CONTENT_NS}}}encoded") or item.findtext("description") or ""
        saved.append({"id": vid, "title": title[:60], "kind": category, "date": date, "content": content})
    return saved


def extract_video_id(value):
    if not value:
        return None
    match = re.search(r"(?:v=|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})", value)
    return match.group(1) if match else (value if re.fullmatch(r"[A-Za-z0-9_-]{11}", value) else None)


def fetch_new(existing_items=None):
    discovered = {}
    existing_items = existing_items or []
    existing_ids = {x["id"] for x in existing_items}
    existing_kinds = {x["id"]: x["kind"] for x in existing_items}
    flat_opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "extract_flat": "in_playlist", "ignoreerrors": True,
        "socket_timeout": 30, "retries": 2,
    }
    with yt_dlp.YoutubeDL(flat_opts) as ydl:
        for query, kind in SEARCHES:
            try:
                result = ydl.extract_info(f"ytsearch{PER_SEARCH}:{query}", download=False) or {}
            except Exception as exc:
                print(f"Search failed: {exc}", file=sys.stderr)
                continue
            for entry in result.get("entries") or []:
                if not entry:
                    continue
                video_id = entry.get("id")
                if not video_id or video_id in discovered:
                    continue
                duration = entry.get("duration")
                if not duration or duration < MIN_SECONDS:
                    continue
                discovered[video_id] = {"id": video_id, "kind": kind}

    # Recheck saved entries too, so the new 90-minute minimum removes old short items.
    for video_id in existing_ids:
        discovered.setdefault(video_id, {"id": video_id, "kind": None})

    full = []
    detail_opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "ignoreerrors": True, "socket_timeout": 25, "retries": 1,
    }
    with yt_dlp.YoutubeDL(detail_opts) as ydl:
        for video_id, meta in discovered.items():
            try:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            except Exception as exc:
                print(f"Video metadata unavailable ({video_id}): {exc}", file=sys.stderr)
                continue
            if not info or not info.get("duration") or info["duration"] < MIN_SECONDS:
                continue
            raw = (info.get("title") or "").strip()
            if not raw:
                continue
            kind = meta["kind"] or existing_kinds.get(video_id, "Film")
            full.append({
                "id": video_id,
                "title": seo_title(raw, kind),
                "kind": kind,
                "date": utc_date(info),
                "summary": (info.get("description") or "").strip(),
            })
    return full


def make_embed(video_id):
    return (
        f'<div><iframe width="560" height="315" '
        f'src="https://www.youtube-nocookie.com/embed/{video_id}" '
        f'title="YouTube video player" frameborder="0" '
        f'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" '
        f'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe></div>'
    )


def render_content(video):
    # RSS item body: embedded player first, then the original synopsis if available.
    body = make_embed(video["id"])
    summary = (video.get("summary") or "").strip()
    if summary:
        # Preserve readable synopsis text while excluding arbitrary uploader HTML.
        summary = re.sub(r"<[^>]*>", " ", summary)
        summary = html.escape(SPACE.sub(" ", summary).strip())
        if summary:
            body += f"<p>{summary}</p>"
    return body


def write_feed(videos):
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Nostalji Arşivi | Türkçe Dublaj Film ve Dizi"
    ET.SubElement(channel, "link").text = "https://www.youtube.com/"
    ET.SubElement(channel, "description").text = "1990–2026 yabancı film ve dizi bölümleri | Türkçe dublaj | HD öncelikli | 90 dakika ve üzeri"
    ET.SubElement(channel, "language").text = "tr-TR"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(datetime.now(timezone.utc))

    for video in videos[:MAX_ITEMS]:
        item = ET.SubElement(channel, "item")
        url = f"https://www.youtube.com/watch?v={video['id']}"
        ET.SubElement(item, "title").text = video["title"][:60]
        ET.SubElement(item, "link").text = url
        ET.SubElement(item, "guid", {"isPermaLink": "true"}).text = url
        ET.SubElement(item, "pubDate").text = format_datetime(video["date"])
        encoded = ET.SubElement(item, f"{{{CONTENT_NS}}}encoded")
        encoded.text = video.get("content") or render_content(video)
        # Intentionally no channel, duration, thumbnail, tags, or extra metadata in item body.

    tmp = OUTPUT.with_suffix(".xml.tmp")
    ET.ElementTree(rss).write(tmp, encoding="utf-8", xml_declaration=True)
    tmp.replace(OUTPUT)


def main():
    old = parse_existing()
    new = fetch_new(old)
    # Merge newest first. Never repeat the same YouTube video ID.
    by_id = {}
    for item in sorted(new + old, key=lambda x: x["date"], reverse=True):
        if item["id"] not in by_id:
            by_id[item["id"]] = item

    # Films: prevent same film title from appearing again under a different video ID.
    # Series: distinct episode video IDs are allowed, even if the series title repeats.
    film_titles = set()
    final = []
    for item in sorted(by_id.values(), key=lambda x: x["date"], reverse=True):
        if item["kind"] == "Film":
            key = norm_title(item["title"])
            if key and key in film_titles:
                continue
            if key:
                film_titles.add(key)
        final.append(item)
        if len(final) >= MAX_ITEMS:
            break

    if not final:
        print("No qualifying videos found; existing RSS was left unchanged.", file=sys.stderr)
        return 1
    write_feed(final)
    print(f"rss.xml updated: {len(final)} items (max {MAX_ITEMS}; min duration 90 minutes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
