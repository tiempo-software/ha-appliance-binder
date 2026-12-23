# Appliance Binder

A Home Assistant integration for appliances that have no network connection. Each appliance becomes a Home Assistant device, with its manual, photos, model and serial numbers, purchase date, warranty and maintenance schedule kept together in one place.

## What it does

- Makes one device per appliance, with manufacturer, model, model number and serial number, placed in an area. The device page links to the appliance's page in the binder.
- Keeps documents and photos: the PDF manual, the receipt, the warranty card, photos of the appliance and its rating plate. Files are stored in your media folder and shown only to logged-in users. Download them one at a time, per appliance as a ZIP, or the whole binder at once.
- Opens PDFs in a viewer inside Home Assistant, in the mobile apps too, with page navigation, zoom and text search.
- Tracks warranties: end date, days left, whether the appliance is under warranty, and how many warranties end within 30 days.
- Tracks maintenance: recurring tasks per appliance ("replace furnace filter every 90 days"), a log of when each was done, suggested tasks for each kind of appliance, a next-maintenance date, a calendar of due dates, a notification in Home Assistant on the day a task is due, and a blueprint that sends the reminder to your phone ahead of time.
- Shows how much space the files take, in total and per appliance.
- Adds an Appliance Binder entry to Home Assistant's sidebar, which opens the page for browsing and editing, and a dashboard card that shows one appliance.

