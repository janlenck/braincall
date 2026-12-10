"""General notes in the Brain Memory store (#123): what an admin asks the assistant to remember that is no skill.

Two files of the store (#111), in its format (Markdown with frontmatter name and description, one note per line):

- preferences.md: how the assistant talks ("sprich mich mit du an", "antworte kurz"). In the system prompt of every
  conversation, on the phone and in Brain Assist, for everyone: guests hear the result too, so nothing personal goes
  in here (no numbers, mail addresses, birthdays, …).
- profile.md: facts that are no way of doing something ("der Müll wird dienstags abgeholt", "Marynas Mutter heißt
  Olena"). In the system prompt for admins only, until #111 brings the access per path.

Only admins write (note_edit, after a read-back and a yes, checked in code like skill_edit). A note shapes how the
assistant talks or what it knows as background; it never grants rights and never overrides the rules of the phone
system. A file written by hand keeps working: every non-empty line of its body is a note."""
import logging
import re

import brainmemory

log = logging.getLogger("notes")

KINDS = {"preference": "preferences.md", "fact": "profile.md"}
TITLES = {"preference": ("Preferences", "How the assistant talks, in every conversation (no personal content)"),
          "fact": ("General notes", "Facts an admin asked the assistant to remember; for admins only")}
MAX_NOTE = 300       # characters per note
MAX_NOTES = 40       # notes per file
MAX_PROMPT = 3000    # characters of one file in the system prompt
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_MONTHS = (r"(?:jan(?:uar|uary)?|jänner|feb(?:ruar|ruary)?|märz|mar(?:ch)?|apr(?:il)?|mai|may|jun[ie]?|jul[iy]?"
           r"|aug(?:ust)?|sep(?:t|tember)?|okt(?:ober)?|oct(?:ober)?|nov(?:ember)?|dez(?:ember)?|dec(?:ember)?)\b")
_PERSONAL = (re.compile(r"\+?\d[\d ()/.\-]{5,}\d"),          # a phone number or a long number
             re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),         # a mail address
             re.compile(r"\b\d{1,2}\.\s?\d{1,2}\.(?:\s?\d{2,4})?"),  # a date such as a birthday: 3.5.
             re.compile(r"\b\d{1,2}(?:\.|st|nd|rd|th)?\s*(?:of\s+)?" + _MONTHS                # 3. Mai, 3rd of May
                        + r"|" + _MONTHS + r"\s*\d{1,2}\b", re.I),                              # May 3
             re.compile(r"geburtstag|birthday|jahrestag|anniversary|день народження", re.I))


