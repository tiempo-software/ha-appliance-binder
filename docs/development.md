# Development

Requirements: Python 3.14 (via `uv`), Node 24.

```sh
# Python: Home Assistant 2026.12.3, its official pytest-homeassistant harness, ruff, mypy.
# The live group adds the core libraries a running UI needs; tests do not.
uv sync --group dev --group live
uv run pytest --cov
uv run ruff check . && uv run ruff format --check . && uv run mypy

# Frontend: Lit + TypeScript + PDF.js, built with Vite into custom_components/appliance_binder/frontend/
cd frontend-src && npm install && npm run build
npm test   # Vitest: the pure functions (formatting, error text, task lines)

# After editing strings.json
uv run python scripts/sync_translations.py

# After editing scripts/brand_icon.svg
uv run python scripts/render_brand.py
```

Tests use Home Assistant's own `pytest-homeassistant` package, released in step with each Home Assistant version. Upgrade `homeassistant`, `pytest-homeassistant` and `home-assistant-frontend` together in `pyproject.toml`. The built frontend is committed so the integration installs from the repository without a build step.

## How it is built

- One config entry is the binder. Each appliance is a config subentry, which is how Home Assistant lets you add, edit and remove sub-items from an integration page. Each subentry owns one device.
- It talks to nothing on the network (`iot_class: calculated`).
- Metadata (names, dates, warranty terms, maintenance tasks, document list) is kept in Home Assistant's storage helper under `.storage/`, so it is in every Home Assistant backup.
- Files live in `appliance_binder/` inside Home Assistant's media directory. An option moves them to another media directory, which is how they go on a NAS.
- Files are served through an authenticated HTTP view. In-page viewers get short-lived signed URLs, the same mechanism Home Assistant uses for camera streams and the media browser.
- The frontend is a sidebar panel plus an optional dashboard card, written in Lit, with PDF.js bundled. No external CDN.
- It targets the 2026.12 APIs: config subentries, the dataclass form of `DeviceInfo`, `probatio` schemas, explicit `step_id` in flows, platform enums instead of `ATTR_*` constants.
- It follows the Home Assistant integration quality scale where the rules apply: config flow, unique IDs, `has_entity_name`, `runtime_data`, translated entities, icons and exceptions, diagnostics with serial numbers redacted, reconfigure flow, unload and reload without restart, strict typing, and tests.

UI copy and visual rules follow [LLM UI Smells](https://gist.github.com/birep/bb865b2799d3f86d55fde62d7911afbb): plain functional copy, no emoji in controls or headings, badges only for exceptional state, no decoration that does not communicate state or hierarchy, Home Assistant's own CSS variables for theming.

## Manual testing

`scripts/dev_ha.sh` starts Home Assistant 2026.12.3 from the project venv on http://localhost:8124, bound to 127.0.0.1 only, with this integration mounted. Its state lives in `.ha-config/`, which git ignores, so what you add survives restarts; delete the folder to start over. On the first run, create an account in the onboarding screens, then go to Settings, Devices & services, Add integration and pick Appliance Binder. Add appliances from the integration's page (Add appliance), and open the Appliance Binder entry in the sidebar to see the panel. Code changes to the integration need a restart of the script. Panel changes need `npm run build` in `frontend-src/`, then a restart and a browser reload, because the script's URL is keyed on the built file.

To try it in your own Home Assistant, copy `custom_components/appliance_binder` into its `custom_components` folder and restart. On the Companion apps, add your dev machine's address as a server to test the panel on a phone.

## Brand images

Custom integrations ship their own brand images in `custom_components/appliance_binder/brand/`; Home Assistant 2026.3 and newer serve them from there, so nothing goes to the brands repository. `scripts/brand_icon.svg` is the source design and `scripts/render_brand.py` draws the same geometry with Pillow into `icon.png` (256), `icon@2x.png` (512), `logo.png` and `logo@2x.png` (wordmark, 256 and 512 tall) and the `dark_logo` pair with a white wordmark. Edit the SVG and the script together.

## Releasing

The Marketplace and HACS install the latest published GitHub release, and the `version` in `manifest.json` must equal the release tag (without the `v`).

1. Set `version` in `custom_components/appliance_binder/manifest.json` and in `pyproject.toml`, commit, and push.
2. Create a GitHub release with tag `vX.Y.Z` and release notes; the notes are what users see in the update dialog. A tag alone is not enough.
3. The release workflow checks the version against the tag and attaches `appliance_binder.zip` to the release for manual installs.

`hacs.json` carries the minimum Home Assistant version for the release. Raise it there when the code starts needing something newer.

## Marketplace listing

The Marketplace catalog is the [hacs/default](https://github.com/hacs/default) repository. Before the submission:

- The repository must be public, with a description, topics and issues turned on.
- The Validate workflow's hassfest and HACS jobs must pass without any ignored checks (the HACS job only runs on a public repository).
- At least one full GitHub release must be published.

Then fork hacs/default, add `tiempo-software/ha-appliance-binder` to the `integration` file in alphabetical order, and open the pull request from a personal account with the template filled in: a link to the latest release and to the passing HACS and hassfest runs. Reviews can take months. Until it is listed, users can add the repository as a custom repository in the Marketplace.

The README is shown inside the Marketplace. Sections between `<!-- ha-marketplace:exclude-start -->` and `<!-- ha-marketplace:exclude-end -->` are left out there, which is how the status note, custom-repository steps and developer sections are kept to GitHub.

The Marketplace ignores GitHub's `#gh-light-mode-only` and `#gh-dark-mode-only` image fragments and shows both images of a pair, so the dark screenshots sit between exclude markers. Installing from the Marketplace starts the config flow at once; no restart is needed.

The Marketplace icon shown before installation comes from the brands site, which syncs `brand/icon.png` from the latest release of every integration in the catalog about once an hour. The brands repository no longer takes pull requests for custom integrations, so there is nothing to submit there; until the catalog lists the integration the Marketplace shows "icon not available".

The catalog submission is https://github.com/hacs/default/pull/17109, opened 2026-12-23.
