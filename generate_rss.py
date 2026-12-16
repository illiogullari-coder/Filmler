#!/usr/bin/env python3
"""Netflix-style Turkish-dubbed film/series RSS generator (YouTube Data API v3).

Only ``rss.xml`` is produced. Every item carries the same self-contained,
Blogger-compatible HTML body in both ``<description>`` and
``<content:encoded>``: a dark Netflix-like card painted in the BoardBlog forum
palette, a responsive sandboxed YouTube privacy-enhanced iframe, metadata chips,
a factual lead text, the cleaned uploader synopsis (when one exists) and a fact
list. Media RSS elements carry the SEO meta description, keywords and thumbnail.

Design rules
* Item titles are at most 60 characters (Unicode code points, NFC-normalised).
* Everything is UTF-8; emoji / zero-width / control characters are stripped so
  legacy utf8 (3-byte) databases and forums never choke on a title.
* The body contains no links and no external addresses of any kind; its only
  URL is the iframe ``src`` (YouTube privacy-enhanced embed). Titles, channel
  names and synopses are stripped of URLs, domains and e-mails.
* Only facts that YouTube returns are written; nothing is invented.
* Python standard library only.
"""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
import html
import json
import os
import random
import re
import sys
import time
import unicodedata
import zlib

OUTPUT = Path("rss.xml")
API_URL = "https://www.googleapis.com/youtube/v3"
API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
SITE_URL = os.environ.get(
    "RSS_SITE_URL", "https://illiogullari-coder.github.io/Filmler/"
).strip().rstrip("/") + "/"
FEED_URL = SITE_URL + "rss.xml"
VERSION = "7.0"

MAX_ITEMS = 200
MAX_RESULTS_PER_PAGE = 50
MAX_PAGES_PER_QUERY = 2
MAX_TITLE_CHARS = 60
MAX_SUMMARY_CHARS = 1800
MIN_SUMMARY_CHARS = 70
FILM_MIN_SECONDS = 60 * 60       # films and series episodes must run at least 60 minutes
SERIES_MIN_SECONDS = 60 * 60
LONG_FILM_SECONDS = 75 * 60      # long video without episode wording is a film
REGION = "TR"
REQUEST_TIMEOUT = 35
MAX_RETRIES = 3
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
ATOM_NS = "http://www.w3.org/2005/Atom"
MEDIA_NS = "http://search.yahoo.com/mrss/"
MAX_META_CHARS = 155
ET.register_namespace("content", CONTENT_NS)
ET.register_namespace("atom", ATOM_NS)
ET.register_namespace("media", MEDIA_NS)

# (query, kind, order, videoDuration). "date" queries discover fresh uploads,
# "relevance" queries surface classics. All queries ask YouTube for videos
# longer than 20 minutes; every query uses it because the minimum length is 60
# minutes, so no quota is wasted on trailers and clips. YouTube search is a discovery tool,
# not an exhaustive index of the platform.
SEARCHES = [
    ("Türkçe dublaj full film", "Film", "relevance", "long"),
    ("yabancı film Türkçe dublaj izle", "Film", "relevance", "long"),
    ("eski klasik film Türkçe dublaj", "Film", "relevance", "long"),
    ("aksiyon komedi dram korku bilim kurgu film Türkçe dublaj", "Film", "relevance", "long"),
    ("yeni yüklenen film Türkçe dublaj", "Film", "date", "long"),
    ("yeni çıkan film Türkçe dublaj", "Film", "date", "long"),
    ("Türkçe dublaj dizi tam bölüm", "Dizi", "relevance", "long"),
    ("yabancı dizi Türkçe dublaj tüm bölümler", "Dizi", "relevance", "long"),
    ("yeni yüklenen dizi Türkçe dublaj bölüm", "Dizi", "date", "long"),
    ("Türkçe seslendirme dizi bölüm", "Dizi", "relevance", "long"),
]

RETRYABLE_STATUS = (408, 429, 500, 502, 503, 504)
QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded"}        # daily budget gone: stop searching
RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}  # per-second limit: back off and retry
KIND_LABEL = {"Film": "FİLM", "Dizi": "DİZİ"}   # str.upper() would give "FILM"/"DIZI"

# ----------------------------------------------------------------- regexes
SPACE = re.compile(r"\s+")
URL_RE = re.compile(
    # any "scheme://" (http, https, ftp, hxxp, "https ://", "foohttps://"), even when
    # nothing follows it, then bare "www." hosts, then a stray "://" left over
    r"(?ix)(?:[a-z][a-z0-9+.-]*[ \t]?:[ \t]?/{2,}[^\s<>\"']*|:/{2,}|\bwww\.[^\s<>\"']+|"
    r"(?<![@\w.-])(?:[a-z0-9-]+\.)+(?:com|net|org|edu|gov|io|tv|co|me|app|dev|info|biz|tr|uk|de|fr|ru|xyz|be|ly|gl|cc|ai|link|site|online|page|shop|store|club|top|us|ca|au|nl|pl|gr|ws|tk|ee|fm)"
    r"(?![\w-])(?:/[^\s<>\"']*)?)"
)
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
HASHTAG_RE = re.compile(r"(?<!\w)#\w+")
TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")
YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
XML_BAD_CHARS_RE = re.compile(
    "[\x00-\x08\x0B\x0C\x0E-\x1F\x7F-\x9F\uFFFE\uFFFF\uFFFD"
    "\u200B-\u200F\u2028\u2029\u202A-\u202E\u2060-\u206F\u00AD\uFEFF\uFE00-\uFE0F]"
)
ASTRAL_RE = re.compile("[\U00010000-\U0010FFFF]")   # emoji etc.; breaks utf8 (3-byte) DBs

