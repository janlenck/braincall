"""One running call: read audio, detect speech, let Claude answer, speak the answer."""
import collections
import logging
import queue
import re
import threading
import time

import numpy as np
from pyVoIP.VoIP import CallState

from audio import FRAME, RATE, encode_g711, rms, u8_to_s16
from brain import HUNG_UP, MUTATING
import limits
import phrases as ph
import rights
import rtpfix
from timing import CallTiming

log = logging.getLogger("session")

# Fixed phrases spoken without the model, per conversation language
PHRASES = {
    "de": {"silence": "Ich höre nichts mehr, ich lege auf. Tschüss!",
           "error": "Bei mir ist gerade ein Fehler aufgetreten. Ich lege auf.",
           "limit": "Die Gesprächszeit ist leider um, ich lege jetzt auf. Tschüss!"},
    "uk": {"silence": "Я вас більше не чую, тому завершую дзвінок. До побачення!",
           "error": "У мене сталася помилка. Я завершую дзвінок.",
           "limit": "На жаль, час розмови вичерпано, я завершую дзвінок. До побачення!"},
    "en": {"silence": "I can't hear you anymore, I'll hang up now. Bye!",
           "error": "Something went wrong on my side. I'll hang up now.",
           "limit": "Sorry, our time for this call is up, I'll hang up now. Bye!"},
}

ENDED = object()
TIMEOUT = object()
LIMIT = object()        # max_call_minutes reached (#22)
WRAP_UP_S = 60.0        # this long before max_call_minutes the model is told to wrap up
HARD_LIMIT_S = 45.0     # this long after max_call_minutes the call is cut off, also in the middle of a turn

# Voice activity detection on 20 ms frames
ECHO_FACTOR = 4.0       # while we speak the threshold is raised so the echo of our own voice does not count
ONSET_IDLE = 3          # consecutive loud frames that start an utterance while we are silent
ONSET_PLAYING = (8, 12)  # loud frames among the last frames that start a possible barge-in while we speak
GAP_FRAMES = 8          # pauses up to 160 ms inside speech count as speech (barge-in time)
AFTER_ANSWER = 10       # loud frames after our answer ended that keep an utterance begun while we spoke
GRACE_S = 0.6           # no barge-in at the very start of an answer

# What is played: the answer, or a phrase from the cache (greeting, filler, status phrase)
ANSWER, GREETING, FILLER = "answer", "greeting", "filler"
MAILBOX_S = 2.0         # outbound: a first utterance with more speech than this may be a mailbox announcement
MAILBOX_PAUSE_S = 1.5   # a mailbox announcement is over, beep included, after this long without a sound
MAILBOX_MAX_S = 40.0    # longest wait for that pause before the message is spoken anyway
# outbound: a person who says "Guten Tag." waits for an answer, a recording goes on at once ("Guten Tag." - 0.4 s -
# "Dieser Anruf kann nicht entgegengenommen werden …", #85). Speech again within this time is the same announcement
MAILBOX_GAP_S = 1.0
# Words only a mailbox announcement uses (de, en, uk): the box itself, or speaking "after the tone". Not "nicht
# erreichbar" or "Nachricht hinterlassen" alone: a person answering for someone else says that as well.
MAILBOX_WORDS = re.compile(
    r"mail[\s-]?box|mobil\w*[\s-]?box|sprach[\s-]?box|voice[\s-]?(?:mail|box)|anrufbeantworter|answering machine"
    r"|nach dem (?:signal|piep|ton\b)|after the (?:tone|beep)"
    r"|автовідповідач|голосов\w+ пошт|після (?:звукового )?сигналу", re.I)
HOLD_MAX_S = 4.0        # longest the first sentence waits for a caller who started speaking while we thought
STILL_MAX = 3           # "I'm still on it" at most this often per turn


class Utterance:
    """What the caller said between two pauses. Transcribed in the background as soon as it ends.
    A tentative utterance is cut after speculative_ms of silence: final once the pause reaches end_silence_ms,
    cancelled if the caller goes on speaking (then a longer utterance follows)."""

    def __init__(self, pcm: np.ndarray, ended_at: float, detected_at: float, voiced_s: float = 0.0,
                 tentative: bool = False):
        self.pcm = pcm
        self.ended_at = ended_at          # last speech of the caller (time.monotonic)
        self.detected_at = detected_at    # when the pause was long enough
        self.voiced_s = voiced_s
        self.tentative = tentative
        self.text: str | None = None      # None until the transcription is done
        self.stt_done_at = 0.0
        self.done = threading.Event()
        self.final = threading.Event()
        self.cancelled = threading.Event()
        self.while_thinking = False       # ended while the model prepared an answer it could not take it into
        self.overlapped = False           # we played something (answer, greeting, filler) while it was said
        self.noted = False                # in the transcript and log
        if not tentative:
            self.final.set()

    def __len__(self) -> int:
        return len(self.pcm)


