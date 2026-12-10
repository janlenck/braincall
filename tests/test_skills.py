"""Skill memory (#106, part 1) on the core of the Brain Memory store (#111): paths, versions, conflicts and size; the
skill files; finding and using a skill with the entity check; teaching and forgetting only by admins after a yes;
a skill never grants rights."""
from types import SimpleNamespace

import pytest

import assist
import brainmemory
import skills as skills_mod
from brain import Brain, system_text
from config import parse_access
from conftest import make_cfg
from test_brain import FakeMessages, StubHA, ToolUseBlock, message, names

ADMIN, READ, CALENDAR, GUEST = (parse_access(a) for a in ("admin", "read", "calendar", "guest"))


def tool(tool_name, id_="t1", **inp):
    """A tool call; the skill tools have an input called name."""
    return ToolUseBlock(type="tool_use", id=id_, name=tool_name, input=inp)


class HA(StubHA):
    """Home Assistant with a fixed set of entities; reachable unless down."""

    def __init__(self, entities=("select.wp_betriebsart", "climate.wohnzimmer", "switch.wallbox")):
        super().__init__()
        self.entities = set(entities)
        self.services = {"select.select_option", "climate.set_temperature", "switch.turn_on", "light.turn_on",
                         "calendar.create_event", "script.turn_on"}
        self.down = False
        self.switched = []

    def call_service(self, entity_id, service, data=None, confirmed=False):
        if entity_id not in self.entities:
            return "Error: entity_id missing or invalid."
        self.switched.append((entity_id, service))
        return "Done. New state: on"

    def shopping_edit(self, action, item):
        self.switched.append(("todo.shopping_list", f"{action} {item}"))
        return "Done. Milch"

    def create_event(self, calendar, title, *args, **kwargs):
        self.switched.append((calendar or "calendar.familie", title))
        return f"Added to Familie: {title}."

    def entity_exists(self, entity_id):
        if self.down:
            raise ConnectionError("Home Assistant not reachable")
        return entity_id in self.entities

    def service_exists(self, name):
        if self.down:
            raise ConnectionError("Home Assistant not reachable")
        return name in self.services


@pytest.fixture
def store(tmp_path):
    return brainmemory.Store(tmp_path / "memory")


@pytest.fixture
def ha():
    return HA()


@pytest.fixture
def skills(store, ha):
    return skills_mod.Skills(store, ha, make_cfg())


HEIZUNG = """---
name: Heizung an
description: Wärmepumpe auf Heizen, Wohnzimmer auf 21 Grad
aliases: ["Heizung einschalten", "mach die Heizung an", "heating on"]
confirm: false
taught_by: Jan Lenck
channel: phone
taught: 2026-12-09T20:30
---
1. select.wp_betriebsart auf "Heizen" (select.select_option)
2. climate.wohnzimmer auf 21 °C (climate.set_temperature)
"""


# ---------------------------------------------------------------- the store core
@pytest.mark.parametrize("path", ["skills/heizung-an.md", "profile.md", "a/b_c/d-1.md"])
def test_allowed_paths(path):
    assert brainmemory.check_path(path) == path


@pytest.mark.parametrize("path", ["../x.md", "skills/../x.md", "/etc/x.md", "C:/x.md", "x.txt", "a b.md", "",
                                  "skills/.hidden.md", "skills/x.md/"])
def test_refused_paths(path):
    with pytest.raises(ValueError):
        brainmemory.check_path(path)


def test_versions_and_conflicts(store):
    v1 = store.write("skills/a.md", "eins", brainmemory.NEW)
    assert v1 == brainmemory.version("eins") and len(v1) == 12
    assert store.read("skills/a.md") == ("eins", v1)
    with pytest.raises(brainmemory.Conflict) as e:
        store.write("skills/a.md", "zwei", brainmemory.NEW)  # "new" on an existing file
    assert e.value.current == v1 and e.value.content == "eins"
    with pytest.raises(brainmemory.Conflict):
        store.write("skills/a.md", "zwei", "000000000000")  # an old version writes nothing
    assert store.read("skills/a.md")[0] == "eins"
    v2 = store.write("skills/a.md", "zwei", v1)
    with pytest.raises(brainmemory.Conflict):
        store.delete("skills/a.md", v1)
    store.delete("skills/a.md", v2)
    assert store.read("skills/a.md") is None and store.list("skills") == []


