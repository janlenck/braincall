"""Prompt caching (#31): breakpoints on the tools, the static system prompt and the conversation."""
import copy
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest
from anthropic.types import ThinkingBlock, Usage

import brain as brain_mod
import tasks
from brain import CACHE, Brain, cached_tools, log_cache, system_text
from config import parse_access
from conftest import make_cfg
from test_brain import FakeMessages, StubHA, message, tool
from test_tasks import build, follow


@pytest.fixture
def cfg(tmp_path):
    return make_cfg(anthropic_api_key="test", owner_name="Jan Lenck", web_access=True, log_dir=str(tmp_path),
                    extra_prompt="Sag nie Moin.")


@pytest.fixture
def brain(cfg):
    return Brain(cfg, StubHA())


def run(brain, *msgs, access="admin", **kw):
    fake = FakeMessages(*msgs)
    brain.client = SimpleNamespace(messages=fake)
    messages = [{"role": "user", "content": "[System: test]"}]
    brain.turn(messages, lambda s: None, lambda: False, access=parse_access(access), **kw)
    return fake


class SnapshotMessages(FakeMessages):
    """Keeps every request as it was sent (the message list is changed later)."""
    def __init__(self, *msgs):
        super().__init__(*msgs)
        self.sent = []

    def stream(self, **kw):
        self.sent.append(copy.deepcopy(kw))
        return super().stream(**kw)


def marked(blocks) -> list:
    return [i for i, b in enumerate(blocks) if "cache_control" in b]


def at(monkeypatch, hour: int):
    """Brain's clock at the given hour."""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 9, hour, 5, tzinfo=tz)
    monkeypatch.setattr(brain_mod, "datetime", Clock)


# ---------------------------------------------------------------- tools
def test_breakpoint_on_the_last_tool_before_the_web_tools(brain):
    tools = cached_tools(brain.tools_for(parse_access("admin")))
    assert [t["name"] for t in tools][-2:] == ["web_search", "web_fetch"]
    assert marked(tools) == [len(tools) - 3] and tools[-3]["cache_control"] == CACHE


def test_breakpoint_on_the_last_tool_without_web(brain):
    tools = cached_tools(brain.tools_for(parse_access("guest"), web=False))
    assert marked(tools) == [len(tools) - 1]
    assert cached_tools([]) == []


def test_shared_tool_definitions_stay_unmarked(brain):
    cached_tools(brain.tools_for(parse_access("admin")))
    assert not any("cache_control" in t for t in brain.tools + [brain_mod.TOOL_HANGUP])


def test_tool_order_is_the_same_in_every_turn(brain):
    a = [t["name"] for t in brain.tools_for(parse_access("admin"))]
    assert a == [t["name"] for t in brain.tools_for(parse_access("admin"))]


# ---------------------------------------------------------------- system prompt
def test_time_and_web_limits_come_after_the_breakpoint(brain, monkeypatch):
    at(monkeypatch, 9)
    static, dynamic = brain.system_blocks("de", web=True, exhausted=("web_search",), access=parse_access("admin"))
    assert static["cache_control"] == CACHE and "cache_control" not in dynamic
    assert "Current time:" not in static["text"]
    assert dynamic["text"].endswith("Current time: Wednesday, 2026-12-09 09:05")  # the clock of the test
    assert "daily limit for web_search is used up" in dynamic["text"]
    assert "daily limit" not in static["text"]
    assert "Sag nie Moin." in static["text"]  # extra_prompt: from the configuration, the same in every call
    assert "LANGUAGE: Speak German." in static["text"]


@pytest.mark.parametrize("channel", ["phone", "voice", "text"])
def test_static_part_is_the_same_at_another_time(brain, monkeypatch, channel):
    at(monkeypatch, 9)
    first = brain.system_blocks("de", web=True, channel=channel, access=parse_access("admin"))
    at(monkeypatch, 17)
    later = brain.system_blocks("de", web=True, channel=channel, access=parse_access("admin"))
    assert first[0] == later[0] and first[1] != later[1]
    assert "{" not in system_text(later).replace("{\"", "")  # every placeholder filled


