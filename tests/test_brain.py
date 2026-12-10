"""Brain: which tools a caller gets, tool execution, sentence splitting and the turn loop."""
import itertools
from types import SimpleNamespace

import pytest
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage

import brain as brain_mod
from brain import Brain, SentenceSplitter, system_text
from config import ACCESS, parse_access
from conftest import make_cfg


class StubHA:
    """Records calls; every tool returns a short text."""

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.calls = []

    def __getattr__(self, name):
        def method(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return f"{name} ok"
        return method


def names(tools):
    return {t["name"] for t in tools}


READ = {"ha_search", "ha_list", "ha_state", "ha_forecast", "ha_energy", "ha_statistics", "ha_history",
        "ha_automation", "ha_automations", "ha_events"}
SHOP = {"shopping_list", "shopping_edit"}


@pytest.fixture
def ha():
    return StubHA()


@pytest.fixture
def brain(ha):
    return Brain(make_cfg(anthropic_api_key="test", owner_name="Jan Lenck"), ha)


# ---------------------------------------------------------------- tools_for
@pytest.mark.parametrize("access, expected", [
    ("admin", {"hang_up", *READ, "ha_logbook", "ha_control", "ha_create_event", *SHOP}),
    ("guest", {"hang_up"}),
    ("read", {"hang_up", *READ}),
    ("calendar", {"hang_up", "ha_busy_times", "ha_create_event"}),
    ("read, calendar", {"hang_up", *READ, "ha_create_event"}),  # read sees details, no need for busy times
    ("shopping", {"hang_up", *SHOP}),
    ("shopping, calendar", {"hang_up", *SHOP, "ha_busy_times", "ha_create_event"}),
])
def test_tools_for(brain, access, expected):
    assert names(brain.tools_for(parse_access(access))) == expected


def test_no_access_combination_without_admin_can_control(brain):
    """The core promise: only admin may switch anything, whatever else is combined."""
    others = [a for a in ACCESS if a != "admin"]
    for n in range(1, len(others) + 1):
        for combo in itertools.combinations(others, n):
            tools = names(brain.tools_for(parse_access(list(combo))))
            assert "ha_control" not in tools, combo
            if "read" not in combo:
                assert not tools & READ, combo  # no details without read


def test_calendar_write_off(ha):
    b = Brain(make_cfg(anthropic_api_key="test", calendar_write=False), ha)
    assert "ha_create_event" not in names(b.tools_for(parse_access("calendar")))
    assert "ha_create_event" not in names(b.tools_for(parse_access("admin")))


def test_no_control_domains_means_no_control_tool(ha):
    b = Brain(make_cfg(anthropic_api_key="test", control_domains=[]), ha)
    assert "ha_control" not in names(b.tools_for(parse_access("admin")))


def test_without_home_assistant_only_hang_up():
    b = Brain(make_cfg(anthropic_api_key="test"), StubHA(enabled=False))
    for access in ("admin", "read", "calendar", "shopping", "guest"):
        assert names(b.tools_for(parse_access(access))) == {"hang_up"}, access


def test_busy_tool_names_the_owner(brain):
    busy = next(t for t in brain.tools_for(parse_access("calendar")) if t["name"] == "ha_busy_times")
    assert "Jan is busy" in busy["description"]
    assert "{owner}" in brain_mod.TOOL_BUSY["description"]  # the shared template stays untouched


# ---------------------------------------------------------------- _run_tool
def block(name, **inp):
    return SimpleNamespace(name=name, input=inp)


def test_run_tool_refuses_tools_not_given_to_the_caller(brain, ha):
    access = parse_access("guest")
    out = brain._run_tool(block("ha_control", entity_id="light.x", service="turn_on"),
                          brain.tools_for(access), access)
    assert out == "Not allowed in this call."
    assert ha.calls == []


def test_run_tool_create_event_is_restricted_for_non_admin(brain, ha):
    for access, restricted in (("calendar", True), ("admin", False)):
        ha.calls.clear()
        a = parse_access(access)
        brain._run_tool(block("ha_create_event", title="T", start="2030-01-01T10:00", confirmed=True),
                        brain.tools_for(a), a)
        assert ha.calls[0][0] == "create_event"
        assert ha.calls[0][2]["restricted"] is restricted


def test_run_tool_counts_restricted_bookings_per_call(brain, ha):
    ha.create_event = lambda *a, **k: ha.calls.append(k) or ("Added: T." if k["booked"] < 2 else "Not added")
    a = parse_access("calendar")
    counters = {}
    for _ in range(3):
        brain._run_tool(block("ha_create_event", title="T", start="2030-01-01T10:00", confirmed=True),
                        brain.tools_for(a), a, counters)
    assert [k["booked"] for k in ha.calls] == [0, 1, 2]
    assert counters == {"bookings": 2}  # the refused third booking does not count


def test_run_tool_admin_bookings_are_not_counted(brain, ha):
    ha.create_event = lambda *a, **k: "Added to Familie: T."
    a = parse_access("admin")
    counters = {}
    brain._run_tool(block("ha_create_event", title="T", start="2030-01-01T10:00", confirmed=True),
                    brain.tools_for(a), a, counters)
    assert counters == {}


def test_run_tool_forecast(brain, ha):
    a = parse_access("read")
    assert brain._run_tool(block("ha_forecast", type="hourly"), brain.tools_for(a), a) == "forecast ok"
    assert ha.calls == [("forecast", ("", "hourly"), {})]


def test_run_tool_energy_and_statistics(brain, ha):
    a = parse_access("read")
    tools = brain.tools_for(a)
    assert brain._run_tool(block("ha_energy", start="2026-10"), tools, a) == "energy ok"
    assert brain._run_tool(block("ha_statistics", entity_id="sensor.wp", start="2026-11-01", end="2026-11-02",
                                 period="day"), tools, a) == "statistics ok"
    assert ha.calls == [("energy", ("2026-10", "", ""), {}),
                        ("statistics", ("sensor.wp", "2026-11-01", "2026-11-02", "day"), {})]


def test_run_tool_history(brain, ha):
    a = parse_access("read")
    tools = brain.tools_for(a)
    assert brain._run_tool(block("ha_history", entity_id="cover.garage"), tools, a) == "history ok"
    assert brain._run_tool(block("ha_history", entity_id="cover.garage", hours=48), tools, a) == "history ok"
    assert brain._run_tool(block("ha_history", entity_id="lock.door", start="2026-11-07", end="2026-11-07"),
                           tools, a) == "history ok"
    assert ha.calls == [("history", ("cover.garage", None, "", ""), {}),
                        ("history", ("cover.garage", 48, "", ""), {}),
                        ("history", ("lock.door", None, "2026-11-07", "2026-11-07"), {})]


def test_run_tool_automation(brain, ha):
    a = parse_access("read")
    tools = brain.tools_for(a)
    assert brain._run_tool(block("ha_automation", entity_id="automation.heating"), tools, a) == "automation ok"
    assert brain._run_tool(block("ha_automation", entity_id="script.x", evaluate=False), tools, a) \
        == "automation ok"
    assert brain._run_tool(block("ha_automation", entity_id="automation.heating", detail="full"), tools, a) \
        == "automation ok"
    assert brain._run_tool(block("ha_automations", term="Wärmepumpe"), tools, a) == "automations ok"
    assert brain._run_tool(block("ha_automations"), tools, a) == "automations ok"
    assert ha.calls == [("automation", ("automation.heating", True), {"full": False}),
                        ("automation", ("script.x", False), {"full": False}),
                        ("automation", ("automation.heating", True), {"full": True}),
                        ("automations", ("Wärmepumpe",), {}), ("automations", ("",), {})]


@pytest.mark.parametrize("access", ["guest", "calendar", "shopping"])
def test_automation_not_for_callers_without_read(brain, ha, access):
    a = parse_access(access)
    assert brain._run_tool(block("ha_automation", entity_id="automation.heating"), brain.tools_for(a), a) \
        == "Not allowed in this call."
    assert brain._run_tool(block("ha_automations"), brain.tools_for(a), a) == "Not allowed in this call."
    assert ha.calls == []


@pytest.mark.parametrize("access", ["guest", "calendar", "shopping"])
def test_history_not_for_callers_without_read(brain, ha, access):
    a = parse_access(access)
    assert brain._run_tool(block("ha_history", entity_id="cover.garage"), brain.tools_for(a), a) \
        == "Not allowed in this call."
    assert ha.calls == []


def test_run_tool_logbook_for_admins(brain, ha):
    a = parse_access("admin")
    tools = brain.tools_for(a)
    assert brain._run_tool(block("ha_logbook"), tools, a) == "logbook ok"
    assert brain._run_tool(block("ha_logbook", start="2026-11-07", query="Waschmaschine"), tools, a) == "logbook ok"
    assert brain._run_tool(block("ha_logbook", hours=6, entity_id="cover.garage", states=True), tools, a) \
        == "logbook ok"
    assert ha.calls == [("logbook", (None, "", "", "", "", False), {}),
                        ("logbook", (None, "2026-11-07", "", "", "Waschmaschine", False), {}),
                        ("logbook", (6, "", "", "cover.garage", "", True), {})]


@pytest.mark.parametrize("access", ["read", "read, calendar, shopping", "guest", "calendar", "shopping"])
def test_logbook_only_for_admins(brain, ha, access):
    """#124: not part of read, and refused in _call_tool even if the tool were in the list."""
    a = parse_access(access)
    assert "ha_logbook" not in names(brain.tools_for(a))
    assert brain._run_tool(block("ha_logbook"), brain.tools_for(a), a) == "Not allowed in this call."
    assert brain._run_tool(block("ha_logbook"), brain.tools_for(parse_access("admin")), a) \
        == "Not allowed in this call."
    assert ha.calls == []


def test_logbook_not_in_follow_up_tools(brain):
    task = {"follow_up": [{"tool": t} for t in ("ha_logbook", "ha_events", "shopping_list")]}
    assert "ha_logbook" not in names(brain.follow_up_tools(task))


def test_prompt_on_the_logbook(brain):
    prompt = brain.system("de")
    assert "ha_logbook" in prompt and "never add a name or detail" in prompt


@pytest.mark.parametrize("access", ["guest", "calendar", "shopping"])
def test_energy_not_for_callers_without_read(brain, ha, access):
    a = parse_access(access)
    assert brain._run_tool(block("ha_energy"), brain.tools_for(a), a) == "Not allowed in this call."
    assert ha.calls == []


def test_run_tool_passes_arguments(brain, ha):
    a = parse_access("admin")
    brain._run_tool(block("ha_control", entity_id="cover.garage", service="open_cover", confirmed=1),
                    brain.tools_for(a), a)
    assert ha.calls == [("call_service", ("cover.garage", "open_cover", {}, True), {})]


def test_run_tool_errors_become_text(brain, ha):
    def boom(*a, **k):
        raise RuntimeError("HA down")
    ha.search = boom
    a = parse_access("admin")
    assert brain._run_tool(block("ha_search", query="x"), brain.tools_for(a), a) == "Error: HA down"


# ---------------------------------------------------------------- SentenceSplitter
def split(*chunks):
    out = []
    s = SentenceSplitter(out.append)
    for c in chunks:
        s.feed(c)
    before_flush = list(out)
    s.flush()
    return before_flush, out, s


def test_splitter_emits_sentences_while_streaming():
    before, out, _ = split("Hallo Jan. Wie geht ", "es dir heute? Gut")
    assert before == ["Hallo Jan. Wie geht es dir heute?"]  # "Hallo Jan." alone is too short
    assert out == before + ["Gut"]


def test_splitter_needs_whitespace_after_punctuation():
    _, out, _ = split("Es sind 21.5 Grad. Um 14:30 Uhr kommt die Sonne.")
    assert out == ["Es sind 21.5 Grad.", "Um 14:30 Uhr kommt die Sonne."]


def test_splitter_strips_markdown():
    _, out, _ = split("**Wichtig:** Das Licht ist an. ## Ende")
    assert out == ["Wichtig: Das Licht ist an.", "Ende"]


def test_splitter_detects_hang_up_written_as_text():
    _, out, s = split("Tschüss, bis bald! [Tool call: hang_up] ")
    assert out == ["Tschüss, bis bald!"]
    assert s.fake_hangup


def test_splitter_system_note_is_not_a_hang_up():
    _, out, s = split("Ich lege gleich auf, keine Sorge. [System: test]")
    assert out == ["Ich lege gleich auf, keine Sorge."]
    assert not s.fake_hangup


def test_splitter_does_not_cut_after_an_initial():
    """#65: "Ich habe Jan T." - pause - "dreimal angerufen"."""
    before, out, _ = split("Ich habe Jan T. dreimal angerufen, aber nur die Mailbox erreicht. Soll ich es später ",
                           "noch einmal versuchen? Das geht z. B. am Montag. Ende")
    assert out == ["Ich habe Jan T. dreimal angerufen, aber nur die Mailbox erreicht.",
                   "Soll ich es später noch einmal versuchen?", "Das geht z. B. am Montag.", "Ende"]
    assert before == out[:3]
    _, out, _ = split("Wir fahren mit der Linie A. Sie kommt um 8 Uhr.")  # merged, said in one go: no harm
    assert out == ["Wir fahren mit der Linie A. Sie kommt um 8 Uhr."]


@pytest.mark.parametrize("text, sentences", [
    ("Der Termin ist am 14. November um 18 Uhr. Passt das?", ["Der Termin ist am 14. November um 18 Uhr.",
                                                              "Passt das?"]),
    ("Wir sehen uns Freitag, 14. November. Bis dann!", ["Wir sehen uns Freitag, 14. November.", "Bis dann!"]),
    ("Frei sind der 1. und 2. Dezember, sonst nichts.", ["Frei sind der 1. und 2. Dezember, sonst nichts."]),
    ("Die Wohnung liegt im 3. Stock. Soll ich?", ["Die Wohnung liegt im 3. Stock.", "Soll ich?"]),
    ("Es ist 18 Uhr 30. Soll ich das Licht anmachen?", ["Es ist 18 Uhr 30.", "Soll ich das Licht anmachen?"]),
    ("Er wurde beim Rennen 3. Dann fuhr er heim.", ["Er wurde beim Rennen 3.", "Dann fuhr er heim."]),
    ("Das war im Jahr 2026. Danach war Ruhe.", ["Das war im Jahr 2026.", "Danach war Ruhe."]),
    # review of #68: indefinite articles and possessives, Markdown around the number or the month
    ("Wir machen einen 2. Versuch. Passt das?", ["Wir machen einen 2. Versuch.", "Passt das?"]),
    ("Das ist unser 3. Anlauf heute. Okay.", ["Das ist unser 3. Anlauf heute.", "Okay."]),
    ("Wir sehen uns Freitag, 14. **November** um 18 Uhr. Bis dann!", ["Wir sehen uns Freitag, 14. November um 18 Uhr.",
                                                                      "Bis dann!"]),
    ("Wir sehen uns Freitag, **14**. November um 18 Uhr. Bis dann!", ["Wir sehen uns Freitag, 14. November um 18 Uhr.",
                                                                      "Bis dann!"]),
])
def test_splitter_does_not_cut_after_an_ordinal(text, sentences):
    """#67: "Der Termin ist am 14." - pause - "November um 18 Uhr"."""
    before, out, _ = split(text)
    assert out == sentences and before == sentences[:-1]


def test_splitter_waits_for_the_word_after_a_number_only_until_it_is_complete():
    out = []
    s = SentenceSplitter(out.append)
    for chunk, emitted in (("Ich habe einen Platz frei, Montag 3. ", 0), ("Dez", 0), ("ember um 9 Uhr. ", 1),
                           ("Es ist dann 18 Uhr 30.", 1), (" ", 1), ("Soll", 1), (" ich das Licht anmachen?", 2)):
        s.feed(chunk)
        assert len(out) == emitted, (chunk, out)
    s.feed(" Gut")
    s.flush()
    assert out == ["Ich habe einen Platz frei, Montag 3. Dezember um 9 Uhr.", "Es ist dann 18 Uhr 30.",
                   "Soll ich das Licht anmachen?", "Gut"]


@pytest.mark.parametrize("after", [";-)", ":)", "😉", "–", "..."])
def test_splitter_does_not_wait_for_a_word_that_does_not_come(after):
    """Review of #68: a smiley after "18 Uhr 30." held back the whole answer until flush()."""
    before, out, _ = split(f"Es ist jetzt 18 Uhr 30. {after} Soll ich das Licht anmachen? Dann sag Bescheid. ")
    assert before == out and len(out) == 3  # all of it while streaming, nothing left for the end
    assert out[0] == "Es ist jetzt 18 Uhr 30." and out[1].endswith("Soll ich das Licht anmachen?")


def test_splitter_waits_while_markdown_before_the_next_word_streams():
    out = []
    s = SentenceSplitter(out.append)
    for chunk in ("Wir sehen uns Freitag, 14. ", "**", "Nov", "ember** um 18 Uhr. "):
        s.feed(chunk)
    assert out == ["Wir sehen uns Freitag, 14. November um 18 Uhr."]


def test_splitter_flushes_a_number_at_the_end_of_the_answer():
    before, out, _ = split("Wir zählen bis 30. ")
    assert before == [] and out == ["Wir zählen bis 30."]  # waiting for a next word that never comes


def test_splitter_never_reads_out_emojis_and_smileys(brain):
    _, out, _ = split("Jeder Tag ist willkommen ;-) 😉 Bis bald 👍🏽. Es ist 14:30 Uhr :) Tschüss ☀️!")
    assert out == ["Jeder Tag ist willkommen Bis bald.", "Es ist 14:30 Uhr Tschüss!"]
    assert "Zwinkersmiley" in brain.system("de")  # and not named in words either


def test_splitter_cuts_long_text_at_a_comma():
    text = "Das ist ein sehr langer Satz ohne Punkt, " * 6
    before, out, _ = split(text)
    assert before and before[0].endswith(",")
    assert "".join(out).replace(" ", "") == text.replace(" ", "")


# ---------------------------------------------------------------- _repair
def test_repair_fills_missing_tool_results():
    msgs = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "a"}, {"type": "tool_use", "id": "b"}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "x"}]},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "c"}]},
        {"role": "user", "content": "caller text"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "d"}]},
    ]
    Brain._repair(msgs)
    assert [b["tool_use_id"] for b in msgs[2]["content"]] == ["b", "a"]
    assert msgs[4]["content"][0]["tool_use_id"] == "c"
    assert msgs[4]["content"][1] == {"type": "text", "text": "caller text"}
    assert msgs[6] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "d", "content": "Not executed (aborted)."}]}


