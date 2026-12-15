#!/usr/bin/env python3
"""Build a rolling RSS feed using the official YouTube Data API v3."""
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree as ET
import html
import json
import os
import re
import sys
import unicodedata

OUTPUT = Path("rss.xml")
API_URL = "https://www.googleapis.com/youtube/v3"
API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
MAX_ITEMS = 100
MIN_SECONDS = 90 * 60
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
ET.register_namespace("content", CONTENT_NS)

# Search terms aim at foreign productions from 1990 onward, Turkish dubbing and HD.
# YouTube's API does not expose a reliable production-year or dubbing-language filter.
SEARCHES = [
    ("yabancı film Türkçe dublaj full film HD", "Film"),
    ("foreign movie Turkish dubbed full movie HD", "Film"),
    ("yabancı dizi tek bölüm Türkçe dublaj uzun bölüm HD", "Dizi"),
    ("foreign TV episode Turkish dubbed full episode HD", "Dizi"),
]
SPACE = re.compile(r"\s+")
NOISE = re.compile(
    r"\b(1080p|720p|4k|hd|full hd|full movie|full episode|full bölüm|"
    r"full film|turkish dubbed|türkçe dublaj|türkçe altyazılı|"
    r"english subtitles|official video|remastered|restored)\b",
    re.I,
)