BRACKET_NOISE_RE = re.compile(
    r"[\[(][^\])]*\b(?:1080p?|720p?|2160p|4k|8k|hd|full(?:\s*hd)?|dub(?:laj\w*)?)\b[^\])]*[\])]",
    re.I,
)
NOISE_RE = re.compile(
    r"\b(?:1080p|720p|2160p|4k|8k|hd|full\s*hd|full\s*movie|full\s*episode|"
    r"full\s*b[öo]l[üu]m|full\s*film|turkish\s*dubbed|t[üu]rk[çc]e\s*dublaj(?:l[ıiI])?|"
    r"t[üu]rk[çc]e\s*seslendirme(?:li)?|tr\s*dublaj(?:l[ıiI])?|dublajl[ıiI]|"
    r"t[üu]rk[çc]e\s*altyaz[ıiI]l[ıiI]|english\s*subtitles|official\s*(?:video|trailer)|"
    r"remastered|restored|[iİ]zle|tek\s*par[çc]a)\b",
    re.I,
)
TRAILING_FULL_RE = re.compile(r"(?i)(?:^|\s)full(?=\s*(?:[|\-–—(\[]|$))")
EMPTY_BRACKETS_RE = re.compile(r"\(\s*\)|\[\s*\]|\{\s*\}")
REPEAT_SEP_RE = re.compile(r"(?:\s*[-–—:]\s*){2,}")
TITLE_STRIP = " \t\r\n-–—|:·.,;/\\"

# Dub detection runs on ASCII-folded text (see fold_tr), so patterns are ASCII.
DUB_RE = re.compile(
    r"\b(?:turkce\s*(?:dublaj\w*|seslendirme\w*)|tr\s*dublaj\w*|dublajli|"
    r"turkish\s*dub(?:bed)?|dubbed\s*in\s*turkish)\b"
)
SUBTITLE_RE = re.compile(r"\b(?:altyazi\w*|subtitle[sd]?|eng\s*sub)\b")

# Title-level series signals. Descriptions are NOT used for the broad check:
# film descriptions often say "bu bölümde" or mention a "dizi".
SERIES_TITLE_RE = re.compile(
    r"(?i)(?:\bdizi(?:si)?\b|\bsezon\w*|\bb[öo]l[uü]m\w*|\bepisodes?\b|\bseasons?\b|"
    r"\bs\d{1,2}\s*[.:\-]?\s*e\d{1,3}\b|\bep\.?\s*\d{1,3}\b)"
)
EPISODE_CODE_RE = re.compile(r"(?i)\bs(\d{1,2})\s*[.:\-]?\s*e(\d{1,3})\b")
EP_NUM_BEFORE_RE = re.compile(r"(?i)(?<!\d)(\d{1,3})\s*\.?\s*(?:b[öo]l[uü]m|episode|ep)\b")
EP_NUM_AFTER_RE = re.compile(r"(?i)\b(?:b[öo]l[uü]m|episode|ep)\.?\s*(\d{1,3})(?!\d)")
SEASON_RE = re.compile(r"(?i)(?<!\d)(\d{1,2})\s*\.?\s*(?:sezon|season)\b|\b(?:sezon|season)\s*(\d{1,2})(?!\d)")
FILM_RE = re.compile(r"(?i)(?:\bfilm\b|\bmovie\b|\bsinema\b)")

# Matched against ASCII-folded text with word boundaries, so a plot sentence such
# as "dedektif şüpheliyi takip eder" is never mistaken for "takip et" promo.
PROMO_RE = re.compile(
    r"(?<![a-z0-9])(?:abone\s+ol\w*|subscribe\w*|kanala\s+katil\w*|bildirimleri\s+ac\w*|"
    r"zil\s+simgesi\w*|instagram|facebook|twitter|tiktok|telegram|whatsapp|discord|"
    r"copyright|telif\w*|reklam\s+(?:ve\s+(?:is\s*birligi|isbirligi)|icin)|is\s*birligi\s+icin|"
    r"takip\s+(?:edin|et\s+ve|etmeyi)|begen(?:meyi|\s+ve)|yorum\s+yapmayi|paylasmayi\s+unutmayin|"
    r"kanalimiz\w*|kanalimi\w*)(?![a-z0-9])"
)
ROMAN_RE = re.compile(r"(?=[IVXLC])C{0,3}(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")
YEAR_RE = re.compile(r"[\(\[]\s*((?:19|20)\d{2})\s*[\)\]]")
TIMESTAMP_RE = re.compile(r"^\(?\d{1,2}:\d{2}(?::\d{2})?\)?\s")

_TR_FOLD = str.maketrans({
    "İ": "i", "I": "i", "ı": "i", "Ş": "s", "ş": "s", "Ğ": "g", "ğ": "g",
    "Ü": "u", "ü": "u", "Ö": "o", "ö": "o", "Ç": "c", "ç": "c",
})
_TR_SPECIAL = set("İıŞşĞğÜüÖöÇç")
sleep = time.sleep   # indirection so tests can patch it


# ------------------------------------------------------------ text helpers
def sanitize_text(value: str) -> str:
    """Unescape, NFC-normalise and strip characters that break XML or old DBs."""
    value = html.unescape(value or "")
    value = unicodedata.normalize("NFC", value)
    value = ASTRAL_RE.sub("", value)
    value = XML_BAD_CHARS_RE.sub("", value)
    return value.replace("\u00a0", " ")


def clean_xml_text(value: str) -> str:
    return XML_BAD_CHARS_RE.sub("", ASTRAL_RE.sub("", value or ""))


def fold_tr(value: str) -> str:
    """Lower-case, ASCII-fold Turkish text (İ/I/ı -> i, ş -> s ...) for matching."""
    value = unicodedata.normalize("NFKD", (value or "").translate(_TR_FOLD)).lower()
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def normalized_title(value: str) -> str:
    return re.sub(r"[\W_]+", "", fold_tr(value))


def tr_lower(word: str) -> str:
    return word.replace("İ", "i").replace("I", "ı").lower()


def lower_tr(text: str) -> str:
    """Lower-case per word: Turkish rules only for words that contain Turkish letters."""
    return " ".join(
        tr_lower(word) if any(ch in _TR_SPECIAL for ch in word) else word.replace("İ", "i").lower()
        for word in text.split(" ")
    )


def _case_word(word: str) -> str:
    if not word or word.isdigit() or ROMAN_RE.fullmatch(word):
        return word
    turkish = any(ch in _TR_SPECIAL for ch in word)
    low = tr_lower(word) if turkish else word.lower()
    first = low[0]
    if turkish:
        first = {"i": "İ", "ı": "I"}.get(first, first.upper())
    else:
        first = first.upper()
    return first + low[1:]


def smart_case(text: str) -> str:
    """Turn ALL-CAPS titles into Title Case; Turkish-aware, English-safe.

    Roman numerals are kept only when they are valid numerals (II, XIV), so
    words such as CIVIL or LIVI are no longer mistaken for them.
    """
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) < 4 or not all(ch.isupper() for ch in letters):
        return text
    return " ".join("-".join(_case_word(part) for part in word.split("-")) for word in text.split(" "))


