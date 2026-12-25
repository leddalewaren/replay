"""Sends one page of text to a model and returns its reply.

The model is chosen by name, because the model behind a judge decides a lot about how good the judge is. The
agent that gets judged runs on OpenAI's gpt-4.1-mini, so the main judge comes from another company.
"""

import json
import os
import subprocess
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

SCOPE = "https://ai.azure.com/.default"
SIGN_IN_RECORD = Path(__file__).with_name(".sign-in.json")  # which account to use; holds no password or token
CLAUDE = Path.home() / ".local" / "bin" / "claude"
SECONDS = 180


@dataclass(frozen=True)
class Model:
    name: str  # what its company calls it
    where: str  # "claude" for Claude Code on this Mac's plan, "foundry" for Microsoft Foundry
    at_once: int  # how many pages to send at the same time
    dollars_in: float = 0.0  # per million tokens, Microsoft's list price in December 2026
    dollars_out: float = 0.0
    tokens_per_minute: int = 0  # the limit on a free Foundry account
    longest_reply: int = 0  # in tokens. Foundry counts this against the limit, even when the reply is short


MODELS = {
    "claude-haiku": Model("claude-haiku-5-5", "claude", at_once=6),
    "gpt-oss-120b": Model("gpt-oss-120b", "foundry", 8, 0.15, 0.60, 50_000, 2800),
    "gpt-4.1-mini": Model("gpt-4.1-mini-1", "foundry", 8, 0.40, 1.60, 100_000, 1500),
}


MAIN, SECOND = "claude-haiku", "gpt-oss-120b"


@dataclass(frozen=True)
class Reply:
    text: str
    tokens_in: int
    tokens_out: int
    dollars: float  # at list price. For Claude nothing is billed, because it runs on a plan


class SetupProblem(Exception):
    """Something the person running this has to fix."""


def connect(name):
    """A function that sends a page to this model: ask(page, shape, room) gives a Reply.

    `shape` is the form the reply has to have. `room` = 2 allows a reply twice as long. Nothing is opened before
    the first question, so saved results can be read without an account.
    """
    return _claude(MODELS[name]) if MODELS[name].where == "claude" else _foundry(MODELS[name])


# ── Claude, through Claude Code ──────────────────────────────────────────────


def _claude(model):
    # Nothing from this Mac's settings goes along: no tools, no notes, no keys.
    env = {"HOME": str(Path.home()), "USER": os.environ.get("USER", ""), "PATH": f"{CLAUDE.parent}:/usr/bin:/bin"}
    fixed = [
        *(str(CLAUDE), "-p", "--model", model.name, "--output-format", "json", "--no-session-persistence"),
        *("--tools", "", "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands"),
        *("--system-prompt", "You check answers carefully, and reply in the form you are given."),
    ]

    def ask(page, shape, room=1):
        if not CLAUDE.exists():
            raise SetupProblem(f"Claude Code is not at {CLAUDE}.")
        command = [*fixed, "--json-schema", json.dumps(shape)]
        problem = ""
        for pause in (0, 10, 40):
            time.sleep(pause)
            try:
                done = subprocess.run(
                    command,
                    input=page,
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=tempfile.gettempdir(),
                    timeout=SECONDS,
                )
                reply = json.loads(done.stdout)
            except (subprocess.TimeoutExpired, ValueError) as error:
                problem = f"{type(error).__name__}"
                continue
            if reply.get("is_error"):
                problem = str(reply.get("result"))[:300]
                continue
            used = reply["usage"]
            tokens_in = sum(used.get(f"{kind}input_tokens") or 0 for kind in ("", "cache_creation_", "cache_read_"))
            text = json.dumps(reply["structured_output"]) if "structured_output" in reply else str(reply.get("result"))
            return Reply(text, tokens_in, used["output_tokens"], reply.get("total_cost_usd", 0.0))
        raise SetupProblem(f"Claude did not answer three times in a row. {problem}")

    return ask


# ── Models in Microsoft Foundry ──────────────────────────────────────────────


def _foundry(model):
    clients, signing_in = [], threading.Lock()

    def ask(page, shape, room=1):
        with signing_in:
            if not clients:
                clients.append(_sign_in())
        response = clients[0].responses.create(
            model=model.name,
            input=page,
            max_output_tokens=model.longest_reply * room,
            store=False,  # Foundry keeps no copy
            text={"format": {"type": "json_schema", "name": "reply", "strict": True, "schema": shape}},
        )
        used = response.usage
        dollars = (used.input_tokens * model.dollars_in + used.output_tokens * model.dollars_out) / 1_000_000
        return Reply(response.output_text, used.input_tokens, used.output_tokens, dollars)

    return ask


def _sign_in():
    """Sign in to Foundry. A browser opens the first time only, then the Mac's Keychain remembers."""
    import openai
    from azure.identity import (
        AuthenticationRecord,
        InteractiveBrowserCredential,
        TokenCachePersistenceOptions,
        get_bearer_token_provider,
    )

    endpoint = os.environ.get("FOUNDRY_PROJECT_ENDPOINT", "").strip().rstrip("/")
    tenant = os.environ.get("AZURE_TENANT_ID", "").strip()
    address = urlparse(endpoint)
    # The sign-in is sent to this address, so only Microsoft's own will do.
    if address.scheme != "https" or not (address.hostname or "").endswith(".ai.azure.com") or not tenant:
        raise SetupProblem("Fill in .env first, and run commands with: uv run --env-file .env python ...")

    record = None
    if SIGN_IN_RECORD.exists():
        record = AuthenticationRecord.deserialize(SIGN_IN_RECORD.read_text())
    credential = InteractiveBrowserCredential(
        tenant_id=tenant,
        login_hint=os.environ.get("AZURE_SIGN_IN_EMAIL") or None,
        cache_persistence_options=TokenCachePersistenceOptions(name="gridpulse-foundry"),
        authentication_record=record,
    )
    if record is None:
        SIGN_IN_RECORD.write_text(credential.authenticate(scopes=[SCOPE]).serialize())
    return openai.OpenAI(
        base_url=f"{endpoint}/openai/v1",
        api_key=get_bearer_token_provider(credential, SCOPE),
        max_retries=6,  # waits as long as Foundry asks when it is busy
    )


class Pace:
    """Keeps the last 60 seconds under the model's limit, so that Foundry doesn't turn us away."""

    def __init__(self, tokens_per_minute, clock=time.monotonic, sleep=time.sleep):
        self.limit, self.clock, self.sleep = tokens_per_minute, clock, sleep
        self.recent = deque()  # (when, tokens)
        self.lock = threading.Lock()

    def wait_for(self, tokens):
        if not self.limit:
            return
        while True:
            with self.lock:
                now = self.clock()
                while self.recent and now - self.recent[0][0] >= 60:
                    self.recent.popleft()
                if not self.recent or sum(used for _, used in self.recent) + tokens <= self.limit:
                    self.recent.append((now, tokens))
                    return
                pause = self.recent[0][0] + 60 - now
            self.sleep(max(pause, 0.05))


def estimate_tokens(text):
    """On the high side, because our data is mostly digits."""
    return len(text) // 3 + 1
