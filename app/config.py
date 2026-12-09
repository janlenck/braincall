"""Configuration from config.json (next to the app folder, or referenced from there).
API keys may also come from environment variables."""
import json
import re
import os
import secrets
import threading
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

DEFAULTS = {
    # SIP / FRITZ!Box
    "sip_server": "192.168.178.1",
    "sip_port": 5060,
    "sip_user": "",
    "sip_password": "",
    "local_ip": "",            # empty = detect automatically
    "sip_local_port": 5062,
    "rtp_port_min": 30000,
    "rtp_port_max": 30100,
    # who to call / who may call
    "default_number": "",      # target of the test call (key A, test-call.bat), grants no rights
    # [{"number", "name", "access", …}]; "*" = everyone else, not listed = rejected. For Brain Assist an entry may
    # have "ha_user" and/or "ha_device" (Home Assistant user, device or area) instead of or next to "number"
    "callers": [],
    "country_code": "49",      # +49 / 0049 count as the same number as a leading 0
    "ring_timeout": 90,        # seconds to ring before an unanswered outbound call is cancelled
    # Claude
    "anthropic_api_key": "",
    "claude_model": "claude-haiku-5-5",
    "assistant_name": "Claudine",
    "owner_name": "",          # whose assistant this is, e.g. "Jan Lenck" (first name is used to address)
    "language": "de",          # "de", "uk", "en" or "auto" (answers in the caller's language)
    "extra_prompt": "",
    "timezone": "Europe/Berlin",
    # OpenAI STT/TTS
    "openai_api_key": "",
    "stt_model": "gpt-4o-transcribe",
    "tts_model": "gpt-4o-mini-tts",
    "tts_voice": "nova",
    "tts_instructions": "Speak natural, brisk German like on the phone.",
    # voice activity detection (VAD)
    "vad_min_energy": 500,
    "end_silence_ms": 450,     # pause after which an utterance is finished and answered
    "speculative_ms": 300,     # STT and Claude start after this pause, spoken only after end_silence_ms; 0 = off
    "silence_timeout": 12,
    "max_call_minutes": 10,    # a call ends after this long (a minute before, Claude is told to wrap up); 0 = no limit
    # limits per person (#106): the name for admins, _others for everyone else (other contacts, "*" rules);
    # a day counts phone and Brain Assist together; over a limit a fixed sentence, no request to Claude; 0 = no limit
    "max_messages_per_conversation": 50,         # Brain Assist only (on the phone max_call_minutes)
    "max_messages_per_conversation_others": 20,
    "max_messages_per_day": 300,
    "max_messages_per_day_others": 50,
    "max_tokens_per_day": 5000000,               # input and output, all tool rounds
    "max_tokens_per_day_others": 1000000,
    "barge_in": True,
    "barge_in_min_ms": 1000,   # how long the caller must speak before the assistant lets itself be interrupted
    # fillers and status phrases (cached audio in <log_dir>/cache, like the greetings)
    "fillers": True,           # "Hmm…", "Moment, ich schau kurz nach" … while the answer is being prepared
    "filler_delay_ms": 600,    # a filler only if the answer has no audio this long after the caller's speech
    "still_working_s": 5,      # "Ich bin noch dran" after this many seconds without anything said; 0 = off
    # logs and call notes
    "log_dir": "",             # empty = logs\ in the project folder
    "log_level": "info",       # "trace", "debug", "info" or "warning"
    "caller_memory": "none",   # summaries of earlier calls per number as context: "none", days (e.g. 30), "forever"
    # HTTP API (call trigger, planned calls, Brain Assist): every request needs "Authorization: Bearer <token>"
    "http_port": 8099,
    # empty = a token is generated (api-token.txt in the log folder) and the API listens on 127.0.0.1 only;
    # set = this token, and the API is reachable in the LAN
    "api_token": "",
    # Home Assistant
    "ha_url": "",
    "ha_token": "",
    "ha_verify_ssl": True,     # true/false or path to the CA certificate (.crt/.pem)
    "notify_services": [],     # e.g. ["notify.mobile_app_phone"]: summary after a call goes there
    "shopping_list": "todo.shopping_list",  # the one shopping list: callers with access "shopping", history
    # automatic shopping list: an item that stays checked this long counts as bought, is removed from the list
    # and stored in shopping-history.jsonl in the log folder
    "shopping_auto": False,   # off by default: it removes items from the list on its own
    "shopping_bought_after_minutes": 60,
    # the products bought again and again with their interval (#70); "" or the shopping list itself = none
    "shopping_rhythm_list": "todo.shopping_rhythm",
    # control (only for callers with access "admin")
    "control_domains": ["light", "switch", "fan", "input_boolean", "scene", "script", "climate",
                        "media_player", "cover", "button", "number", "select", "todo",
                        "input_datetime", "automation"],
    "default_calendars": [],   # entity_ids or name parts; empty = all
    "all_day_free_words": [],  # all-day entries whose title contains one of these do not count as busy
    "calendar_write": True,    # allow creating appointments (access admin/calendar, with confirmation)
    # limits for bookings by callers without admin (0 = no limit)
    "calendar_max_hours": 4,         # longest timed booking; all-day bookings are always at most one day
    "calendar_max_days_ahead": 90,   # how far ahead
    "calendar_max_bookings": 2,      # appointments per call
    "confirm_domains": ["cover", "lock", "alarm_control_panel"],  # ask explicitly before acting
    # planned calls with a task (plan_call for admins, POST /tasks): tasks.json in the log folder
    "tasks": True,
    "task_max_retries": 3,           # most further attempts a task may ask for if nobody is reached
    "task_retry_minutes": 15,        # pause between attempts
    "task_max_steps": 6,             # calls that reached someone plus steps of the requester, per task (#92)
    "outbound_hours": "09:00-20:00",  # planned calls only in this time of day; "" = any time
    "outbound_max_calls_per_day": 20,  # planned calls (attempts) per day; 0 = no limit
    # never dialed, whoever asks (also POST /call): numbers starting with these
    "outbound_blocked": ["110", "112", "118", "0137", "019", "0900"],
    # only numbers that match it are dialed, written in national form (+49 4542 1234 -> 045421234); "" = no limit.
    # Default: German mobile (015x-017x) and landline numbers plus internal FRITZ!Box numbers (**6, **611):
    # no short codes (110, 112, 115, 116 117, 118 xx), no service numbers (0137, 0180, 019x, 0700, 0800, 0900),
    # no other countries
    "outbound_allowed_regex": r"\*\*\d{1,4}|0(?:1[5-7]\d{8,9}|(?![789]00)[2-9]\d{5,11})",
    # web search and web fetch (Anthropic server tools), for access admin and read unless "web" per caller says else
    "web_access": False,
    "web_max_searches": 3,           # per turn (one answer); 0 = no limit
    "web_max_fetches": 2,            # per turn; 0 = no limit
    "web_max_searches_per_day": 50,  # per admin and day, phone and Brain Assist together (#106); 0 = no limit
    "web_max_searches_per_day_others": 10,  # per person and day for everyone else (other contacts, "*" rules)
    "web_max_fetches_per_day": 50,
    "web_max_fetches_per_day_others": 10,
    "web_max_content_tokens": 8000,  # longest page text taken in, in tokens; 0 = no limit
    "web_allowed_domains": [],       # only these sites (e.g. ["bahn.de"]); or:
    "web_blocked_domains": [],       # never these sites
    "web_city": "",                  # for local results, e.g. "Mölln" (the timezone is always passed)
    "web_country": "",               # two letters, e.g. "DE"
}

