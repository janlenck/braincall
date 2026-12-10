# BrainCall

**Brain Call – when your brain calls from home.**

BrainCall answers and makes phone calls with Claude through your FRITZ!Box and can read and control
Home Assistant during the call. The add-on is the same program as the Windows version, configured through this page.

## Before the first start

1. **FRITZ!Box:** Telephony → Telephony Devices → new IP phone. Note user name and password, assign an
   outgoing number and the incoming numbers it should answer.
2. **Configuration tab:** fill in at least
   - FRITZ!Box address, user name and password of the IP phone
   - Anthropic and OpenAI API key
   - Owner (your name) and the **Callers** (see below)

   Home Assistant access needs no token, the add-on gets it automatically.
3. **Info tab:** enable *Start on boot* and *Watchdog*, then *Start*. The log must show `SIP status: REGISTERED`.
   *Watchdog* restarts BrainCall when it stops or hangs (`/health` fails); a FRITZ!Box that is down is no reason,
   BrainCall registers again on its own.

Without a phone: leave user name and password of the IP phone empty. BrainCall then only answers
[Brain Assist](#brain-assist) and needs no OpenAI key; the log shows `Phone: off`.

## Callers

Since 1.15 the people are **contacts**, edited on the page *Brain Call* in Home Assistant's sidebar (administrators
only), or by voice as an `admin` ("Speicher Willi mit Handynummer 0170 …", read back and stored after a yes). A
contact has a name (unique), several numbers each with a label ("Handy", "Büro", "laut"), a mail address, the Home
Assistant user and device, access, the language calls start in, instructions, notify and web. Changes apply from
the next call, without restart. They are stored in `contacts.json` in the add-on's config folder (part of the
backups). On the first start the people of *Callers* move there.

*Callers* keeps only the rules for everyone else: `*` as number (unknown numbers; without it they are rejected,
withheld numbers always), `*` as `ha_user` or `ha_device` (Brain Assist). After a fresh installation add `*` with
access `guest` so unknown callers can leave a message.

A call from any number of a contact is that person, with one memory; the log names the phone ("Jan (laut)").
Planning a call to a number that is no contact yet saves it as a contact (`guest`) with the yes to the plan.
After a call, the language the person spoke for most of it becomes the language the next call starts in.

| access | may |
|---|---|
| `admin` | everything: read and control Home Assistant, appointments, the logbook |
| `read` | read everything (also history, energy statistics, automations and appointments with details) except the logbook, change nothing |
| `calendar` | only free/busy times, no details; books an appointment in a free slot without asking you |
| `shopping` | only the *Shopping list*, and what was bought when |
| `guest` | nothing, takes a message |

Several at once separated by commas, e.g. `shopping, calendar`. The access decides which tools the assistant
gets in the call. For `calendar` the code also refuses bookings in the past, longer than *Longest booking*
(default 4 hours; all-day at most one day), further ahead than *Booking lead time* (default 90 days) and more
than *Bookings per call* (default 2); 0 switches a limit off. All-day entries count as busy unless their title contains one of the
*Free all-day entries* words (e.g. `gelber`, `sack`, `abfall`): Home Assistant does not pass on Google's
"free"/"busy". *Instructions* (e.g. `If Jan is free, book her wish date titled "Maryna comes".`) can only
narrow it.

After an incoming call a short summary (translated into the configured language) goes to every service in
*Notify after calls*: notify entities (e.g. `notify.<phone>`) or notify services (e.g. `notify.mobile_app_<phone>`, an e-mail notifier). Default: for everyone except
`admin`; *notify* per caller overrides it.

*Messages:* every notified call is also kept for you (`inbox.json`): who called, what they want, whether they want
a call back and when. When you call in as `admin`, the assistant tells you right away what is new and which call
backs are open; ask "Hat jemand angerufen?" or "Gibt es was Offenes?" any time. Say "erledigt" when you called
back; a conversation with that number on an outgoing call settles it too. An unknown caller who gives their name
is saved as a contact (`guest`), so you can say "Ruf Frau Muster zurück"; the notification says so, so you can
correct the spelling on the contacts page.

