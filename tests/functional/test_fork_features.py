"""What this fork adds, against a running Calibre-Web: read-along books, and signing in with a provider's page or with
Kolibri names and passwords. Also that one library keeps books and videos apart, which Faya Spot counts on. The
Calibre-Web gets a library and settings of its own in a temporary folder, on a free port, at an address like nginx gives
it on a box (/books).

The last test makes a read-along book from a real recording. It runs only when READALONG_TEST_BOOK (an EPUB) and
READALONG_TEST_RECORDING are set, and needs ffmpeg."""
import base64
import http.server
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PASSWORD = "Admin-1234"
# The start of an MP4 file, then bytes that differ between libraries
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2\x00\x00\x00\x08free"
CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CalibreWeb:
    def __init__(self, folder, name):
        self.path, self.port = "/" + name, free_port()
        self.library, self.db = str(folder / name), str(folder / name / "config" / "app.db")
        self.url = "http://127.0.0.1:%d%s" % (self.port, self.path)
        os.makedirs(os.path.dirname(self.db))
        shutil.copy(os.path.join(ROOT, "library", "metadata.db"), self.library)
        temp = str(folder / (name + "-temp"))
        os.makedirs(temp)
        self.env = dict(os.environ, CALIBRE_PORT=str(self.port), COOKIE_PREFIX=name + "_", TMPDIR=temp,
                        CACHE_DIRECTORY=temp + "/cache", XKLB_DB_FILE=self.library + "/xklb-metadata.db")
        self.command = [sys.executable, os.path.join(ROOT, "cps.py"), "-p", self.db, "-g", self.library + "/gdrive.db",
                        "-o", self.library + "/calibre-web.log"]
        subprocess.run(self.command + ["-s", "admin:" + PASSWORD], env=self.env, cwd=ROOT, check=True, timeout=120)
        self.set(config_calibre_dir=self.library, config_port=self.port, config_external_port=self.port,
                 config_uploading=1, config_ratelimiter=0, config_logfile=self.library + "/calibre-web.log",
                 config_upload_formats="epub,mp3,mp4")
        self.process = None

    def set(self, **settings):
        db = sqlite3.connect(self.db)
        db.execute("UPDATE settings SET " + ", ".join(k + " = ?" for k in settings), list(settings.values()))
        db.commit()
        db.close()

    def start(self):
        self.process = subprocess.Popen(self.command, env=self.env, cwd=ROOT)
        for _ in range(120):
            try:
                requests.get(self.url + "/login", headers={"X-Script-Name": self.path}, timeout=5)
                return self
            except requests.ConnectionError:
                time.sleep(0.5)
        raise AssertionError("Calibre-Web didn't start")

    def stop(self):
        if self.process:
            self.process.terminate()
            self.process.wait(30)

    def visitor(self):
        return Visitor(self)


class Visitor(requests.Session):
    """Someone's browser."""
    def __init__(self, server):
        super().__init__()
        self.server = server
        self.headers["X-Script-Name"] = server.path         # as nginx sends it

    def request(self, method, url, **more):
        more.setdefault("timeout", 60)
        return super().request(method, self.server.url + url if url.startswith("/") else url, **more)

    def token(self, page="/login"):
        return CSRF.search(self.get(page).text).group(1)

    def sign_in(self, name="admin", password=PASSWORD):
        return self.post("/login", data={"username": name, "password": password, "csrf_token": self.token()})

    def signed_in(self):
        return 'id="logout"' in self.get("/").text

    def upload(self, name, content, token):
        answer = self.post("/upload", files={"btn-upload": (name, content)}, data={"csrf_token": token})
        return int(re.search(r"/(\d+)$", answer.json()["location"]).group(1))


