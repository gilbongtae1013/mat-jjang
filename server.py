"""대결 로컬 서버. 실행: python server.py"""

import hashlib
import hmac
import json
import mimetypes
import secrets
import sqlite3
import sys
import time
import unicodedata
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, nickname TEXT UNIQUE NOT NULL,
    salt BLOB NOT NULL, password_hash BLOB NOT NULL, virtual_phone TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS queue (
    user_id INTEGER PRIMARY KEY REFERENCES users(id), neighborhood TEXT NOT NULL,
    joined INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY, a INTEGER NOT NULL REFERENCES users(id),
    b INTEGER NOT NULL REFERENCES users(id), neighborhood TEXT NOT NULL,
    result_a TEXT, result_b TEXT, winner INTEGER REFERENCES users(id),
    CHECK(a != b)
);
"""


class ApiError(Exception):
    def __init__(self, message, status=400):
        self.message = message
        self.status = status


def clean(value):
    return " ".join(unicodedata.normalize("NFC", value).split()) if isinstance(value, str) else ""


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)


def format_virtual_phone(digits):
    if not isinstance(digits, str) or len(digits) != 8 or not digits.isascii() or not digits.isdecimal():
        raise ApiError("가상 전화번호의 000 뒤 숫자 8자리를 입력해 주세요.")
    return f"000-{digits[:4]}-{digits[4:]}"


def prepare_database(db):
    db.executescript(SCHEMA)
    # 기존 계정도 그대로 쓸 수 있도록 가상 번호 열만 추가합니다.
    columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
    if "virtual_phone" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN virtual_phone TEXT")
        db.commit()


def active_match(db, user_id):
    return db.execute(
        "SELECT * FROM matches WHERE winner IS NULL AND (a=? OR b=?)", (user_id, user_id)
    ).fetchone()


def state(db, user):
    if user is None:
        return {"user": None}
    uid = user["id"]
    match = active_match(db, uid)
    waiting = db.execute("SELECT neighborhood FROM queue WHERE user_id=?", (uid,)).fetchone()
    rows = db.execute("""
        SELECT m.id, m.neighborhood, m.winner, opponent.nickname AS opponent
        FROM matches m JOIN users opponent ON opponent.id=CASE WHEN m.a=? THEN m.b ELSE m.a END
        WHERE (m.a=? OR m.b=?) AND m.winner IS NOT NULL ORDER BY m.id DESC
    """, (uid, uid, uid))
    history = [dict(row) | {"won": row["winner"] == uid} for row in rows]
    current = None
    if match:
        side = "a" if match["a"] == uid else "b"
        other = "b" if side == "a" else "a"
        opponent = db.execute(
            "SELECT nickname, virtual_phone FROM users WHERE id=?", (match[other],)
        ).fetchone()
        current = {
            "id": match["id"], "opponent": opponent["nickname"],
            "opponentPhone": opponent["virtual_phone"],
            "neighborhood": match["neighborhood"], "result": match["result_" + side],
            "opponentSubmitted": match["result_" + other] is not None,
        }
    return {
        "user": user["nickname"], "virtualPhone": user["virtual_phone"], "match": current,
        "waiting": waiting["neighborhood"] if waiting else None, "history": history,
    }


def join_queue(db, uid, neighborhood):
    if not 1 <= len(neighborhood) <= 60:
        raise ApiError("동네 이름을 1~60자로 입력해 주세요.")
    if active_match(db, uid):
        raise ApiError("진행 중인 대결의 결과를 먼저 입력해 주세요.", 409)
    opponent = db.execute(
        "SELECT user_id FROM queue WHERE neighborhood=? AND user_id!=? ORDER BY joined LIMIT 1",
        (neighborhood, uid),
    ).fetchone()
    if not opponent:
        db.execute(
            "INSERT INTO queue VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
            "neighborhood=excluded.neighborhood, joined=excluded.joined",
            (uid, neighborhood, time.time_ns()),
        )
        return
    # 동시에 신청해도 같은 사람을 두 대결에 넣지 않도록 한 거래로 처리합니다.
    other = opponent["user_id"]
    db.execute("DELETE FROM queue WHERE user_id IN (?, ?)", (uid, other))
    db.execute("INSERT INTO matches(a, b, neighborhood) VALUES (?, ?, ?)", (other, uid, neighborhood))


def report_result(db, uid, data):
    match = active_match(db, uid)
    if not match or match["id"] != data.get("id"):
        raise ApiError("진행 중인 대결을 다시 확인해 주세요.", 409)
    result = data.get("result")
    if result not in ("win", "loss"):
        raise ApiError("승리 또는 패배를 선택해 주세요.")
    side = "a" if match["a"] == uid else "b"
    other = "b" if side == "a" else "a"
    opponent_result = match["result_" + other]
    winner = None
    if opponent_result and opponent_result != result:
        winner = uid if result == "win" else match[other]
    db.execute(f"UPDATE matches SET result_{side}=?, winner=? WHERE id=?", (result, winner, match["id"]))


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, body, content_type, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, body, cookie=None):
        self.send_data(status, json.dumps(body, ensure_ascii=False).encode(), "application/json; charset=utf-8", cookie)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/state":
            self.handle_api(path)
            return
        files = {"/": "index.html", "/index.html": "index.html", "/style.css": "style.css", "/app.js": "app.js"}
        if path not in files:
            self.send_error(404)
            return
        name = files[path]
        self.send_data(200, (ROOT / name).read_bytes(), mimetypes.guess_type(name)[0] + "; charset=utf-8")

    def do_POST(self):
        self.handle_api(urlsplit(self.path).path)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
            return body
        except ValueError:
            raise ApiError("입력 내용을 확인해 주세요.") from None

    def handle_api(self, path):
        db = self.server.db
        try:
            if self.command == "POST":
                # 다른 사이트에서 로그인 쿠키를 이용해 요청하지 못하게 합니다.
                origin = self.headers.get("Origin")
                if origin and origin != "http://" + self.headers.get("Host", ""):
                    raise ApiError("이 화면에서 다시 시도해 주세요.", 403)
                if self.headers.get_content_type() != "application/json":
                    raise ApiError("지원하지 않는 요청 형식입니다.", 415)
                data = self.read_json()
            else:
                data = {}
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("session")
            token = cookie.value if cookie else ""
            user = db.execute("""
                SELECT u.id, u.nickname, u.virtual_phone FROM sessions s JOIN users u ON u.id=s.user_id
                WHERE s.token=? AND s.expires>?
            """, (token, int(time.time()))).fetchone()
            with db:
                response, cookie = self.route(db, path, data, user, token)
            self.send_json(200, response, cookie)
        except ApiError as error:
            self.send_json(error.status, {"error": error.message})

    def route(self, db, path, data, user, token):
        if path == "/api/state" and self.command == "GET":
            return state(db, user), None
        if path in ("/api/signup", "/api/login"):
            return self.authenticate(db, path, data, token)
        if not user:
            raise ApiError("로그인해 주세요.", 401)
        uid = user["id"]
        if path == "/api/logout":
            db.execute("DELETE FROM sessions WHERE token=?", (token,))
            db.execute("DELETE FROM queue WHERE user_id=?", (uid,))
            return {"user": None}, "session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
        if path == "/api/queue":
            join_queue(db, uid, clean(data.get("neighborhood")))
        elif path == "/api/cancel":
            db.execute("DELETE FROM queue WHERE user_id=?", (uid,))
        elif path == "/api/result":
            report_result(db, uid, data)
        else:
            raise ApiError("요청을 찾을 수 없습니다.", 404)
        return state(db, user), None

    def authenticate(self, db, path, data, previous_token):
        name = clean(data.get("nickname"))
        password = data.get("password")
        if not 2 <= len(name) <= 24 or not isinstance(password, str) or not 10 <= len(password) <= 128:
            raise ApiError("별명은 2~24자, 비밀번호는 10~128자로 입력해 주세요.")
        account = db.execute("SELECT * FROM users WHERE nickname=?", (name,)).fetchone()
        digits = data.get("virtualPhone")
        if path == "/api/signup":
            virtual_phone = format_virtual_phone(digits)
            if account:
                raise ApiError("이미 사용 중인 별명입니다.", 409)
            salt = secrets.token_bytes(16)
            db.execute(
                "INSERT INTO users(nickname, salt, password_hash, virtual_phone) VALUES (?, ?, ?, ?)",
                (name, salt, password_hash(password, salt), virtual_phone),
            )
            account = db.execute("SELECT * FROM users WHERE nickname=?", (name,)).fetchone()
        else:
            salt = account["salt"] if account else bytes(16)
            digest = password_hash(password, salt)
            if not account or not hmac.compare_digest(account["password_hash"], digest):
                raise ApiError("별명 또는 비밀번호를 확인해 주세요.", 401)
            # 번호가 없는 기존 계정만 인증에 성공한 후 번호를 등록합니다.
            if not account["virtual_phone"] and digits:
                db.execute("UPDATE users SET virtual_phone=? WHERE id=?",
                           (format_virtual_phone(digits), account["id"]))
                account = db.execute("SELECT * FROM users WHERE id=?", (account["id"],)).fetchone()
        now = int(time.time())
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE token=? OR expires<=?", (previous_token, now))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token, account["id"], now + 43200))
        cookie = f"session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200"
        return state(db, account), cookie


def main():
    # 테스트에서는 메모리 DB를 선택해 실제 계정 파일을 건드리지 않습니다.
    db_path = ":memory:" if "--memory" in sys.argv else ROOT / "match.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        prepare_database(db)
        with HTTPServer(("127.0.0.1", 8765), Handler) as server:
            server.db = db
            print("http://127.0.0.1:8765", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()
