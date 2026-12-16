import io
import tempfile
import unicodedata
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
import xml.etree.ElementTree as ET

import generate_rss as rss

LONG_SYNOPSIS = (
    "Bu film, yıllar sonra yeniden karşılaşan iki insanın hikâyesini anlatıyor. "
    "Karakterler geçmişleriyle yüzleşirken beklenmedik olaylar yaşanır."
)


def make_video(**over):
    video = {
        "id": "abcdefghijk", "title": "Çağrı Şahin'in Öyküsü Türkçe Dublaj İzle", "kind": "Film",
        "date": datetime(2026, 12, 15, tzinfo=timezone.utc), "summary": LONG_SYNOPSIS,
        "channel": "Nostalji Sineması", "duration": 6120, "hd": True, "key": "x", "content": "",
    }
    video.update(over)
    return video


class TitleTests(unittest.TestCase):
    def test_limit_never_exceeded_and_turkish_preserved(self):
        for raw in [
            "Çağrı Şahin'in Öyküsü – Türkçe Dublaj Full Film 1080p",
            "Ş" * 200, "Çok Uzun Bir Film Adı " * 10, "ğüşiöçİĞÜŞÖÇ " * 12,
            "Dizi Adı Çok Uzun Bir İsim Taşıyor Burada Gerçekten 12. Bölüm Türkçe Dublaj",
        ]:
            title = rss.seo_title(raw, "Film")
            self.assertLessEqual(len(title), 60, title)
            self.assertNotIn("\ufffd", title)
            self.assertEqual(title, unicodedata.normalize("NFC", title))
        t = rss.seo_title("Çağrı Şahin'in Öyküsü – Türkçe Dublaj Full Film 1080p")
        self.assertTrue(all(ch in t for ch in "ÇğıÖŞü"))
        self.assertNotIn("1080p", t)

    def test_seo_suffix_added_when_it_fits(self):
        self.assertEqual(rss.seo_title("Titanic (1997)"), "Titanic (1997) Türkçe Dublaj İzle")

    def test_episode_tag_survives_truncation(self):
        title = rss.seo_title("Çok Uzun Bir Dizi Adı Burada Yer Alıyor Gerçekten 12. Bölüm Türkçe Dublaj", "Dizi")
        self.assertLessEqual(len(title), 60)
        self.assertTrue(title.endswith("12. Bölüm"), title)

    def test_season_episode_code(self):
        self.assertEqual(rss.seo_title("Dizi Adı 2. Sezon 5. Bölüm Türkçe Dublaj", "Dizi"),
                         "Dizi Adı S02E05 Türkçe Dublaj İzle")
        self.assertIn("S01E07", rss.seo_title("Show S01E07 Türkçe Dublaj", "Dizi"))

    def test_trailing_full_removed_but_not_real_titles(self):
        self.assertEqual(rss.clean_title("Dizi Adı 5. Bölüm Full"), "Dizi Adı 5. Bölüm")
        self.assertEqual(rss.clean_title("Full Metal Jacket"), "Full Metal Jacket")

    def test_nfd_input_is_normalised(self):
        nfd = unicodedata.normalize("NFD", "Çağrı Şahin Öyküsü")
        self.assertEqual(rss.clean_title(nfd), "Çağrı Şahin Öyküsü")

    def test_emoji_and_zero_width_removed(self):
        self.assertEqual(rss.clean_title("Film 🎬 Adı\u200b Türkçe Dublaj"), "Film Adı")

    def test_all_caps_turkish_and_english(self):
        self.assertEqual(rss.smart_case("KURTLAR VADİSİ IŞIK"), "Kurtlar Vadisi Işık")
        self.assertEqual(rss.smart_case("TITANIC II"), "Titanic II")
        self.assertEqual(rss.clean_title("FİLM ADI TÜRKÇE DUBLAJLI FULL HD"), "FİLM ADI")

    def test_bracket_noise_is_whole_word_only(self):
        self.assertIn("Dubois", rss.clean_title("Film (Dubois Story) 2019"))
        self.assertNotIn("1080p", rss.clean_title("Film [1080p]"))

    def test_dedup_key_uses_full_name_not_truncated_title(self):
        base = "Çok Uzun Bir Dizi Adı Burada Yer Alıyor Gerçekten "
        a = rss.build_video(_info("aaaaaaaaaaa", base + "12. Bölüm Türkçe Dublaj"), {}, None)
        b = rss.build_video(_info("bbbbbbbbbbb", base + "13. Bölüm Türkçe Dublaj"), {}, None)
        self.assertNotEqual(a["key"], b["key"])
        self.assertEqual(len(rss.select_final([a, b])), 2)


