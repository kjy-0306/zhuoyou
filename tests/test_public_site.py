import json
import re
import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]


class Homepage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.images = []
        self.metadata = []
        self.structured_data = []
        self.reading_json = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "link":
            self.links.append(dict(attrs))
        elif tag == "img":
            self.images.append(dict(attrs))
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


class PublicSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.site = Path(build) / "public-site"
        shutil.copytree(ROOT / "public-site", cls.site, symlinks=True)
        source_image = ROOT / "frontend" / "lounge.png"
        published_image = cls.site / "lounge.png"
        if source_image.is_symlink() or published_image.is_symlink():
            raise AssertionError("The public site image must not be a symbolic link")
        shutil.copyfile(source_image, published_image)

    def test_publish_directory_contains_only_public_assets(self):
        self.assertCountEqual(
            [path.name for path in self.site.iterdir()],
            ["index.html", "site.css", "lounge.png", "robots.txt", "sitemap.xml"],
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