# ---------------------------------------------------------------- turn
def message(*content, stop="end_turn"):
    blocks = [TextBlock(type="text", text=c) if isinstance(c, str) else c for c in content]
    return Message(id="m", type="message", role="assistant", model="test", content=blocks, stop_reason=stop,
                   stop_sequence=None, usage=Usage(input_tokens=1, output_tokens=1))


def tool(name, id_="t1", **inp):
    return ToolUseBlock(type="tool_use", id=id_, name=name, input=inp)


class FakeStream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        """Events like the SDK's MessageStream: a start per block, text in pieces of 7 characters."""
        for i, b in enumerate(self.msg.content):
            self.snapshot = self.msg.content[:i + 1]
            yield SimpleNamespace(type="content_block_start", index=i, content_block=b)
            if b.type == "text":
                for j in range(0, len(b.text), 7):
                    yield SimpleNamespace(type="text", text=b.text[j:j + 7])

    @property
    def current_message_snapshot(self):
        return SimpleNamespace(content=getattr(self, "snapshot", []))

    def get_final_message(self):
        return self.msg


class FakeMessages:
    def __init__(self, *msgs):
        self.msgs = list(msgs)
        self.requests = []

    def stream(self, **kw):
        self.requests.append(kw)
        return FakeStream(self.msgs.pop(0))


