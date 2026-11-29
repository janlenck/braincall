"""The AI models at start (#108): log line, normalizing, checking at the providers, fallback and saving."""
import json
import logging
from types import SimpleNamespace

import anthropic
import pytest
import requests

import config
import models
from conftest import FakeResponse, make_cfg


def api_error(cls, status=None):
    """An Anthropic SDK error without a real HTTP response."""
    e = cls.__new__(cls)
    Exception.__init__(e, f"Error code: {status}")
    e.status_code = status
    return e


class FakeClaude:
    """The Anthropic client as far as models.py uses it: retrieve(id) and list()."""

    def __init__(self, known=None, error=None):
        self.known = {"claude-haiku-5-5": "Claude Haiku 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5"} \
            if known is None else known
        self.error = error
        self.asked = []
        self.models = self

    def with_options(self, **_):
        return self

    def retrieve(self, model_id, timeout=None):
        self.asked.append(model_id)
        if self.error is not None:
            raise self.error
        if model_id not in self.known:
            raise api_error(anthropic.NotFoundError, 404)
        return SimpleNamespace(id=model_id, display_name=self.known[model_id])

    def list(self, limit=20, timeout=None):
        return SimpleNamespace(data=[SimpleNamespace(id=m) for m in self.known])


class FakeOpenAI:
    """requests.Session with the OpenAI key: GET /v1/models/<id>."""

    def __init__(self, known=("gpt-4o-transcribe", "gpt-4o-mini-tts", "tts-1", "whisper-1"), status=None,
                 error=None):
        self.known, self.status, self.error = set(known), status, error
        self.asked = []

    def get(self, url, timeout=None):
        assert url.startswith(models.OPENAI_MODELS)
        model = url.removeprefix(models.OPENAI_MODELS)
        self.asked.append(model)
        if self.error is not None:
            raise self.error
        if self.status is not None:
            return FakeResponse({"error": "x"}, status=self.status)
        return FakeResponse({"id": model}) if model in self.known else FakeResponse({"error": "x"}, status=404)


@pytest.fixture
def saved(monkeypatch):
    out = {}

    def save(cfg, key, value):
        out[key] = value

    monkeypatch.setattr(config, "save_option", save)
    return out


def app_cfg(**overrides):
    """Running as an app on Home Assistant OS (the Supervisor saves the settings)."""
    return make_cfg(supervisor_token="sv", **overrides)


def models_line(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Models: ")]


def test_log_line_with_display_name(caplog, saved):
    caplog.set_level(logging.INFO)
    cfg = app_cfg()
    assert models.check(cfg, FakeClaude(), FakeOpenAI()) == []
    assert models_line(caplog) == ["Models: Claude Haiku 5.5 (claude-haiku-5-5) | STT gpt-4o-transcribe | "
                                   "TTS gpt-4o-mini-tts, voice nova"]
    assert saved == {}
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_sonnet_shows_as_sonnet(caplog, saved):
    caplog.set_level(logging.INFO)
    cfg = app_cfg(claude_model="claude-sonnet-5-5", tts_model="tts-1", tts_voice="nova")
    assert models.check(cfg, FakeClaude(), FakeOpenAI()) == []
    assert models_line(caplog) == ["Models: Claude Sonnet 5.5 (claude-sonnet-5-5) | STT gpt-4o-transcribe | "
                                   "TTS tts-1, voice nova"]


@pytest.mark.parametrize("raw, expected", [
    (" claude-sonnet-5-5 \n", "claude-sonnet-5-5"),
    ("", "claude-haiku-5-5"),
    ("   ", "claude-haiku-5-5"),
    (None, "claude-haiku-5-5"),
    (5, "claude-haiku-5-5"),
])
def test_load_strips_and_defaults(tmp_path, monkeypatch, raw, expected):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"claude_model": raw, "tts_voice": " nova ", "stt_model": "",
                                "tts_model": "\tgpt-4o-mini-tts"}), encoding="utf-8")
    monkeypatch.setenv("BRAINCALL_CONFIG", str(path))
    cfg = config.load()
    assert cfg.claude_model == expected
    assert (cfg.tts_voice, cfg.stt_model, cfg.tts_model) == ("nova", "gpt-4o-transcribe", "gpt-4o-mini-tts")


