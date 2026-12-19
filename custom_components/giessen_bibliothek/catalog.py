"""Read-only search of the public Gießen Koha catalogue."""

from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, build_opener

from .koha import ORIGIN, InvalidPage, _Document, _SameOrigin

_SEARCH = "/cgi-bin/koha/opac-search.pl"
_DETAIL = "/cgi-bin/koha/opac-detail.pl"
_HOLD = "/cgi-bin/koha/opac-reserve.pl"
_FIELDS = {"all": "", "title": "ti", "author": "au", "isbn": "nb"}
_MAX_BYTES = 2_000_000
_MAX_RESULTS = 20


@dataclass(frozen=True)
class CatalogHit:
    title: str
    author: str
    availability: str
    detail_url: str
    hold_url: str | None


def search_url(query: str, field: str = "all") -> str:
    """Build the public search URL for the city library branch."""
    if field not in _FIELDS or not 2 <= len(query.strip()) <= 120:
        raise ValueError("Invalid catalogue search")
    return ORIGIN + _SEARCH + "?" + urlencode({
        "idx": _FIELDS[field], "q": query.strip(), "limit": "branch:B",
        "weight_search": 1, "count": _MAX_RESULTS,
    })


def _record_id(href: str, path: str) -> str | None:
    url = urlsplit(urljoin(ORIGIN, href))
    if f"{url.scheme}://{url.netloc}" != ORIGIN or url.path != path:
        return None
    ids = parse_qs(url.query).get("biblionumber", [])
    return ids[0] if len(ids) == 1 and re.fullmatch(r"[0-9]{1,15}", ids[0]) else None


def _record_url(path: str, record: str) -> str:
    return f"{ORIGIN}{path}?biblionumber={record}"


def parse_catalog(content: str) -> list[CatalogHit]:
    """Parse catalogue rows, refusing to treat unexpected pages as empty."""
    root = _Document(content).root
    heading = next((node for node in root.nodes("h1")
                    if node.attributes.get("id") == "numresults"), None)
    if heading is not None and heading.text().casefold().startswith("keine treffer"):
        return []
    results = next((node for node in root.nodes("div") if "searchresults" in node.classes), None)
    if results is None:
        raise InvalidPage("Catalogue results missing")

    hits = []
    seen = set()
    for row in results.nodes("tr"):
        title = next((a for a in row.nodes("a") if "title" in a.classes), None)
        if title is None or not title.text():
            continue
        record = _record_id(title.attributes.get("href", ""), _DETAIL)
        if record is None or record in seen:
            continue
        authors = next((ul for ul in row.nodes("ul") if "author" in ul.classes), None)
        author = next(authors.nodes("a"), None) if authors else None
        status = next((n for n in row.nodes("div") if "availability" in n.classes), None)
        availability = (status.text().removeprefix("Verfügbarkeit:").strip() if status else "")
        if not availability or "Prüfe Verfügbarkeit" in availability:
            availability = "Verfügbarkeit im Katalog prüfen"
        reservable = any(_record_id(a.attributes.get("href", ""), _HOLD) == record
                         for a in row.nodes("a"))
        hits.append(CatalogHit(
            title.text()[:300], author.text()[:150] if author else "", availability[:350],
            _record_url(_DETAIL, record), _record_url(_HOLD, record) if reservable else None,
        ))
        seen.add(record)
        if len(hits) >= _MAX_RESULTS:
            break
    if not hits:
        raise InvalidPage("No recognisable catalogue rows")
    return hits


def search_catalog(query: str, field: str = "all") -> tuple[str, list[CatalogHit]]:
    """Search without a patron session; all requests are read-only."""
    url = search_url(query, field)
    request = Request(url, headers={"User-Agent": "Home Assistant / Giessen Bibliothek",
                                    "Accept": "text/html"})
    with build_opener(_SameOrigin()).open(request, timeout=12) as response:
        if response.headers.get_content_type() != "text/html":
            raise InvalidPage("Unexpected catalogue response")
        raw = response.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise InvalidPage("Catalogue response too large")
        content = raw.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
    return url, parse_catalog(content)