def run_turn(brain, *msgs, access="admin", abort=lambda: False):
    fake = FakeMessages(*msgs)
    brain.client = SimpleNamespace(messages=fake)
    said, actions = [], []
    messages = [{"role": "user", "content": "[System: test]"}]
    hang = brain.turn(messages, said.append, abort, access=parse_access(access), actions=actions)
    return hang, said, messages, actions, fake


# ---------------------------------------------------------------- channels (Brain Assist, #50)
def test_phone_prompt_is_head_rules_and_tail():
    assert brain_mod.BASE_PROMPT == brain_mod.PHONE_HEAD + brain_mod.HA_RULES + brain_mod.PHONE_TAIL
    assert brain_mod.BASE_PROMPT.startswith("You are {name}, {owner}'s AI assistant")
    assert "you are on a phone call right now" in brain_mod.PHONE_HEAD
    assert 'call the tool "hang_up"' in brain_mod.PHONE_TAIL and "{tasks}" in brain_mod.PHONE_TAIL


@pytest.mark.parametrize("channel, has, lacks", [
    ("phone", ["phone call", "hang_up", "Phone rules"], ["Markdown is fine"]),
    ("voice", ["voice assistant of Home Assistant", "no markdown", "keeps listening"], ["hang_up", "phone call"]),
    ("text", ["chat of Home Assistant", "Markdown is fine", "a list or a table"], ["hang_up", "read out loud"]),
])
def test_system_prompt_per_channel(brain, channel, has, lacks):
    system = brain.system("de", channel=channel)
    assert "use ha_automation" in system and "Current time:" in system  # the tool rules are shared
    assert "{" not in system.replace("{\"", "")  # every placeholder filled (the rules quote JSON like {"item": …})
    for text in has:
        assert text in system, text
    for text in lacks:
        assert text not in system, text


