"""The page where a person judges answers, one at a time, next to the data. It runs on this Mac only.

label.py uses it for the ten answers that a person judges blind. booth.py uses it for answers that the AI
judges have flagged. Every verdict is saved at once, so you can stop and carry on later.
"""

import contextlib
import csv
import json
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import evidence

PORT = 8030
PAGE = Path(__file__).with_name("desk.html")
COLUMNS = ("id", "verdict", "note", "when")


def read_saved(path):
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as file:
        return {row["id"]: row for row in csv.DictReader(file)}


def save(saved, path):
    path.parent.mkdir(exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        writer.writerows(saved.values())


class Desk:
    """Some answers to judge, where to save the verdicts, and what to show.

    `words` has the heading, the rules and the buttons. `beside(answer)` gives anything extra to show with an
    answer, and `at_the_end(saved)` gives the last page.
    """

    def __init__(self, answers, path, words, at_the_end, beside=lambda answer: {}):
        self.answers, self.path, self.words = answers, path, words
        self.at_the_end, self.beside = at_the_end, beside
        self.saved = read_saved(path)
        self.lock = threading.Lock()

    def state(self):
        """What the page may show now. The last page comes only when every answer has a verdict."""
        done = [one for one in self.answers if one["id"] in self.saved]
        if len(done) == len(self.answers):
            return {"finished": self.at_the_end(self.saved)}
        one = next(one for one in self.answers if one["id"] not in self.saved)
        case = {
            "number": len(done) + 1,
            "of": len(self.answers),
            "can_go_back": bool(done),
            "id": one["id"],
            "question": one["question"],
            "asked_at": evidence.read_asked_at(one["asked_at"]).isoformat(),
            "answer": one["answer"],
            "sheet": evidence.sheet(one),
        }
        return self.words | case | self.beside(one)

    def decide(self, name, verdict, note):
        allowed = [choice["verdict"] for choice in self.words["choices"]]
        if name in [one["id"] for one in self.answers] and verdict in allowed:
            when = datetime.now().strftime("%Y-%m-%d %H:%M")
            with self.lock:
                self.saved[name] = {"id": name, "verdict": verdict, "note": note.strip()[:500], "when": when}
                save(self.saved, self.path)

    def go_back(self):
        with self.lock:
            done = [one["id"] for one in self.answers if one["id"] in self.saved]
            if done:
                del self.saved[done[-1]]
                save(self.saved, self.path)


def server(desk, port=PORT):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/state":
                self.reply(desk.state())
            elif self.path == "/":
                self.reply(PAGE.read_bytes(), "text/html")
            else:
                self.send_error(404)

        def do_POST(self):
            # Only this page may save. Another website open in the same browser can't.
            if self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
                self.send_error(403)
                return
            sent = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 10_000)) or b"{}")
            if self.path == "/save":
                desk.decide(sent.get("id"), sent.get("verdict"), str(sent.get("note", "")))
            elif self.path == "/back":
                desk.go_back()
            self.reply(desk.state())

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def open_page(desk):
    address = f"http://127.0.0.1:{PORT}"
    try:
        running = server(desk)
    except OSError:
        print(f"A page like this is already open at {address}. Close its small window first.")
        webbrowser.open(address)
        return
    print(f"Open at {address}. Your verdicts are saved as you go. Close this window when you're done.")
    threading.Timer(0.5, webbrowser.open, [address]).start()
    with contextlib.suppress(KeyboardInterrupt):
        running.serve_forever()