def _info(video_id, title, desc="", duration="PT1H5M", **status):
    return {
        "id": video_id,
        "snippet": {"title": title, "description": desc, "publishedAt": "2026-12-01T10:00:00Z",
                    "channelTitle": "Kanal", "liveBroadcastContent": "none"},
        "contentDetails": {"duration": duration, "definition": "hd"},
        "status": {"embeddable": True, "privacyStatus": "public", "uploadStatus": "processed", **status},
    }


class FilterTests(unittest.TestCase):
    def test_dub_filter(self):
        ok = rss.is_explicitly_turkish_dubbed
        self.assertTrue(ok({"title": "Film Türkçe Dublaj", "description": ""}))
        self.assertTrue(ok({"title": "FİLM TÜRKÇE DUBLAJLI", "description": ""}))
        self.assertTrue(ok({"title": "Film", "description": "Türkçe seslendirme"}))
        self.assertFalse(ok({"title": "Film Türkçe Altyazılı", "description": ""}))
        self.assertFalse(ok({"title": "Film", "description": "Original audio with subtitles"}))
        self.assertFalse(ok({"title": "Film Türkçe Altyazılı", "description": "Türkçe dublaj filmler için abone ol"}))
        self.assertFalse(ok({"title": "Film", "description": "x" * 700 + " Türkçe dublaj"}))

    def test_film_with_series_words_in_description_stays_film(self):
        snippet = {"title": "Tam Film", "description": "Bu bölümde kahramanımız... dizi gibi"}
        self.assertEqual(rss.classify_kind({"film_votes": 2, "series_votes": 0}, snippet, None), "Film")

    def test_series_classification(self):
        c = {"film_votes": 3, "series_votes": 1}
        self.assertEqual(rss.classify_kind(c, {"title": "Dizi 2. Bölüm"}, "Film"), "Dizi")
        self.assertEqual(rss.classify_kind(c, {"title": "Tam Film"}, None), "Film")
        self.assertEqual(rss.classify_kind({"film_votes": 0, "series_votes": 2}, {"title": "X"}, None, 90 * 60), "Film")
        self.assertEqual(rss.classify_kind({}, {"title": "Show S02E03"}, None), "Dizi")

    def test_unusable_videos_rejected(self):
        title = "Film Türkçe Dublaj"
        self.assertIsNotNone(rss.build_video(_info("aaaaaaaaaaa", title, duration="PT1H30M"), {}, None))
        self.assertIsNone(rss.build_video(_info("aaaaaaaaaaa", title, duration="PT5M"), {}, None))
        self.assertIsNone(rss.build_video(_info("aaaaaaaaaaa", title, duration="PT59M"), {}, None))
        self.assertIsNotNone(rss.build_video(_info("aaaaaaaaaaa", title, duration="PT1H"), {}, None))
        series = "Dizi Adı 3. Bölüm Türkçe Dublaj"
        self.assertIsNone(rss.build_video(_info("bbbbbbbbbbb", series, duration="PT45M"), {}, None))
        self.assertIsNotNone(rss.build_video(_info("bbbbbbbbbbb", series, duration="PT1H10M"), {}, None))
        self.assertIsNone(rss.build_video(_info("aaaaaaaaaaa", title, duration="PT1H30M", embeddable=False), {}, None))
        self.assertIsNone(rss.build_video(_info("aaaaaaaaaaa", title, duration="PT1H30M", privacyStatus="private"), {}, None))
        live = _info("aaaaaaaaaaa", title, duration="PT1H30M")
        live["snippet"]["liveBroadcastContent"] = "live"
        self.assertIsNone(rss.build_video(live, {}, None))
        blocked = _info("aaaaaaaaaaa", title, duration="PT1H30M")
        blocked["contentDetails"]["regionRestriction"] = {"blocked": ["TR"]}
        self.assertIsNone(rss.build_video(blocked, {}, None))
        allowed = _info("aaaaaaaaaaa", title, duration="PT1H30M")
        allowed["contentDetails"]["regionRestriction"] = {"allowed": ["US"]}
        self.assertIsNone(rss.build_video(allowed, {}, None))

    def test_duration(self):
        self.assertEqual(rss.parse_duration("PT1H32M8S"), 5528)
        self.assertEqual(rss.parse_duration("PT42M"), 2520)
        self.assertEqual(rss.parse_duration("invalid"), 0)
        self.assertEqual(rss.format_duration(6120), "1 sa 42 dk")
        self.assertEqual(rss.format_duration(2700), "45 dk")


