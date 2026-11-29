"""The AI models at start (#108): which ones run, said once in the log, and whether they exist.

claude_model, stt_model, tts_model and tts_voice are free text. A typo would only show at the first call, as an
API error in the middle of a conversation. So at start each one is checked: its form, then once at the provider
(Anthropic models.retrieve, OpenAI GET /v1/models/<id>) and the voice against the voices of the TTS model.
A wrong value: BrainCall starts anyway with the default for the whole run, says so loudly (ERROR, notification)
and, as an app, writes the default into the settings (config.save_option), so the wrong value does not come back.
A provider that cannot be asked (network, key, 5xx) is no wrong value: WARNING, the configured value is used."""
import logging
import re

import anthropic
import requests

import config

log = logging.getLogger("models")

OPENAI_MODELS = "https://api.openai.com/v1/models/"
TIMEOUT = 10  # seconds per question to a provider; the start waits for it

CLAUDE_ID = re.compile(r"claude-[a-z0-9]+(?:[.-][a-z0-9]+)*")
# no spaces, no slash (no URL, no path in the request), no other signs
OPENAI_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
VOICE_ID = re.compile(r"[a-z0-9][a-z0-9_-]*")

STT_USUAL = ("gpt-4o-transcribe", "gpt-4o-mini-transcribe", "whisper-1")
TTS_USUAL = ("gpt-4o-mini-tts", "tts-1", "tts-1-hd")
_TTS1_VOICES = ("alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer")
# the voices of each TTS model (OpenAI has no API for them); a dated snapshot (gpt-4o-mini-tts-2025-03-20) counts
# as its model. A model not listed here: its voice is only checked for its form
VOICES = {
    "tts-1": _TTS1_VOICES,
    "tts-1-hd": _TTS1_VOICES,
    "gpt-4o-mini-tts": _TTS1_VOICES + ("ballad", "verse", "marin", "cedar"),
}

TITLE = {"de": "Brain Call: Modell-Einstellung falsch", "en": "Brain Call: wrong model setting",
         "uk": "Brain Call: неправильне налаштування моделі"}


def voices_of(model: str) -> tuple | None:
    """The voices of a TTS model, None if it is not known here."""
    for name in sorted(VOICES, key=len, reverse=True):
        if model == name or model.startswith(name + "-"):
            return VOICES[name]
    return None


def _why(e: Exception) -> str:
    status = getattr(e, "status_code", None)
    return f"{type(e).__name__}{f' {status}' if status else ''}: {str(e)[:200]}"


def claude_lookup(client):
    """Whether Anthropic knows the model: (True, display name), (False, "") or (None, why it could not ask)."""
    def lookup(model: str):
        try:
            info = client.with_options(max_retries=1).models.retrieve(model, timeout=TIMEOUT)
        except (anthropic.NotFoundError, anthropic.BadRequestError):
            return False, ""
        except Exception as e:  # noqa: BLE001  network, key, 5xx …: not a wrong model
            return None, _why(e)
        return True, str(getattr(info, "display_name", "") or "")
    return lookup


def claude_ids(client, limit: int = 8) -> str:
    """Some of the models the key may use, for the error message; "" if they cannot be listed."""
    try:
        page = client.with_options(max_retries=0).models.list(limit=limit, timeout=TIMEOUT)
        return ", ".join(m.id for m in page.data)
    except Exception:  # noqa: BLE001  only a hint
        return ""


def openai_lookup(http):
    """Whether OpenAI knows the model: (True, ""), (False, "") or (None, why it could not ask)."""
    def lookup(model: str):
        try:
            r = http.get(OPENAI_MODELS + model, timeout=TIMEOUT)
        except requests.RequestException as e:
            return None, _why(e)
        if r.status_code == 404:
            return False, ""
        if r.status_code != 200:
            return None, f"OpenAI answered {r.status_code}"
        return True, ""
    return lookup


