# Appliance Binder for Home Assistant

A Home Assistant integration for the appliances that have no network connection: the dishwasher, the furnace, the water heater, the mixer. Each one becomes a Home Assistant device with its manual, photos, model and serial numbers, purchase date, warranty and maintenance schedule attached.

> **Status:** phases 1 to 3 are built, pass their tests, and have been checked end to end in a live Home Assistant 2026.12.3, panel, card and maintenance included. Not yet tried in the Companion apps. Not published. The implementation plan and what shipped so far are in [docs/planning/appliance-binder.md](docs/planning/appliance-binder.md).

## What it does

Appliances are devices. Admins add one from Settings, Devices & services, the same way as any integration; any logged-in user can add, edit and delete one from the binder's own page (an option limits this to administrators). The whole binder can be exported as one ZIP, and a dashboard card shows one appliance and opens its page. It appears in Settings, Devices with manufacturer, model, model ID and serial number, can be placed in an Area and given labels, and has a link from its device page to its page in the binder.

Documents and photos are stored in your Home Assistant media folder and only served to logged-in users. Upload the PDF manual, the receipt, the warranty card, and photos of the appliance and its rating plate. On the Companion app, adding a photo can open the camera. Photos are downscaled and have location data removed before they are stored. Files can also be kept on a NAS mounted through Home Assistant's network storage. Every file can be downloaded, and each appliance's files can be downloaded together as a ZIP.

PDFs open inside Home Assistant on every platform, including the mobile apps, with page navigation, zoom and text search. Home Assistant has no PDF viewer of its own, so the binder includes one.

Each appliance has entities: purchase date, warranty end date, days of warranty left, under warranty (yes or no), photo, next maintenance, and one button per maintenance task that logs it as done today. The binder itself has a count of appliances, a count of warranties ending within 30 days, a count of maintenance due, and one maintenance calendar for the whole house.

Maintenance tasks are recurring intervals per appliance, such as "replace furnace filter every 90 days", with the date it was last done. Each kind of appliance comes with suggested tasks you can add with one tap. When a task is due, Home Assistant shows a notification with a link to the appliance (an option turns this off). For a reminder on your phone ahead of time, the integration installs the "Appliance maintenance reminder" blueprint under Settings, Automations, Blueprints: pick your phone and how far ahead, and it uses the calendar. Automations and voice assistants can use the `appliance_binder.log_maintenance`, `add_maintenance_task` and `remove_maintenance_task` actions, which take the appliance's device and the task's name.

## Requirements

- Home Assistant 2026.12.0 or newer.
- HACS or the Home Assistant Marketplace to install.
- Any install type (Home Assistant OS, Container, Core). Network storage mounts require Home Assistant OS or Supervised.

## Installation

Not yet published. When it is:

1. In HACS, add this repository as a custom integration repository and install Appliance Binder.
2. Restart Home Assistant.
3. Go to Settings, Devices & services, Add integration, and search for Appliance Binder.
4. Open the integration and use Add appliance.

To remove it, download anything you want to keep (Export binder), then delete the Appliance Binder entry in Settings, Devices & services. This removes every appliance device, its entities and its files.

## How it is built

- One config entry is the binder. Each appliance is a config subentry, which is how Home Assistant lets you add, edit and remove sub-items from an integration page. Each subentry owns one device.
- It talks to nothing on the network (`iot_class: calculated`).
- Metadata (names, dates, warranty terms, maintenance tasks, document list) is kept in Home Assistant's storage helper under `.storage/`, so it is in every Home Assistant backup.
- Files live in `appliance_binder/` inside Home Assistant's media directory, so photos are also visible in the media browser and the folder is part of a Home Assistant OS backup when Media is selected. An option moves them to another media directory, which is how you put them on a NAS: mount it with Network storage and choose that folder.
- Files are served through an authenticated HTTP view. In-page viewers get short-lived signed URLs, the same mechanism Home Assistant uses for camera streams and the media browser.
- The frontend is a sidebar panel plus an optional dashboard card, written in Lit, with PDF.js bundled. No external CDN.
- It targets the 2026.12 APIs: config subentries, the dataclass form of `DeviceInfo`, `probatio` schemas, explicit `step_id` in flows, platform enums instead of `ATTR_*` constants.
- It follows the Home Assistant integration quality scale where the rules apply: config flow, unique IDs, `has_entity_name`, `runtime_data`, translated entities, icons and exceptions, diagnostics with serial numbers redacted, reconfigure flow, unload and reload without restart, strict typing, and tests.

