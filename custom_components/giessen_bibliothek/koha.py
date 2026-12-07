"""Read the patron's current checkouts from the Gießen Koha OPAC."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener

ORIGIN = "https://sb-giessen.lmscloud.net"
ACCOUNT_URL = ORIGIN + "/cgi-bin/koha/opac-user.pl"
_REQUEST_TIMEOUT = 15
_MAX_BYTES = 2_000_000
_VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_RENEW_COUNT = re.compile(
    r"(\d+)\s+(?:von|of)\s+(\d+)\s+(?:Verlängerungen?|renewals?)",
    re.IGNORECASE,
)
_EXHAUSTED = frozenset({"no-renew-too-many"})
_RENEW_ACTION = "/cgi-bin/koha/opac-renew.pl"
_COVER_URL = re.compile(r"https://cover\.ekz\.de/[0-9Xx-]{8,25}\.(?:jpe?g|png)", re.IGNORECASE)


class InvalidAuthentication(Exception):
    """The account requires valid credentials."""


class InvalidPage(Exception):
    """The OPAC response cannot be interpreted safely."""


@dataclass
class _Node:
    tag: str
    attributes: dict[str, str] = field(default_factory=dict)
    children: list[_Node | str] = field(default_factory=list)

    def nodes(self, tag: str | None = None):
        for child in self.children:
            if isinstance(child, _Node):
                if tag is None or child.tag == tag:
                    yield child
                yield from child.nodes(tag)

    def text(self) -> str:
        return " ".join(
            " ".join(x.text() if isinstance(x, _Node) else x for x in self.children)
            .translate({0x98: None, 0x9C: None})
            .split()
        )

    @property
    def classes(self) -> set[str]:
        return set(self.attributes.get("class", "").split())


class _Document(HTMLParser):
    def __init__(self, content: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("")
        self._stack = [self.root]
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs) -> None:
        node = _Node(tag, {key: value or "" for key, value in attrs})
        self._stack[-1].children.append(node)
        if tag not in _VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag, attrs) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag) -> None:
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                break

    def handle_data(self, data) -> None:
        if self._stack[-1].tag not in {"script", "style", "svg", "i"}:
            self._stack[-1].children.append(data)


@dataclass(frozen=True)
class Loan:
    title: str
    author: str
    due: date
    renewals_left: int | None
    renewals_allowed: int | None
    renewable_from: date | None
    can_renew_online: bool
    renewal_note: str
    cover_url: str | None
    issue_id: str | None
    reserved_by_other: bool = False


@dataclass(frozen=True)
class RenewalResult:
    status: str
    loans: tuple[Loan, ...] | None


def _date(value: str) -> date | None:
    if match := _DATE.search(value):
        try:
            day, month, year = map(int, match.groups())
            return date(year, month, day)
        except ValueError:
            return None
    if match := _ISO_DATE.search(value):
        try:
            return date.fromisoformat(match[0])
        except ValueError:
            return None
    return None


def _loan(row: _Node) -> Loan | None:
    cells = {
        css: cell
        for cell in row.children
        if isinstance(cell, _Node) and cell.tag == "td"
        for css in cell.classes
    }
    if "title" not in cells:
        return None
    title_cell = cells["title"]
    title = next(title_cell.nodes("a"), title_cell).text()
    due_cell = cells.get("date_due", _Node(""))
    due = _date(due_cell.text()) or _date(due_cell.attributes.get("data-order", ""))
    if not title or due is None:
        raise InvalidPage("Missing title or due date in an active checkout")

    renewal = cells.get("renew", _Node(""))
    renewal_text = renewal.text()
    left = allowed = None
    if match := _RENEW_COUNT.search(renewal_text):
        left, allowed = map(int, match.groups())
        if left > allowed:
            raise InvalidPage("Invalid renewal count")
    elif any(_EXHAUSTED & node.classes for node in renewal.nodes()):
        left = 0

    messages = [node.text() for node in renewal.nodes() if "usr-msg" in node.classes]
    reserved = any("on_reserve" in node.classes or "no-renew-on-reserve" in node.classes
                   for node in renewal.nodes()) or bool(re.search(
        r"vorgemerkt|vormerkung|on reserve|on hold", renewal_text, re.I))
    earliest = next(
        (_date(node.text()) for node in renewal.nodes() if "no-renewal-before" in node.classes),
        None,
    )
    if earliest is None and re.search(r"verlängerung nach|no renewal before", renewal_text, re.I):
        earliest = _date(renewal_text)
    cover = next(
        (
            src for image in cells.get("jacketcell", _Node("")).nodes("img")
            if (src := image.attributes.get("src", "")) and _COVER_URL.fullmatch(src)
        ),
        None,
    )
    issue_id = next(
        (
            issue for link in renewal.nodes("a")
            if link.attributes.get("data-action") == _RENEW_ACTION
            and link.attributes.get("data-method", "").lower() == "post"
            and link.attributes.get("data-op") == "cud-renew"
            and (issue := link.attributes.get("data-issue", ""))
            and re.fullmatch(r"[0-9]{1,15}", issue)
        ),
        None,
    )

    return Loan(
        title=title,
        author=cells.get("author", _Node("")).text(),
        due=due,
        renewals_left=left,
        renewals_allowed=allowed,
        renewable_from=earliest,
        can_renew_online=not reserved and any(
            node.attributes.get("data-action") == _RENEW_ACTION
            or node.attributes.get("href", "").startswith(_RENEW_ACTION)
            for node in renewal.nodes("a")
        ),
        renewal_note=" ".join(message for message in messages if message and not earliest),
        cover_url=cover,
        issue_id=issue_id,
        reserved_by_other=reserved,
    )


def parse_checkouts(root: _Node) -> tuple[Loan, ...]:
    """Only parse the signed-in user's checkout panel."""
    panel = next(
        (node for node in root.nodes() if node.attributes.get("id") == "opac-user-checkouts_panel"),
        None,
    )
    tab = next(
        (node for node in root.nodes() if node.attributes.get("id") == "opac-user-checkouts-tab"),
        None,
    )
    if panel is None or tab is None:
        raise InvalidPage("Checkout overview missing")
    expected = re.search(r"\((\d+)\)", tab.text())
    table = next((node for node in panel.nodes("table") if node.attributes.get("id") == "checkoutst"), None)
    if table is None:
        if expected and expected[1] == "0":
            return ()
        raise InvalidPage("Checkout table missing")
    loans = tuple(loan for row in table.nodes("tr") if (loan := _loan(row)) is not None)
    if not expected or int(expected[1]) != len(loans):
        raise InvalidPage("Checkout count differs from the account summary")
    return tuple(sorted(loans, key=lambda loan: (loan.due, loan.title.casefold())))


