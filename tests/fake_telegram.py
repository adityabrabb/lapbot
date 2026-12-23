"""A Telegram of our own, for tests that run the whole program.

It behaves like the real one where that matters: messages wait until they are
confirmed with a higher offset, a question stays open while nothing happens,
and of two programs that read the same bot one is turned away.
"""

from __future__ import annotations

import json
import threading
import time
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "123456789:AAFakeFakeFakeFakeFakeFakeFakeFakeFak"
BOT_NAME = "miras_laptop_bot"
OWNER = 4242


class FakeTelegramServer:
    def __init__(self) -> None:
        self.webhook = ""
        self.commands: list[dict] = []
        self.conflicts = 0
        self._sent: list[dict] = []
        self._waiting: list[dict] = []
        self._next_id = 900
        self._reader = 0
        self._changed = threading.Condition()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # ---- the phone -------------------------------------------------------
    def type(self, text: str, *, sender: int = OWNER, age: float = 0) -> None:
        """Somebody sends the bot a message."""
        with self._changed:
            self._next_id += 1
            self._waiting.append(
                {
                    "update_id": self._next_id,
                    "message": {
                        "message_id": self._next_id,
                        "from": {"id": sender, "is_bot": False, "first_name": "Mira"},
                        "chat": {"id": sender, "type": "private"},
                        "date": int(time.time() - age),
                        "text": text,
                    },
                }
            )
            self._changed.notify_all()

    def read(self, part: str, *, chat: int = OWNER, within: float = 15) -> str:
        """Wait for the next message to this chat that contains `part`, and
        forget the ones before it."""
        give_up = time.monotonic() + within
        with self._changed:
            while True:
                for number, message in enumerate(self._sent):
                    if message["chat_id"] == chat and part in message["text"]:
                        del self._sent[: number + 1]
                        return message["text"]
                left = give_up - time.monotonic()
                if left <= 0:
                    raise AssertionError(f"no {part!r} in {self._sent}")
                self._changed.wait(left)

    def heard_nothing(self, *, chat: int, during: float) -> bool:
        time.sleep(during)
        with self._changed:
            return all(message["chat_id"] != chat for message in self._sent)

    # ---- the calls -------------------------------------------------------
    def answer(self, method: str, values: dict) -> tuple[int, object]:
        if method == "getMe":
            return 200, {"id": 1, "is_bot": True, "username": BOT_NAME}
        if method == "getWebhookInfo":
            return 200, {"url": self.webhook}
        if method == "deleteWebhook":
            self.webhook = ""
            return 200, True
        if method == "setMyCommands":
            self.commands = values["commands"]
            return 200, True
        if method == "sendMessage":
            with self._changed:
                self._sent.append(values)
                self._changed.notify_all()
            return 200, {}
        if method == "getUpdates":
            return self._updates(int(values["offset"]), float(values["timeout"]))
        return 404, "Not Found"

    def _updates(self, offset: int, wait: float) -> tuple[int, object]:
        if self.webhook:
            return 409, "Conflict: can't use getUpdates method while webhook is active"
        give_up = time.monotonic() + wait
        with self._changed:
            self._reader += 1
            me = self._reader
            self._changed.notify_all()
            self._waiting = [u for u in self._waiting if u["update_id"] >= offset]
            while not self._waiting:
                left = give_up - time.monotonic()
                if left <= 0:
                    break
                self._changed.wait(left)
                if self._reader != me:
                    self.conflicts += 1
                    return 409, "Conflict: terminated by other getUpdates request"
            return 200, list(self._waiting)

    def _handler(fake):  # noqa: N805 - `self` is the request in there
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                values = json.loads(self.rfile.read(size) or b"{}")
                _, bot, method = self.path.split("/")
                if bot == f"bot{TOKEN}":
                    code, result = fake.answer(method, values)
                else:
                    code, result = 401, "Unauthorized"
                body: dict = {"ok": code == 200}
                if code == 200:
                    body["result"] = result
                else:
                    body.update(error_code=code, description=result)
                raw = json.dumps(body).encode()
                try:
                    self.send_response_only(code)
                    self.send_header("Date", formatdate(usegmt=True))
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:  # the bot hung up
                    return

            def log_message(self, *_args: object) -> None:
                """Stay quiet."""

        return Handler
