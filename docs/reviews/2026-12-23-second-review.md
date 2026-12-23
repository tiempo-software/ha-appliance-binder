# Second review: Appliance Binder, 2026-12-23

Scope: `main` at 4621da1, the six commits after the first review (fef58b3 to 4621da1): appliance changes applied in place, device-page delete, area sync, file rename, the website field, the warranties calendar, the Help link, the panel's toolbar and cards or rows, the repair issue, the sturdier index and sniff, and the frontend tests. Read in full: `__init__.py`, `devices.py`, `runtime.py`, `manage.py`, `validation.py`, `websocket.py`, `http.py`, `files.py`, `calendar.py`, `entity.py`, `date.py`, `button.py`, `due_notifications.py`, `store.py`, `config_flow.py`, `sensor.py`, `image.py`, `binary_sensor.py`, `strings.json`, the blueprint, the workflows, and every file under `frontend-src/src`. The first review's report and the plan's two "Review fixes" entries were read first so that this pass checks the fixes rather than repeating the findings.

Checks run before judging anything:

| Check | Result |
|---|---|
| `ruff check`, `ruff format --check` | clean, 43 files |
| `mypy` | no issues in 22 source files |
| `pytest --cov` | 124 passed, 96 % line coverage |
| `npm test` (Vitest) | 10 passed |
| `npm run build` then `git status` | bundles identical to the committed ones |
| Live Home Assistant 2026.12.3 (`scripts/dev_ha.sh`), Chrome | panel list and page, PDF viewer, rename, dashboard card in a sections view, device page, 390 px width, light and dark theme |

Where a finding says "probe", a throwaway script was run against the code or the live instance; the repository was not changed by the review. The README changes Adrian asked for the same day (phase note removed, screenshots, feature coverage) were made alongside this review and are listed under D.

Severity: **blocker** before the first release; **should fix** before or soon after; **nice to have** when convenient.

## A. Correctness

### Confirmed

**A1. Fine. In-place appliance changes.** Traced the double-run question: `manage.py` calls `async_apply_appliance_changes` itself, and core's `_async_save_and_notify` (`config_entries.py:2898`) schedules the update listener as a separate task, so the explicit call runs first, `sync_appliances` claims the diff synchronously, and the listener's run finds nothing. `test_edits_leave_other_appliances_alone` pins the point of the change. Device-page delete: core's `_async_remove_device` (`components/config/device_registry.py:276`) checks whether the device still exists after the hook, so removing the subentry inside the hook is safe. The area sync cannot loop: a mirrored subentry change re-enters `_update_device` with the same `area_id`, and the device registry does not fire an event for a no-op update.

**A2. Should fix. The export and the per-appliance ZIP leave out the website and the area.**
`files.py` `appliance_metadata` writes name, category, manufacturer, model, model id, serial number, purchase date and price, retailer, warranty months and end, and notes. The two fields added since (website) or that a user would expect in their own records (area) are missing. The README sells the export as "for your own records". Fix: add `"website": appliance.website` and `"area": <area name>` (pass the name in, since `files.py` has no `hass`), and assert both keys in `test_export`.

**A3. Nice to have. A website with a port is refused.**
`validation.py` `_HAS_SCHEME` matches `www.example.com:8080/support`, so no `https://` is added and `is_web_url` then rejects it with "Enter a web address". Probe: `clean_appliance_input({"website": "www.example.com:8080/support"})` returns the value unchanged and `validate_input` reports `invalid_website`. Rare for a maker's page, but the message tells the user to do what they did. Fix: treat the text as having a scheme only when the part before the colon contains no dot (`^[a-zA-Z][a-zA-Z0-9+-]*:`), or prefix `https://` whenever `urlsplit(value).netloc` is empty and the value does not start with `http:`, `https:`, `mailto:` or `javascript:` territory, that is, any scheme followed by `//`.

**A4. Nice to have. The calendar event's `location` is an app path.**
`calendar.py` `event_for` and `warranty_event` set `location` to `/appliance-binder/<id>` so the blueprint can open the appliance from the reminder. Home Assistant's calendar card shows the location in the event dialog as it is, so a user who clicks an event sees a path. The blueprint needs it, so keep it, but the README's Entities section should say that the event's location holds the link the blueprint uses. (Added to the README with this review.)

### Observations, not the integration's fault