class SummaryTests(unittest.TestCase):
    def test_last_word_is_kept(self):
        text = rss.clean_summary("Birinci paragraf yeterince uzun bir hikaye anlatıyor burada.\n\n"
                                 "İkinci paragraf oyuncular ve yönetmen bilgisi içeriyor burada.")
        self.assertTrue(text.endswith("burada."))

    def test_urls_promos_and_domains_removed(self):
        cleaned = rss.clean_summary(LONG_SYNOPSIS + " https://example.com/tanitim t.me/kanal example.com/yol\n"
                                    "Abone ol ve bildirimleri aç\nInstagram: x\n00:00 Giriş")
        for bad in ("https://", "Abone", "t.me", "example.com", "Instagram", "00:00"):
            self.assertNotIn(bad, cleaned)
        self.assertIn("iki insanın hikâyesini", cleaned)

    def test_tld_boundary_not_mangled(self):
        self.assertEqual(rss.URL_RE.sub(" ", "example.community sitesi").strip(), "example.community sitesi")

    def test_paragraphs_and_limits(self):
        first = "Kahraman uzun bir yolculuğa çıkar ve yolda eski dostlarıyla karşılaşır. " * 2
        second = "Yönetmen ve oyuncular hakkında bilgiler bu bölümde yer almaktadır. " * 2
        self.assertEqual(len(rss.summary_paragraphs(first + "\n\n" + second)), 2)
        huge = rss.clean_summary(("Cümle sonu burada geliyor. " * 200))
        self.assertLessEqual(len(huge), rss.MAX_SUMMARY_CHARS)
        self.assertTrue(huge.endswith("."))

    def test_short_or_garbage_dropped(self):
        self.assertEqual(rss.clean_summary("Kısa"), "")
        self.assertEqual(rss.clean_summary("#a #b #c " + "1234 5678 " * 20), "")