@pytest.mark.parametrize("value, reason", [
    ("claude-sonet-5", "not found"),               # typo: Anthropic does not know it
    ("haiku", "is not a Claude model id (claude-…)"),         # no id at all: not even asked
    ("Claude Haiku 5.5", "is not a Claude model id (claude-…)"),
    ("https://api.anthropic.com/claude-x", "is not a Claude model id (claude-…)"),
])
def test_wrong_claude_model_falls_back_and_is_saved(caplog, saved, value, reason):
    caplog.set_level(logging.INFO)
    claude = FakeClaude()
    cfg = app_cfg(claude_model=value)
    problems = models.check(cfg, claude, FakeOpenAI())
    assert cfg.claude_model == "claude-haiku-5-5"
    assert saved == {"claude_model": "claude-haiku-5-5"}
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert errors[0].startswith(f"claude_model {value!r} {reason}, using claude-haiku-5-5 (saved in the settings)")
    assert "claude-sonnet-5-5" in errors[0]  # what is allowed: the models of the key
    assert problems == [f"claude_model {value!r} {reason}, using claude-haiku-5-5 (saved in the settings)"]
    assert (value in claude.asked) == (reason == "not found")
    assert models_line(caplog)[0].startswith("Models: Claude Haiku 5.5 (claude-haiku-5-5) | ")


def test_without_supervisor_nothing_is_saved(caplog, monkeypatch):
    monkeypatch.setattr(config, "save_option", lambda *a: pytest.fail("config.json is never rewritten"))
    cfg = make_cfg(claude_model="claude-sonet-5")
    problems = models.check(cfg, FakeClaude(), FakeOpenAI())
    assert cfg.claude_model == "claude-haiku-5-5"
    assert problems == ["claude_model 'claude-sonet-5' not found, using claude-haiku-5-5 "
                        "(for this run, config.json is not changed)"]


def test_saving_fails_fallback_still_used(caplog, monkeypatch):
    def refuse(cfg, key, value):
        raise RuntimeError('the Supervisor answered 400 {"options": {"sip_password": "geheim"}}')

    monkeypatch.setattr(config, "save_option", refuse)
    cfg = app_cfg(claude_model="claude-sonet-5")
    problems = models.check(cfg, FakeClaude(), FakeOpenAI())
    assert cfg.claude_model == "claude-haiku-5-5"
    assert problems == ["claude_model 'claude-sonet-5' not found, using claude-haiku-5-5 "
                        "(for this run, it could not be saved in the settings (see the log))"]
    # the Supervisor's answer may echo options: only in the log (filtered there), never in the notification
    assert "geheim" not in models.notify_text(cfg, problems)[1]
    assert any("the Supervisor answered 400" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


@pytest.mark.parametrize("error", [
    api_error(anthropic.AuthenticationError, 401),
    api_error(anthropic.InternalServerError, 529),
    api_error(anthropic.PermissionDeniedError, 403),
    anthropic.APIConnectionError.__new__(anthropic.APIConnectionError),
])
def test_anthropic_not_reachable_keeps_the_value(caplog, saved, error):
    caplog.set_level(logging.INFO)
    cfg = app_cfg(claude_model="claude-sonnet-5-5")
    assert models.check(cfg, FakeClaude(error=error), FakeOpenAI()) == []
    assert cfg.claude_model == "claude-sonnet-5-5"
    assert saved == {}
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and warnings[0].startswith("claude_model 'claude-sonnet-5-5' could not be checked")
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert models_line(caplog)[0].startswith("Models: claude-sonnet-5-5 | ")  # no display name


@pytest.mark.parametrize("http", [FakeOpenAI(status=401), FakeOpenAI(status=503),
                                  FakeOpenAI(error=requests.ConnectionError("no route"))])
def test_openai_not_reachable_keeps_the_values(caplog, saved, http):
    cfg = app_cfg(stt_model="gpt-4o-mini-transcribe", tts_model="gpt-4o-mini-tts-2025-03-20")
    assert models.check(cfg, FakeClaude(), http) == []
    assert (cfg.stt_model, cfg.tts_model) == ("gpt-4o-mini-transcribe", "gpt-4o-mini-tts-2025-03-20")
    assert saved == {}
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2


@pytest.mark.parametrize("key, value, reason", [
    ("stt_model", "gpt-4o-transcibe", "not found"),
    ("stt_model", "gpt 4o transcribe", "is not a model id"),
    ("tts_model", "https://evil.example/v1", "is not a model id"),
    ("tts_model", "gpt-4o-tts", "not found"),
])
def test_wrong_speech_model_falls_back(caplog, saved, key, value, reason):
    http = FakeOpenAI()
    cfg = app_cfg(**{key: value})
    problems = models.check(cfg, FakeClaude(), http)
    default = config.DEFAULTS[key]
    assert cfg[key] == default
    assert saved == {key: default}
    assert problems == [f"{key} {value!r} {reason}, using {default} (saved in the settings)"]
    assert (value in http.asked) == (reason == "not found")
    assert default in http.asked  # the fallback is checked too


def test_without_openai_key_only_the_form_is_checked(caplog, saved):
    cfg = app_cfg(stt_model="gpt-5-transcribe", tts_model="bad model")
    problems = models.check(cfg, FakeClaude(), None)
    assert cfg.stt_model == "gpt-5-transcribe"  # not asked: no key, not a wrong value
    assert cfg.tts_model == "gpt-4o-mini-tts"
    assert problems == ["tts_model 'bad model' is not a model id, using gpt-4o-mini-tts (saved in the settings)"]


@pytest.mark.parametrize("tts_model, voice, reason", [
    ("gpt-4o-mini-tts", "onix", "is not a voice of gpt-4o-mini-tts"),
    ("tts-1", "marin", "is not a voice of tts-1"),        # only the newer model has it
    ("gpt-4o-mini-tts", "No va", "is not a voice name"),
])
def test_unknown_voice_falls_back_to_the_default_voice(caplog, saved, tts_model, voice, reason):
    cfg = app_cfg(tts_model=tts_model, tts_voice=voice)
    problems = models.check(cfg, FakeClaude(), FakeOpenAI())
    assert cfg.tts_voice == "nova"
    assert saved == {"tts_voice": "nova"}
    assert problems == [f"tts_voice {voice!r} {reason}, using nova (saved in the settings)"]
    error = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR][0]
    assert "Allowed: alloy, ash" in error