def test_turn_in_a_chat_passes_text_through(brain):
    fake = FakeMessages(message("**Küche:** 19 °C, siehe [Doku](https://example.org/a)."))
    brain.client = SimpleNamespace(messages=fake)
    said = []
    brain.turn([{"role": "user", "content": "[System: test]"}], said.append, lambda: False,
               access=parse_access("admin"), channel="text")
    assert "".join(said) == "**Küche:** 19 °C, siehe [Doku](https://example.org/a)."
    assert "hang_up" not in names(fake.requests[0]["tools"])


def test_turn_reports_tool_results(brain):
    fake = FakeMessages(message(tool("ha_state", entity_id="sensor.temp"), stop="tool_use"), message("21 Grad."))
    brain.client = SimpleNamespace(messages=fake)
    results = []
    brain.turn([{"role": "user", "content": "[System: test]"}], lambda s: None, lambda: False,
               access=parse_access("admin"), on_tool_result=lambda block, out: results.append((block.name, out)))
    assert results == [("ha_state", "get_state ok")]


def test_summary_of_an_assist_conversation_is_not_called_a_phone_call(brain):
    asked = []

    def create(**kw):
        asked.append(kw["messages"][0]["content"])
        return message("Jan hat das Licht im Flur eingeschaltet.")

    brain.client = SimpleNamespace(messages=SimpleNamespace(create=create))
    transcript = ["Jan via Satellite: Mach das Licht im Flur an", "Claudine: Ist an."]
    assert brain.summarize(transcript, "Jan via Satellite", ["ha_control …"], "de", channel="voice") == (
        "Jan hat das Licht im Flur eingeschaltet.")
    brain.summarize(transcript, "Jan", [], "en", channel="text")
    brain.summarize(transcript, "Jan (0151)", [], "de")
    voice, text, phone = asked
    assert "in Home Assistant (spoken to a voice device)" in voice and "in German" in voice
    assert "Person: Jan via Satellite" in voice and "Actions: ha_control …" in voice
    assert "(typed in the chat)" in text and "in English" in text
    assert "phone call" not in voice + text and "Summarize this phone call" in phone and "Caller: Jan (0151)" in phone


