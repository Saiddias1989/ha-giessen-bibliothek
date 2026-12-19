"""Offline catalog checks; add --live to verify public Koha with no login."""
from pathlib import Path
import sys
import types
import unittest
from urllib.parse import parse_qs, urlsplit

component = Path(__file__).resolve().parents[1] / "custom_components" / "giessen_bibliothek"
package = types.ModuleType("test_component")
package.__path__ = [str(component)]
sys.modules[package.__name__] = package
from test_component.catalog import parse_catalog, search_catalog, search_url
from test_component.koha import InvalidPage

LIVE = "--live" in sys.argv
if LIVE:
    sys.argv.remove("--live")


def result(title, record, status="", author="", hold=""):
    return f"""<tr><td class="bibliocol"><a class="title"
      href="/cgi-bin/koha/opac-detail.pl?biblionumber={record}">{title}</a>
      {f'<ul class="author resource_list"><li><a href="#">{author}</a></li></ul>' if author else ''}
      <div class="results_summary availability"><span>Verfügbarkeit: </span>{status}</div>
      {f'<a href="{hold}">Vormerken</a>' if hold else ''}</td></tr>"""


def table(*rows):
    return '<div class="searchresults"><table>' + "".join(rows) + "</table></div>"


class CatalogTests(unittest.TestCase):
    def test_title_and_availability_with_hold_link(self):
        hit, = parse_catalog(table(result("Janosch &amp; Freunde", 123, "Ausgeliehen",
            "Janosch", "/cgi-bin/koha/opac-reserve.pl?biblionumber=123")))
        self.assertEqual(hit.title, "Janosch & Freunde")
        self.assertEqual(hit.author, "Janosch")
        self.assertEqual(hit.availability, "Ausgeliehen")
        self.assertEqual(hit.hold_url, "https://sb-giessen.lmscloud.net/cgi-bin/koha/opac-reserve.pl?biblionumber=123")

    def test_unknown_availability_and_untrusted_or_mismatched_hold_urls(self):
        for href in (
            "//wrong.example/cgi-bin/koha/opac-reserve.pl?biblionumber=12",
            "/cgi-bin/koha/opac-reserve.pl?biblionumber=21",
            "/cgi-bin/koha/opac-reserve.pl?biblionumber=12&amp;biblionumber=21",
            "javascript:alert(1)",
        ):
            hit, = parse_catalog(table(result("Findus", 12, "Prüfe Verfügbarkeit …", hold=href)))
            self.assertIsNone(hit.hold_url)
            self.assertEqual(hit.availability, "Verfügbarkeit im Katalog prüfen")

    def test_empty_is_not_login_or_broken_html(self):
        self.assertEqual(parse_catalog('<h1 id="numresults">Keine Treffer bei der Suche im Bibliothekskatalog!</h1>'), [])
        for html in ("<h1>Anmeldung</h1>", table("<tr><td>changed</td></tr>")):
            with self.assertRaises(InvalidPage):
                parse_catalog(html)

    def test_queries_stay_in_same_origin_and_branch(self):
        for kind, idx in (("all", ""), ("title", "ti"), ("author", "au"), ("isbn", "nb")):
            parsed = urlsplit(search_url(" Ä & B ", kind))
            params = parse_qs(parsed.query, keep_blank_values=True)
            self.assertEqual(parsed.netloc, "sb-giessen.lmscloud.net")
            self.assertEqual(params["idx"], [idx])
            self.assertEqual(params["limit"], ["branch:B"])
            self.assertEqual(params["q"], ["Ä & B"])
        with self.assertRaises(ValueError):
            search_url("a")
        with self.assertRaises(ValueError):
            search_url("valid", "unsupported")

    def test_duplicates_and_maximum(self):
        rows = [result("Findus", 12)] * 2 + [result("Findus", i) for i in range(13, 35)]
        hits = parse_catalog(table(*rows))
        self.assertEqual(len(hits), 20)
        self.assertEqual(len({hit.detail_url for hit in hits}), 20)

    @unittest.skipUnless(LIVE, "public live test is opt-in")
    def test_giessen_catalog_live(self):
        _, hits = search_catalog("Pettersson", "title")
        self.assertTrue(hits)
        self.assertTrue(any("Pettersson" in hit.title for hit in hits))
        self.assertTrue(any("Gießen" in hit.availability for hit in hits))
        self.assertEqual(search_catalog("zzzqxyfindusnotfound", "title")[1], [])


if __name__ == "__main__":
    unittest.main()
