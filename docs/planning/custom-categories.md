# Plan: Categories people type themselves

| | |
|---|---|
| **Status** | Built 2026-12-23, with the three open questions at their defaults. See What shipped |
| **Asked for by** | Adrian, 2026-12-23, after adding a snow blower and finding no category for it |
| **For** | Household admins (add and edit appliances); household members (search and read) |
| **Depends on** | Nothing. Builds on the main plan, [appliance-binder.md](appliance-binder.md) |

## The problem

The category is a fixed list of 22 keys in `const.py` (`CATEGORIES`), shown as a dropdown in the Settings form and in the panel's form. Anything not on the list goes under Tool, Electronics or Other, which is where a snow blower, a generator, a pressure washer, a sump pump or a bike end up today. Adding a key for each one means a release for every request, and the list never ends.

What the category does today, checked in the code on 2026-12-23:

- **Picks the suggested maintenance tasks.** `SUGGESTED_TASKS` in `const.py` is keyed by category; the panel reads `suggested_tasks[a.category]` and shows nothing for a key that has no entry (`panel.ts:1191`).
- **Is a search term** in the panel. The search matches the stored key, so "air conditioner" with a space does not match `air_conditioner` (`panel.ts:974`). That is a pre-existing wart.
- **Stands in for a missing photo** on the list's cards and for a missing model line on the dashboard card, through `CATEGORY_LABELS` (`panel.ts:1298`, `card.ts:201`).
- **Is written to exports** in `appliance.json` and `binder.json` (`files.py:404`).
- **Is validated** in two places: the Settings form offers a `SelectSelector` over the list (`config_flow.py:166`), and the panel's commands refuse anything else with `probatio.In(CATEGORIES)` (`manage.py:63`, tested with "yacht" in `test_manage.py:188`).

It does **not** pick an icon. Nothing in `icons.json`, `devices.py` or the frontend maps a category to an icon; devices have no icon and the entities' icons are fixed per entity. The README's field table says the category "decides the icon", which is wrong today and should be corrected whatever happens to this plan.

The category is stored as a plain string in the subentry data (`models.py:159`), so no stored data has to change.

## Goals

1. A person can type a category that is not on the list, in the Settings form and in the panel's form, and it is shown as typed everywhere a category is shown.
2. A typed category that is really one of the built-in ones ("Dishwasher", "dishwasher", "air conditioner") becomes that built-in category, so its suggested tasks and translations still apply.
3. Two appliances given the same typed category end up with the same spelling, so search finds both and an eventual grouping would not split them.
4. Nothing changes for the built-in categories or for existing data.

Non-goals:

- A category manager: icons, per-category suggested tasks, renaming a category across appliances, deleting one. That is the larger version discussed on 2026-12-23 and deferred until people ask for it.
- Translating typed categories. They are the user's own words.
- Grouping the list by category. The list groups by area; a typed category changes nothing there.

## Options

### Option A: Keep adding built-in categories

Add snow blower, generator, pressure washer and so on as keys with labels and suggested tasks. Cheap per category, and each one gets suggestions. Rejected as the only path: every request becomes a release, the dropdown grows past what a phone can scroll, and the long tail (a kiln, a sewing machine, a hot tub) never gets covered. Still worth doing for the handful that obviously belong, since a built-in category brings suggested tasks a typed one cannot.

### Option B: Free text with the list as suggestions (recommended)

The category field keeps the dropdown and also accepts typed text. The server maps typed text to a built-in key when it matches one, reuses the spelling of a typed category already in use, and otherwise stores the text as typed. The display code shows the label for a key and the text for anything else. Smallest change that removes the dead end, and it leaves every built-in behaviour alone.

### Option C: A category manager

New storage, commands, a panel section with an icon picker and per-category suggested tasks, deletion rules. A week, for a benefit nobody has asked for yet. Deferred; Option B does not get in its way, since a typed category can later be promoted to a managed one.

**Recommendation: Option B**, plus the two or three obviously missing built-ins as a separate small change.

## Proposed design

### What people see

**Settings form (add and edit appliance).** The Category dropdown gains the ability to type. Home Assistant's select selector does this itself with `custom_value: true`: the list opens as before, and typing something not on it keeps the typed text. A typed value is saved as typed, after the server's cleaning described below.

**Panel form.** The category control becomes a text field with the list attached as suggestions (`<input list>` with a `<datalist>`), so one control covers both picking and typing, on desktop and on phones. The datalist holds the built-in labels and every typed category already in use in the binder, so the second snow blower is picked, not retyped. On edit, the field shows the label for a built-in key and the text for a typed category.