class RenderTests(unittest.TestCase):
    def test_netflix_card_structure(self):
        body = rss.render_content(make_video())
        self.assertIn("#141414", body)      # Netflix-style dark card
        self.assertIn("#E50914", body)      # accent red
        self.assertNotIn("Netflix", body)   # the brand name itself never appears in a post
        self.assertIn("FİLM", body)
        self.assertIn("TÜRKÇE DUBLAJ", body)
        self.assertIn("1 sa 42 dk", body)
        self.assertIn("Özet", body)
        self.assertEqual(body.count("<iframe"), 0)   # the theme script builds the player
        self.assertEqual(body.count("://"), 1)      # the watch URL is the only address
        self.assertIn(">https://www.youtube.com/watch?v=abcdefghijk</p>", body)
        self.assertNotIn("<a ", body)
        self.assertEqual(rss.render_content(make_video(kind="Dizi")).count("DİZİ"), 1)

    def test_no_summary_section_without_description(self):
        self.assertNotIn("Özet", rss.render_content(make_video(summary="kısa")))

    def test_html_is_escaped(self):
        body = rss.render_content(make_video(title='"><script>x</script>', channel="<b>k</b>"))
        self.assertNotIn("<script>", body)
        self.assertNotIn("<b>k</b>", body)

    def test_embed_rejects_invalid_video_id(self):
        with self.assertRaises(ValueError):
            rss.make_embed("not-a-video-id", "Test")


class FeedTests(unittest.TestCase):
    def _write(self, videos):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(rss, "OUTPUT", Path(tmp.name) / "rss.xml")
        patcher.start()
        self.addCleanup(patcher.stop)
        rss.write_feed(videos)
        return rss.OUTPUT

    def test_feed_is_valid_utf8_with_turkish_chars(self):
        path = self._write([make_video()])
        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b'<?xml version="1.0" encoding="UTF-8"?>'))
        text = raw.decode("utf-8")
        self.assertIn("Çağrı Şahin'in Öyküsü", text)
        channel = ET.fromstring(raw).find("channel")
        self.assertIsNotNone(channel.find("link"))
        item = channel.find("item")
        self.assertIsNone(item.find("link"))
        self.assertEqual([c.text for c in item.findall("category")], ["Film", "Türkçe Dublaj"])
        self.assertEqual(item.findtext("description"), item.findtext(f"{{{rss.CONTENT_NS}}}encoded"))
        self.assertIn("https://www.youtube.com/watch?v=abcdefghijk", item.findtext("description"))
        self.assertLessEqual(len(item.findtext("title")), 60)

    def test_output_is_deterministic(self):
        first = rss.build_feed_xml([make_video()])
        self.assertEqual(first, rss.build_feed_xml([make_video()]))

    def test_validator_rejects_bad_feed(self):
        path = self._write([make_video()])
        broken = path.read_text(encoding="utf-8").replace("https://www.youtube.com/watch?v=abcdefghijk", "x")
        path.write_text(broken, encoding="utf-8")
        with self.assertRaises(ValueError):
            rss.validate_feed(path, 1)

    def test_failed_validation_keeps_previous_file(self):
        path = self._write([make_video()])
        before = path.read_bytes()
        with patch.object(rss, "validate_feed", side_effect=ValueError("bozuk")):
            with self.assertRaises(ValueError):
                rss.write_feed([make_video(id="zzzzzzzzzzz")])
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(path.with_suffix(".xml.tmp").exists())

    def test_existing_feed_migrates_url_guid_to_video_id(self):
        xml = """<?xml version='1.0' encoding='utf-8'?><rss version='2.0'><channel><item>
        <title>Eski Film</title><guid isPermaLink='true'>https://www.youtube.com/watch?v=AbCdEfGhI12</guid>
        <link>https://www.youtube.com/watch?v=AbCdEfGhI12</link><category>Dizi</category>
        <pubDate>Tue, 15 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>"""
        with tempfile.TemporaryDirectory() as tmp, patch.object(rss, "OUTPUT", Path(tmp) / "rss.xml"):
            rss.OUTPUT.write_text(xml, encoding="utf-8")
            saved = rss.parse_existing()
            self.assertEqual([(s["id"], s["kind"]) for s in saved], [("AbCdEfGhI12", "Dizi")])

    def test_theme_mode_validator_rejects_extra_iframe_or_foreign_url(self):
        path = self._write([make_video()])
        good = path.read_text(encoding="utf-8")
        for bad in (good.replace("&lt;/p&gt;", "&lt;/p&gt;&lt;iframe src=\"x\"&gt;&lt;/iframe&gt;", 1),
                    good.replace("https://www.youtube.com/watch?v=abcdefghijk",
                                 "https://evil.example/watch?v=abcdefghijk", 1)):
            path.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                rss.validate_feed(path, 1)

    def test_iframe_mode_still_works_and_validates(self):
        with patch.object(rss, "PLAYER_MODE", "iframe"):
            body = rss.render_content(make_video())
            self.assertEqual(body.count("<iframe"), 1)
            self.assertEqual(body.count("://"), 1)
            self.assertIn("padding-bottom:56.25%", body)
            path = self._write([make_video()])
            rss.validate_feed(path, 1)

    def test_feed_roundtrips_through_parse_existing(self):
        path = self._write([make_video(kind="Dizi")])
        with patch.object(rss, "OUTPUT", path):
            self.assertEqual(rss.parse_existing()[0]["kind"], "Dizi")

    def test_bare_or_odd_scheme_never_leaves_stray_url_marker(self):
        """Run 134180778921: a lone "https://" in a description made the validator abort."""
        for junk in ("Kaynak https://\nSon", "ftp://x.y/z", "hxxp://evil", "https ://site",
                     "foohttps://x.com/a", "rtmp://a/b", "Kaynak:https://x.com", "http:// "):
            summary = rss.clean_summary(LONG_SYNOPSIS + " " + junk + " Devam eder.")
            self.assertNotIn("://", summary, junk)
            self.assertIn("Karakterler", summary)
            video = make_video(summary=LONG_SYNOPSIS + "\n" + junk,
                               title=rss.seo_title("Kayıp Şehir " + junk + " Türkçe Dublaj", "Film"),
                               channel=rss.strip_urls("Kanal " + junk))
            self.assertNotIn("://", video["title"] + video["channel"], junk)
            self._write([video])          # validate_feed must accept it (raised before the fix)

    def test_plain_colons_and_times_survive_url_cleanup(self):
        text = LONG_SYNOPSIS + " Saat 10:30 başlar, oran 3:2. Ahmet: Merhaba."
        self.assertIn("10:30", rss.clean_summary(text))
        self.assertIn("Ahmet: Merhaba.", rss.clean_summary(text))


