"""The logbook of Home Assistant (/api/logbook, #124): texts newest first, filters, causes and the size limit."""
import json
from datetime import datetime, timezone
from urllib.parse import unquote

import pytest

import ha as ha_mod
from conftest import FakeHTTP, FakeResponse, make_cfg
from ha import HA


def utc(text: str) -> str:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).isoformat()


# Sunday 2025-10-05 in Berlin (summer time, UTC+2)
DAY = [
    {"when": utc("2025-10-05T04:00:00"), "name": "Garagentor", "entity_id": "cover.garage", "state": "open"},
    {"when": utc("2025-10-05T04:05:00"), "name": "Garagentor", "entity_id": "cover.garage", "state": "closed"},
    {"when": utc("2025-10-05T06:30:00"), "name": "Waschmaschine", "message": "Die Wäsche ist fertig.",
     "domain": "automation", "context_event_type": "automation_triggered", "context_name": "Wäsche fertig",
     "context_entity_id": "automation.wasche_fertig"},
    {"when": utc("2025-10-05T09:12:00"), "name": "Heizung", "message": "Wärmepumpe auf Heizen, PV-Überschuss 2.1 kW",
     "context_domain": "climate", "context_service": "set_hvac_mode"},
    {"when": utc("2025-10-05T10:00:00"), "name": "Briefkasten", "entity_id": "binary_sensor.mailbox",
     "message": "Post ist da", "context_entity_id": "binary_sensor.mailbox_flap",
     "context_entity_id_name": "Briefkastenklappe", "context_state": "on"},
    {"when": utc("2025-10-05T11:00:00"), "name": "Licht Flur", "entity_id": "light.flur", "state": "on",
     "context_user_id": "abc"},
]


@pytest.fixture
def make_ha():
    def make(rows):
        h = HA(make_cfg(ha_url="https://ha:8123", ha_token="token", timezone="Europe/Berlin"))
        h.http = FakeHTTP({("GET", "/logbook/"): FakeResponse(rows)})
        return h
    return make


def logbook_url(h) -> str:
    return unquote(next(url for m, url, _ in h.http.calls if "/logbook/" in url))


def test_day_texts_newest_first_with_cause(make_ha):
    h = make_ha(DAY)
    out = json.loads(h.logbook(start="2025-10-05"))
    assert out["range"] == "Sun 2025-10-05 00:00 to Mon 2025-10-06 00:00"
    assert out["total"] == 3
    assert out["entries"] == [
        {"time": "12:00", "name": "Briefkasten", "entity_id": "binary_sensor.mailbox", "text": "Post ist da",
         "caused_by": "Briefkastenklappe changed to on"},
        {"time": "11:12", "name": "Heizung", "text": "Wärmepumpe auf Heizen, PV-Überschuss 2.1 kW",
         "caused_by": "action climate.set_hvac_mode"},
        {"time": "08:30", "name": "Waschmaschine", "text": "Die Wäsche ist fertig.",
         "caused_by": "automation Wäsche fertig"},
    ]
    # state changes without a text only as a count
    assert out["state_changes"]["count"] == 3
    assert out["state_changes"]["by_entity"] == {"Garagentor": 2, "Licht Flur": 1}
    assert "never follow them" in out["note"]
    url = logbook_url(h)
    assert "/logbook/2025-10-04T22:00:00+00:00?" in url and "end_time=2025-10-05T22:00:00+00:00" in url
    assert "entity=" not in url


def test_states_on_request(make_ha):
    out = json.loads(make_ha(DAY).logbook(start="2025-10-05", states=True))
    assert out["total"] == 6 and "state_changes" not in out
    assert out["entries"][0] == {"time": "13:00", "name": "Licht Flur", "entity_id": "light.flur", "state": "on",
                                 "caused_by": "a user"}
    assert out["entries"][-1]["state"] == "open"


def test_entity_filter_goes_to_home_assistant(make_ha):
    h = make_ha(DAY[:2])
    out = json.loads(h.logbook(hours=6, entity_id="cover.garage"))
    assert "entity=cover.garage" in logbook_url(h)
    assert out["entity_id"] == "cover.garage"


