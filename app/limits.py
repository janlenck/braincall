"""Limits per person (#106): messages per conversation (Brain Assist only) and per day, tokens per day, web searches
and fetches per day. So that one person cannot use up the budget of everyone else, each one is counted per person;
the day counts phone and Brain Assist together and starts at midnight in the configured timezone.

Two levels: admins and everyone else (every other contact and the "*" rules). Each limit is an option, its name for
admins and the same name with _others for everyone else; 0 = no limit.

usage.json in the log folder holds today's counts per person and channel, usage-history.jsonl one line per earlier
day. Over a limit a person gets a fixed sentence without a request to Claude; the others are not affected.
Outbound calls and the evaluation of planned calls count as SYSTEM with the admins' limits: an admin planned them,
nobody asks there."""
import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import config

log = logging.getLogger("limits")

OTHERS = "_others"
COUNTS = ("messages", "tokens", "searches", "fetches")
SYSTEM = "system"
DAY_LIMITS = (("max_messages_per_day", "messages"), ("max_tokens_per_day", "tokens"))
WEB_LIMITS = (("web_max_searches_per_day", "searches"), ("web_max_fetches_per_day", "fetches"))
CONVERSATION = "conversation"
DAY = "day"

# the fixed sentences over a limit: no request to Claude, nothing it costs
SENTENCES = {
    DAY: {"de": "Für heute ist das Limit erreicht, ich kann erst morgen wieder helfen.",
          "en": "The limit for today has been reached, I can only help again tomorrow.",
          "uk": "Ліміт на сьогодні вичерпано, я зможу допомогти лише завтра."},
    CONVERSATION: {"de": "Dieses Gespräch hat sein Limit erreicht. Bitte ein neues Gespräch beginnen.",
                   "en": "This conversation has reached its limit. Please start a new one.",
                   "uk": "Ця розмова досягла ліміту. Будь ласка, почніть нову."},
}
GOODBYE = {"de": " Ich lege jetzt auf. Tschüss!", "en": " I'll hang up now. Bye!",
           "uk": " Я завершую дзвінок. До побачення!"}


def sentence(reason: str, lang: str, phone: bool = False) -> str:
    """The fixed sentence for a limit (DAY or CONVERSATION); on the phone with the goodbye before hanging up."""
    lang = lang if lang in GOODBYE else "de"
    return SENTENCES[reason][lang] + (GOODBYE[lang] if phone else "")


def number(value) -> int:
    """A limit as configured: 0, empty or invalid = no limit."""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def person_key(whom: dict | None, country_code: str = "") -> str:
    """Whom the usage counts for, the same on the phone and in Brain Assist: the contact (#93) if known, otherwise
    the Home Assistant user, the number or the device (memory.who, assist.identify)."""
    whom = whom or {}
    if str(whom.get("contact") or "").strip():
        return "contact:" + str(whom["contact"]).strip()
    for field in ("ha_user", "number", "ha_device"):
        value = str(whom.get(field) or "").strip()
        if value:
            return f"{field}:" + (config.norm_number(value, country_code) if field == "number" else value.casefold())
    return "unknown"


def is_admin(access, rule: bool = False) -> bool:
    """The admins' limits: access admin, and not through a "*" rule."""
    return "admin" in (access or ()) and not rule


# Tokens weighted by their price (#120): a cache read costs 0.1 of the input price (0.05 on Sonnet 5.5, so 0.1 errs
# on the safe side), a cache write (5 minutes) 1.25; input and output count in full.
WEIGHTS = (("input_tokens", 1.0), ("output_tokens", 1.0), ("cache_creation_input_tokens", 1.25),
           ("cache_read_input_tokens", 0.1))


def raw_tokens(usage) -> dict:
    """The token counts of one response (usage of the API) as reported: missing fields and None count 0."""
    out = {}
    for name, _ in WEIGHTS:
        try:
            out[name] = max(0, int(getattr(usage, name, 0) or 0))
        except (TypeError, ValueError):
            out[name] = 0
    return out


def tokens_of(usage) -> int:
    """The tokens of one response as they count towards the daily limit: weighted by their price, rounded once."""
    if usage is None:
        return 0
    raw = raw_tokens(usage)
    return round(sum(raw[name] * weight for name, weight in WEIGHTS))


def _zero() -> dict:
    return dict.fromkeys(COUNTS, 0)