def api_get(endpoint, params):
    params = dict(params)
    params["key"] = API_KEY
    url = f"{API_URL}/{endpoint}?{urlencode(params)}"
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "NostaljiRSS/2.0"})
    try:
        with urlopen(req, timeout=35) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1200]
        raise RuntimeError(f"YouTube API HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"YouTube API bağlantı hatası: {exc}") from exc

def parse_duration(value):
    # ISO 8601 duration, e.g. PT1H32M10S
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not m:
        return 0
    h, minutes, seconds = (int(x or 0) for x in m.groups())
    return h * 3600 + minutes * 60 + seconds

def seo_title(raw_title):
    title = html.unescape(raw_title or "").replace("_", " ")
    title = re.sub(r"\[[^\]]*(?:1080|720|HD|DUB|FULL)[^\]]*\]", " ", title, flags=re.I)
    title = NOISE.sub(" ", title)
    title = re.sub(r"[|•◆▶►]+", " ", title)
    title = SPACE.sub(" ", title).strip(" -–—|:·")
    if not title:
        title = "Nostalji Yapımı"
    suffix = "Türkçe Dublaj"
    if suffix.casefold() not in title.casefold() and len(f"{title} | {suffix}") <= 60:
        title = f"{title} | {suffix}"
    if len(title) > 60:
        title = title[:57].rsplit(" ", 1)[0].rstrip(" -|:") + "…"
    return title[:60]

def norm_title(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^a-z0-9]+", "", value)
    return value.replace("turkcedublaj", "")

def extract_video_id(value):
    if not value:
        return None
    m = re.search(r"(?:v=|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})", value)
    return m.group(1) if m else (value if re.fullmatch(r"[A-Za-z0-9_-]{11}", value) else None)

def parse_existing():
    if not OUTPUT.exists():
        return []
    root = ET.parse(OUTPUT).getroot()
    channel = root.find("channel")
    saved = []
    if channel is None:
        return saved
    for item in channel.findall("item"):
        vid = extract_video_id(item.findtext("guid") or item.findtext("link") or "")
        if not vid:
            continue
        pub = item.findtext("pubDate")
        try:
            date = parsedate_to_datetime(pub).astimezone(timezone.utc) if pub else datetime.now(timezone.utc)
        except Exception:
            date = datetime.now(timezone.utc)
        content = item.findtext(f"{{{CONTENT_NS}}}encoded") or item.findtext("description") or ""
        saved.append({
            "id": vid, "title": (item.findtext("title") or "")[:60],
            "kind": item.findtext("category") or "Film", "date": date, "content": content,
        })
    return saved

def search_videos():
    found = {}
    for query, kind in SEARCHES:
        data = api_get("search", {
            "part": "snippet", "type": "video", "q": query,
            "maxResults": 50, "order": "relevance", "regionCode": "TR",
            "relevanceLanguage": "tr", "videoDuration": "long",
            "videoDefinition": "high", "safeSearch": "moderate",
        })
        for item in data.get("items", []):
            vid = (item.get("id") or {}).get("videoId")
            if vid and vid not in found:
                found[vid] = kind
    return found

def get_video_details(ids):
    details = {}
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        data = api_get("videos", {
            "part": "snippet,contentDetails,status", "id": ",".join(batch),
        })
        for item in data.get("items", []):
            details[item["id"]] = item
    return details

def make_embed(video_id):
    return (
        f'<div><iframe width="560" height="315" '
        f'src="https://www.youtube-nocookie.com/embed/{video_id}" '
        f'title="YouTube video player" frameborder="0" '
        f'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" '
        f'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe></div>'
    )

def render_content(video):
    body = make_embed(video["id"])
    summary = (video.get("summary") or "").strip()
    if summary:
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
    ET.SubElement(channel, "description").text = (
        "1990'dan günümüze yabancı film ve dizi bölümleri | Türkçe dublaj araması | "
        "HD öncelikli | 90 dakika ve üzeri"
    )
    ET.SubElement(channel, "language").text = "tr-TR"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(datetime.now(timezone.utc))
    for video in videos[:MAX_ITEMS]:
        item = ET.SubElement(channel, "item")
        url = f"https://www.youtube.com/watch?v={video['id']}"
        ET.SubElement(item, "title").text = video["title"][:60]
        ET.SubElement(item, "link").text = url
        ET.SubElement(item, "guid", {"isPermaLink": "true"}).text = url
        ET.SubElement(item, "pubDate").text = format_datetime(video["date"])
        ET.SubElement(item, "category").text = video["kind"]
        ET.SubElement(item, f"{{{CONTENT_NS}}}encoded").text = video.get("content") or render_content(video)
    tmp = OUTPUT.with_suffix(".xml.tmp")
    ET.ElementTree(rss).write(tmp, encoding="utf-8", xml_declaration=True)
    tmp.replace(OUTPUT)

def main():
    if not API_KEY:
        print("YOUTUBE_API_KEY eksik. GitHub Secrets bölümüne API anahtarını ekleyin.", file=sys.stderr)
        return 2

    old = parse_existing()
    try:
        found = search_videos()
        kinds = {x["id"]: x["kind"] for x in old}
        for vid, kind in found.items():
            kinds[vid] = kind
        all_ids = list(dict.fromkeys(list(found) + [x["id"] for x in old]))
        detail = get_video_details(all_ids)
    except Exception as exc:
        print(f"RSS güncellenmedi; mevcut rss.xml korundu. Ayrıntı: {exc}", file=sys.stderr)
        return 1

    old_by_id = {x["id"]: x for x in old}
    videos = []
    for vid in all_ids:
        info = detail.get(vid)
        if not info:
            continue
        duration = parse_duration((info.get("contentDetails") or {}).get("duration"))
        if duration < MIN_SECONDS:
            continue
        # Only retain videos whose owner permits embedding.
        if not (info.get("status") or {}).get("embeddable", False):
            continue
        snippet = info.get("snippet") or {}
        published = snippet.get("publishedAt")
        try:
            date = datetime.fromisoformat(published.replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:
            date = datetime.now(timezone.utc)
        kind = kinds.get(vid, old_by_id.get(vid, {}).get("kind", "Film"))
        videos.append({
            "id": vid, "title": seo_title(snippet.get("title", "")),
            "kind": kind, "date": date,
            "summary": snippet.get("description", ""),
            "content": old_by_id.get(vid, {}).get("content", ""),
        })

    # newest first, unique video IDs; suppress duplicate film titles only.
    by_id = {}
    for video in sorted(videos, key=lambda x: x["date"], reverse=True):
        by_id.setdefault(video["id"], video)
    film_titles = set()
    final = []
    for video in sorted(by_id.values(), key=lambda x: x["date"], reverse=True):
        if video["kind"] == "Film":
            key = norm_title(video["title"])
            if key and key in film_titles:
                continue
            if key:
                film_titles.add(key)
        final.append(video)
        if len(final) == MAX_ITEMS:
            break

    if not final:
        print("Bu çalıştırmada uygun video bulunamadı; önceki rss.xml korundu.")
        return 0
    write_feed(final)
    print(f"rss.xml güncellendi: {len(final)} kayıt; minimum süre 90 dakika.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
