"""Limits per person (#106): who counts as whom, the counts per day and channel, the two levels, the fixed sentence
without Claude on the phone and in Brain Assist, and that the others are not affected."""
import json
from types import SimpleNamespace

import pytest
from anthropic.types import Usage

import assist
import limits
from brain import Brain
from config import parse_access
from conftest import make_cfg
from test_brain import FakeMessages, StubHA, message
from test_conversation import FakeBrain, make, utt

ADMIN, READ = parse_access("admin"), parse_access("read")


@pytest.fixture
def cfg():
    return make_cfg(anthropic_api_key="test", owner_name="Jan Lenck", country_code="49")


@pytest.fixture
def usage(cfg):
    return limits.Usage(cfg)


# ---------------------------------------------------------------- whom it counts for
@pytest.mark.parametrize("whom, key", [
    ({"contact": "c1", "ha_user": "Jan", "number": "0151111"}, "contact:c1"),  # the contact first
    ({"ha_user": " Jan ", "number": "0151111"}, "ha_user:jan"),
    ({"number": "+49 151 111"}, "number:0151111"),                          # +49 and 0 are the same number
    ({"number": "", "ha_device": "Flur Tablet"}, "ha_device:flur tablet"),
    ({}, "unknown"),
    (None, "unknown"),
])
def test_person_key(whom, key):
    assert limits.person_key(whom, "49") == key


def test_the_same_contact_counts_on_the_phone_and_in_assist(usage):
    phone = usage.meter({"contact": "c1", "number": "0151111"}, ADMIN, "phone")
    chat = usage.meter({"contact": "c1", "ha_user": "Jan"}, ADMIN, "assist")
    phone.message()
    chat.message()
    chat.add(tokens=100)
    assert usage.totals("contact:c1") == {"messages": 2, "tokens": 100, "searches": 0, "fetches": 0}
    person = usage.today()["contact:c1"]
    assert person["phone"]["messages"] == 1 and person["assist"] == {"messages": 1, "tokens": 100, "searches": 0,
                                                                      "fetches": 0}


# ---------------------------------------------------------------- the store
def test_usage_survives_a_restart_and_starts_over_the_next_day(cfg, usage, monkeypatch):
    usage.meter({"contact": "c1"}, ADMIN, "phone", name="Jan").add(tokens=5, searches=1)
    assert limits.Usage(cfg).totals("contact:c1")["tokens"] == 5
    data = json.loads(usage.path.read_text(encoding="utf-8"))
    assert data["people"]["contact:c1"]["name"] == "Jan" and data["people"]["contact:c1"]["admin"] is True
    monkeypatch.setattr(limits.Usage, "_today", lambda self: "2099-01-01")
    later = limits.Usage(cfg)
    assert later.totals("contact:c1")["tokens"] == 0
    history = [json.loads(line) for line in later.history.read_text(encoding="utf-8").splitlines()]
    assert history[0]["day"] == data["day"] and history[0]["people"]["contact:c1"]["phone"]["tokens"] == 5


def test_broken_usage_file_counts_from_zero(cfg, usage):
    usage.path.write_text("nonsense", encoding="utf-8")
    assert limits.Usage(cfg).totals("contact:c1")["messages"] == 0


# ---------------------------------------------------------------- the two levels
def test_admins_and_everyone_else_have_their_own_limits(cfg, usage):
    cfg.update(max_messages_per_day=3, max_messages_per_day_others=1)
    jan = usage.meter({"contact": "c1"}, ADMIN, "phone")
    maryna = usage.meter({"contact": "c2"}, READ, "phone")
    jan.message()
    maryna.message()
    assert maryna.over() == limits.DAY and jan.over() == ""
    jan.message()
    jan.message()
    assert jan.over() == limits.DAY


def test_a_star_rule_counts_as_everyone_else_even_with_admin(usage):
    assert usage.meter({"number": "0170"}, ADMIN, "phone", rule=True).admin is False
    assert usage.meter({"number": "0170"}, ADMIN, "phone").admin is True


def test_defaults_of_the_issue(cfg, usage):
    admin, other = usage.meter({"contact": "a"}, ADMIN, "assist"), usage.meter({"contact": "b"}, READ, "assist")
    assert [admin.limit(o) for o in ("max_messages_per_conversation", "max_messages_per_day", "max_tokens_per_day",
                                     "web_max_searches_per_day", "web_max_fetches_per_day")] == [
        50, 300, 5_000_000, 50, 50]
    assert [other.limit(o) for o in ("max_messages_per_conversation", "max_messages_per_day", "max_tokens_per_day",
                                     "web_max_searches_per_day", "web_max_fetches_per_day")] == [
        20, 50, 1_000_000, 10, 10]


