"""Signing out through a sign-in provider comes back at the address the person is using (cps/oidc_login.py)."""
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from flask import Blueprint, Flask, session

from cps import oidc_login

DISCOVERY = {"end_session_endpoint": "http://127.0.0.1:8009/kolibri/oidc_provider/end-session"}


def sign_out_from(address, id_token="a-token"):
    app = Flask(__name__)
    app.secret_key = "only for this test"
    web = Blueprint("web", __name__)
    web.add_url_rule("/login", "login", lambda: "")
    app.register_blueprint(web)
    settings = mock.Mock(config_oidc_login=True, config_oidc_client_id="books",
                         config_kolibri_url="http://127.0.0.1:8009/kolibri/", config_kolibri_link="/kolibri/")
    with mock.patch.object(oidc_login, "config", settings), \
            mock.patch.object(oidc_login, "discovery", lambda: DISCOVERY), \
            app.test_request_context("/logout", base_url=address):
        if id_token:
            session["oidc_id_token"] = id_token
        return oidc_login.logout_redirect()


def test_comes_back_at_the_address_in_use():
    for address in ("http://faya.local/books", "http://box.lan/books", "https://books.example:8443"):
        url = urlsplit(sign_out_from(address))
        assert url.path == "/kolibri/oidc_provider/end-session"
        assert parse_qs(url.query) == {"id_token_hint": ["a-token"], "post_logout_redirect_uri": [address + "/login"]}


def test_stays_here_without_a_provider_sign_in():
    assert sign_out_from("http://faya.local/books", id_token=None) is None