def truncate_words(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit + 1]
    cut = cut.rsplit(" ", 1)[0] if " " in cut else text[:limit]
    if len(cut) < 8:
        cut = text[:limit]
    cut = cut[:limit].rstrip(TITLE_STRIP + "([")
    if cut.count("(") > cut.count(")"):
        cut = cut[: cut.rfind("(")].rstrip(TITLE_STRIP)
    return cut


def parse_duration(value: str) -> int:
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value or "")
    if not match:
        return 0
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def format_duration(seconds: int) -> str:
    hours, rest = divmod(max(seconds, 0), 3600)
    minutes = rest // 60
    return f"{hours} sa {minutes} dk" if hours else f"{max(minutes, 1)} dk"


# ----------------------------------------------------------------- titles
def strip_urls(text: str) -> str:
    """Remove web addresses, domains and e-mails; nothing external may reach a post."""
    return SPACE.sub(" ", EMAIL_RE.sub(" ", URL_RE.sub(" ", text))).strip()


def clean_title(raw_title: str) -> str:
    title = strip_urls(sanitize_text(raw_title)).replace("_", " ")
    title = BRACKET_NOISE_RE.sub(" ", title)
    title = NOISE_RE.sub(" ", title)
    title = TRAILING_FULL_RE.sub(" ", title)      # "... Bölüm Full" but not "Full Metal Jacket"
    title = re.sub(r"[|•◆▶►★☆♥♦■□●○]+", " ", title)
    title = EMPTY_BRACKETS_RE.sub(" ", title)
    title = SPACE.sub(" ", title)
    title = REPEAT_SEP_RE.sub(" - ", title)
    return title.strip(TITLE_STRIP) or "İsimsiz Yapım"


def split_episode(name: str) -> tuple[str, str]:
    """Return (name without episode wording, short episode tag like 'S02E05')."""
    season = episode = None
    base = name
    match = EPISODE_CODE_RE.search(base)
    if match:
        season, episode = int(match.group(1)), int(match.group(2))
        base = base[: match.start()] + " " + base[match.end():]
    else:
        match = SEASON_RE.search(base)
        if match:
            season = int(match.group(1) or match.group(2))
            base = base[: match.start()] + " " + base[match.end():]
        match = EP_NUM_BEFORE_RE.search(base) or EP_NUM_AFTER_RE.search(base)
        if match:
            episode = int(match.group(1))
            base = base[: match.start()] + " " + base[match.end():]
    if episode is None:
        return name, ""          # keep wording such as "Tüm Bölümler" intact
    tag = f"S{season:02d}E{episode:02d}" if season is not None else f"{episode}. Bölüm"
    base = SPACE.sub(" ", EMPTY_BRACKETS_RE.sub(" ", base))
    base = REPEAT_SEP_RE.sub(" - ", base).strip(TITLE_STRIP)
    return base, tag


TITLE_SUFFIXES = (" Türkçe Dublaj İzle", " Türkçe Dublaj")


def title_parts(raw_title: str) -> tuple[str, str]:
    """Return (display name, episode tag) for a raw YouTube title."""
    base, tag = split_episode(clean_title(raw_title))
    base = smart_case(base).strip(TITLE_STRIP) or "İsimsiz Yapım"
    return base, tag


def seo_title(raw_title: str, kind: str = "Film") -> str:
    """SEO title <= 60 chars: 'Ad [Bölüm] Türkçe Dublaj İzle' when it fits.

    Truncation never splits a word or a Turkish character, never loses the
    episode tag, and never exceeds MAX_TITLE_CHARS.
    """
    base, tag = title_parts(raw_title)
    tail = f" {tag}" if tag else ""
    if len(base) + len(tail) <= MAX_TITLE_CHARS:
        if "dublaj" not in fold_tr(base):
            for suffix in TITLE_SUFFIXES:
                if len(base) + len(tail) + len(suffix) <= MAX_TITLE_CHARS:
                    return base + tail + suffix
        return base + tail
    room = MAX_TITLE_CHARS - len(tail) - 1
    if room < 8:
        return truncate_words(base + tail, MAX_TITLE_CHARS)
    return truncate_words(base, room) + "…" + tail


# ---------------------------------------------------------------- summary
def _trim_sentence(text: str, limit: int) -> str:
    """Cut at a sentence end inside ``limit`` characters, else at a word (+ ellipsis)."""
    if len(text) <= limit:
        return text
    window = text[: limit + 1]            # a sentence may end exactly at the limit
    idx = max(window.rfind(mark) for mark in (". ", "! ", "? ", "… "))
    if idx >= limit * 0.5:
        return window[: idx + 1]
    cut = text[: limit - 1]               # leave room for the ellipsis
    return cut.rsplit(" ", 1)[0].rstrip(" ,;:-–—") + "…"


def _is_noise_line(line: str) -> bool:
    folded = fold_tr(line)
    if PROMO_RE.search(folded):
        return True
    words = line.split()
    # SEO boilerplate such as "Türkçe Dublaj Full Film İzle"
    if len(words) <= 10 and (DUB_RE.search(folded) or re.search(r"\bizle\b", folded)):
        return True
    # keyword-spam lines: many tiny comma separated fragments
    parts = [part for part in line.split(",") if part.strip()]
    return len(parts) >= 6 and len(words) / len(parts) <= 3


def summary_paragraphs(raw: str) -> list[str]:
    """Cleaned synopsis paragraphs, or [] when there is no usable description."""
    value = sanitize_text(raw)
    value = TAG_RE.sub(" ", value)
    value = URL_RE.sub(" ", value)
    value = EMAIL_RE.sub(" ", value)
    value = HASHTAG_RE.sub(" ", value)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", value):
        lines = []
        for line in block.split("\n"):
            line = SPACE.sub(" ", line).strip(" -–—|•·*_=~\t")
            if not line or TIMESTAMP_RE.match(line + " ") or _is_noise_line(line):
                continue
            lines.append(line)
        if lines:
            paragraphs.append(" ".join(lines))
    text = " ".join(paragraphs)
    if len(text) < MIN_SUMMARY_CHARS or len(text.split()) < 10:
        return []
    if sum(ch.isalpha() for ch in text) / len(text) < 0.6:
        return []
    result, used = [], 0
    for paragraph in paragraphs:
        remaining = MAX_SUMMARY_CHARS - used
        if remaining < 40:
            break
        if len(paragraph) > remaining:
            result.append(_trim_sentence(paragraph, remaining))
            break
        result.append(paragraph)
        used += len(paragraph) + 1
    return result