![The Appliance Binder page: appliances grouped by area, as cards with their newest photo, with the binder's storage figures above them](docs/screenshots/appliance-list-light.png#gh-light-mode-only)
<!-- ha-marketplace:exclude-start -->
![The Appliance Binder page: appliances grouped by area, as cards with their newest photo, with the binder's storage figures above them](docs/screenshots/appliance-list-dark.png#gh-dark-mode-only)
<!-- ha-marketplace:exclude-end -->

## Requirements

- Home Assistant 2026.12.0 or newer, any install type.
- Keeping files on a NAS requires Home Assistant OS or Supervised, for the Network storage feature.

## Installation

<!-- ha-marketplace:exclude-start -->
Until the integration is listed in the Marketplace catalog, open **Settings**, **Marketplace**, choose **Add from link** at the top, and paste `https://github.com/tiempo-software/ha-appliance-binder`. Appliance Binder then appears in the Marketplace.
<!-- ha-marketplace:exclude-end -->

1. Install Appliance Binder from the Marketplace. When the install finishes it offers to set the binder up; accept. If you skipped that, go to **Settings**, **Devices & services**, **Add integration**, and search for **Appliance Binder**. There is nothing to configure. Only one binder can be added.
2. **Appliance Binder** appears in the sidebar. Open it and use **Add appliance**, or add appliances from the integration's page in Settings.

The page lists the appliances by area, as cards with their newest photo or as rows; **Cards** and **Rows** at the top switch between them, and the browser remembers the choice. **Search** in the header filters the list by name, manufacturer, model, model number, serial number, area or category. Open an appliance to see its details, documents, photos and maintenance; the arrow in the header goes back to the list.

<img src="docs/screenshots/phone-light.png#gh-light-mode-only" width="320" alt="The appliance list as rows on a phone, with a task that is overdue shown in the warning colour">
<!-- ha-marketplace:exclude-start -->
<img src="docs/screenshots/phone-dark.png#gh-dark-mode-only" width="320" alt="The appliance list as rows on a phone, with a task that is overdue shown in the warning colour">
<!-- ha-marketplace:exclude-end -->

## Adding an appliance

Appliances can be added in two places with the same result: **Add appliance** on the Appliance Binder page in the sidebar, open to anyone who is logged in, and **Add appliance** on the integration's page in Settings, which only administrators can open. Every field except the name is optional.

| Field | Notes |
|---|---|
| Name | Shown everywhere. Required. |
| Category | Pick one from the list or type your own. The list has dishwasher, refrigerator, freezer, oven, range, microwave, washer, dryer, furnace, air conditioner, heat pump, water heater, water softener, garbage disposal, range hood, coffee maker, vacuum, lawn mower, snow blower, generator, pressure washer, garage door opener, tool, electronics and other; each comes with suggested maintenance tasks. A typed category is shown as typed, has no suggested tasks, and is offered again when you add the next appliance of that kind. |
| Manufacturer, Model, Model number, Serial number | Shown on the device page. Model is the name as printed on the appliance; model number is the exact number from the rating plate, if different. |
| Area | The device is placed in this area. Moving the device from its device page, like any other device, moves it in the binder too. |
| Purchase date, Purchase price, Retailer | Price is a number in your own currency. |
| Warranty length | In months from the purchase date. Ignored when an end date is given. |
| Warranty end date | Overrides the warranty length. Must not be before the purchase date. |
| Website | The maker's page for the appliance or its support page. Shown as a link on the appliance's page, opening in a new tab. Only `http` and `https` addresses are accepted; `https://` is added when left out. |
| Notes | Free text, up to 5000 characters. |
| Manual (PDF), Photo | Optional first files. More can be added later from the appliance's page. |

**Editing** uses the same form: **Edit** on the appliance's page in the binder, or **Edit appliance** on the integration's page in Settings. Documents and photos are managed on the appliance's page in the binder.

![An appliance's page: details, notes, maintenance tasks, documents and photos](docs/screenshots/appliance-page-light.png#gh-light-mode-only)
<!-- ha-marketplace:exclude-start -->
![An appliance's page: details, notes, maintenance tasks, documents and photos](docs/screenshots/appliance-page-dark.png#gh-dark-mode-only)
<!-- ha-marketplace:exclude-end -->

**Deleting** an appliance removes its device, its entities, its maintenance tasks, its files and its notifications at once, whether you delete it in the binder, on the integration's page in Settings or on the device's own page. The binder's delete dialog lists the files and offers to download them first.

## Documents and photos

Open an appliance in the binder to upload, view, download and delete its files.

- **Documents** are PDFs, labelled as manual, receipt, warranty, service record or other. The name opens the document in the built-in viewer, which has page navigation, zoom, text search, **Open in new tab** and **Download**.
- **Photos** are JPEG, PNG or WebP. In the Companion app, **Take picture** opens the camera. Photos are downscaled to 2048 pixels on the long edge and have location and camera data (EXIF) removed before they are stored. Tap a photo to see it full size, with its pixel size, and rename, delete or download it from there. The newest photo is the appliance's image entity.
- **Accepted files** are PDF, JPEG, PNG and WebP, checked by content rather than by name. Everything else is refused. PDFs can be up to 50 MB and images up to 20 MB or 40 megapixels. iPhones convert HEIC photos to JPEG on upload.
- **Rename** a document from its row, where its type (manual, receipt, and so on) can be changed too, or a photo from its viewer. The file itself keeps its generated name on disk; downloads use the new name.
- **Download** any file from its row, every file of one appliance with **Download all** (a ZIP with an `appliance.json` summary), or the whole binder with **Export binder** at the top of the appliance list (a ZIP with a folder per appliance and a `binder.json` index).

![A manual open in the built-in PDF viewer](docs/screenshots/pdf-viewer-light.png#gh-light-mode-only)
<!-- ha-marketplace:exclude-start -->
![A manual open in the built-in PDF viewer](docs/screenshots/pdf-viewer-dark.png#gh-dark-mode-only)
<!-- ha-marketplace:exclude-end -->

### Where files are kept

Files are stored under `appliance_binder/` in Home Assistant's media folder (`/media` on Home Assistant OS), under generated names, and are served only to logged-in users. Photos also appear in Home Assistant's media browser, under those generated names. On Home Assistant OS, the folder is included in a backup when **Media** is selected.

To keep files on a NAS, mount it under **Settings**, **System**, **Storage**, **Network storage** with usage **Media**, then set the integration's **Storage folder** option to a folder on that mount. Changing the folder does not move existing files.

Names, dates, warranty terms, maintenance tasks and the file list are kept in Home Assistant's own storage (`.storage/`), which every backup includes.

### How much space is used

The top of the appliance list shows the total ("2.4 MB in 5 files"), the split between documents and photos, and a bar of the binder's files against the free space on the disk that holds the storage folder. Each appliance's page shows its own total next to its other details, and the dashboard card shows it with the file counts.

The same figures are the **Storage used** sensor on the Appliance Binder device, in megabytes with the counts as attributes. A history graph card shows how the binder grows over time, and an automation can warn when it passes a size you choose. Each appliance also has a **Storage used** sensor, turned off by default; enable it from the device page.

## Maintenance

Each appliance's page has a **Maintenance** section.

- **Add task** asks for the task's name, how often in days (1 to 3660), when it was last done (defaults to today, can be left empty), and notes. Below the list, suggested tasks for that kind of appliance are added with one tap.
- **Done today** logs the task as done and moves the next due date forward.
- **History** under a task lists the dates it was logged and any note, up to the last 50 entries.
- **Edit** changes the name, interval, last done date or notes. **Remove** deletes the task and its history.

A task is due on its last done date plus the interval. A task that has never been logged has no due date until it is logged once.

**Notifications.** On the day a task is due, Home Assistant shows a notification with a link to the appliance. It is cleared when the task is logged or removed. The **Notify in Home Assistant when maintenance is due** option turns this off.

**Reminders on your phone.** The integration installs the **Appliance maintenance reminder** blueprint under **Settings**, **Automations & scenes**, **Blueprints**. Create an automation from it, pick the phone to notify (it must run the Companion app) and how far ahead to send the reminder, entered as a negative offset: -6 days -15 hours sends it at 9 in the morning a week before, since a due date starts at midnight. The reminder names the appliance and task and opens the appliance's page when tapped. The blueprint is copied once, so your edits to it are kept.

## Entities

Every appliance device has:

| Entity | Notes |
|---|---|
| Purchase date (date) | Can be set from the entity or an automation. |
| Warranty end (sensor) | Date, or unknown without a warranty. |
| Warranty days left (sensor) | Counts down daily and goes negative once the warranty has ended. |
| Under warranty (binary sensor) | |
| Photo (image) | The newest photo. |
| Next maintenance (sensor) | The soonest due date across the appliance's tasks, with the task name as an attribute. |
| Storage used (sensor) | Space taken by the appliance's files, in megabytes. Off by default. |
| *Task* done (button) | One per maintenance task. Pressing it logs the task as done today. |

![An appliance's device page in Settings, with its sensors, the task buttons under Controls and the purchase date under Configuration](docs/screenshots/device-page-light.png#gh-light-mode-only)
<!-- ha-marketplace:exclude-start -->
![An appliance's device page in Settings, with its sensors, the task buttons under Controls and the purchase date under Configuration](docs/screenshots/device-page-dark.png#gh-dark-mode-only)
<!-- ha-marketplace:exclude-end -->

The **Appliance Binder** service device has: **Appliances** (count), **Warranties ending within 30 days** (count), **Maintenance due** (count of due tasks, with their names as an attribute), **Storage used** (megabytes, with file counts, bytes per kind and the disk's free space as attributes), the **Maintenance** calendar, which holds one all-day event per due date for every task, named "Appliance: Task", and the **Warranties** calendar, with one all-day event on the day each warranty ends, named "Appliance: warranty ends". They are separate so a calendar card can show either without the other. Each event's location field holds the path of the appliance's page in the binder; the reminder blueprint uses it to open the appliance from the phone.

Entities update when something changes in the binder and at midnight, when dates roll over.

## Actions

Automations, scripts and voice assistants can call these actions. Each takes one or more appliance devices and a task name (matched without regard to case).

| Action | Fields |
|---|---|
| `appliance_binder.log_maintenance` | `device_id`, `task`, optional `done_on` (date, default today) and `note` |
| `appliance_binder.add_maintenance_task` | `device_id`, `task`, `interval_days`, optional `last_done` |
| `appliance_binder.remove_maintenance_task` | `device_id`, `task` |

## Dashboard card

Add the **Appliance Binder** card from the dashboard editor and pick an appliance. It shows the name, model, area, next maintenance, warranty, file counts and the latest photo, and opens the appliance's page when tapped.

```yaml
type: custom:appliance-binder-card
appliance_id: 01MAG7R9MP8VTB9ER6KA0Z3ZTX
show_photo: true
```

The appliance ID is in the address of the appliance's page in the binder.

![Three Appliance Binder cards on a dashboard, next to an entities card with the binder's sensors and a calendar card showing the maintenance calendar](docs/screenshots/dashboard-card-light.png#gh-light-mode-only)
<!-- ha-marketplace:exclude-start -->
![Three Appliance Binder cards on a dashboard, next to an entities card with the binder's sensors and a calendar card showing the maintenance calendar](docs/screenshots/dashboard-card-dark.png#gh-dark-mode-only)
<!-- ha-marketplace:exclude-end -->

## Options

Open the integration in **Settings**, **Devices & services** and choose **Configure**.

| Option | Default | Notes |
|---|---|---|
| Storage folder | `appliance_binder` in the media folder | Must be inside a media directory (`/media` on Home Assistant OS, or a folder listed under `media_dirs`) and must already exist. |
| Only administrators can make changes | Off | When off, anyone who is logged in can add appliances, upload and delete files and log maintenance. Viewing, downloading and the whole-binder export stay open to everyone who is logged in, whatever this option says. |
| Notify in Home Assistant when maintenance is due | On | One notification per task on the day it is due, cleared once it is logged. |

Changing an option reloads the integration.

## Removing the integration

Download anything you want to keep with **Export binder** first. Then delete the Appliance Binder entry in **Settings**, **Devices & services**. This removes every appliance device, its entities, the maintenance tasks, their notifications, every stored file and the file index. The storage folder itself is removed when nothing else is in it; anything you put there yourself stays.

Two things are left for you to remove: the **Appliance maintenance reminder** blueprint under **Settings**, **Automations & scenes**, **Blueprints**, and any automations you created from it, which would otherwise wait on a calendar that no longer exists.

Deleting a single appliance, from the binder or from its device page, removes only that appliance's data, files and notifications.

## Limitations

- One binder per Home Assistant.
- Files are PDF, JPEG, PNG and WebP only. No Office documents, no videos.
- Appliances are not shared between Home Assistant instances, and the binder has no import; the export ZIP is for your own records.
- There is no manual lookup or product database. Everything is typed in or uploaded.
- The sidebar page, the card and their messages are in English only. Entity names, the forms in Settings, the actions and the notifications follow Home Assistant's translations.

## Troubleshooting

- **"Appliance Binder is not running"** when adding an appliance, or a repair under **Settings**, **Repairs** says the storage folder cannot be reached: the folder is missing or not readable. Check the **Storage folder** option; with a NAS, check that the mount is connected. The integration retries on its own and the repair clears when the folder is back.
- **"Only administrators can make changes"**: the **Only administrators can make changes** option is on. An administrator can turn it off under Configure.
- **No notification when a task is due**: the option is off, or the task has never been logged, so it has no due date. The notification appears at midnight on the due day and whenever the task is changed.
- **The phone reminder does not arrive**: open the automation created from the blueprint and check that the calendar is the binder's **Maintenance** calendar and the device runs the Companion app. The reminder fires once per due date, the chosen time ahead of midnight.
- **The sidebar entry is missing** after a Home Assistant upgrade: reload the page. If it stays missing, the integration failed to load; see the first item.
- **A file upload fails**: files are checked by content. A PDF renamed from another format, a file over the size limit, or an image over 40 megapixels is refused with a message saying why.

For anything else, [open an issue](https://github.com/tiempo-software/ha-appliance-binder/issues) with the integration's diagnostics download, which has serial numbers and prices redacted, and the installed version from the integration's page in Settings.

<!-- ha-marketplace:exclude-start -->
## Security

- Any logged-in Home Assistant user can view, download, add, edit, upload and delete. An option restricts writes to administrators. Deleting is immediate, so the delete dialog lists the files and offers a download first.
- Uploads are checked by content, not file extension. Size limits apply during the upload, and images are refused by declared pixel count before they are decoded.
- Files are stored under generated names. The original filename is kept as metadata only and never used as a path.
- Files are served through an authenticated view with `nosniff` and a sandboxing Content-Security-Policy. In-page viewers get short-lived signed URLs, the same mechanism Home Assistant uses for camera streams and the media browser.
- Photos have EXIF data removed before storage. Diagnostics redact serial numbers and purchase prices.

The [plan](docs/planning/appliance-binder.md#security-and-privacy) has the full list of threats considered.

## Related projects

- [HAventory](https://github.com/chrreiter/HAventory): a household inventory inside Home Assistant with photo and PDF attachments. Items are inventory records, not Home Assistant devices.
- [Notice Facile](https://github.com/noticefacile/ha-notice-facile): adds a link to the user manual on a device page by looking up brand and model in an online library. Works with appliances added here.
- [Product Warranty](https://github.com/ImTiagoSousa/Warranty): warranty expiry tracking with receipt storage.
- [Homebox Plus](https://github.com/NasserFuchs/ha-homebox-plus): Home Assistant front end for a separate Homebox inventory server.
- [ha-manuals](https://github.com/a-legrand/ha-manuals): stores manuals as files or links and attaches them to existing Home Assistant devices and areas, with search by title, brand, model and tags. No entities, warranties or maintenance.

## Development

See [docs/development.md](docs/development.md) for the toolchain, tests, the local Home Assistant instance, brand images and how to cut a release.

## License

[Apache-2.0](LICENSE), the same license as Home Assistant and the bundled PDF.js.
<!-- ha-marketplace:exclude-end -->