def test_turn_plain_answer(brain):
    hang, said, messages, _, fake = run_turn(brain, message("Hallo Jan, wie kann ich helfen?"))
    assert hang is False
    assert said == ["Hallo Jan, wie kann ich helfen?"]
    assert messages[-1]["role"] == "assistant"
    assert "Current time" in system_text(fake.requests[0]["system"])


def test_turn_runs_tools_then_answers(brain, ha):
    hang, said, messages, actions, _ = run_turn(
        brain, message(tool("ha_state", entity_id="sensor.temp"), stop="tool_use"), message("Es sind 21 Grad."))
    assert hang is False
    assert ha.calls[0][0] == "get_state"
    assert messages[2] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "get_state ok"}]}
    assert said == ["Es sind 21 Grad."]
    assert actions == []  # reading is not an action


def test_turn_keeps_booking_count_across_turns(brain, ha):
    ha.create_event = lambda *a, **k: ha.calls.append(k["booked"]) or "Added: T."
    counters = {}
    for _ in range(2):
        brain.client = SimpleNamespace(messages=FakeMessages(
            message(tool("ha_create_event", title="T", start="2030-01-01T10:00", confirmed=True), stop="tool_use"),
            message("Eingetragen.")))
        brain.turn([{"role": "user", "content": "x"}], lambda s: None, lambda: False,
                   access=parse_access("calendar"), counters=counters)
    assert ha.calls == [0, 1]
    assert counters == {"bookings": 2}