def clean_summary(raw: str) -> str:
    return " ".join(summary_paragraphs(raw))


# ------------------------------------------------------------ date / ids
def parse_published(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return datetime.fromtimestamp(0, timezone.utc)    # deterministic; sorts last


def extract_video_id(value: str) -> str | None:
    value = html.unescape((value or "").strip())
    if YOUTUBE_ID_RE.fullmatch(value):
        return value
    match = re.search(
        r"(?:[?&]v=|youtu\.be/|youtube(?:-nocookie)?\.com/embed/)([A-Za-z0-9_-]{11})",
        value, re.I,
    )
    return match.group(1) if match else None


def parse_existing() -> list[dict]:
    if not OUTPUT.exists() or OUTPUT.stat().st_size == 0:
        return []
    try:
        root = ET.parse(OUTPUT).getroot()
    except ET.ParseError:
        print("Uyarı: Önceki rss.xml geçersiz; eski kayıtlar içe aktarılamadı.", file=sys.stderr)
        return []
    channel = root.find("channel")
    if channel is None:
        return []
    saved = []
    for item in channel.findall("item"):
        video_id = extract_video_id(item.findtext("guid") or "") or extract_video_id(item.findtext("link") or "")
        if not video_id:
            continue
        saved.append({
            "id": video_id,
            "kind": item.findtext("category") or "Film",   # kind is always the first <category>
            "date": parse_published(item.findtext("pubDate") or ""),
        })
    return saved


# --------------------------------------------------------------- YouTube API
class ApiError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, reason: str = ""):
        super().__init__(message)
        self.status = status
        self.reason = reason


def _redact(text: str) -> str:
    return text.replace(API_KEY, "***") if API_KEY else text


def _error_reason(body: str) -> str:
    try:
        return str(json.loads(body)["error"]["errors"][0]["reason"])
    except (ValueError, KeyError, IndexError, TypeError):
        return ""


def _backoff(attempt: int) -> None:
    sleep(min(2 ** attempt + random.random(), 12))


def api_get(endpoint: str, params: dict) -> dict:
    if not API_KEY:
        raise ApiError("YOUTUBE_API_KEY eksik.")
    query = dict(params)
    query["key"] = API_KEY
    request = Request(
        f"{API_URL}/{endpoint}?{urlencode(query)}",
        headers={"Accept": "application/json", "User-Agent": f"NostaljiFilmDiziRSS/{VERSION}"},
    )
    for attempt in range(MAX_RETRIES + 1):
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", "replace")
            except (OSError, HTTPException):
                body = ""
            reason = _error_reason(body)
            transient = exc.code in RETRYABLE_STATUS or reason in RATE_REASONS
            if transient and reason not in QUOTA_REASONS and attempt < MAX_RETRIES:
                _backoff(attempt)
                continue
            raise ApiError(_redact(f"YouTube API HTTP {exc.code} ({reason or 'bilinmiyor'}): {body[:300]}"),
                           exc.code, reason) from None
        except (URLError, OSError, HTTPException, ValueError) as exc:
            if attempt < MAX_RETRIES:
                _backoff(attempt)
                continue
            raise ApiError(_redact(f"YouTube API bağlantı/yanıt hatası: {type(exc).__name__}: {exc}")) from None
        if not isinstance(payload, dict) or "error" in payload:
            raise ApiError(_redact(f"YouTube API beklenmeyen yanıt: {str(payload)[:300]}"))
        return payload
    raise ApiError("YouTube API isteği tamamlanamadı.")


def search_videos() -> tuple[dict[str, dict], int, int]:
    """Return (candidates, search_calls, failures).

    Candidates are NOT filtered by dub text here: search snippets are truncated,
    so the authoritative check runs later on the full videos.list snippet.
    Quota exhaustion or transient failures end searching gracefully; any other
    API error (bad key, API disabled) is fatal and propagates.
    """
    found: dict[str, dict] = {}
    calls = failures = 0
    for query, kind, order, duration in SEARCHES:
        page_token = None
        for _page in range(MAX_PAGES_PER_QUERY):
            params = {
                "part": "snippet", "type": "video", "q": query,
                "maxResults": MAX_RESULTS_PER_PAGE, "order": order,
                "regionCode": REGION, "relevanceLanguage": "tr", "safeSearch": "moderate",
                "videoEmbeddable": "true", "videoSyndicated": "true", "videoDuration": duration,
            }
            if page_token:
                params["pageToken"] = page_token
            try:
                data = api_get("search", params)
            except ApiError as exc:
                failures += 1
                print(f"Uyarı: arama başarısız ({query!r}): {exc}", file=sys.stderr)
                if exc.reason in QUOTA_REASONS:
                    return found, calls, failures
                if exc.status is None or exc.status in RETRYABLE_STATUS or exc.reason in RATE_REASONS:
                    break
                raise
            calls += 1
            for item in data.get("items", []):
                video_id = (item.get("id") or {}).get("videoId")
                if not video_id or not YOUTUBE_ID_RE.fullmatch(video_id):
                    continue
                candidate = found.setdefault(video_id, {"film_votes": 0, "series_votes": 0})
                candidate["series_votes" if kind == "Dizi" else "film_votes"] += 1
            page_token = data.get("nextPageToken")
            if not page_token:
                break
    print(f"YouTube araması: {calls} search.list çağrısı; yaklaşık {calls * 100} kota birimi.")
    return found, calls, failures


def get_video_details(ids: list[str]) -> dict:
    result = {}
    for start in range(0, len(ids), 50):
        data = api_get("videos", {
            "part": "snippet,contentDetails,status", "id": ",".join(ids[start:start + 50]),
        })
        for item in data.get("items", []):
            result[item["id"]] = item
    return result