def _login_form(root: _Node) -> tuple[str, str, str, dict[str, str]] | None:
    for form in root.nodes("form"):
        if form.attributes.get("method", "").lower() != "post":
            continue
        action = urljoin(ACCOUNT_URL, form.attributes.get("action", ""))
        parts = urlsplit(action)
        if f"{parts.scheme}://{parts.netloc}" != ORIGIN or parts.path != urlsplit(ACCOUNT_URL).path:
            continue
        inputs = [node.attributes for node in form.nodes("input")]
        names = {attrs.get("name") for attrs in inputs}
        user_key = next((name for name in ("login_userid", "userid") if name in names), None)
        password_key = next((name for name in ("login_password", "password") if name in names), None)
        if user_key and password_key:
            fields = {
                attrs["name"]: attrs.get("value", "") for attrs in inputs
                if attrs.get("name") in {"csrf_token", "login_op", "op", "koha_login_context"}
                and attrs.get("type", "").lower() == "hidden"
            }
            return action, user_key, password_key, fields
    return None


def _renewal_fields(root: _Node, issue_id: str) -> dict[str, str]:
    form = next(
        (node for node in root.nodes("form")
         if node.attributes.get("id") == "renewselected"
         and node.attributes.get("method", "").lower() == "post"
         and urljoin(ACCOUNT_URL, node.attributes.get("action", "")) == ORIGIN + _RENEW_ACTION),
        None,
    )
    if form is None:
        raise InvalidPage("Renewal form is missing")
    fields = {
        node.attributes["name"]: node.attributes.get("value", "")
        for node in form.nodes("input")
        if node.attributes.get("type", "").lower() == "hidden"
        and node.attributes.get("name") in {"csrf_token", "borrowernumber", "from", "op"}
    }
    if not fields.get("csrf_token") or fields.get("op") != "cud-renew":
        raise InvalidPage("Renewal form is incomplete")
    fields["issue"] = issue_id
    return fields