class ApiTests(unittest.TestCase):
    def test_quota_error_stops_search_gracefully(self):
        body = b'{"error":{"errors":[{"reason":"quotaExceeded"}]}}'
        err = HTTPError("u", 403, "Forbidden", {}, io.BytesIO(body))
        with patch.object(rss, "API_KEY", "k"), patch.object(rss, "urlopen", side_effect=err):
            found, calls, failures = rss.search_videos()
        self.assertEqual((found, calls, failures), ({}, 0, 1))

    def test_invalid_key_is_fatal_and_key_is_redacted(self):
        body = b'{"error":{"errors":[{"reason":"keyInvalid"}]}}'
        err = HTTPError("u", 400, "Bad", {}, io.BytesIO(body))
        with patch.object(rss, "API_KEY", "SECRETKEY"), patch.object(rss, "urlopen", side_effect=err):
            with self.assertRaises(rss.ApiError) as ctx:
                rss.search_videos()
        self.assertNotIn("SECRETKEY", str(ctx.exception))

    def test_transient_errors_are_retried(self):
        calls = {"n": 0}

        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def fake(*a, **k):
            calls["n"] += 1
            if calls["n"] < 3:
                raise ConnectionResetError("reset")
            return Resp(b'{"items": []}')

        with patch.object(rss, "API_KEY", "k"), patch.object(rss, "urlopen", side_effect=fake), \
                patch.object(rss, "sleep", lambda s: None):
            self.assertEqual(rss.api_get("videos", {}), {"items": []})
        self.assertEqual(calls["n"], 3)