# ----------------------------------------------------------------- filters
def is_explicitly_turkish_dubbed(snippet: dict) -> bool:
    """Title match wins. Description counts only inside its first 600 chars and
    only when the title does not announce subtitles instead of dubbing."""
    title = fold_tr(snippet.get("title", ""))
    if DUB_RE.search(title):
        return True
    if SUBTITLE_RE.search(title):
        return False
    return bool(DUB_RE.search(fold_tr(snippet.get("description", ""))[:600]))


def classify_kind(candidate: dict, snippet: dict, old_kind: str | None, duration: int = 0) -> str:
    title = snippet.get("title", "")
    head = f"{title} {(snippet.get('description') or '')[:200]}"
    if SERIES_TITLE_RE.search(fold_tr(title)) or EPISODE_CODE_RE.search(head):
        return "Dizi"
    if duration >= LONG_FILM_SECONDS:
        return "Film"
    film_votes = candidate.get("film_votes", 0)
    series_votes = candidate.get("series_votes", 0)
    if series_votes > film_votes:
        return "Dizi"
    if film_votes > series_votes:
        return "Film"
    if old_kind in ("Film", "Dizi"):
        return old_kind
    return "Film"


def is_region_blocked(content_details: dict, region: str = REGION) -> bool:
    restriction = (content_details or {}).get("regionRestriction") or {}
    if region in (restriction.get("blocked") or []):
        return True
    allowed = restriction.get("allowed")
    return allowed is not None and region not in allowed


def build_video(info: dict, candidate: dict, old_kind: str | None) -> dict | None:
    snippet = info.get("snippet") or {}
    details = info.get("contentDetails") or {}
    status = info.get("status") or {}
    video_id = info.get("id", "")
    if not YOUTUBE_ID_RE.fullmatch(video_id):
        return None
    if snippet.get("liveBroadcastContent", "none") != "none":
        return None
    if not is_explicitly_turkish_dubbed(snippet):
        return None
    if status.get("privacyStatus", "public") != "public" or not status.get("embeddable", False):
        return None
    if status.get("uploadStatus", "processed") != "processed" or is_region_blocked(details):
        return None
    duration = parse_duration(details.get("duration", ""))
    kind = classify_kind(candidate, snippet, old_kind, duration)
    if duration < (FILM_MIN_SECONDS if kind == "Film" else SERIES_MIN_SECONDS):
        return None
    raw_title = snippet.get("title", "")
    name, tag = title_parts(raw_title)
    full_name = clean_title(raw_title)
    if not normalized_title(name) or full_name == "İsimsiz Yapım":
        return None                       # nothing left but dub/quality noise: unusable title
    year = YEAR_RE.search(name)
    # Dedup on the FULL cleaned name plus episode tag: truncated display titles
    # never merge different episodes, and "5. Bölüm" == "Bölüm 5".
    base, key_tag = split_episode(full_name)
    return {
        "id": video_id,
        "title": seo_title(raw_title, kind),
        "name": name,
        "tag": tag,
        "year": year.group(1) if year else "",
        "kind": kind,
        "date": parse_published(snippet.get("publishedAt", "")),
        "summary": snippet.get("description", ""),
        "channel": strip_urls(sanitize_text(snippet.get("channelTitle", ""))),
        "duration": duration,
        "hd": details.get("definition") == "hd",
        "key": normalized_title(base) + (f"|{key_tag}" if key_tag else ""),
        "content": "",
    }


def select_final(videos: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    unique_ids: set[str] = set()
    final = []
    for video in sorted(videos, key=lambda v: (v["date"], v["id"]), reverse=True):
        if video["id"] in unique_ids:
            continue
        unique_ids.add(video["id"])
        key = (video["kind"], video["key"])
        if video["key"] and key in seen:
            continue
        seen.add(key)
        final.append(video)
        if len(final) >= MAX_ITEMS:
            break
    return final


# ------------------------------------------------- HTML (Netflix card)
# Plain literal colours and only simple CSS (no var(), clamp() or positioning), the same
# subset the sister film script uses, so importers that filter inline CSS keep as much of
# the card as possible. "forum" is the previous BoardBlog look (theme variables).
CARD_PALETTE = "netflix"            # "netflix" | "forum"
PALETTES = {
    "netflix": {"C_CARD": "#141414", "C_PLAYER": "#000000", "C_LINE": "#333333", "C_LINE2": "#4D4D4D",
                "C_TEXT": "#FFFFFF", "C_BODY": "#E5E5E5", "C_MUTED": "#B3B3B3",
                "C_GOLD": "#E50914", "C_GREEN": "#46D369"},      # C_GOLD = accent colour
    "forum": {"C_CARD": "var(--page,#19283C)", "C_PLAYER": "#0B1422", "C_LINE": "var(--line,#2A3F5C)",
              "C_LINE2": "var(--line-2,#3C5A82)", "C_TEXT": "var(--ink,#F1F5FA)",
              "C_BODY": "var(--text,#DCE5F0)", "C_MUTED": "var(--muted,#A8B7CC)",
              "C_GOLD": "var(--link,#F5C542)", "C_GREEN": "var(--green,#32C98A)"},
}


def use_palette(name: str) -> None:
    globals().update(PALETTES[name])


use_palette(CARD_PALETTE)
FONT = "system-ui,-apple-system,'Segoe UI',Roboto,'Helvetica Neue',Arial,'Noto Sans',sans-serif"
MONTHS_TR = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
             "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")
IFRAME_ALLOW = ("accelerometer; autoplay; clipboard-write; encrypted-media; "
                "gyroscope; picture-in-picture; web-share")
IFRAME_SANDBOX = ("allow-scripts allow-same-origin allow-presentation "
                  "allow-popups allow-popups-to-escape-sandbox")
# How the player reaches a post:
#   "theme"  - a bare watch URL as plain text. BoardBlog's own script turns it into its
#              responsive ``iframe.BLOG_video_class`` (full width, 16:9), so nothing in
#              the post depends on inline CSS/classes that the forum's importer strips.
#   "iframe" - the self-contained sandboxed iframe (needs a reader that keeps inline CSS).
PLAYER_MODE = "theme"
# The import bot prepends an item's media:thumbnail as a cover image whenever the post has none,
# which duplicates the player. False keeps it out of the feed (the post still carries the video).
ITEM_THUMBNAIL = False


def _esc(text: str) -> str:
    """Escape element text (quotes stay readable: Şahin'in)."""
    return html.escape(text, quote=False)