class _SameOrigin(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if f"{parts.scheme}://{parts.netloc}" != ORIGIN:
            raise InvalidPage("Unexpected OPAC redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class KohaClient:
    """Fetch the account using a private cookie jar and verified HTTPS."""

    def __init__(self, username: str, password: str) -> None:
        self._username = username
        self._password = password
        self._opener = build_opener(HTTPCookieProcessor(CookieJar()), _SameOrigin())

    def _fetch(self, url: str, fields: dict[str, str] | None = None) -> _Node:
        data = urlencode(fields).encode("utf-8") if fields is not None else None
        request = Request(url, data=data, headers={
            "Accept": "text/html",
            "Accept-Language": "de-DE,de;q=0.9,en;q=0.5",
            "User-Agent": "Home Assistant Stadtbibliothek Giessen/1.0",
        })
        with self._opener.open(request, timeout=_REQUEST_TIMEOUT) as response:
            content = response.read(_MAX_BYTES + 1)
            if len(content) > _MAX_BYTES:
                raise InvalidPage("OPAC response exceeds size limit")
            charset = response.headers.get_content_charset() or "utf-8"
            try:
                root = _Document(content.decode(charset, errors="replace")).root
                root.attributes["response_url"] = response.geturl()
                return root
            except (LookupError, ValueError) as err:
                raise InvalidPage("OPAC response could not be decoded") from err

    def _account_page(self) -> _Node:
        root = self._fetch(ACCOUNT_URL)
        if any(node.attributes.get("id") == "opac-user-checkouts_panel" for node in root.nodes()):
            return root
        form = _login_form(root)
        if form is None:
            raise InvalidPage("OPAC login form missing")
        action, user_key, password_key, fields = form
        fields.update({user_key: self._username, password_key: self._password})
        root = self._fetch(action, fields)
        if not any(node.attributes.get("id") == "opac-user-checkouts_panel" for node in root.nodes()):
            if _login_form(root) is not None:
                raise InvalidAuthentication
            raise InvalidPage("OPAC did not return an authenticated checkouts page")
        return root

    def fetch_checkouts(self) -> tuple[Loan, ...]:
        """Get current loans, signing in again only if the session has expired."""
        return parse_checkouts(self._account_page())

    def fetch_fee_cents(self) -> int | None:
        """Read the outstanding total, accepting only the known table footer."""
        root = self._fetch(ORIGIN + "/cgi-bin/koha/opac-account.pl")
        table = next((node for node in root.nodes("table") if node.attributes.get("id") == "finestable"), None)
        if table is None:
            return None
        for row in table.nodes("tr"):
            cells = [cell for cell in row.children if isinstance(cell, _Node) and cell.tag in {"th", "td"}]
            if len(cells) >= 2 and cells[0].text() == "Gesamtbetrag":
                value = cells[1].text().replace("€", "").strip()
                if re.fullmatch(r"-?\d+(?:\.\d{3})*,\d{2}", value):
                    return int(value.replace(".", "").replace(",", ""))
        return None

    def renew_checkout(self, issue_id: str, due: str, renewals_left: int | None) -> RenewalResult:
        """Renew one unchanged checkout and verify the Koha confirmation."""
        root = self._account_page()
        loans = parse_checkouts(root)
        matches = [loan for loan in loans if loan.issue_id == issue_id]
        if len(matches) != 1:
            return RenewalResult("changed", loans)
        loan = matches[0]
        if (not loan.can_renew_online or loan.renewals_left == 0
                or loan.due.isoformat() != due or loan.renewals_left != renewals_left):
            return RenewalResult("changed", loans)
        fields = _renewal_fields(root, issue_id)
        try:
            result = self._fetch(ORIGIN + _RENEW_ACTION, fields)
        except (OSError, InvalidPage):
            # A timeout may happen after Koha writes the renewal. Never repeat the POST.
            return RenewalResult("unconfirmed", self._recover_checkouts())
        response_url = urlsplit(result.attributes.get("response_url", ""))
        response = parse_qs(response_url.query)
        if response_url.path != urlsplit(ACCOUNT_URL).path:
            status = "unconfirmed"
        elif response.get("renew_error"):
            status = "denied"
        elif len(response.get("renewed", [])) == 1 and response["renewed"][0].isdigit():
            status = "renewed"
        else:
            status = "unconfirmed"
        try:
            fresh_loans = parse_checkouts(result)
        except InvalidPage:
            fresh_loans = self._recover_checkouts()
        return RenewalResult(status, fresh_loans)

    def _recover_checkouts(self) -> tuple[Loan, ...] | None:
        try:
            return self.fetch_checkouts()
        except (InvalidAuthentication, InvalidPage, OSError):
            return None


def days_until(due: date, today: date) -> int:
    return (due - today).days
