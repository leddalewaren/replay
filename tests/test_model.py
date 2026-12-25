import json
import subprocess

import pytest

import model


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """Claude Code replaced by a list of replies. Notes what it was started with."""
    fake = tmp_path / "claude"
    fake.touch()
    monkeypatch.setattr(model, "CLAUDE", fake)
    monkeypatch.setattr(model.time, "sleep", lambda seconds: None)
    started, replies = [], []

    def run(command, **options):
        started.append((command, options))
        return subprocess.CompletedProcess(command, 0, stdout=replies.pop(0))

    monkeypatch.setattr(model.subprocess, "run", run)
    return started, replies


GOOD = {
    "structured_output": {"1": {"problem": "none"}},
    "usage": {
        "input_tokens": 2,
        "cache_creation_input_tokens": 5000,
        "cache_read_input_tokens": 0,
        "output_tokens": 90,
    },
    "total_cost_usd": 0.0015,
}


def test_claude_gets_the_page_and_nothing_else_from_this_mac(claude, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret")
    started, replies = claude
    replies.append(json.dumps(GOOD))
    reply = model.connect("claude-haiku")("the page", {"type": "object"})
    assert (json.loads(reply.text), reply.tokens_in, reply.dollars) == ({"1": {"problem": "none"}}, 5002, 0.0015)
    command, options = started[0]
    assert options["input"] == "the page" and set(options["env"]) == {"HOME", "USER", "PATH"}
    for name in ("--tools", "--setting-sources"):
        assert command[command.index(name) + 1] == ""
    assert "claude-haiku-5-5" in command and "--no-session-persistence" in command


def test_claude_is_asked_again_when_it_is_busy_and_then_it_is_a_problem(claude):
    _, replies = claude
    busy = json.dumps({"is_error": True, "result": "limit reached"})
    replies += [busy, "not json", json.dumps(GOOD)]
    assert model.connect("claude-haiku")("page", {}).tokens_out == 90
    replies += [busy, busy, busy]
    with pytest.raises(model.SetupProblem, match="limit reached"):
        model.connect("claude-haiku")("page", {})


def test_foundry_is_asked_to_keep_no_copy(monkeypatch):
    requests = []

    class Client:
        responses = property(lambda self: self)

        def create(self, **request):
            requests.append(request)
            usage = type("Usage", (), {"input_tokens": 1_000_000, "output_tokens": 0})
            return type("Response", (), {"output_text": "{}", "usage": usage})

    monkeypatch.setattr(model, "_sign_in", Client)
    assert model.connect("gpt-oss-120b")("page", {}, room=2).dollars == pytest.approx(0.15)
    assert requests[0]["store"] is False and requests[0]["max_output_tokens"] == 5600


def test_the_sign_in_only_goes_to_microsoft(monkeypatch):
    monkeypatch.setenv("AZURE_TENANT_ID", "tenant")
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://ai.azure.com.example.com/api/projects/x")
    ask = model.connect("gpt-oss-120b")  # nothing is opened yet, so that saved results can be read by anyone
    with pytest.raises(model.SetupProblem):
        ask("page", {})


def test_the_pace_stays_under_the_limit():
    clock = [0.0]
    pace = model.Pace(100, clock=lambda: clock[0], sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    for _ in range(3):
        pace.wait_for(60)
    assert clock[0] == 120  # one a minute, because two together would pass 100
    model.Pace(0, sleep=None).wait_for(10**9)  # no limit, no waiting
