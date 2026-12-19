Run the offline renewal checks with python tests/verify-renewal.py.

Run the catalogue parser and URL tests with python tests/verify-catalog.py.
Append --live for two read-only requests to the public Gießen OPAC.

The dashboard smoke test uses Node with `jsdom` available:
`node tests/verify-catalog-card.cjs`.