def test_turn_sends_the_breakpoints(brain):
    fake = run(brain, message(tool("ha_state", entity_id="sensor.temp"), stop="tool_use"), message("21 Grad."))
    assert len(fake.requests) == 2
    for request in fake.requests:
        assert request["cache_control"] == CACHE  # the conversation (automatic, moves along)
        assert marked(request["system"]) == [0]
        assert len(marked(request["tools"])) == 1  # three breakpoints of the four allowed
    assert fake.requests[0]["system"][0] == fake.requests[1]["system"][0]
    assert fake.requests[0]["tools"] == fake.requests[1]["tools"]


def test_brain_assist_and_mailbox_send_the_breakpoints(brain):
    fake = run(brain, message("Ist an."), channel="text")
    assert fake.requests[0]["cache_control"] == CACHE and marked(fake.requests[0]["system"]) == [0]
    fake = run(brain, message("Bitte um Rückruf."), call={"mailbox": True})
    assert [t["name"] for t in fake.requests[0]["tools"]] == ["hang_up"] and marked(fake.requests[0]["tools"]) == [0]


# ---------------------------------------------------------------- follow-up of planned calls
def test_follow_up_sends_the_breakpoints(tmp_path):
    brain = Brain(make_cfg(anthropic_api_key="test", log_dir=str(tmp_path)), StubHA())
    brain.tasks = tasks.TaskStore(tmp_path / "tasks.json", brain.cfg)
    task = build(follow_up=[{"step": "Termin eintragen", "tool": "ha_create_event"}])
    _, _, fake = follow(brain, task, message(tool("task_result", status="done", summary="Erledigt.")))
    request = fake.requests[0]
    assert request["cache_control"] == CACHE
    assert marked(request["system"]) == [0] and "Current time:" in request["system"][1]["text"]
    assert "Current time:" not in request["system"][0]["text"] and "{" not in system_text(request["system"])
    assert len(marked(request["tools"])) == 1


# ---------------------------------------------------------------- log
def test_cache_use_is_logged(caplog):
    caplog.set_level(logging.DEBUG, logger="brain")
    log_cache(Usage(input_tokens=12, output_tokens=40, cache_read_input_tokens=3100, cache_creation_input_tokens=250),
              "turn")
    log_cache(None)
    assert [r.getMessage() for r in caplog.records] == ["Cache turn: 3100 read, 250 written, 12 uncached input"]


# ---------------------------------------------------------------- thinking blocks
def test_thinking_is_kept_within_a_turn_and_dropped_before_the_next(brain, monkeypatch):
    """The API binds thinking blocks to the system prompt: with the clock one minute on it answers 400."""
    def types(request):
        return [b["type"] for m in request["messages"] if isinstance(m["content"], list) for b in m["content"]]

    def thinking(msg):
        msg.content.insert(0, ThinkingBlock(type="thinking", thinking="", signature="sig"))
        return msg

    fake = SnapshotMessages(thinking(message(tool("ha_state", entity_id="sensor.temp"), stop="tool_use")),
                            thinking(message("21 Grad.")), message("Gern."))
    brain.client = SimpleNamespace(messages=fake)
    messages = [{"role": "user", "content": "Wie warm ist es?"}]
    at(monkeypatch, 9)
    brain.turn(messages, lambda s: None, lambda: False, access=parse_access("admin"))
    assert types(fake.sent[1]) == ["thinking", "tool_use", "tool_result"]  # same turn: sent back as it came
    messages.append({"role": "user", "content": "Danke."})
    at(monkeypatch, 10)
    brain.turn(messages, lambda s: None, lambda: False, access=parse_access("admin"))
    assert fake.sent[1]["system"] != fake.sent[2]["system"]
    assert types(fake.sent[2]) == ["tool_use", "tool_result", "text"]


def test_message_with_only_thinking_keeps_its_place():
    messages = [{"role": "user", "content": "Hallo"},
                {"role": "assistant", "content": [{"type": "redacted_thinking", "data": "x"}]}]
    Brain._drop_thinking(messages)
    assert messages[1]["content"] == [{"type": "text", "text": "…"}]
