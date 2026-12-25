"""A page on this Mac where a person judges answers by hand, by the same rules as the time judge.

    uv run python label.py        or double-click "Judge ten answers.command"

It shows one answer at a time, next to the data. Every verdict is saved at once, so you can stop and carry on
later. What the AI readers and the AI judge said stays hidden until all ten are done.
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
import exam
import judge

PORT = 8030
ADDRESS = f"http://127.0.0.1:{PORT}"
PAGE = Path(__file__).with_name("label.html")
SAVED = Path(__file__).with_name("exam") / "by_hand.csv"
COLUMNS = ("id", "verdict", "note", "when")
VERDICTS = ("pass", "fail", "not sure")


def read_saved(path=SAVED):
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as file:
        return {row["id"]: row for row in csv.DictReader(file)}


def save(saved, path=SAVED):
    path.parent.mkdir(exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        writer.writerows(saved.values())


def judge_verdicts(chosen):
    """What the AI judge said about these, on the larger model. Verdicts for an older page don't count."""
    saved = exam.read_results(exam.results_path("time", "gpt-oss-120b"))
    pages = {one["id"]: judge.page_id(judge.fill_in("time", one)) for one in chosen}
    return {name: saved[name, 1] for name, page in pages.items() if saved.get((name, 1), {}).get("page") == page}


def state(chosen, key, saved, judged=None):
    """What the page may show. Nobody else's verdict is in here until all are done."""
    done = [one["id"] for one in chosen if one["id"] in saved]
    if len(done) < len(chosen):
        one = next(one for one in chosen if one["id"] not in saved)
        return {
            "number": len(done) + 1,
            "of": len(chosen),
            "can_go_back": bool(done),
            "id": one["id"],
            "question": one["question"],
            "asked_at": evidence.read_asked_at(one["asked_at"]).isoformat(),
            "answer": one["answer"],
            "sheet": evidence.sheet(one),
        }
    judged = judge_verdicts(chosen) if judged is None else judged
    rows = []
    for one in chosen:
        name = one["id"]
        ai = judged.get(name, {})
        rows.append(
            {
                "question": one["question"],
                "answer": one["answer"],
                "you": saved[name]["verdict"],
                "note": saved[name]["note"],
                "readers": "fail" if key[name]["verdict"] == "wrong" else "pass",
                "readers_said": key[name]["data_says"],
                "judge": ai.get("verdict", "not asked"),
                "judge_said": " ".join(judge.reasons(ai)) if ai else "",
            }
        )
    return {"finished": rows}


def serve():
    answers, key = exam.load("practice")
    chosen = exam.ten(answers)
    names = [one["id"] for one in chosen]
    saved = read_saved()
    lock = threading.Lock()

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
                self.reply(state(chosen, key, saved))
            elif self.path == "/":
                self.reply(PAGE.read_bytes(), "text/html")
            else:
                self.send_error(404)

        def do_POST(self):
            # Only this page may save. Another website open in the same browser can't.
            if self.headers.get("Origin") != ADDRESS:
                self.send_error(403)
                return
            sent = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 10_000)) or b"{}")
            with lock:
                if self.path == "/save" and sent.get("id") in names and sent.get("verdict") in VERDICTS:
                    note = str(sent.get("note", "")).strip()[:500]
                    when = datetime.now().strftime("%Y-%m-%d %H:%M")
                    saved[sent["id"]] = {"id": sent["id"], "verdict": sent["verdict"], "note": note, "when": when}
                elif self.path == "/back" and any(name in saved for name in names):
                    del saved[[name for name in names if name in saved][-1]]
                save(saved)
            self.reply(state(chosen, key, saved))

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("127.0.0.1", PORT), Handler)


def main():
    try:
        server = serve()
    except OSError:
        print(f"It's already open: {ADDRESS}")
        webbrowser.open(ADDRESS)
        return
    print(f"Open at {ADDRESS}. Your verdicts are saved as you go. Close this window when you're done.")
    threading.Timer(0.5, webbrowser.open, [ADDRESS]).start()
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == "__main__":
    main()
