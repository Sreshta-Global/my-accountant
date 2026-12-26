"""Zoho Books API v3 client: OAuth (server-based application), token refresh, paging, errors.

Each firm registers its own client in Zoho's API console and signs in once; that sign-in sees
every Zoho Books organization the user can open, and each app org is linked to one of them. Tokens are encrypted at rest. Only Zoho's own domains are
ever called, so a redirect parameter can't send credentials elsewhere.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import logging

import httpx

from app.core.crypto import decrypt, encrypt

# data center -> (accounts server, API server)
DCS = {
    "in": ("https://accounts.zoho.in", "https://www.zohoapis.in"),
    "com": ("https://accounts.zoho.com", "https://www.zohoapis.com"),
    "eu": ("https://accounts.zoho.eu", "https://www.zohoapis.eu"),
    "au": ("https://accounts.zoho.com.au", "https://www.zohoapis.com.au"),
    "jp": ("https://accounts.zoho.jp", "https://www.zohoapis.jp"),
    "ca": ("https://accounts.zohocloud.ca", "https://www.zohoapis.ca"),
    "sa": ("https://accounts.zoho.sa", "https://www.zohoapis.sa"),
    "uk": ("https://accounts.zoho.uk", "https://www.zohoapis.uk"),
}
ACCOUNTS = {a for a, _ in DCS.values()}
APIS = {b for _, b in DCS.values()}
# Least privilege: read masters and open documents; create contacts, invoices, payments, expenses, bills; categorize bank lines.
# Adding a scope here asks every firm to sign in again (the app compares this list with the one each sign-in granted).
SCOPES = ",".join([
    "ZohoBooks.settings.READ", "ZohoBooks.contacts.READ", "ZohoBooks.contacts.CREATE", "ZohoBooks.accountants.READ",
    "ZohoBooks.invoices.READ", "ZohoBooks.invoices.CREATE", "ZohoBooks.customerpayments.CREATE", "ZohoBooks.vendorpayments.CREATE",
    "ZohoBooks.banking.READ", "ZohoBooks.banking.CREATE", "ZohoBooks.banking.UPDATE",
    "ZohoBooks.bills.READ", "ZohoBooks.bills.CREATE", "ZohoBooks.bills.UPDATE",
    "ZohoBooks.expenses.READ", "ZohoBooks.expenses.CREATE", "ZohoBooks.expenses.UPDATE",
    "ZohoBooks.creditnotes.READ", "ZohoBooks.debitnotes.READ",  # customer credit notes and vendor credits, for the GST reconciliation
    "ZohoBooks.reports.READ",  # the Trial Balance report, for the financial statements
    "ZohoBooks.creditnotes.CREATE", "ZohoBooks.creditnotes.UPDATE",  # marketplace returns, and setting them against invoices
    "ZohoBooks.accountants.CREATE",  # journals: TCS / TDS kept back from marketplace payouts
    "ZohoBooks.invoices.UPDATE",  # items and descriptions on invoices still a draft
    "ZohoBooks.debitnotes.CREATE",  # vendor credits: a marketplace refunding its own charges
    "ZohoBooks.customerpayments.READ",  # a receipt's unused amount, to apply it to open invoices
])
MAX_PAGES = 100


class ZohoError(Exception):
    def __init__(self, message: str, status: int | None = None, code: int | None = None):
        super().__init__(message)
        self.status, self.code = status, code


class TooManyRows(ZohoError):
    """A list ran past the page limit; nothing from it was used."""


def http() -> httpx.Client:
    """Tests swap TRANSPORT for a stand-in Zoho; nothing else changes."""
    return httpx.Client(timeout=45, transport=TRANSPORT)


TRANSPORT: httpx.BaseTransport | None = None
# httpx logs every request URL at INFO; keep Zoho addresses out of the server log.
logging.getLogger("httpx").setLevel(logging.WARNING)


def auth_url(app, state: str) -> str:
    """Always the accounts server of the data center where the API client was created: with Multi-DC turned on, Zoho
    sends a user from another data center on to theirs and says where in the callback (location, accounts-server).
    Starting at another data center's server gives "Client ID passed does not exist"."""
    accounts, _ = DCS[app.data_center]
    q = {"scope": SCOPES, "client_id": app.client_id, "response_type": "code", "access_type": "offline", "prompt": "consent",
         "redirect_uri": app.redirect_uri, "state": state}
    return f"{accounts}/oauth/v2/auth?{urlencode(q)}"


def _json(r: httpx.Response) -> dict:
    try:
        return r.json()
    except ValueError:
        raise ZohoError(f"Zoho answered {r.status_code} without JSON", r.status_code) from None


def exchange_code(app, code: str, accounts_server: str | None, dc: str | None = None) -> dict:
    """-> {"refresh_token", "access_token", "expires_in", "api_domain", "accounts_domain"}"""
    dc = dc if dc in DCS else app.data_center
    accounts = accounts_server if accounts_server in ACCOUNTS else DCS[dc][0]
    with http() as h:
        r = h.post(f"{accounts}/oauth/v2/token", data={  # in the body, never the URL, so no log shows the secret
            "code": code, "client_id": app.client_id, "client_secret": decrypt(app.client_secret_enc),
            "redirect_uri": app.redirect_uri, "grant_type": "authorization_code"})
    d = _json(r)
    if "error" in d or "refresh_token" not in d:
        msg = d.get("error", "no refresh token returned")
        raise ZohoError({"invalid_client": "Zoho doesn't recognise the Client ID / Secret for this data center",
                         "invalid_code": "The sign-in code expired; connect again"}.get(msg, f"Zoho sign-in failed: {msg}"))
    api = d.get("api_domain") if d.get("api_domain") in APIS else next((b for a_, b in DCS.values() if a_ == accounts), DCS[dc][1])
    return {**d, "api_domain": api, "accounts_domain": accounts}