*Memory per person* (`caller_memory`, default `none`): the summary of each call and each
[Brain Assist](#brain-assist) conversation is kept per person in `calls.jsonl`, and the last three calls and
last three Assist conversations are given to the assistant the next time, so nobody has to repeat themselves.

- A person is found by the phone number or by `ha_user` of their entry: an entry with both has one memory on the
  phone and in Assist. A voice device without a user (`ha_device`) has its own memory, for whoever speaks there.
- An Assist conversation is summarized when it is over: 15 minutes after the last request, or as soon as the
  same user starts a new one on the same device. A restart of the add-on loses the conversations still open.
  Each summary is one more short request to Claude.
- A number of days (e.g. `30`) keeps only that recent entries, `forever` has no age limit.
- Nobody gets summaries recorded with more access than they have now: what an administrator said in the chat
  does not reach the same person on a restricted tablet.
- With `none` the file is neither read nor written. To forget one person:
  `DELETE http://127.0.0.1:8099/api/memory?ha_user=Jan` (or `number=…`, `ha_device=…`) with the API token; to
  forget everything, delete the file.
- Assist conversations are never announced, also not with *notify* `true`: notifications are for calls.

Logs (`braincall.log`), call notes of unknown callers (`call-notes.txt`), the caller memory (`calls.jsonl`), your
messages (`inbox.json`), the
shopping history (`shopping-history.jsonl`) and the usage per person (`usage.json`, earlier days in
`usage-history.jsonl`) are in the add-on's own folder
`/app_configs/98055a04_braincall` (Samba, File editor). It is part of the add-on's backup.

## Web search

*Web search* (`web_access`, off by default) lets the assistant look things up on the web and read pages, like Claude
in the Claude chat: opening hours, recipes, train times, weather warnings. It decides itself when to search. Search
and page reading run at Anthropic (`web_search`, `web_fetch`); a search costs about one cent plus tokens.

- Callers with access `admin` or `read` get it; *web* per caller switches it on or off. Unknown callers (`*`) and
  guests never.
- Limits per answer (*Searches per answer* 3, *Pages read per answer* 2) and per person and day (*Searches per
  day*, *Pages read per day*: admins 50 each, everyone else 10 each), see *Limits per person*; 0 = no limit.
- *Only these sites* / *Never these sites* restrict the sites; *Location* and *Country* give local results.
- On the phone the assistant says "Ich suche das kurz raus." before the first search and reads out no URLs.
- Web pages are only data: after a search, switching, bookings and list changes wait until the caller has said
  yes. The log shows every answer with web use (searches, pages, domains), the summary mentions it briefly.

## Energy and statistics

Callers with access `admin` or `read` can ask for consumption over a period, e.g. "How much power did I use
yesterday?" or "What did the PV produce in October?". The answer comes from the energy dashboard
(*Settings > Dashboards > Energy*): grid import, feed-in, solar, battery, gas, water, home consumption,
self-sufficiency and the individual devices. Other sensors with a `state_class` work too, e.g. the energy of
the heat pump or the average outdoor temperature. Totals reach up to a few minutes ago.

They can also ask what happened recently, e.g. "When was the garage door last open?", "Was anyone at the front
door today?" or "How long was the light on?". The answer comes from the recorder, which keeps about 10 days
by default (`recorder: purge_keep_days`); at most 31 days per question.

## Logbook

Only callers with access `admin` can ask what was written to the Home Assistant logbook, e.g. "What did the washing
machine automation log today?" or "When was the alarm logged?" (tool `ha_logbook`). The assistant finds entries by
time, entity or words of the text and reads out time, name and text, newest first, with what caused them. A whole
day is condensed: state changes without a text are only counted unless you ask for them, and with many entries she
says the newest and that there are more. Any automation or integration can write to the logbook, so `read` does not
include it, and in Brain Assist an admin on a device without `admin` does not get it either. After the logbook was
read, she asks for a yes before switching anything, as after a web lookup. The texts are not written to the add-on
log: answers and the summary of such a conversation show there only by their length (in full only at log level
`debug`).

## Automations

Callers with access `admin` or `read` can ask what an automation or script does and why, e.g. "What does the
heating automation do?", "Would it heat right now?" or "Why did it not switch on at 14:00?". The assistant reads
the definition (triggers, conditions, branches), checks each condition against the current values and looks at
the last runs Home Assistant keeps (the traces, the last 5 per automation, only for automations with an id).
It also finds an automation by what its description says ("the one for the heat pump") and can predict a decision
from forecast values ("Will the heat pump heat tonight?"), as a forecast.
Nothing is changed. The add-on has the administrator rights this needs without an extra token.

Write the description of an automation for the assistant, it is what she explains first: what the automation is
for, its inputs (sensors, forecasts), thresholds, times and the decision rule.

## Conversation flow

Greetings, fillers ("Hmm…", "Ähm…") and status phrases ("Ich schaue in den Kalender.") are synthesized once and kept
in `cache/` in the add-on folder, so the caller hears them without waiting. Incoming calls are greeted right after
answering, outgoing calls as soon as the callee said "Hallo?".

- *Pause until end of utterance* (`end_silence_ms`, default 450 ms): after updating from an older version the old
  value (700) stays in the form; set it to 450 for faster answers.
- *Early start* (`speculative_ms`, default 300 ms): transcription and answer start already after this pause, but are
  only spoken once the caller is really done. 0 = off.
- *Fillers* on/off, *Filler after* (default 600 ms) and *Still on it after* (default 5 s, 0 = off).
- *Longest call* (`max_call_minutes`, default 10 minutes, 0 = no limit): a minute before, the assistant wraps up;
  at the limit it says goodbye and hangs up, also when hold music or a TV keeps the line open. The summary still
  follows.

What the caller says while the answer is being prepared is answered together with the rest. The log shows a timing
line per turn and a summary per call (median/max per step) to compare settings.

## Limits per person

So that one person cannot use up the budget of everyone else, every limit counts per person (the contact with all
its numbers and its Home Assistant user), phone and Brain Assist together, per day from midnight. Admins and everyone
else (other contacts, the `*` rules, also with `admin`) have their own values; 0 = no limit.

| Limit | Admins | Everyone else |
|---|---|---|
| *Messages per conversation* (Brain Assist only) | 50 | 20 |
| *Messages per day* | 300 | 50 |
| *Tokens per day* (all tool rounds, weighted by price) | 5,000,000 | 1,000,000 |
| *Searches per day* | 50 | 10 |
| *Pages read per day* | 50 | 10 |

Over a limit the person gets a fixed sentence without a request to Claude ("Für heute ist das Limit erreicht …"); on
the phone the call ends after it. The others are not affected. Tokens count at their price: input and output in
full, tokens read from the cache 0.1, tokens written to it 1.25, so a cached conversation is not cut off early.
Outbound calls and planned calls count their tokens and web lookups separately (`system`, the admins' web limits per
day); they are never cut off by a limit. Today's usage per person and channel is in `usage.json`, earlier days in
`usage-history.jsonl`.

## On/off switch

Stopping the add-on unregisters the IP phone from the FRITZ!Box: calls then only ring on your other phones
and no API costs arise. A switch for dashboards and automations:

1. Settings → Devices & services → *Supervisor* → device *BrainCall*: enable the entity **Running**
   (disabled by default), e.g. `binary_sensor.braincall_running`.
2. The add-on slug is in the browser address of the add-on page (Settings → Apps → BrainCall):
   `/config/app/98055a04_braincall/info` → `98055a04_braincall`. The prefix is derived from
   the repository URL; it is `98055a04` when the repository was added as `https://github.com/janlenck/braincall`.
3. Add to `configuration.yaml` (or create the same as a *Template → Switch* helper in the UI) and restart:

```yaml
template:
  - switch:
      - name: BrainCall
        unique_id: braincall_switch
        state: "{{ is_state('binary_sensor.braincall_running', 'on') }}"
        turn_on:
          - action: hassio.app_start
            data:
              app: 98055a04_braincall
        turn_off:
          - action: hassio.app_stop
            data:
              app: 98055a04_braincall
```

Switching on takes a few seconds until the agent is registered at the FRITZ!Box again.

## Calls from Home Assistant

The HTTP API listens on `http://127.0.0.1:8099` on the Home Assistant host. Every request needs the API token,
also from the host itself (since 1.11.0; other apps on the host reach that address too):

- *API token* empty (default): a token is generated once and kept in `api-token.txt` in the add-on's folder
  (`/app_configs/98055a04_braincall`, Samba or File editor). The API stays reachable from this host only.
- *API token* set: that token counts, and the API is also reachable in the network.

Put the token into `secrets.yaml` as `braincall_auth: "Bearer <token>"`, then:

```yaml
rest_command:
  braincall:
    url: "http://127.0.0.1:8099/call"
    method: post
    headers:
      Authorization: !secret braincall_auth
    content_type: "application/json"
    payload: '{"message": {{ message | tojson }}{% if number is defined %}, "number": {{ number | tojson }}{% endif %}}'
```

Then e.g. `action: rest_command.braincall` with `data: {message: "The washing machine is done."}`.
A `rest_command` from before 1.11.0 without the `headers` lines gets `401 unauthorized`: add them.
After each call the event `braincall_call` is fired (`number`, `answered`, `reason`, `duration_s`,
`transcript`, `caller_name`, `access`, `summary`).

Every change of the line fires the event `braincall_state`: `line` (`idle`, `ringing` for an incoming call until it
is answered, `dialing` for an outbound call until it is answered, `in_call`), `sip` (the FRITZ!Box registration, e.g.
`REGISTERED`, `FAILED`) and `call` (`number`, `caller_name`, `direction` `in`/`out`, `since`: when the line got into
this state; `null` while idle). `sip` is the registration as the watchdog confirmed it: a lost one is reported
once it lasts longer than one watchdog round (30 s), the moment of re-registering every 2 minutes never.
A call rejected on a busy line or from an unknown number does not change the line. `GET /api/status` (with the
token) answers the same, `GET /health` has `line` without the call. Brain Assist shows this as entities.

Every change of your messages (a new one, heard, done, deleted) fires `braincall_messages_updated` with `open`,
`new` and `callbacks`. `GET /api/messages` (with the token) has the list; `PATCH /api/messages/<id>`
`{"done": true}` ticks a call back off, also for the phone. Entities made from it show every caller's summary to
everyone who can see them in Home Assistant.

## Brain Assist

BrainCall can also be the conversation agent of Home Assistant's own assistant (Assist: the chat in the app and on
dashboards, voice devices). Phone and Assist then share one brain: the same assistant, tools and access rules.
This needs the integration **Brain Assist** in Home Assistant, which forwards the requests to BrainCall:
[janlenck/brainassist](https://github.com/janlenck/brainassist) (BrainCall 1.11.0 or newer).

Since 1.13.0 the add-on tells Home Assistant where its API is and which token it needs. Once Brain Assist is
installed, Settings → Devices & services shows *Brain Assist* as discovered: confirm, no address or token to type.
A new *API token* reaches the integration the same way at the next start of the add-on.

Who may do what is decided by the contacts, like on the phone. A contact for Assist has, instead of or next to the
numbers:

- `ha_user`: the name or id of the Home Assistant user (app, dashboard). An entry with number and `ha_user` is
  the same person on the phone and in Assist.
- `ha_device`: the name or id of a device, or of its area. Voice devices have no user: the access of the entry
  applies to whoever speaks there.
- `*` (in *Callers*) stands for every other user or device. Without it, users and devices that are not listed get a fixed
  sentence ("not set up") and cause no API costs. The log names the user and device that asked.
- With an entry for the user and one for the device the stricter access wins: a hallway tablet with `shopping`
  stays at the shopping list even while an administrator is logged in on it.

An entry without number is never called and matches no phone call. With *Memory per person* on, phone and Assist share
what they remember of a person. Assist has no line: nothing is hung up there. An `admin` may plan calls there like on
the phone (see below). Spoken answers are short and without Markdown,
written ones may use lists and tables. In the chat the answer comes in the language the question is written in,
whatever the language of the Assist pipeline; a short "ok" keeps the language of the conversation.

## Skills

An administrator can teach the assistant how things are done in this home, and everyone can use it at once, on the
phone and in Brain Assist: "Merk dir: Heizung an heißt Wärmepumpe auf Heizen und Wohnzimmer auf 21 Grad." The
assistant reads the skill back and stores it after a yes. "Welche Skills kennst du?", "Vergiss den Skill Auto laden".

- Only administrators teach, change and forget skills. Everyone with access to the house may use them, but a skill
  never grants rights: someone with only *calendar* cannot switch the heating through it.
- With a skill the assistant goes straight to its steps instead of searching Home Assistant.
- Before a skill is used its entities are checked: one that was renamed or removed stops the skill, and the assistant
  says an administrator needs to update it.
- The skill stays in the language it was taught in; other phrases for it (also in other languages) are stored with it.

The skills are Markdown files in the add-on's own `/data/memory/skills/` (part of its backup, not reachable through
Samba or the file editor).