class CallSession:
    def __init__(self, call, brain, speech, cfg, phrases=None):
        self.call = call
        self.brain = brain
        self.speech = speech
        self.cfg = cfg
        self.phrases = phrases  # PhraseCache; None = no cached greeting and no fillers
        self.active = True

        self.utterances: queue.Queue = queue.Queue()
        self.user_speaking = threading.Event()
        self.speech_started_at = 0.0
        self.playing = threading.Event()  # set for the whole answer, from its first sentence until it is spoken
        self.interrupt = threading.Event()
        self._answer_lock = threading.Lock()
        self.answer_started_at = 0.0

        # turn state, guarded by _answer_lock
        self.restart = threading.Event()  # the caller spoke while the model was thinking: answer everything
        self._thinking = False            # from taking the caller's words until the first sentence is played
        self._side_effects = False        # a changing tool ran in this turn: no restart any more
        self._turn_audio = False          # the first sentence of the answer has been synthesized
        self._turn_said = False           # the model said something in this turn
        self._turn_phrase = False         # a filler or status phrase was played in this turn
        self._turn_tool_phrase = False    # a status phrase for a tool ("Ich schaue in den Kalender.") was played
        self._turn_last_sentence = 0.0    # start of the last sentence played in this turn
        self._turn_token = 0
        self._stale_before = 0.0          # utterances that ended before this belong to an earlier question
        self._last_output_at = 0.0        # end of the last audio we played
        self._last_phrase = ""
        self._spec_turn: Utterance | None = None
        self._turn_heard: list = []
        self._timer = None
        self.timing = CallTiming()

        self.sentence_q: queue.Queue = queue.Queue()
        self.audio_q: queue.Queue = queue.Queue()
        self.transcript: list[str] = []
        self.sensitive = False  # the logbook was read (#124): answers at info only by their length
        self.access = frozenset({"guest"})
        self.web = False  # the caller's web setting (main.web_for): None = by access, False = never
        self.actions: list[str] = []  # changing tool calls, for the summary
        self.counters: dict[str, int] = {}  # per-call limits, e.g. bookings by callers without admin
        self.call_info: dict = {}  # number and name of the caller, grants of a planned call (Brain.turn call=)
        self.meter = None  # limits.Meter of the caller (#106), set by main for incoming calls; None = no limits
        self.caller_turns = 0
        self.started_at = time.monotonic()  # start of the conversation, for max_call_minutes (set again in run)
        self.limit_reached = False          # max_call_minutes ended the call (#22)
        self._wrap_up_noted = False
        self.language = cfg.language or "de"
        self.caller_label = "caller"
        self.last_text = ""
        # outbound calls: a mailbox instead of a person (see _mailbox)
        self.leave_message = True
        self.mailbox = False              # the phone system recognized a mailbox announcement
        self.message_left = False         # ... and at least one sentence of our message was played after it
        self._opening = False             # until the callee answers what we said (not over it): a mailbox may show
        self._spoke = False               # outbound: an answer of the model was played to the other side
        self._turns_spoke = 0             # caller_turns when that happened (unanswered)
        self._said_and_left = False       # the model said its piece in its first answer and hung up itself
        self.outbound = False
        self._suspect = False             # long first utterance: maybe a mailbox, no thinking sounds into it
        self._callee_text = ""            # what the callee said during the opening
        self._greet = ""                  # the cached greeting of this call
        self._announcement = False        # the mailbox may still be talking: nothing is played yet
        self._heard_at = time.monotonic()  # last sound of an utterance from the other side
        self._turn_cut = False            # the last turn was interrupted by the other side (barge-in)
        self.owner = (cfg.owner_name or "").strip()                 # "Jan Lenck"
        self.owner_first = self.owner.split()[0] if self.owner else "the owner"
        self.codec = rtpfix.setup(call)

        # VAD state (see _frame)
        self.noise = 200.0
        self._end_frames = max(10, int(cfg.end_silence_ms / 20))
        spec = int(float(cfg.speculative_ms or 0) / 20)
        self._spec_frames = spec if 0 < spec < self._end_frames else 0
        self._waiting = threading.Event()                 # waiting for the caller: speculative start allowed
        self._spec: Utterance | None = None               # tentative utterance of the running segment
        self._run = 0                                     # consecutive loud frames before an utterance
        self._recent: collections.deque = collections.deque(maxlen=ONSET_PLAYING[1])
        self._pre: collections.deque = collections.deque(maxlen=15)  # 300 ms pre-roll
        self._in_speech = False
        self._buf: list[np.ndarray] = []
        self._silent = 0
        self._gap = 0
        self._started_while_playing = False
        self._overlaps_answer = False                     # the answer went on during this utterance
        self._barged = False                              # this utterance interrupted the answer
        self.seg_voiced = 0                               # speech frames of the current utterance
        self._after_answer = 0
        self._peak = 0.0
        self._seg_thr = 0.0
        self._seg_thinking = False                        # the current utterance began while the model thought

    # ------------------------------------------------------------------ Status
    def alive(self) -> bool:
        return self.active and self.call.state == CallState.ANSWERED

    def time_left(self) -> float | None:
        """Seconds until max_call_minutes is reached (may be negative), None = no limit."""
        try:
            limit = float(self.cfg.max_call_minutes or 0) * 60
        except (TypeError, ValueError):
            limit = 0.0
        return limit - (time.monotonic() - self.started_at) if limit > 0 else None

    def _over_limit(self, grace: float = 0.0) -> bool:
        left = self.time_left()
        return left is not None and left <= -grace

    def _wrap_up(self, messages):
        """Once, about WRAP_UP_S before max_call_minutes: the model is told to come to an end (#22)."""
        left = self.time_left()
        if self._wrap_up_noted or left is None or left > WRAP_UP_S:
            return
        self._wrap_up_noted = True
        log.info("Call limit (%s min) in %.0f s: asking to wrap up", self.cfg.max_call_minutes, max(0, left))
        self._add_user(messages, "[System: This call reaches its maximum length in about one minute and is then "
                                 "ended by the phone system. Come to an end now: briefly sum up what was agreed, "
                                 "say goodbye and hang up.]")

    def _end_at_limit(self):
        """max_call_minutes reached: a fixed goodbye, then the call is hung up (run)."""
        log.warning("Call limit (%s min) reached: hanging up", self.cfg.max_call_minutes)
        self.limit_reached = True
        self.transcript.append(f"[Call ended by the phone system: maximum length ({self.cfg.max_call_minutes} min) "
                               "reached]")
        with self._answer_lock:  # also from a turn the caller restarted: the goodbye must not be dropped
            self._thinking = False
            self.restart.clear()
        self.interrupt.clear()
        self.say(PHRASES.get(self.language, PHRASES["de"])["limit"])
        self.wait_spoken()

    @property
    def unanswered(self) -> bool:
        """Outbound: we said something, and the other side never answered any of it before the call ended (hung
        up or silence), the model did not end it: nobody was reached in person, e.g. a mailbox that was not
        recognized (#85). The task is tried again (main.settle_task). Not when the model said all in its first
        answer and hung up itself, nor once the other side showed to be a person (the opening is over)."""
        return (self.outbound and self._opening and self._spoke and self.caller_turns == self._turns_spoke
                and not self.mailbox and not self._said_and_left)

    # ------------------------------------------------------------------ input
    def _reader(self):
        """Reads one frame every 20 ms (non-blocking; pyVoIP would otherwise block on digital silence)."""
        next_t = time.monotonic()
        while self.alive():
            if self._over_limit(HARD_LIMIT_S):
                # the goodbye at the limit comes between turns; a turn that does not end is cut off here
                log.warning("Call limit (%s min) passed by %.0f s: cutting the call off", self.cfg.max_call_minutes,
                            HARD_LIMIT_S)
                if not self.limit_reached:
                    self.limit_reached = True
                    self.transcript.append(f"[Call cut off by the phone system: maximum length "
                                           f"({self.cfg.max_call_minutes} min) passed]")
                break
            try:
                data = self.call.read_audio(FRAME, False)
            except Exception:  # noqa: BLE001  call ended
                break
            self._frame(u8_to_s16(data), time.monotonic())

            next_t += FRAME / RATE
            delay = next_t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.monotonic()

        self.active = False
        self.utterances.put(None)

    def _min_frames(self) -> int:
        return int(float(self.cfg.barge_in_min_ms or 1000) / 20)

    def _frame(self, a: np.ndarray, now: float):
        """One 20 ms frame: finds utterances and interrupts the answer when the caller really speaks."""
        e = rms(a)
        playing = self.playing.is_set()
        thr = max(float(self.cfg.vad_min_energy), self.noise * 3.0)
        if playing:
            thr *= ECHO_FACTOR  # do not mistake the echo of our own voice for the caller
        loud = e > thr

        if not self._in_speech:
            self._pre.append(a)
            self._recent.append(loud)
            if loud:
                self._run += 1
            else:
                self._run = 0
                if not playing:  # frozen while we speak, our echo must not raise the noise floor
                    self.noise = max(50.0, 0.95 * self.noise + 0.05 * e)
            # while we speak, loud frames with short dips start a possible barge-in
            onset = sum(self._recent) if playing else self._run
            if onset >= (ONSET_PLAYING[0] if playing else ONSET_IDLE):
                self._in_speech = True
                self._started_while_playing = self._overlaps_answer = playing
                self._buf = list(self._pre)
                self._silent = self._gap = self._after_answer = 0
                self._barged = False
                self.seg_voiced = onset
                self._peak, self._seg_thr = e, thr
                self._recent.clear()
                self.speech_started_at = self._heard_at = now
                self._seg_thinking = self._thinking
                self.user_speaking.set()
            return

        self._buf.append(a)
        self._peak = max(self._peak, e)
        if playing:  # also speech begun while the model was thinking may interrupt once we speak
            self._overlaps_answer = True
        self._silent = 0 if e > thr * 0.7 else self._silent + 1
        if loud:
            # short pauses between syllables and words count as speech
            self.seg_voiced += 1 + (self._gap if self._gap <= GAP_FRAMES else 0)
            self._gap = 0
            self._heard_at = now
            if not playing:
                self._after_answer += 1
        else:
            self._gap += 1

        if self._barge(now):
            log.info("%s interrupts (%d ms speech)", self.caller_label, self.seg_voiced * 20)
            self._barged = True
            if self._opening and not self._spoke:
                self._suspect = True  # talking over the greeting: maybe the rest of an announcement, no fillers
            with self._answer_lock:
                self.interrupt.set()
                self.playing.clear()  # the rest of the answer is dropped, listen with the normal threshold

        if self._spec is not None and self._silent == 0:
            self._spec.cancelled.set()  # the caller goes on speaking: the speculative answer is dropped
            log.debug("speculative start cancelled, %s goes on speaking", self.caller_label)
            self._spec = None
        elif (self._spec is None and self._spec_frames and self._silent == self._spec_frames
              and self._waiting.is_set() and not self._started_while_playing and not playing
              and len(self._buf) - self._silent >= 10):
            self._speculate(now)

        if self._silent >= self._end_frames or len(self._buf) >= 1500:
            self._end_segment(now)

    def _speculate(self, now: float):
        """A short pause: transcribe and answer already, the answer is only spoken once the pause is long enough."""
        u = Utterance(np.concatenate(self._buf), now - self._silent * FRAME / RATE, now,
                      self.seg_voiced * FRAME / RATE, tentative=True)
        self._spec = u
        self._transcribe_async(u)
        self.utterances.put(u)

    def _end_segment(self, now: float = 0.0):
        now = now or time.monotonic()
        self._in_speech = False
        self._run = 0
        self.user_speaking.clear()
        keep = len(self._buf) - self._silent >= 10
        if self._started_while_playing:
            # keep it if it interrupted us, or the caller went on speaking after our answer had ended
            if not (self._barged or self._after_answer >= AFTER_ANSWER):
                keep = False
                why = ("barge-in off" if not self.cfg.barge_in
                       else "over before it could interrupt" if self.seg_voiced >= self._min_frames() else "too short")
                log.debug("ignored while speaking: %d ms speech (needs %d ms, %s), loudest %.0f, threshold %.0f",
                          self.seg_voiced * 20, self._min_frames() * 20, why, self._peak, self._seg_thr)
        spec, self._spec = self._spec, None
        if keep and spec is not None and not spec.cancelled.is_set():
            spec.pcm = np.concatenate(self._buf)  # the same speech plus the rest of the pause
            spec.overlapped = self._overlaps_answer
            spec.detected_at = now
            spec.final.set()
        else:
            if spec is not None:
                spec.cancelled.set()
            if keep:
                u = Utterance(np.concatenate(self._buf), now - self._silent * FRAME / RATE, now,
                              self.seg_voiced * FRAME / RATE)
                u.overlapped = self._overlaps_answer
                self._finished(u)
        self._pre.clear()

    def _finished(self, u: Utterance):
        """A finished utterance: transcribe it now and queue it for the conversation."""
        with self._answer_lock:
            if self._thinking and not self.mailbox:
                # said while the model prepares an answer: answer everything together, unless a changing
                # tool already ran - then it is the next turn. The rest of a mailbox announcement is only waited
                # for (_after_announcement), the message does not depend on it
                u.while_thinking = True
            self.utterances.put(u)  # queued before the restart signal, so the restarted turn finds it
            if u.while_thinking and not self._side_effects:
                self.restart.set()
        self._transcribe_async(u)

    def _transcribe_async(self, u: Utterance):
        """Transcribes right away in the background, not only when the conversation asks for it."""
        if self.speech is None:
            return

        def work():
            try:
                text = self.speech.transcribe(u.pcm, self.language)
            except Exception as e:  # noqa: BLE001
                log.warning("STT failed: %s", e)
                text = ""
            u.text = text
            u.stt_done_at = time.monotonic()
            if self.mailbox and text and not u.tentative and not u.noted:
                u.noted = True  # the rest of the announcement: for the log and the summary, nobody answers it
                log.info("%s (mailbox): %s", self.caller_label, text)
                self.transcript.append(f"{self.caller_label} (mailbox): {text}")
            u.done.set()

        threading.Thread(target=work, name="stt", daemon=True).start()

    # ------------------------------------------------------------------ output
    def say(self, text: str):
        self.sentence_q.put((text, ANSWER))

    def _tts_worker(self):
        while True:
            item = self.sentence_q.get()
            try:
                if item is None:
                    return
                s, kind = item
                if self.interrupt.is_set() or self.restart.is_set() or not self.alive():
                    continue
                # language of the conversation for spelled phone numbers: "auto" follows the caller's words,
                # an answer may be nothing but a number
                pcm = self.speech.synthesize(s, ph.lang_of(self.language, self.last_text))
                with self._answer_lock:
                    if kind == ANSWER and not self._turn_audio:
                        self._turn_audio = True  # from now on no filler before the answer
                        if self._timer is not None:
                            self._timer.mark("tts")
                    self.audio_q.put((s, pcm, kind))
            except Exception as e:  # noqa: BLE001
                log.warning("TTS failed: %s", e)
            finally:
                self.sentence_q.task_done()

    def _play_worker(self):
        while True:
            item = self.audio_q.get()
            try:
                if item is None:
                    return
                s, pcm, kind = item
                if self.interrupt.is_set() or not self.alive():
                    continue
                self._play(pcm, kind, s)
            finally:
                self.audio_q.task_done()

    def _barge(self, now: float) -> bool:
        """Speech during the answer has lasted barge_in_min_ms (pauses inside speech included) and goes on."""
        return (bool(self.cfg.barge_in) and self._overlaps_answer and self.playing.is_set()
                and not self.interrupt.is_set()
                and self._gap <= GAP_FRAMES                  # the caller is still speaking, not a stale count
                and now - self.answer_started_at > GRACE_S   # only the start of the answer, not of every sentence
                and self.seg_voiced >= self._min_frames())

    def _caller_goes_on(self) -> bool:
        """The caller began speaking while the model was thinking and has not finished yet."""
        return self._in_speech and self._seg_thinking and self._thinking

    def _hold_for_caller(self):
        """Neither start the answer nor change anything while the caller is still adding to what they said:
        once they are done the turn restarts with everything (see _finished). At most HOLD_MAX_S, so constant
        noise cannot keep us silent; barge-in handles the rest."""
        deadline = time.monotonic() + HOLD_MAX_S
        while self._caller_goes_on() and time.monotonic() < deadline and self.alive():
            time.sleep(0.02)

    def _after_announcement(self):
        """Mailbox: nothing is said into the announcement. Waits until the other side has been silent for
        MAILBOX_PAUSE_S (then the beep is over as well), at most MAILBOX_MAX_S."""
        deadline = time.monotonic() + MAILBOX_MAX_S
        while self.alive() and not self.interrupt.is_set() and time.monotonic() < deadline:
            if not self._in_speech and time.monotonic() - self._heard_at >= MAILBOX_PAUSE_S:
                break
            time.sleep(0.02)
        self._announcement = False

    def _play(self, pcm: np.ndarray, kind: str = ANSWER, text: str = "") -> bool:
        """Plays one sentence of the answer or a cached phrase. False = dropped."""
        if self.mailbox and self._announcement:
            self._after_announcement()
        if kind == ANSWER and self._thinking:
            self._hold_for_caller()
        now = time.monotonic()
        own = False
        with self._answer_lock:
            if self.interrupt.is_set() or (kind == ANSWER and self.restart.is_set()):
                return False  # interrupted, or the caller went on speaking before the answer began
            if kind == ANSWER:
                if not self.playing.is_set():  # first sentence of the answer
                    self.answer_started_at = now
                    self.playing.set()
                self._thinking = False
                self._turn_last_sentence = now
                if self._timer is not None:
                    self._timer.mark("playback", now)
            else:
                if not self.playing.is_set():
                    # a phrase on its own: echo threshold and grace period only while it plays
                    self.answer_started_at = now
                    self.playing.set()
                    own = True
                if kind == FILLER and self._timer is not None and "filler" not in self._timer.marks:
                    self._timer.filler = text
                    self._timer.mark("filler", now)
        if text:
            name = self.cfg.assistant_name or "Claude"
            log.info("%s: %s%s", name, rights.loggable(text, self.sensitive), "" if kind == ANSWER else f" ({kind})")
            if self.sensitive:
                log.debug("%s: %s", name, text)
            self.transcript.append(f"{name}: {text}")
        self._send(pcm)
        if self.mailbox and kind == ANSWER and self.alive() and not self.interrupt.is_set():
            self.message_left = True  # the mailbox recorded at least this sentence
        if own:
            with self._answer_lock:
                if not self.interrupt.is_set():
                    self.playing.clear()  # waiting for the answer again: listen with the normal threshold
        self._last_output_at = time.monotonic()
        return True

    def _send(self, pcm: np.ndarray):
        data = encode_g711(pcm, self.codec)
        t0 = time.monotonic()
        sent = 0
        for i in range(0, len(data), FRAME):
            if not self.alive() or self.interrupt.is_set():
                return
            while sent / RATE - (time.monotonic() - t0) > 0.08:
                time.sleep(0.005)
            chunk = data[i:i + FRAME]
            self.call.write_audio(chunk)
            sent += len(chunk)
        # wait until the buffer has really been sent
        while sent / RATE - (time.monotonic() - t0) > 0 and self.alive() and not self.interrupt.is_set():
            time.sleep(0.01)

    def wait_spoken(self):
        """Waits until the answer is spoken (or dropped after an interruption); then the answer is over."""
        self.sentence_q.join()
        self.audio_q.join()
        with self._answer_lock:
            self.playing.clear()

    # ------------------------------------------------------------------ cached phrases
    def _phrase_texts(self) -> dict:
        return ph.TEXTS.get(ph.lang_of(self.language, self.last_text), {})

    def _queue_phrase(self, text: str, kind: str, before_answer: bool = True) -> bool:
        """Plays a cached phrase without waiting for TTS; before_answer: only while no answer audio is ready."""
        pcm = self.phrases.get(text) if self.phrases is not None and text else None
        if pcm is None:
            return False
        if kind == FILLER and (self.mailbox or (self._opening and self._suspect)):
            return False  # nothing into a mailbox announcement or onto its recording
        with self._answer_lock:
            if self.interrupt.is_set() or (before_answer and self._turn_audio):
                return False
            self._turn_phrase = True
            self._last_phrase = text
            self.audio_q.put((text, pcm, kind))
        return True

    def _play_greeting(self, text: str) -> bool:
        if self.phrases is None or not text:
            return False
        pcm = self.phrases.get(text, synthesize=True)  # normally cached at startup
        if pcm is None:
            return False
        self.audio_q.put((text, pcm, GREETING))
        return True

    def _watch(self, token: int, t_end: float, spec):
        """Filler when the answer is slow, "still on it" when nothing has been said for a while."""
        delay = float(self.cfg.filler_delay_ms or 0) / 1000
        still = float(self.cfg.still_working_s or 0)
        filler_due = delay > 0
        stills = 0
        while self._turn_token == token and self.alive():
            time.sleep(0.05)
            if spec is not None and not spec.final.is_set():
                continue  # nothing is said for a speculative answer
            now = time.monotonic()
            t = self._phrase_texts()
            if not t:
                return
            if filler_due and now >= t_end + delay:
                filler_due = False
                if self._thinking and not self._turn_phrase:
                    self._queue_phrase(ph.pick(t["fillers"], self._last_phrase), FILLER)
            idle = (self.sentence_q.unfinished_tasks == 0 and self.audio_q.unfinished_tasks == 0)
            if (still > 0 and stills < STILL_MAX and idle and now - max(self._last_output_at, t_end) >= still
                    and self._turn_token == token):
                stills += 1
                self._queue_phrase(ph.pick(t["still"], self._last_phrase), FILLER, before_answer=False)
                self._last_output_at = now

    # ------------------------------------------------------------------ hooks for Brain.turn
    def _await_confirm(self, spec) -> bool:
        """Speculative turn: waits until the pause is long enough (True) or the caller goes on speaking."""
        while not (spec.final.is_set() or spec.cancelled.is_set()) and self.alive():
            spec.final.wait(0.02)
        if spec.cancelled.is_set() or not spec.final.is_set():
            return False
        self._note_heard(self._turn_heard)
        return True

    def _abort(self) -> bool:
        spec = self._spec_turn
        return (self.interrupt.is_set() or not self.alive() or self.restart.is_set()
                or (spec is not None and spec.cancelled.is_set()))

    def _say_answer(self, text: str):
        spec = self._spec_turn
        if spec is not None and not self._await_confirm(spec):
            return  # the caller went on speaking: nothing of this answer is said
        if self._timer is not None:
            self._timer.mark("sentence")
        self._turn_said = True
        self.sentence_q.put((text, ANSWER))

    def _on_token(self):
        if self._timer is not None:
            self._timer.mark("token")

    def _before_tool(self, block) -> bool:
        """Changing tools (and hanging up) only for confirmed words; status phrase for the first tool."""
        spec = self._spec_turn
        changing = block.name in MUTATING or block.name == "hang_up"
        if changing and spec is not None and not self._await_confirm(spec):
            return False
        if changing:
            self._hold_for_caller()
        with self._answer_lock:
            if self._abort():
                return False
            if block.name in MUTATING:
                self._side_effects = True
            phrase_ok = not (self._turn_said or self._turn_phrase)
        if phrase_ok:
            self._tool_phrase(block.name, block.input)
        return True

    def _server_tool(self, name: str):
        """Claude starts a web search or fetch (runs at Anthropic, nothing to wait for): "Ich suche das kurz raus."
        before the first one, also after a thinking sound, since a search takes a few seconds."""
        with self._answer_lock:
            if self._abort() or self._turn_said or self._turn_tool_phrase:
                return
        self._tool_phrase(name, {})

    def _tool_phrase(self, name: str, data: dict):
        spec = self._spec_turn
        if self.cfg.fillers and (spec is None or spec.final.is_set()):
            key = ph.tool_key(name, data, self.cfg)
            text = self._phrase_texts().get("tools", {}).get(key, "")
            if self._queue_phrase(text, FILLER):
                self._turn_tool_phrase = True

    def _after_tool(self, name: str, seconds: float):
        if name in rights.ADMIN_ONLY_READS:
            self.sensitive = True
        if self._timer is not None:
            self._timer.tool(name, seconds)

    # ------------------------------------------------------------------ turns
    def _begin_turn(self):
        with self._answer_lock:
            self._thinking = True
            self._side_effects = False
            self._turn_audio = self._turn_said = self._turn_phrase = self._turn_tool_phrase = False
            self._turn_last_sentence = 0.0
            self.restart.clear()

    def _assistant_turn(self, messages, spec=None, timer=None) -> bool:
        self._spec_turn = spec
        self._timer = timer
        self.interrupt.clear()
        with self._answer_lock:
            self._turn_token += 1
            token = self._turn_token
        if self.phrases is not None and self.cfg.fillers and timer is not None:
            threading.Thread(target=self._watch, args=(token, timer.t0, spec), name="fillers", daemon=True).start()
        try:
            hang = self.brain.turn(messages, self._say_answer, self._abort,
                                   access=self.access, language=self.language, actions=self.actions,
                                   counters=self.counters, before_tool=self._before_tool,
                                   after_tool=self._after_tool, on_token=self._on_token, web=self.web,
                                   who=f"{self.caller_label} (phone)", on_server_tool=self._server_tool,
                                   call=self.call_info, meter=self.meter)
            if spec is not None:
                self._await_confirm(spec)
            self.wait_spoken()
        finally:
            with self._answer_lock:
                self._turn_token += 1  # ends the filler watch
                self._thinking = False
                if self._turn_last_sentence:
                    self._stale_before = self._turn_last_sentence
                self._turn_cut = self.interrupt.is_set()
            self._spec_turn = None
            self._timer = None
            self.interrupt.clear()
        if timer is not None and (spec is None or spec.final.is_set()) and not self.restart.is_set():
            log.debug(timer.line())
        return hang

    def _note_heard(self, heard):
        """Caller's words into the log and transcript, once each."""
        new = [u for u in heard if not u.noted and u.text]
        for u in new:
            u.noted = True
            log.info("%s: %s", self.caller_label, u.text)
            self.transcript.append(f"{self.caller_label}: {u.text}")
            self.last_text = u.text
            if self._opening:
                self._callee_text += " " + u.text
        if new:
            self.caller_turns += 1

    def _stale(self, u: Utterance) -> bool:
        if u.while_thinking or u.ended_at >= self._stale_before:
            return False
        before = self._stale_before - u.ended_at
        if self._opening and self._text_of(u) and MAILBOX_WORDS.search(u.text):
            # the rest of a mailbox announcement that went on while we spoke (#85): not an earlier question
            log.debug("Kept what %s said %.1f s before the last sentence of the answer: a mailbox announcement",
                      self.caller_label, before)
            return False

        def note():
            text = self._text_of(u, 30)
            log.info("Dropped what %s said %.1f s before the last sentence of the answer (belongs to an earlier "
                     "question): %s", self.caller_label, before, f"“{text}”" if text else "nothing intelligible")

        if u.done.is_set() or self.speech is None:
            note()
        else:  # the conversation does not wait for the transcription of what it drops
            threading.Thread(target=note, name="dropped", daemon=True).start()
        return True

    def _drain(self) -> list:
        """Everything the caller said that is waiting in the queue (the end marker stays)."""
        out = []
        while True:
            try:
                u = self.utterances.get_nowait()
            except queue.Empty:
                return out
            if u is None:
                self.utterances.put(None)
                return out
            if not (u.tentative and u.cancelled.is_set()) and not self._stale(u):
                out.append(u)

    def _transcribed(self, batch) -> list:
        """Waits for the transcriptions; keeps intelligible ones. A cancelled tentative utterance is left out."""
        out = []
        for u in batch:
            while not u.done.wait(0.02):
                if (u.tentative and u.cancelled.is_set()) or not self.alive():
                    break
            if u.tentative and u.cancelled.is_set():
                continue
            if u.done.is_set() and u.text:
                out.append(u)
            elif u.done.is_set() and not u.tentative:
                log.debug("nothing intelligible in an utterance of %.1f s", len(u.pcm) / RATE)
        return out

    def _wait_input(self, timeout: float, pending=None):
        """What the caller says next: all utterances since the answer (the last one may still be tentative),
        TIMEOUT, ENDED or LIMIT (max_call_minutes reached). Utterances that belong to an earlier question are
        dropped."""
        deadline = time.monotonic() + timeout
        batch = list(pending or [])
        self._waiting.set()
        try:
            while True:
                try:
                    u = self.utterances.get(timeout=0.05 if batch else 0.2)
                except queue.Empty:
                    if not self.alive():
                        return ENDED
                    if self._over_limit():
                        return LIMIT  # also while noise or speech goes on without a pause
                    if batch and not self.user_speaking.is_set():
                        return batch
                    if time.monotonic() > deadline and not self.user_speaking.is_set():
                        return batch or TIMEOUT
                    continue
                if u is None:
                    return ENDED
                if not (u.tentative and u.cancelled.is_set()) and not self._stale(u):
                    batch.append(u)
                    if u.tentative:
                        return batch  # speculative start
        finally:
            self._waiting.clear()

    @staticmethod
    def _add_user(messages, text: str):
        if messages and messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], str):
            messages[-1] = {"role": "user", "content": messages[-1]["content"] + "\n" + text}
        else:
            messages.append({"role": "user", "content": text})

    def _answer(self, messages, heard):
        """Answers what the caller said (heard: utterances with text; empty for the first turn and after a
        silence note). Speech while the model is still thinking restarts the turn with everything said.
        Returns True = hang up, False = go on, or a list of utterances to wait on with when a speculative
        answer was dropped because the caller went on speaking."""
        heard = list(heard)
        while True:
            self._begin_turn()
            heard += self._transcribed(self._drain())  # said meanwhile (e.g. during the transcription)
            if self._opening and self._spoke and any(not u.overlapped for u in heard):
                # an answer to what we said, not talking over it: a person (who may well say "Mailbox"). Talking
                # over us does not end the opening: it may be a part of an announcement before "nach dem Ton"
                self._opening = False
            if self._opening and MAILBOX_WORDS.search(" ".join([self._callee_text]
                                                               + [u.text for u in heard if not u.noted])):
                return self._mailbox(messages, heard)
            spec = next((u for u in heard if u.tentative and not u.final.is_set()), None)
            snapshot = [dict(m) for m in messages]
            if heard:
                self._add_user(messages, " ".join(u.text for u in heard))
            self._turn_heard = heard
            if spec is None:
                self._note_heard(heard)
            if self._limit_reached(heard):
                return True
            timer = self.timing.start(max(u.ended_at for u in heard)) if heard else None
            if timer is not None:
                timer.mark("detected", max(u.detected_at for u in heard))
                timer.mark("stt", max(u.stt_done_at for u in heard))
            hang = self._assistant_turn(messages, spec, timer)
            if spec is not None and not spec.final.is_set():
                messages[:] = snapshot
                if timer is not None:
                    self.timing.turns.remove(timer)
                log.debug("speculative answer dropped, %s goes on speaking", self.caller_label)
                return [u for u in heard if not u.tentative]
            if self.restart.is_set():
                messages[:] = snapshot
                if timer is not None:
                    self.timing.turns.remove(timer)
                more = self._transcribed(self._drain())
                heard += more
                if self._over_limit():  # noise that never pauses must not restart the turn past the limit
                    self._note_heard(heard)
                    self._end_at_limit()
                    return True
                log.info("%s spoke while the answer was being prepared: answering everything together",
                         self.caller_label)
                continue
            if heard and self.meter is not None:
                self.meter.message()  # counted once the answer stands (not a dropped or restarted one)
            if hang is True and self._turn_cut and self.alive():
                # the goodbye was interrupted (barge-in): the callee has something more to say (#87)
                log.info("%s interrupts the goodbye: not hanging up", self.caller_label)
                self._not_hung_up(messages)
                hang = False
            if self._turn_said and not self._spoke:
                # a mailbox does not wait for us nor answer: the opening lasts until the other side answers this
                self._spoke, self._turns_spoke = True, self.caller_turns
                self._said_and_left = bool(hang)
            return hang

    def _limit_reached(self, heard) -> bool:
        """Before a turn: if the caller is over a daily limit (#106), a fixed sentence instead of a request to
        Claude, then the call ends. True = hang up."""
        reason = self.meter.over() if self.meter is not None else ""
        if not reason:
            return False
        self._note_heard(heard)  # a speculative start too: the call ends either way
        log.warning("%s: daily limit reached (today %s): fixed answer without Claude, hanging up", self.caller_label,
                    self.meter.describe())
        lang = ph.lang_of(self.language, self.last_text) or ph.detect(self.last_text) or "de"
        text = limits.sentence(reason, lang, phone=True)
        self.transcript.append(f"[Daily limit of {self.caller_label} reached: the phone system said “{text}” "
                               "and hung up]")
        with self._answer_lock:  # like _end_at_limit: more speech must not drop the sentence (restart)
            self._thinking = False
            self.restart.clear()
        self.interrupt.clear()
        self.say(text)
        self.wait_spoken()
        return True

    @staticmethod
    def _not_hung_up(messages):
        """The model hung up, but the callee interrupted the goodbye: the call goes on. The result of hang_up says
        so; a hang-up written as text gets the note as the next user message."""
        note = ("Not hung up: the callee interrupted you while you were speaking, so they may not have heard the "
                "rest of your answer. The call is still on: answer what they say, and say goodbye and hang up again "
                "when everything is settled.")
        last = messages[-1] if messages else {}
        if last.get("role") == "user" and isinstance(last.get("content"), list):
            for r in last["content"]:
                if isinstance(r, dict) and r.get("type") == "tool_result" and r.get("content") == HUNG_UP:
                    r["content"] = note
                    return
        CallSession._add_user(messages, f"[System: {note}]")

    def _mailbox_note(self, greeted: str) -> str:
        """System note for the one turn on a mailbox: what the message is and what it must not contain."""
        owner = self.owner_first
        return ("[System: The phone system recognized a mailbox announcement: nobody is listening, you are speaking "
                "onto a recording, and nothing said so far is on it. "
                + (f"Right after the beep the phone system says “{greeted}”: do not greet or introduce yourself "
                   "again, continue from there. " if greeted else
                   "Start with who you are" + ("" if "admin" in self.access else " and for whom you are calling")
                   + ". ")
                + "Leave your message now, two or three short sentences: "
                + ("what you called to say. " if "admin" in self.access else
                   f"why you are calling and, if it needs an answer, the request to call {owner} back. ")
                + "Say only what the reason of this call covers: no wishes, dates or details of your own and nothing "
                  "from earlier calls. Ask nothing that needs an answer right now, and leave out the sentence about "
                  "the written summary and the recording. You have no tools here except hang_up; the phone system "
                  "hangs up after your message.]")

    def _mailbox(self, messages, heard) -> bool:
        """A mailbox answered an outbound call. Without leave_message: hang up at once. Otherwise Claude prepares
        the message while the announcement still runs; it is played after the beep (_after_announcement),
        starting with the cached greeting, without thinking sounds and without tools, and then we hang up.
        Returns True = hang up; False = someone spoke into the message, so it is a person after all and the
        call goes on as a conversation."""
        with self._answer_lock:
            self.mailbox = True  # from here on the rest of the announcement restarts nothing (_finished)
            self.interrupt.set()  # a greeting started after a short first utterance: not into the announcement
        self._opening = False
        self.wait_spoken()
        self.interrupt.clear()
        settled = []
        for u in heard:  # a tentative utterance that goes on comes again as a whole, with the announcement
            while u.tentative and not (u.final.is_set() or u.cancelled.is_set()) and self.alive():
                u.final.wait(0.02)
            if not u.tentative or (u.final.is_set() and not u.cancelled.is_set()):
                settled.append(u)
        self._note_heard(settled)
        if not self.leave_message:
            log.info("Mailbox announcement recognized: no message wanted, hanging up")
            return True
        log.info("Mailbox announcement recognized: the message follows after it")
        self.call_info["mailbox"] = True  # Brain.turn: no tools but hang_up
        self._announcement = True
        self._begin_turn()
        greeted = self._greet if self._play_greeting(self._greet) else ""
        if settled:
            self._add_user(messages, " ".join(u.text for u in settled))
        self._add_user(messages, self._mailbox_note(greeted))
        self._turn_heard = settled
        self._assistant_turn(messages)
        if not (self._turn_cut and self.alive()):
            return True
        log.info("%s speaks into the message: not a mailbox, going on as a conversation", self.caller_label)
        with self._answer_lock:
            self.mailbox = self.message_left = False
        del self.call_info["mailbox"]
        messages.append({"role": "user", "content": "[System: Someone is speaking after all: this is a person, not a "
                                                    "mailbox. Go on as a normal conversation.]"})
        return False

    def _converse(self, messages):
        silence = 0
        pending = []
        while self.alive():
            if self._over_limit():
                self._end_at_limit()
                return
            got = self._wait_input(float(self.cfg.silence_timeout), pending)
            pending = []
            if got is ENDED:
                return
            if got is LIMIT:
                self._end_at_limit()
                return
            if got is TIMEOUT:
                silence += 1
                if silence >= 2:
                    self.say(PHRASES.get(self.language, PHRASES["de"])["silence"])
                    self.wait_spoken()
                    return
                messages.append({"role": "user", "content": "[System: The caller has not said anything for a while.]"})
                self._wrap_up(messages)
                if self._answer(messages, []) is True:
                    return
                continue
            heard = self._transcribed(got)
            if any(u.tentative and u.cancelled.is_set() for u in got):
                pending = [u for u in heard if not u.tentative]  # the rest of the utterance follows
                continue
            if not heard:
                continue  # noise
            silence = 0
            self._wrap_up(messages)
            result = self._answer(messages, heard)
            if isinstance(result, list):
                pending = result
            elif result:
                return

    # ------------------------------------------------------------------ listening
    def listen(self, timeout: float):
        """Next finished utterance, TIMEOUT or ENDED (used before the conversation starts)."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                u = self.utterances.get(timeout=0.2)
            except queue.Empty:
                if not self.alive():
                    return ENDED
                if time.monotonic() > deadline and not self.user_speaking.is_set():
                    return TIMEOUT
                continue
            if u is None:
                return ENDED
            if u.tentative:
                continue
            return u

    def _text_of(self, u: Utterance, timeout: float = 30) -> str:
        if self.speech is not None and not u.done.wait(timeout):
            return ""
        return u.text or ""

    def _goes_on(self, after: float) -> bool:
        """Outbound opening: the other side speaks again within MAILBOX_GAP_S of `after` (end of its last speech).
        A person waits for an answer after "Guten Tag.", a recording does not."""
        deadline = after + MAILBOX_GAP_S
        while self.alive():
            if self.user_speaking.is_set() or not self.utterances.empty():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)
        return False

    def _announcement_parts(self, first: Utterance) -> list:
        """The other side went on speaking right after a short first utterance: the parts of what is most likely
        one announcement, until it pauses longer than MAILBOX_GAP_S, gives a mailbox away or MAILBOX_MAX_S pass."""
        parts = [first]
        deadline = time.monotonic() + MAILBOX_MAX_S
        # already given away: Claude prepares the message while the rest of the announcement runs
        while not MAILBOX_WORDS.search(" ".join(self._text_of(p) for p in parts)) and time.monotonic() < deadline:
            # listen() waits on as long as speech goes on; a noise that was no utterance ends it after the gap
            u = self.listen(min(MAILBOX_GAP_S, max(0.1, deadline - time.monotonic())))
            if not isinstance(u, Utterance):
                break
            parts.append(u)
            if not self._goes_on(u.ended_at):
                break
        return parts

    # ------------------------------------------------------------------ call flow
    def _rights(self, name: str) -> str:
        """System note on what the caller may do (the tools themselves are limited in Brain.tools_for)."""
        return rights.note(self.access, name, self.owner_first, bool(self.cfg.calendar_write),
                           bool(getattr(self.brain, "shopping", None)), self.call_info.get("grants"))

    def _greeting(self, outbound: bool, name: str) -> str:
        """Text of the cached greeting for this call, "" = the model greets (no cache, other language)."""
        if self.phrases is None:
            return ""
        known = name if (outbound or self.access != {"guest"}) else ""
        return ph.greeting(ph.lang_of(self.language), self.cfg.assistant_name or "Claude", self.owner, known,
                           outbound=outbound, on_behalf="admin" not in self.access)

    def run(self, outbound: bool, message: str = "", caller: str = "", access=frozenset({"guest"}),
            language: str = "", caller_name: str = "", instructions: str = "", previous: str = "", web=False,
            grants=None, leave_message: bool = True):
        """previous: system note with summaries of earlier calls with this number (memory.note), may be empty.
        web: the caller's web setting (None = by access, see web.allowed; False = never).
        grants: what the task of a planned call allows the callee on top (tasks.build); leave_message: whether
        an outbound call leaves a message on a mailbox."""
        self.access = frozenset(access)  # decides the tools Claude gets (Brain.tools_for)
        self.web = web
        self.leave_message = leave_message
        self.outbound = self._opening = outbound
        self.call_info = {"number": caller, "name": caller_name, "grants": grants or {}}
        full = caller_name
        self.caller_label = full or caller or "unknown"            # for the log: "Jan Mobile"
        name = ph.first_name(full)                                  # to address the person: "Jan"
        owner = self.owner_first
        rights = self._rights(name)
        if instructions:
            rights += f"Instructions from {owner} for this caller: {instructions} "
        rights += previous
        if language:
            self.language = language
        self.started_at = time.monotonic()
        threads = [threading.Thread(target=f, daemon=True)
                   for f in (self._reader, self._tts_worker, self._play_worker)]
        for t in threads:
            t.start()
        try:
            heard = ""
            greet = self._greet = self._greeting(outbound, name)
            greeted = ""
            if outbound or not greet:
                # Listen briefly: does a person answer ("Hello?") or a mailbox?
                first = self.listen(2.5)
                if first is ENDED:
                    return
                at = len(self.transcript)
                person = first is TIMEOUT or first.voiced_s <= MAILBOX_S  # long speech may be a mailbox
                parts = [first] if isinstance(first, Utterance) else []
                if outbound and person and parts and self._goes_on(first.ended_at):
                    parts = self._announcement_parts(first)
                    # "Guten Tag." and on without waiting for an answer: a recording (#85). Only a noise that was
                    # no utterance, and nothing that gives a mailbox away: a person after all
                    person = len(parts) == 1 and not MAILBOX_WORDS.search(self._text_of(first))
                    if not person:
                        log.info("The other side goes on right after a short first utterance (%.1f s): no cached "
                                 "greeting, maybe a mailbox", first.voiced_s)
                elif greet and not person:
                    log.info("Long first utterance (%.1f s): no cached greeting, maybe a mailbox", first.voiced_s)
                self._suspect = outbound and not person
                if greet and person and self._play_greeting(greet):
                    greeted = greet  # right away, while the first words are transcribed and Claude prepares
                if parts:
                    heard = " ".join(t for t in (self._text_of(u) for u in parts) if t)
                if heard:
                    log.info("%s: %s", self.caller_label, heard)
                    self.transcript.insert(at, f"{self.caller_label}: {heard}")
                    self.last_text = self._callee_text = heard
                    self.caller_turns += 1
            elif self._play_greeting(greet):
                greeted = greet
            said = (f"You have already said “{greeted}” (played by the phone system); do not greet or introduce "
                    "yourself again. " if greeted else "")

            if outbound:
                who = (f"{name} (number {caller})" if name
                       else f"the number {caller or 'unknown'} (name unknown; {owner} asked you to make this call — "
                            "politely ask who you are talking to)")
                intro = (f"[System: You are calling {who}. Reason: {message or 'no specific reason given'}. "
                         + rights
                         + (f"When the call was answered you heard: “{heard}”. " if heard
                            else "Nothing was heard when the call was answered. ")
                         + said
                         + ("If that sounds like a mailbox: do not wait for the beep and use no tools, "
                            "IMMEDIATELY leave a short message of two or three sentences with only what the "
                            "reason above covers, and hang up afterwards. " if leave_message else
                            "If that sounds like a mailbox: leave no message, hang up right away without saying "
                            "anything. ")
                         + ("Otherwise get straight to the point.]" if greeted
                            else "Otherwise greet briefly and get straight to the point.]"))
            elif self.access != {"guest"} and name:
                intro = (f"[System: {name} is calling you (from {caller or 'unknown'}). "
                         + (f"Already said when answering: “{heard}”. " if heard else "")
                         + said
                         + rights
                         + (f"Briefly ask what you can do for {name}.]" if greeted
                            else f"Answer briefly and address {name} by name.]"))
            else:
                assistant = self.cfg.assistant_name or "the call assistant"
                known = f"The caller is probably {name}. " if name else ""
                intro = (f"[System: Someone is calling {owner}, number {caller}. This is NOT {owner}. " + known
                         + (f"When answering you heard: “{heard}”. " if heard else "")
                         + f"You are {owner}'s phone assistant. "
                         + (said if greeted else
                            "Introduce yourself (in the conversation language) as: "
                            f"This is {assistant}, {self.owner or owner}'s assistant. ")
                         + "First ask for the caller's name, then for the reason of the call "
                         + f"and whether {owner} should call back. " + rights
                         + "At the end briefly repeat what you noted, say goodbye and hang up. "
                         + f"The conversation is passed on to {owner} as a note.]")
            messages = [{"role": "user", "content": intro}]
            if self._answer(messages, []) is True or not self.alive():
                return
            self._converse(messages)
        except Exception:  # noqa: BLE001
            log.exception("Error during call")
            try:
                if not self.mailbox:  # not onto a recording: it is no message, the task tries again
                    self.say(PHRASES.get(self.language, PHRASES["de"])["error"])
                    self.wait_spoken()
            except Exception:  # noqa: BLE001
                pass
        finally:
            summary = self.timing.summary()
            if summary:
                log.info(summary)
            self.hangup()

    def hangup(self):
        if self.call.state == CallState.ANSWERED:
            time.sleep(0.3)
            try:
                self.call.hangup()
            except Exception:  # noqa: BLE001
                pass
        self.active = False
        self.sentence_q.put(None)
        self.audio_q.put(None)