def thumbnail_url(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def format_date_tr(value: datetime) -> str:
    return f"{value.day} {MONTHS_TR[value.month - 1]} {value.year}"


def _chip(text: str, color: str | None = None, border: str | None = None) -> str:
    return (
        f'<span style="display:inline-block;margin:0 6px 6px 0;padding:1px 9px;'
        f'border:1px solid {border or C_LINE2};border-radius:3px;color:{color or C_MUTED};'
        f'font-size:12px;font-weight:700;letter-spacing:.4px;line-height:1.7;">{_esc(text)}</span>'
    )


# Between chips: zero-size when the card's CSS survives, a plain " · " when an importer strips it
# (otherwise the chips run together as "TÜRKÇE DUBLAJHD1 sa 22 dk").
CHIP_SEP = '<span style="font-size:0;line-height:0;"> · </span>'


def _fact(label: str, value: str) -> str:
    cell = f"padding:9px 0;border:0;border-bottom:1px solid {C_LINE};background:transparent;"
    return (
        f'<tr><td valign="top" width="150" style="{cell}width:150px;padding-right:14px;color:{C_MUTED};font-size:14px;'
        f'white-space:nowrap;"><b style="font-weight:400;">{_esc(label)}</b></td>'
        f'<td valign="top" style="{cell}color:{C_TEXT};font-size:15px;font-weight:600;">{_esc(value)}</td></tr>'
    )


def make_embed(video_id: str, title: str) -> str:
    """Responsive 16:9 sandboxed YouTube privacy-enhanced iframe for Blogger posts.

    * padding-bottom ratio box: works where CSS aspect-ratio is unavailable.
    * Explicit width/height attributes remain if a sanitiser strips inline CSS.
    * Inline margin/border/aspect-ratio resets beat the BoardBlog theme rule
      ``.post-body iframe.BLOG_video_class`` (10px margin, 16/9 ratio, radius),
      which would otherwise push the absolutely positioned player out of its box.
    * The embed ``src`` is the ONLY URL in a post body (no links, no images).
    """
    if not YOUTUBE_ID_RE.fullmatch(video_id or ""):
        raise ValueError("Geçersiz YouTube video kimliği")
    safe_title = html.escape(title, quote=True)
    return (
        f'<div style="position:relative;width:100%;height:0;padding-bottom:56.25%;overflow:hidden;background:{C_PLAYER};">'
        '<iframe class="BLOG_video_class" width="640" height="360" frameborder="0" '
        f'src="https://www.youtube-nocookie.com/embed/{video_id}?rel=0&amp;modestbranding=1&amp;playsinline=1" '
        f'title="{safe_title}" loading="lazy" '
        f'allow="{IFRAME_ALLOW}" sandbox="{IFRAME_SANDBOX}" '
        'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen="allowfullscreen" '
        'style="position:absolute;top:0;left:0;width:100%;height:100%;min-height:0;max-width:100%;'
        f'margin:0;padding:0;border:0;border-radius:0;aspect-ratio:auto;background:{C_PLAYER};"></iframe>'
        '</div>'
    )


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def make_player(video_id: str, title: str) -> str:
    """Player block of a post, according to ``PLAYER_MODE``."""
    if PLAYER_MODE == "iframe":
        return make_embed(video_id, title)
    if not YOUTUBE_ID_RE.fullmatch(video_id or ""):
        raise ValueError("Geçersiz YouTube video kimliği")
    # plain text on its own line: the theme script replaces it with the player
    return (f'<p style="margin:0;padding:12px 0 0;text-indent:20px;color:{C_MUTED};font-size:13px;'
            f'line-height:1.5;word-break:break-all;">{watch_url(video_id)}</p>')


# ----------------------------------------------- facts, lead text, SEO fields
def _name_of(video: dict) -> str:
    name = video.get("name")
    if name:
        return name
    title = video.get("title", "")
    for suffix in TITLE_SUFFIXES:
        if title.endswith(suffix):
            return title[: -len(suffix)]
    return title


def episode_text(tag: str) -> str:
    match = re.fullmatch(r"S(\d{2})E(\d{2,3})", tag or "")
    if match:
        return f"{int(match.group(1))}. sezon {int(match.group(2))}. bölüm"
    return (tag or "").lower()


def _kind_words(video: dict) -> tuple[str, str, str]:
    """(noun, possessive subject for the duration sentence, capitalised noun)."""
    if video.get("kind") == "Dizi":
        if video.get("tag"):
            return "dizi bölümü", "Bölümün", "Dizi bölümü"
        return "dizi", "Dizinin", "Dizi"
    return "film", "Filmin", "Film"


def full_name(video: dict) -> str:
    name = _name_of(video)
    tag = video.get("tag", "")
    return f"{name} {episode_text(tag)}" if tag else name


def _upload_sentence(video: dict) -> str:
    date = format_date_tr(video["date"]) if video.get("date") else ""
    channel = video.get("channel", "")
    if channel and date:
        return f"Video, {date} tarihinde {channel} adlı kanalda yayımlandı."
    if date:
        return f"Video, {date} tarihinde yayımlandı."
    return f"Video, {channel} adlı kanalda yayımlandı." if channel else ""


def lead_text(video: dict) -> str:
    """Factual intro built only from metadata YouTube returned.

    Three phrasings are rotated by a stable hash of the video id, so a page full
    of entries does not read like one template repeated.
    """
    noun, owner, _cap = _kind_words(video)
    name = full_name(video)
    duration = format_duration(video["duration"]) if video.get("duration") else ""
    variant = zlib.crc32((video.get("id") or "").encode("utf-8")) % 3
    if duration:
        first = (
            f"{name}, Türkçe dublajlı sürümüyle izleyebileceğiniz {duration} süreli bir {noun}.",
            f"{name} Türkçe dublajlı olarak bu sayfadan izlenebilir. {owner} süresi {duration}.",
            f"Bu sayfada {name} için Türkçe dublajlı, {duration} uzunluğunda bir {noun} bulunuyor.",
        )[variant]
    else:
        first = f"{name} Türkçe dublajlı olarak bu sayfadan izlenebilir."
    return f"{first} {_upload_sentence(video)}".strip()


def meta_description(video: dict) -> str:
    """Yoast-style meta description (<= 155 chars) that contains the keyphrase."""
    name = full_name(video)
    head = f"{name} Türkçe dublaj izle."
    if len(head) > MAX_META_CHARS - 45:
        head = truncate_words(name, MAX_META_CHARS - 45 - 20) + " Türkçe dublaj izle."
    room = MAX_META_CHARS - len(head) - 1
    paragraphs = summary_paragraphs(video.get("summary") or "")
    if paragraphs:
        tail = paragraphs[0]
    else:
        _noun, _owner, cap = _kind_words(video)
        bits = []
        if video.get("duration"):
            bits.append(f"{cap} süresi {format_duration(video['duration'])}")
        if video.get("hd"):
            bits.append("HD görüntü")
        tail = ", ".join(bits) + "." if bits else ""
        if video.get("channel") and tail:
            tail += f" Yayıncı: {video['channel']}."
    if tail and room >= 40:
        return f"{head} {_trim_sentence(tail, room)}"
    return head


def keyword_list(video: dict) -> list[str]:
    """Focus keyphrase first, then a few natural search phrases (all lower case)."""
    name = _name_of(video)
    plain = SPACE.sub(" ", YEAR_RE.sub(" ", name)).strip(TITLE_STRIP) or name
    noun = "dizi" if video.get("kind") == "Dizi" else "film"
    focus = lower_tr(plain)
    phrases = [f"{focus} türkçe dublaj", f"{focus} izle"]
    if video.get("tag"):
        phrases.append(f"{focus} {episode_text(video['tag'])} izle")
    elif video.get("year"):
        phrases.append(f"{focus} {video['year']}")
    phrases += [f"{focus} türkçe dublaj izle", f"türkçe dublaj {noun} izle", f"{noun} izle"]
    return list(dict.fromkeys(phrases))[:6]


def render_content(video: dict) -> str:
    kind = video["kind"] if video.get("kind") in KIND_LABEL else "Film"
    name = _name_of(video)
    tag = video.get("tag", "")
    heading = f"{name} {tag}" if tag else name
    shown = full_name(video)
    chips = [_chip("TÜRKÇE DUBLAJ", C_GOLD, C_GOLD)]
    if video.get("hd"):
        chips.append(_chip("HD", C_GREEN, C_GREEN))
    if video.get("duration"):
        chips.append(_chip(format_duration(video["duration"])))
    if video.get("year"):
        chips.append(_chip(str(video["year"])))
    parts = [
        f'<div style="box-sizing:border-box;width:100%;max-width:920px;margin:16px auto;'
        f'background:{C_CARD};color:{C_TEXT};border:1px solid {C_LINE};border-top:3px solid {C_GOLD};'
        f'border-radius:8px;overflow:hidden;font-family:{FONT};line-height:1.6;">',
        make_player(video["id"], video["title"]),
        '<div style="padding:20px 20px 22px;">',
        f'<div style="margin:0 0 6px;color:{C_GOLD};font-size:12px;font-weight:700;'
        f'letter-spacing:2px;">{KIND_LABEL[kind]}</div>',
        f'<h2 style="margin:0 0 12px;padding:0;border:0;color:{C_TEXT};font-size:26px;'
        f'line-height:1.25;font-weight:700;">{_esc(heading)}</h2>',
        f'<div style="margin:0 0 10px;">{CHIP_SEP.join(chips)}</div>',
        f'<blockquote style="margin:0 0 16px;padding:12px 16px;background:#1F1F1F;border:0;'
        f'border-left:4px solid {C_GOLD};border-radius:0;">'
        f'<p style="margin:0;color:{C_BODY};font-size:15px;line-height:1.7;">{_esc(lead_text(video))}</p></blockquote>',
    ]
    paragraphs = summary_paragraphs(video.get("summary") or "")
    if paragraphs:
        short = truncate_words(shown, 50)
        parts.append(
            f'<h3 style="margin:18px 0 8px;color:{C_TEXT};font-size:17px;font-weight:700;">'
            f'{_esc(short)} Özeti</h3>'
        )
        parts.extend(
            f'<p style="margin:0 0 10px;color:{C_BODY};font-size:15px;">{_esc(p)}</p>'
            for p in paragraphs
        )
    noun, _owner, cap = _kind_words(video)
    facts = [_fact("Tür", cap), _fact("Ses", "Türkçe dublaj")]
    if tag:
        facts.append(_fact("Bölüm", episode_text(tag)))
    if video.get("duration"):
        facts.append(_fact("Süre", format_duration(video["duration"])))
    if video.get("hd"):
        facts.append(_fact("Görüntü", "HD"))
    if video.get("year"):
        facts.append(_fact("Yapım yılı", str(video["year"])))
    if video.get("date"):
        facts.append(_fact("Yüklenme tarihi", format_date_tr(video["date"])))
    if video.get("channel"):
        facts.append(_fact("Kanal", video["channel"]))
    parts.append(
        f'<h3 style="margin:20px 0 8px;color:{C_TEXT};font-size:17px;font-weight:700;">Video Bilgileri</h3>'
        '<table border="0" cellpadding="0" cellspacing="0" style="display:table;width:100%;border:0;border-collapse:collapse;">'
        f'<tbody>{"".join(facts)}</tbody></table>'
    )
    parts.append('</div></div>')
    return "".join(parts)


# ----------------------------------------------------------------- RSS output
def build_feed_xml(videos: list[dict]) -> str:
    items = videos[:MAX_ITEMS]
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Nostalji Arşivi | Film ve Dizi"
    ET.SubElement(channel, "link").text = SITE_URL
    ET.SubElement(channel, "description").text = (
        "Tüm dönemlerden, başlığında veya açıklamasında Türkçe dublaj ibaresi bulunan "
        "film ve dizi videoları. Her kayıtta varsa özet ve duyarlı video oynatıcı bulunur."
    )
    ET.SubElement(channel, "language").text = "tr-TR"
    # Deterministic: unchanged content => identical file => no empty commits.
    newest = max((v["date"] for v in items), default=datetime.fromtimestamp(0, timezone.utc))
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(newest)
    ET.SubElement(channel, "generator").text = f"Nostalji Film ve Dizi RSS {VERSION}"
    ET.SubElement(channel, f"{{{ATOM_NS}}}link", {
        "href": FEED_URL, "rel": "self", "type": "application/rss+xml",
    })
    ET.SubElement(channel, "ttl").text = "720"
    for video in items:
        body = video.get("content") or render_content(video)
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = clean_xml_text(video["title"])[:MAX_TITLE_CHARS]
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = video["id"]
        ET.SubElement(item, "pubDate").text = format_datetime(video["date"])
        ET.SubElement(item, "category").text = video["kind"]          # must stay first
        ET.SubElement(item, "category").text = "Türkçe Dublaj"
        # Full HTML in both: Blogger-style importers read <description>,
        # RSS readers prefer <content:encoded>.
        ET.SubElement(item, "description").text = body
        ET.SubElement(item, f"{{{CONTENT_NS}}}encoded").text = body
        # SEO fields (Media RSS): meta description, keyphrase + keywords, poster.
        ET.SubElement(item, f"{{{MEDIA_NS}}}description", {"type": "plain"}).text = \
            clean_xml_text(meta_description(video))
        ET.SubElement(item, f"{{{MEDIA_NS}}}keywords").text = \
            clean_xml_text(", ".join(keyword_list(video)))
        if ITEM_THUMBNAIL:
            ET.SubElement(item, f"{{{MEDIA_NS}}}thumbnail", {
                "url": thumbnail_url(video["id"]), "width": "480", "height": "360",
            })
    ET.indent(rss, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(rss, encoding="unicode") + "\n"


def validate_feed(path: Path, expected_items: int) -> None:
    """Strict post-write check; raises ValueError on anything suspicious."""
    raw = path.read_bytes()
    text = raw.decode("utf-8")                      # strict: raises on bad bytes
    if "\ufffd" in text:
        raise ValueError("Dosyada geçersiz karakter (U+FFFD) var.")
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if root.tag != "rss" or channel is None or not channel.findtext("link", "").startswith("https://"):
        raise ValueError("RSS kanal yapısı geçersiz.")
    items = channel.findall("item")
    if len(items) != expected_items:
        raise ValueError(f"Kayıt sayısı uyuşmuyor: {len(items)} != {expected_items}")
    guids = [item.findtext("guid") or "" for item in items]
    if len(set(guids)) != len(guids):
        raise ValueError("Yinelenen GUID var.")
    for item, guid in zip(items, guids):
        title = item.findtext("title") or ""
        if not title or len(title) > MAX_TITLE_CHARS:
            raise ValueError(f"Başlık uzunluğu geçersiz ({len(title)}): {title!r}")
        meta = item.findtext(f"{{{MEDIA_NS}}}description") or ""
        if not meta or len(meta) > MAX_META_CHARS:
            raise ValueError(f"{guid}: meta açıklama uzunluğu geçersiz ({len(meta)}).")
        if not (item.findtext(f"{{{MEDIA_NS}}}keywords") or "").strip():
            raise ValueError(f"{guid}: anahtar kelime eksik.")
        for field in ("description", f"{{{CONTENT_NS}}}encoded"):
            body = item.findtext(field) or ""
            themed = PLAYER_MODE != "iframe"
            if themed:
                player_ok = body.count("<iframe") == 0 and body.count(watch_url(guid)) == 1
            else:
                player_ok = body.count("<iframe") == 1 and f"youtube-nocookie.com/embed/{guid}" in body
            if not player_ok:
                raise ValueError(f"{guid}: oynatıcı eksik veya hatalı.")
            if "<a " in body or "<script" in body or "javascript:" in body.lower():
                raise ValueError(f"{guid}: gövdede yasak öğe var.")
            urls = re.findall(r"https?://[^\"'\s<>]+", body)
            expected = watch_url(guid) if themed else None
            if len(urls) != 1 or body.count("://") != 1 or \
                    (urls[0] != expected if themed
                     else not urls[0].startswith("https://www.youtube-nocookie.com/embed/")):
                raise ValueError(f"{guid}: gövdede beklenmeyen URL var.")
            text_only = re.sub(r"<[^>]*>", " ", body)        # visible text, attributes excluded
            if themed:
                text_only = text_only.replace(expected, " ")  # the one allowed, script-converted URL
            if URL_RE.search(text_only) or "://" in text_only or "www." in text_only.lower():
                raise ValueError(f"{guid}: görünen metinde adres var.")


def write_feed(videos: list[dict]) -> None:
    items = videos[:MAX_ITEMS]
    temp = OUTPUT.with_suffix(".xml.tmp")
    try:
        temp.write_text(build_feed_xml(items), encoding="utf-8", newline="\n")
        validate_feed(temp, len(items))
        temp.replace(OUTPUT)
    finally:
        if temp.exists():
            temp.unlink()


# ------------------------------------------------------------------------ main
def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    if not API_KEY:
        print("YOUTUBE_API_KEY eksik. GitHub Secrets bölümüne API anahtarını ekleyin.", file=sys.stderr)
        return 2
    if not SITE_URL.startswith("https://"):
        print("RSS_SITE_URL https:// ile başlamalı.", file=sys.stderr)
        return 2

    old = parse_existing()
    old_kinds = {entry["id"]: entry["kind"] for entry in old}
    try:
        found, _calls, failures = search_videos()
        all_ids = list(dict.fromkeys(list(found) + [entry["id"] for entry in old]))
        if not all_ids:
            print("Aday video yok; mevcut rss.xml korundu.", file=sys.stderr if failures else sys.stdout)
            return 1 if failures else 0
        details = get_video_details(all_ids)
    except ApiError as exc:
        print(f"RSS güncellenmedi; mevcut rss.xml korundu. Ayrıntı: {exc}", file=sys.stderr)
        return 1

    videos = []
    for video_id in all_ids:
        info = details.get(video_id)
        if info:
            video = build_video(info, found.get(video_id, {}), old_kinds.get(video_id))
            if video:
                videos.append(video)
    final = select_final(videos)

    if not final:
        print("Uygun video bulunamadı; mevcut rss.xml korundu.")
        return 1 if failures else 0
    try:
        write_feed(final)
    except (ValueError, OSError, ET.ParseError) as exc:
        print(f"RSS yazılamadı; mevcut rss.xml korundu. Hata: {exc}", file=sys.stderr)
        return 1
    films = sum(1 for entry in final if entry["kind"] == "Film")
    print(f"RSS başarıyla doğrulandı ve güncellendi: {len(final)} kayıt "
          f"({films} film, {len(final) - films} dizi). Başlık sınırı: {MAX_TITLE_CHARS} karakter."
          + (f" Uyarı: {failures} arama isteği başarısız oldu." if failures else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