def test_turn_records_changing_actions(brain):
    _, _, _, actions, _ = run_turn(
        brain, message(tool("shopping_edit", action="add", item="Milch"), stop="tool_use"), message("Erledigt."))
    assert actions == ['shopping_edit {"action": "add", "item": "Milch"} -> shopping_edit ok']


def test_turn_hang_up(brain):
    hang, said, *_ = run_turn(brain, message("Tschüss, bis bald!", tool("hang_up"), stop="tool_use"))
    assert hang is True
    assert said == ["Tschüss, bis bald!"]


def test_turn_hang_up_written_as_text(brain):
    hang, *_ = run_turn(brain, message("Tschüss, bis bald! [hang_up]"))
    assert hang is True


def test_turn_guest_gets_only_hang_up_and_cannot_use_other_tools(brain, ha):
    hang, _, messages, _, fake = run_turn(
        brain, message(tool("ha_control", entity_id="lock.door", service="unlock"), stop="tool_use"),
        message("Das darf ich leider nicht."), access="guest")
    assert names(fake.requests[0]["tools"]) == {"hang_up"}
    assert ha.calls == []
    assert messages[2]["content"][0]["content"] == "Not allowed in this call."


def test_turn_does_not_run_tool_cut_off_by_max_tokens(brain, ha):
    hang, _, messages, _, _ = run_turn(
        brain, message("Ich schalte", tool("ha_control", entity_id="light.x", service="turn_on"), stop="max_tokens"))
    assert hang is False
    assert ha.calls == []
    assert all(b["type"] != "tool_use" for b in messages[-1]["content"])


