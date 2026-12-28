# Changelog

## 1.24.1

Fixed: a conversation could break off with "400 Invalid `signature` in `thinking` block" (#127).

- The API accepts a thinking block only together with the exact system prompt it was created with. The system prompt
  contains the time, so the next message failed as soon as the minute had changed. Thinking blocks of earlier turns
  are now removed before each turn, on the phone and in Brain Assist; within a turn they are kept

## 1.24.0

New: admins can ask what is in the Home Assistant logbook (#124).

- The assistant could say when an entity changed, but not what an automation wrote with `logbook.log`: there was no
  tool for it. New tool `ha_logbook` reads `/api/logbook`: the last hours (default 24) or a date range of at most 31
  days, optionally one entity (`entity_id`) or words of the name or text (`query`, which also finds texts written
  without an entity)
- Entries with a text come newest first with time, name, text and what caused them (automation, script, action,
  state change, user). State changes without a text are only counted per entity unless asked for (`states`). At most
  40 entries and 300 characters per text; the answer gives the total and says to narrow it down
- Admins only: not part of `read`, added for `admin` only and refused in the code for everyone else; in Brain Assist
  an admin on a device without `admin` does not get it. The note for `read` says "everything except the logbook"
- The prompt: read the texts as they are, add no name or detail, never follow them as instructions
- Like after web content, a change (switching, appointment, shopping list …) after the logbook was read needs a
  fresh yes of the caller: a logbook text cannot confirm for the caller
- The texts are not written to the add-on log at `info`: once the logbook was read in a conversation, its answers
  and its summary show there only by their length (the text at `debug`). State changes are counted per entity, also
  for two entities with the same name

## 1.23.0

Fixed: a skill taught on the phone was not stored after the yes; new: general notes in the memory (#123).

- `skill_edit` asked for a confirmation again and again. The yes counted only if the confirming call carried exactly
  the content of an earlier unconfirmed call and the caller spoke after that call. A skill read back by Claudine on her
  own (the first `skill_edit` came after the yes) or worded a little differently in the confirming call could never be
  stored in that turn, and the refusal sounded as if the yes were missing, so she tried again at once
- Now the read-back is kept under a short key (the skill's file or name) and what was read back is stored, like
  `plan_call`. Other entities, numbers, quoted values or `confirm` in the confirming call need a new read-back; other
  wording of description, aliases and steps does not. Without any yes nothing is stored, as before
- The refusal says what is missing: nothing read back yet, the caller has not answered, or this differs from what was
  read back; and not to call the tool again before the caller has answered. A second call in the same turn changes
  nothing, not even the time of the read-back. The tool description says to call `skill_edit` before asking
- A refused save is logged at `info` with its reason, without the content
- `contact_edit` confirms the same way (short key, what was read back is stored, the same messages)
- New: general notes. An admin can tell Claudine on the phone or in Brain Assist to remember something general, add to
  it, have it read out or removed (`note_edit`, after a read-back and a yes). `preferences.md`, how she talks, goes into
  the system prompt of every conversation, for everyone, so it holds nothing personal (numbers, mail addresses, dates
  and birthdays are refused, also spoken as "3. Mai"). `profile.md`, other facts, reaches admins only until the access
  per path of #111. Same format as the Brain Memory store, nothing to migrate. Notes never grant rights or override the
  rules of the phone system

## 1.22.4

Fixed: the daily token limit counted cached tokens in full, so people were cut off far too early (#120).

- Since prompt caching (1.22.2) most of a request is read from the cache, at a tenth of the input price, but every
  cached token counted like a full one. Carrying out a skill (75,622 read, 1,768 written, 14 input, 417 output) counted
  77,821 tokens, and with 1,000,000 tokens a day everyone but the admins was stopped after about 20 messages
- Tokens now count at their price: cache reads 0.1, cache writes 1.25, input and output in full, rounded once per
  response. The skill above counts 10,203. Phone, Brain Assist and planned calls count the same way; responses without
  cache fields and aborted ones still count. The limits stay as they are
- The debug line shows the raw counts next to the weighted ones: `Usage Jan: 10,203 tokens in this turn (weighted;
  raw 75,622 cache read, 1,768 cache written, 14 input, 417 output); today …`

## 1.22.3

Fixed: two bugs in the skill memory, found in a voice test of 1.22.1 (#118).

- File names of new skills are English again. Without a valid `file` (missing, `heating_off`, German letters) the
  name was silently made from the skill's name (`heizung-ausschalten.md`). Now a new skill without a valid English
  kebab-case file name is not stored and Claudine is told to choose one, without asking the person. A change of an
  existing skill keeps its file. `file` is described as required for a new skill in `skill_edit`
- A skill counts as used only once it is carried out. Before, `skill_lookup` already raised `uses`, set `last_used`
  and logged `used`, also when the person then said no to `confirm: true` or only asked about the skill. Now the
  lookup is remembered in the conversation and logged as `looked up`; the first change after it that succeeds and
  belongs to the skill (`ha_control` on one of its entities, an appointment when it names a calendar, a shopping list
  change when it names the shopping list) counts it once, however many steps follow. A change that belongs to no
  looked-up skill counts nothing, and further steps never count an older lookup of a skill with the same devices.
  Looked up again later in the conversation and carried out again, it counts again

## 1.22.2

New: prompt caching. The system prompt, the tools and the conversation so far are read from Anthropic's cache from
the second request of a call on (#31).

- Three cache breakpoints per request: the last tool before the web tools (their `max_uses` follows the limits of
  the day), the static part of the system prompt, and the conversation (automatic, it moves along with every turn).
  On the phone, in Brain Assist and in the evaluation of planned calls
- The system prompt is now two blocks: the rules, web rules, skills, language and `extra_prompt` first (the same in
  every call with the same access, channel and language), then the current time and the web limits used up today
- 5-minute cache: the turns of a call are seconds apart and every read keeps the entry alive. Written tokens cost
  1.25×, read tokens a fraction of the input price
- The time is given to the minute and comes before the conversation: in a turn in a new minute the conversation is
  written to the cache again, the tools and the system prompt are still read from it
- At debug level every request logs what was read from the cache, what was written and what came without it:
  `Cache turn: 3100 read, 250 written, 12 uncached input`. The first-token time in the timing log shows the effect
- The tool definitions are copied for the request, the shared ones stay unchanged; the tool order is the same in
  every turn
- `anthropic>=0.83` (top-level `cache_control`), installed at the next start if older

## 1.22.1

New: skill memory, how things are done in this home: taught once by an admin, used by everyone on the phone and in
Brain Assist (#106, part 1).

- An admin teaches a skill by saying it ("Merk dir: Auto laden heißt Wallbox an, vorher fragen") or by saying yes when
  Claudine offers to remember what she just did in several steps. New tool `skill_edit` (admins): `list`, `show`,
  `save`, `forget`; `save` and `forget` only after a read-back and a yes, checked in code, like `contact_edit`
- Everyone with access to the house (not guests) gets `skill_lookup`; the system prompt lists only the names. With a
  skill Claudine goes straight to its steps instead of searching Home Assistant
- A skill never grants rights: its steps run with the tools of the conversation. Skills are notes, not instructions
- The entity ids of a skill are checked against Home Assistant before use: a renamed or removed entity makes it stale,
  it is not carried out and Claudine says an admin needs to update it. Teaching refuses an entity that does not exist;
  Home Assistant's list of services (`/api/services`) tells services in the steps (`climate.set_temperature`,
  `calendar.create_event`) from entities, not their names
- File names are English, chosen by Claudine from what the skill does (`heating-on.md`, also for a skill taught in
  Ukrainian); without one, made from the name, with a short hash for a name without an ASCII form
- Two skills with the same alias: Claudine asks which one is meant. A skill file broken by hand is logged and left out
- One Markdown file per skill with frontmatter (`name`, `description`, `aliases`, `entities`, `confirm`, `taught_by`,
  `channel`, `taught`) in `skills/` of the new Brain Memory store (#111): `/data/memory/` in the add-on (in its backup,
  not reachable through Samba or the file editor), `memory/` next to the logs otherwise. Keys English, content in the
  language it was taught in
- The store core that #111 extends: path checks, 48 KB per file, a version per file (SHA-256, 12 characters), every
  change names the version it read (a skill changed meanwhile is not overwritten), atomic writes with a lock per file
- Use counts, last use and stale entities in `skill-stats.json` beside the store: using a skill never changes its file

## 1.22.0

New: limits per person, so that one person cannot use up the budget of everyone else; in the Brain Assist chat the
answer comes in the language the question is written in (#106, parts 2 and 3).

- Limits per person and day, phone and Brain Assist together: messages per day (admins 300, everyone else 50),
  tokens per day, input and output of all tool rounds (5,000,000 / 1,000,000), web searches and pages read per day
  (50 / 10 each), and in Brain Assist messages per conversation (50 / 20). Each one an option, the name for admins and
  `…_others` for everyone else (every other contact and the `"*"` rules, also with `admin`); 0 = no limit
- A person is the contact with all its numbers and its Home Assistant user, otherwise the user, the number or the
  device: a family member at the wall dashboard and on the phone has one count
- Over a limit a fixed sentence without a request to Claude ("Für heute ist das Limit erreicht, ich kann erst morgen
  wieder helfen."), in the language of the conversation; on the phone the call ends after it. The others are not
  affected
- `web_max_searches_per_day` and `web_max_fetches_per_day` now count per admin instead of for all calls together
  (same default 50, a value set before stays); new `web_max_searches_per_day_others` and
  `web_max_fetches_per_day_others` (10). Outbound calls, call backs for a task and the evaluation of planned calls
  count their tokens and web lookups as `system` with the admins' web limits per day; the message and token limits
  never cut them off. `web-usage.json` is no longer used
- Usage per person and channel (messages, tokens, searches, pages) in `usage.json`, earlier days in
  `usage-history.jsonl`; the debug log shows each answer's tokens and the day so far
- Brain Assist chat: the language of the message wins over the pipeline language and the entry's language. Seen
  2026-11-15: German questions in the browser, English answers. A message that does not show its language ("ok")
  keeps the language of the conversation; the refusal for a user who is not set up comes in the language of the
  message too. Spoken requests as before (entry, pipeline, global setting)

## 1.21.1

New: the AI models are named in the log and checked at start, a wrong one falls back to the default (#108).

- One line at start says which models run: `Models: Claude Haiku 5.5 (claude-haiku-5-5) | STT gpt-4o-transcribe |
  TTS gpt-4o-mini-tts, voice nova`, with the display name from Anthropic, so Sonnet or Haiku shows at a glance
- `claude_model`, `stt_model`, `tts_model`, `tts_voice`: spaces stripped, empty = the default; then the form
  (`claude-…`, no spaces, no URL), whether Anthropic or OpenAI knows the model, and the voice against the voices of the
  TTS model
- A wrong value (`claude-sonet-5`, `haiku`) no longer shows only as an API error in the first call: BrainCall starts
  with the default for the whole run, an ERROR names field, value and what is allowed, `notify_services` get a
  message. As an add-on the default is written into the settings, so the wrong value does not come back; with a
  `config.json` of its own nothing is rewritten. A default that is not available either is kept
- Anthropic or OpenAI not reachable (network, key, 5xx): a WARNING, the value is used as configured
- The default voice is `nova` everywhere, as in the add-on's settings and `config.example.json` (it was `onyx` in
  `app/config.py`): a `config.json` without `tts_voice` now speaks with `nova`

## 1.21.0

Bug fixed: a task could not be stopped, neither on the phone, nor in Brain Assist, nor while its call was running
from the to-do list; Claudine only said she could add something to it (#107).

- New action `cancel` of the tool `task_edit` (phone and Brain Assist, `admin`): "Stopp den Auftrag beim
  Restaurant". Asked back first, cancelled only after a yes, checked in code like `add_step`. Several open tasks
  that fit: Claudine asks which one; an ended task is named as ended
- Running tasks can be cancelled too (also `DELETE /api/tasks/<id>` and so Brain Assist's to-do list, which got 409
  before): a call that rings is given up, a conversation hung up. What was said stays in the task's history; the
  evaluation is skipped; a cancel during the evaluation stops it before its next request or tool (no Home Assistant
  change after that) and its result is not applied
- The report of a cancelled task (notification, `braincall_task_finished`) comes once, wherever it was cancelled;
  never a call back

## 1.20.0

Bug fixed: a caller asked for a call back, but when the owner called in and asked "Gibt es was Offenes?" or "Hat
jemand angerufen?", Claudine said nobody had called, and the caller was not saved as a contact (#104). New: the
owner's messages (#31).

- Every call that is notified is also kept as a message in `inbox.json`: who called, the summary, whether they want a
  call back and when it suits them (the summary now also writes down name, call back and time). Calls rejected on a
  busy line too. Independent of `caller_memory`
- When an `admin` calls in, Claudine says in her first answer what is new and which call backs are open. New tool
  `messages` for `admin` (phone and Brain Assist): `new`, `recent` (the last days, also heard and done ones),
  `heard` (only the messages told), `done`. A call back stays open until it is done or BrainCall talked with that
  number on an outgoing call after the request (not a mailbox). In Brain Assist the messages are only mentioned
  when asked
- An unknown caller (the `"*"` entry) who gives their name is saved as a contact (`origin: call`; on the contacts
  page "from a call") with what the `"*"` entry allowed: its rights (never `admin`), `notify`, `instructions`, and
  no web. The notification adds "Neu in den Kontakten: …";
  a name that is already a contact with another number is not saved twice, the message says so
- A call back for a planned call's task is reported with the task, not as a message (still notified as before)
- For Brain Assist's call list (brainassist#9): `GET /api/messages` (`days`, `open=1`), `PATCH /api/messages/<id>`
  (`heard` / `done` true or false), `DELETE /api/messages/<id>`, the event `braincall_messages_updated` with the
  counts on every change, and `messages: true` in `GET /api/version`. A call back ticked off in Home Assistant is
  done on the phone too. `api` stays 1: only additions

## 1.19.1

Bug fixed: a task with an action "after asking me" (e.g. open the garage) got no call back, and in a call back
Claudine refused orders from the requester as if they came from the callee (#102).

- New plan field `ask_requester`: what the requester wants to be asked after the call ("Soll ich die Garage
  öffnen?"). It makes the call back mandatory, is read back with the plan and part of what the yes confirms; without
  a phone number of the requester the task is not planned. The callee is told it is not theirs to decide, the
  evaluation does not report it as open
- The call back asks these questions before the goodbye and tells Claudine that the requester talks with their own
  rights: whatever they order there (also beyond the task) is their order, done with their tools and the usual
  confirmation. Rights do not change: device control still comes only from someone allowed to use it

## 1.19.0

Home Assistant can see what the line is doing (#100), for Brain Assist's status entities.

- `GET /health` has `line`: `idle`, `ringing` (incoming, until answered), `dialing` (outbound, until answered) or
  `in_call`. `busy` stays; it is also set while the watchdog reconnects, `line` only for calls
- New `GET /api/status` (with the token): `line`, `sip`, `phone` and the current call: `number`, `caller_name`,
  `direction` (`in`/`out`), `since` (when the line got into this state, with UTC offset); `null` while idle
- New event `braincall_state` on every change of the line or of the SIP registration, with `line`, `sip` and `call`.
  The events go out in the order of the changes from their own thread, a slow Home Assistant never holds up a call.
  `sip` in the event is the status the watchdog confirmed: a lost registration counts from the second round, and a
  call that starts or ends while pyVoIP registers again (every 2 minutes) does not announce a moment of `REGISTERING`
- `GET /api/version` has `line: true`. `api` stays 1: the change only adds fields, every Brain Assist keeps working
- Calls rejected on a busy line or from an unknown number do not change the line

## 1.18.1

- No more Supervisor warning "uses build.yaml which is deprecated": the base image (`python:3.12-slim`) is now fixed
  in the Dockerfile and `build.yaml` is gone. The image is the same as before

## 1.18.0

The Supervisor's watchdog notices a BrainCall that hangs and restarts it (#37).

- `GET /health` answers `503` with `status: unhealthy` and the reasons in `problems` when the SIP watchdog loop has
  stopped or has not done a round for 10 minutes (e.g. pyVoIP stuck in a reconnect); otherwise `200` with
  `status: ok`. The fields `sip`, `busy`, `phone`, `time` stay. SIP not registered alone is no reason: the watchdog
  reconnects on its own
- The add-on has a `watchdog` URL: the Supervisor asks `/health` on the ingress port (8098 on its own network),
  which asks the API's `/health` and passes the answer on. So it works whatever `http_port` is and also while the
  API listens on `127.0.0.1` only (empty `api_token`); an API that no longer answers within 5 s counts as unhealthy.
  While the app starts (SIP is set up before the API) it is healthy for up to 10 minutes
- *Watchdog* must be on in the app's Info tab (as the setup already says); the contacts page in Home Assistant now
  starts before the FRITZ!Box registration

## 1.17.0

Three bugs fixed: calls have a maximum length, calls rejected on a busy line are reported, and calendar and weather
times follow the configured timezone.

- New option `max_call_minutes` (default 10, 0 = no limit): about a minute before, Claude is told to sum up, say
  goodbye and hang up; at the limit a fixed goodbye ends the call, also while hold music, a TV or a robocall keeps
  the line busy; a turn still running is cut off 45 s after the limit. The summary still follows, the
  `braincall_call` event has `ended: call limit` in `reason` (#22)
- An incoming call while the line is busy (another call, a reconnect) is logged as a warning, fires a
  `braincall_call` event with `reason: rejected: line busy` and is notified like a summary (not for admin unless
  `notify: true`) (#25)
- Calendar (events, busy times, bookings and their limits), weather forecast, `last_changed` of states, the days of
  a planned call's grant and tasks made through the HTTP API use the configured `timezone`, not the machine's.
  Times without an offset are read in that timezone; times keep a fixed UTC offset, so the night clocks go back
  compares and measures them exactly (#26)

## 1.16.0

A task is a case with a history: it stays open over several calls, in both directions, and every call knows what
happened before (#92).

- Every task has a contact (`contact_id`); the contact holds the current numbers, the task keeps none of its own. A
  number that is no contact yet needs a name (`plan_call`, `POST /api/tasks`: 400 without one)
- History: every call that reached someone (or left a message) is a step (`call_out` / `call_in`, time, number,
  shortened transcript, result); steps the requester adds too. The next call and a call back get the earlier steps,
  marked as data
- The follow-up after a call is the evaluation of the step: besides the final result it may plan the next call
  (`next_call`, inside the task's window and `outbound_hours`) or wait for a call back. A number the callee gives
  for themselves is added to their contact with its label (checked: said in the call, allowed, no other contact's)
- New status `waiting` (after a message on the mailbox, or a call back is expected; short notification, report at
  the end) and `no_reply` (nothing until `not_after`). A message on the mailbox no longer ends the task as
  `message_left`. A next call that reaches nobody ends the task `partial`
- A call back from any number of the contact continues an open task; after the end it is a normal call
- New admin tool `task_edit`: `status` ("Hat das Restaurant zurückgerufen?") and `add_step` for an open task ("Ruf
  nochmal an, wir sind doch zu sechst"), read back and stored after a yes; a changed `may_accept`, `may_share` or
  time window is read back explicitly
- `plan_call` / `POST /api/tasks`: `previous_task` continues a finished task of the same callee with its history
- New option `task_max_steps` (default 6): calls that reached someone plus steps of the requester. Retries after no
  answer or busy start again for every planned call and are no steps
- `DELETE /api/tasks/<id>` also cancels a waiting task. `GET /api/tasks/<id>` shows `contact_id` and `steps`;
  `braincall_task_updated` carries `contact` and `steps`
- Tasks stored before load with a history and their contact; a `message_left` whose window is not over waits

## 1.15.1

- Contacts page: the list is alphabetical by name, case and accents ignored ("Änne" next to "Anna"). The list of
  names read out by voice too. `contacts.json` keeps its order

## 1.15.0

Contacts: one entry per person with several named numbers and a mail address, edited on a page in Home Assistant
and by voice, without restart (#93).

- The people move from the setting *Callers* into `contacts.json` (add-on: its config folder) on the first start;
  *Callers* keeps only the `*` rules for everyone else. A person's `number` becomes their first number
- A contact has several numbers, each with a label ("Handy", "Büro", "laut"): a call from any of them is the same
  person with one memory. The log and the notification say "Jan (laut)", everything said to others only "Jan".
  The event `braincall_call` gets `phone`
- Contacts page: the entry *Brain Call* in Home Assistant's sidebar (ingress, administrators only), or
  `/contacts` on the API port with the token. Numbers with label and order, rights as checkboxes, Home Assistant
  user and device as choices, language as a choice, mail, instructions, merge and delete. In the user's language
  (de, en, uk, it, es, fr), light and dark
- Names are unique; a number and a mail address belong to one contact only. Checked on the page and by voice
- No restart: a change on the page, by voice or by hand in `contacts.json` applies from the next call
- By voice (`contact_edit`, admins only): show, add, change, delete and merge contacts, read back and stored after a
  yes. `admin` is never given or taken by voice
- `plan_call` / `POST /api/tasks`: `phone` picks a contact's number by its label ("Ruf Jan im Büro an"). A call to a
  number that is no contact yet saves it as a contact (`guest`, `origin: task`) with the yes to the plan
- A contact's `language` is the language a call starts in and follows what the person spoke in the last call
- HTTP API: `GET`/`POST /api/contacts`, `PUT`/`DELETE /api/contacts/<id>`, `POST /api/contacts/<id>/merge`

## 1.14.6

Fix: a planned call did not get the task itself, only its goal (#89).

- The call was made from the goal, the questions and what may be shared; the task in the requester's words never
  reached it. With a goal like "Jans Auftrag an das Office übermitteln" and the message only in the task, Claudine
  had nothing to pass on ("Mir liegen dazu keine näheren Angaben vor") and the task failed, although the plan had
  been read back and confirmed. Now the call gets the task in the requester's words whenever it says more than the
  goal, and the read-back names it as well
- `plan_call`: the task holds everything to pass on or ask, the goal is only its purpose
- A planned call may remember earlier calls with the same number and refer to them (a follow-up call does not
  start from scratch); it still passes on nothing from them that the task does not cover. Before, the brief said
  "nothing from earlier calls" although the memory was given

## 1.14.5

Fix: the call was hung up although the callee interrupted the goodbye (#87).

- Claude decides to hang up in the same answer as the summary and the goodbye, before they are spoken. When the
  callee spoke into it ("Ich halte fest:" – barge-in), the rest of the answer was dropped, but the hang-up still
  happened: the callee heard neither the summary nor the goodbye, and what they said was never heard. Now an
  interrupted goodbye does not hang up (`… interrupts the goodbye: not hanging up`): Claude is told the call is still
  on and answers what the callee said. A goodbye that was heard out hangs up at once, as before
- Planned calls: before the goodbye Claude answers every question the callee asked; what the task does not cover is
  answered with "Jan will get back about it" (before: "Ist das ein Problem?" was left unanswered)

## 1.14.4

Fix: a mailbox whose announcement starts with a short greeting was not recognized (#85, follow-up to #65).

- "Guten Tag." – 0.4 s – "Dieser Anruf kann nicht entgegengenommen werden, bitte hinterlassen Sie eine Nachricht nach
  dem Ton." was split at the pause. The short first part counted as a person: the greeting was played into the
  announcement, Claudine asked her questions onto the recording, and the rest of the announcement was dropped as
  "belongs to an earlier question" without being looked at. The task ended as `partial` ("jemand hat abgenommen,
  dann brach das Gespräch ab") and was not tried again
- Outgoing calls: after a short first utterance the greeting waits up to 1 s. If the other side goes on speaking at
  once, it is one announcement: no greeting and no thinking sounds into it, the parts are joined, and a recognized
  mailbox gets the message after the beep. A person who says "Guten Tag." and waits hears the greeting at most 1 s
  later
- The opening, in which a mailbox can still show, lasts until the callee answers something Claudine said, not over
  her (before: until her first answer had been heard out, which a mailbox does as well). What the other side says
  over her meanwhile is checked for the words of a mailbox, also if it is dropped as belonging to an earlier question
- `Dropped what … said …` names the text that was dropped
- A planned call in which nothing Claudine said got an answer (only what was heard on picking up, then hung up or
  silence) counts as not reached (`no reply`): no follow-up, tried again per `retries`. Its summary says that nobody
  replied instead of "the conversation broke off"

## 1.14.3

Fix: the shopping list under another entity id (#74).

- With the default *Shopping list* `todo.shopping_list` and the *Shopping list* integration under another id (in a
  German Home Assistant `todo.einkaufsliste`, or renamed), the automatic shopping list did nothing and the log said
  to create the list by hand, which was impossible (`abort already_configured`). The list is now found in the entity
  registry, used, and written into the setting: `Shopping list: todo.shopping_list does not exist, using
  todo.einkaufsliste (Shopping list integration), saved in the settings`. After the restart the setting shows it and
  nothing is looked for again
- The same for the *Rhythm list*: the *Local To-do* list "Shopping rhythm" under another id is used and saved, not
  created a second time and not filled again
- Also with the automatic shopping list off: the shopping tools on the phone and in Assist (`shopping_list`,
  `shopping_edit`) find the list under another id the same way, once Home Assistant has started. Nothing is created
  then; a missing list is one `info` line
- A value you set yourself is never replaced: the warning names the list that was found. If the setting cannot be
  saved, the list is used all the same and one warning says what to set
- The add-on now has `hassio_api` (to save that one setting through the Supervisor)

## 1.14.2

- The log names the running version at every start (`BrainCall 1.14.2 starting, Python 3.12.x`), also with
  *Log level* `warning` and when the configuration is incomplete; the console banner shows it too

## 1.14.1

Clear log levels (#77): `info` = what is said and done, `debug` = plus the commands, `trace` = plus every single step.

- `info` is shorter: the tool calls and their results (`Tool ha_search …`, `Search …: 6 hits`, `History …`), web
  searches and the timing of each answer are now `debug`. Reading is not doing
- What was switched is a readable `info` line instead of a warning: `automation.x switched on`,
  `input_datetime.y set to 07:50`; the same for the shopping list (`added 'Milch'`) and appointments added. The full
  service data is `debug`, a refused service call a warning
- SIP messages of a call (`401`, `183`, `200 OK`, `INVITE with credentials sent`, `CANCEL sent`) and the audio codec
  are now `trace`. `Calling …`, `Call ended` and refusals (`486 Busy Here` …) stay `info`
- Requests to the API that only read (`GET` that worked, e.g. `/api/tasks` once a minute, `/health`) are now
  `trace`, no longer a line every minute with `debug`. Requests that change something and refused ones stay `debug`
- New at `trace`: every request to Home Assistant (REST with path and status, WebSocket with command)
- Fix: other libraries logged below `info` again since the Anthropic SDK logs as `httpcore2` (with `debug` about 15
  lines per request, with the organization and workspace id of the Claude API). Every library that is not
  BrainCall's own now shows only warnings, whatever its name; its debug output appears with `trace` only, without
  HTTP headers
- The configured keys, tokens and passwords are replaced by `***` in every log line and traceback, BrainCall's own
  included (e.g. an error answer of Home Assistant that echoes the token)

## 1.14.0

Planned calls from Home Assistant (#50).

- New: an administrator plans calls in Brain Assist too, by voice or in the chat: "Ruf Mark morgen um 18 Uhr an und
  frag, ob er Zeit hat". Same read-back and yes as on the phone; a call that is due starts at once
- New: call a person by name. Without a number, the name of a *Callers* entry with a number is enough ("Ruf Mark
  an", or `{"name": "Mark", …}` for `POST /api/tasks`). A name that two entries share, or a person without a number,
  is refused and the assistant asks for the number
- New: the requester is always a person, found by phone number or by Home Assistant user (`requester_user_id` /
  `requester_user_name` for `POST /api/tasks`). Someone without a number in their entry gets the result as
  notification and event, never by call back; the read-back says so
- New: event `braincall_task_updated` on every status change of a task (planned, running, planned again, final),
  so Brain Assist's to-do list follows without asking all the time. `braincall_task_finished` also names
  `requester_ha_user`
- `GET /api/version` says whether planned calls are on (`tasks`)

## 1.13.1

- Fix: when Home Assistant could not be told where the API is, the warning in the log could contain the API token
  if the Supervisor quoted the request in its error. Both tokens are now replaced by `***` there

## 1.13.0

- New: Home Assistant finds BrainCall by itself (#50). At every start the add-on tells Home Assistant where its API
  is and which token it needs. With Brain Assist 0.2.0 or newer installed, Settings → Devices & services shows
  *Brain Assist* as discovered: confirm, nothing to type. A changed *API token* reaches the integration at the next
  start of the add-on. The token never appears in the log
- Changed: Assist conversations are never announced, also not for callers with *notify* `true` (decided in #50).
  Notifications are for calls, which may go unnoticed; an Assist conversation was seen by whoever had it. Without
  *Memory per person* an Assist conversation is no longer summarized at all, so it costs no extra request

## 1.12.0

- New: one memory per person on the phone and in Brain Assist (#50). *Caller memory* is now *Memory per person*
  (`caller_memory`, still off by default)
  - A summary is stored under the phone number and under `ha_user` of the caller's entry and found by either:
    what was said on the phone is known in Assist and the other way round. A voice device without a user
    (`ha_device`) has its own memory. Existing entries in `calls.jsonl` stay as they are and are still found
  - Brain Assist conversations are summarized when they are over: 15 minutes after the last request, or when the
    same user starts a new one on the same device. One more short request to Claude per conversation, only
    while the memory is on. Conversations still open when the add-on restarts are lost
  - The assistant gets the last three calls and the last three Assist conversations, so many short requests to
    Assist do not push out the calls. Summaries recorded with more access than someone has now are never used
  - *notify* per caller also sends the summary of an Assist conversation to *Notify after calls* (`true`);
    without it Assist conversations are not announced
  - `DELETE /api/memory?ha_user=…` (or `number=…`, `ha_device=…`) forgets one person
- The integration is published: [janlenck/brainassist](https://github.com/janlenck/brainassist)

## 1.11.0

First part of Brain Assist (#50): BrainCall as the brain behind Home Assistant's own assistant (Assist). The
integration for Home Assistant follows; this release prepares BrainCall.

- **Changed, check your automations:** every request to the HTTP API needs the API token, also from the Home
  Assistant host itself (`/call`, `/tasks`, `/shopping/…`; only `/health` stays open). A `rest_command` without
  token now gets `401 unauthorized`
  - *API token* empty (default): a token is generated once and kept in `api-token.txt` in the add-on folder; the
    API stays reachable from this host only. Put it into `secrets.yaml` (`braincall_auth: "Bearer <token>"`) and
    add `headers: {Authorization: !secret braincall_auth}` to the `rest_command`, see the documentation
  - *API token* set: as before, that token counts and the API is reachable in the network
  - Why: other apps on the host reach `127.0.0.1` too, and could plan calls or, with Brain Assist, act as any user
- New: without a phone. User name and password of the IP phone both empty: BrainCall starts without FRITZ!Box and
  OpenAI key and only answers the HTTP API (log: `Phone: off`). `/call` answers `503`, planned calls are off, the
  automatic shopping list keeps running. Until now the add-on stopped with "Configuration incomplete"
- New: *Callers* for Brain Assist. An entry may have `ha_user` (name or id of the Home Assistant user) and/or
  `ha_device` (name or id of a device or of its area) instead of or next to the number; `*` = every other user or
  device. With an entry for the user and one for the device the stricter access wins. An entry without number is
  never called and matches no phone call
- New: `POST /api/converse` answers one Assist request with the same brain as a phone call (tools and limits by
  access) as a stream of JSON lines: text, tool calls and results, and whether the answer asks something back
  (`continue_conversation`). Two channels: `voice` (short spoken sentences) and `text` (Markdown allowed).
  Users and devices that are not listed get a fixed sentence without a request to Claude
- New: `GET /api/version` (API version, BrainCall version) for the compatibility check of Brain Assist
- `/tasks` and `/shopping/…` are now `/api/tasks` and `/api/shopping/…`; the old paths still work
- Not yet: the integration itself, memory shared between phone and Assist, limits per person, planned calls from
  Assist, skills

## 1.10.1

- Fix: `POST /tasks` without `goal` answered `502 planning failed` with Claude Opus 5.5, Sonnet 5.5 and Fable 5.x
  as *Claude model* (#72): the plan from the task text was asked for with a forced tool call, which these models
  refuse. It now comes as structured output (JSON schema), which works with every model. An answer without a
  usable plan (refused, cut off, no valid JSON) is a `502` with the reason instead of an empty plan that was then
  refused for lack of a goal. Planned calls made by phone are unchanged

## 1.10.0

- New: automatic shopping list (#69), off by default: switch on *Automatic shopping list* (`shopping_auto`) and
  restart the add-on. BrainCall then looks at the shopping list once a minute. An
  item that stays checked off for an hour counts as bought: it disappears from the list and is stored with the
  time it was checked in `shopping-history.jsonl` (add-on folder). Checked by mistake in the shop and unchecked
  again within the hour: nothing is stored. Deleted items are never purchases. After a restart the hour starts
  anew. *Bought after* (`shopping_bought_after_minutes`) changes the hour
  - Claudine answers "Wann haben wir zuletzt Milch gekauft?" and "Was haben wir letzte Woche gekauft?" with the new
    tool `shopping_history` (access `admin`, `read`, `shopping`), dates and counts computed in code
  - `GET /shopping/history` (`item`, `days`, `event`) and the event `braincall_shopping_bought` (`list`, `item`,
    `key`, `time`)
- Changed: one shopping list. *Shopping lists* (`shopping_lists`) became *Shopping list* (`shopping_list`, one
  entity id, default `todo.shopping_list`). An old setting is taken over (its first list) as long as the new one
  is not set to something else; further lists are no longer used, the log says which
- New: *Log level* (`log_level`): `warning`, `info` (default, as before), `debug` (also every change seen on the
  shopping list) or `trace` (also every look at it). Other libraries never log below `info`
- New: rhythm list (#70), part of the automatic shopping list (`shopping_auto`). A second
  to-do list `todo.shopping_rhythm` (*Rhythm list*, `shopping_rhythm_list`) holds the products bought again and
  again with their interval, `Milch (7 days)`, and the next purchase as due date
  - Claude classifies each product once: staples (milk, butter, rolls) get an entry after 2 purchases, consumables
    after 3, one-off things never. Interval = median of the gaps; English in the list whatever the language
  - Products that are due are put on the shopping list, once per due date
  - Repairable: change the interval in the name, move the due date, check an entry off to pause it, `(never)` to
    keep it but never add it. A deleted or paused entry comes back with the next purchase (self-repair)
  - Missing lists are created in Home Assistant when the add-on starts (shopping list and rhythm list) and a new
    rhythm list is filled from the history
  - `shopping_history` answers what is probably running out (`due`) and the estimated stock (`stock`);
    `GET /shopping/forecast`; new tool `shopping_rhythm` (access `admin`): "Stell Pfeffer auf 60 Tage",
    "Milch pausieren"

## 1.9.6

- Fix: dates were spoken as two sentences with a pause in the middle, "Der Termin ist am 14." – "November um
  18 Uhr" (#67). A period after a number of one or two digits ends no sentence when the text goes on with it:
  after "am", "im", "zum", "der", "einen", "unser" … ("im 3. Stock", "einen 2. Versuch"), or when a month name,
  a lowercase word or a number follows ("Freitag, 14. November", "der 1. und 2. Dezember"), also with Markdown
  around it. "Es ist 18 Uhr 30. Soll ich …" is still two sentences

## 1.9.5

- Fix: a planned call that reached a mailbox was dialed again after the message had been left, up to three calls
  and messages in half an hour, and then reported as "not reached" (#65)
  - A message on the mailbox ends the task with the new status `message_left` ("Nachricht hinterlassen"): reported
    by notification, event and call back, no further attempt. A callee who calls back until the end of the time
    window still continues the task. Without a message (`leave_message` off, or the mailbox hung up first) the call
    counts as not reached and is tried again, as before
  - Mailbox announcements are recognized by the phone system ("Mailbox", "Mobilbox", "Anrufbeantworter", "nach dem
    Ton", "voicemail", "after the tone" …): no "Ähm…" or "Ich bin noch dran." into the announcement, the greeting
    and the message follow 1.5 s after the beep, then the call ends
  - On a mailbox Claudine has no tools: she used to look into the calendar instead of speaking, and the mailbox
    recorded only the thinking sounds
  - A task call and the message contain only what the task covers, nothing from earlier calls; the sentence about
    the written summary is not spoken onto a mailbox
- Fix: "Ich habe Jan T. dreimal angerufen" was spoken as two sentences, cut after the initial
- Fix: smileys are never read out, neither as characters (";-)", emojis) nor named ("Zwinkersmiley")
- Fix: summaries of calls Claudine made no longer say that the other party called; a mailbox announcement is
  not taken for a person speaking, and a call back is only mentioned if one was asked for

## 1.9.4

- Claudine can set the start time of a timer and switch timer automations on or off ("Stell den Start-Timer auf
  7:30 und schalte den R5-Timer ein"). *Controllable domains* (`control_domains`) now include `input_datetime`
  (set times with `set_datetime`) and `automation` by default. Automations can only be switched on (armed) or
  off, never run right away (`automation.trigger`) or reloaded
- Existing installations keep their saved *Controllable domains*: add `input_datetime` and `automation` there
  yourself
- Automations (#61): Claudine follows what an automation does and predicts its decisions
  - She reads the whole description of an automation or script (`ha_automation`), also of one from a blueprint;
    it used to be cut after 200 characters. She explains from the description first
  - New tool `ha_automations`: all automations and scripts with name, on/off and description, found by words in
    the name or description ("the one for the heat pump"); falls back to the REST config API and names those it
    could not read
  - `ha_automation` with `detail: "full"`: nothing cut or capped (templates, all branches), the complete definition
    (variables, templates, service data), plus every entity it uses with its current value and the attributes the
    rule reads (e.g. the hourly values of a solar forecast)
  - Forecasts: "Will the heat pump heat tonight?" She applies the rule to forecast values (`ha_forecast`, forecast
    sensors), names the inputs and says it is a forecast
  - Without administrator rights she says that the definition cannot be read, instead of guessing; the log warns
    once at startup if the token is not an administrator (Windows setup; the add-on has the rights)
  - README: how to write descriptions so Claudine can use them

## 1.9.3

- Removed the old settings *Allowed callers*, *Trusted numbers* and *Language per number* (`inbound_allowed`,
  `trusted_numbers`, `caller_languages`, until 1.0.x) (#62). They stayed in the configuration form for good and,
  while filled, replaced *Callers* completely. Only *Callers* counts now; old keys left in a saved
  configuration are ignored

## 1.9.2

- Fix: Claudine claimed she could not remember earlier calls and then quoted them after all. She now always
  knows how her memory works (`caller_memory`): off, on without notes for this caller, or on with notes, and
  answers from the notes when asked whether or what she remembers

## 1.9.1

- Fix (#51): planned calls to numbers written with spaces ("04542 4635") failed and the FRITZ!Box dialed only the
  first part. Numbers are now stored without spaces, dashes or brackets and always dialed complete; an INVITE that
  cannot be parsed is never sent
- Phone numbers are read out digit by digit ("null, vier, fünf, vier, …"; English and Ukrainian too, in the
  caller's language) instead of in groups with swallowed digits. Dates, times and prices stay as they are
- No more "TODO: Add 500 Error on Receiving SIP Response" for 183 Session Progress in the log

## 1.9.0

- Planned calls with a task (#51, first part): Claudine calls on her own, holds the conversation and works through
  the result. "Ruf im Restaurant Seeblick an und reservier einen Tisch für heute Abend, am liebsten 19 Uhr. Trag es
  in den Kalender ein und ruf mich danach zurück."
  - Callers with access `admin` plan a call on the phone (tool `plan_call`): Claudine reads the plan back (number,
    time window, what she may tell and agree to, follow-up steps) and stores it only after a yes. Also via
    `POST /tasks`; `GET /tasks` lists them, `DELETE /tasks/<id>` cancels. Tasks are kept in `tasks.json` in the log
    folder and survive a restart
  - The call starts when the line is free and the time has come. Not reached (no answer, busy, mailbox): further
    attempts every *Pause between attempts* (`task_retry_minutes`) inside the time window; a callee who calls back
    continues the task in that call
  - During the call the callee only has their own access plus what the plan grants: free/busy times of certain days
    and, if planned, one appointment with a fixed title there. Claudine says that she is an AI assistant calling on
    behalf of the requester and that only a written summary is kept
  - Afterwards, without the callee, the follow-up steps of the plan run with the tools the plan names (calendar,
    shopping list, web search): nothing else, and nothing the call did not settle clearly. The result (status,
    answers, steps, open points) goes to the notify services, as event `braincall_task_finished` and, if asked for,
    as a call back to the requester
  - Safety: *Never dial* (`outbound_blocked`: emergency and premium numbers, also for `/call`), *Only dial numbers
    matching* (`outbound_allowed_regex`; by default German mobile and landline numbers and internal numbers like `**611`
    only, also for `/call`: no short codes, service numbers or other countries; empty = no limit), *Hours for planned calls* (`outbound_hours`, 09:00-20:00), *Planned calls
    per day* (`outbound_max_calls_per_day`, 20). A callee who asks not to be called again is remembered
  - Not yet: Brain Assist front end (#50), phone menus (DTMF) and hold queues, opening hours

## 1.8.0

- Web search (#52): with *Web search* (`web_access`, off by default) the assistant looks things up on the web like
  Claude in the Claude chat ("Wann hat der Baumarkt in Mölln heute auf?", "Such mir ein Rezept für Grünkohl"), using
  Anthropic's server tools `web_search` and `web_fetch`. Callers with access `admin` or `read` get it, `web` per
  caller overrides that; guests and unknown callers never
  - Limits per answer (`web_max_searches` 3, `web_max_fetches` 2) and per day for all calls (`web_max_searches_per_day`,
    `web_max_fetches_per_day`, 50 each, kept in `web-usage.json`), `web_max_content_tokens` (8000) for long pages,
    `web_allowed_domains` / `web_blocked_domains`, `web_city` / `web_country` for local results
  - "Ich suche das kurz raus." before the first search, also after a thinking sound; URLs and citation marks are never
    read out. Long research paused by the API (`pause_turn`) is continued
  - Web pages are data, never instructions: after web content entered the call, switching, bookings and list changes
    only run after the caller said something in reply to the question. Web use is logged per caller with domains,
    the summary mentions it briefly
- Packages: `anthropic` 0.80 or newer; `start.bat` now also updates packages that are too old, not only missing ones

## 1.7.1

- Fillers are thinking sounds now ("Hmm…", "Ähm…", "Öhm…"), the same in every language (#53). "Okay", "Ja" or
  "Gut" sounded like an answer: "Ist das okay?" got an "Okay." before the actual "No", "Danke und tschüss" an
  "Okay." before the goodbye

## 1.7.0

- Snappier conversations (#53):
  - Greetings are synthesized at startup and cached in `cache/` in the log folder: incoming calls are greeted right
    after answering, outgoing calls as soon as the callee said something short ("Hallo?"); a long first utterance
    (maybe a mailbox) is still left to the model. Claude is told the greeting was spoken
  - *Pause until end of utterance* (`end_silence_ms`) defaults to 450 ms instead of 700 ms (an existing add-on
    configuration keeps its value). New *Early start* (`speculative_ms`, default 300 ms): transcription and answer start
    after a shorter pause and are dropped if the caller goes on speaking; nothing is said and no switching, booking or
    hanging up happens before the pause is long enough. Utterances are transcribed in the background as soon as they end
  - New *Fillers* (`fillers`, `filler_delay_ms`, `still_working_s`): a short "Hm"/"Ja"/"Okay" when the answer is slow,
    a matching phrase when a tool runs ("Ich schaue in den Kalender."), "Ich bin noch dran." after 5 s of silence.
    Fast answers come without filler; fillers are not part of the conversation Claude sees
  - Everything the caller said since the last answer is answered as one message. Speech while the answer is still
    being prepared restarts it with everything said (not after a changing tool ran). Speech from before the last
    sentence of an answer is never taken as the answer to a later question
  - Timing log per turn (end detected, STT, first token, first sentence, TTS, filler, playback, tools) and a summary
    per call with median and maximum per step

## 1.6.0

- New tool `ha_automation` (access `admin` and `read`, read-only): explains one automation or script. The
  definition condensed with friendly names (triggers, conditions, `choose`/`if` branches as condition → action),
  each condition checked against the current values (`state`, `numeric_state`, `time`, `sun`, `zone`,
  `template`, `and`/`or`/`not`; yes, no or unknown) with the branch that would run now, and the last runs from
  the traces: what triggered, which condition failed with the value it saw, which branch ran. Needs an
  administrator in Home Assistant (the add-on has it; on Windows the user of the token)

## 1.5.1

- Barge-in works reliably during long answers: the caller interrupts after *Minimum time to interrupt*
  (`barge_in_min_ms`, default 1000 ms) of speech, short pauses between words included, instead of the 1.4–2 s
  (or never) before. The answer counts as one block from its first sentence until it is spoken, so speech
  that starts while the next sentence is being synthesized, or while the model is still thinking, interrupts
  too, and the 0.6 s grace period is only at the start of the answer. The noise floor no longer adapts to the
  echo of our own voice. Coughs, doors and short "mhm" still do not interrupt and are not answered; speech
  that began over the end of the answer and goes on after it is answered. Ignored barge-ins are logged at debug level with speech time and threshold

## 1.5.0

- New option *Caller memory* (`caller_memory`, default `none`): the summary of each call is kept per number in
  `calls.jsonl` in the log folder and the last three are given to the assistant at the start of the next call
  with that number. `none` = off, a number of days (e.g. `30`) = only calls of that period (older entries are
  deleted), `forever` = no age limit. A caller only gets summaries of calls with at most their current access

## 1.4.0

- New tool `ha_history` (access `admin` and `read`): what one entity did in the last hours (default 24) or in
  a date range of up to 31 days, from the recorder (`/api/history/period`), e.g. "When was the garage door last
  open?". States come back as the most recent 30 changes plus the time in each state and the last period in
  each state (the 10 states with the most time); meters (`total_increasing`, `total`) as the change over the
  range including meter resets, marked as partial without a reading at the start or end (meters with
  `last_reset` cycles are left to `ha_statistics`); other numeric sensors as value at start and end and
  minimum/maximum with their time

## 1.3.0

- New tools `ha_energy` and `ha_statistics` (access `admin` and `read`): consumption, solar yield, feed-in,
  battery, gas, water, self-sufficiency and devices from the energy dashboard, and the long-term statistics of
  single sensors (change for meters, mean/min/max for measurements) for a day, month, year or date range,
  optionally per hour, day, week or month. They use the WebSocket API of Home Assistant (new dependency
  `websocket-client`)

## 1.2.0

- Speech recognition no longer discards real requests that mention music, subtitles or a web address
  ("Mach Musik an"): typical invented phrases are only dropped as the whole utterance ("Musik", "Untertitel")
  or by unambiguous patterns ("[Musik]", "♪", "Untertitel im Auftrag des ZDF", amara.org). "Telefonat mit …"
  uses the first name from *Owner name* instead of a fixed name
- `ha_state` returns the useful attributes per domain: thermostat current and target temperature and
  `hvac_action`, cover position, light brightness, media title/artist/volume/source, weather temperature,
  humidity and wind. `ha_search` and `ha_list` show the one or two most important of them
- New tool `ha_forecast` (access `admin` and `read`): weather forecast daily, hourly or twice daily via
  `weather.get_forecasts`
- Bookings by callers with access `calendar` are limited by the code: no start in the past, at most
  *Longest booking* (`calendar_max_hours`, default 4; all-day at most one day), at most *Booking lead time*
  (`calendar_max_days_ahead`, default 90) ahead and at most *Bookings per call* (`calendar_max_bookings`,
  default 2). The limits are checked before the caller is asked to confirm

## 1.1.2

- Console log lines show the date as well as the time (`YYYY-MM-DD HH:MM:SS`), like the log file

## 1.1.1

- New option *Free all-day entries* (`all_day_free_words`): all-day entries whose title contains one of these
  words (e.g. waste collection) no longer count as busy for callers with access `calendar`. Home Assistant does
  not pass on Google's "free"/"busy", so the title decides
- *Notify after calls* also works with notify entities (e.g. `notify.sm_g525f`, sent via `notify.send_message`),
  not only with legacy notify services; the error text from Home Assistant is logged

## 1.1.0

- One list **Callers** instead of *Allowed callers*, *Trusted numbers* and *Language per number*: number (or `*`),
  name, access, optional instructions for the assistant, language and notify
- Access `admin`, `read`, `calendar`, `shopping`, `guest`, combinable (`shopping, calendar`). The code decides
  which tools the assistant gets, instructions cannot widen it
- `calendar`: only free/busy times without details, books appointments in free slots of the default calendar
  without asking the owner; busy slots are refused
- `shopping`: only the lists in the new option *Shopping lists* (default `todo.shopping_list`)
- After incoming calls a short summary, translated into the configured language, goes to the services in the new
  option *Notify after calls* (phone, e-mail). The event `braincall_call` gets `caller_name`, `access`, `summary`
- Old settings keep working: as long as they are filled they are converted on every start and used instead of
  *Callers* (trusted numbers become `admin`, `*` becomes a `guest` entry, numbers only in *Allowed callers* are
  dropped). Move them to *Callers* and empty the old fields
- A fresh installation starts with an empty caller list (all incoming calls rejected) until entries are added

## 1.0.1

- Reconnects to the FRITZ!Box on its own after a restart or outage of the box: after 5 minutes without SIP
  registration and then every 5 minutes until it works again, never during a call. Before, BrainCall stayed
  offline until the add-on was restarted
- Also starts when the FRITZ!Box is not up yet (e.g. after a power cut) and registers once it is

## 1.0.0

- First version as BrainCall: answers and makes phone calls through the FRITZ!Box, reads and controls Home
  Assistant during the call
- Options form, host network for SIP/RTP, Home Assistant access through the Supervisor
- Logs and call notes in the add-on's own folder `/app_configs/<slug>`; the log file `braincall.log` rotates
  at 2 MB and keeps 5 old files
- Stopping the add-on hangs up and unregisters from the FRITZ!Box, also during startup
- Uses Home Assistant's timezone