ACCESS = ("admin", "read", "calendar", "shopping", "guest")
LOG_LEVELS = {"trace": 5, "debug": 10, "info": 20, "warning": 30}

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = [""]  # file actually loaded (for the log)
SUPERVISOR = "http://supervisor"
_SAVED: dict = {}  # options saved through the Supervisor in this run: /data/options.json still has the old values
_SAVING = threading.Lock()
WARNINGS: list[str] = []  # logged by main once logging is set up


def dial_form(n) -> str:
    """A number as it is stored and read back: digits, * and # (internal numbers like **611) and a leading +;
    spaces, dashes, slashes and brackets dropped ("04542 4635" -> "045424635"). "+49 (0)151 …" loses the (0)."""
    raw = str(n or "").strip()
    if re.match(r"(\+|00)", raw):
        raw = re.sub(r"\(\s*0\s*\)", "", raw)
    s = re.sub(r"[^\d*#+]", "", raw)
    return s[:1] + s[1:].replace("+", "")


def norm_number(n, country_code="") -> str:
    """Complete number in a comparable and dialable form: digits plus * and # (internal numbers like **611),
    international prefix of the own country folded to a leading 0 (+49151… == 0049151… == 0151…)."""
    s = dial_form(n)
    s = ("00" + s[1:] if s.startswith("+") else s).replace("+", "")
    cc = "00" + re.sub(r"\D", "", str(country_code or ""))
    if len(cc) > 2 and s.startswith(cc):
        s = "0" + s[len(cc):]
    return s