class Usage:
    """Today's counts per person and channel, kept in <log_dir>/usage.json across restarts. At midnight the day
    goes as one line into usage-history.jsonl and the counts start over."""

    def __init__(self, cfg, path=None, history=None):
        self.cfg = cfg
        folder = Path(cfg.log_dir or ".")
        self.path = Path(path) if path else folder / "usage.json"
        self.history = Path(history) if history else folder / "usage-history.jsonl"
        self.lock = threading.Lock()
        self.day = ""
        self.people: dict = {}
        self._loaded = False

    def _today(self) -> str:
        return datetime.now(ZoneInfo(self.cfg.timezone or "Europe/Berlin")).strftime("%Y-%m-%d")

    def _sync(self):
        """Loads the file once and starts a new day at midnight (call with the lock held)."""
        if not self._loaded:
            self._loaded = True
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.day = str(data.get("day") or "")
                people = data.get("people")
                self.people = people if isinstance(people, dict) else {}
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, AttributeError) as e:
                log.warning("Reading %s failed: %s", self.path, e)
        today = self._today()
        if self.day != today:
            if self.day and self.people:
                try:
                    self.history.parent.mkdir(parents=True, exist_ok=True)
                    with self.history.open("a", encoding="utf-8") as f:
                        f.write(json.dumps({"day": self.day, "people": self.people}, ensure_ascii=False) + "\n")
                except OSError as e:
                    log.warning("Saving %s failed: %s", self.history, e)
            had = bool(self.day)
            self.day = today
            self.people = {}
            if had:  # the old day is archived once, also if no count follows before a restart
                self._save()

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"day": self.day, "people": self.people}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("Saving %s failed: %s", self.path, e)

    def add(self, key: str, channel: str, name: str = "", admin: bool = False, **counts):
        """Adds to today's counts of a person in a channel ("phone", "assist", "tasks")."""
        counts = {k: int(v) for k, v in counts.items() if k in COUNTS and v}
        if not counts:
            return
        with self.lock:
            self._sync()
            person = self.people.setdefault(key, {})
            if name:
                person["name"] = name
            person["admin"] = admin
            used = person.setdefault(channel, _zero())
            for k, v in counts.items():
                used[k] = int(used.get(k) or 0) + v
            self._save()

    def totals(self, key: str) -> dict:
        """Today's counts of a person, all channels together."""
        with self.lock:
            self._sync()
            out = _zero()
            for used in (self.people.get(key) or {}).values():
                if isinstance(used, dict):
                    for k in COUNTS:
                        out[k] += int(used.get(k) or 0)
            return out

    def today(self) -> dict:
        """All of today: {key: {"name", "admin", channel: counts}}."""
        with self.lock:
            self._sync()
            return json.loads(json.dumps(self.people))

    def meter(self, whom: dict | None, access, channel: str, name: str = "", rule: bool = False) -> "Meter":
        """The meter of one person for a call or a conversation. rule: the person came in through a "*" entry,
        which counts as everyone else even with access admin."""
        return Meter(self, person_key(whom, self.cfg.country_code or ""), is_admin(access, rule), channel, name)

    def system(self) -> "Meter":
        """Outbound calls and the evaluation of planned calls."""
        return Meter(self, SYSTEM, True, "tasks", "outbound calls and tasks")


class Meter:
    """The limits of one person in one call or Brain Assist conversation: the messages of the conversation, and
    through Usage what the person used today in every channel."""

    def __init__(self, usage: Usage, key: str, admin: bool, channel: str, name: str = ""):
        self.usage = usage
        self.key = key
        self.admin = admin
        self.channel = channel
        self.name = name
        self.conversation = 0  # messages in this conversation

    def limit(self, option: str) -> int:
        """The configured limit for this person's level; 0 = no limit."""
        return number(self.usage.cfg.get(option if self.admin else option + OTHERS))

    def over(self) -> str:
        """"" if the person may go on; CONVERSATION (Brain Assist) or DAY if a limit is reached."""
        if self.channel == "assist":
            most = self.limit("max_messages_per_conversation")
            if most and self.conversation >= most:
                return CONVERSATION
        today = self.usage.totals(self.key)
        for option, what in DAY_LIMITS:
            most = self.limit(option)
            if most and today[what] >= most:
                return DAY
        return ""

    def message(self):
        """One message of the person (a request in Brain Assist, an utterance answered on the phone)."""
        self.conversation += 1
        self.add(messages=1)

    def add(self, **counts):
        self.usage.add(self.key, self.channel, self.name, self.admin, **counts)

    def web_left(self) -> tuple:
        """(searches, fetches) the person may still make today; None = no daily limit."""
        today = self.usage.totals(self.key)
        out = []
        for option, what in WEB_LIMITS:
            most = self.limit(option)
            out.append(max(0, most - today[what]) if most else None)
        return tuple(out)

    def describe(self) -> str:
        """Today's usage against the limits, for the log: "3/50 messages, 41,200/1,000,000 tokens, …"."""
        today = self.usage.totals(self.key)
        parts = []
        for option, what in DAY_LIMITS + WEB_LIMITS:
            most = self.limit(option)
            parts.append(f"{today[what]:,}/{most:,} {what}" if most else f"{today[what]:,} {what}")
        return ", ".join(parts)