def test_voice_checked_against_the_fallback_tts_model(saved):
    cfg = app_cfg(tts_model="tts-2", tts_voice="marin")  # tts-2 does not exist: gpt-4o-mini-tts, which has marin
    problems = models.check(cfg, FakeClaude(), FakeOpenAI())
    assert (cfg.tts_model, cfg.tts_voice) == ("gpt-4o-mini-tts", "marin")
    assert saved == {"tts_model": "gpt-4o-mini-tts"}
    assert len(problems) == 1


def test_voice_of_an_unknown_tts_model_is_only_checked_for_its_form(saved):
    http = FakeOpenAI(known=("gpt-4o-transcribe", "gpt-6-tts"))
    cfg = app_cfg(tts_model="gpt-6-tts", tts_voice="aurora")
    assert models.check(cfg, FakeClaude(), http) == []
    assert cfg.tts_voice == "aurora"


def test_fallback_not_available_either_is_kept(caplog, saved):
    claude = FakeClaude(known={"claude-opus-5-5": "Claude Opus 5.5"})
    cfg = app_cfg(claude_model="claude-sonet-5")
    problems = models.check(cfg, claude, FakeOpenAI())
    assert cfg.claude_model == "claude-haiku-5-5"
    assert claude.asked == ["claude-sonet-5", "claude-haiku-5-5"]  # no chain beyond the default
    assert problems[-1] == "claude_model: the fallback claude-haiku-5-5 is not available either"
    assert len([r for r in caplog.records if r.levelno == logging.ERROR]) == 2


def test_default_itself_wrong_is_kept_without_saving(caplog, saved):
    claude = FakeClaude(known={"claude-opus-5-5": "Claude Opus 5.5"})
    cfg = app_cfg()
    problems = models.check(cfg, claude, FakeOpenAI())
    assert cfg.claude_model == "claude-haiku-5-5"
    assert saved == {}
    assert problems == ["claude_model 'claude-haiku-5-5' not found; it is the default and is kept"]


def test_notification_text():
    title, text = models.notify_text(make_cfg(language="en"), ["a", "b"])
    assert (title, text) == ("Brain Call: wrong model setting", "a\nb")
    assert models.notify_text(make_cfg(language="auto"), ["a"])[0] == "Brain Call: Modell-Einstellung falsch"


def test_voices_of():
    assert models.voices_of("gpt-4o-mini-tts-2025-03-20") == models.VOICES["gpt-4o-mini-tts"]
    assert models.voices_of("tts-1-hd") == models.VOICES["tts-1-hd"]
    assert models.voices_of("tts-10") is None
    assert config.DEFAULTS["tts_voice"] in models.VOICES[config.DEFAULTS["tts_model"]]
