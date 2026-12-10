"""General notes in the Brain Memory store (#123): preferences.md (how the assistant talks, in every conversation)
and profile.md (facts, admins only); taught by an admin after a read-back and a yes."""
from types import SimpleNamespace

import pytest

import assist
import brainmemory
import notes as notes_mod
from brain import Brain, system_text
from config import parse_access
from conftest import make_cfg
from test_brain import FakeMessages, StubHA, ToolUseBlock, message, names

ADMIN, READ, GUEST = (parse_access(a) for a in ("admin", "read", "guest"))


def note_edit(id_="n1", **inp):
    return ToolUseBlock(type="tool_use", id=id_, name="note_edit", input=inp)


@pytest.fixture
def store(tmp_path):
    return brainmemory.Store(tmp_path / "memory")


@pytest.fixture
def brain(store):
    b = Brain(make_cfg(anthropic_api_key="test", owner_name="Jan Lenck"), StubHA())
    b.notes = notes_mod.Notes(store)
    return b


def run(brain, *msgs, access=ADMIN, messages=None, counters=None, channel="phone"):
    brain.client = SimpleNamespace(messages=FakeMessages(*msgs))
    messages = messages if messages is not None else [{"role": "user", "content": "Merk dir was"}]
    counters = {} if counters is None else counters
    brain.turn(messages, lambda s: None, lambda: False, access=access, counters=counters, channel=channel,
               call={"number": "0151111", "name": "Jan Lenck"})
    return messages, counters


