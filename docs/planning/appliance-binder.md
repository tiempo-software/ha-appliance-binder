# Plan: Appliance Binder

| | |
|---|---|
| **Status** | Phases 1 to 5 built, 2026-12-22 to 2026-12-23. Apache-2.0 licensed. Ready to publish once the repository is public and a release is cut. See What shipped |
| **Asked for by** | Adrian, 2026-12-22 |
| **For** | Household admins (add and manage appliances); household members (look things up on phone or wall tablet); automations |
| **Depends on** | Nothing blocking. Open questions 2, 3, 7 to 11 use their defaults. Target platform: Home Assistant 2026.12 |

## The problem

The house has a few dozen appliances. Almost none are connected, so Home Assistant does not know they exist. Their manuals, receipts, serial numbers, warranty terms and maintenance intervals live in a drawer, in email, or nowhere.

What exists today, as checked on 2026-12-22:

- **Home Assistant 2026.12** ("Under cover", released 2026-12-02, latest point release 2026.12.3 on 2026-12-19) is the current release. Checked on the release blog and the full changelog.
- **Home Assistant has no PDF viewer.** The media browser does not render PDFs, and a PDF in an iframe does not render on Android (the Companion app's WebView has no PDF plugin) and shows only the first page on iOS Safari. Checked against the media_source docs; the mobile behaviour is well known but was not re-tested today.
- **The `www` folder is unauthenticated.** The media_source documentation states it plainly: files in `www` are available without a login, files in the media folder only to logged-in users.
- **The Home Assistant developer docs moved** to contributors.home-assistant.io (2026-10-16). Every old developers.home-assistant.io link redirects. Cited pages below use the new host.
- **Core no longer accepts new integrations** (contributor blog, 2026-12-01). New integrations are distributed through the Marketplace, which uses the HACS repository layout and `hacs.json`.
- **Prior art** (read on GitHub, 2026-12-22): HAventory (inventory with photo and PDF attachments, minimum HA 2026.12.2, Apache-2.0, items are not HA devices), Notice Facile (adds a manual link to existing device pages by brand and model, from an online library), Product Warranty (warranty expiry sensors and receipts), Homebox Plus (front end for a separate Homebox server). None makes a non-connected appliance a first-class device with its documents, warranty and maintenance together. HAventory is close enough that a half-hour trial is worth it before building; its item model (locations, quantities, check-outs) is a different shape from what was asked for here.

This repository is empty (no commits), so there is no existing code to protect or migrate.

## Goals

1. Each appliance is a Home Assistant **device** with manufacturer, model, model ID and serial number, assignable to an Area, with a link from its device page to its binder page.
2. Manuals, receipts, warranty documents and photos can be uploaded (including from the phone camera), stored locally, and viewed inside Home Assistant on desktop and in the Companion apps, with a good PDF experience.
3. Purchase date, warranty and maintenance schedules are entities, so automations and voice assistants can use them.
4. Everything is backed up with Home Assistant, is local-only, and needs no account or cloud.
5. The code follows the current Home Assistant integration best practices and runs on 2026.12 without deprecation warnings.

Non-goals (for now):

- Syncing files to a NAS or Google Drive as a feature of the integration. NAS is covered by Home Assistant's Network storage (mount it, point the binder at the folder). Google Drive is covered by Home Assistant's own backup agents, since the files are in the backup.
- Inventory features: quantities, locations tree, check-outs, consumables stock.
- Looking up manuals online. Notice Facile already does this and works on any device with a manufacturer and model, so it works on ours.
- Controlling anything. These appliances have no API.

The **storage overview** that was listed here as later work became phase 5 on 2026-12-23. See What shipped.

## Options

### Option A: Helpers and a dashboard, no code

Create `input_text`, `input_datetime` and template helpers per appliance, put PDFs in `www`, and build a Markdown dashboard. Smallest thing that works. Rejected: `www` is unauthenticated so manuals and receipts are exposed to anyone on the network, there is no device per appliance, no camera upload, no PDF viewer on mobile, and every new appliance is 20 minutes of clicking.

### Option B: Use HAventory and add what is missing

Install HAventory for documents and photos and write small template sensors for warranty. Cheap. Rejected as the primary path because its items are not Home Assistant devices, which is the heart of the ask, and because a third-party item model would constrain the maintenance and warranty design. Worth a trial to steal good ideas from (its upload limits and client-side photo downscaling are sensible).

### Option C: A custom integration with subentries, a sidebar panel and a bundled PDF viewer (recommended)

One config entry is the binder. Each appliance is a **config subentry**, Home Assistant's native mechanism for user-managed sub-items, which gives add, edit (reconfigure) and remove from the integration page with no custom UI. Each subentry creates one device and its entities. A small Lit panel provides the list, detail page, uploads, camera capture and the PDF.js viewer. Files are served through an authenticated view with short-lived signed URLs.

Trade-offs: the most work (a frontend build, PDF.js bundling, upload hardening, tests), but it is the only option that meets goals 1, 2 and 5. The subentry model keeps the custom UI to viewing and files; all data entry can start life in the standard Home Assistant forms.

**Recommendation: Option C**, built in phases so phase 1 is useful on its own.

## Proposed design

### What people see

**Adding an appliance.** In phase 1, from Settings, Devices & services, Appliance Binder, **Add appliance**. Home Assistant only lets admins open Settings, so in phase 2 the same form is also offered inside the panel, where any logged-in user can use it (decision 1). Both paths create the same subentry. The standard form:

```
Name            [Dishwasher                 ]
Category        [Dishwasher            v    ]   (select: fixed list + Other)
Manufacturer    [Bosch                      ]
Model           [SHPM88Z75N                 ]
Model ID        [                           ]   (optional)
Serial number   [                           ]   (optional)
Area            [Kitchen               v    ]   (area selector; becomes suggested area)
Purchase date   [2024-03-12                 ]   (date selector)
Purchase price  [        ]   Retailer [      ]  (optional)
Warranty        ( ) 12 months  ( ) 24  ( ) Custom end date [          ]
Notes           [                           ]   (multiline)
Manual (PDF)    [ Choose file ]                 (file selector, optional)
Photo           [ Choose file ]                 (file selector, optional)
                                   [ Submit ]
```

Submitting creates the subentry, the device and the entities. Later edits use **Reconfigure** on the subentry (admins) or **Edit** in the panel (any user, phase 2). **Delete** removes the device, the entities and the files immediately (decision 4). The confirmation dialog lists the files that will be deleted and offers **Download all** before confirming.

**Downloading.** Every document and photo has a **Download** action that fetches the file with `Content-Disposition: attachment` and its original filename. Each appliance has **Download all**, a ZIP of its files plus a `appliance.json` with its metadata. The binder has **Export binder**, a ZIP of every appliance (phase 2). Because the storage root is a media directory, the files are also reachable through Home Assistant's media browser and any file-sharing add-on (Samba, for example), which is a second way out if the panel is unavailable.

**Anyone, looking something up.** Sidebar entry **Appliance Binder**:

```
+------------------+------------------------------------------+
| Search [       ] |  Dishwasher             [Edit] [Delete]  |
|                  |  Bosch SHPM88Z75N   Serial 12345...      |
| Kitchen          |  Kitchen                                 |
|  Dishwasher      |  Bought 2024-03-12  Warranty to 2026-03  |
|  Oven            |                                          |
|  Fridge          |  Documents                               |
| Basement         |   Manual (PDF)   Receipt (PDF)  [Upload] |
|  Furnace  Due    |  Photos                   [Download all] |
|  Water heater    |   [photo] [photo]        [Take picture]  |
|                  |                                          |
|                  |  Maintenance                             |
|                  |   Clean filter   every 30 d   due in 4 d |
|                  |   Descale        every 180 d  due in 61 d|
|                  |   [Log maintenance]                      |
+------------------+------------------------------------------+
```

"Due" next to Furnace is the only marker in the list, and it appears only when a task is overdue or due within 7 days. Nothing else in the list carries a badge.

Tapping a PDF opens the viewer in the panel (PDF.js: page navigation, zoom, search, outline) with "Open in new tab" and "Download" as fallbacks. Tapping a photo opens a lightbox. On the Companion app, "Take picture" opens the camera via a file input with `capture="environment"`.

**Device page.** Settings, Devices, Dishwasher shows manufacturer, model, serial number, the entities below, and a **Visit** button that deep-links to the panel (`configuration_url` = `homeassistant://appliance-binder/<subentry_id>`, the form the device registry docs give for pages inside Home Assistant).

**UI copy and visual rules.** The panel and card follow the "LLM UI Smells" guide Adrian pointed to (https://gist.github.com/birep/bb865b2799d3f86d55fde62d7911afbb, read 2026-12-22). In practice: copy names the user's task, not the implementation ("Upload manual", never "Stored locally for privacy"); no emoji in controls, headings or entity names; no decorative labels above headings; status markers only for exceptional, dynamic state (maintenance due, warranty ending within 30 days, upload failed), never for normal state; no gradients, blur or animation except a progress indicator during an upload; layout separated by spacing and type size, not nested cards; theming through Home Assistant's CSS variables so the panel matches the user's theme; icons from Material Design Icons, which Home Assistant already ships. Entity names and translation strings follow the same rules. The "Done when" list includes a copy audit against this guide.

**Maintenance tasks.** Recurring care tasks per appliance: HVAC and furnace filter changes, cleaning refrigerator condenser coils, descaling a coffee maker or water heater, cleaning the dryer vent, a dishwasher cleaning cycle, replacing a water filter, flushing the water heater, washing range hood filters. A task is a name, an interval in days, and the date it was last done; the next due date is derived from those. Each appliance category ships a few suggested tasks with typical intervals that the user can accept, change or ignore (a furnace suggests "Replace filter, every 90 days"; a refrigerator suggests "Clean condenser coils, every 180 days").

**Automations.** A calendar `calendar.appliance_binder_maintenance` carries every task's next due date. A shipped blueprint notifies when something is due in N days, with the appliance name and a link to its binder page.

### Data and code

Repository layout (HACS and Marketplace rules: one integration, under `custom_components/<domain>/`, `hacs.json` at the root):

```
custom_components/appliance_binder/
  __init__.py          async_setup (register actions), async_setup_entry, unload, migrate,
                       async_remove_config_entry_device
  manifest.json        domain, name, codeowners, config_flow, documentation, iot_class
                       "calculated", integration_type "hub", issue_tracker, requirements,
                       single_config_entry true, version, categories (Marketplace)
  config_flow.py       ConfigFlow (user step, single entry) + ApplianceSubentryFlow
                       (user, reconfigure). probatio schemas, step_id on every form.
  const.py, models.py  domain, categories, document types, dataclasses
  store.py             Store-based metadata (versioned); file index; maintenance tasks
  files.py             upload validation (magic bytes), image processing, path safety,
                       storage root resolution, deletion
  http.py              HomeAssistantView: GET /api/appliance_binder/files/{file_id}
                       (requires_auth, accepts signed paths), POST .../upload (admin)
  websocket.py         list/get appliance, list files, sign_url, log_maintenance,
                       add/remove maintenance task
  coordinator.py       recomputes derived values (warranty days left, next due)
                       once a day and on change
  entity.py            base entity: has_entity_name, translation_key, DeviceInfo from subentry
  sensor.py            warranty_end (DATE), warranty_days_left (diagnostic),
                       next_maintenance (TIMESTAMP), age (DURATION, disabled by default);
                       binder-level: appliance_count, warranties_expiring_30d
  binary_sensor.py     under_warranty
  date.py              purchase_date (CONFIG category, settable)
  image.py             primary photo (ImageEntity, authenticated proxy)
  button.py            log_maintenance (one per task, created dynamically)
  calendar.py          maintenance calendar on the binder service device
  diagnostics.py       redacts serial_number, purchase_price, file names
  services.yaml, strings.json, translations/en.json, icons.json
  frontend/            built panel JS + PDF.js assets (committed build output)
frontend-src/          Lit + TypeScript source, Vite config
blueprints/            maintenance_due_notification.yaml
tests/                 pytest-homeassistant-custom-component
hacs.json, pyproject.toml, .github/workflows (hassfest, HACS action, pytest, mypy, ruff)
```

**Devices.** The config entry registers one service device (`entry_type=DeviceEntryType.SERVICE`) for binder-wide entities. Each subentry registers one appliance device via `DeviceInfo(identifiers={(DOMAIN, subentry_id)}, name=..., manufacturer=..., model=..., model_id=..., serial_number=..., suggested_area=..., configuration_url="homeassistant://appliance-binder/<id>")` using keyword arguments and `async_get_or_create_from_info` (DeviceInfo is a dataclass since 2026.11; dict-style access is deprecated in 2026.12 and removed in 2027.12). A device belongs to exactly one config entry and at most one subentry (rule since 2026.8), which this design satisfies.

**Entities.** `_attr_has_entity_name = True`, unique_id `f"{subentry_id}_{key}"`, names from `strings.json` entity translations, icons from `icons.json`, device classes where they fit, `entity_category` on config and diagnostic entities. `PARALLEL_UPDATES = 0` on every platform (no I/O). Runtime objects live in `entry.runtime_data`, typed `ApplianceBinderConfigEntry = ConfigEntry[BinderRuntime]`.

**Metadata storage.** `homeassistant.helpers.storage.Store` at `.storage/appliance_binder.<entry_id>`, version 1, with a migration hook. Holds per appliance: optional fields not in the subentry (price, retailer, notes), the document index (file_id, type, original name, size, sha256, uploaded_at), photo index, and maintenance tasks (name, interval in days, last done, history). Subentry `data` holds the fields shown in the form so Reconfigure works natively.

**File storage.** Root defaults to `appliance_binder/` inside Home Assistant's default media directory (`/media` on Home Assistant OS, `<config>/media` on Container and Core; read from `hass.config.media_dirs["local"]`), decision 3. Layout: `<root>/<subentry_id>/<file_id>.<ext>`, where `file_id` is a UUID4 and `ext` is derived from the sniffed type, never from the upload. The default root is created on first setup if the media directory exists. An option lets an admin choose any directory under one of `hass.config.media_dirs` or under `hass.config.path()`; anything else is refused in the options flow. That is the NAS path: mount with Network storage as type Media, then choose `/media/<mount>/appliance_binder`. Because the root is a media directory, photos are browsable in the media browser under My media, and files are served there too by Home Assistant's own local media view; the binder still uses its own view (below) for the headers, range requests and download behaviour it needs.

**Uploads.** Two paths. (1) In the subentry form, `FileSelector` fields; the integration reads them with `process_uploaded_file` from the `file_upload` component (verify API against 2026.12 source when building). (2) From the panel, for any logged-in user, a `POST /api/appliance_binder/upload` multipart view that streams to a temp file in the storage root, sniffs the type, enforces size limits (default 50 MB PDF, 20 MB image, Q7), processes images (EXIF orientation applied, GPS and other EXIF removed, downscaled to 2048 px longest side, re-encoded as JPEG or kept as PNG/WebP), and moves into place atomically. All file I/O in the executor.

**Serving.** `GET /api/appliance_binder/files/{file_id}` with `requires_auth = True`. The panel asks over WebSocket for a signed URL (`homeassistant.components.http.auth.async_sign_path`, 30-minute expiry, Q10) and loads it into PDF.js, an `<img>`, or a new tab. With `?download=1` the response is `Content-Disposition: attachment` with the sanitized original filename; `GET /api/appliance_binder/appliances/{subentry_id}/archive` streams the per-appliance ZIP. Otherwise responses carry `Content-Type` from the stored sniffed type, `Content-Disposition: inline; filename*=` with a sanitized name, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox`, `Cache-Control: private, no-store`. Range requests supported so PDF.js can fetch lazily.

**Frontend.** `panel_custom.async_register_panel` with the panel's module served from `hass.http.async_register_static_paths([StaticPathConfig("/appliance_binder_static", <frontend dir>, cache_headers=True)])`. The panel is Lit + TypeScript, uses the `hass` object for WebSocket calls, and uses only its own components and Home Assistant CSS variables for theming (the frontend removed the `ha-list` family in 2026.12; depending on internal components is a recurring breakage source). PDF.js (Apache-2.0) is bundled with its worker and cmaps; no CDN. The optional dashboard card is a thin element that renders one appliance's summary and opens the panel.

**Config entry versioning.** `VERSION = 1`, `MINOR_VERSION = 1`. `async_migrate_entry` present from day one, returning `None`; raising `ConfigEntryError` with a translation key on failure, as the 2026-09-17 contributor post describes.

**Actions.** Registered in `async_setup` (not per entry): `appliance_binder.log_maintenance` (device target, task name), `appliance_binder.add_maintenance_task`, `appliance_binder.remove_maintenance_task`. Failures raise `ServiceValidationError` or `HomeAssistantError` with translation keys.

**Repairs.** If the storage root is unreadable or a referenced file is missing, raise a repair issue tied to the config entry (`config_entry_id`, and `config_subentry_id` for per-appliance issues, available since 2026.12), cleared with `async_refresh_issues`.

**Removal.** `async_remove_config_entry_device` returns True for appliance devices so the UI can remove them; removing a subentry removes its device, entities, Store records and files immediately (decision 4). Removing the config entry removes everything, files included; the removal step in the UI points at Export binder first. Panel-driven add, edit and delete call `hass.config_entries.async_add_subentry`, `async_update_subentry` and `async_remove_subentry` from WebSocket handlers that require a logged-in user but not an admin (verify these methods against the 2026.12 source when building).

**Migration of existing data.** None; the repo is new. If any appliances were set up as helpers before this ships, they are re-entered by hand (a CSV import is a possible phase-4 item).

## Security and privacy

**Who can do what.**

| Action | Who (decision 1, 2026-12-22) |
|---|---|
| View, download appliances, documents, photos | Any logged-in user |
| Add, edit, delete appliances from Settings (subentry flows) | Admins, because Home Assistant restricts Settings to admins |
| Add, edit, delete appliances from the panel (phase 2) | Any logged-in user |
| Upload or delete files from the panel | Any logged-in user |
| Log maintenance | Any logged-in user |
| Change the storage directory, restrict writes to admins (options) | Admins |
| Panel visibility | Everyone (`require_admin=False`) |

An options-flow toggle, off by default, restricts add, edit, upload and delete to admins for households that want it. When it is on, the view and WebSocket handlers check `request["hass_user"].is_admin`. Any logged-in user can delete, so the mitigations against mistakes are the confirmation dialog, the download actions, the media browser as a second copy path, and Home Assistant backups.

**What is stored.** Appliance names, makes, models, serial numbers, purchase dates and prices, retailer, free-text notes, PDFs (manuals, receipts, warranty cards), photos. Receipts and photos of the home are personal data. Everything stays on the Home Assistant host (or a NAS the admin chose). Nothing leaves the network.

**What is shown.** Only to authenticated users. The device page shows the serial number to anyone who can open Settings (admins). Entities are visible to all users, as is normal in Home Assistant; serial numbers are not exposed as entity state or attributes.

**What is logged.** Upload and delete events at `info` with file_id and appliance id, never with original filenames or sizes of personal documents at that level. No file contents. Diagnostics redact `serial_number`, `purchase_price`, `retailer`, `notes` and original filenames.

**Upload hardening.** Type by magic bytes: `%PDF-`, JPEG `FF D8 FF`, PNG, WebP (`RIFF....WEBP`). HEIC was dropped on 2026-12-22: iOS converts to JPEG for web pages, and the decoder would be a native dependency on every host. Everything else refused, SVG and HTML explicitly. Extension on disk comes from the sniffed type. Original filename kept only in metadata and sanitized (control chars, path separators and leading dots removed, length capped) before it is ever placed in a `Content-Disposition` header. Size limits enforced while streaming, not after. Temp files written inside the storage root so the final move is atomic on the same filesystem. Path construction only from UUIDs; any path input from a client is rejected, not normalized.

**Serving hardening.** Signed URLs expire in 30 minutes and are bound to the path. `Content-Security-Policy: sandbox` and `nosniff` on file responses so a hostile PDF or image cannot script against the Home Assistant origin even if opened directly. PDF.js renders without executing embedded JavaScript. `no-store` so proxies and browsers do not cache receipts.

**Photos.** EXIF stripped (GPS, device serial, timestamps) before storage. Originals are not kept (Q7).

**Options-flow path choice.** The storage directory option is validated server-side to be inside a configured media directory (the config directory was dropped on 2026-12-22 because it holds `www/`, served without authentication); otherwise an admin with options access could point the integration at arbitrary paths. Symlinks are resolved before the check.

**Backups.** On Home Assistant OS, the `media` folder is a selectable part of a backup and is included by default, so the default root is backed up; the docs tell users to keep Media selected. Files on a network-storage mount are not in Home Assistant backups and the docs say so. On Container and Core the default root is inside the config directory, which is what their backups cover. The panel shows which root is in use.

## Risks

Verified against the sources read on 2026-12-22 (the repository itself has no code yet, so evidence is Home Assistant behaviour, not file:line).

1. **A plain new-tab or iframe link to an authenticated URL fails.** Home Assistant's frontend authenticates with a bearer token, not a cookie, so an `<iframe src="/api/...">` or a Markdown-card link to a `requires_auth` view returns 401. Likely and total if ignored. Design: every in-page load uses a signed URL from `async_sign_path`, and "Open in new tab" also uses a signed URL. A viewer left open past expiry re-requests a signature on the next range fetch.

2. **PDFs do not render in the Android Companion app, and iOS iframes show one page.** Likely on exactly the devices the binder is for. Design: bundle PDF.js; browser-native viewing is a fallback only. Cost: roughly 2 to 3 MB of assets in the integration.

3. **Home Assistant API churn.** The contributor blog shows steady deprecations: `DeviceInfo` dict access (removed 2027.12), `via_device` (removed 2027.8), `step_id` becoming required in flow results (fallback removed 2027.5), `homeassistant.const` device-info constants (removed 2027.12), platform `ATTR_*` constants replaced by enums (removed 2028.2), and the 2026.12 frontend removing `ha-list` components. Design: target 2026.12 idioms from the start (keyword `DeviceInfo`, `async_get_or_create_from_info`, explicit `step_id`, platform enums, own Lit components), pin `homeassistant` in `hacs.json` to `2026.12.0`, and run CI against the monthly release so breakage surfaces early.

4. **Schema typing after the voluptuous to probatio switch (2026.9).** Inside Home Assistant `import voluptuous` already resolves to probatio, so old code runs, but `async_show_form(data_schema=...)` is typed as `probatio.Schema` and `mypy --strict` fails on `vol.Schema`. Design: import `probatio` directly and require 2026.12. Third-party reports only; confirm against the 2026.12 source when building.

5. **Uploaded files inside the integration folder would be wiped on update.** HACS and the Marketplace replace the whole `custom_components/appliance_binder/` folder on update. Design: files live outside it, under `<config>/appliance_binder/` or a media dir. Never store user data in the integration folder.

6. **Blocking I/O in the event loop.** File writes, hashing, Pillow processing and directory scans are blocking; Home Assistant logs and eventually refuses blocking calls in the loop. Design: all of it through `hass.async_add_executor_job`, upload streaming via aiohttp's async multipart reader.

7. **Python 3.14 wheels.** Home Assistant 2026.12 runs on Python 3.14 (per third-party CI reports). Pillow is already a Home Assistant core requirement so it is safe; `pillow-heif` for HEIC decoding and `pypdf` for page counts need confirmed 3.14 wheels before being added. Design: HEIC support behind a feature check; if the library is unavailable, HEIC uploads are refused with a translated error rather than failing setup.

8. **Deleting an appliance deletes its files at once, and any logged-in user can do it.** Irreversible (decisions 1 and 4). Design: the confirmation dialog names the files and offers Download all first; per-file Download and per-appliance ZIP exist from phase 1 so nothing is ever only in the binder; the admin-only toggle exists for households that want it; backups and the media browser are independent copies.

9. **Mounted NAS unavailable at startup.** If the storage root is a `/media` mount that is not yet mounted, setup must not create a local folder at that path and silently split the data. Design: if the configured root does not exist, raise `ConfigEntryNotReady` (retry), and after repeated failures raise a repair issue. The root is only created automatically when it is the default folder inside Home Assistant's own media directory; a user-chosen root (which is how a NAS mount is configured) is never created by the integration.

10. **Store growth.** Metadata is small (hundreds of appliances, thousands of documents at most). Not a concern; files are not in the Store.

Checked and not affected: money (no payments), email (none sent; notifications are the user's own automations), SEO and public URLs (none; everything is behind auth), third-party services (none at runtime), other plans (none exist yet).

## Open questions

1. **Who can add and upload?** Answered by Adrian, 2026-12-22: **any logged-in user.** Consequence: the panel gets add, edit and delete forms in phase 2, since non-admins cannot reach Settings. An admin-only toggle is kept as an option, off by default.
2. **Appliance categories.** Fixed list (kitchen, laundry, HVAC, water, outdoor, tools, electronics, other) with free-text model, or fully free-text? Answered by: Adrian. Default: fixed list plus Other; the list drives default icons.
3. **Warranty input.** Months from purchase, explicit end date, or both? Answered by: Adrian. Default: both; an explicit end date wins.
4. **Maintenance in scope for phase 3?** Answered by Adrian, 2026-12-22: **yes.** Shape uses the default: one calendar plus per-appliance next-due sensor and log button. To-do list mirroring is a later option.
5. **Default file location.** Answered by Adrian, 2026-12-22: **a media directory.** Default root is `appliance_binder/` in Home Assistant's media directory, with an option to choose another media directory (the NAS path).
6. **On delete, keep files?** Answered by Adrian, 2026-12-22: **delete immediately, and make sure users can download manuals.** Per-file Download and per-appliance Download all ship in phase 1; Export binder in phase 2. No trash folder and no keep-files option.
7. **Photos: keep originals?** Downscaled 2048 px JPEG only, or also the original? Answered by: Adrian. Default: downscaled only, EXIF stripped.
8. **Document types.** Manual, receipt, warranty, other? Anything else (service records, installation photos)? Answered by: Adrian. Default: manual, receipt, warranty, service record, other.
9. **Publish to the Marketplace eventually?** Affects README structure, brand images and category metadata. Answered by: Adrian. Default: build Marketplace-ready, publish after phase 3.
10. **Signed URL lifetime.** 30 minutes balances convenience with exposure if a link is shared. Answered by: Adrian. Default: 30 minutes.
11. **License.** Answered by Adrian, 2026-12-23: Apache-2.0. `LICENSE` added.

## Done when

Phase 1 (backend and minimal viewer):

- [ ] On Home Assistant 2026.12.x, installing the integration from a custom HACS repository and adding it from Settings creates exactly one entry; a second attempt is refused (`single_config_entry`).
- [x] "Add appliance" on the integration page shows the form above, and submitting it creates one device whose page shows manufacturer, model, model ID and serial number, with a Visit button that opens the panel at that appliance.
- [x] The device has entities `purchase_date` (date, config category), `warranty_end` (sensor, date class), `warranty_days_left` (diagnostic), `under_warranty` (binary sensor) and `photo` (image), all with unique IDs and translated names; `warranty_days_left` equals the calendar-day difference on the day of the test.
- [x] Uploading a PDF in the form stores it under `<media>/appliance_binder/<subentry_id>/<uuid>.pdf`; the original filename appears in the panel but not on disk; the photo appears in the media browser under My media.
- [x] Download on a document returns the file as an attachment with its original filename; Download all on an appliance returns a ZIP containing every file and an `appliance.json` that round-trips the metadata.
- [x] Setting the storage directory option to a path outside the media and config directories is refused with a translated error; setting it to a non-existent folder under `/media` makes setup retry (`ConfigEntryNotReady`) rather than create the folder.
- [x] A file renamed from `.html` to `.pdf` is refused with a translated error; an SVG is refused.
- [x] A 60 MB PDF is refused during upload, not after; a 10 MB PDF succeeds. (Tested with the limit lowered; the streaming check is what is covered.)
- [x] `GET /api/appliance_binder/files/<id>` without a token returns 401; with a signed URL it returns the file with `nosniff`, `Content-Security-Policy: sandbox` and `no-store`; the same URL 31 minutes later returns 401.
- [ ] The panel opens the PDF in PDF.js on desktop Chrome, iOS Companion app and Android Companion app, with working page navigation and search.
- [x] Reconfigure on a subentry changes the device's model and the entity values without a restart; reloading the entry keeps all entities and unique IDs.
- [x] Deleting an appliance removes its device, entities, Store records and files; nothing remains under its folder. (Tested through subentry removal and through the panel's delete command.)
- [x] Diagnostics download contains no serial number, price or original filename.
- [ ] Logs show no deprecation warnings from this integration during setup, add, reconfigure, upload, view and remove.
- [ ] `ruff`, `mypy --strict`, hassfest and the HACS action pass in CI; config flow tests cover the user step, both subentry steps, and every error path; overall coverage is at least 90 % (Q: 95 % is the Silver rule; see Rough size).

Phase 2 (full panel, including add, edit and delete for every user):

- [x] Panel lists appliances grouped by Area with search; the detail page shows all metadata, documents and photos.
- [~] "Take picture" on the Companion app opens the camera; the stored JPEG is at most 2048 px on its long side and contains no GPS EXIF (checked with `exiftool`). (Downscale and EXIF removal are tested; the camera button is not yet tried on a phone.)
- [x] A non-admin user can add, edit and delete an appliance and upload and delete files from the panel; with the admin-only option turned on, the same user sees no write controls and a direct POST to the upload view returns 403.
- [x] Adding an appliance from the panel as a non-admin creates the same subentry, device and entities as the Settings form does for an admin.
- [x] Export binder returns one ZIP with every appliance's files and metadata.
- [x] Dashboard card renders one appliance and opens the panel on tap. (Rendered in the browser against the live instance; not yet added through the dashboard editor.)
- [x] Every user-facing string in the panel, card, `strings.json` and blueprint passes the LLM UI Smells checklist: no marketing verbs, no emoji, no implementation details, no badges on normal state. (Reviewed while writing; the only markers are "Maintenance due" and "Warranty ending", both exceptional state.)

Phase 3 (maintenance):

- [x] A task "every 90 days, last done 2026-10-01" yields `next_maintenance` of 2026-12-30 and a calendar event on that date; pressing the log button moves both forward 90 days from today and records the history entry.
- [~] The shipped blueprint, given the calendar and a notify target, sends a notification 7 days before a due date with the appliance name and a link that opens its binder page. (The blueprint validates against Home Assistant's automation blueprint schema and is installed on first setup; not yet run against a real phone.)
- [x] `appliance_binder.log_maintenance` with an unknown task raises a translated `ServiceValidationError`.
- [x] A task due today or overdue shows a Home Assistant notification with a link to the appliance, which goes away when the task is logged or removed; the option turns it off. (Added 2026-12-23 at Adrian's request: a due task should notify without any automation.)

Phase 4 (publishing):

- [x] Brand images ship in the integration directory; `manifest.json` carries one to three Marketplace categories; README follows the Marketplace section rules.
- [x] Documentation covers installation, every setup and options field, removal, data update behaviour, supported file types, limitations and troubleshooting.
- [ ] Listed in the Marketplace catalog. Needs: public repository with description and topics, a published release, the HACS action passing, a pull request to hacs/default from a personal account. Not started; the repository is private.

Phase 5 (storage figures, asked by Adrian 2026-12-23 so that people who never look at a dashboard still notice a stack of large PDFs or photos):

- [x] `sensor.appliance_binder_storage_used` reports the total bytes of every stored file as a data-size measurement in megabytes, with file counts, bytes per kind and the disk's free space as attributes, and changes after an upload and a delete.
- [x] Each appliance has a diagnostic `Storage used` sensor that is off by default and reports its own total once enabled.
- [x] The panel shows the total, the split by kind and the free space at the top of the appliance list, and each appliance's page shows its own total. The dashboard card shows the size with the file counts.
- [x] The figures come from the file index; no disk scan.

## Rough size

**Large.** Roughly four to six weeks of part-time work across the four phases. Phase 1 is about two weeks on its own. The drivers are, in order: the frontend panel with a bundled PDF.js viewer and a production build; upload hardening and image processing with tests; config and subentry flows with full test coverage; and keeping pace with the monthly Home Assistant release during the build. Maintenance (phase 3) is comparatively small once the data model exists.

## What shipped

**Phase 1 scaffold, 2026-12-22.** Built against Home Assistant 2026.12.3 on Python 3.14.11, tested with Home Assistant's own `pytest-homeassistant` 2026.12.3 harness (the third-party `pytest-homeassistant-custom-component` stopped at 2026.10 and is superseded by it).

Built:

- `custom_components/appliance_binder/`: config entry (single instance), appliance subentry flow with add and reconfigure steps and PDF and photo upload fields, options flow (storage folder, admin-only writes), one device per appliance plus a service device for the binder, sensors (warranty end, warranty days left, appliance count, warranties ending within 30 days), binary sensor (under warranty), date entity (purchase date, settable), image entity (newest photo), file storage with content sniffing and EXIF stripping, authenticated file view with signed-URL support and range requests, upload view, per-appliance ZIP archive view, WebSocket commands for the panel, diagnostics with redaction, translations and icons.
- `frontend-src/`: Lit + TypeScript sidebar panel with appliance list grouped by area, search, detail page, document and photo management, camera capture, download and download-all, and a PDF.js viewer with page navigation, zoom, fit width and text search. Built output is committed under `custom_components/appliance_binder/frontend/`.
- `tests/`: 70 tests, 94 % line coverage. Covers flows, entities, warranty maths across the midnight tick, file sniffing and image processing, HTTP auth and headers, signed URL expiry, upload rejection and size limits, permissions with the admin-only option, archives, WebSocket commands, subentry removal cleanup, orphan cleanup, diagnostics redaction.
- CI: hassfest, HACS action, ruff, mypy strict, pytest with coverage. A release workflow attaches a ZIP of the integration.

Changed from the plan:

- A `appliance_id` (ULID) is generated in the add form and stored in the subentry data. Files and the device identifier are keyed by it rather than the subentry id, because uploads are processed before Home Assistant assigns the subentry id.
- All form fields live in the subentry data (not split between subentry and Store) so Reconfigure works natively. The Store holds only the file index.
- The area is applied through `suggested_area` on device creation. Since the review fixes of 2026-12-23 the device registry is the source of truth: editing the area field moves the device, and a move on the device page is mirrored into the subentry.
- The options flow uses plain `OptionsFlow`; the entry's update listener reloads on options changes. Subentry changes also reloaded the entry until the review fixes of 2026-12-23; they are now applied in place.

**Live smoke test, 2026-12-22.** Home Assistant 2026.12.3 was started from the development venv (`hass --skip-pip`) with the integration mounted as a custom component and the frontend package replaced by an empty folder, because the network blocked PyPI and the container registry. A script drove it over REST and WebSocket, exactly as the frontend would. All 67 checks passed: entry creation and single-instance guard; appliance add with PDF and photo through `file_upload`, validation error on warranty end before purchase; all 12 entities with correct states; image entity serving a downscaled, EXIF-free photo; service device plus one device per appliance with model, serial, subentry link and Visit URL; panel registration with the module URL; panel JS and PDF.js worker served from the static path, traversal blocked; file view returning 401 without auth, correct headers (nosniff, sandbox CSP, no-store, no-referrer), range requests, inline and attachment dispositions; signed URLs working unauthenticated and rejected when tampered; ZIP archive with `appliance.json`; upload view accepting a receipt, rejecting a disguised executable (415), missing appliance (400) and no auth (401); setting the purchase date through the `date` entity; options flow rejecting `/etc` and reloading the entry; reconfigure updating the warranty; diagnostics redacting serial and price; subentry removal deleting the appliance folder and entities; entry removal deleting every file and the store. The log had no warnings or deprecation notices from the integration.

The test found one bug, fixed the same day: removing the integration left an empty `.tmp` folder in the media directory. The root is now removed when it is empty.

**Browser check, 2026-12-22.** With the real frontend package installed, the panel was exercised in Chrome against the same local Home Assistant (`scripts/dev_ha.sh`): appliance list, detail page, PDF viewer (paging, zoom, fit width, text search across pages), photo overlay, narrow layout, and the device page's Visit link into the panel. Fixed on the way: the viewer's page counter showed the last page on open because unrendered pages had no height (placeholders are now sized up front and the current page follows scroll position); zoom now keeps the current page in view; the document-type select's chevron was misaligned (now drawn in the theme colour); section headers overflowed on narrow screens; a reconnect after an integration update re-imported the panel module and threw on a second custom element definition (definitions are now guarded); the panel script URL is keyed on the built file's hash so a rebuild is never served from cache; the service device now has a manufacturer and model instead of showing unknown. Two flow tests raced the entry reload scheduled after adding an appliance and now wait for it.

Home Assistant 2026.12 no longer takes `http:` settings from YAML without an in-app confirmation and restarts after five minutes if none comes; the dev script writes its port and a 127.0.0.1 bind straight into `.storage/http`. The UI also needs a handful of core libraries the test harness does not, kept in the `live` dependency group. Two voice libraries only build from source and the Command Line Tools on the dev Mac lack C++ headers, so `scripts/dev_stubs` stands in for them.

**Hardening pass, 2026-12-23.** A security and functionality review (one independent read of the backend, one of the panel) found nine issues; all but the two lowest were fixed the same day, each with a regression test: the purchase-date entity now honours the admin-only option (entity services are open to every user by default, automations without a user remain allowed); upload temp files are removed on every error path, a second file part is refused, a text field over Home Assistant's form limit is a 413 rather than a 500, and leftovers older than an hour are swept at setup; images are refused by declared pixel count before decoding and malformed images are a 415 rather than a 500; the per-type size limit is picked from the first chunk, so an image stops at 20 MB and an unknown type is refused before it is written; HEIC was dropped (iOS converts for web pages; the decoder would be a native dependency on every host); the custom storage folder must be under a media directory, never the config directory with its unauthenticated `www/`; the WebSocket config no longer sends the server path; archives are built in the storage root one at a time; the panel re-signs photo URLs before they expire. Logging was added throughout at info for stored and deleted files and removed appliances, warning for refused uploads and orphan cleanup, and debug for the rest, never a filename above debug. The file index store gained a migration hook and tolerant loading. Left for later: uploads made during an abandoned add form sit until the next reload (low); the file index has no per-file integrity check.

**Phase 2, 2026-12-23.** Add, edit and delete moved into the panel for every user with write access. The panel's form (`ab-appliance-form`) sends plain WebSocket commands (`appliance_binder/appliances/create`, `update`, `delete`); the server cleans and validates the fields with the same code as the subentry flow and then adds, updates or removes the subentry, so the result is the same device, entities and data as the Settings path. Subentry changes reload the entry, as before; each command waits for that reload before answering, so the panel's next list already has the change. The sidebar panel now stays registered through a reload (removing it sent the browser back to the Overview mid-edit) and is removed only when the entry is disabled or removed. The delete dialog lists the files that go with the appliance and offers Download all first; per-file deletion uses the same dialog instead of the browser's confirm. Export binder is a ZIP with a folder per appliance (name-based, made unique), each with its files and `appliance.json`, plus a `binder.json` index. The `config` command now carries the area list for the form. A small dashboard card (`custom:appliance-binder-card`, 29 KB, loaded on every page through `add_extra_js_url` and built separately from the panel) shows one appliance's name, model, warranty line, file counts and latest photo, with a settings editor to pick the appliance; tapping it opens the panel. Checked in Chrome against the local instance: add with uploads, edit, delete with and without files, export, the card and its editor, the narrow layout. Tests: 90, with the new ones covering create (including an area and a reload), validation messages, update (fields cleared, files kept, no reload when unchanged), delete (files, device, entities gone), admin-only refusal for all three, area list, export contents and folder naming, the refresh event after setup, panel persistence through reload, and card registration.

**Phase 3, 2026-12-23.** Maintenance tasks live in the same `.storage` index as the files (a `tasks` list; older indexes load unchanged). A task is a name, an interval in days, the date last done, optional notes and a capped history of log entries. Per appliance: a `next_maintenance` date sensor with every task's schedule as attributes, and one button per task (`{task} done`) that logs today; buttons appear and disappear with their tasks, and a renamed task keeps its entity id because Home Assistant restores a re-added unique id. On the binder device: a `maintenance_due` count and the `calendar.appliance_binder_maintenance` calendar, whose all-day events are each task's due dates, with an overdue task shown on today until it is logged, the appliance's panel path as the event location and recurrences generated for range queries. Three services take an appliance device and a task name: `log_maintenance`, `add_maintenance_task`, `remove_maintenance_task`; all writes, services and buttons included, honour the admin-only option through the call context. At Adrian's request the integration itself posts a Home Assistant notification per due task (the bell), with a link to the appliance, and clears it when the task is logged or removed; an option turns this off. For phones, the `Appliance maintenance reminder` blueprint uses the new `calendar.event_started` trigger with an offset input and the `mobile_app` notify device action; Home Assistant only installs its own blueprints, so the integration copies it into `blueprints/automation/appliance_binder/` on first setup and never overwrites it. The panel gained a Maintenance section (task list with due state, Done today, Edit, Remove, an inline add form, and one-tap suggestions per category), a "Maintenance due" marker in the list, and the card shows the soonest task. Tests: 101, with 11 new ones covering the model's date maths, the full entity lifecycle against the plan's example dates, rename, reload and appliance removal, every service and its errors, admin-only for services and buttons, the WebSocket commands, the notification option, blueprint installation and blueprint validity.

**Phase 4, 2026-12-23.** Publishing, checked against the Marketplace guides (integrations, repository structure, releases, catalog, validation, hacs.json, brands, categories and manifest references, read 2026-12-23). Since Home Assistant 2026.3 a custom integration ships its own brand images in `custom_components/<domain>/brand/` and core's `brands` component serves them from there, so nothing goes to the brands repository; the artwork moved from `brands/` into that folder with `icon.png`, `icon@2x.png`, `logo.png`, `logo@2x.png` and a `dark_logo` pair with a white wordmark for dark themes, rendered by `scripts/render_brand.py` from `scripts/brand_icon.svg`. A test fetches each through `/api/brands/integration/appliance_binder/`. `manifest.json` already carried two valid categories (`appliances_cleaning`, `productivity_information.documents_photos`). `hacs.json` is down to the documented keys (`name`, `homeassistant`). The README was rewritten as the user documentation the Marketplace shows (installation, every appliance field, files and limits, where files live, maintenance, entities, actions, card, options, removal, limitations, troubleshooting), with the status note, custom-repository steps and developer sections wrapped in `ha-marketplace:exclude` markers; the developer material moved to `docs/development.md`, which also documents releasing (manifest `version` must equal the release tag, checked by the release workflow, which no longer rewrites the manifest) and the catalog submission steps.

Later the same day: Apache-2.0 chosen and `LICENSE` added; the repository got its description and topics; the codeowner changed to `@adrian-sanabriadiaz`, the account that owns the organization and authored every commit, so it can open the hacs/default pull request as the repository owner. Still to do by Adrian: make the repository public, publish the first release, open the pull request.

**Phase 5, 2026-12-23.** Storage figures, built to the design discussed with Adrian the same day: sensors first so every built-in card and the history graph work, text in the panel for people who never open a dashboard, no custom chart. `StorageUsage` totals a list of files by kind; the runtime exposes the binder-wide total and reads the storage disk's free space (`shutil.disk_usage`) at setup and after each upload and delete, `None` when unreadable. The binder device gets `Storage used` (device class data size, state class measurement, bytes reported and shown as megabytes, so long-term statistics record growth) with `files`, `documents`, `document_bytes`, `photos`, `photo_bytes` and `free_bytes` attributes; each appliance gets the same sensor as a diagnostic entity disabled by default. Binder entities now also redraw on the files-updated signal. The WebSocket config carries the same figures; the panel shows "2.4 MB in 5 files", the per-kind split and the free space above the appliance list, each appliance page has a Storage row, and the card appends the size to its file counts. A documents-versus-photos bar was tried first and dropped at Adrian's request: a bar reads as "how full", and the split by kind answers no such question. The bar now shows the binder's files against the room left on the disk (files plus free space), which is the one fullness that matters here. Sizes use decimal units throughout to match Home Assistant's data size conversion. Tests: 5 new, 107 total.

**Review fixes, 2026-12-23.** An independent review of `main` (docs/reviews/2026-12-23-review.md, run after every check passed) found one blocker and a handful of should-fixes; the five it ranked first were fixed the same day in commit fef58b3. Deleting a device from its device page used to remove the device only; the subentry, files and tasks stayed and the appliance came back on the next reload without its area. The hook now removes the subentry with its files, tasks and notifications, also while the entry is unloaded, and refuses only for the binder's own service device. The area was kept in two places that never met: `suggested_area` applies only when a device is created, so an edit never moved the device and a move never reached the panel. The device registry is now the source of truth: an edited area field is written to the device, a move on the device page is mirrored into the subentry through a filtered device-registry listener, and a move made while the binder was not running is picked up at setup. Due notifications are dismissed when their appliance or the integration goes. The largest change: subentry changes no longer reload the entry, which had flipped every entity of every appliance to `unavailable` for a moment, left gaps in the recorder and answered 503 to uploads during the reload. A new `devices.py` diffs the subentries against the runtime's view and applies the difference in place: devices are created or updated, the platforms add entities for a new appliance through one shared helper, and Home Assistant removes the device and entities of a removed subentry itself. The panel's commands apply the change before answering, so the update listener finds nothing left to do; options changes still reload. Orphan cleanup at setup now leaves files under an hour old alone, so a Settings form that is still open cannot lose its uploads to a reload. Copy: the maintenance section shows each task's history (the README had promised a log no screen showed), the card says "Appliance not found" instead of asserting a deletion, PDF.js and upload errors are mapped to plain sentences with the raw detail in the console, and the README's removal section says what is actually removed and what stays (the blueprint copy and automations made from it). Tests: 113, with new ones driving the real device-page delete path, both directions of the area sync, notification cleanup, and a check that no dishwasher entity changes state while the furnace is edited, added to or deleted. Left from the review for later: the streaming upload test is single-chunk, the panel depends on `ha-menu-button` and a dropped font variable, task history notes are not redacted in diagnostics, and "Open in new tab" for a PDF has not been checked against the sandbox CSP in a browser.

**Phase 6, 2026-12-23.** Four of Adrian's feature ideas from the same day. Files can be renamed after upload: `appliance_binder/files/update` changes the stored name and, for documents, the type; the file on disk keeps its generated name and downloads use the new name through the existing sanitiser. The panel has Rename on each document row and in the photo viewer, with a small dialog. The appliance list shows a muted second line under each name with the soonest task ("Replace filter due in 90 days"); a due task or a warranty ending within 30 days takes the line and the warning colour instead, and on narrow screens only those two show. A `website` field (http or https only, `https://` added when the scheme is left out, checked with the same code in the Settings form and the panel) is shown as a link that opens in a new tab with `rel="noopener noreferrer"`, rendered only when the browser parses it as http(s). A second calendar on the binder device, `calendar.appliance_binder_warranties`, carries one all-day event per warranty end ("Dishwasher: warranty ends", with the purchase and retailer in the description); past ends stay available to range queries, and it is a separate entity so a calendar card can show it without the maintenance dates. Purchase dates were left out of the calendar on purpose: a one-off date in the past never shows in a forward-looking view. Checked in Chrome against the local instance: the list lines, rename of a document with a type change, rename of a photo from the viewer, the website field and link, and both calendars in June 2027. Tests: 118, with new ones for rename (fields, photo without a type, refusals, admin-only), the website (normalisation, refusals, clearing, the Settings form) and the warranty calendar (state, the day itself, past events, an edit that adds one).

**Review fixes, second pass, 2026-12-23.** The rest of the review, all "nice to have" apart from the streaming test and the panel's frontend internals. Storage: a malformed record in the file or task index is skipped with a warning instead of taking the binder down; an unreachable storage folder raises a repair issue under Settings, Repairs, cleared when the folder is back or the entry is removed; the upload sniff holds the first chunks until it has enough bytes for the magic numbers, so a short first chunk can no longer pass as the wrong type. The streaming upload test now sends three chunks past a limit set between them and counts the writes. Panel: the sidebar button falls back to a plain button that asks the frontend to open the menu when `ha-menu-button` is not defined, the font variable is the current one, an open viewer re-signs its links before they expire, "Last done" is filled with the date in Home Assistant's time zone, the photo viewer shows the pixel size, per-appliance storage comes from the server instead of being summed twice, and the date and warranty helpers live in one `format.ts`. Copy: "not loaded" became "not running", the due notification links with a fixed text instead of the appliance name, the blueprint says the lead time is a negative offset, and the README says that export and download stay open to everyone who is logged in, that the storage folder must sit under a media directory, and that the page and card are English only. Code: `validation.py` holds the input checks so `manage.py` no longer imports the config flow, `Undefined` from Home Assistant's typing helpers replaces an `Any` sentinel, the HTTP views are typed, the unused `after_dependencies`, `entry_id` in the config message, the `content_type` argument and three file helpers are gone, task history notes are redacted in diagnostics. "Open in new tab" for a PDF was checked in Chrome with the same `Content-Security-Policy: sandbox` header: it renders, so the header stays. Tests: 124 in Python, with the symlink check, `ws_update_task` refusals, a 400 and a client disconnect during upload, the blueprint instantiated through the trigger validator, a date test at 23:30 local time on the UTC day after, and the repair issue; and 10 Vitest tests for the pure frontend functions, run by a new CI job that also rebuilds the bundles and fails on a stale commit.

Not yet verified:

- The Companion apps on a phone (camera capture, the reminder blueprint), and Home Assistant OS specifics (media path, backups).
- The card added through the dashboard editor and in a sections view; only rendered standalone so far.
- The HACS action, which only runs on a public repository.
- How the Marketplace renders the README with the exclude markers; only the markers' documented behaviour was followed.

See Non-goals for the storage overview idea. Categories people type themselves were planned and built separately, see [custom-categories.md](custom-categories.md) (2026-12-23).

## Sources

- Release 2026.12: https://www.home-assistant.io/blog/2026/12/02/release-202612/ and https://www.home-assistant.io/changelogs/core-2026.12/
- Quality scale and rules: https://contributors.home-assistant.io/core/quality-scale/ and https://contributors.home-assistant.io/core/quality-scale/rules/
- Device registry, config entries, subentries, flows, manifest: https://contributors.home-assistant.io/core/integrations/device-registry/ , https://contributors.home-assistant.io/core/integrations/config-entries/ , https://contributors.home-assistant.io/core/integrations/subentries/ , https://contributors.home-assistant.io/core/integrations/config-flow/ , https://contributors.home-assistant.io/core/integrations/manifest/
- REST views: https://contributors.home-assistant.io/core/internals/rest-api/
- Contributor blog posts used: 2026-09-15 device entry config entries, 2026-09-17 migration exceptions, 2026-10-13 DeviceInfo dataclass, 2026-10-22 child devices, 2026-10-23 step_id required, 2026-10-28 repair issues per entry, 2026-11-10 device info constants, 2026-11-19 DeviceInfo dict access, 2026-11-25 frontend 2026.12 components, 2026-12-01 new integrations go to the Marketplace, 2026-12-18 platform constants. Index: https://contributors.home-assistant.io/blog/
- Marketplace integration guide: https://contributors.home-assistant.io/marketplace/guides/integrations/
- HACS publishing: https://www.hacs.xyz/docs/publish/integration/
- Media source and network storage: https://www.home-assistant.io/integrations/media_source/ , https://www.home-assistant.io/common-tasks/os/#network-storage
- Prior art: https://github.com/chrreiter/HAventory , https://github.com/noticefacile/ha-notice-facile , https://github.com/ImTiagoSousa/Warranty , https://github.com/NasserFuchs/ha-homebox-plus
- Probatio migration reports (third party): https://github.com/dan-s-github/ha-jaalee-ble/issues/69 , https://github.com/ylabonte/proconip-hass/pull/88