def test_tokens_per_day(cfg, usage):
    cfg.update(max_tokens_per_day_others=1000)
    m = usage.meter({"contact": "c2"}, READ, "phone")
    m.add(tokens=999)
    assert m.over() == ""
    m.add(tokens=1)
    assert m.over() == limits.DAY


def test_messages_per_conversation_only_in_assist(cfg, usage):
    cfg.update(max_messages_per_conversation_others=2, max_messages_per_day_others=0)
    chat, phone = usage.meter({"contact": "c2"}, READ, "assist"), usage.meter({"contact": "c2"}, READ, "phone")
    for m in (chat, phone):
        m.message()
        m.message()
    assert chat.over() == limits.CONVERSATION and phone.over() == ""
    # a new conversation starts again
    assert usage.meter({"contact": "c2"}, READ, "assist").over() == ""


def test_zero_is_no_limit(cfg, usage):
    cfg.update(max_messages_per_day_others=0, max_tokens_per_day_others=0, max_messages_per_conversation_others=0,
               web_max_searches_per_day_others=0)
    m = usage.meter({"contact": "c2"}, READ, "assist")
    for _ in range(100):
        m.message()
    m.add(tokens=10**9, searches=1000)
    assert m.over() == "" and m.web_left()[0] is None
    assert "100 messages" in m.describe() and "1,000/10 fetches" not in m.describe()


@pytest.mark.parametrize("reason, lang, phone, text", [
    (limits.DAY, "de", False, "Für heute ist das Limit erreicht, ich kann erst morgen wieder helfen."),
    (limits.DAY, "en", True, "The limit for today has been reached, I can only help again tomorrow. I'll hang up "
                             "now. Bye!"),
    (limits.CONVERSATION, "uk", False, "Ця розмова досягла ліміту. Будь ласка, почніть нову."),
    (limits.DAY, "fr", False, "Für heute ist das Limit erreicht, ich kann erst morgen wieder helfen."),
])
def test_sentence(reason, lang, phone, text):
    assert limits.sentence(reason, lang, phone) == text


# ---------------------------------------------------------------- Brain counts what a turn uses
def test_a_turn_counts_its_tokens_for_the_person(cfg):
    brain = Brain(cfg, StubHA())
    brain.client = SimpleNamespace(messages=FakeMessages(message("Hallo.")))
    m = brain.usage.meter({"contact": "c1"}, ADMIN, "assist")
    brain.turn([{"role": "user", "content": "Hi"}], lambda s: None, lambda: False, access=ADMIN, meter=m)
    assert brain.usage.totals("contact:c1")["tokens"] == 2  # input 1, output 1 in the fake response
    assert brain.usage.totals(limits.SYSTEM)["tokens"] == 0


def test_tokens_per_response():
    """Weighted by price (#120): cache reads 0.1, cache writes 1.25, input and output in full; rounded once."""
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_creation_input_tokens=None,
                            cache_read_input_tokens=100)
    assert limits.tokens_of(usage) == 25 and limits.tokens_of(None) == 0
    # the skill from the issue: 75,622 read, 1,768 written, 14 input, 417 output = 77,821 raw
    usage = SimpleNamespace(input_tokens=14, output_tokens=417, cache_creation_input_tokens=1768,
                            cache_read_input_tokens=75622)
    assert limits.tokens_of(usage) == 10203
    assert sum(limits.raw_tokens(usage).values()) == 77821


@pytest.mark.parametrize("usage, tokens", [
    (SimpleNamespace(input_tokens=7, output_tokens=3), 10),  # no cache fields
    (SimpleNamespace(input_tokens=None, output_tokens=4, cache_creation_input_tokens=None,
                     cache_read_input_tokens=None), 4),
    (SimpleNamespace(input_tokens=0, output_tokens=0, cache_creation_input_tokens=0, cache_read_input_tokens=0), 0),
    (SimpleNamespace(input_tokens="x", output_tokens=2, cache_read_input_tokens=30), 5),
])
def test_tokens_without_cache_fields_or_none(usage, tokens):
    assert limits.tokens_of(usage) == tokens