## General notes

What is no way of doing something goes into general notes, also taught by an administrator on the phone or in Brain
Assist, after a read-back and a yes: "Merk dir: sprich alle mit Du an", "Was hast du dir allgemein gemerkt?",
"Vergiss das mit dem Du".

- **How the assistant talks** (`preferences.md`) applies in every conversation from the next one on, for everyone,
  guests too. So nothing personal goes in there: numbers, mail addresses, dates and birthdays are refused.
- **Other facts** ("Der Müll wird dienstags abgeholt", `profile.md`) only administrators hear.
- Notes never grant rights and never override the rules of the phone system.

Both are Markdown files in `/data/memory/`, next to the skills.

## Planned calls with a task

With *Planned calls* on, a caller with access `admin` can say e.g. "Ruf im Restaurant Seeblick an und reservier einen
Tisch für vier für heute Abend, am liebsten 19 Uhr. Trag es in den Kalender ein und ruf mich danach zurück."
The assistant reads the plan back (number, time, what it may tell and agree to, what it does afterwards) and stores it
after a yes. After you hung up it calls, tries again if nobody is reached (a callee who calls back continues the task),
then does the follow-up steps of the plan (calendar, shopping list, web search) and reports the result: as a
notification (*Notify services*), as event `braincall_task_finished` and, if asked for, with a call back.
Something to be done only after asking you ("…und frag mich dann, ob ich die Garage öffnen soll") always gets a call
back: the assistant tells you the result, asks the question, and does it after your yes, with your rights.
On a mailbox it leaves a short message after the beep and does not call again: the task waits for a call back
(`waiting`). This also works for an announcement that starts with a short "Guten Tag." and goes on after a
short pause. A call in which nothing the assistant said got an answer (the other side only spoke when it picked up,
then hung up) counts as not reached and is tried again.