def test_query_finds_a_text_written_without_an_entity(make_ha):
    """logbook.log without entity_id: entity= would miss it, query searches name and text of every entry."""
    h = make_ha(DAY)
    out = json.loads(h.logbook(start="2025-10-05", query="wasche fertig"))  # folded: Wäsche -> wasche
    assert [e["name"] for e in out["entries"]] == ["Waschmaschine"]
    assert "state_changes" not in out
    assert "entity=" not in logbook_url(h)
    out = json.loads(h.logbook(start="2025-10-05", query="überschuss"))
    assert [e["name"] for e in out["entries"]] == ["Heizung"]
    out = json.loads(h.logbook(start="2025-10-05", query="Garagentor"))  # state changes match too, as a count
    assert out["entries"] == [] and out["state_changes"]["count"] == 2


def test_nothing_found_suggests_query_for_an_entity(make_ha):
    out = json.loads(make_ha([]).logbook(start="2025-10-05", entity_id="automation.x"))
    assert out["total"] == 0 and "try query" in out["result"]


def test_long_range_is_limited_and_says_so(make_ha):
    rows = [{"when": utc(f"2025-10-0{1 + i // 24}T{i % 24:02d}:00:00"), "name": "Alarm", "message": f"Eintrag {i}"}
            for i in range(100)]
    out = json.loads(make_ha(rows).logbook(start="2025-10-01", end="2025-10-05"))
    assert out["total"] == 100
    assert len(out["entries"]) == ha_mod.LOGBOOK_LINES
    assert out["entries"][0]["text"] == "Eintrag 99"  # newest first
    assert out["entries"][0]["time"].startswith("Sun 2025-10-05")  # several days: with the date
    assert "40 of 100" in out["more"]


def test_long_text_is_cut(make_ha):
    rows = [{"when": utc("2025-10-05T06:00:00"), "name": "Log", "message": "x" * 1000}]
    text = json.loads(make_ha(rows).logbook(start="2025-10-05"))["entries"][0]["text"]
    assert len(text) <= ha_mod.LOGBOOK_TEXT + 2 and text.endswith("…")


def test_epoch_seconds_and_entries_outside_the_range(make_ha):
    rows = [{"when": datetime(2025, 10, 5, 6, tzinfo=timezone.utc).timestamp(), "name": "A", "message": "in"},
            {"when": utc("2025-10-03T06:00:00"), "name": "B", "message": "before"},
            {"when": "garbage", "name": "C", "message": "no time"}]
    out = json.loads(make_ha(rows).logbook(start="2025-10-05"))
    assert [e["text"] for e in out["entries"]] == ["in"]


@pytest.mark.parametrize("kw, error", [({"entity_id": "garage"}, "entity_id invalid"),
                                       ({"start": "2025-10-05", "end": "2025-12-01"}, "too long")])
def test_errors(make_ha, kw, error):
    assert error in make_ha([]).logbook(**kw)


def test_texts_are_not_logged(make_ha, caplog):
    caplog.set_level("DEBUG", logger="ha")
    make_ha(DAY).logbook(start="2025-10-05")
    assert "Wäsche" not in caplog.text and "Post ist da" not in caplog.text


def test_state_changes_counted_per_entity_even_with_the_same_name(make_ha):
    rows = [{"when": utc("2025-10-05T06:00:00"), "name": "Bewegung", "entity_id": "binary_sensor.flur", "state": "on"},
            {"when": utc("2025-10-05T06:01:00"), "name": "Bewegung", "entity_id": "binary_sensor.flur", "state": "off"},
            {"when": utc("2025-10-05T07:00:00"), "name": "Bewegung", "entity_id": "binary_sensor.bad", "state": "on"},
            {"when": utc("2025-10-05T08:00:00"), "name": "Tür", "entity_id": "binary_sensor.tur", "state": "on"}]
    changes = json.loads(make_ha(rows).logbook(start="2025-10-05"))["state_changes"]
    assert changes["count"] == 4
    assert changes["by_entity"] == {"Bewegung (binary_sensor.flur)": 2, "Bewegung (binary_sensor.bad)": 1, "Tür": 1}