class EndToEndTests(unittest.TestCase):
    def test_main_with_mocked_youtube(self):
        def fake_api(endpoint, params):
            if endpoint == "search":
                return {"items": [{"id": {"videoId": "aaaaaaaaaaa"}}, {"id": {"videoId": "bbbbbbbbbbb"}},
                                  {"id": {"videoId": "ccccccccccc"}}]}
            return {"items": [
                _info("aaaaaaaaaaa", "ESKİ KLASİK FİLM 🎬 TÜRKÇE DUBLAJ FULL HD", LONG_SYNOPSIS, "PT1H35M"),
                _info("bbbbbbbbbbb", "Yabancı Dizi 3. Bölüm Türkçe Dublaj", LONG_SYNOPSIS, "PT1H2M"),
                _info("ccccccccccc", "Altyazılı Film", "", "PT1H35M"),
            ]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(rss, "OUTPUT", Path(tmp) / "rss.xml"), \
                patch.object(rss, "API_KEY", "k"), patch.object(rss, "api_get", fake_api):
            self.assertEqual(rss.main(), 0)
            items = ET.parse(rss.OUTPUT).getroot().find("channel").findall("item")
            self.assertEqual(len(items), 2)
            self.assertEqual({i.findtext("category") for i in items}, {"Film", "Dizi"})
            self.assertTrue(all(len(i.findtext("title")) <= 60 for i in items))


class RegressionTests(unittest.TestCase):
    """Bugs found while reviewing v6 against the BoardBlog theme."""

    def test_iframe_resets_theme_margin_and_is_sandboxed(self):
        embed = rss.make_embed("abcdefghijk", "Test")
        # theme rule ".post-body iframe.BLOG_video_class{margin:10px 0;aspect-ratio:16/9}"
        for needle in ("margin:0;", "aspect-ratio:auto", "border-radius:0", "position:absolute", "sandbox=",
                       'loading="lazy"', 'class="BLOG_video_class"', "youtube-nocookie.com/embed/abcdefghijk",
                       'referrerpolicy="strict-origin-when-cross-origin"'):
            self.assertIn(needle, embed)

    def test_roman_numerals_only_when_valid(self):
        self.assertEqual(rss.smart_case("CIVIL WAR LIVI"), "Civil War Livi")
        self.assertEqual(rss.smart_case("ROCKY III"), "Rocky III")
        self.assertEqual(rss.smart_case("SPIDER-MAN"), "Spider-Man")

    def test_plot_sentences_are_not_taken_for_promo(self):
        text = "Dedektif şüpheliyi takip eder ve iş birliği yaparak olayı çözmeye çalışır, sonunda gerçek ortaya çıkar."
        self.assertEqual(rss.clean_summary(text), text)
        self.assertEqual(rss.clean_summary(LONG_SYNOPSIS + "\nKanalımıza abone ol, bizi takip edin"), LONG_SYNOPSIS)

    def test_short_links_and_seo_boilerplate_removed(self):
        cleaned = rss.clean_summary(LONG_SYNOPSIS + " youtu.be/abc bit.ly/x goo.gl/y\nTürkçe Dublaj Full Film İzle\n"
                                    "film, dizi, izle, hd, full, dublaj, türkçe, sinema")
        for bad in ("youtu.be", "bit.ly", "goo.gl", "Full Film", "sinema"):
            self.assertNotIn(bad, cleaned)

    def test_summary_trim_never_exceeds_limit(self):
        for text in ("kelime " * 400, "Uzun cümle burada devam ediyor. " * 80, "x" * 5000):
            self.assertLessEqual(len(rss._trim_sentence(text, 300)), 300)

    def test_dedup_key_ignores_episode_wording_order(self):
        a = rss.build_video(_info("aaaaaaaaaaa", "Dizi Adı 5. Bölüm Türkçe Dublaj"), {}, None)
        b = rss.build_video(_info("bbbbbbbbbbb", "Dizi Adı Bölüm 5 Türkçe Dublaj"), {}, None)
        self.assertEqual(a["key"], b["key"])
        self.assertEqual(len(rss.select_final([a, b])), 1)

    def test_nameless_title_is_skipped(self):
        self.assertIsNone(rss.build_video(_info("aaaaaaaaaaa", "Türkçe Dublaj Full Film HD", duration="PT1H30M"), {}, None))

    def test_uppercase_ascii_series_words(self):
        self.assertEqual(rss.classify_kind({}, {"title": "DIZI ADI 5. BOLUM"}, None), "Dizi")

    def test_duration_with_days(self):
        self.assertEqual(rss.parse_duration("P1DT1H"), 90000)
        self.assertEqual(rss.parse_duration("P0D"), 0)

    def test_search_uses_server_side_filters(self):
        seen = []

        def fake(endpoint, params):
            seen.append(params)
            return {"items": []}
        with patch.object(rss, "API_KEY", "k"), patch.object(rss, "api_get", fake):
            rss.search_videos()
        self.assertEqual(len(seen), len(rss.SEARCHES) * 1)
        self.assertTrue(all(p["videoEmbeddable"] == "true" and p["videoSyndicated"] == "true" for p in seen))
        self.assertEqual({p["videoDuration"] for p in seen}, {"long"})

    def test_per_second_rate_limit_is_retried(self):
        body = b'{"error":{"errors":[{"reason":"rateLimitExceeded"}]}}'
        calls = {"n": 0}

        class Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def fake(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise HTTPError("u", 403, "Forbidden", {}, io.BytesIO(body))
            return Resp(b'{"items": []}')
        with patch.object(rss, "API_KEY", "k"), patch.object(rss, "urlopen", side_effect=fake), \
                patch.object(rss, "sleep", lambda s: None):
            self.assertEqual(rss.api_get("search", {}), {"items": []})
        self.assertEqual(calls["n"], 2)


class SeoTests(unittest.TestCase):
    def test_meta_description_limit_and_keyphrase(self):
        for video in (make_video(), make_video(summary=""), make_video(name="A " * 90, summary=""),
                      make_video(kind="Dizi", tag="S02E05", name="Dizi Adı", summary="")):
            meta = rss.meta_description(video)
            self.assertLessEqual(len(meta), rss.MAX_META_CHARS, meta)
            self.assertIn("Türkçe dublaj izle", meta)

    def test_keywords_are_lowercase_unique_and_turkish_safe(self):
        words = rss.keyword_list(make_video(name="Işık Şehri (1999)", year="1999"))
        self.assertEqual(len(words), len(set(words)))
        self.assertLessEqual(len(words), 6)
        self.assertEqual(words[0], "ışık şehri türkçe dublaj")
        self.assertIn("ışık şehri 1999", words)
        self.assertEqual(rss.lower_tr("Titanic"), "titanic")

    def test_lead_text_is_factual_and_varies(self):
        leads = {rss.lead_text(make_video(id=f"abcdefghij{c}")) for c in "abcdefghijklmnop"}
        self.assertGreaterEqual(len(leads), 3)
        for lead in leads:
            self.assertIn("1 sa 42 dk", lead)
            self.assertIn("15 Aralık 2026", lead)
            self.assertIn("Nostalji Sineması", lead)

    def test_episode_wording(self):
        self.assertEqual(rss.episode_text("S02E05"), "2. sezon 5. bölüm")
        self.assertEqual(rss.episode_text("12. Bölüm"), "12. bölüm")
        body = rss.render_content(make_video(kind="Dizi", tag="S02E05", name="Dizi Adı"))
        self.assertIn("Dizi Adı S02E05", body)
        self.assertIn("2. sezon 5. bölüm", body)

    def test_feed_carries_media_seo_fields(self):
        feed = rss.build_feed_xml([make_video()])
        item = ET.fromstring(feed.encode("utf-8")).find("channel/item")
        ns = "{" + rss.MEDIA_NS + "}"
        self.assertLessEqual(len(item.findtext(ns + "description")), 155)
        self.assertIn("türkçe dublaj", item.findtext(ns + "keywords"))
        self.assertIsNone(item.find(ns + "thumbnail"))       # default: no cover image for the import bot
        with patch.object(rss, "ITEM_THUMBNAIL", True):
            item2 = ET.fromstring(rss.build_feed_xml([make_video()])).find("channel/item")
            self.assertEqual(item2.find(ns + "thumbnail").get("url"),
                             "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg")
        self.assertNotIn("ytimg", item.findtext("description"))

    def test_html_is_balanced_and_safe(self):
        from html.parser import HTMLParser

        class Checker(HTMLParser):
            VOID = {"br", "img", "meta", "hr"}

            def __init__(self):
                super().__init__()
                self.stack, self.tags = [], []

            def handle_starttag(self, tag, attrs):
                self.tags.append(tag)
                if tag not in self.VOID:
                    self.stack.append(tag)

            def handle_endtag(self, tag):
                assert self.stack and self.stack.pop() == tag, tag

        for video in (make_video(), make_video(kind="Dizi", tag="3. Bölüm", summary=""), make_video(channel="")):
            checker = Checker()
            checker.feed(rss.render_content(video))
            self.assertEqual(checker.stack, [])
            self.assertEqual(set(checker.tags) & {"script", "a", "img", "style", "form", "object"}, set())

    def test_no_external_address_anywhere_in_post(self):
        info = _info("aaaaaaaaaaa", "Film www.site.com Türkçe Dublaj (film.net)", LONG_SYNOPSIS + " https://x.com/a t.me/k site.org",
                     duration="PT1H35M")
        info["snippet"]["channelTitle"] = "www.kanal.com Sinema"
        video = rss.build_video(info, {}, None)
        body = rss.render_content(video)
        self.assertEqual(body.count("://"), 1)
        self.assertEqual(body.count("http"), 1)
        for bad in ("www.site", "film.net", "x.com", "t.me", "site.org", "kanal.com"):
            self.assertNotIn(bad, body)
        for field in (rss.meta_description(video), " ".join(rss.keyword_list(video)), video["title"]):
            self.assertNotRegex(field, r"://|www\.|\.com|\.net")

    def test_forum_palette_still_follows_theme_variables(self):
        self.addCleanup(rss.use_palette, rss.CARD_PALETTE)
        rss.use_palette("forum")
        body = rss.render_content(make_video())
        for var in ("var(--page,#19283C)", "var(--ink,#F1F5FA)", "var(--link,#F5C542)", "var(--muted,#A8B7CC)"):
            self.assertIn(var, body)

    def test_netflix_card_uses_only_plain_css_importers_keep(self):
        body = rss.render_content(make_video(kind="Dizi", tag="S01E05", year="2016"))
        for risky in ("var(", "clamp(", "position:", "aspect-ratio", "calc(", "<iframe", "<style"):
            self.assertNotIn(risky, body)
        self.assertIn('<table border="0" cellpadding="0" cellspacing="0"', body)   # facts survive CSS stripping
        self.assertEqual(body.count("<tr>"), 8)
        # chips stay readable if CSS is stripped: a hidden " · " sits between them
        self.assertEqual(body.count(rss.CHIP_SEP), 3)
        self.assertIn("TÜRKÇE DUBLAJ</span>" + rss.CHIP_SEP + "<span", body)

    def test_validator_rejects_foreign_url(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "rss.xml"
        bad = make_video(content=rss.render_content(make_video()) + "<p>https://evil.example/x</p>")
        path.write_text(rss.build_feed_xml([bad]), encoding="utf-8")
        with self.assertRaises(ValueError):
            rss.validate_feed(path, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