A task can take several calls and keeps a history of them:

- "Ich muss nachschauen, rufen Sie in einer Stunde nochmal an": the assistant plans the next call itself, at that
  time, and refers to the first one. A number the callee gives for themselves ("rufen Sie die Rezeption an: …") is
  added to their contact with a label and called next; a number of someone else is not.
- The callee calls back, from any of their numbers: the call continues the task and knows the earlier calls. After
  a message, or when the callee will call back, the task waits (`waiting`, with a short notification) until the end
  of its time window; nothing until then ends it as `no_reply`.
- Ask "Hat das Restaurant zurückgerufen?" or add a step to an open task: "Ruf nochmal an, wir sind doch zu sechst".
  The step is read back and stored after a yes. A finished task is planned anew; the new call knows the old one.
- Cancel an open task: "Stopp den Auftrag beim Restaurant". Asked back, cancelled after a yes; also while its call is
  running (ringing is given up, a conversation hung up, nothing is followed up).
- *Most steps per task* (`task_max_steps`, default 6) limits the calls that reached someone plus the steps you add.

- During the call the callee only gets what the plan grants (free/busy times of certain days, one appointment with a
  fixed title), never details of your calendar and no control of the house.
- *Never dial*, *Only dial numbers matching*, *Hours for planned calls* and *Planned calls per day* limit what is
  dialed and when. The assistant says that it is an AI calling on your behalf; a callee who does not want to be
  called again is remembered.
