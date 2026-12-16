"""Public guides must be visible to a crawler without a login or JavaScript."""

from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

ORIGIN = "https://angysync.robotarn.org"
GUIDES = {"en": "/mcp/", "th": "/th/mcp/"}


class Page(HTMLParser):
    def __init__(self, response):
        super().__init__()
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        self.links = set()
        self.alternates = {}
        self.canonical = self.language = self.description = None
        self.feed(response.text)

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "html":
            self.language = attr["lang"]
        elif tag == "a":
            self.links.add(attr["href"])
        elif tag == "link" and attr.get("rel") == "alternate":
            self.alternates[attr["hreflang"]] = attr["href"]
        elif tag == "link" and attr.get("rel") == "canonical":
            self.canonical = attr["href"]
        elif tag == "meta" and attr.get("name") == "description":
            self.description = attr["content"]


def test_public_search_discovery(api):
    robots = RobotFileParser()
    robots.parse(api.get("/robots.txt").raise_for_status().text.splitlines())
    assert robots.site_maps() == [ORIGIN + "/sitemap.xml"]
    assert not robots.can_fetch("Googlebot", ORIGIN + "/v1/state")
    sitemap = ElementTree.fromstring(api.get("/sitemap.xml").raise_for_status().content)
    urls = {item.text for item in sitemap.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
    localized = {lang: ORIGIN + path for lang, path in GUIDES.items()}
    assert urls == {ORIGIN + "/", *localized.values()}
    assert all(robots.can_fetch("Googlebot", url) for url in urls)

    home = Page(api.get("/"))
    assert home.description and GUIDES["en"] in home.links
    for lang, url in localized.items():
        guide = Page(api.get(urlsplit(url).path))
        assert guide.language == lang and guide.description
        assert guide.canonical == url
        assert guide.alternates == {**localized, "x-default": localized["en"]}
        assert "/" in guide.links
        assert set(GUIDES.values()) - {GUIDES[lang]} <= guide.links
