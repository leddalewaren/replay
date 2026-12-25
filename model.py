"""Sends one page of text to a model in Microsoft Foundry and returns its reply.

The model is chosen by name, because the model behind a judge changes how good the judge is.
"""

import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import openai
from azure.identity import (
    AuthenticationRecord,
    InteractiveBrowserCredential,
    TokenCachePersistenceOptions,
    get_bearer_token_provider,
)

SCOPE = "https://ai.azure.com/.default"
SIGN_IN_RECORD = Path(__file__).with_name(".sign-in.json")  # which account to use; holds no password or token


@dataclass(frozen=True)
class Model:
    deployment: str  # the name Foundry gave it
    dollars_in: float  # per million tokens, Microsoft's list price in December 2026
    dollars_out: float
    tokens_per_minute: int  # the limit on a free account


MODELS = {
    "gpt-oss-120b": Model("gpt-oss-120b", 0.15, 0.60, 50_000),
    "gpt-4.1-mini": Model("gpt-4.1-mini-1", 0.40, 1.60, 100_000),
}


@dataclass(frozen=True)
class Reply:
    text: str
    tokens_in: int
    tokens_out: int


class SetupProblem(Exception):
    """Something the person running this has to fix."""


def connect():
    """Sign in to Foundry. A browser opens the first time only, then the Mac's Keychain remembers."""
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


def ask(client, model, page, shape=None, longest_reply=2500):
    """One page in, one reply out. `shape` is the form the reply has to have."""
    request = {
        "model": MODELS[model].deployment,
        "input": page,
        "max_output_tokens": longest_reply,
        "store": False,  # Foundry keeps no copy
    }
    if shape:
        request["text"] = {"format": {"type": "json_schema", "name": "reply", "strict": True, "schema": shape}}
    response = client.responses.create(**request)
    return Reply(response.output_text, response.usage.input_tokens, response.usage.output_tokens)


def cost(model, tokens_in, tokens_out):
    """In dollars, at list price."""
    price = MODELS[model]
    return (tokens_in * price.dollars_in + tokens_out * price.dollars_out) / 1_000_000