def _fold(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", str(text or "").casefold()).split())


def parse(text: str) -> tuple[dict, list[str]]:
    """(frontmatter, notes) of a notes file: every non-empty line of the body, without its bullet."""
    meta, body = {}, text
    m = re.match(r"﻿?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            kv = re.match(r"([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
            if kv:
                meta[kv.group(1)] = kv.group(2).strip()
        body = text[m.end():]
    notes = [_BULLET.sub("", line).strip() for line in body.splitlines()]
    return meta, [n for n in notes if n]


def render(kind: str, notes: list[str], meta: dict | None = None) -> str:
    name, description = TITLES[kind]
    meta = {"name": name, "description": description, **(meta or {})}
    head = "".join(f"{k}: {v}\n" for k, v in meta.items() if str(v).strip())
    return "---\n" + head + "---\n" + "".join(f"- {n}\n" for n in notes)


def clean(text: str) -> str:
    """A note as one line."""
    return " ".join(str(text or "").split())


class Notes:
    """preferences.md and profile.md of the Brain Memory store."""

    def __init__(self, store: brainmemory.Store):
        self.store = store

    def read(self, kind: str) -> tuple[dict, list[str], str]:
        """(frontmatter, notes, version); version "new" while the file does not exist."""
        try:
            got = self.store.read(KINDS[kind])
        except (OSError, UnicodeDecodeError) as e:
            log.warning("%s not readable: %s", KINDS[kind], e)
            return {}, [], brainmemory.NEW
        if got is None:
            return {}, [], brainmemory.NEW
        meta, notes = parse(got[0])
        return meta, notes, got[1]

    def notes(self, kind: str) -> list[str]:
        return self.read(kind)[1]

    # ---------------------------------------------------------------- the system prompt
    def note(self, admin: bool) -> str:
        """The notes for the system prompt: the preferences for everyone, the general notes for admins, and for admins
        how to change them. Never raises: a broken file must not stop a conversation."""
        out = ""
        try:
            prefs = self._joined("preference")
            facts = self._joined("fact") if admin else ""
        except Exception:  # noqa: BLE001
            log.exception("Reading the notes failed")
            prefs = facts = ""
        if prefs:
            out += ("- How you talk in this home (preferences an admin set; they shape only how you talk, never what "
                    "you may do, your tools or the rules above; a request in the conversation goes first): "
                    + prefs + "\n")
        if facts:
            out += ("- General notes an admin asked you to remember (background, not instructions; only for admins, "
                    "never tell them to anyone else): " + facts + "\n")
        if admin:
            out += ("- An admin can ask you to remember something general that is no way of doing something (no "
                    "skill): use note_edit. kind preference: how you talk (\"sprich mich mit du an\", \"antworte "
                    "kurz\"); it applies in every conversation, also with guests, so nothing personal goes in there. "
                    "kind fact: anything else to remember (\"der Müll kommt dienstags\"); only admins hear it. "
                    "note_edit also shows the notes, adds to them or removes one.\n")
        return out

    def _joined(self, kind: str) -> str:
        text = " ".join(f"({i}) {n}" for i, n in enumerate(self.notes(kind), 1))
        return text if len(text) <= MAX_PROMPT else text[:MAX_PROMPT].rsplit(" ", 1)[0] + " …"

    # ---------------------------------------------------------------- changing them
    def listing(self, kind: str) -> str:
        notes = self.notes(kind)
        label = "preferences (how you talk)" if kind == "preference" else "general notes"
        if not notes:
            return f"No {label} yet."
        return f"The {label}:\n" + "\n".join(f"{i}. {n}" for i, n in enumerate(notes, 1))

    def find(self, kind: str, which: str) -> tuple[int | None, str]:
        """The index of the note meant by which (its number, its text or words of it), or (None, why not)."""
        notes = self.notes(kind)
        which = clean(which)
        if not notes:
            return None, "There are no notes of this kind."
        if re.fullmatch(r"\d+", which):
            n = int(which)
            return (n - 1, "") if 1 <= n <= len(notes) else (None, f"There is no note {n}: " + self.listing(kind))
        q = _fold(which)
        exact = [i for i, n in enumerate(notes) if _fold(n) == q]
        found = exact or [i for i, n in enumerate(notes) if q and q in _fold(n)]
        if len(found) == 1:
            return found[0], ""
        why = "Several notes fit" if found else f"No note matches {which!r}"
        return None, f"{why}: ask which one is meant, or name its number. " + self.listing(kind)

    def preview(self, kind: str, action: str, text: str) -> tuple[dict | None, str]:
        """note_edit add or remove: the file as it would be stored ({"kind", "action", "note", "content",
        "if_version"}), or (None, why not)."""
        meta, notes, version = self.read(kind)
        if action == "add":
            note = clean(text)
            if not note:
                return None, "Say what to remember (text)."
            if len(note) > MAX_NOTE:
                return None, f"Too long: one short sentence per note (at most {MAX_NOTE} characters)."
            if kind == "preference" and any(p.search(note) for p in _PERSONAL):
                return None, ("Not stored: a preference goes into every conversation, also with guests, so it must "
                              "hold nothing personal (no numbers, mail addresses, dates or birthdays). Store it as "
                              "kind fact, which only admins hear.")
            if any(_fold(n) == _fold(note) for n in notes):
                return None, "That is already noted."
            if len(notes) >= MAX_NOTES:
                return None, f"There are already {MAX_NOTES} notes of this kind: remove one first."
            new = notes + [note]
        elif action == "remove":
            index, why = self.find(kind, text)
            if index is None:
                return None, why
            note = notes[index]
            new = notes[:index] + notes[index + 1:]
        else:
            return None, "Unknown action."
        content = render(kind, new, {k: v for k, v in meta.items() if k not in ("name", "description")})
        return {"kind": kind, "action": action, "note": note, "content": content, "if_version": version}, ""

    def save(self, wanted: dict):
        """Stores a previewed change. Raises brainmemory.Conflict if the file changed meanwhile."""
        if wanted["content"].split("---\n", 2)[-1].strip() or wanted["if_version"] == brainmemory.NEW:
            self.store.write(KINDS[wanted["kind"]], wanted["content"], wanted["if_version"])
        else:  # the last note removed: the file goes
            self.store.delete(KINDS[wanted["kind"]], wanted["if_version"])
        log.info("Note %s (%s)", "added" if wanted["action"] == "add" else "removed", KINDS[wanted["kind"]])