# ------------------------------------------------------------------------------ a stand-in for Kolibri
class Kolibri(http.server.BaseHTTPRequestHandler):
    """An OpenID Connect provider, and Kolibri's own name-and-password sign-in, for one learner."""
    protocol_version = "HTTP/1.1"
    nonce, signed_out_with = None, None

    def answer(self, body=None, status=200, **headers):
        body = json.dumps(body).encode()
        self.send_response(status)
        for name, value in dict(headers, **{"Content-Type": "application/json", "Content-Length": len(body)}).items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        base = "http://%s/kolibri/" % self.headers["Host"]
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path.endswith("openid-configuration"):
            self.answer({"issuer": base, "authorization_endpoint": base + "authorize", "token_endpoint": base + "token",
                         "userinfo_endpoint": base + "userinfo", "end_session_endpoint": base + "end-session"})
        elif url.path.endswith("/authorize"):
            Kolibri.nonce = query["nonce"]
            self.answer(status=302, Location=query["redirect_uri"] + "?" + urlencode({"code": "c", "state": query["state"]}))
        elif url.path.endswith("/userinfo"):
            self.answer({"sub": "ama-id", "nickname": "Ama"})
        elif url.path.endswith("/end-session"):
            Kolibri.signed_out_with = query
            self.answer(status=302, Location=query["post_logout_redirect_uri"])
        else:
            self.answer({}, **{"Set-Cookie": "kolibri_csrftoken=t"})

    def do_POST(self):
        base = "http://%s/kolibri/" % self.headers["Host"]
        sent = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.endswith("/token"):
            claims = {"iss": base, "aud": "books", "sub": "ama-id", "nonce": Kolibri.nonce, "exp": time.time() + 60}
            part = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
            self.answer({"access_token": "a", "id_token": "h.%s.s" % part})
        elif json.loads(sent) == {"username": "kofi", "password": "kofi-password"}:
            self.answer({"user_id": "kofi-id", "username": "kofi", "facility_id": "f", "kind": ["learner"]})
        else:
            self.answer({}, status=401)

    def do_DELETE(self):
        self.answer({})

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def kolibri():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Kolibri)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/kolibri/" % server.server_port
    server.shutdown()


@pytest.fixture(scope="module")
def books(tmp_path_factory, kolibri):
    server = CalibreWeb(tmp_path_factory.mktemp("first"), "books")
    server.set(config_kolibri_url=kolibri, config_kolibri_link=kolibri, config_kolibri_login=1)
    yield server.start()
    server.stop()


@pytest.fixture(scope="module")
def admin(books):
    visitor = books.visitor()
    visitor.sign_in()
    assert visitor.signed_in()
    return visitor


# ------------------------------------------------------------------------------ videos, in the books' library
def test_videos_play_and_have_a_page_of_their_own(admin):
    video = MP4 + os.urandom(3_000_000)
    book = admin.upload("Clip.mp4", video, admin.token("/"))
    play = "/read/%d/mp4" % book
    answer = admin.get(play)
    assert answer.status_code == 200 and answer.content == video
    assert answer.headers["Content-Type"] == "video/mp4"
    assert "X-Accel-Redirect" not in answer.headers
    # Moving to another place in the video asks for a part of it
    answer = admin.get(play, headers={"Range": "bytes=1000000-1999999"})
    assert answer.status_code == 206 and answer.content == video[1000000:2000000]
    assert answer.headers["Content-Range"] == "bytes 1000000-1999999/%d" % len(video)
    answer = admin.get(play, headers={"Range": "bytes=2999000-"})
    assert answer.status_code == 206 and answer.content == video[2999000:]
    # The addresses that the box's Books and Videos tiles open
    assert "/book/%d" % book in admin.get("/videos/stored").text
    assert "/book/%d" % book not in admin.get("/books/stored").text
    # The addresses people can type, which open the page without going on to a longer one
    for address in ("/videos", "/videos/", "/books", "/books/", "/audio", "/audio/", "/images"):
        answer = admin.get(address)
        assert answer.status_code == 200 and not answer.history, address
        assert ("/book/%d" % book in answer.text) == address.startswith("/videos"), address
    # Both spellings work, and the library's own address stays in front
    answer = admin.get("/audios", allow_redirects=False)
    assert answer.status_code == 308
    assert urlsplit(answer.headers["Location"]).path == admin.server.path + "/audio"
    assert not admin.get("/videos/stored").history