def parse_access(value) -> frozenset:
    """'shopping, calendar' or ["shopping", "calendar"] -> {"shopping", "calendar"}.
    admin includes everything; nothing valid = guest (least privilege)."""
    words = value if isinstance(value, (list, tuple, set, frozenset)) else re.split(r"[,;\s]+", str(value or ""))
    words = {str(w).strip().lower() for w in words} - {""}
    unknown = words - set(ACCESS)
    if unknown:
        WARNINGS.append(f"Unknown access {', '.join(sorted(unknown))} ignored (allowed: {', '.join(ACCESS)})")
    found = words & set(ACCESS)
    if "admin" in found:
        return frozenset({"admin"})
    found.discard("guest")
    return frozenset(found) or frozenset({"guest"})


def entry_numbers(x: dict) -> list[dict]:
    """The numbers of a callers entry or contact as [{"number", "label"}], in their order: "numbers" (each a dict
    or a plain string), with an old single "number" first. "*" is no number (it stands for everyone else)."""
    out = []
    if not isinstance(x, dict):
        return out
    raw = [x.get("number")] + (x.get("numbers") if isinstance(x.get("numbers"), list) else [])
    for n in raw:
        number, label = (n.get("number"), n.get("label")) if isinstance(n, dict) else (n, "")
        number, label = str(number or "").strip(), str(label or "").strip()
        if number and number != "*" and number not in (o["number"] for o in out):
            out.append({"number": number, "label": label})
    return out


def is_rule(entry: dict) -> bool:
    """A callers entry for everyone else ("*" as number, ha_user or ha_device): a rule, not a person."""
    return "*" in (entry.get("number"), entry.get("ha_user"), entry.get("ha_device"))


def _callers(items) -> list:
    """The entries of callers (and contacts, contacts.py) as the code uses them. One needs a number, a mail address,
    or for Brain Assist a Home Assistant user (ha_user: name or id) or device (ha_device: name or id of the device or
    of its area). An entry without number is never dialed and matches no call.
    "numbers" holds every number with its label; "number" is the first one (or "*"), for code that needs one."""
    out = []
    for x in items if isinstance(items, list) else []:
        if not isinstance(x, dict):
            WARNINGS.append(f"Caller entry ignored (not an object): {x}")
            continue
        numbers = entry_numbers(x)
        star = str(x.get("number") or "").strip() == "*"
        ha_user, ha_device, email = (str(x.get(k) or "").strip() for k in ("ha_user", "ha_device", "email"))
        if not (numbers or star or ha_user or ha_device or email):
            WARNINGS.append(f"Caller without number, mail address, ha_user or ha_device ignored: {x}")
            continue
        out.append({"id": str(x.get("id") or "").strip(),
                    "number": "*" if star else (numbers[0]["number"] if numbers else ""),
                    "numbers": numbers,
                    "email": email,
                    "ha_user": ha_user,
                    "ha_device": ha_device,
                    "name": str(x.get("name") or "").strip(),
                    "access": parse_access(x.get("access")),
                    "instructions": str(x.get("instructions") or "").strip(),
                    "language": str(x.get("language") or "").strip(),
                    "notify": x.get("notify") if isinstance(x.get("notify"), bool) else None,
                    "web": x.get("web") if isinstance(x.get("web"), bool) else None,
                    "origin": str(x.get("origin") or "").strip(),
                    "added": str(x.get("added") or "").strip()})
    return out


def phone_of(entry: dict | None, number: str, country_code: str = "") -> str:
    """The label of the entry's number that matches ("laut"); "" if it has none or does not match."""
    key = norm_number(number, country_code)
    for n in (entry or {}).get("numbers") or []:
        if key and norm_number(n["number"], country_code) == key:
            return n["label"]
    return ""


def has_number(entry: dict | None, number: str, country_code: str = "") -> bool:
    """Whether one of the entry's numbers is this number ("+49…", "0049…" and "0…" are the same)."""
    key = norm_number(number, country_code)
    return bool(key) and any(norm_number(n["number"], country_code) == key
                             for n in (entry or {}).get("numbers") or [])