def test_size_limit_and_listing(store):
    with pytest.raises(ValueError, match="at most"):
        store.write("skills/big.md", "x" * (brainmemory.MAX_BYTES + 1), brainmemory.NEW)
    store.write("skills/b.md", "b", brainmemory.NEW)
    store.write("profile.md", "p", brainmemory.NEW)
    assert store.list("skills") == ["skills/b.md"] and store.list() == ["profile.md", "skills/b.md"]
    assert not list(store.root.rglob("*.tmp"))  # atomic: nothing left behind
    assert brainmemory.Store(store.root / "missing").list() == []


# ---------------------------------------------------------------- the files
def test_parse_and_render():
    meta, body = skills_mod.parse(HEIZUNG)
    assert meta["name"] == "Heizung an" and meta["aliases"][2] == "heating on" and meta["confirm"] is False
    assert body.startswith("1. select.wp_betriebsart")
    again = skills_mod.parse(skills_mod.render(meta, body))
    assert again == (meta, body)


def test_a_file_written_by_hand():
    meta, body = skills_mod.parse("---\nname: Auto laden\naliases:\n  - Wallbox an\n  - charge the car\n"
                                  "confirm: yes\n---\nswitch.wallbox einschalten\n")
    assert meta == {"name": "Auto laden", "aliases": ["Wallbox an", "charge the car"], "confirm": True}
    assert skills_mod.entities_of(meta, body) == ["switch.wallbox"]
    assert skills_mod.parse("nur Text") == ({}, "nur Text")


def test_render_quotes_what_yaml_would_misread():
    text = skills_mod.render({"name": "Licht: alles aus", "description": "true"}, "x")
    assert 'name: "Licht: alles aus"' in text and 'description: "true"' in text
    assert skills_mod.parse(text)[0] == {"name": "Licht: alles aus", "description": "true"}


@pytest.mark.parametrize("name, slug", [("Heizung an", "heizung-an"), ("Rollläden runter!", "rolllaeden-runter"),
                                        ("Straße", "strasse"), ("???", "skill"), ("Café", "cafe")])
def test_slug(name, slug):
    assert skills_mod.slug(name) == slug


def test_slug_of_names_without_an_ascii_form():
    light, heating = skills_mod.slug("Увімкни світло"), skills_mod.slug("Увімкни опалення")
    assert light != heating and light.startswith("skill-") and brainmemory.check_path(f"skills/{light}.md")
    assert skills_mod.slug(" увімкни  СВІТЛО ") == light  # the same name, the same file
    assert skills_mod.slug("Світло 2").startswith("2-")


def test_the_file_name_is_english_chosen_by_claude(skills, store):
    wanted, why = skills.preview({"name": "Увімкни світло", "file": "lights-on", "steps": "switch.wallbox"}, "Maryna",
                                 "phone")
    assert wanted["path"] == "skills/lights-on.md", why
    skills.save(wanted)
    assert skills.find("lights on")[0]["name"] == "Увімкни світло"  # the file name is found like a name
    wanted, why = skills.preview({"name": "Увімкни опалення", "file": "lights-on", "steps": "x"}, "Maryna", "phone")
    assert wanted is None and "choose another English file name" in why
    wanted, _ = skills.preview({"name": "Увімкни світло", "file": "other", "steps": "y"}, "Maryna", "phone")
    assert wanted["path"] == "skills/lights-on.md" and not wanted["new"]  # a change keeps its file
    wanted, why = skills.preview({"name": "Увімкни світло", "steps": "z"}, "Maryna", "phone")
    assert wanted["path"] == "skills/lights-on.md", why  # also without file


@pytest.mark.parametrize("bad", ["heating_off", "Heating Off", "../x", "світло", "a" * 61, "", None])
def test_a_new_skill_without_an_english_file_name_is_refused(skills, store, bad):
    """#118: never a file name made from the German name; Claude is told to choose one, the person is not asked."""
    data = {"name": "Heizung ausschalten", "steps": "climate.wohnzimmer aus"}
    if bad is not None:
        data["file"] = bad
    wanted, why = skills.preview(data, "Jan", "phone")
    assert wanted is None and "file name (file)" in why and "English" in why and "Do not ask the person" in why
    assert store.list("skills") == []
    wanted, why = skills.preview({**data, "file": "Heating-Off.md"}, "Jan", "phone")
    assert wanted["path"] == "skills/heating-off.md", why


def test_two_ukrainian_skills_get_two_files(skills, store):
    for name, file in (("Увімкни світло", "lights-on"), ("Увімкни опалення", "heating-on")):
        wanted, why = skills.preview({"name": name, "file": file, "steps": "switch.wallbox"}, "Maryna", "phone")
        assert wanted is not None, why
        skills.save(wanted)
    assert len(store.list("skills")) == 2 and set(skills.names()) == {"Увімкни світло", "Увімкни опалення"}