# ------------------------------------------------------------------------------ read-along books
def read_along_book():
    book = io.BytesIO()
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("book.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="i">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="i">x</dc:identifier>'
                   '<dc:title>The Pot</dc:title><dc:creator>Ama</dc:creator><dc:language>en</dc:language></metadata>'
                   '<manifest><item id="c" href="c.xhtml" media-type="application/xhtml+xml" media-overlay="s"/>'
                   '<item id="s" href="c.smil" media-type="application/smil+xml"/></manifest>'
                   '<spine><itemref idref="c"/></spine></package>')
        z.writestr("c.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body><p id="w">Pot</p></body></html>')
        z.writestr("c.smil", '<smil xmlns="http://www.w3.org/ns/SMIL" version="3.0"><body/></smil>')
    return book.getvalue()


@pytest.fixture(scope="module")
def pot(admin):
    return admin.upload("The Pot.epub", read_along_book(), admin.token("/"))


def test_reading_along(admin, pot):
    assert 'id="readalongbtn"' in admin.get("/book/%d" % pot).text
    page = admin.get("/readalong/%d" % pot)
    assert "talking-pages/index.html?book=/books/readalong/%d/book/" % pot in page.text
    assert admin.get("/static/talking-pages/index.html").status_code == 200
    part = admin.get("/readalong/%d/book/c.smil" % pot)
    assert part.headers["Content-Type"].startswith("application/smil+xml")
    assert part.headers["Content-Security-Policy"] == "default-src 'none'; sandbox"
    assert admin.get("/readalong/%d/book/missing" % pot).status_code == 404


def test_the_place_is_kept(books, admin, pot):
    page = admin.get("/readalong/%d" % pot).text
    token = json.loads(re.search(r'csrf = ("[^"]+")', page).group(1))
    place = {"cmi.suspend_data": "chapter 3"}

    def save(_):
        return admin.post("/readalong/%d/progress" % pot, json=place, headers={"X-CSRFToken": token}).status_code

    def read(_):
        return admin.get("/readalong/%d/book/book.opf" % pot).status_code
    # Requests run at the same time, in threads
    with ThreadPoolExecutor(8) as pool:
        saved, got = pool.map(save, range(20)), pool.map(read, range(60))
        assert set(saved) == {204} and set(got) == {200}
    again = books.visitor()                             # another device
    again.sign_in()
    assert '"cmi.suspend_data": "chapter 3"' in again.get("/readalong/%d" % pot).text


def test_the_about_page_lists_what_is_installed(admin):
    assert admin.get("/stats").status_code == 200


# ------------------------------------------------------------------------------ signing in
def test_kolibri_name_and_password(books):
    visitor = books.visitor()
    visitor.sign_in("kofi", "wrong")
    assert not visitor.signed_in()
    visitor.sign_in("kofi", "kofi-password")
    assert visitor.signed_in()
    again = books.visitor()
    again.sign_in("kofi", "kofi-password")              # the account is there already
    assert again.signed_in()


def test_a_sign_in_providers_page(books, admin, kolibri, pot):
    # An admin chooses it in the settings, which keeps the secret encrypted
    answer = admin.post("/admin/ajaxconfig", data={
        "csrf_token": admin.token("/admin/config"), "config_kolibri_signin": "1", "config_kolibri_url": kolibri,
        "config_kolibri_link": kolibri, "config_oidc_provider_name": "Kolibri", "config_oidc_client_id": "books",
        "config_oidc_client_secret_e": "a secret", "config_uploading": "on", "config_password_min_length": "8",
        "config_upload_formats": "epub,mp3,mp4"})
    assert answer.status_code == 200 and "danger" not in answer.text, answer.text
    for _ in range(60):                                 # some settings restart Calibre-Web
        try:
            if 'id="oidc_login"' in books.visitor().get("/login").text:
                break
        except requests.ConnectionError:
            pass
        time.sleep(0.5)
    for _ in range(2):                                  # the first sign-in makes the account, the second finds it
        visitor = books.visitor()
        answer = visitor.get("/login/oidc?next=/books/book/%d" % pot)
        assert answer.url == books.url + "/book/%d" % pot
        assert visitor.signed_in()
        assert visitor.get("/logout").url == books.url + "/login"
        assert Kolibri.signed_out_with["post_logout_redirect_uri"] == books.url + "/login"
        assert Kolibri.signed_out_with["id_token_hint"].startswith("h.")
        assert not visitor.signed_in()


# ------------------------------------------------------------------------------ making a read-along book
@pytest.mark.skipif(not os.environ.get("READALONG_TEST_BOOK"), reason="needs a book and its recording")
def test_making_a_read_along_book(books):
    admin = books.visitor()
    admin.sign_in()
    with open(os.environ["READALONG_TEST_BOOK"], "rb") as f:
        text = f.read()
    with open(os.environ["READALONG_TEST_RECORDING"], "rb") as f:
        recording = f.read()
    token = admin.token("/")
    book = admin.upload("Tales.epub", text, token)
    admin.post("/upload", files={"btn-upload-format": ("Tales.mp3", recording)},
               data={"book_id": str(book), "csrf_token": token})
    assert 'id="btn-book-readalong"' in admin.get("/admin/book/%d" % book).text
    admin.post("/readalong/%d/make" % book, data={"audio_format": "mp3", "csrf_token": token})
    for _ in range(600):
        if 'id="readalongbtn"' in admin.get("/book/%d" % book).text:
            break
        time.sleep(1)
    else:
        raise AssertionError(admin.get("/ajax/emailstat").text)
    assert b".smil" in admin.get("/download/%d/epub/book.epub" % book).content
    # The book without audio is kept, and downloads as an EPUB
    original = admin.get("/download/%d/original_epub/book.epub" % book)
    assert ".epub" in original.headers["Content-Disposition"] and "original_epub" not in original.headers["Content-Disposition"]
    assert zipfile.ZipFile(io.BytesIO(original.content)).namelist() == zipfile.ZipFile(io.BytesIO(text)).namelist()
    # Nothing is left in the temporary folder
    left = [n for d in os.walk(books.env["TMPDIR"]) for n in d[1] + d[2] if n.startswith(("readalong-", "upload-"))]
    assert not left, left