## Security

- Any logged-in Home Assistant user can view, download, add, edit, upload and delete. An option restricts writes to admins. Deleting is immediate, so the delete dialog lists the files and offers a download first.
- Uploads are checked by content (magic bytes), not file extension. Accepted: PDF, JPEG, PNG, WebP. Refused: SVG, HTML and everything else. Size limits apply during the upload, and images are refused by declared pixel count before they are decoded. iPhone photos arrive as JPEG: iOS converts HEIC when a web page asks for images.
- Files are stored under generated names. The original filename is kept as metadata only and never used as a path.
- Files are served with `nosniff` and a sandboxing Content-Security-Policy, and never from the unauthenticated `www` folder.
- Photos have EXIF data removed before storage.
- Diagnostics downloads redact serial numbers and purchase prices.

The plan has the full threat model and the open questions.

## Roadmap

| Phase | Scope |
|---|---|
| 1 | Config entry and appliance subentries, devices, core entities, storage, authenticated file serving and download, minimal panel with PDF viewer |
| 2 | Full panel: appliance list and detail pages, add and edit forms for every user, photo gallery, camera capture, document management, binder export, dashboard card |
| 3 | Maintenance: recurring tasks, calendar, next-due sensors, log button, notification blueprint |
| 4 | Marketplace listing, brand images, documentation, optional external storage sync |

## Related projects

- [HAventory](https://github.com/chrreiter/HAventory): a household inventory inside Home Assistant with photo and PDF attachments. Items are inventory records, not Home Assistant devices.
- [Notice Facile](https://github.com/noticefacile/ha-notice-facile): adds a link to the user manual on a device page by looking up brand and model in an online library. Works with any device that has a manufacturer and model, so it works with appliances added here.
- [Product Warranty](https://github.com/ImTiagoSousa/Warranty): warranty expiry tracking with receipt storage.
- [Homebox Plus](https://github.com/NasserFuchs/ha-homebox-plus): Home Assistant front end for a separate Homebox inventory server.

## Development

Requirements: Python 3.14 (via `uv`), Node 24.

```sh
# Python: Home Assistant 2026.12.3, its official pytest-homeassistant harness, ruff, mypy.
# The live group adds the core libraries a running UI needs; tests do not.
uv sync --group dev --group live
uv run pytest --cov
uv run ruff check . && uv run ruff format --check . && uv run mypy

# Frontend: Lit + TypeScript + PDF.js, built with Vite into custom_components/appliance_binder/frontend/
cd frontend-src && npm install && npm run build

# After editing strings.json
uv run python scripts/sync_translations.py
```

Tests use Home Assistant's own `pytest-homeassistant` package, released in step with each Home Assistant version. Upgrade `homeassistant`, `pytest-homeassistant` and `home-assistant-frontend` together in `pyproject.toml`. The built frontend is committed so the integration installs from the repository without a build step.

### Manual testing

`scripts/dev_ha.sh` starts Home Assistant 2026.12.3 from the project venv on http://localhost:8124, bound to 127.0.0.1 only, with this integration mounted. Its state lives in `.ha-config/`, which git ignores, so what you add survives restarts; delete the folder to start over. On the first run, create an account in the onboarding screens, then go to Settings, Devices & services, Add integration and pick Appliance Binder. Add appliances from the integration's page (Add appliance), and open the Appliance Binder entry in the sidebar to see the panel. Code changes to the integration need a restart of the script. Panel changes need `npm run build` in `frontend-src/`, then a restart and a browser reload, because the script's URL is keyed on the built file.

To try it in your own Home Assistant, copy `custom_components/appliance_binder` into its `custom_components` folder and restart. On the Companion apps, add your dev machine's address as a server to test the panel on a phone.

UI copy and visual rules follow [LLM UI Smells](https://gist.github.com/birep/bb865b2799d3f86d55fde62d7911afbb): plain functional copy, no emoji in controls or headings, badges only for exceptional state, no decoration that does not communicate state or hierarchy, Home Assistant's own CSS variables for theming.

## License

To be decided. Apache-2.0 is the proposed default, matching Home Assistant.