def _shopping(cfg, data: dict):
    """shopping_list from the old list shopping_lists (until 1.9.x): its first entry, as long as shopping_list
    is not set to something else. A form that still shows the old setting must not override the new one."""
    old = data.get("shopping_lists")
    old = [str(x).strip() for x in (old if isinstance(old, list) else [old]) if str(x or "").strip()]
    if old and str(cfg.shopping_list or "").strip() in ("", DEFAULTS["shopping_list"]):
        cfg["shopping_list"] = old[0]
        if len(old) > 1:
            WARNINGS.append(f"shopping_lists is replaced by shopping_list: only {old[0]} is used now, "
                            f"not {', '.join(old[1:])}")
    cfg.pop("shopping_lists", None)
    cfg["shopping_list"] = str(cfg.shopping_list or "").strip()
    rhythm = str(cfg.shopping_rhythm_list or "").strip()
    cfg["shopping_rhythm_list"] = "" if rhythm == cfg.shopping_list else rhythm
    try:
        minutes = int(cfg.shopping_bought_after_minutes)
    except (TypeError, ValueError):
        minutes = 0
    if minutes < 1:
        WARNINGS.append(f"shopping_bought_after_minutes {cfg.shopping_bought_after_minutes!r} is not valid: "
                        f"{DEFAULTS['shopping_bought_after_minutes']} is used")
        minutes = DEFAULTS["shopping_bought_after_minutes"]
    cfg["shopping_bought_after_minutes"] = minutes
    cfg["shopping_auto"] = cfg.shopping_auto is True


MODEL_FIELDS = ("claude_model", "stt_model", "tts_model", "tts_voice")


def _models(cfg):
    """The AI models as the providers know them: spaces around stripped, empty (or not text) = the default.
    Whether they exist is checked at start (models.py, #108)."""
    for key in MODEL_FIELDS:
        value = cfg.get(key)
        value = value.strip() if isinstance(value, str) else ""
        cfg[key] = value or DEFAULTS[key]


def save_option(cfg, key: str, value):
    """Stores one setting for good, as an app on Home Assistant OS: the Supervisor gets the full current options
    (/data/options.json) with only this one changed, and the app's settings show the new value (#74). Needs
    hassio_api in braincall/config.yaml. Raises with the reason if it cannot (not an app, refused …): with a
    config.json of its own BrainCall never rewrites the file."""
    if not cfg.supervisor_token:
        raise RuntimeError("not running as an app on Home Assistant OS")
    path = Path(CONFIG_FILE[0] or "/data/options.json")
    with _SAVING:
        options = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(options, dict):
            raise ValueError(f"{path} holds no options")
        # the Supervisor writes the file only at the next start: what was saved before in this run must stay
        options.update(_SAVED)
        options[key] = value
        r = requests.post(f"{SUPERVISOR}/addons/self/options", json={"options": options}, timeout=15,
                          headers={"Authorization": f"Bearer {cfg.supervisor_token}"})
        if r.status_code != 200:
            # the answer may echo an option; the log filter replaces the configured secrets
            raise RuntimeError(f"the Supervisor answered {r.status_code} {str(r.text or '')[:200]}".strip())
        _SAVED[key] = value


def log_level(cfg) -> int:
    """The configured log level as a number; an unknown name counts as info (with a warning)."""
    name = str(cfg.log_level or "info").strip().lower()
    if name not in LOG_LEVELS:
        WARNINGS.append(f"Unknown log_level {cfg.log_level!r}: info is used (allowed: {', '.join(LOG_LEVELS)})")
        name = "info"
    return LOG_LEVELS[name]


TOKEN_FILE = "api-token.txt"


def api_token(cfg) -> tuple[str, bool]:
    """The token every request to the HTTP API needs, and whether it was generated.
    api_token from the configuration if set; otherwise one generated once and kept in api-token.txt in the log
    folder (the add-on's config folder), so it survives a restart and can be copied from there."""
    token = str(cfg.api_token or "").strip()
    if token:
        return token, False
    path = Path(cfg.log_dir) / TOKEN_FILE
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        token = ""
    if token:
        _owner_only(path)
    else:
        token = secrets.token_urlsafe(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        # created for the owner only (no effect on Windows); never world-readable, not even for a moment
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(token + "\n")
    return token, True


def _owner_only(path: Path):
    """A token file put there by hand may be readable by other users of the computer: restrict it to the owner
    (Unix). Where that is not possible (a folder on a file system without such rights) the log says so."""
    if os.name == "nt":
        return
    try:
        if path.stat().st_mode & 0o077:
            path.chmod(0o600)
    except OSError as e:
        WARNINGS.append(f"{path} may be readable by other users of this computer and could not be restricted "
                        f"to its owner ({e}). Whoever reads the API token can act as any user")


def version() -> str:
    """The BrainCall version: the add-on version in braincall/config.yaml (releases are tagged with it)."""
    try:
        text = (ROOT / "braincall" / "config.yaml").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r'^version: *"?([^"\s]+)"?\s*$', text, re.M)
    return m.group(1) if m else ""