def result(messages):
    return next(b["content"] for m in reversed(messages) if m["role"] == "user" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_result")


def taught(brain, **inp):
    """Read back, then the caller's yes."""
    msgs, counters = run(brain, message(note_edit(**inp), stop="tool_use"), message("Soll ich das merken?"))
    first = result(msgs)
    msgs.append({"role": "user", "content": "Ja."})
    run(brain, message(note_edit("n2", **inp, confirmed=True), stop="tool_use"), message("Gemerkt."),
        messages=msgs, counters=counters)
    return first, result(msgs)


DU = {"action": "add", "kind": "preference", "text": "Sprich alle mit Du an"}


def test_a_preference_is_stored_after_a_yes_and_applies_everywhere(brain, store):
    first, stored = taught(brain, **DU)
    assert first.startswith("Checked, NOT stored yet") and "remember “Sprich alle mit Du an”" in first
    assert stored.startswith("Noted: “Sprich alle mit Du an”") and "every conversation" in stored
    text, version = store.read("preferences.md")
    assert text == ("---\nname: Preferences\ndescription: How the assistant talks, in every conversation (no personal "
                    "content)\n---\n- Sprich alle mit Du an\n")
    # in the next call and in Brain Assist, for everyone, guests too: it holds nothing personal
    for access in (ADMIN, READ, GUEST):
        for channel in ("phone", "voice", "text"):
            prompt = brain.system(access=access, channel=channel)
            assert "(1) Sprich alle mit Du an" in prompt and "never what you may do" in prompt


def test_taught_on_the_phone_applies_in_brain_assist(brain, store):
    taught(brain, **DU)
    brain.cfg["callers"] = make_cfg(callers=[{"ha_user": "Maryna", "name": "Maryna", "access": "read"}]).callers
    fake = FakeMessages(message("Hallo Maryna, was kann ich für dich tun?"))
    brain.client = SimpleNamespace(messages=fake)
    assist.converse(brain, brain.cfg, assist.Conversations(), assist.parse({"text": "Hallo", "user_name": "Maryna"}),
                    lambda e: None, lambda: False, "Jan")
    assert "Sprich alle mit Du an" in system_text(fake.requests[0]["system"])


def test_nothing_is_stored_without_a_yes(brain, store):
    msgs, counters = run(brain, message(note_edit(**DU, confirmed=True), stop="tool_use"),
                         message(note_edit("n2", **DU, confirmed=True), stop="tool_use"), message("Soll ich?"),
                         messages=[{"role": "user", "content": "Ja, merk dir: sprich alle mit Du an"}])
    outs = [b["content"] for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"]]
    assert outs[0].startswith("Not stored: the phone system had not read this back")
    assert outs[1].startswith("Not stored: this was read back, but the caller has not answered")
    assert store.read("preferences.md") is None
    msgs.append({"role": "user", "content": "Ja"})
    run(brain, message(note_edit("n3", **DU, confirmed=True), stop="tool_use"), message("Ok."), messages=msgs,
        counters=counters)
    assert result(msgs).startswith("Noted")


def test_facts_reach_admins_only(brain, store):
    _, stored = taught(brain, action="add", kind="fact", text="Der Müll wird dienstags abgeholt")
    assert stored.startswith("Noted") and "Only admins hear it" in stored
    assert "Der Müll wird dienstags abgeholt" in brain.system(access=ADMIN)
    for access in (READ, GUEST):
        assert "Müll" not in brain.system(access=access)
    assert store.read("profile.md")[0].startswith("---\nname: General notes\n")


def test_add_to_read_out_and_forget(brain, store):
    taught(brain, **DU)
    taught(brain, action="add", kind="preference", text="Antworte kurz")
    msgs, _ = run(brain, message(note_edit(action="show", kind="preference"), stop="tool_use"), message("…"))
    assert result(msgs) == "The preferences (how you talk):\n1. Sprich alle mit Du an\n2. Antworte kurz"
    first, gone = taught(brain, action="remove", kind="preference", text="kurz")
    assert "forget “Antworte kurz”" in first and gone == "Forgotten: “Antworte kurz”. Tell the caller briefly."
    assert notes_mod.Notes(store).notes("preference") == ["Sprich alle mit Du an"]
    _, gone = taught(brain, action="remove", kind="preference", text="1")
    assert gone.startswith("Forgotten") and store.read("preferences.md") is None  # the last one: the file goes
    assert "How you talk in this home" not in brain.system(access=ADMIN)


def test_remove_asks_when_it_is_unclear(brain, store):
    taught(brain, **DU)
    taught(brain, action="add", kind="preference", text="Sprich langsam")
    msgs, _ = run(brain, message(note_edit(action="remove", kind="preference", text="sprich"), stop="tool_use"),
                  message("…"))
    assert result(msgs).startswith("Several notes fit")
    msgs, _ = run(brain, message(note_edit(action="remove", kind="preference", text="7"), stop="tool_use"),
                  message("…"))
    assert result(msgs).startswith("There is no note 7")


def test_only_admins_change_notes(brain, store):
    assert "note_edit" in names(brain.tools_for(ADMIN))
    assert "note_edit" not in names(brain.tools_for(READ)) | names(brain.tools_for(GUEST))
    msgs, _ = run(brain, message(note_edit(**DU, confirmed=True), stop="tool_use"), message("…"), access=READ)
    assert result(msgs) == "Not allowed in this call." and store.read("preferences.md") is None
    assert "note_edit" not in brain.system(access=READ) and "note_edit" in brain.system(access=ADMIN)


@pytest.mark.parametrize("text", ["Jans Nummer ist 0151 1234567", "Schreib an jan@example.org",
                                  "Marynas Geburtstag ist am 3.5.", "Gratuliere Maryna am 3. Mai",
                                  "Remember Olena on May 3", "Say happy birthday to Mark", "Am 12 Dezember: Jahrestag"])
def test_a_preference_holds_nothing_personal(brain, store, text):
    msgs, _ = run(brain, message(note_edit(action="add", kind="preference", text=text), stop="tool_use"),
                  message("…"))
    assert "nothing personal" in result(msgs) and store.read("preferences.md") is None


@pytest.mark.parametrize("text", ["Antworte in höchstens 2 Sätzen", "Sag 21 Grad statt 21,0 Grad",
                                  "Sprich im Mai und Juni über den Garten", "You may use first names"])
def test_ordinary_preferences_are_not_taken_for_dates(store, text):
    wanted, why = notes_mod.Notes(store).preview("preference", "add", text)
    assert wanted is not None, why


def test_a_file_written_by_hand_and_the_prompt_limit(store):
    store.write("preferences.md", "---\nname: Preferences\nowner: Jan\n---\n# Ton\n* Duzen\n\n1. Kurz antworten\n",
                brainmemory.NEW)
    n = notes_mod.Notes(store)
    assert n.notes("preference") == ["# Ton", "Duzen", "Kurz antworten"]
    wanted, _ = n.preview("preference", "add", "Kein Smalltalk")
    assert "owner: Jan\n" in wanted["content"]  # what else the file holds in its frontmatter stays
    store.write("profile.md", "---\nname: x\n---\n" + "".join(f"- Notiz {i} " + "x" * 200 + "\n" for i in range(40)),
                brainmemory.NEW)
    assert len(n.note(admin=True)) < 2 * notes_mod.MAX_PROMPT


def test_a_broken_file_breaks_no_conversation(brain, store):
    (store.root).mkdir(parents=True, exist_ok=True)
    (store.root / "preferences.md").write_bytes(b"\xff\xfe broken")
    assert "How you talk in this home" not in brain.system(access=GUEST)  # left out, the conversation goes on