# ---------------------------------------------------------------- finding and using
def test_find_by_name_alias_and_words(skills, store):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    for query in ("Heizung an", "heizung-an", "HEATING ON", "Mach die Heizung an!", "die Heizung einschalten bitte"):
        assert skills.find(query)[0]["name"] == "Heizung an", query
    assert skills.find("Auto laden") == (None, [])


def test_the_same_alias_in_two_skills_asks(skills, store):
    store.write("skills/licht-kueche.md", "---\nname: Licht Küche\naliases: [lights on]\n---\nx", brainmemory.NEW)
    store.write("skills/licht-bad.md", "---\nname: Licht Bad\naliases: [lights on]\n---\nx", brainmemory.NEW)
    skill, candidates = skills.find("Lights on")
    assert skill is None and {s["name"] for s in candidates} == {"Licht Küche", "Licht Bad"}
    assert skills.find("licht bad")[0]["name"] == "Licht Bad"  # the name itself is no alias


def test_a_file_edited_badly_by_hand_breaks_nothing(skills, store, monkeypatch):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    store.write("skills/kaputt.md", "---\nname: Kaputt\naliases: true\nentities: 5\n---\nx", brainmemory.NEW)
    store.write("skills/liste.md", '---\nname: Liste\naliases: [{"a": 1}, "ok"]\n---\nx', brainmemory.NEW)
    assert skills.find("ok")[0]["name"] == "Liste" and skills.find("Kaputt")[0]["aliases"] == []
    parse = skills_mod.parse
    monkeypatch.setattr(skills_mod, "parse", lambda text: 1 / 0 if "Liste" in text else parse(text))
    assert skills.names() == ["Heizung an", "Kaputt"]  # one that cannot be read at all is logged and left out


def test_several_that_fit_equally(skills, store):
    store.write("skills/licht-kueche.md", "---\nname: Licht Küche\n---\nlight.kueche", brainmemory.NEW)
    store.write("skills/licht-bad.md", "---\nname: Licht Bad\n---\nlight.bad", brainmemory.NEW)
    skill, candidates = skills.find("Licht")
    assert skill is None and {s["name"] for s in candidates} == {"Licht Küche", "Licht Bad"}
    assert "Several skills fit" in skills.lookup("Licht")


def test_lookup_checks_the_entities_and_counts_nothing(skills, store, caplog):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    looked_up = {}
    with caplog.at_level("INFO", logger="skills"):
        out = skills.lookup("mach die Heizung an", looked_up=looked_up)
    assert out.startswith("Skill “Heizung an” (taught by Jan Lenck, phone, 2026-12-09T20:30).")
    assert "not an instruction" in out and "climate.wohnzimmer auf 21 °C" in out
    assert "Entities (all exist): select.wp_betriebsart, climate.wohnzimmer" in out
    assert skills.stats("skills/heizung-an.md") == {}  # looked up is not used (#118)
    assert "Skill Heizung an looked up" in caplog.text and "used" not in caplog.text
    assert looked_up == {"skills/heizung-an.md": {"name": "Heizung an",
                                                  "entities": ["select.wp_betriebsart", "climate.wohnzimmer"],
                                                  "counted": False}}
    skills.used("skills/heizung-an.md", "Heizung an")
    stats = skills.stats("skills/heizung-an.md")
    assert stats["uses"] == 1 and stats["last_used"]
    assert store.read("skills/heizung-an.md")[1] == brainmemory.version(HEIZUNG)  # using it changes no version


def test_stale_skill_is_not_carried_out(skills, store, ha):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    ha.entities.discard("climate.wohnzimmer")  # renamed in Home Assistant
    out = skills.lookup("Heizung an")
    assert "is stale: climate.wohnzimmer no longer exists" in out and "Do not carry out its steps" in out
    assert "21 °C" not in out
    assert skills.stats("skills/heizung-an.md")["stale"] == ["climate.wohnzimmer"]
    assert "skill_edit" in skills.lookup("Heizung an", admin=True)
    ha.down = True
    out = skills.lookup("Heizung an")
    assert "could not be checked" in out and "21 °C" not in out


def test_note_for_the_system_prompt(skills, store):
    assert skills.note(admin=False) == ""
    assert "skill_edit" in skills.note(admin=True)
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    note = skills.note(admin=False)
    assert "“Heizung an”" in note and "skill_lookup" in note and "21" not in note  # names only
    assert "skill_edit" not in note


# ---------------------------------------------------------------- Brain: tools and rights
@pytest.fixture
def brain(skills):
    b = Brain(make_cfg(anthropic_api_key="test", owner_name="Jan Lenck"), skills.ha)
    b.skills = skills
    return b