def _strip_jsonc(text: str) -> str:
    """Allows // and /* */ comments and a trailing comma before ] or } (JSONC); strings stay untouched."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] not in "\r\n":
                i += 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return re.sub(r",(\s*[\]}])", r"\1", "".join(out))


def _valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return bool(name)
    except Exception:  # noqa: BLE001  (also POSIX strings like "CET-1CEST" and empty names)
        return False


class Config(dict):
    __getattr__ = dict.get


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    # Pointer file {"path": "C:\\dir\\config.json"} (valid JSON) or {"path": "C:\dir\config.json"} (taken literally)
    m = re.fullmatch(r'\s*\{\s*"path"\s*:\s*"([^"]+)"\s*,?\s*\}\s*', _strip_jsonc(text))
    if m:
        raw = m.group(1)
        # Only decode as JSON if every backslash is doubled; otherwise "C:\temp\new" would turn into tab/newline.
        # A result starting with a single backslash (rooted on the current drive) was a literal UNC path
        # like \\nas/share/config.json, so it stays as written.
        path = raw.replace("\\\\", "\\") if re.fullmatch(r'(?:[^\\]|\\\\)*', raw) else raw
        if path.startswith("\\") and not path.startswith("\\\\"):
            path = raw
        return {"path": path}
    try:
        return json.loads(_strip_jsonc(text))
    except json.JSONDecodeError as e:
        line = text.splitlines()[max(0, e.lineno - 2)] if e.lineno > 1 else ""
        raise SystemExit(f"\n\033[91m{path} is not valid JSON: {e.msg} in line {e.lineno}.\033[0m\n"
                         f"Usually a comma is missing at the end of the line before:\n"
                         f"  line {e.lineno - 1}: {line.strip()[:60]}\n") from None


def load() -> Config:
    # Order: environment variable BRAINCALL_CONFIG > CONFIG_PATH > config.json in the project folder.
    # If that file only contains {"path": "..."}, the referenced file is loaded instead (e.g. in OneDrive,
    # so keys and settings are backed up and never end up in the git repo).
    path = Path(os.environ.get("BRAINCALL_CONFIG") or os.environ.get("CONFIG_PATH") or ROOT / "config.json")
    data = {}
    for _ in range(3):
        if not path.exists():
            if data.get("path"):
                raise SystemExit(f"\n\033[91mConfiguration not found: {path}\033[0m\n"
                                 f"(referenced from config.json in the project folder)\n")
            break
        data = _read(path)
        if set(data) == {"path"}:
            path = Path(os.path.expandvars(data["path"])).expanduser()
            continue
        break
    data.pop("path", None)
    CONFIG_FILE[0] = str(path)
    cfg = Config(DEFAULTS)
    cfg.update({k: v for k, v in data.items() if v is not None and not k.startswith("_")})
    for key, env in (("anthropic_api_key", "ANTHROPIC_API_KEY"),
                     ("openai_api_key", "OPENAI_API_KEY"),
                     ("ha_token", "HA_TOKEN"),
                     ("sip_password", "BRAINCALL_SIP_PASSWORD"),
                     ("api_token", "BRAINCALL_API_TOKEN"),
                     ("log_dir", "BRAINCALL_LOG_DIR")):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    cfg["supervisor_token"] = os.environ.get("SUPERVISOR_TOKEN", "")
    # as written in the settings: contacts.py moves the people into contacts.json and keeps only the "*" rules
    cfg["callers_raw"] = json.loads(json.dumps(cfg.callers)) if isinstance(cfg.callers, list) else []
    cfg["callers"] = _callers(cfg.callers)
    _shopping(cfg, data)
    _models(cfg)
    if cfg.web_allowed_domains and cfg.web_blocked_domains:
        WARNINGS.append("web_allowed_domains and web_blocked_domains are both set: only web_allowed_domains is used")
    # Home Assistant add-on: the Supervisor passes Home Assistant's timezone as TZ
    if not data.get("timezone") and _valid_timezone(os.environ.get("TZ", "")):
        cfg["timezone"] = os.environ["TZ"]
    cfg["log_dir"] = str(Path(os.path.expandvars(cfg.log_dir)).expanduser()) if cfg.log_dir else str(ROOT / "logs")
    # what must not be reachable through Samba or the file editor (Brain Memory, #111): /data in the add-on
    # (run.sh), next to the logs otherwise
    cfg["data_dir"] = os.environ.get("BRAINCALL_DATA_DIR") or cfg.log_dir
    return cfg
