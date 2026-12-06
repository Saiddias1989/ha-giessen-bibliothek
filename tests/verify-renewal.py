"""Offline regression checks for one Koha renewal and its failure modes."""
import importlib.util
from pathlib import Path
import sys
import unittest

SOURCE = Path(__file__).parents[1] / "custom_components/giessen_bibliothek/koha.py"
spec = importlib.util.spec_from_file_location("koha_fixture", SOURCE)
koha = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = koha
spec.loader.exec_module(koha)

DUE = "2026-12-19"
RENEW = koha.ORIGIN + koha._RENEW_ACTION


def page(due="19.12.2026", remaining=3, issue="811", response_url=koha.ACCOUNT_URL, operation="cud-renew"):
    anchor = (f'<a data-method="post" data-op="cud-renew" data-action="{koha._RENEW_ACTION}" '
              f'data-issue="{issue}">Verlängern</a>') if issue else ""
    root = koha._Document(
        '<a id="opac-user-checkouts-tab">Ausgeliehen (1)</a>'
        '<div id="opac-user-checkouts_panel">'
        f'<form id="renewselected" method="post" action="{koha._RENEW_ACTION}">'
        '<input type="hidden" name="borrowernumber" value="724">'
        '<input type="hidden" name="csrf_token" value="fixture-token">'
        '<input type="hidden" name="from" value="opac_user">'
        f'<input type="hidden" name="op" value="{operation}">'
        '<table id="checkoutst"><tbody><tr>'
        '<td class="title"><a>Testbuch</a></td><td class="author">Beispiel</td>'
        f'<td class="date_due">{due}</td><td class="renew">{anchor}'
        f'({remaining} von 3 Verlängerungen verbleiben)</td>'
        '</tr></tbody></table></form></div>',
    ).root
    root.attributes["response_url"] = response_url
    return root


class Fixture(koha.KohaClient):
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []

    def _fetch(self, url, fields=None):
        self.requests.append((url, fields))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


class RenewTest(unittest.TestCase):
    def test_exactly_one_post_and_updated_due_even_when_renew_button_disappears(self):
        client = Fixture(page(), page("02.01.2027", 2, issue=None, response_url=koha.ACCOUNT_URL + "?renewed=892"))
        result = client.renew_checkout("811", DUE, 3)
        self.assertEqual(result.status, "renewed")
        self.assertEqual(result.loans[0].due.isoformat(), "2027-01-02")
        self.assertEqual(result.loans[0].renewals_left, 2)
        self.assertIsNone(result.loans[0].issue_id)
        self.assertEqual(client.requests, [(koha.ACCOUNT_URL, None), (RENEW, {
            "borrowernumber": "724", "csrf_token": "fixture-token", "from": "opac_user",
            "op": "cud-renew", "issue": "811",
        })])

    def test_stale_checkout_prevents_post(self):
        for current in (page(remaining=2), page(due="02.01.2027"), page(issue=None), page(issue="812"), page(remaining=0)):
            with self.subTest(current=current):
                client = Fixture(current)
                self.assertEqual(client.renew_checkout("811", DUE, 3).status, "changed")
                self.assertEqual(client.requests, [(koha.ACCOUNT_URL, None)])

    def test_incomplete_or_wrong_form_prevents_post(self):
        missing_token = page()
        token = next(node for node in missing_token.nodes("input") if node.attributes.get("name") == "csrf_token")
        token.attributes["value"] = ""
        for current in (page(operation="other"), missing_token):
            client = Fixture(current)
            with self.assertRaises(koha.InvalidPage):
                client.renew_checkout("811", DUE, 3)
            self.assertEqual(client.requests, [(koha.ACCOUNT_URL, None)])

    def test_rejection_does_not_claim_success(self):
        client = Fixture(page(), page(issue=None, response_url=koha.ACCOUNT_URL + "?renew_error=on_reserve%7C"))
        self.assertEqual(client.renew_checkout("811", DUE, 3).status, "denied")
        self.assertEqual(len(client.requests), 2)

    def test_timeout_checks_by_get_without_retrying_post(self):
        client = Fixture(page(), TimeoutError(), page("02.01.2027", remaining=2, issue=None))
        result = client.renew_checkout("811", DUE, 3)
        self.assertEqual(result.status, "unconfirmed")
        self.assertEqual(result.loans[0].renewals_left, 2)
        self.assertEqual([url for url, _ in client.requests], [koha.ACCOUNT_URL, RENEW, koha.ACCOUNT_URL])

    def test_response_without_renewal_confirmation_is_uncertain(self):
        client = Fixture(page(), page())
        self.assertEqual(client.renew_checkout("811", DUE, 3).status, "unconfirmed")
        self.assertEqual(len(client.requests), 2)


if __name__ == "__main__":
    unittest.main()