- From Home Assistant: `POST http://127.0.0.1:8099/api/tasks` with `{"number": "…", "task": "…"}` plans a call,
  `GET /api/tasks` lists the tasks with their status, steps and result, `DELETE /api/tasks/<id>` cancels an open one, also a running one (all with the
  API token, see above; the paths without `/api` still work). Tasks are kept in `tasks.json` in the add-on's
  config folder and survive a restart.
- Whom to call: a number, or a contact by name ("Ruf Mark an", `{"name": "Mark", "task": "…"}`), whose
  number is taken from there. Every task has a contact: a number that is no contact yet needs a name and becomes a
  contact with the yes to the plan. The requester is a person too: on the phone by their number, in Assist by their Home
  Assistant user. Without a number in their entry there is no call back, the result comes as notification and event.
- In Brain Assist an administrator plans calls by voice or in the chat, with the same read-back and yes. Brain Assist
  0.3.0 or newer also has the action `brainassist.call` and a to-do list of the tasks (deleting an item cancels the
  task, also while its call is running). Every change of a task fires the event `braincall_task_updated`.

## Automatic shopping list

*Shopping list* (default `todo.shopping_list`) is the one list callers with access `shopping` use. With
*Automatic shopping list* switched on (it is off by default) and the add-on restarted, BrainCall looks at it once
a minute:

- An item that stays checked off for *Bought after* (default 60 minutes) counts as bought: it disappears from the
  list and is stored with the time it was checked.
- Checked by mistake and unchecked again before: nothing is stored, the item stays on the list.
- Deleted items (by hand, "clear completed", removed by the assistant) are never purchases, checked or not.
- After a restart of the add-on the time starts anew for checked items.

The assistant answers "When did we last buy milk?" and "What did we buy last week?" from it. The history is
`shopping-history.jsonl` in the add-on's folder; `GET /api/shopping/history?item=Milch&days=30` returns it, and every
purchase fires the event `braincall_shopping_bought` (`list`, `item`, `key`, `time`). Switch *Automatic shopping
list* off and nothing is watched, written or removed.

### Rhythm list

*Rhythm list* (default `todo.shopping_rhythm`) holds the products bought again and again, e.g. `Milch (7 days)`,
with the next purchase as due date. With the automatic shopping list on, the add-on creates it (and a missing
shopping list) as a *Local To-do* list "Recurring purchases" and fills it from what was bought.

A list that already exists under another entity id is used instead of a new one: the *Shopping list* integration
as `todo.einkaufsliste` (German Home Assistant) or renamed, a *Local To-do* list "Shopping rhythm" as
`todo.shopping_rhythm_2`. As long as the setting has its default, the add-on writes the entity id it found into the
setting; a value you set yourself is never replaced, the log names the list it found instead. The shopping list is
looked for like this also with the automatic shopping list off (for the assistant's shopping tools), but then never
created.

- Milk, butter, rolls get an entry after 2 purchases, pepper or dishwasher tabs after 3, a hamster or a piano never:
  Claude says once per product which kind it is.
- When a product is due and not on the shopping list, it is put there, once per due date.
- Change the interval in the name, move the due date, check an entry off to pause it, write `(never)` to keep it but
  never have it added. A deleted or paused entry comes back with the next purchase of the product.
- "What is probably running out?" and "What do we still have?" are answered from it, as an estimate.
  `GET /api/shopping/forecast` returns the same.

Everything the add-on writes into the rhythm list is English. Empty *Rhythm list* = none.

*Log level* `debug` shows every change seen on the lists and every removal, `trace` also each look at them.

## Log

*Log level* decides how much the log shows:

- `info` (default): what is said and what is done: the sentences of the call or the Assist conversation, call
  started and ended, summary, notifications, planned calls, and what was switched (`automation.x switched on`,
  `input_datetime.y set to 07:50`), added to the shopping list or the calendar
- `debug`: plus the commands, for "why did Claudine do that": which tools Claude used with which parameters and what
  came back in short, the data of service calls, web searches, the timing of each answer, API requests that change
  something or are refused
- `trace`: plus every single step, for connection problems: requests to Home Assistant, SIP messages, every look at
  the lists, API requests that only read (e.g. `GET /api/tasks` once a minute), and the debug output of the
  libraries
- `warning`: only problems

Other libraries only show warnings, unless the level is `trace`. HTTP headers and the configured keys, tokens and
passwords never appear in the log.

### Models

At start the log says which models run, e.g.
`Models: Claude Haiku 5.5 (claude-haiku-5-5) | STT gpt-4o-transcribe | TTS gpt-4o-mini-tts, voice nova`.
*Claude model*, *Speech recognition model*, *Speech output model* and *Voice* are checked once at start: spaces are
stripped, an empty field is the default, then Anthropic and OpenAI are asked whether the model exists and the voice
is checked against the voices of the speech output model. A wrong value (a typo like `claude-sonet-5`, `haiku`) does
not stop BrainCall: the log shows an ERROR with the field, the value and what is allowed, the *notify services* get a
message, and the default (`claude-haiku-5-5`, `gpt-4o-transcribe`, `gpt-4o-mini-tts`, `nova`) is used and written
into this configuration page, so the wrong value does not come back at the next start. If Anthropic or OpenAI cannot
be asked (network, key, a server error), the log shows a WARNING and the value is used as configured.

## Updates

A new add-on version appears as an update in Home Assistant. Installing it rebuilds the image from the
matching release of the GitHub repository.