```
Category
[ Snow blower                        ▾ ]
   Dishwasher
   Refrigerator
   ...
   Other
   Snow blower          (already in use)
```

**Everywhere a category is shown** (the list card's placeholder when there is no photo, the dashboard card's fallback line, search), a built-in key shows its label and a typed category shows its text.

**Suggested tasks.** A typed category has none. The Maintenance section already shows no suggestions in that case; no "no suggestions" message is added, since the absence says it.

**Search** matches the label of a built-in category as well as its key, so "air conditioner" finds air conditioners. Typed categories match their text.

### Data and code

- `const.py`: unchanged list. Add `CATEGORY_LABELS` (key to English label) so the server can match typed labels; today the labels live only in `strings.json` and `labels.ts`. One source for the three is a nice-to-have; at minimum a test checks the three agree.
- `validation.py`: a `clean_category(text, in_use)` step inside `clean_appliance_input`. Strip, collapse inner whitespace, refuse control characters and newlines, cap at 60 characters (the error says so). Empty or missing means `other`, as today. Then: match case-insensitively against the built-in keys and labels and return the key; else match case-insensitively against the typed categories already in use and return that spelling; else return the text as typed. `in_use` comes from the runtime's appliances.
- `manage.py`: `FIELD_SCHEMA` for the category becomes a bounded text instead of `probatio.In(CATEGORIES)`; the cleaning step does the rest. The error message for a bad category is a new `invalid_category` entry in the same messages table as `invalid_website`.
- `config_flow.py`: the `SelectSelector` gets `custom_value=True`. The flow already runs the same cleaning code as the panel (`validate_input`), so a typed value in Settings is cleaned the same way. Reconfigure must show a typed category as the current value; the select selector shows a custom value as text, which is what we want.
- `websocket.py`: the `config` message gains `categories_in_use`, the sorted list of typed categories across the binder, for the panel's datalist.
- `frontend-src/src/labels.ts`: `categoryLabel(key)` returning the label or the key itself. Replace the three direct `CATEGORY_LABELS[...]` lookups with it. `appliance-form.ts`: the datalist control. `panel.ts`: search over the label.
- `strings.json`: the new error message. The selector's option labels are unchanged.
- `files.py`: unchanged; the stored string is exported as is.
- README: the field table row for Category says the list is a suggestion and anything can be typed, and the wrong claim about the icon goes.

Migration: none. Existing values are built-in keys and remain valid. A binder edited by this version and then opened by an older version would show a typed category as an unknown select value in the Settings form and refuse to save it from the panel; that is the usual cost of a downgrade and is not guarded against.

## Security and privacy

- The typed category is user text shown in the panel and the card. Both render through Lit templates, which escape text, as every other free-text field (name, notes) already does. No raw HTML anywhere.
- It is written to `appliance.json` and `binder.json` in exports as a JSON string, like the name.
- It is not an entity attribute and not in diagnostics, so no redaction question.
- Length and character limits stop the field being used as a dumping ground; 60 characters is more than any appliance kind needs.
- Who may set it: the same people who may edit the appliance, under the existing admin-only option.

## Risks

Checked in the code on 2026-12-23.

- **Two spellings of one typed category.** "snow blower" and "Snow Blower" would be two categories in search and in any future grouping. Covered by goal 3: the server reuses the spelling in use. The remaining gap is a typo ("Snow blwoer"), which is the user's to fix with an edit, as with any text field.
- **A typed category shadows a built-in one.** "Dishwasher" typed in the panel must become the `dishwasher` key, or that appliance loses its suggestions and its translation. Covered by matching keys and labels case-insensitively; a test covers key, label, mixed case and a label with the underscore replaced by a space.
- **The datalist's spelling is the label, the stored value is the key.** The panel sends what the field holds (a label or free text) and the server maps it, so the form never needs to know keys. A test sends "Range or cooktop" and expects `range`.
- **Old panel bundle, new server, or the reverse.** The bundles are built and committed together and the panel URL is keyed on the bundle hash, so a mismatch lasts only until the page is reloaded after an update. The server tolerates both the key and the label from the form, so an old bundle keeps working.
- **The 'yacht' test** (`test_manage.py:188`) asserts an unknown category is refused. It becomes a test that "yacht" is accepted and stored as "yacht", and a new refusal test uses a 61-character string and a string with a newline.
- Not affected: devices and entities (the category is not on them), the calendars, notifications, storage figures, file handling, the options flow, the blueprint.

Related plans: none open. The main plan's "What shipped" gets a pointer to this one when it is built.