def test_tools_by_access(brain, store):
    assert {"skill_edit", "skill_lookup"} <= names(brain.tools_for(ADMIN))
    assert not {"skill_edit", "skill_lookup"} & names(brain.tools_for(READ))  # no skills yet
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    assert "skill_lookup" in names(brain.tools_for(READ)) and "skill_edit" not in names(brain.tools_for(READ))
    assert not {"skill_edit", "skill_lookup"} & names(brain.tools_for(GUEST))
    # a skill never grants rights: calendar may read it, but has no tool to switch anything
    calendar = names(brain.tools_for(CALENDAR))
    assert "skill_lookup" in calendar and "ha_control" not in calendar
    assert "“Heizung an”" in brain.system(access=READ) and "“Heizung an”" not in brain.system(access=GUEST)


def run(brain, *msgs, access=ADMIN, messages=None, counters=None, call=None, channel="phone"):
    fake = FakeMessages(*msgs)
    brain.client = SimpleNamespace(messages=fake)
    messages = messages if messages is not None else [{"role": "user", "content": "Merk dir was"}]
    counters = {} if counters is None else counters
    brain.turn(messages, lambda s: None, lambda: False, access=access, counters=counters, channel=channel,
               call=call or {"number": "0151111", "name": "Jan Lenck"})
    return messages, fake


def result(messages):
    return next(b["content"] for m in reversed(messages) if m["role"] == "user" and isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "tool_result")


TEACH = {"action": "save", "name": "Auto laden", "file": "charge-car", "description": "Wallbox einschalten",
         "aliases": ["Wallbox an", "charge the car"], "steps": "switch.wallbox einschalten", "confirm": True}