def test_a_turn_counts_cached_tokens_at_their_price_and_logs_the_raw_ones(cfg, caplog):
    brain = Brain(cfg, StubHA())
    answer = message("Hallo.")
    answer.usage = Usage(input_tokens=14, output_tokens=417, cache_creation_input_tokens=1768,
                         cache_read_input_tokens=75622)
    brain.client = SimpleNamespace(messages=FakeMessages(answer))
    m = brain.usage.meter({"contact": "c1"}, ADMIN, "phone", name="Jan")
    with caplog.at_level("DEBUG", logger="brain"):
        brain.turn([{"role": "user", "content": "Hi"}], lambda s: None, lambda: False, access=ADMIN, meter=m)
    assert brain.usage.totals("contact:c1")["tokens"] == 10203
    assert ("10,203 tokens in this turn (weighted; raw 75,622 cache read, 1,768 cache written, 14 input, 417 output)"
            in caplog.text)


def test_ordinary_requests_reach_the_message_limit_before_the_token_limit(cfg, usage):
    """Defaults for everyone else: 50 messages, 1,000,000 tokens. A message of about 47,000 raw tokens, mostly read
    from the cache (#120), no longer stops a person after about 20 messages."""
    request = SimpleNamespace(input_tokens=10, output_tokens=200, cache_creation_input_tokens=900,
                              cache_read_input_tokens=15000)
    m = usage.meter({"contact": "c2"}, READ, "phone")  # only the daily limits, not those of a conversation
    for n in range(1, 51):
        assert m.over() == "", n
        m.message()
        for _ in range(3):  # three requests (tool rounds) per message
            m.add(tokens=limits.tokens_of(request))
    assert sum(limits.raw_tokens(request).values()) * 3 > 47000
    assert m.over() == limits.DAY
    today = usage.totals("contact:c2")
    assert today["messages"] == 50 and today["tokens"] < 1_000_000


# ---------------------------------------------------------------- Brain Assist
CALLERS = [
    {"id": "c1", "number": "0151111", "ha_user": "Jan", "name": "Jan Lenck", "access": "admin"},
    {"id": "c2", "ha_user": "Maryna", "name": "Maryna", "access": "read"},
    {"ha_user": "*", "access": "admin"},
]


def converse(brain, text, user, *msgs, cid=""):
    fake = FakeMessages(*msgs)
    brain.client = SimpleNamespace(messages=fake)
    events = []
    assist.converse(brain, brain.cfg, brain.store, assist.parse({"text": text, "user_name": user,
                                                                  "conversation_id": cid}),
                    events.append, lambda: False, "Jan", usage=brain.usage)
    return "".join(e["text"] for e in events if e["type"] == "text"), fake, events


@pytest.fixture
def brain():
    b = Brain(make_cfg(anthropic_api_key="test", owner_name="Jan Lenck", callers=CALLERS), StubHA())
    b.store = assist.Conversations()
    return b


def test_assist_over_the_daily_limit_gets_a_fixed_sentence_without_claude(brain):
    brain.cfg.update(max_messages_per_day_others=1)
    answer, fake, _ = converse(brain, "Wie warm ist es?", "Maryna", message("21 Grad."))
    assert answer == "21 Grad." and len(fake.requests) == 1
    answer, fake, events = converse(brain, "Und draußen?", "Maryna")
    assert fake.requests == []
    assert answer == "Für heute ist das Limit erreicht, ich kann erst morgen wieder helfen."
    assert events[-1]["continue_conversation"] is False
    # the others are not affected
    answer, fake, _ = converse(brain, "Wie warm ist es?", "Jan", message("21 Grad."))
    assert answer == "21 Grad." and len(fake.requests) == 1


def test_assist_messages_per_conversation(brain):
    brain.cfg.update(max_messages_per_conversation_others=2)
    for text in ("Wie warm ist es?", "Und im Bad?"):
        answer, _, events = converse(brain, text, "Maryna", message("21 Grad."), cid="ha-1")
        assert answer == "21 Grad."
    answer, fake, _ = converse(brain, "Und in der Küche?", "Maryna", cid="ha-1")
    assert fake.requests == [] and answer.startswith("Dieses Gespräch hat sein Limit erreicht.")
    # in English, as it is written
    answer, _, _ = converse(brain, "What about the kitchen?", "Maryna", cid="ha-1")
    assert answer == "This conversation has reached its limit. Please start a new one."
    # a new conversation goes on
    answer, _, _ = converse(brain, "Und in der Küche?", "Maryna", message("19 Grad."), cid="ha-2")
    assert answer == "19 Grad."


def test_assist_star_rule_uses_the_limits_of_everyone_else(brain):
    brain.cfg.update(max_messages_per_day=5, max_messages_per_day_others=1)
    converse(brain, "Wie warm ist es?", "Gast", message("21 Grad."))
    answer, fake, _ = converse(brain, "Und draußen?", "Gast")
    assert fake.requests == [] and "Limit" in answer