## Open questions

1. **Reuse the spelling already in use when a typed category matches one case-insensitively?** Adrian. Default: yes.
2. **Show a typed category as entered, or in sentence case?** Adrian. Default: as entered. Sentence case would turn "AC" into "Ac".
3. **Add snow blower, generator and pressure washer as built-in categories at the same time, with suggested tasks?** Adrian. Default: yes, in the same change, since they are the cases that started this and a built-in brings suggestions. Suggested tasks: snow blower "Change oil" 365, "Replace spark plug" 365, "Stabilise fuel before storage" 365; generator "Run for 20 minutes" 30, "Change oil" 365; pressure washer "Change pump oil" 365, "Winterise" 365.

## Done when

- [x] In the Settings add form, typing "Snow blower" in Category and saving stores `Snow blower`; the edit form shows it as the current value.
- [x] In the panel's add form, typing "Snow blower" stores `Snow blower`; the appliance's list card shows "Snow blower" in place of a photo, and the dashboard card's fallback line shows it when there is no manufacturer or model.
- [x] Typing "dishwasher", "Dishwasher" or "DISHWASHER" in either form stores the key `dishwasher`, and the Maintenance section still offers the dishwasher suggestions.
- [x] Typing "Range or cooktop" or "air conditioner" (with a space) stores `range` and `air_conditioner`.
- [x] With one appliance stored as `Snow blower`, typing "snow blower" on a second appliance stores `Snow blower` (Q1), and the panel's datalist lists "Snow blower" once.
- [x] A 61-character category and a category containing a newline are refused with the `invalid_category` message in both forms; whitespace around a category is stripped and inner runs of spaces collapsed.
- [x] An empty category stores `other`, as today.
- [x] Searching "air conditioner" in the panel finds an appliance whose category is `air_conditioner`; searching "snow" finds the snow blower.
- [x] A Maintenance section of an appliance with a typed category shows no suggestions and no error.
- [x] `appliance.json` in an archive carries the typed category as a string.
- [x] A test asserts that `CATEGORY_LABELS` in `const.py`, the `selector.category.options` in `strings.json` and the labels in `labels.ts` have the same keys and labels.
- [x] The README's Category row describes typing a category and no longer says the category decides an icon.
- [x] Existing tests pass unchanged apart from the "yacht" refusal, which becomes an acceptance.
- [x] (Q3) Snow blower, Generator and Pressure washer are built-in categories with the listed suggested tasks, in `const.py`, `strings.json` and `labels.ts`, and the README's list.

## Rough size

About a day: the server cleaning and its tests are small; most of the time is the panel's form control, the search change, the browser check on desktop and at phone width, and the README. Q3 adds an hour.

## Sources

- `custom_components/appliance_binder/const.py`, `validation.py`, `manage.py`, `config_flow.py`, `websocket.py`, `files.py`, `strings.json`; `frontend-src/src/labels.ts`, `appliance-form.ts`, `panel.ts`, `card.ts`; `tests/test_manage.py`. Read 2026-12-23.
- Home Assistant's select selector supports `custom_value` (`homeassistant/helpers/selector.py` in the installed 2026.12.3, `SelectSelectorConfig.custom_value`).

## What shipped

**2026-12-23.** Option B with the defaults for all three open questions. The server side is `clean_category` in `validation.py`: strip, collapse spaces, map a built-in key or English name (any case, spaces or underscores) to its key, reuse the spelling of a typed category already in use, else keep the text; `validate_input` refuses over 60 characters or control characters with the new `invalid_category` message. The English names moved into `CATEGORY_LABELS` in `const.py`, and `tests/test_categories.py` checks that `strings.json` and `labels.ts` carry the same list. The Settings form's select takes typed values (`custom_value`), the panel's form is a text field with a datalist of the built-in names and the typed categories in use (`categories_in_use` in the config message), and the panel's search and placeholders, and the card's fallback line, show a typed category as typed. Snow blower, generator and pressure washer are built in with suggested tasks. The README's category row no longer claims the category decides an icon.

Checked in Chrome against the local instance at desktop and phone width: "Leaf blower" typed in the panel is stored as typed, shown on the list card and found by searching "leaf", shown again in the edit form, and offered in the datalist; "leaf blower" on a second appliance stored "Leaf blower". Tests: 128 in Python (typed categories through the panel and the Settings form, refusals, the label agreement, `clean_category`), 13 in Vitest.

Not checked: the datalist on iOS Safari and in the Companion apps. If it does not open there, typing still works; only the suggestions are lost.