def test_turn_aborted_by_barge_in(brain):
    calls = iter([False, True])
    hang, said, messages, _, _ = run_turn(
        brain, message("Erster Satz ist hier. Zweiter Satz kommt nicht mehr."), abort=lambda: next(calls, True))
    assert hang is False
    assert messages[-1]["role"] == "assistant"
    assert messages[-1]["content"].endswith("[interrupted by the caller]")


def test_turn_hooks_time_tools_and_tokens(brain, ha):
    fake = FakeMessages(message(tool("ha_state", entity_id="sensor.temp"), stop="tool_use"),
                        message("Es sind 21 Grad."))
    brain.client = SimpleNamespace(messages=fake)
    seen, timed, tokens = [], [], []
    brain.turn([{"role": "user", "content": "x"}], lambda s: None, lambda: False, access=parse_access("admin"),
               before_tool=lambda b: seen.append(b.name) or True, after_tool=lambda n, s: timed.append(n),
               on_token=lambda: tokens.append(1))
    assert seen == ["ha_state"] and timed == ["ha_state"] and tokens


def test_turn_before_tool_can_stop_a_tool(brain, ha):
    fake = FakeMessages(message(tool("ha_control", entity_id="light.x", service="turn_on"), stop="tool_use"))
    brain.client = SimpleNamespace(messages=fake)
    messages = [{"role": "user", "content": "x"}]
    actions = []
    hang = brain.turn(messages, lambda s: None, lambda: False, access=parse_access("admin"), actions=actions,
                      before_tool=lambda b: False)
    assert hang is False and ha.calls == [] and actions == []
    assert messages[2]["content"][0]["content"] == "Not executed (aborted)."
    assert messages[-1]["role"] == "assistant" and "[interrupted by the caller]" in messages[-1]["content"]
    assert len(fake.requests) == 1


def test_turn_aborted_before_the_request(brain):
    fake = FakeMessages()
    brain.client = SimpleNamespace(messages=fake)
    messages = [{"role": "user", "content": "x"}]
    assert brain.turn(messages, lambda s: None, lambda: True) is False
    assert fake.requests == [] and messages[-1]["role"] == "assistant"


def test_system_prompt_mentions_waiting_phrases_only_with_fillers(brain):
    assert "waiting phrase" in brain.system()
    brain.cfg["fillers"] = False
    assert "waiting phrase" not in brain.system()