def _keep(cfg, key, value) -> str:
    """The fallback for the whole run, and as an app in the settings too. What happened, for the messages."""
    cfg[key] = value
    if not cfg.supervisor_token:  # a config.json of its own is never rewritten
        return "for this run, config.json is not changed"
    try:
        config.save_option(cfg, key, value)
    except Exception as e:  # noqa: BLE001  it is used all the same, for this run
        # the reason only in the log: the Supervisor's answer may echo options (keys, passwords), and the log filter
        # replaces them there, not in the notification
        log.warning("%s: %s could not be saved in the settings (%s)", key, value, e)
        return "for this run, it could not be saved in the settings (see the log)"
    return "saved in the settings"


def _check(cfg, key, wrong, lookup, allowed, problems) -> str:
    """One value: its form (wrong(value) -> reason or ""), then lookup(value) at the provider. Wrong: the default.
    Returns what the provider said of the value used (the display name of a Claude model), else ""."""
    value = cfg[key]
    reason = wrong(value)
    if not reason and lookup is not None:
        found, info = lookup(value)
        if found is None:
            log.warning("%s %r could not be checked (%s): it is used as configured", key, value, info)
            return ""
        if found:
            return info
        reason = "not found"
    if not reason:  # nobody to ask (no OpenAI key, an unknown TTS model's voice): the form is all there is
        return ""
    default = config.DEFAULTS[key]
    hint = allowed() if callable(allowed) else allowed
    if value == default:  # no other to fall back on: no endless chain
        log.error("%s %r %s%s; it is the default and is kept", key, value, reason, f" (allowed: {hint})" * bool(hint))
        problems.append(f"{key} {value!r} {reason}; it is the default and is kept")
        return ""
    done = _keep(cfg, key, default)
    log.error("%s %r %s, using %s (%s)%s. Correct it in the settings", key, value, reason, default, done,
              f". Allowed: {hint}" * bool(hint))
    problems.append(f"{key} {value!r} {reason}, using {default} ({done})")
    if lookup is None:
        return ""
    found, info = lookup(default)
    if found is False:
        log.error("%s: the fallback %s is not available either; it is kept", key, default)
        problems.append(f"{key}: the fallback {default} is not available either")
    return info if found else ""


def check(cfg, client, http=None) -> list[str]:
    """Checks the four values at start (see the module), logs which models run and returns what was wrong
    (for the notification), [] if all is well. http: a session with the OpenAI key, None without one (only the
    form of the speech models is checked then)."""
    problems: list[str] = []
    name = _check(cfg, "claude_model",
                  lambda v: "" if CLAUDE_ID.fullmatch(v) else "is not a Claude model id (claude-…)",
                  claude_lookup(client), lambda: claude_ids(client) or "a Claude model id like claude-haiku-5-5",
                  problems)
    openai = openai_lookup(http) if http is not None else None
    for key, usual in (("stt_model", STT_USUAL), ("tts_model", TTS_USUAL)):
        _check(cfg, key, lambda v: "" if OPENAI_ID.fullmatch(v) else "is not a model id", openai,
               ", ".join(usual), problems)
    voices = voices_of(cfg.tts_model)

    def wrong_voice(v):
        if not VOICE_ID.fullmatch(v):
            return "is not a voice name"
        return "" if voices is None or v in voices else f"is not a voice of {cfg.tts_model}"

    # the default voice is checked against the model's voices too
    _check(cfg, "tts_voice", wrong_voice, (lambda v: (voices is None or v in voices, "")) if voices else None,
           ", ".join(voices or ()), problems)
    log.info("Models: %s | STT %s | TTS %s, voice %s", f"{name} ({cfg.claude_model})" if name else cfg.claude_model,
             cfg.stt_model, cfg.tts_model, cfg.tts_voice)
    return problems


def notify_text(cfg, problems: list[str]) -> tuple[str, str]:
    """Title and text of the notification about wrong model settings."""
    lang = cfg.language if cfg.language in TITLE else "de"
    return TITLE[lang], "\n".join(problems)