**A5. Entity ids created after the device was placed in an area carry the area name.** On the live instance, buttons added after the Dishwasher was moved into Kitchen came up as `button.kitchen_dishwasher_clean_the_filter_done`, while the sensors created at setup are `sensor.dishwasher_warranty_end`. The device's own name is still "Dishwasher". This looks like core behaviour in 2026.12 (the responsible code was not found in the time spent); the integration passes the same device info both times. Nothing in the README or the blueprint assumes an appliance entity id, so nothing to change; worth knowing before answering a user who asks why two entities of one device are named differently.

## B. Security

**B1. Fine.** The new surfaces were checked: the rename command requires write access, strips and bounds the name, and the stored name still passes through `safe_download_name` for downloads and archive entries, so a name of `../x` or a header-breaking string cannot reach disk or a header. The website is stored only when it is `http` or `https` with a host, is rendered as a link only when the browser parses it as `http(s)`, and opens with `noopener noreferrer`; `javascript:` and `mailto:` are refused (probe). The repair issue's placeholder is the storage path, shown to administrators only. The upload sniff now holds chunks until it has 32 bytes, with a three-chunk test. The device-page delete hook refuses the binder's own service device and any device without a subentry.

**B2. Nice to have, outside the repository.** The local dev instance's sample "Best Buy receipt" was a scanned work order with a private person's name, address, plate and VIN (the file lived under `.ha-config/media`, which git ignores). It was replaced with a generated PDF before the README screenshots were taken. Keep real documents out of fixtures and screenshots.

## C. Home Assistant best practices and Marketplace readiness

**C1. Fine.** Nothing from the first review regressed: manifest keys, categories, brand folder, `hacs.json`, README markers, release check, `PARALLEL_UPDATES`, translated exceptions and the new repair issue (`is_fixable=False`, translated title and description, cleared on success and on entry removal). Subentry changes no longer reload the entry; options changes do, which is what `OptionsFlow` without a listener of its own would do anyway. The warranties calendar is a second entity on the service device with its own translation key and icon.

**C2. Should fix. The dashboard card's default size truncates its own content.**
`card.ts` `getGridOptions` returns `columns: 6, rows: 2, min_columns: 4`. In a sections view with two columns the card takes half a section, and the screenshot taken for the README shows "Dishwash…", "Bosch SHP…", "Clean the filt…", "Warranty en…": every line cut. The card carries five lines of text next to a photo; at six grid columns there is room for about twelve characters. Fix: default to the full width (`columns: 12, min_columns: 6`) and keep `rows: 2`, or drop the photo column below `min_columns`. Fixed the same day: the default is now `columns: 12, rows: 3, min_columns: 6, min_rows: 3`, the card fills its cell, and the README screenshots were retaken. Two rows was also too short: at that height the cards overlapped each other.

**C3. Nice to have. Card preview in the picker is empty.** `getStubConfig` returns `appliance_id: ""`, so the card picker shows "Choose an appliance." Home Assistant allows an async `getStubConfig(hass)`; fetching the list and picking the first appliance gives a real preview.

## D. Documentation

Done with this review, at Adrian's request the same day:

- The phase status note at the top of the README is gone.
- Screenshots were added, light and dark, each pair through GitHub's `#gh-light-mode-only` and `#gh-dark-mode-only` fragments so GitHub shows the one matching the reader's theme and any other renderer shows both: the appliance list, the list as rows on a phone, an appliance's page, the PDF viewer, an appliance's device page, and the dashboard card. Files under `docs/screenshots/`, 3.1 MB in all.
- Feature coverage: the header search, the viewer's **Open in new tab** and **Download**, the photo viewer (full size, pixel size, rename, download), and the generated names in the media browser were added; everything else in the panel, the card, the entities, the actions and the options was already described and was re-checked against the code.

**D1. Not verified. How the Marketplace renders README images.** The Marketplace guides on contributors.home-assistant.io say nothing about images, relative paths or raw HTML (checked 2026-12-23: the integrations guide, the index, the validation and repository-structure references). The screenshots use relative paths, which GitHub resolves and which HACS's README rendering has always resolved against the repository. The phone screenshots use an `<img width="320">` tag so they are not shown at full column width; if the Marketplace strips HTML, those two images disappear and nothing else breaks. Check the listing once the repository is public and swap the tags for plain image lines if needed.

**D2. Fine.** Every option, entity, action, field and limitation in the README matches the code, including the new website row, the rename paragraph, the Help section, the Repairs entry, the warranties calendar and the removal section.

## E. Copy and UI

Checked against the LLM UI Smells gist: every new string in `strings.json` (the website hint, the repair issue, the abort reason), `messages.ts`, the rename dialog, the toolbar, the cards and rows, the Help link, the blueprint and the notification text, plus the new code comments. No emoji, no marketing voice, no implementation vocabulary in user text, no idle badges. Findings:

