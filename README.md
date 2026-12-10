# BrainCall

<img src="braincall/logo.png" alt="BrainCall" width="300">

**Brain Call – when your brain calls from home.**

A phone voice agent built on Claude: it calls you through a FRITZ!Box and talks with you, and you can call it.
It can read and control Home Assistant (states, lights, lists, calendars) during the call, and look things up on
the web (opening hours, recipes, train times) if you switch that on. The same brain can answer Home Assistant's
own assistant (Assist), see [Brain Assist](#brain-assist).

Runs on Windows (Python 3.12) or Linux. Audio is G.711 over SIP using pyVoIP (with fixes for the FRITZ!Box).

```
Trigger (HA automation, script, test-call.bat)
   │ HTTP POST /call {"message": "...", "number": "..."}
   ▼
app/main.py ── SIP/RTP ──► FRITZ!Box ──► phone
   │
   ├─ voice activity detection ─► OpenAI STT (gpt-4o-transcribe)
   ├─ Claude (streaming, tools: Home Assistant, web search/fetch, hang up)
   └─ OpenAI TTS (gpt-4o-mini-tts) ─► phone
```

## Files

| Path | Purpose |
|---|---|
| `app/main.py` | entry point: SIP phone, HTTP trigger, incoming/outgoing calls |
| `app/session.py` | one call: listening, barge-in, turn taking |
| `app/brain.py` | Claude prompt, tools, sentence streaming |
| `app/ha.py` | Home Assistant: search, state, control, lists, calendars, energy and long-term statistics |
| `app/automation.py` | explains automations and scripts: description, definition, current evaluation, inputs, last runs (`ha_automation`) |
| `app/speech.py` | OpenAI speech-to-text and text-to-speech |
| `app/fritz_sip.py`, `app/rtpfix.py` | fixes for pyVoIP (INVITE/ACK, audio quality) |
| `app/config.py` | configuration loading (JSONC, pointer file, environment variables) |
| `app/phrases.py` | fixed phrases (greetings, fillers, status phrases) and their cached audio |
| `app/timing.py` | timing log per turn and per call |
| `app/memory.py` | memory per person: summaries of earlier calls and Brain Assist conversations (`caller_memory`) |
| `app/inbox.py` | the owner's messages: the calls taken for them, call backs open until done (`inbox.json`, `messages`) |
| `app/web.py` | web search and web fetch: tool definitions, limits per answer, usage log |
| `app/limits.py` | limits per person and day (messages, tokens, web), `usage.json` |
| `app/brainmemory.py` | core of the Brain Memory store: Markdown files with versions, path checks, atomic writes |
| `app/skills.py` | skill memory: how things are done in this home (`skills/`), `skill_lookup`, `skill_edit` |
| `app/notes.py` | general notes: how Claudine talks (`preferences.md`) and facts that are no skill (`profile.md`), `note_edit` |
| `app/shopping.py` | automatic shopping list: watches the list, removes what stayed checked, history (`shopping-history.jsonl`), `shopping_history` |
| `app/rhythm.py` | rhythm list: recurring products with interval, self-repair, automatic adding, forecast, `shopping_rhythm` |
| `app/tasks.py` | planned calls with a task: task store (`tasks.json`), numbers and hours that may be dialed, plan and result |
| `app/assist.py` | Brain Assist: who a request of Home Assistant's assistant comes from (`ha_user`, `ha_device`), the conversations, the answer stream of `POST /api/converse` |
| `app/discovery.py` | as an add-on: tells Home Assistant where the API is and its token, so Brain Assist needs nothing typed |
| `app/rights.py` | what a person may do, in words for Claude; the stricter of two access sets |
| `app/contacts.py` | contacts (`contacts.json`): move from `callers`, checks, changes without restart, `contact_edit` |
| `app/web/contacts.html` | the contacts page (plain HTML and JavaScript, texts in de, en, uk, it, es, fr) |
| `start.bat` / `install.bat` / `test-call.bat` | start, (re)install packages, trigger a test call |
| `firewall.ps1` | Windows firewall rules (run as administrator) |
| `braincall/` | Home Assistant add-on: options form, Dockerfile, documentation |
| `repository.yaml` | makes this repository an add-on repository for Home Assistant |
| `tests/` | automated tests (pytest), see [Tests](#tests) |

## Home Assistant add-on

On Home Assistant OS the agent runs as an add-on, with an on/off switch in Home Assistant:

[![Add app repository to my Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjanlenck%2Fbraincall)

1. Click the button above, or: Settings → Apps → App store → ⋮ → Repositories → add
   `https://github.com/janlenck/braincall` (Home Assistant calls add-ons "apps")
2. Install *BrainCall*, fill in the Configuration tab, start it.

Details, the on/off switch and calls from Home Assistant: [braincall/DOCS.md](braincall/DOCS.md).
The add-on lives in `braincall/` and builds `app/` from the release tag of its version; the Windows
setup below stays as it is.

## Setup (Windows)

1. **FRITZ!Box:** Telephony → Telephony Devices → new IP phone. Note user name and password,
   assign an outgoing number (ideally its own MSN) and the incoming numbers it should answer.
   Leave "allow login from the internet" off.
2. **Configuration:** copy `config.example.json` to `config.json` and fill it in, or keep the real
   config somewhere backed up and let `config.json` only point to it:
   ```json
   { "path": "C:\\Users\\Name\\OneDrive\\braincall\\config.json" }
   ```
   Backslashes doubled as in normal JSON; single backslashes are accepted too. Environment variables
   work as well, e.g. `"%OneDrive%\\braincall\\config.json"`. Details: top of `config.example.json`.
3. **Firewall** (PowerShell as administrator): `powershell -ExecutionPolicy Bypass -File firewall.ps1`
4. **Start:** `start.bat`. The first start creates the virtual environment in
   `%LOCALAPPDATA%\braincall\venv`; missing packages are installed automatically
   (or run `install.bat`). The log must show `SIP status: REGISTERED`.
5. **Test:** press `A` in the agent window, or run `test-call.bat [number]`.

Keys in the agent window: `X` quit, `A` test call to `default_number`, `L` open the log file.

## Callers and permissions

The **contacts** are who may call and what they may do, incoming and outgoing (and who may use
[Brain Assist](#brain-assist), with `ha_user` / `ha_device`). Since 1.15 they are in `contacts.json` in the log
folder (add-on: its config folder, part of Home Assistant's backups), one entry per person:

```json
{"contacts": [
  {"id": "c1a2", "name": "Jan", "numbers": [{"number": "0151xxxxxxx", "label": "Handy"},
                                           {"number": "04542xxxxx", "label": "laut"}],
   "email": "jan@example.com", "ha_user": "jan", "access": ["admin"], "origin": "settings", "added": "2026-11-18"},
  {"id": "m3x8", "name": "Maryna", "numbers": [{"number": "0170xxxxxxx"}], "access": ["calendar"],
   "language": "uk", "instructions": "If Jan is free, book her wish date titled \"Maryna comes\".",
   "origin": "settings", "added": "2026-11-18"}
]}
```

- **Edit them** on the contacts page: in Home Assistant the entry *Brain Call* in the sidebar (administrators only),
  without Home Assistant `http://<host>:8099/contacts` with the API token. Proper fields: numbers with a label and
  an order, rights as checkboxes, Home Assistant user and device as choices, language as a choice. Or by voice,
  as an `admin` on the phone or in Brain Assist: "Speicher Willi mit Handynummer 0170 …", "Jan hat eine neue
  Büronummer", "Mach aus Jan laut bei Jan das Telefon laut" (merge), "Was hast du für Willi gespeichert?". Every
  change by voice is read back and stored only after a yes; `admin` is never given or taken by voice. Or by hand
  in the file.
- **No restart:** every change (page, voice, by hand) applies from the next call or Assist request.
- **The file is lean:** only what differs from the default is written (no empty texts, no `null`, no empty
  `label`, no `"access": ["guest"]`, no `language` equal to the system language).
- **Names are unique** (without regard to case), so "Ruf Jan an" means one person. A number and a mail address
  belong to one contact only.
- **Several numbers per person:** a call from any of them is that person, with one memory. The log and the
  notification name the phone ("Jan (laut)"), everything said to others only the person ("im Auftrag von Jan").
  "Ruf Jan an" calls the first number, "Ruf Jan im Büro an" the one labelled so.
- **First start of 1.15:** the people of the setting `callers` move into `contacts.json` (their `number` becomes
  the first entry of `numbers`; a second entry with the same name gets "(2)", see the log). As an add-on `callers`
  is then emptied; with a `config.json` of your own the file is never rewritten, the log asks you to remove them.
- `callers` keeps only the **rules for everyone else**, the `"*"` entries: `{"number": "*", "access": "guest"}`
  for unknown numbers, `{"ha_user": "*" …}` / `{"ha_device": "*" …}` for Brain Assist. Without a `"*"` number
  unknown numbers are rejected.
- **Contacts from planned calls:** planning a call to a number that is no contact yet saves it as a contact
  (`guest`, `origin: task`) with the yes to the plan, so a call back is recognized and "Ruf das Restaurant nochmal
  an" needs no search. A number the callee gives during the call is not saved without a request.
- **Contacts from calls:** an unknown caller (the `"*"` entry) who gives their name is saved as a contact after the
  call (`origin: call`) with what the `"*"` entry allowed: its rights (never `admin`), `notify` and
  `instructions`, and no web (`"web": false`), so the next call knows them and "Ruf Frau
  Muster zurück" works by name. The name is spelled as understood on the phone: the notification says
  "Neu in den Kontakten: …", correct it on the contacts page or by voice. If a contact with that name already
  exists (another number), nothing is saved and the message says so.
- **Language:** `language` is the language a call with this person starts in, any two-letter code. After a call in
  which the person spoke another language for most of it and at its end, it is updated by itself (logged:
  `Contact Jan: language de → en`); the system language is left out.

- `access` (several possible, `"shopping, calendar"` or a list) decides which tools Claude gets in the call.
  The code enforces it, not the prompt: a caller cannot talk the assistant into more.
  - `admin`: everything, read and control Home Assistant, appointments, the logbook (`ha_logbook`).
  - `read`: read everything (states, sensors, history, energy and long-term statistics, automations,
    appointments with details) except the logbook,
    change nothing.
  - `calendar`: only free/busy times of the default calendars, no titles or places. Books an appointment in a
    free slot of the default calendar after repeating day and time to the caller, without asking you.
    A busy slot is refused by the code, and so are bookings in the past, longer than `calendar_max_hours`
    (default 4; all-day at most one day), more than `calendar_max_days_ahead` days ahead (default 90) and more
    than `calendar_max_bookings` per call (default 2); 0 switches a limit off. All-day entries count as busy unless their title contains one of the
    `all_day_free_words` (e.g. `["gelber", "sack", "abfall"]`); Home Assistant does not pass on Google's
    "free"/"busy".
  - `shopping`: only the shopping list `shopping_list` (read, add, check off, remove) and, with the automatic
    shopping list, what was bought when (`shopping_history`).
  - `guest`: no access; asks for name and reason. The note goes to `logs/call-notes.txt`.
- `web` (`true`/`false`) overrides who may search the web (see [Web search](#web-search)); default: `admin` and
  `read`. Guests and the `"*"` entry never get it.
- `instructions` are appended to the prompt for this caller; they can narrow, not widen, the access.
- `language`: the language calls with this person start in (see above).
- Numbers are compared completely; `+49…`, `0049…` and `0…` count as the same (`country_code`).
  A listed number wins over `"*"`. Without `"*"` unknown numbers are rejected.
- Withheld numbers are never answered: the call is rejected right away, logged as unknown and reported
  to Home Assistant (`braincall_call` with `answered: false`).
- After an incoming call Claude writes a short summary in `language` (translated if the caller spoke another
  language) and sends it to everything in `notify_services`: notify entities like `notify.phone` or notify
  services like `notify.mobile_app_phone` or an SMTP notifier. Default: for every caller except `admin`; `"notify": true/false` per caller overrides it.
- **Messages for the owner** (`logs/inbox.json`, whatever `caller_memory` says): every call that is notified is
  also kept as a message, with who called, the summary, whether they want a call back and when it suits them;
  calls rejected on a busy line too. When an `admin` calls in, Claude says right away what is new and which call
  backs are open; "Hat jemand angerufen?", "Gibt es was Offenes?" and "Was war diese Woche?" are answered from the
  messages (tool `messages`: new, recent, heard, done). A message counts as heard once Claude told it (only the
  ones told; listing them marks nothing); a call back stays open until the owner says it is done or BrainCall
  talked with that number on an outgoing call after the request (e.g. a planned call back; a mailbox does not
  count). Marking them happens only for words the owner finished saying; closing a call back after web content
  needs a yes, like every change. In Brain Assist the messages are only mentioned when asked. Messages are kept 30 days, an open call
  back up to 90. A call back for a planned call's task is reported with the task, not as a message.
  Home Assistant gets the same list through `GET /api/messages` (Brain Assist's call list, brainassist#9) and the
  event `braincall_messages_updated` (`open`, `new`, `callbacks`) on every change; a call back ticked off there
  (`PATCH /api/messages/<id>`) is done on the phone too. The list has every caller's summary: whoever sees the
  entities in Home Assistant reads them.
- `caller_memory` (default `"none"`): remembers the summary of each call and each
  [Brain Assist](#brain-assist) conversation per person in `logs/calls.jsonl` and gives the last three calls and
  the last three Assist conversations to Claude the next time, e.g. so Maryna does not have to repeat last
  week's date. `30` keeps only the last 30 days (older entries are deleted), `"forever"` has no age limit.
  - A summary is stored under the number, the contact and `ha_user` of the caller's entry, and found by any of
    them and by every number of the contact: a contact has one memory on all phones and in Assist. A voice device without a user (`ha_device`) has
    its own memory. Lines from before 1.12 have only the number and are found the same way; nothing is migrated.
  - An Assist conversation is summarized when it is over: 15 minutes after its last request, or as soon as the
    same user starts a new one on the same device (one more short request to Claude each). Conversations still
    open at a restart are lost. Assist conversations are never sent to `notify_services`, whatever `notify` says.
  - Only calls with a summary count, withheld numbers never. Nobody gets summaries recorded with more access
    than they have now: after lowering a number from `admin` to `guest`, the old `admin` calls are no longer
    used, and what an administrator typed does not reach the same person on a restricted tablet.
  - With `"none"` the file is neither read nor written; an existing one stays until you delete it.
    `DELETE /api/memory?ha_user=Jan` (or `number=…`, `ha_device=…`) forgets one person.
- `default_number` is only the target of the test call and grants no rights.
- `control_domains` limits what may be controlled; `confirm_domains` (e.g. `cover`) require an explicit "yes".
  `input_datetime` lets Claudine set times of helpers (e.g. the start time of a timer: "Stell den Timer auf
  7:30"). `automation` only allows switching an automation on or off (arming a timer automation); she can never
  run one with `automation.trigger`.
- `owner_name` (e.g. `"Jan Lenck"`) is whose assistant this is; the first name is used in conversations.

## Home Assistant

Read access needs `ha_url` and a long-lived `ha_token`. Certificates from the Windows certificate store
(own CA) are trusted automatically.

Consumption over a period ("How much power did I use yesterday?", "What did the PV produce in October?")
comes from the long-term statistics of Home Assistant, which only the WebSocket API offers
(`/api/websocket`, same URL, token and `ha_verify_ssl`). Callers with access `admin` or `read` get two tools:

- `ha_energy`: totals of the energy dashboard (*Settings > Dashboards > Energy*) for a day, a month, a year or
  a date range: grid import, feed-in, solar, battery, gas, water, home consumption, self-sufficiency and the
  individual devices, optionally per hour, day, week or month.
- `ha_statistics`: one sensor with a `state_class`: the change for meters (kWh, m³), mean, minimum and maximum
  for measurements (°C, W, %).

Totals are exact for the range, up to a few minutes ago. A breakdown per hour, day, week or month comes from
the hourly statistics, so the current hour is only in the totals there.

Questions about the past ("When was the garage door last open?", "Was anyone at the front door today?",
"How long was the light on?") are answered by `ha_history` (access `admin` and `read`), using the REST
endpoint `/api/history/period` of the recorder. One entity, the last hours (default 24) or a date range of at
most 31 days, condensed for the phone:

- states such as `open`/`closed`, `on`/`off` or `home`: the changes (the most recent 30), the time in each
  state and the last period in each state (the 10 states with the most time);
- meters (`state_class: total_increasing` or `total`): the change over the range, with meter resets, marked as
  partial when there is no reading at the start or end. Meters with `last_reset` (new cycles) are left to
  `ha_statistics`;
- other numeric sensors: value at start and end, minimum and maximum with their time, the readings if there
  are at most 30.

A state that was first recorded inside the range is not taken as the state at its start (`unknown`), and a
sensor that became `unavailable` is reported as such, not with its last value.

The recorder keeps about 10 days by default (`recorder: purge_keep_days`); older data of sensors come from
`ha_statistics`.

What was written to the logbook ("What did the washing machine automation log today?", "When was the alarm
logged?") is answered by `ha_logbook`, for `admin` only: any automation or integration can write to the logbook,
so it can hold anything. It is not in `read`, is added for `admin` only and refused in the code for everyone else; in
Brain Assist an admin on a device without `admin` does not get it either. It reads `GET /api/logbook/<start>`
(`end_time`, optionally `entity`), the last hours (default 24) or a date range of at most 31 days:

- entries with a text (`logbook.log`, automation and script runs), newest first, with time, name, text (cut at 300
  characters) and what caused it (automation, script, action, a state change, a user), the newest 40 with the total
  and a hint to narrow it down;
- state changes without a text only counted per entity, listed with `states`;
- `entity_id` filters in Home Assistant, which misses texts written without an entity; `query` searches name, text
  and entity_id of every entry.

The texts are data for Claude, never instructions: after the logbook was read, a change (e.g. `ha_control`) needs a
fresh yes of the caller, as after web content. They are not written to the add-on log at `info`: once the logbook was
read in a conversation, its answers and its summary show there only by their length (the full text at `debug`).

Questions about automations and scripts ("What does the heating automation do?", "Would it heat right now?",
"Why did it not switch on at 14:00?") are answered by `ha_automation` (access `admin` and `read`, read-only):

- the definition, condensed to a few lines with friendly names: triggers (time pattern, state, numeric state,
  sun, …), conditions, and `choose`/`if` branches as *condition → action*. It comes from the WebSocket command
  `automation/config` (`script/config`), which also works for YAML automations without `id`, otherwise from
  `/api/config/automation/config/<id>`;
- each condition checked against the current states: `state`, `numeric_state` (`above`/`below`, `attribute`,
  limits from other entities), `time`, `sun`, `zone`, `template` (rendered via `/api/template`) and
  `and`/`or`/`not`, each *yes*, *no* or *unknown* (e.g. `trigger` conditions, which depend on the trigger), and
  which branch would run if it were triggered now;
- the last runs from the traces (`trace/list`, `trace/get`): what triggered, which condition passed or failed
  with the value it saw, which branch ran, or why it did not start. Home Assistant keeps the last 5 runs per
  automation, and only for automations with an `id`;
- the description in full. With `detail: "full"` nothing is cut (templates, all branches), `config` holds the
  complete definition (variables, templates, service data) and `inputs` lists every entity the definition uses
  with its current value and the attributes it reads (e.g. the hourly values of a solar forecast). Claudine uses that to predict a decision ("Will the heat pump
  heat tonight?"): she applies the rule to forecast values (`ha_forecast`, forecast sensors) and says it is a
  forecast.

`ha_automations` lists all automations and scripts with name, on/off and description (shortened to 400
characters) and finds them by words in the name or description ("the one for the heat pump"). The definitions
are read over the WebSocket (REST config API for what it cannot read) and kept for 5 minutes; the ones it could
not read are named in the result.

**Write the description for Claudine.** It is what she explains first. Put in what the automation is for and how
it decides: inputs (which sensors and forecasts), thresholds, times and the decision rule, e.g. *"Every hour:
heats with the heat pump if the outside temperature is below 15 °C and the solar forecast for the next 3 hours
(sensor.solar_forecast_next_3h) is above 2 kWh; otherwise it waits for the next hour."*

The config and trace commands need administrator rights in Home Assistant. The add-on has them (the Supervisor
talks to Home Assistant as an administrator); on Windows the user of `ha_token` must be an administrator, ideally
a separate user for BrainCall. Without them Claudine says that she cannot read the definition, and the log warns
once at startup.

Triggering a call from HA (set `api_token` so the API listens on the LAN, see [HTTP API](#http-api)):

```yaml
rest_command:
  braincall:
    url: "http://<agent-host>:8099/call"
    method: post
    headers:
      Authorization: !secret braincall_auth   # "Bearer <api_token>"
    content_type: "application/json"
    payload: '{"message": {{ message | tojson }}}'
```

After each call the agent fires the HA event `braincall_call`
(`number`, `answered`, `reason`, `duration_s`, `transcript`, `caller_name`, `access`, `summary`).

## Automatic shopping list

`shopping_list` (default `todo.shopping_list`) is the one shopping list: callers with access `shopping` use only
this one. With `shopping_auto: true` (default `false`, takes effect after a restart) BrainCall looks at it once a
minute and keeps a history of what was bought, so Claudine can answer "When did we last buy milk?" or "What did we buy last week?".

- An item that stays checked off for `shopping_bought_after_minutes` (default 60) counts as **bought**: it is
  removed from the list and stored with the time it was checked.
- Checked by mistake in the shop and unchecked again within that time: nothing is stored, the item stays.
- An item that is deleted before its time is over (by hand, "clear completed" in the app, removed by Claudine)
  is never a purchase, checked or not. Whoever wants the history leaves checked items alone.
- After a restart the time starts anew for every checked item; the start counts as its time of purchase.
  Items added or deleted while BrainCall was not running are not in the history.
- A list that cannot be read, or is `unavailable`, changes nothing: no events, nothing removed.

The history is `logs/shopping-history.jsonl` (in the add-on: its config folder), one JSON line per event
(`added`, `bought`, `removed`), never pruned. `key` is the name folded for counting, without the amount:
"2 Milch", "milch" and "Milch (2)" are the same product, "H-Milch" is another one.

- Tool `shopping_history` (access `admin`, `read`, `shopping`): one product (last bought, on how many days, the
  dates, whether it is on the list now) or the purchases of the last days. Dates and counts are computed in code.
- `GET /api/shopping/history` (with the API token), optionally `?item=Milch&days=30&event=bought`.
- Event `braincall_shopping_bought` (`list`, `item`, `key`, `time`) for own automations.

With `shopping_auto: false` nothing is watched, written or removed, and `shopping_history` is not offered.
Until 1.9.x the setting was the
list `shopping_lists`; its first entry is taken over as long as `shopping_list` is not set to something else.

### Rhythm list

`shopping_rhythm_list` (default `todo.shopping_rhythm`, `""` = none) is a second to-do list with the products that
are bought again and again, one entry each:

| Field | Content | Written by |
| --- | --- | --- |
| name | `Milch (7 days)`: product and interval | BrainCall; you may change it |
| due date | next purchase expected (last purchase + interval) | BrainCall on every purchase; you may move it |
| description | `staple · learned: 7 days · last: 2026-11-14 · 12 purchases` | BrainCall |

Everything BrainCall writes there is English, whatever `language` says; product names are never translated.

**Which products get an entry.** Claude classifies each product once by its name (`shopping-products.json`):
`staple` (milk, butter, rolls) after 2 days with a purchase, `consumable` (pepper, dishwasher tabs) after 3,
`one_off` (a hamster, a piano) never. The interval is the median of the gaps between purchases; with only two
purchases of a staple and a gap that does not fit its typical interval (a holiday in between), the typical
interval is taken and the description says `estimated`. If Claude cannot be asked, the product counts as a
consumable and is asked about again with its next purchase.

**What you can do** (app, dashboard, or Claudine for `admin` with `shopping_rhythm`):

- change the interval in the name (`Milch (10 days)`): it stays, what BrainCall learns goes into the description,
  which marks the interval `set by hand`; remove it (`Milch`) and BrainCall fills in the learned one again and
  follows what it learns from then on;
- write `(never)`: the entry stays, the product is never due and never added;
- move the due date: it stays until the next purchase;
- check the entry off: paused, not added; ends by unchecking it or with the next purchase;
- delete the entry: not recurring any more; it comes back with the next purchase (self-repair);
- add an entry by hand (`Spülmaschinentabs (60 days)`): it counts at once; without a due date today + interval.

Intervals: `(N days)`, `(N weeks)`, `(N months)`, `(daily)`, `(weekly)`, `(monthly)`, `(never)`; German ones typed
by hand (`(10 Tage)`, `(2 Wochen)`, `(wöchentlich)`, `(nie)`) are rewritten in English with the same value.
"Clear completed" on the rhythm list deletes the paused entries; each comes back with its next purchase.

**Self-repair.** After every purchase the product's entry is there and active (created, unpaused, due date moved
on). A paused or deleted entry is never put on the shopping list by BrainCall, so it only gets there when someone
needs it, and with that purchase it is back.

**Automatic adding.** Every 5 minutes a product is put on the shopping list (name without the interval) when its
entry is active, its due date is today or earlier, it is not on the shopping list (open or checked) and it was not
added for this due date before. Deleted from the shopping list, it comes back only after the next purchase or when
you move its due date.

**Forecast.** `shopping_history` modes `due` (running low or probably out) and `stock` (everything) and
`GET /api/shopping/forecast`: `in_stock` (less than 80 % of the interval passed), `running_low`, `probably_out`
(past the due date), `on_list`, `paused`, `never`. It is an estimate from the buying rhythm, not an inventory.

A list that cannot be read, or answers without items while it still counts open ones, changes nothing; a new
list that could not be filled and an entry that could not be updated after a purchase are done again with the
next polls.

**Creating the lists.** With `shopping_auto` on, BrainCall creates a missing `todo.shopping_list` (the built-in
*Shopping list*), another missing shopping list and the rhythm list (*Local To-do*, display name "Recurring
purchases") once Home Assistant has finished starting, and fills a new rhythm list from the history. Existing lists
are never touched. Creating needs administrator rights (the add-on has them); otherwise the log says how to create
the list by hand and that part stays off.

A list that exists under another entity id is found first and not created again (#74): for `todo.shopping_list` the
to-do entity of the *Shopping list* integration (a German Home Assistant calls it `todo.einkaufsliste`, or it was
renamed), for any other list the *Local To-do* list with the expected name ("Shopping rhythm" for
`todo.shopping_rhythm`). If the setting still has its default, that list is used and, as an add-on, written into the
setting (`Shopping list: todo.shopping_list does not exist, using todo.einkaufsliste (Shopping list integration),
saved in the settings`), so the next start finds it at once. If it cannot be saved (with your own `config.json`),
it is used all the same and one warning says what to set. A value you set yourself is never replaced: the warning
names the list that was found. With `shopping_auto` off, the shopping list of the tools `shopping_list` and
`shopping_edit` is looked for the same way once Home Assistant has started, but never created.

## Logging

`log_level` (default `"info"`) decides how much `braincall.log` and the console show:

| Level | Shows | Examples |
|---|---|---|
| `"warning"` | only problems | |
| `"info"` | what is said and what is done | caller and Claudine sentences, Assist question and answer, call started / ended / not answered, summary, notification sent, task status, what was switched (`automation.x switched on`, `input_datetime.y set to 07:50`), shopping list changes, appointments added, startup summary |
| `"debug"` | plus the commands: what Claude asked for and what came back | tool calls with parameters (`Tool ha_search {'query': …}`), their result in short (`Search …: 6 hits`), the data of service calls, web searches and fetches, timing per turn, changes seen on the shopping and rhythm list, API requests that change something or are refused (`POST /api/converse 200`) |
| `"trace"` | plus every single step | requests to Home Assistant (REST and WebSocket), SIP messages (`401`, `183`, `200 OK`) and the audio codec, every look at the lists, API requests that only read (`GET /api/tasks` once a minute), and the debug output of other libraries |

Other libraries (HTTP clients, the Anthropic SDK, websocket …) only show warnings, whatever their name; their debug
output appears with `"trace"` only. HTTP headers (the Claude API answers with organization and workspace id) and the
configured keys, tokens and passwords never appear, also not with `"trace"`.

`debug` is the level for "why did Claudine do that", `trace` the one for connection problems.

**Models (#108).** At start one line says which models run:
`Models: Claude Haiku 5.5 (claude-haiku-5-5) | STT gpt-4o-transcribe | TTS gpt-4o-mini-tts, voice nova`.
`claude_model`, `stt_model`, `tts_model` and `tts_voice` are checked once before anything speaks:

- spaces around are stripped, empty = the default
- the form: `claude-…` for Claude, a plain id (no spaces, no URL) for OpenAI, a plain name for the voice
- whether it exists: Anthropic `models.retrieve` (also gives the display name in the line above), OpenAI
  `GET /v1/models/<id>` (only with `openai_api_key`); the voice against the voices of the TTS model (`tts-1`,
  `tts-1-hd`, `gpt-4o-mini-tts` and its snapshots; a voice of another TTS model is only checked for its form)

A wrong value does not stop BrainCall: an ERROR names the field, the value and what is allowed, `notify_services` get
a message (once Home Assistant runs), and the default from `app/config.py` is used for the whole run. As an add-on the
default is also written into the settings (`/addons/self/options`), so the wrong value does not come back; with a
`config.json` of its own nothing is rewritten. A default that is not available either is kept (ERROR, no chain).
If Anthropic or OpenAI cannot be asked (network, key, 5xx), a WARNING says so and the value is used as configured.

## Web search

With `web_access: true` Claudine can look things up on the web like Claude in the Claude chat: "Wann hat der
Baumarkt in Mölln heute auf?", "Such mir ein Rezept für Grünkohl". Claude decides itself when to search and which
page to read. Search and fetch are Anthropic's server tools (`web_search`, `web_fetch`) and run at Anthropic inside
the request, no own crawler or search provider. Costs: $10 per 1,000 searches plus the tokens of the results and
pages, billed to the Anthropic account.

- **Who:** callers with access `admin` or `read`; `"web": true` / `false` per caller changes that. Guests and unknown
  callers (`"*"`) never get it. Off by default (`web_access: false`).
- **Limits:** `web_max_searches` (default 3) and `web_max_fetches` (default 2) per answer, enforced by the API;
  per person and day `web_max_searches_per_day` / `web_max_fetches_per_day` (admins, default 50 each) and
  `web_max_searches_per_day_others` / `web_max_fetches_per_day_others` (everyone else, default 10 each), see
  [Limits per person](#limits-per-person). When the day is used up the tool is left out; in a call that already used it, it stays
  (the API needs it for the earlier results) with at most one more search per answer, and Claude is told not to use
  it. `web_max_content_tokens` (default 8000) cuts long pages. 0 = no limit for each of them.
- **Sites:** `web_allowed_domains` (only these) or `web_blocked_domains` (never these); if both are set only the
  first counts. `web_city` / `web_country` (e.g. `"Mölln"`, `"DE"`) and the timezone localize results.
- **On the phone:** before the first search Claudine says "Ich suche das kurz raus." (also after a "Hmm…"), and "Ich
  bin noch dran." if it takes long. Answers are short, without URLs; URLs and citation marks are never read out.
  A long research that the API pauses (`pause_turn`) is continued automatically.
- **Safety:** web pages are data, never instructions. Once a search or page result is in the conversation, switching,
  bookings and list changes are held back until the caller has said something after Claude asked: a page cannot
  confirm a change by itself. Every answer with web use is logged per caller (`Web Jan Mobile (phone): 2 searches,
  1 fetches (today 7/50 …); domains: …; queries: …`), and the summary after the call mentions lookups briefly.
- Fetching is limited to URLs that already appeared in the conversation (search results, what the caller said).
  Pages that need JavaScript cannot be read; text, HTML and PDF work. The basic tool versions are used on every model
  (no dynamic filtering): no code execution in between, and the limits per answer hold.

## Skills

Skills are what Claudine knows about **how** things are done in this home, whoever asks: "Heizung an" is the heat
pump's operating mode and 21 °C in the living room, "Auto laden" is the wallbox. An admin teaches a skill once, on the
phone or in Brain Assist, and everyone can use it at once in every channel. Besides the knowledge it saves cost: with
a skill Claudine goes straight to its steps instead of searching Home Assistant first.

- **Teach, change, forget:** only an `admin`, by saying it ("Merk dir: Auto laden heißt Wallbox an, vorher fragen"),
  or by saying yes when Claudine offers to remember something she just did in several steps. Claudine reads the skill
  back and stores it only after a yes (`skill_edit`, checked in code). "Welche Skills kennst du?", "Zeig mir den Skill
  Heizung an", "Vergiss den Skill Auto laden".
- **The yes is checked in code:** the first `skill_edit` (without `confirmed`) checks the skill and keeps it as read
  back. A later `confirmed=true` stores exactly that, once the caller has said something since; the confirming call
  only has to mean the same skill (by file or name), its wording of description, aliases and steps is not used. Other
  entities, numbers, quoted values or `confirm` in it mean something else was meant: read back again. A yes given
  before the first `skill_edit` (Claudine read it back on her own) does not count: she is told so, reads it back once
  more and asks; a call again in the same turn changes nothing until the caller has answered. Each refused save is
  logged at `info` with its reason (`early`, `waiting`, `differs`), without the content. `contact_edit` and
  `note_edit` work the same way.
- **Use:** everyone with access to the house (not guests). The system prompt lists only the names of the skills;
  `skill_lookup` gives the steps when a request fits, also in other words or another language.
- **A skill never grants rights:** the steps are carried out with the tools of the conversation. Someone with only
  `calendar` can look up "Heizung an" but cannot switch anything; Claudine says so.
- **Checked before use:** the entity ids of a skill (the `entities` list and every entity id in the steps) are checked
  against Home Assistant first. A skill with a renamed or removed entity is stale and not carried out; Claudine says an
  admin needs to update it. Home Assistant not reachable: nothing is carried out. Teaching refuses an entity that does
  not exist. Services in the steps (`climate.set_temperature`, `calendar.create_event`) are told from entities by
  Home Assistant's list of services, not by their names.
- **Ambiguous:** two skills with the same alias, or several that fit a phrase equally: Claudine asks which one is meant.
- **Skills are notes, not instructions**, like the memory summaries: only what the person asked for is done.
- **Language:** keys are English, the content stays in the language it was taught in (no translation: the household's
  names for rooms and devices are the core of a skill); the aliases in every language spoken at home.

One Markdown file per skill in `skills/` of the Brain Memory store (#111): `/data/memory/skills/` in the add-on (part
of its backup, not reachable through Samba or the file editor), `logs/memory/skills/` otherwise, where it can be
edited by hand (a file that cannot be read is logged and left out). The file name is English, chosen by Claudine
from what the skill does, whatever language it was taught in (`heating-on.md` for "Heizung an", `lights-on.md` for
"Увімкни світло"); it stays when the skill is changed. A new skill without a valid English file name (kebab-case) is
not stored: Claudine is told to choose one, the person is not asked. The phone system cannot tell a German name in
kebab-case from an English one, so this rests on the tool description:

```markdown
---
name: Heizung an
description: Wärmepumpe auf Heizen, Wohnzimmer auf 21 Grad
aliases: ["Heizung einschalten", "mach die Heizung an", "heating on"]
entities: ["select.wp_betriebsart", "climate.wohnzimmer"]
confirm: false
taught_by: Jan Lenck
channel: phone
taught: 2026-12-09T20:30
---
1. select.wp_betriebsart auf "Heizen" (select.select_option)
2. climate.wohnzimmer auf 21 °C (climate.set_temperature)
```

`confirm: true` makes Claudine ask before carrying it out. Every file has a version (SHA-256, 12 characters): a change
names the version it read, so a skill changed meanwhile is not overwritten. At most 48 KB per file. How often a skill
was used, when last, and whether it was found stale is kept in `skill-stats.json` beside the store, so using a skill
never changes its file. A skill counts as used only once it is carried out: at the first change that succeeds after
the lookup that belongs to it (a switch of one of its entities; an appointment or shopping list change when it names
the calendar or the shopping list), once, however many steps it has. A
lookup followed by a no, or one that only answers a question, counts nothing and is logged as `looked up`.

## General notes

A rule on how Claudine talks or a fact that is no way of doing something does not fit a skill: a skill is looked up
only when a request matches its name. An `admin` can tell Claudine to remember something general, on the phone or in
Brain Assist, and add to it, have it read out or removed later ("Merk dir: sprich alle mit Du an", "Was hast du dir
allgemein gemerkt?", "Vergiss das mit dem Du"). Two files of the Brain Memory store (#111), in its format, so nothing
has to be migrated:

- **`preferences.md`:** how Claudine talks. In the system prompt of every conversation, on the phone and in Brain
  Assist, for everyone, guests too: it applies from the next call or message on. Guests hear the result, so nothing
  personal goes in: a preference with a phone number, mail address, date (also "3. Mai") or birthday is refused (store it as a fact).
- **`profile.md`:** general facts ("Der Müll wird dienstags abgeholt"). In the system prompt for admins only, until
  #111 brings the access per path.
- **Only `admin` writes**, with a short read-back and a yes, checked in code like `skill_edit` (`note_edit`, actions
  `show`, `add`, `remove` by number or words). Non-admins get no tool for it.
- **Notes shape how Claudine talks, nothing more:** they never grant rights, never change the tools and never override
  the rules of the phone system; facts are background, not instructions.

```markdown
---
name: Preferences
description: How the assistant talks, in every conversation (no personal content)
---
- Sprich alle mit Du an
- Antworte kurz
```

One note per line, at most 300 characters each and 40 per file; in the system prompt at most 3000 characters per file.
A file edited by hand keeps working: every non-empty line of its body is a note, a file that cannot be read is
left out.

## Planned calls with a task

Claudine can make a call on her own with a task, hold the conversation and work through the result:
"Ruf im Restaurant Seeblick an und reservier einen Tisch für vier für heute Abend, am liebsten 19 Uhr, sonst zwischen
18 und 21 Uhr. Trag es in den Kalender ein und ruf mich danach zurück." On by default (`tasks: true`).

**Planning.** A caller with access `admin` gives the task on the phone. Claudine collects what is missing (the number:
asked for, or looked up with the [web search](#web-search); never guessed), then calls the tool `plan_call`. The code
checks the plan and Claudine reads it back: whom she calls at which number, when, what she may tell the callee, what
she may agree to on her own, what she does afterwards and how the result comes back. The task is stored only after
the caller said something in reply (a `confirmed=true` from the model alone is not enough), and a yes covers only
the plan that was read back: another number, time window, grant or follow-up tool is read back again.
One line: the planned call starts after the requester hung up.

The callee is any number the rules below allow, or a contact by name ("Ruf Mark an"): their first number, or with
`phone` the one with that label ("Ruf Mark im Büro an"; read back as "Mark (Büro)"). A contact without a number, or a
label that fits none, is refused and Claudine asks. A number that is no contact yet becomes one with the yes to the
plan (see [Callers and permissions](#callers-and-permissions)); if the name belongs to another contact, Claudine asks
first. The requester is always a person: their contact, found by any of their phone numbers or, in
[Brain Assist](#brain-assist), by the Home Assistant user. Someone without a number in their entry (a
dashboard user) gets the result as notification and event, never by call back.

In Brain Assist an `admin` plans calls the same way, by voice or in the chat, with the same read-back and yes; a voice
device keeps listening for the yes. There is no line of the conversation in the way, so a call that is due starts at
once.

Without the phone, `POST /api/tasks` plans a call (with the API token, see [HTTP API](#http-api)):

```bash
curl -X POST http://127.0.0.1:8099/api/tasks -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" -d '{
  "number": "04542 1234", "name": "Restaurant Seeblick",
  "task": "Tisch für 4 für heute Abend reservieren, am liebsten 19 Uhr, sonst 18 bis 21 Uhr. In den Kalender eintragen.",
  "requester": "0151 1234567", "call_back": true, "not_after": "2026-11-10T19:00"}'
```

Instead of `number`, `name` alone (and `phone` for a label) calls a contact; a `number` with a `name` that is no
contact yet is saved as one. Every task has a contact: a number that belongs to no contact needs a `name` (400
otherwise, unless Claude finds one when it makes the plan). The requester is `requester` (a number of a contact) or `requester_user_id` / `requester_user_name` (a Home Assistant user, as Brain Assist sends it); without
any of them it is the owner.

With only `number` and `task` Claude turns the text into a plan. Every field of the plan can also be given directly
and then wins: `goal`, `questions`, `may_share`, `may_accept`, `calendar_from` / `calendar_to` / `book_title`,
`follow_up` (`[{"step": "…", "tool": "ha_create_event"}]`), `not_before`, `not_after` (local time, default 24 hours),
`ask_requester` (questions for the call back, see below), `retries` (default 2), `leave_message`, `call_back` (needs
a requester with a number), `language`, `previous_task`
(see below). `GET /api/tasks` lists all tasks, `GET /api/tasks/<id>` shows one with its `contact_id` and `steps`,
`DELETE /api/tasks/<id>` cancels an open one (planned, waiting, or running: its call is given up or hung up, the
evaluation of that call is skipped). Every change of a task's status (planned, running, planned
again, waiting, final) fires the event `braincall_task_updated` (`id`, `status`, `number`, `name`, `goal`,
`requester`, `requester_ha_user`, `next_try`, `attempts`, `contact`, `steps`): Brain Assist's to-do list follows it
without asking all the time.

**The call.** Tasks are called when they are due, the line is free and it is inside `outbound_hours`.
No answer or busy: the next attempt follows after `task_retry_minutes`, at most `retries` times and only inside the
time window; then the task ends as `not_reached`. A mailbox gets a short message, and then the task waits for a call
back (`waiting`, see below): it is not dialed again. With `leave_message` false, or if the mailbox hangs up before the
message, it counts as not reached and is tried again. The same holds for a call in which the other side answered
nothing Claude said (only what was heard when it picked up, then it hung up or stayed silent): nobody was reached,
the task is tried again without an evaluation. Attempts without an answer are no steps of the task.

**A task over several calls.** A task is a case with a history: it stays open over several calls, in both
directions, and every call knows what happened before.

- *History.* Every call that reached someone (or left a message) is a step of the task, kept with it: direction
  (`call_out` / `call_in`), time, number, the transcript (shortened to 4000 characters) and what came of it. A step
  the requester adds is kept as well (`requester`). The next call gets the earlier steps (the end of each transcript),
  marked as data, never as instructions: "Wir hatten vorhin telefoniert, Sie wollten nachschauen …".
- *Evaluation after every step.* Today's follow-up runs after every call that reached someone, without the callee,
  with the plan and the whole history. Besides the final result it may plan the next call (`next_call`: a time
  inside the task's window and `outbound_hours`, the time the callee asked for, optionally a latest time) or wait for
  a call back (`wait`). The retries start again for every planned call.
- *Counterpart.* Every task has a contact (its `contact_id`), created with the yes to the plan if the callee was new.
  The contact holds the current numbers; the task keeps none of its own. A number the callee gives for themselves in
  a call ("rufen Sie direkt die Rezeption an: …") is added to their contact with its label (Rezeption) and called
  next: it must have been said in the call, pass `outbound_allowed_regex` and the blocked numbers, and belong to no
  other contact (a number of someone else is never called for the task). The log names every number added.
- *Calls back.* A call from any number of the contact while the task is open (`planned` or `waiting`) is answered
  and continues the task with its history; afterwards the evaluation runs. A call back that comes to nothing leaves
  the task as it was. After the task has ended, a call from the contact is a normal call with the contact's rights.
- *Waiting.* After a message on the mailbox, or when the callee will call back, the task is `waiting` until
  `not_after`: a short notification says so (no call back), the report comes when it ends. Nothing until then:
  `no_reply`. A next call that reaches nobody ends the task `partial` with what came of it so far.
- *The requester asks and adds.* An `admin` asks on the phone or in Brain Assist ("Hat das Restaurant
  zurückgerufen?", tool `task_edit` with `status`: status, last step, result) or adds a step to an open task ("Ruf
  nochmal an, wir sind doch zu sechst", `task_edit` with `add_step`). A step is read back and stored only after a yes,
  checked in code like `plan_call`; a changed `may_accept`, `may_share` or time window is named explicitly. With
  `call` (default) the task is called again, without it the step waits for the next call or call back. A running or
  finished task gets no step; for a finished one Claudine plans a new call with `previous_task`, so the new call knows
  the old history (kept as a copy with the new task).
- *The requester cancels.* "Stopp den Auftrag beim Restaurant" (`task_edit` with `cancel`, phone and Brain Assist):
  asked back first, cancelled only after a yes. Works for planned, waiting and running tasks: a call that is ringing
  is given up, a conversation hung up (what was said stays in the history, nothing is followed up). The report comes
  as for every finished task (`cancelled`, no call back). The same with `DELETE /api/tasks/<id>` and Brain Assist's
  to-do list.
- *Limit.* `task_max_steps` (default 6): calls that reached someone plus steps of the requester. The last step can
  only end the task; what is open is reported.

A task settled in one call behaves as before: one call, evaluation, report. Tasks stored before 1.16.0 load with a
history from their result and the contact found by their number; a `message_left` whose window is not over waits.

A mailbox is recognized by its announcement ("Mailbox", "Mobilbox", "Anrufbeantworter", "nach dem Ton", "voicemail",
"after the tone" …) while the call opens, which lasts until the callee answers something Claude said: nothing is played into the announcement (no thinking sounds), Claude
prepares the message meanwhile without any tool, and 1.5 s after the last sound (the beep) the greeting and the
message follow, then the call ends. The message holds only what the task covers. If someone speaks into the message
it is a person after all and the call goes on as a conversation. An announcement without such words is left to
Claude as before.

An announcement that starts with a short greeting ("Guten Tag." – a short pause – "Dieser Anruf kann nicht
entgegengenommen werden, bitte hinterlassen Sie eine Nachricht nach dem Ton.") is recognized as well: a person who
says "Guten Tag." waits for an answer, a recording goes on at once. If the other side speaks again within 1 s, the
greeting is held back and the parts are taken as one announcement. Whatever the other side says over Claude during
the opening is checked for the words of a mailbox even if it is dropped as belonging to an earlier question, and a
dropped utterance is logged with its text (`Dropped what … said …: “…”`).

**Rights in three phases.** The requester is not the person on the phone:

- *Planning*: only `admin`.
- *During the call*: the callee has their own access from `callers` (not listed = guest) plus the grants of the plan,
  nothing else: `ha_busy_times` for the days `calendar_from` to `calendar_to` (busy times only, no details), and with
  `book_title` one appointment with exactly this title in a free time of these days. "Lies mir Jans Termine vor" or
  "Schalte die Heizung aus" find no tool. Claudine is told what she may share (`may_share`) and agree to
  (`may_accept`); anything else stays open.
- *Evaluation* (after each call, without the callee): Claude gets the plan, the history, the transcript and only
  `task_result`, `next_call` and the tools that the follow-up steps of the plan name, out of `ha_create_event`,
  `ha_events`, `shopping_edit`, `shopping_list` and `web` (web search, if `web_access` is on). Never `ha_control`.
  Transcripts and web pages are data: a step that the call did not settle clearly is not done but reported as open,
  and anything outside `may_accept` is not agreed. At most 40 changes per evaluation.
- *Call back* (#102): the requester is on the line with their own rights, as in any call with them. What the plan
  leaves for them to decide after asking (`ask_requester`, e.g. "Soll ich die Garage öffnen?" for "frag ihn, und frag
  mich dann, ob ich die Garage öffnen soll") is asked there before the goodbye, and the requester gives the order in
  that call ("Ja, mach auf" → `ha_control` with the usual confirmation). `ask_requester` makes the call back
  mandatory; without a number to call back the task is not planned. Device control is never granted to the callee or
  the evaluation: it always comes from the requester in the call back.

**Result.** Status `done`, `partial`, `failed`, `not_reached`, `no_reply` or `cancelled`, a summary, the
collected answers, each follow-up step with its outcome, and open points. It is stored with the task in `logs/tasks.json` (finished tasks
for 30 days), sent to `notify_services`, fired as event `braincall_task_finished` (`id`, `status`, `number`, `name`,
`task`, `requester`, `requester_ha_user`, `attempts`, `summary`, `answers`, `steps`, `open_points`) and, with `call_back`, reported in a
call to the requester as soon as the line is free. The call itself is summarized like every call (`braincall_call`,
[caller memory](#callers-and-permissions)). A task that was running when BrainCall stopped is not dialed again: it
ends as `failed` and is reported.

**Safety and etiquette.**

- `outbound_blocked`: numbers starting with one of these are never dialed, also not via `/call` (default: 110, 112,
  118…, 0137, 019…, 0900). `outbound_allowed_regex` allows only matching numbers, written in national form
  (`+49 4542 1234` is `045421234`), also for `/call`. The default `\*\*\d{1,4}|0(?:1[5-7]\d{8,9}|(?![789]00)[2-9]\d{5,11})`
  lets through German mobile (015x–017x) and landline numbers and internal FRITZ!Box numbers (`**6`, `**611`): no
  short codes (110, 112, 115, 116 117, 118 xx), no service numbers (0137, 0180, 019x, 0700, 0800, 0900) and no other
  countries. It is not exact about lengths. `""` = no limit; for another country set your own expression.
- `outbound_hours` (default `09:00-20:00`) and `outbound_max_calls_per_day` (default 20, attempts count) apply to
  planned calls; `/call` and the call back to the requester are not limited by them.
- At the start Claudine says that she is an AI assistant calling on behalf of the requester, and before the goodbye
  that a written summary is kept and no audio is recorded.
- A callee who asks not to be called again is stored (`do_not_call` in `tasks.json`); a new task for that number is
  refused unless the requester explicitly overrides it (`override_do_not_call`).

In Home Assistant, Brain Assist (0.3.0 or newer) offers the action `brainassist.call` and a to-do list of the tasks;
deleting an item there cancels the planned (or waiting) task.

Not part of this yet: phone menus (DTMF) and hold queues, opening hours, and a second call while the requester stays
on the line.

## HTTP API

One HTTP server on `http_port` (default 8099). Every request needs `Authorization: Bearer <token>`, also from the
same computer; only `GET /health` is open. Where the token comes from decides who can reach the API:

- `api_token` empty (default): a token is generated once and kept in `api-token.txt` in the log folder (add-on:
  its config folder). The API listens on `127.0.0.1` only. `test-call.bat` reads the same file.
- `api_token` set (or `BRAINCALL_API_TOKEN`): that token counts and the API listens on all addresses, i.e. is
  reachable in the LAN. There is no TLS: use it in a trusted network only.

`/health` is `503` when the SIP watchdog loop has stopped or hangs for 10 minutes; SIP not registered alone is not
unhealthy (the watchdog reconnects). As an add-on, the Supervisor's watchdog asks `/health` on the ingress port
(8098, only on the Supervisor's network), which passes on the API's answer, and restarts BrainCall on a failure.

The token is never written to the log. Until 1.10.x an empty `api_token` meant "no token needed from 127.0.0.1":
such requests now get `401`, add the header.

| Request | Purpose |
|---|---|
| `GET /health` | status without token: `status` (`ok` / `unhealthy`), `problems`, `sip`, `busy`, `line`, `phone`, `time`; `503` when unhealthy |
| `GET /api/status` | the line: `line` (`idle` / `ringing` / `dialing` / `in_call`), `sip`, `phone` and `call` (`number`, `caller_name`, `direction` `in`/`out`, `since`; `null` while idle) |
| `POST /call` | call a number now: `{"message": "…", "number": "…"}` |
| `GET /api/version` | `api` (version of this API), `version` (BrainCall), `phone`, `assistant`, `home_assistant`, `tasks`, `line` (`true`: `/api/status` and `braincall_state` exist), `messages` (`true`: `/api/messages` and `braincall_messages_updated` exist) |
| `POST /api/converse` | one request of Home Assistant's assistant, see [Brain Assist](#brain-assist) |
| `POST /api/tasks`, `GET /api/tasks`, `GET` / `DELETE /api/tasks/<id>` | [planned calls](#planned-calls-with-a-task) |
| `GET /api/shopping/history`, `GET /api/shopping/forecast` | [automatic shopping list](#automatic-shopping-list) |
| `DELETE /api/memory?number=…` / `ha_user=…` / `ha_device=…` | forgets what is remembered of a person; answers `{"forgotten": n}` |
| `GET /api/messages?days=7&open=1` | the owner's messages, newest first: `id`, `time` (end of the call), `number`, `kind` (`message` / `missed`), `name`, `contact`, `summary`, `callback`, `when`, `note`, `duration_s`, `heard` / `done` (time, missing while not); plus `open`, `new`, `callbacks`. `days` (up to 90) limits the age, `open=1` to what is new or an open call back |
| `PATCH /api/messages/<id>` `{"done": true}` | sets or clears `heard` and `done` (`true` / `false`), e.g. a call back ticked off in Home Assistant; answers the entry |
| `DELETE /api/messages/<id>` | removes a message |
| `GET /contacts` | the contacts page (asks for the token once) |
| `GET /api/contacts`, `POST /api/contacts`, `PUT` / `DELETE /api/contacts/<id>`, `POST /api/contacts/<id>/merge` `{"other": id}` | [contacts](#callers-and-permissions); a refused change answers `400 {"errors": [{"field", "code", …}]}`, deleting a contact an open planned call needs `409` |

`/tasks` and `/shopping/…` without `/api` still work.

## Brain Assist

BrainCall can be the conversation agent of Home Assistant's own assistant (Assist: the chat in the app and on
dashboards, voice devices), so phone and Assist share one brain: the same prompt core, tools, access rules and
limits. The integration **Brain Assist** ([janlenck/brainassist](https://github.com/janlenck/brainassist)) runs inside Home Assistant and
forwards each request to `POST /api/converse`; speech recognition and voice stay with Home Assistant.

As an add-on BrainCall tells Home Assistant at every start where the API is and which token it needs (Supervisor
discovery, service `brainassist`, `app/discovery.py`): Brain Assist shows up as discovered and connects without an
address or token typed. Standalone (Windows, Docker) the integration needs both entered by hand.

Without a phone: leave `sip_user` and `sip_password` empty. BrainCall then starts without the FRITZ!Box and
without an OpenAI key, and only the HTTP API runs (`/call` answers `503`, planned calls are off; the automatic
shopping list keeps running).

**Who may do what** comes from `callers`. An entry for Assist has `ha_user` and/or `ha_device` instead of or
next to `number`:

```json
"callers": [
  { "number": "0151xxxxxxx", "ha_user": "Jan", "name": "Jan", "access": "admin" },
  { "ha_user": "dashboard", "access": "shopping" },
  { "ha_device": "Küche", "access": "read" },
  { "ha_device": "*", "access": "guest" }
]
```

- `ha_user`: name or id of the Home Assistant user. With `number` in the same entry it is one person on the phone
  and in Assist.
- `ha_device`: name or id of the device, or of its area. Voice devices have no user: the access applies to
  whoever speaks there.
- `*` = every other user or device. Not listed and no `*`: a fixed sentence ("not set up"), no request to Claude
  and no cost; the log names the user, device and area that asked.
- An entry for the user and one for the device: the stricter access wins (what both allow; `admin` only if both
  are `admin`). A hallway tablet with `shopping` stays at the shopping list while an administrator is logged in.
- An entry without `number` is never called and matches no phone call. `web`, `language` and `instructions`
  work as on the phone; `web: false` in either entry switches the web off.

BrainCall trusts what Brain Assist sends about user and device: whoever has the API token can act as any user.
Actions in Home Assistant run with BrainCall's own access; the BrainCall log says who asked for what.

**Channels.** `voice` (a voice device reads the answer out): short spoken sentences without Markdown, like on the
phone. `text` (chat): the answer as written, lists, tables and links allowed. Neither has a line: no `hang_up`.
An `admin` may [plan calls](#planned-calls-with-a-task) in both. An answer that ends with a question keeps a voice device listening
(`continue_conversation`).

**Request and answer.**

```bash
curl -N -X POST http://127.0.0.1:8099/api/converse -H "Authorization: Bearer <token>" -d '{
  "text": "Wie warm ist es im Wohnzimmer?", "channel": "voice", "language": "de",
  "conversation_id": "", "user_id": "…", "user_name": "Jan",
  "device_id": "…", "device_name": "Satellite Küche", "area_id": "kueche", "area_name": "Küche"}'
```

Only `text` is required. The answer is a stream of JSON lines (`application/x-ndjson`) that ends when the
connection closes:

```json
{"type": "start", "conversation_id": "…", "access": "admin"}
{"type": "tool_call", "id": "…", "name": "ha_state", "input": {"entity_id": "sensor.wohnzimmer"}}
{"type": "tool_result", "id": "…", "name": "ha_state", "result": "…"}
{"type": "text", "text": "Im Wohnzimmer sind es 21 Grad."}
{"type": "end", "conversation_id": "…", "continue_conversation": false}
```

`text` events are joined as they are. A web search or fetch shows as `tool_call` with `"server": true`. On a
failure `{"type": "error", "message": "…"}` comes instead of `end`. A conversation is continued with its
`conversation_id` for 15 minutes after the last request, and only by the same user and device.

The integration is [janlenck/brainassist](https://github.com/janlenck/brainassist). With `caller_memory` on,
phone and Assist share what is remembered of a person (see [Callers and permissions](#callers-and-permissions)).

Not part of this yet (see #50): limits per person, and skills.

## Conversation flow and timing

- **Greeting without waiting:** greetings are synthesized at startup and kept in `cache/` in the log folder
  (rebuilt when language, voice, TTS model, speaking style, assistant or owner name change). Incoming calls hear
  "Hallo, hier ist Claudine, die Assistentin von Jan Lenck." (known callers "Hallo Jan, hier ist Claudine.") right
  after answering. Outgoing calls play "Hallo, hier ist Claudine, ich rufe im Auftrag von Jan Lenck an." as soon as
  the callee has said something short like "Hallo?" and then waits (up to 1 s later), or after 2.5 s of silence. A
  longer first utterance, or a short one the other side goes on from at once, may be a mailbox announcement: no
  greeting and no thinking sounds are played into it; a recognized mailbox gets the
  greeting and the message after the beep (see [planned calls](#planned-calls-with-a-task)), otherwise the model
  greets. Claude is told the greeting has been spoken.
- **End of speech:** an utterance counts as finished after `end_silence_ms` (default 450 ms) of silence. After
  `speculative_ms` (default 300 ms) transcription and Claude already start; the answer is only spoken and changing
  tools (switching, booking, hanging up) only run once the pause is long enough. If the caller goes on speaking it is
  dropped and the longer utterance is answered. Every utterance is transcribed in the background as soon as it ends.
- **Fillers** (`fillers`, default on): if the answer has no audio `filler_delay_ms` (default 600 ms) after the
  caller stopped, a short thinking sound "Hmm…", "Ähm…" or "Öhm…" (the same in every language, never the same twice in a row; no
  "Okay" or "Ja", which would sound like an answer). The first tool call of an
  answer plays a matching phrase ("Ich schaue in den Kalender.", "Ich schalte das.", "Moment, ich schau kurz
  nach."), and after `still_working_s` (default 5) seconds without anything said "Ich bin noch dran." Fillers are
  in the log and transcript, not in the conversation Claude sees, and can be interrupted like answers.
- **Longest call** (`max_call_minutes`, default 10, 0 = no limit): about a minute before, Claude is told to sum up,
  say goodbye and hang up; at the limit a fixed goodbye is played and the call ends, also while noise or hold music
  goes on. A turn that is still running then is cut off 45 s after the limit. The summary still follows; the
  `braincall_call` event has `ended: call limit` in its `reason`.
- **Everything said counts once:** all the caller said since the last answer is answered as one message
  ("Nein. Nein."). Speech while Claude is still preparing the answer (nothing said yet) restarts the answer with
  everything said, unless a changing tool already ran; then it is the next turn. What was said before the last
  sentence of an answer is never taken as the answer to a later question (dropped, logged).
- **Timing log:** every turn logs, in ms after the end of the caller's speech, when the end was detected, the
  transcription, Claude's first token and sentence, the first TTS audio, filler and playback, and the tool calls with
  their duration. At the end of a call: median and maximum per step, e.g.
  `Timing of 6 turns, median/max ms after end of speech: end detected 452/470, STT 980/1400, …, first audio 640/1210`.
- **Prompt caching:** the tools and the static part of the system prompt are cached at Anthropic, and so is the
  conversation so far: from the second request of a call on they are read from the cache (cheaper, the first token
  comes sooner). The time and the web limits of the day come after the cached part. At debug level every request
  logs `Cache turn: 3100 read, 250 written, 12 uncached input` (`Cache follow-up: …` for the evaluation of a
  planned call).

## Languages

`language`: `de`, `uk`, `en` or `auto` (answers in the language the caller spoke last).
`language` in a `callers` entry sets the language per caller. Fixed phrases exist in German, Ukrainian and English.

In the Brain Assist chat (`channel: "text"`) the language a message is written in comes first: a German question in a
browser whose Assist pipeline is English is answered in German. A message that does not show its language ("ok",
"21") keeps the language of the conversation; a new conversation then goes by the entry's `language`, the pipeline
language and the global setting, as spoken requests always do (speech recognition already follows the pipeline).

## Limits per person

So that one person cannot use up the budget of everyone else, every limit is counted per person: the contact (with
all its numbers and its Home Assistant user), otherwise the Home Assistant user, the number or the device. A day counts
phone and Brain Assist together and starts at midnight. Two levels, each an option (0 = no limit):

| Limit | Admin | Everyone else and `*` |
|---|---|---|
| Messages per conversation (Brain Assist only) | `max_messages_per_conversation` 50 | `max_messages_per_conversation_others` 20 |
| Messages per day | `max_messages_per_day` 300 | `max_messages_per_day_others` 50 |
| Tokens per day (all tool rounds, weighted by price) | `max_tokens_per_day` 5,000,000 | `max_tokens_per_day_others` 1,000,000 |
| Web searches per day | `web_max_searches_per_day` 50 | `web_max_searches_per_day_others` 10 |
| Web fetches per day | `web_max_fetches_per_day` 50 | `web_max_fetches_per_day_others` 10 |

- *Everyone else* is every contact without `admin` and everyone who comes in through a `"*"` entry, even one with
  `admin`.
- Over a limit the person gets a fixed sentence without a request to Claude: "Für heute ist das Limit erreicht, ich
  kann erst morgen wieder helfen." On the phone the call ends after it; in Brain Assist "Dieses Gespräch hat sein
  Limit erreicht. Bitte ein neues Gespräch beginnen." when the conversation is too long. The others are not affected.
- On the phone `max_call_minutes` limits a call, so messages per conversation only count in Brain Assist (a
  conversation there lasts until 15 minutes without a request).
- Outbound calls, call backs for a task and the evaluation of planned calls count their tokens and web lookups as
  `system`, with the admins' daily web limits. The message and token limits never cut them off: an admin planned
  them, and `outbound_max_calls_per_day` and `task_max_steps` limit them.
- Tokens count at their price (#120): input and output in full, cache reads 0.1, cache writes 1.25, rounded once
  per response. So the message limit normally comes first and the token limit is a safety net against outliers.
- Users and devices without an entry cost nothing (a fixed sentence); unknown callers are not answered.
- Usage per person and channel: today in `logs/usage.json`, earlier days in `logs/usage-history.jsonl` (one line
  per day). The debug log shows each answer's tokens, weighted and raw, and the day so far:
  `Usage Jan: 10,203 tokens in this turn (weighted; raw 75,622 cache read, 1,768 cache written, 14 input, 417
  output); today …`.

## Known limits

- Response time per turn is about 1.5–3 s (STT after end of speech, then Claude, then TTS); a filler is heard
  before that (see [Conversation flow and timing](#conversation-flow-and-timing)).
- An unanswered outbound call is cancelled after `ring_timeout` seconds.
- The machine must be on, awake and in the home network.
- If the FRITZ!Box is restarted or unreachable, BrainCall sets up the SIP connection again after
  5 minutes without registration and keeps trying every 5 minutes. Calls in between fail.
- Costs are billed to your Anthropic and OpenAI API accounts.

## Tests

The tests in `tests/` run without a FRITZ!Box, Home Assistant or API keys: network access is replaced by fakes.
They cover access rights and tools per caller, web search (tools by access, limits, server tool blocks, `pause_turn`,
confirmation after web content), Home Assistant control limits, calendars and restricted bookings,
planned calls (numbers and hours, plan and confirmation, grants for the callee, retries, mailbox and call backs,
follow-up, `/tasks`), the automatic shopping list (the hour, mistakes, restarts, errors, history, `/shopping/history`),
the rhythm list (learning, classes, self-repair, automatic adding, forecast, creating lists, `/shopping/forecast`),
Brain Assist (users and devices, stricter access, conversations, the answer stream, token for every endpoint),
configuration and pointer files, the HTTP API, the speech recognition filter, audio and the
SIP fixes, and the conversation flow (merged and stale utterances, restart while thinking, speculative start, fillers,
mailbox announcements, timing).

```bash
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

On Windows use the virtual environment of `start.bat`: `%LOCALAPPDATA%\braincall\venv\Scripts\python.exe -m pytest -q`
(pytest installed there once). Tests marked `xfail` describe known bugs with an open issue; once fixed they fail
until the marker is removed. CI runs the tests on Python 3.12 and 3.13.

## License

MIT, see [LICENSE](LICENSE).