def revoke(login) -> None:
    with http() as h:
        h.post(f"{login.accounts_domain}/oauth/v2/token/revoke", data={"token": decrypt(login.refresh_token_enc)})


class ZohoClient:
    """login: one of the firm's ZohoLogins (tokens). zoho_org_id: the Zoho organization calls are made for."""

    def __init__(self, login, app, zoho_org_id: str | None = None):
        if login.accounts_domain not in ACCOUNTS or login.api_domain not in APIS:
            raise ZohoError("Stored Zoho domains are not Zoho's; connect again")
        self.conn, self.app, self.zoho_org_id = login, app, zoho_org_id
        self.calls = 0
        self.org_id: int | None = None  # the app's org, when known: its calls count against the day's allowance

    # ---- tokens -------------------------------------------------------------------
    def token(self, force: bool = False) -> str:
        c = self.conn
        now = datetime.now(timezone.utc)
        if not force and c.access_token_enc and c.access_expires_at and c.access_expires_at > now + timedelta(seconds=60):
            return decrypt(c.access_token_enc)
        with http() as h:
            r = h.post(f"{c.accounts_domain}/oauth/v2/token", data={
                "refresh_token": decrypt(c.refresh_token_enc), "client_id": self.app.client_id,
                "client_secret": decrypt(self.app.client_secret_enc), "grant_type": "refresh_token"})
        d = _json(r)
        if "access_token" not in d:
            c.status, c.last_error = "error", f"Zoho refused the saved sign-in ({d.get('error', r.status_code)}); sign in again in Connect › Zoho"
            raise ZohoError(c.last_error, r.status_code)
        c.access_token_enc = encrypt(d["access_token"])
        c.access_expires_at = now + timedelta(seconds=int(d.get("expires_in", 3600)))
        return d["access_token"]

    # ---- calls --------------------------------------------------------------------
    def request(self, method: str, path: str, *, params: dict | None = None, json: dict | None = None,
                files: dict | None = None, org: bool = True) -> dict:
        p = dict(params or {})
        if org:
            if not self.zoho_org_id:
                raise ZohoError("Link this org to a Zoho organization first (Connect › Zoho)")
            p["organization_id"] = self.zoho_org_id
        url = f"{self.conn.api_domain}/books/v3{path}"
        refreshed = False
        for attempt in range(4):
            headers = {"Authorization": f"Zoho-oauthtoken {self.token()}"}
            try:
                with http() as h:
                    r = h.request(method, url, params=p, json=json, files=files, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError):
                # A read that timed out is safe to repeat; a write is not (Zoho may have saved it), so only reads retry.
                if method.upper() != "GET" or attempt >= 3:
                    raise
                time.sleep(5 * (attempt + 1))
                continue
            self.calls += 1
            if self.org_id:
                from app.zoho import usage
                usage.add(self.org_id)
            if r.status_code == 401 and not refreshed:
                self.token(force=True)
                refreshed = True
                continue
            if r.status_code == 429 and attempt < 3:  # rate limited: back off briefly
                time.sleep(min(2 ** attempt, 8))
                continue
            d = _json(r)
            if r.status_code >= 400 or d.get("code", 0) != 0:
                raise ZohoError(d.get("message") or f"Zoho answered {r.status_code}", r.status_code, d.get("code"))
            return d
        raise ZohoError("Zoho kept refusing the request (rate limit); try again in a minute", 429)

    def get(self, path: str, **params) -> dict:
        return self.request("GET", path, params=params)

    def post(self, path: str, body: dict | None = None, files: dict | None = None, params: dict | None = None) -> dict:
        return self.request("POST", path, params=params, json=body, files=files)

    def get_all(self, path: str, key: str, max_pages: int = MAX_PAGES, **params) -> list[dict]:
        out: list[dict] = []
        for page in range(1, max_pages + 1):
            d = self.get(path, page=page, per_page=200, **params)
            rows = d.get(key) or []
            if page > 1 and rows and rows == out[-len(rows):]:
                return out  # the same page again: Zoho has no more
            out.extend(rows)
            # a full page that says it is the last isn't believed: the next one settles it
            if not (d.get("page_context") or {}).get("has_more_page") and len(rows) < 200:
                return out
        raise TooManyRows(f"More than {max_pages * 200} rows in {path}; narrow the period")

    def accounts(self, max_pages: int = MAX_PAGES) -> list[dict]:
        """The whole chart of accounts. For some organizations Zoho marks every page of it as the last and gives short pages in
        the middle (200, 170, 62 rows; seen Dec-2026), so pages are read until one brings nothing new."""
        out: dict[str, dict] = {}
        for page in range(1, max_pages + 1):
            rows = self.get("/chartofaccounts", page=page, per_page=200).get("chartofaccounts") or []
            new = {str(r.get("account_id")): r for r in rows if str(r.get("account_id")) not in out}
            if not new:
                return list(out.values())
            out.update(new)
        raise TooManyRows(f"More than {max_pages * 200} ledgers in the chart of accounts")

    def organizations(self) -> list[dict]:
        return self.request("GET", "/organizations", org=False).get("organizations") or []