def test_phone_and_assist_count_together(brain):
    brain.cfg.update(max_messages_per_day=2)
    brain.usage.meter({"contact": "c1", "number": "0151111"}, ADMIN, "phone").message()
    converse(brain, "Wie warm ist es?", "Jan", message("21 Grad."))
    answer, fake, _ = converse(brain, "Und draußen?", "Jan")
    assert fake.requests == [] and "Limit" in answer


# ---------------------------------------------------------------- phone
def test_phone_caller_over_the_limit_hears_a_fixed_sentence_and_the_call_ends(cfg):
    fake = FakeBrain()  # no turn may run: the script is empty
    s = make(fake)
    s.meter = limits.Usage(s.cfg).meter({"contact": "c2"}, READ, "phone")
    s.cfg.update(max_messages_per_day_others=1)
    s.meter.message()
    utt(s, "Wie warm ist es?")
    messages = [{"role": "user", "content": "[System: intro]"}]
    assert s._answer(messages, []) is True
    s.wait_spoken()
    assert fake.seen == []
    assert s.speech.synthesized == ["Für heute ist das Limit erreicht, ich kann erst morgen wieder helfen. Ich lege "
                                    "jetzt auf. Tschüss!"]
    assert any("Daily limit of Jan reached" in line for line in s.transcript)


def test_phone_answers_count_as_messages(cfg):
    def answer(ctx):
        ctx.say("21 Grad.")
        return False

    s = make(FakeBrain(answer, answer))
    s.meter = limits.Usage(s.cfg).meter({"contact": "c2"}, READ, "phone")
    s._answer([{"role": "user", "content": "[System: intro]"}], [])  # the greeting turn is no message
    assert s.meter.usage.totals("contact:c2")["messages"] == 0
    utt(s, "Wie warm ist es?")
    s._answer([{"role": "user", "content": "[System: intro]"}], [])  # takes what was said meanwhile
    assert s.meter.usage.totals("contact:c2")["messages"] == 1
    assert s.brain.kw["meter"] is s.meter  # tokens and web count for the caller


# ---------------------------------------------------------------- review of #115
def test_a_new_day_is_archived_once_also_without_a_count(cfg, usage, monkeypatch):
    usage.meter({"contact": "c1"}, ADMIN, "phone").add(tokens=5)
    monkeypatch.setattr(limits.Usage, "_today", lambda self: "2099-01-01")
    limits.Usage(cfg).totals("contact:c1")  # only read: the day changes here
    limits.Usage(cfg).totals("contact:c1")  # after a restart
    assert len(usage.history.read_text(encoding="utf-8").splitlines()) == 1


def test_assist_rule_as_on_the_phone(brain):
    """An entry with "*" in any field is a rule (config.is_rule), in Assist as on the phone."""
    person = assist.identify(make_cfg(callers=[{"ha_user": "Jan", "number": "*", "access": "admin"}]).callers,
                             assist.parse({"text": "x", "user_name": "Jan"}))
    assert person["rule"] is True
    assert assist.identify(brain.cfg.callers, assist.parse({"text": "x", "user_name": "Jan"}))["rule"] is False


def test_assist_level_follows_a_changed_contact(brain):
    brain.cfg.update(max_messages_per_day=5, max_messages_per_day_others=1)
    converse(brain, "Wie warm ist es?", "Maryna", message("21 Grad."), cid="ha-1")
    callers = [dict(c) for c in CALLERS]
    callers[1]["access"] = "admin"  # made an admin while the conversation runs
    brain.cfg["callers"] = make_cfg(callers=callers).callers
    answer, fake, _ = converse(brain, "Und draußen?", "Maryna", message("5 Grad."), cid="ha-1")
    assert answer == "5 Grad." and len(fake.requests) == 1


def test_phone_limit_sentence_in_english_with_language_auto():
    s = make(FakeBrain())
    s.language, s.last_text = "auto", "What's the temperature in the kitchen?"
    s.meter = limits.Usage(s.cfg).meter({"contact": "c2"}, READ, "phone")
    s.cfg.update(max_messages_per_day_others=1)
    s.meter.message()
    with s._answer_lock:
        s._thinking = True  # the turn has begun: speech now would restart it
    s.restart.set()
    assert s._limit_reached([]) is True
    assert s.speech.synthesized == ["The limit for today has been reached, I can only help again tomorrow. I'll hang "
                                    "up now. Bye!"]
    assert s._thinking is False and not s.restart.is_set()
