import json
import os
import re
import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
RELEASE_ROOT = Path(os.environ.get("ZHUOYOU_PUBLIC_SITE_RELEASE_ROOT") or ROOT)
LIVE_SITE_URL = os.environ.get("ZHUOYOU_PUBLIC_SITE_URL")


class Homepage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.images = []
        self.image_sources = []
        self.metadata = []
        self.structured_data = []
        self.reading_json = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "link":
            self.links.append(dict(attrs))
        elif tag == "img":
            self.images.append(dict(attrs))
        elif tag == "source":
            self.image_sources.append(dict(attrs))
        elif tag == "meta":
            self.metadata.append(dict(attrs))
        elif tag == "script":
            self.reading_json = dict(attrs).get("type") == "application/ld+json"

    def handle_data(self, data):
        if self.reading_json:
            self.structured_data.append(json.loads(data))

    def handle_endtag(self, tag):
        if tag == "script":
            self.reading_json = False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PublicSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.site = Path(build) / "public-site"
        shutil.copytree(RELEASE_ROOT / "public-site", cls.site, symlinks=True)
        source_image = RELEASE_ROOT / "frontend" / "lounge.png"
        published_image = cls.site / "lounge.png"
        if source_image.is_symlink() or published_image.is_symlink():
            raise AssertionError("The public site image must not be a symbolic link")
        shutil.copyfile(source_image, published_image)

    def test_publish_directory_contains_only_public_assets(self):
        expected_assets = ["index.html", "site.css", "lounge.png", "robots.txt", "sitemap.xml"]
        webp = self.site / "lounge.webp"
        has_webp = RELEASE_ROOT == ROOT or webp.is_file()
        if has_webp:
            expected_assets.append(webp.name)
        self.assertCountEqual(
            [path.name for path in self.site.iterdir()],
            expected_assets,
        )
        for asset in self.site.iterdir():
            with self.subTest(asset=asset.name):
                self.assertFalse(asset.is_symlink())
                self.assertTrue(asset.is_file())
                self.assertGreater(asset.stat().st_size, 0)

        homepage = Homepage((self.site / "index.html").read_text(encoding="utf-8"))
        stylesheets = [link.get("href") for link in homepage.links if link.get("rel") == "stylesheet"]
        self.assertIn("site.css", stylesheets)
        self.assertIn("lounge.png", [image.get("src") for image in homepage.images])
        webp_sources = [source.get("srcset") for source in homepage.image_sources if source.get("type") == "image/webp"]
        self.assertEqual(webp_sources, [webp.name] if has_webp else [])
        if has_webp:
            with webp.open("rb") as image:
                header = image.read(12)
            self.assertEqual((header[:4], header[8:]), (b"RIFF", b"WEBP"))
            self.assertLess(webp.stat().st_size, (self.site / "lounge.png").stat().st_size)

    def test_homepage_search_metadata_agrees_on_the_https_url(self):
        homepage = Homepage((self.site / "index.html").read_text(encoding="utf-8"))
        canonical_links = [link.get("href") for link in homepage.links if link.get("rel") == "canonical"]
        self.assertEqual(len(canonical_links), 1)
        canonical = canonical_links[0]
        url = urlsplit(canonical)
        self.assertEqual(url.scheme, "https")
        self.assertTrue(url.hostname)
        self.assertEqual(url.path, "/")
        self.assertFalse(url.query or url.fragment)

        social_urls = [meta.get("content") for meta in homepage.metadata if meta.get("property") == "og:url"]
        website_urls = [item.get("url") for item in homepage.structured_data if item.get("@type") == "WebSite"]
        self.assertEqual(social_urls, [canonical])
        self.assertEqual(website_urls, [canonical])

        sitemap = ElementTree.parse(self.site / "sitemap.xml")
        entries = sitemap.findall("s:url/s:loc", {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"})
        self.assertEqual([entry.text for entry in entries], [canonical])

        robots = RobotFileParser()
        robots.parse((self.site / "robots.txt").read_text(encoding="utf-8").splitlines())
        self.assertTrue(robots.can_fetch("Googlebot", canonical))
        self.assertEqual(robots.site_maps(), [canonical + "sitemap.xml"])
        for metadata in homepage.metadata:
            if metadata.get("name", "").lower() in {"robots", "googlebot"}:
                directives = re.split(r"[\s,]+", metadata.get("content", "").lower())
                self.assertFalse({"noindex", "none"}.intersection(directives))

    @unittest.skipUnless(LIVE_SITE_URL, "Set ZHUOYOU_PUBLIC_SITE_URL to check a deployed site")
    def test_deployed_site_matches_public_release(self):
        homepage = Homepage((self.site / "index.html").read_text(encoding="utf-8"))
        canonical_links = [link.get("href") for link in homepage.links if link.get("rel") == "canonical"]
        self.assertEqual(canonical_links, [LIVE_SITE_URL])
        self.assertEqual(urlsplit(LIVE_SITE_URL).scheme, "https")
        opener = build_opener(NoRedirect())

        def open_response(url):
            try:
                return opener.open(url, timeout=15)
            except HTTPError as response:
                return response

        with self.subTest(path="HTTP redirect"):
            with open_response(LIVE_SITE_URL.replace("https://", "http://", 1)) as response:
                self.assertIn(response.code, (301, 308))
                self.assertEqual(response.headers.get("Location"), LIVE_SITE_URL)

        for path, filename, content_types in (
            ("/", "index.html", ("text/html",)),
            ("/site.css", "site.css", ("text/css",)),
            ("/robots.txt", "robots.txt", ("text/plain",)),
            ("/sitemap.xml", "sitemap.xml", ("application/xml", "text/xml")),
        ):
            with self.subTest(path=path), open_response(urljoin(LIVE_SITE_URL, path)) as response:
                self.assertEqual(response.code, 200)
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                self.assertIn(content_type, content_types)
                if path == "/":
                    for header in response.headers.get_all("X-Robots-Tag", []):
                        self.assertNotRegex(header.lower(), r"\b(noindex|none)\b")
                actual = response.read().decode("utf-8").replace("\r\n", "\n")
                expected = (self.site / filename).read_text(encoding="utf-8")
                self.assertTrue(actual == expected, f"Deployed content differs from {filename}")

        with self.subTest(path="/lounge.png"), open_response(urljoin(LIVE_SITE_URL, "/lounge.png")) as response:
            self.assertEqual(response.code, 200)
            self.assertEqual(response.headers.get_content_type(), "image/png")
            self.assertEqual(response.read(8), b"\x89PNG\r\n\x1a\n")

        webp = self.site / "lounge.webp"
        if webp.is_file():
            with self.subTest(path="/lounge.webp"), open_response(urljoin(LIVE_SITE_URL, "/lounge.webp")) as response:
                self.assertEqual(response.code, 200)
                self.assertEqual(response.headers.get_content_type(), "image/webp")
                self.assertTrue(response.read() == webp.read_bytes(), "Deployed content differs from lounge.webp")

        for path in ("/admin", "/.env"):
            with self.subTest(path=path), open_response(urljoin(LIVE_SITE_URL, path)) as response:
                self.assertEqual(response.code, 404)