**E1. Should fix. On a phone the document rows show two letters of the name.**
At 390 px the row for "Operating instructions.pdf" reads "Op… Manual · 4 KB Download Rename Delete": the meta text and three buttons keep their width and the name, which is the row's purpose, gets the rest. Screenshot: `docs/screenshots/phone-dark.png` was taken on the list; the page was checked the same way. Fix in `panel.ts`: under `:host([narrow])`, let `.doc` wrap with the name on its own line (`flex-basis: 100%`) and the meta and actions on the next, or hide the meta on narrow screens as the rows already hide the status column.

**E2. Nice to have. A Delete button sits on every photo thumbnail all the time.**
A permanent destructive control on each image is furniture by the gist's rules. The photo viewer already has Rename and Download; move Delete there, or show the thumbnail button on hover and focus only (`@media (hover: hover)`) and keep it visible on touch screens.

**E3. Nice to have. Task rows on a phone give half the width to three text buttons.** "Done today · Edit · Remove" beside each task leaves the task name and its dates in a narrow column. Acceptable, but a single **Done today** button with Edit and Remove inside the edit form would read better on a phone.

**E4. Fine.** The calendar event description "Every 90 days. Last done 2026-12-23." uses an ISO date; calendar descriptions are plain text and the date is unambiguous.

## F. Tests

**F1. Fine.** The suite now drives the real paths the first review asked for: device-page delete while loaded and while not loaded, area edits reaching the device and device moves reaching the subentry, no state change on other appliances during an edit, notification cleanup, three-chunk streaming past a limit, the symlink check, the blueprint instantiated through the trigger validator, the repair issue, rename refusals and the warranty calendar.

**F2. Should fix, with A2.** `test_export` and `test_archive` should assert `website` and `area` in `appliance.json` once they are written.

**F3. Nice to have.** `devices.py` is at 89 %: `_update_device` when the device is missing (lines 187-188) and the filter branches of the area-sync listener are unexecuted. `websocket.py` is at 90 %: the "not running" answer from the writable helper, unknown file and unknown appliance on the sign commands, and the error branches of `ws_update_task` and `ws_log_task` (coverage lists lines 49, 68, 127, 157-162, 224, 273-275, 374, 399, 423, 428-430). Each is a two-line test.

## G. Maintainability

**G1. Fine.** `devices.py` gives the in-place logic one home, `validation.py` ends the flow import from `manage.py`, `format.ts` is shared, `entry_id` is gone from the config message, and the `Undefined` sentinel is Home Assistant's own.

**G2. Nice to have. `panel.ts` is 1,350 lines.** The list (toolbar, storage line, rows, grid) and the viewer overlays could be their own elements the way `ab-maintenance` and `ab-appliance-form` are, which would also give the list its own tests. Not urgent.

**G3. Nice to have.** `card.ts` hard-codes `PANEL_PATH = "/appliance-binder"` while the panel reads `panel.url_path`; both come from `PANEL_URL_PATH` in `const.py`, so they agree, but a rename would have to touch three places. Sending the path in the config message, or exporting it from one TypeScript constant used by both bundles, removes the duplication.

## Not yet verified

- The Companion apps on a phone (camera capture, the reminder blueprint, the Help link opening the browser) and Home Assistant OS specifics.
- The Marketplace listing: README rendering with the exclude markers and the screenshots (D1), and the HACS action, which only runs on a public repository.
  Checked later the same day on a real instance, after the repository went public: the exclude markers work, the HACS action passes, and the install needs no restart. The Marketplace showed both images of each light/dark pair, since the GitHub-only fragments mean nothing to it; the dark images are now kept to GitHub with exclude markers. It shows "icon not available" because it looks the icon up in the brands repository, not in the shipped brand folder.
- The card in the dashboard editor's picker and preview (C3); it was only placed through the dashboard config.

## The five to fix first

1. **C2.** Make the dashboard card full width by default so its lines are readable; retake `docs/screenshots/dashboard-card-*.png` afterwards.
2. **E1.** Wrap the document rows on narrow screens so the file name is readable on a phone.
3. **A2 with F2.** Write `website` and `area` into `appliance.json` in the export and the archive, with tests.
4. **E2.** Take the permanent Delete button off the photo thumbnails (move it into the photo viewer, or show it on hover and on touch screens only).
5. **A3.** Accept a website typed with a port and no scheme.

All five were fixed on 2026-12-23, after this review was written.