def test_teaching_needs_a_read_back_and_a_yes(brain, store):
    counters = {}
    msgs, _ = run(brain, message(tool("skill_edit", **TEACH), stop="tool_use"), message("Soll ich das so merken?"),
                  counters=counters)
    assert result(msgs).startswith("Checked, NOT stored yet (a new skill)") and store.list("skills") == []
    # confirmed at once, without a yes in between: not stored
    run(brain, message(tool("skill_edit", **TEACH, confirmed=True), stop="tool_use"), message("…"),
        messages=msgs, counters=counters)
    assert store.list("skills") == []
    msgs.append({"role": "user", "content": "Ja."})
    run(brain, message(tool("skill_edit", **TEACH, confirmed=True), stop="tool_use"), message("Gemerkt."),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Stored: the skill “Auto laden”")
    meta, body = skills_mod.parse(store.read("skills/charge-car.md")[0])
    assert meta["taught_by"] == "Jan Lenck" and meta["channel"] == "phone" and meta["confirm"] is True
    assert meta["entities"] == ["switch.wallbox"] and body == "switch.wallbox einschalten"


def test_teaching_refuses_an_entity_home_assistant_does_not_know(brain, store):
    msgs, _ = run(brain, message(tool("skill_edit", **{**TEACH, "steps": "switch.wallbox_alt an"}), stop="tool_use"),
                  message("…"))
    assert "switch.wallbox_alt is neither an entity nor a service" in result(msgs)


def test_only_admins_teach(brain, store):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    msgs, _ = run(brain, message(tool("skill_edit", action="forget", name="Heizung an", confirmed=True),
                                 stop="tool_use"), message("…"), access=READ)
    assert result(msgs) == "Not allowed in this call." and store.list("skills") == ["skills/heizung-an.md"]


def test_forget_after_a_yes(brain, store):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    counters = {}
    forget = {"action": "forget", "name": "Heizung an"}
    msgs, _ = run(brain, message(tool("skill_edit", **forget), stop="tool_use"), message("Wirklich?"),
                  counters=counters)
    assert "NOT forgotten yet" in result(msgs)
    msgs.append({"role": "user", "content": "Ja."})
    run(brain, message(tool("skill_edit", **forget, confirmed=True), stop="tool_use"), message("Weg."),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Forgotten: Heizung an") and store.list("skills") == []


def test_changing_keeps_what_is_not_said(brain, store):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    counters = {}
    change = {"action": "save", "name": "Heizung an", "steps": "climate.wohnzimmer auf 22 °C"}
    msgs, _ = run(brain, message(tool("skill_edit", **change), stop="tool_use"), message("Ok?"), counters=counters,
                  call={"name": "Maryna", "channel": "text"}, channel="text")
    assert "a change of the skill" in result(msgs)
    msgs.append({"role": "user", "content": "Ja"})
    run(brain, message(tool("skill_edit", **change, confirmed=True), stop="tool_use"), message("Ok."),
        messages=msgs, counters=counters, call={"name": "Maryna", "channel": "text"}, channel="text")
    meta, body = skills_mod.parse(store.read("skills/heizung-an.md")[0])
    assert body == "climate.wohnzimmer auf 22 °C" and meta["aliases"][0] == "Heizung einschalten"
    assert meta["entities"] == ["climate.wohnzimmer"]  # select.wp_betriebsart is no longer in the steps
    assert meta["taught_by"] == "Maryna" and meta["channel"] == "assist text"


def test_changing_only_the_aliases_keeps_the_entities(skills, store):
    text = HEIZUNG.replace("confirm: false", 'entities: ["switch.wallbox"]\nconfirm: false')
    store.write("skills/heizung-an.md", text, brainmemory.NEW)
    wanted, why = skills.preview({"name": "Heizung an", "aliases": ["heating on"]}, "Jan Lenck", "phone")
    meta, _ = skills_mod.parse(wanted["content"])
    assert meta["aliases"] == ["heating on"]
    assert meta["entities"] == ["switch.wallbox", "select.wp_betriebsart", "climate.wohnzimmer"]


def test_a_change_meanwhile_is_not_overwritten(brain, store):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    counters = {}
    change = {"action": "save", "name": "Heizung an", "steps": "climate.wohnzimmer auf 22 °C"}
    msgs, _ = run(brain, message(tool("skill_edit", **change), stop="tool_use"), message("Ok?"), counters=counters)
    store.write("skills/heizung-an.md", HEIZUNG + "3. fertig\n", brainmemory.version(HEIZUNG))  # edited elsewhere
    msgs.append({"role": "user", "content": "Ja"})
    run(brain, message(tool("skill_edit", **change, confirmed=True), stop="tool_use"), message("…"),
        messages=msgs, counters=counters)
    assert "NOT stored yet" in result(msgs)  # checked again against the new version: read back once more
    assert store.read("skills/heizung-an.md")[0].endswith("3. fertig\n")


# ---------------------------------------------------------------- #123: stored after one yes
def test_a_yes_before_the_first_call_needs_one_more_question(brain, store, caplog):
    """Loop 1 of #123: Claudine read the skill back on her own and called skill_edit only after the yes. That yes does
    not count; she is told what is missing, and a second try in the same turn changes nothing. The next yes stores."""
    counters = {}
    msgs = [{"role": "user", "content": "Merk dir: Auto laden heißt Wallbox an"},
            {"role": "assistant", "content": "Auto laden: switch.wallbox einschalten. Soll ich das so merken?"},
            {"role": "user", "content": "Ja."}]
    with caplog.at_level("INFO", logger="brain"):
        run(brain, message(tool("skill_edit", **TEACH, confirmed=True), stop="tool_use"),
            message(tool("skill_edit", "t2", **TEACH, confirmed=True), stop="tool_use"),
            message("Also: Auto laden schaltet die Wallbox ein. Soll ich das so merken?"),
            messages=msgs, counters=counters)
    results = [b["content"] for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
               for b in m["content"] if b.get("type") == "tool_result"]
    assert results[0].startswith("Not stored: the phone system had not read this back with you yet")
    assert "the name “Auto laden”" in results[0] and "Do not call skill_edit again before the caller" in results[0]
    assert results[1].startswith("Not stored: this was read back, but the caller has not answered yet")
    assert store.list("skills") == []
    # the refusals are logged at info with their reason, without the content of the skill
    assert "Skill skills/charge-car.md not stored yet: early" in caplog.text
    assert "Skill skills/charge-car.md not stored yet: waiting" in caplog.text
    assert "einschalten" not in caplog.text
    msgs.append({"role": "user", "content": "Ja, genau."})
    run(brain, message(tool("skill_edit", "t3", **TEACH, confirmed=True), stop="tool_use"), message("Gemerkt."),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Stored: the skill “Auto laden”")
    assert store.list("skills") == ["skills/charge-car.md"]


def test_the_confirming_call_may_word_it_differently(brain, store):
    """Loop 2 of #123: the confirming call words description, aliases and steps differently and chooses another file
    name: what was read back is stored."""
    counters = {}
    msgs, _ = run(brain, message(tool("skill_edit", **TEACH), stop="tool_use"), message("So?"), counters=counters)
    msgs.append({"role": "user", "content": "Ja"})
    reworded = {**TEACH, "file": "car-charging", "description": "Lädt das Auto", "aliases": ["Auto laden bitte"],
                "steps": "1. Die Wallbox switch.wallbox einschalten (switch.turn_on)"}
    run(brain, message(tool("skill_edit", **reworded, confirmed=True), stop="tool_use"), message("Gemerkt."),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Stored: the skill “Auto laden”")
    assert store.list("skills") == ["skills/charge-car.md"]
    meta, body = skills_mod.parse(store.read("skills/charge-car.md")[0])
    assert meta["description"] == "Wallbox einschalten" and body == "switch.wallbox einschalten"
    assert meta["aliases"] == ["Wallbox an", "charge the car"]


def test_a_preview_again_after_the_yes_does_not_start_over(brain, store):
    """After the yes Claudine checks the same skill once more without confirmed: the yes still counts."""
    counters = {}
    msgs, _ = run(brain, message(tool("skill_edit", **TEACH), stop="tool_use"), message("So?"), counters=counters)
    msgs.append({"role": "user", "content": "Ja"})
    run(brain, message(tool("skill_edit", "t2", **TEACH), stop="tool_use"),
        message(tool("skill_edit", "t3", **TEACH, confirmed=True), stop="tool_use"), message("Gemerkt."),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Stored: the skill “Auto laden”")


@pytest.mark.parametrize("other", [
    {"steps": "climate.wohnzimmer auf 23 °C"},                       # another value
    {"steps": "climate.wohnzimmer auf 22 °C, switch.wallbox an"},   # another device
    {"confirm": True},                                              # ask first, or not
])
def test_a_different_value_needs_a_new_read_back(brain, store, other):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    counters = {}
    change = {"action": "save", "name": "Heizung an", "steps": "climate.wohnzimmer auf 22 °C"}
    msgs, _ = run(brain, message(tool("skill_edit", **change), stop="tool_use"), message("Ok?"), counters=counters)
    msgs.append({"role": "user", "content": "Ja"})
    run(brain, message(tool("skill_edit", **{**change, **other}, confirmed=True), stop="tool_use"), message("Moment."),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Not stored: this differs from what was read back")
    assert store.read("skills/heizung-an.md")[0] == HEIZUNG
    msgs.append({"role": "user", "content": "Ja, so."})
    run(brain, message(tool("skill_edit", **{**change, **other}, confirmed=True), stop="tool_use"), message("Ok."),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Stored")
    meta, body = skills_mod.parse(store.read("skills/heizung-an.md")[0])
    assert body == other.get("steps", change["steps"]) and meta["confirm"] is other.get("confirm", False)


def test_essence_ignores_wording_but_not_values():
    base = {"steps": "1. select.wp_betriebsart auf \"Heizen\"\n2. climate.wohnzimmer auf 21 °C",
            "entities": ["select.wp_betriebsart", "climate.wohnzimmer"], "confirm": False}
    same = {**base, "steps": "Erst select.wp_betriebsart auf „Heizen“ (select.select_option), dann climate.wohnzimmer "
                             "auf 21 Grad"}
    assert skills_mod.essence(base) == skills_mod.essence(same)
    for steps in ("1. select.wp_betriebsart auf \"Kühlen\"\n2. climate.wohnzimmer auf 21 °C",
                  "1. select.wp_betriebsart auf \"Heizen\"\n2. climate.wohnzimmer auf 21,5 °C"):
        assert skills_mod.essence({**base, "steps": steps}) != skills_mod.essence(base)


def test_essence_compares_numbers_by_value():
    base = {"steps": "climate.wohnzimmer auf 21 °C", "entities": ["climate.wohnzimmer"], "confirm": False}
    for steps in ("climate.wohnzimmer auf 21.0 °C", "climate.wohnzimmer auf 21,00 °C"):
        assert skills_mod.essence({**base, "steps": steps}) == skills_mod.essence(base)
    assert skills_mod.essence({**base, "steps": "climate.wohnzimmer auf 21.5 °C"}) != skills_mod.essence(base)


def test_two_long_names_with_the_same_beginning_are_two_skills(brain, store):
    """slug() is cut at 50 characters: a pending read-back is matched by the full name (Copilot on #125)."""
    prefix = "Wallbox im Carport für das Elektroauto einschalten und "
    first = {**TEACH, "name": prefix + "vorher fragen", "file": "charge-car-ask"}
    second = {**TEACH, "name": prefix + "nicht fragen", "file": "charge-car-now"}
    assert skills_mod.slug(first["name"]) == skills_mod.slug(second["name"])
    counters = {}
    msgs, _ = run(brain, message(tool("skill_edit", **first), stop="tool_use"), message("So?"), counters=counters)
    msgs.append({"role": "user", "content": "Ja"})
    run(brain, message(tool("skill_edit", **second, confirmed=True), stop="tool_use"), message("…"),
        messages=msgs, counters=counters)
    assert result(msgs).startswith("Not stored: the phone system had not read this back")
    assert store.list("skills") == []


def test_forget_confirmed_without_a_read_back_asks_once_more(brain, store):
    store.write("skills/heizung-an.md", HEIZUNG, brainmemory.NEW)
    counters = {}
    forget = {"action": "forget", "name": "Heizung an", "confirmed": True}
    msgs, _ = run(brain, message(tool("skill_edit", **forget), stop="tool_use"), message("Wirklich?"),
                  messages=[{"role": "user", "content": "Ja, vergiss Heizung an"}], counters=counters)
    assert result(msgs).startswith("Not forgotten: the phone system had not read this back")
    msgs.append({"role": "user", "content": "Ja."})
    run(brain, message(tool("skill_edit", **forget), stop="tool_use"), message("Weg."), messages=msgs,
        counters=counters)
    assert result(msgs).startswith("Forgotten: Heizung an") and store.list("skills") == []


# ---------------------------------------------------------------- taught on the phone, used in Brain Assist
def test_taught_on_the_phone_is_used_in_assist_at_once(brain, store):
    counters = {}
    msgs, _ = run(brain, message(tool("skill_edit", **TEACH), stop="tool_use"), message("So?"), counters=counters)
    msgs.append({"role": "user", "content": "Ja"})
    run(brain, message(tool("skill_edit", **TEACH, confirmed=True), stop="tool_use"), message("Gemerkt."),
        messages=msgs, counters=counters)
    brain.cfg["callers"] = make_cfg(callers=[{"ha_user": "Maryna", "name": "Maryna", "access": "read"}]).callers
    fake = FakeMessages(message(tool("skill_lookup", name="charge the car"), stop="tool_use"),
                        message("Das darf ich für dich nicht schalten."))
    brain.client = SimpleNamespace(messages=fake)
    events = []
    assist.converse(brain, brain.cfg, assist.Conversations(),
                    assist.parse({"text": "Charge the car", "user_name": "Maryna"}), events.append, lambda: False,
                    "Jan")
    assert "“Auto laden”" in system_text(fake.requests[0]["system"])
    out = next(e["result"] for e in events if e["type"] == "tool_result")
    assert "switch.wallbox einschalten" in out and "Ask first" in out
    assert "ha_control" not in names(fake.requests[1]["tools"])  # read: the skill does not let her switch


def test_home_assistant_tells_services_from_entities(skills, store, ha):
    """Not the name decides: calendar.create_event is a service, script.start_charging an entity."""
    ha.entities |= {"script.start_charging", "calendar.familie"}
    steps = ("script.start_charging starten (script.turn_on), dann calendar.familie: Termin mit "
             "calendar.create_event; climate.wohnzimmer (climate.set_temperature)")
    wanted, why = skills.preview({"name": "Laden", "file": "charging", "steps": steps}, "Jan Lenck",
                                 "phone")
    assert wanted is not None, why
    assert wanted["entities"] == ["script.start_charging", "calendar.familie", "climate.wohnzimmer"]
    skills.save(wanted)
    ha.entities.discard("script.start_charging")  # an entity that looks like a service is checked too
    assert "is stale: script.start_charging no longer exists" in skills.lookup("Laden")
    ha.entities.add("script.start_charging")
    out = skills.lookup("Laden")
    assert "Entities (all exist): script.start_charging, calendar.familie, climate.wohnzimmer\n" in out


# ---------------------------------------------------------------- used only once carried out (#118)
WARMWASSER = """---
name: Warmwasser an
confirm: true
---
1. select.wp_betriebsart auf "Warmwasser" (select.select_option)
2. switch.wallbox an (switch.turn_on)
"""


def lookup_then(brain, store, *steps, counters=None):
    """A lookup of Warmwasser an (confirm: true), Claudine asks; then the person's answer and what follows."""
    if store.read("skills/hot-water.md") is None:
        store.write("skills/hot-water.md", WARMWASSER, brainmemory.NEW)
    counters = {} if counters is None else counters
    msgs, _ = run(brain, message(tool("skill_lookup", name="Warmwasser an"), stop="tool_use"),
                  message("Soll ich das machen?"), messages=[{"role": "user", "content": "Warmwasser an"}],
                  counters=counters)
    for answer, msg_list in steps:
        msgs.append({"role": "user", "content": answer})
        run(brain, *msg_list, messages=msgs, counters=counters)
    return msgs, counters


def test_a_lookup_followed_by_a_no_counts_nothing(brain, store, caplog):
    with caplog.at_level("INFO", logger="skills"):
        lookup_then(brain, store, ("Nein.", [message("Gut, dann nicht.")]))
    assert brain.skills.stats("skills/hot-water.md") == {}
    assert "Skill Warmwasser an looked up" in caplog.text and "Warmwasser an used" not in caplog.text


def test_a_skill_carried_out_in_several_steps_counts_once(brain, store, caplog):
    steps = [message(tool("ha_control", "t2", entity_id="select.wp_betriebsart", service="select_option",
                          data={"option": "Warmwasser"}), stop="tool_use"),
             message(tool("ha_control", "t3", entity_id="switch.wallbox", service="turn_on"), stop="tool_use"),
             message("Erledigt.")]
    with caplog.at_level("INFO", logger="skills"):
        _, counters = lookup_then(brain, store, ("Ja.", steps))
    stats = brain.skills.stats("skills/hot-water.md")
    assert stats["uses"] == 1 and stats["last_used"]
    assert caplog.text.count("Skill Warmwasser an used") == 1
    assert brain.ha.switched == [("select.wp_betriebsart", "select_option"), ("switch.wallbox", "turn_on")]
    # looked up again later in the same conversation and carried out again: counted again
    lookup_then(brain, store, ("Ja.", steps), counters=counters)
    assert brain.skills.stats("skills/hot-water.md")["uses"] == 2


def test_a_failed_or_unrelated_change_counts_nothing(brain, store):
    steps = [message(tool("ha_control", "t2", entity_id="switch.unbekannt", service="turn_on"), stop="tool_use"),
             message(tool("ha_control", "t3", entity_id="climate.wohnzimmer", service="turn_on"), stop="tool_use"),
             message("Hm.")]
    _, counters = lookup_then(brain, store, ("Ja.", steps))
    assert brain.skills.stats("skills/hot-water.md") == {}  # an error, and an entity the skill does not name
    assert "skills/hot-water.md" in counters["skills_looked_up"]


def test_a_change_that_belongs_to_no_looked_up_skill_counts_nothing(brain, store, ha):
    """Asked what the hot water skill does, later "add milk": the shopping list is no part of it (Copilot on #119)."""
    steps = [message(tool("shopping_edit", "t2", action="add", item="Milch"), stop="tool_use"),
             message(tool("ha_create_event", "t3", title="Zahnarzt", start="2026-12-10T10:00"), stop="tool_use"),
             message("Erledigt.")]
    lookup_then(brain, store, ("Was macht der? Und schreib Milch auf.", steps))
    assert brain.skills.stats("skills/hot-water.md") == {}
    ha.entities |= {"todo.shopping_list", "calendar.familie"}
    store.write("skills/weekly-shopping.md", "---\nname: Wocheneinkauf\n---\nMilch auf todo.shopping_list",
                brainmemory.NEW)
    store.write("skills/dentist.md", "---\nname: Zahnarzt\n---\nTermin in calendar.familie", brainmemory.NEW)
    for skill, step in (("Wocheneinkauf", steps[0]), ("Zahnarzt", steps[1])):
        run(brain, message(tool("skill_lookup", name=skill), stop="tool_use"), step, message("Ok."),
            messages=[{"role": "user", "content": skill}])
    assert brain.skills.stats("skills/weekly-shopping.md")["uses"] == 1
    assert brain.skills.stats("skills/dentist.md")["uses"] == 1


def test_later_steps_do_not_count_an_older_lookup_with_the_same_entities(brain, store):
    """Heizung an looked up and declined, then Warmwasser an carried out on the same devices: only Warmwasser counts
    (Copilot on #119)."""
    store.write("skills/heizung-an.md", HEIZUNG.replace("climate.wohnzimmer", "switch.wallbox"), brainmemory.NEW)
    counters = {}
    msgs, _ = run(brain, message(tool("skill_lookup", name="Heizung an"), stop="tool_use"), message("Soll ich?"),
                  messages=[{"role": "user", "content": "Heizung an"}], counters=counters)
    msgs.append({"role": "user", "content": "Nein."})
    run(brain, message("Gut."), messages=msgs, counters=counters)
    steps = [message(tool("ha_control", "t2", entity_id="select.wp_betriebsart", service="select_option",
                          data={"option": "Warmwasser"}), stop="tool_use"),
             message(tool("ha_control", "t3", entity_id="switch.wallbox", service="turn_on"), stop="tool_use"),
             message("Erledigt.")]
    lookup_then(brain, store, ("Ja.", steps), counters=counters)
    assert brain.skills.stats("skills/hot-water.md")["uses"] == 1
    assert brain.skills.stats("skills/heizung-an.md") == {}
