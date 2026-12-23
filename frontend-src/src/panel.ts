import { LitElement, css, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import {
  deleteAppliance,
  deleteFile,
  fetchAppliances,
  fetchConfig,
  signArchive,
  signExport,
  signFile,
  subscribeUpdates,
  updateFile,
  uploadFile,
} from "./api";
import "./appliance-form";
import { formatBytes, formatDate, nextTaskLine, warrantyText } from "./format";
import { categoryLabel, DOCUMENT_TYPES } from "./labels";
import "./maintenance";
import "./pdf-viewer";
import type { Appliance, BinderConfig, FileFields, HomeAssistant, MaintenanceTask, PanelInfo, Route, StorageUsage, StoredFile } from "./types";

// Re-sign a URL this long before it expires, and check this often.
const SIGNED_URL_MARGIN_MS = 60_000;
const RESIGN_INTERVAL_MS = 5 * 60_000;
// While the integration reloads after an options change or at startup, its
// commands answer "not loaded" for a moment. Retry this often, this many
// times, before showing the message.
const RELOAD_RETRY_MS = 500;
const RELOAD_RETRIES = 20;

// An open document or photo, with signed URLs and when they expire.
interface Viewer {
  file: StoredFile;
  url: string;
  linkUrl: string;
  downloadUrl: string;
  expires: number;
}

interface Confirmation {
  title: string;
  body: string;
  files: StoredFile[];
  downloadAll: Appliance | null;
  action: () => Promise<void>;
  label?: string;
}

// The rename dialog's working copy.
interface FileEdit {
  file: StoredFile;
  name: string;
  documentType: string;
  error: string;
}

// Errors from callWS are plain objects with code and message, not Error instances.
const errorText = (err: unknown): string =>
  err instanceof Error ? err.message : ((err as { message?: string })?.message ?? String(err));

// The frontend's own menu button is not a public API. Use it when it is
// there; otherwise a plain button that asks the frontend to open the sidebar.
const hasMenuButton = () => Boolean(customElements.get("ha-menu-button"));
const MENU_ICON = "M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z";
// How the appliances are listed; remembered in this browser.
type ListView = "cards" | "rows";
const VIEW_KEY = "appliance_binder.view";
const storedView = (): ListView => {
  try {
    return localStorage.getItem(VIEW_KEY) === "rows" ? "rows" : "cards";
  } catch {
    return "cards";
  }
};

const BACK_ICON = "M20,11V13H8L13.5,18.5L12.08,19.92L4.16,12L12.08,4.08L13.5,5.5L8,11H20Z";

const warrantyEndingSoon = (a: Appliance): boolean =>
  a.warranty_days_left !== null && a.warranty_days_left >= 0 && a.warranty_days_left <= 30;

/**
 * The line under an appliance's name in the list. What needs attention comes
 * first: a task that is due, then a warranty about to end; otherwise the next
 * task, muted. Nothing when there is nothing to say.
 */
function listLine(a: Appliance): { text: string; due: boolean } | null {
  const next = nextTaskLine(a);
  if (next?.due) return next;
  if (warrantyEndingSoon(a)) return { text: warrantyText(a), due: true };
  return next;
}

/** The appliance's image: its newest photo, if it has one. */
const newestPhoto = (a: Appliance): StoredFile | null =>
  a.files.filter((f) => f.kind === "photo").reduce<StoredFile | null>((best, f) => (!best || f.uploaded_at > best.uploaded_at ? f : best), null);

/** A website only if it is an http(s) address the browser can parse; shown without the scheme. */
function websiteLink(value: string | null): { href: string; label: string } | null {
  if (!value) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  const label = `${url.host}${url.pathname}${url.search}`.replace(/\/$/, "");
  return { href: url.href, label };
}

export class ApplianceBinderPanel extends LitElement {
  @property({ attribute: false }) hass!: HomeAssistant;
  @property({ type: Boolean }) narrow = false;
  @property({ attribute: false }) route!: Route;
  @property({ attribute: false }) panel!: PanelInfo;

  @state() private _appliances: Appliance[] = [];
  @state() private _config: BinderConfig | null = null;
  @state() private _selectedId: string | null = null;
  @state() private _search = "";
  @state() private _view: ListView = storedView();
  @state() private _viewer: Viewer | null = null;
  private _resignTimer = 0;
  @state() private _photoUrls = new Map<string, { url: string; expires: number }>();
  @state() private _busy = "";
  @state() private _error = "";
  @state() private _uploadType = "manual";
  // undefined: form closed. null: adding. An appliance: editing it.
  @state() private _editing: Appliance | null | undefined = undefined;
  @state() private _confirm: Confirmation | null = null;
  @state() private _fileEdit: FileEdit | null = null;
  private _retryTimer = 0;

  private _unsubscribe?: Promise<() => void>;
  private _loaded = false;

  static styles = css`
    :host {
      display: block;
      height: 100vh;
      height: 100dvh;
      background: var(--primary-background-color);
      color: var(--primary-text-color);
      font-family: var(--ha-font-family-body, Roboto, sans-serif);
    }
    header button.menu,
    header button.back {
      background: none;
      border: none;
      color: inherit;
      padding: 8px;
      margin: 0 4px 0 -8px;
      cursor: pointer;
      display: flex;
    }
    header {
      display: flex;
      align-items: center;
      gap: 12px;
      height: 56px;
      padding: 0 16px;
      background: var(--app-header-background-color, var(--primary-color));
      color: var(--app-header-text-color, var(--text-primary-color, white));
    }
    header h1 {
      font-size: 20px;
      font-weight: 400;
      margin: 0;
      flex: 1;
    }
    header a.help {
      color: inherit;
      font-size: 14px;
      text-decoration: none;
      border-bottom: 1px solid currentColor;
    }
    /* Drawn in the header's own text colour so it reads as a field on a light
       header as well as a coloured one. */
    header input {
      font: inherit;
      padding: 6px 10px;
      border-radius: 4px;
      border: 1px solid color-mix(in srgb, currentColor 45%, transparent);
      background: color-mix(in srgb, currentColor 6%, transparent);
      color: inherit;
      min-width: 0;
      width: 220px;
    }
    header input::placeholder {
      color: inherit;
      opacity: 0.7;
    }
    header input:focus {
      outline: none;
      border-color: currentColor;
    }
    .body {
      height: calc(100% - 56px);
      overflow: auto;
    }
    .toolbar {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }
    .toolbar .spacer {
      flex: 1;
    }
    /* The binder's size, then how much of the disk's remaining room it takes. */
    .storage {
      display: flex;
      align-items: center;
      gap: 6px 16px;
      flex-wrap: wrap;
      margin-bottom: 20px;
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    .storage .total {
      color: var(--primary-text-color);
    }
    .storage .bar {
      width: 140px;
      height: 6px;
      border-radius: 3px;
      overflow: hidden;
      background: var(--divider-color);
    }
    .storage .bar span {
      display: block;
      height: 100%;
      min-width: 2px;
      background: var(--primary-color);
    }
    /* Cards or rows: two buttons that look like one control. */
    .views {
      display: inline-flex;
      border: 1px solid var(--primary-color);
      border-radius: 4px;
      overflow: hidden;
    }
    .views button {
      font: inherit;
      font-size: 13px;
      padding: 6px 12px;
      border: none;
      background: none;
      color: var(--primary-color);
      cursor: pointer;
    }
    .views button + button {
      border-left: 1px solid var(--primary-color);
    }
    .views button[aria-pressed="true"] {
      background: var(--primary-color);
      color: var(--text-primary-color, white);
    }
    .rows {
      border-top: 1px solid var(--divider-color);
    }
    .row {
      display: flex;
      align-items: center;
      gap: 12px;
      width: 100%;
      padding: 8px 4px;
      border: none;
      border-bottom: 1px solid var(--divider-color);
      background: none;
      font: inherit;
      color: inherit;
      text-align: left;
      cursor: pointer;
    }
    .row:hover,
    .row:focus-visible {
      background: var(--secondary-background-color);
    }
    .row .thumb {
      flex: none;
      width: 48px;
      height: 48px;
      border-radius: 4px;
      overflow: hidden;
      background: var(--secondary-background-color);
    }
    .row .thumb img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }
    .row .text {
      flex: 1;
      min-width: 0;
      display: flex;
      flex-direction: column;
      gap: 2px;
    }
    .row .text span,
    .row .status {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .row .sub {
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    .row .status {
      flex: none;
      max-width: 40%;
    }
    .row .sub.due {
      color: var(--warning-color, #c77700);
    }
    /* On a phone the row has no room for a second column unless it needs attention. */
    :host([narrow]) .row .status:not(.due) {
      display: none;
    }
    .area {
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--secondary-text-color);
      margin: 20px 0 8px;
    }
    .area:first-of-type {
      margin-top: 0;
    }
    .title {
      display: flex;
      align-items: baseline;
      gap: 12px;
      flex-wrap: wrap;
    }
    .title h1 {
      flex: 1;
    }
    .dialog-scrim {
      position: fixed;
      inset: 0;
      z-index: 20;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 12px;
      background: rgba(0, 0, 0, 0.4);
    }
    .dialog {
      width: 100%;
      max-width: 480px;
      max-height: 90vh;
      overflow: auto;
      box-sizing: border-box;
      background: var(--card-background-color);
      border-radius: 8px;
      padding: 20px 24px 16px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.3);
    }
    .dialog h2 {
      font-size: 20px;
      font-weight: 400;
      margin: 0 0 12px;
    }
    .dialog ul {
      margin: 8px 0 0;
      padding-left: 20px;
      color: var(--secondary-text-color);
    }
    .dialog .buttons {
      display: flex;
      gap: 8px;
      justify-content: flex-end;
      flex-wrap: wrap;
      margin-top: 20px;
    }
    .dialog .buttons .spacer {
      flex: 1;
    }
    .dialog button {
      font: inherit;
      border-radius: 4px;
      padding: 8px 16px;
      cursor: pointer;
      border: 1px solid var(--primary-color);
      color: var(--primary-color);
      background: none;
    }
    .dialog button.danger {
      border-color: var(--error-color);
      background: var(--error-color);
      color: white;
    }
    .dialog button.primary {
      background: var(--primary-color);
      color: var(--text-primary-color, white);
    }
    .dialog label {
      display: flex;
      flex-direction: column;
      gap: 4px;
      margin-top: 12px;
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    .dialog input, .dialog select {
      font: inherit;
      font-size: 15px;
      color: var(--primary-text-color);
      background: var(--primary-background-color);
      border: 1px solid var(--divider-color);
      border-radius: 4px;
      padding: 8px 10px;
      min-width: 0;
      box-sizing: border-box;
    }
    .dialog input:focus, .dialog select:focus {
      outline: 2px solid var(--primary-color);
      outline-offset: -1px;
    }
    main {
      padding: 24px;
      max-width: 1200px;
    }
    main.detail {
      max-width: 900px;
    }
    :host([narrow]) main {
      padding: 16px;
    }
    .empty {
      padding: 48px 24px;
      color: var(--secondary-text-color);
      text-align: center;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
      gap: 16px;
    }
    /* Two cards across on a phone. */
    :host([narrow]) .grid {
      grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
      gap: 12px;
    }
    .card {
      display: flex;
      flex-direction: column;
      align-items: stretch;
      text-align: left;
      font: inherit;
      color: inherit;
      padding: 0;
      border: 1px solid var(--divider-color);
      border-radius: var(--ha-card-border-radius, 12px);
      background: var(--card-background-color);
      overflow: hidden;
      cursor: pointer;
    }
    .card:hover,
    .card:focus-visible {
      border-color: var(--primary-color);
    }
    .card .image {
      position: relative;
      aspect-ratio: 4 / 3;
      background: var(--secondary-background-color);
      color: var(--secondary-text-color);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 13px;
    }
    /* Absolute, so a tall photo cannot stretch the box past its aspect ratio. */
    .card .image img {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      object-fit: cover;
    }
    .card .text {
      padding: 10px 12px 12px;
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;
    }
    .card .text span {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .card .text .sub {
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    .card .text .sub.due {
      color: var(--warning-color, #c77700);
    }
    main h1 {
      font-size: 24px;
      font-weight: 400;
      margin: 0 0 4px;
    }
    .subtitle {
      color: var(--secondary-text-color);
      margin-bottom: 16px;
    }
    dl {
      display: grid;
      grid-template-columns: max-content 1fr;
      gap: 6px 16px;
      margin: 0 0 24px;
    }
    dt {
      color: var(--secondary-text-color);
    }
    dd {
      margin: 0;
      min-width: 0;
      overflow-wrap: anywhere;
    }
    dd a {
      color: var(--primary-color);
    }
    section {
      margin-bottom: 28px;
    }
    section h2 {
      font-size: 16px;
      font-weight: 500;
      margin: 0 0 8px;
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }
    section h2 .spacer {
      flex: 1;
    }
    .actions {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
    }
    button.action, label.action, a.action, select.action {
      font: inherit;
      white-space: nowrap;
      color: var(--primary-color);
      background: none;
      border: 1px solid var(--primary-color);
      border-radius: 4px;
      padding: 6px 12px;
      cursor: pointer;
      text-decoration: none;
    }
    .select {
      position: relative;
      display: inline-flex;
    }
    select.action {
      appearance: none;
      -webkit-appearance: none;
      padding-right: 32px;
      background-color: var(--card-background-color);
    }
    /* Chevron in the control's own colour, centred in the right padding. */
    .select::after {
      content: "";
      position: absolute;
      right: 13px;
      top: 50%;
      width: 7px;
      height: 7px;
      border-right: 2px solid var(--primary-color);
      border-bottom: 2px solid var(--primary-color);
      transform: translateY(-70%) rotate(45deg);
      pointer-events: none;
    }
    select.action option {
      color: var(--primary-text-color);
      background: var(--card-background-color);
    }
    button.quiet {
      font: inherit;
      color: var(--secondary-text-color);
      background: none;
      border: none;
      padding: 4px 8px;
      cursor: pointer;
    }
    button.quiet.danger:hover {
      color: var(--error-color);
    }
    label.action input {
      display: none;
    }
    .doc {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 10px 0;
      border-top: 1px solid var(--divider-color);
    }
    .doc:last-child {
      border-bottom: 1px solid var(--divider-color);
    }
    /* The name opens the document: it is the row's main action, so it reads as a link. */
    .doc .name {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      text-align: left;
      font: inherit;
      color: var(--primary-color);
      background: none;
      border: none;
      padding: 4px 0;
      cursor: pointer;
    }
    .doc .name:hover,
    .doc .name:focus-visible {
      text-decoration: underline;
    }
    .doc .meta {
      color: var(--secondary-text-color);
      font-size: 13px;
    }
    :host([narrow]) .doc {
      flex-wrap: wrap;
      row-gap: 4px;
    }
    :host([narrow]) .doc .name {
      flex-basis: 100%;
    }
    .photos {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
      gap: 12px;
    }
    .photo {
      position: relative;
      aspect-ratio: 1;
      overflow: hidden;
      border-radius: 4px;
      background: var(--secondary-background-color);
    }
    .photo img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      cursor: pointer;
      display: block;
    }
    .overlay {
      position: fixed;
      inset: 0;
      z-index: 10;
      background: var(--primary-background-color);
    }
    .overlay.image {
      display: flex;
      flex-direction: column;
      background: rgba(0, 0, 0, 0.92);
      color: white;
    }
    .overlay.image .bar {
      display: flex;
      gap: 12px;
      padding: 12px 16px;
      align-items: center;
    }
    .overlay.image .bar span {
      flex: 1;
    }
    .overlay.image .bar button, .overlay.image .bar a {
      font: inherit;
      color: white;
      background: none;
      border: 1px solid rgba(255, 255, 255, 0.5);
      border-radius: 4px;
      padding: 4px 10px;
      cursor: pointer;
      text-decoration: none;
    }
    .overlay.image img {
      flex: 1;
      min-height: 0;
      object-fit: contain;
      width: 100%;
    }
    .note {
      padding: 8px 12px;
      border-radius: 4px;
      margin-bottom: 16px;
      background: var(--secondary-background-color);
    }
    .note.error {
      color: var(--error-color);
    }
    pre.notes {
      white-space: pre-wrap;
      font: inherit;
      margin: 0;
    }
  `;

  connectedCallback(): void {
    super.connectedCallback();
    this.toggleAttribute("narrow", this.narrow);
    // Signed URLs expire; a panel left open on a tablet must not show broken
    // photos or dead download links.
    this._resignTimer = window.setInterval(() => {
      void this._loadThumbnails();
      void this._resignViewer();
    }, RESIGN_INTERVAL_MS);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    void this._unsubscribe?.then((unsub) => unsub());
    this._unsubscribe = undefined;
    this._loaded = false;
    window.clearInterval(this._resignTimer);
    window.clearTimeout(this._retryTimer);
  }

  protected willUpdate(changed: Map<string, unknown>): void {
    if (changed.has("narrow")) this.toggleAttribute("narrow", this.narrow);
    if (changed.has("hass") && this.hass && !this._loaded) {
      this._loaded = true;
      void this._refresh();
      this._unsubscribe = subscribeUpdates(this.hass, () => void this._refresh());
    }
    if (changed.has("route") && this.route) {
      const id = this.route.path.split("/").filter(Boolean)[0] ?? null;
      if (id !== this._selectedId) this._selectedId = id;
    }
  }

  private async _refresh(attempt = 0): Promise<void> {
    window.clearTimeout(this._retryTimer);
    try {
      const [config, appliances] = await Promise.all([fetchConfig(this.hass), fetchAppliances(this.hass)]);
      this._config = config;
      this._appliances = appliances;
      this._error = "";
      void this._loadThumbnails();
    } catch (err) {
      if ((err as { code?: string }).code === "not_loaded" && attempt < RELOAD_RETRIES) {
        this._retryTimer = window.setTimeout(() => void this._refresh(attempt + 1), RELOAD_RETRY_MS);
        return;
      }
      this._error = errorText(err);
    }
  }

  /**
   * Sign (or re-sign) the URLs of the photos on screen: every photo of the
   * selected appliance, or the newest photo of each appliance for the grid.
   */
  private async _loadThumbnails(): Promise<void> {
    const selected = this._selected;
    let photos: StoredFile[];
    if (selected) {
      photos = selected.files.filter((f) => f.kind === "photo");
    } else {
      photos = this._appliances.map(newestPhoto).filter((f): f is StoredFile => f !== null);
    }
    // Keep what is still on file; drop URLs of photos that were deleted.
    const known = new Set(this._appliances.flatMap((a) => a.files.map((f) => f.file_id)));
    const urls = new Map([...this._photoUrls].filter(([id]) => known.has(id)));
    const now = Date.now();
    for (const photo of photos) {
      const current = urls.get(photo.file_id);
      if (current && current.expires > now + SIGNED_URL_MARGIN_MS) continue;
      const { url, expires_in } = await signFile(this.hass, photo.file_id);
      urls.set(photo.file_id, { url: this.hass.hassUrl(url), expires: now + expires_in * 1000 });
    }
    this._photoUrls = urls;
  }

  private get _selected(): Appliance | null {
    return this._appliances.find((a) => a.appliance_id === this._selectedId) ?? null;
  }

  private _select(id: string | null): void {
    this._selectedId = id;
    const path = id ? `/${this.panel.url_path}/${id}` : `/${this.panel.url_path}`;
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed"));
    void this._loadThumbnails();
  }

  private async _open(file: StoredFile): Promise<void> {
    const links = await this._signViewer(file);
    this._viewer = { file, url: links.linkUrl, ...links };
  }

  private async _signViewer(file: StoredFile): Promise<Omit<Viewer, "file" | "url">> {
    const [inline, download] = await Promise.all([
      signFile(this.hass, file.file_id),
      signFile(this.hass, file.file_id, true),
    ]);
    return {
      linkUrl: this.hass.hassUrl(inline.url),
      downloadUrl: this.hass.hassUrl(download.url),
      expires: Date.now() + Math.min(inline.expires_in, download.expires_in) * 1000,
    };
  }

  /** Re-sign the open viewer's links before they expire. The loaded document is kept. */
  private async _resignViewer(): Promise<void> {
    const viewer = this._viewer;
    if (!viewer || viewer.expires > Date.now() + RESIGN_INTERVAL_MS + SIGNED_URL_MARGIN_MS) return;
    const links = await this._signViewer(viewer.file);
    if (this._viewer?.file.file_id === viewer.file.file_id) this._viewer = { ...this._viewer, ...links };
  }

  private async _download(file: StoredFile): Promise<void> {
    const { url } = await signFile(this.hass, file.file_id, true);
    this._navigate(this.hass.hassUrl(url));
  }

  private async _downloadAll(appliance: Appliance): Promise<void> {
    const { url } = await signArchive(this.hass, appliance.appliance_id);
    this._navigate(this.hass.hassUrl(url));
  }

  private _navigate(url: string): void {
    const a = document.createElement("a");
    a.href = url;
    a.rel = "noopener";
    a.download = "";
    a.click();
  }

  private _delete(file: StoredFile): void {
    this._confirm = {
      title: file.kind === "photo" ? "Delete this photo?" : `Delete "${file.original_name}"?`,
      body: "It is deleted right away. Download it first if you want to keep a copy.",
      files: [],
      downloadAll: null,
      action: async () => {
        await deleteFile(this.hass, file.file_id);
        if (this._viewer?.file.file_id === file.file_id) this._viewer = null;
        await this._refresh();
      },
    };
  }

  private async _editFile(file: StoredFile): Promise<void> {
    this._fileEdit = { file, name: file.original_name, documentType: file.document_type ?? "other", error: "" };
    await this.updateComplete;
    this.renderRoot.querySelector<HTMLInputElement>("input[name=file-name]")?.select();
  }

  private async _saveFile(event: Event): Promise<void> {
    event.preventDefault();
    const edit = this._fileEdit;
    if (!edit || this._busy) return;
    const name = edit.name.trim();
    if (!name) {
      this._fileEdit = { ...edit, error: "Enter a name." };
      return;
    }
    const fields: FileFields = {};
    if (name !== edit.file.original_name) fields.name = name;
    if (edit.file.kind === "document" && edit.documentType !== (edit.file.document_type ?? "other")) fields.document_type = edit.documentType;
    if (!Object.keys(fields).length) {
      this._fileEdit = null;
      return;
    }
    this._busy = "Saving…";
    try {
      const updated = await updateFile(this.hass, edit.file.file_id, fields);
      if (this._viewer?.file.file_id === updated.file_id) this._viewer = { ...this._viewer, file: updated };
      this._fileEdit = null;
      await this._refresh();
    } catch (err) {
      this._fileEdit = { ...edit, error: errorText(err) };
    } finally {
      this._busy = "";
    }
  }

  private _removeTask(task: MaintenanceTask, remove: () => Promise<unknown>): void {
    this._confirm = {
      title: `Remove "${task.name}"?`,
      body: task.history.length ? "Its log of when it was done goes with it." : "",
      files: [],
      downloadAll: null,
      label: "Remove",
      action: async () => {
        await remove();
        await this._refresh();
      },
    };
  }

  private _deleteAppliance(a: Appliance): void {
    this._confirm = {
      title: `Delete ${a.name}?`,
      body: a.files.length
        ? `${a.name} and ${a.files.length === 1 ? "its file" : `its ${a.files.length} files`} are deleted right away. Download them first if you want to keep them.`
        : `${a.name} is deleted right away.`,
      files: a.files,
      downloadAll: a.files.length ? a : null,
      action: async () => {
        await deleteAppliance(this.hass, a.appliance_id);
        if (this._selectedId === a.appliance_id) this._select(null);
        await this._refresh();
      },
    };
  }

  private async _runConfirmed(): Promise<void> {
    const confirmation = this._confirm;
    if (!confirmation || this._busy) return;
    this._busy = confirmation.label === "Remove" ? "Removing…" : "Deleting…";
    try {
      await confirmation.action();
      this._confirm = null;
    } catch (err) {
      this._error = errorText(err);
      this._confirm = null;
    } finally {
      this._busy = "";
    }
  }

  private async _export(): Promise<void> {
    const { url } = await signExport(this.hass);
    this._navigate(this.hass.hassUrl(url));
  }

  private async _saved(event: CustomEvent<{ applianceId: string }>): Promise<void> {
    this._editing = undefined;
    await this._refresh();
    if (this._selectedId !== event.detail.applianceId) this._select(event.detail.applianceId);
  }

  private async _upload(event: Event, documentType: string): Promise<void> {
    const input = event.target as HTMLInputElement;
    const appliance = this._selected;
    const files = input.files;
    if (!appliance || !files?.length) return;
    this._error = "";
    try {
      for (const file of Array.from(files)) {
        this._busy = `Uploading ${file.name}…`;
        await uploadFile(this.hass, appliance.appliance_id, file, documentType);
      }
      await this._refresh();
    } catch (err) {
      this._error = errorText(err);
    } finally {
      this._busy = "";
      input.value = "";
    }
  }

  private get _filtered(): Appliance[] {
    const q = this._search.trim().toLowerCase();
    if (!q) return this._appliances;
    return this._appliances.filter((a) =>
      [a.name, a.manufacturer, a.model, a.model_id, a.serial_number, a.area_name, categoryLabel(a.category)]
        .filter(Boolean)
        .some((v) => (v as string).toLowerCase().includes(q)),
    );
  }

  protected render() {
    const selected = this._selected;
    return html`
      <header>
        ${selected ? this._renderBackButton() : this.narrow ? this._renderMenuButton() : nothing}
        <h1>Appliance Binder</h1>
        ${!selected
          ? html`<input
              type="search"
              placeholder="Search"
              aria-label="Search appliances"
              .value=${this._search}
              @input=${(e: Event) => { this._search = (e.target as HTMLInputElement).value; }}
            />`
          : nothing}
        ${this._config?.help_url
          ? html`<a class="help" href=${this._config.help_url} target="_blank" rel="noopener noreferrer">Help</a>`
          : nothing}
      </header>
      <div class="body">${selected ? this._renderDetail(selected) : this._renderList()}</div>
      ${this._viewer ? this._renderViewer(this._viewer) : nothing}
      ${this._editing !== undefined
        ? html`<ab-appliance-form
            .hass=${this.hass}
            .appliance=${this._editing}
            .areas=${this._config?.areas ?? []}
            .categoriesInUse=${this._config?.categories_in_use ?? []}
            ?narrow=${this.narrow}
            @saved=${this._saved}
            @cancel=${() => { this._editing = undefined; }}
          ></ab-appliance-form>`
        : nothing}
      ${this._confirm ? this._renderConfirm(this._confirm) : nothing}
      ${this._fileEdit ? this._renderFileEdit(this._fileEdit) : nothing}
    `;
  }

  private _renderFileEdit(edit: FileEdit) {
    const close = () => { if (!this._busy) this._fileEdit = null; };
    return html`<div class="dialog-scrim" @click=${(e: Event) => { if (e.target === e.currentTarget) close(); }}>
      <form class="dialog" role="dialog" aria-labelledby="file-edit-title" @submit=${this._saveFile}
        @keydown=${(e: KeyboardEvent) => { if (e.key === "Escape") close(); }}>
        <h2 id="file-edit-title">${edit.file.kind === "photo" ? "Rename photo" : "Rename document"}</h2>
        ${edit.error ? html`<div class="note error" role="alert">${edit.error}</div>` : nothing}
        <label>
          Name
          <input name="file-name" maxlength="255" autocomplete="off" .value=${edit.name}
            @input=${(e: Event) => { this._fileEdit = { ...edit, name: (e.target as HTMLInputElement).value, error: "" }; }} />
        </label>
        ${edit.file.kind === "document"
          ? html`<label>
              Type
              <select .value=${edit.documentType} @change=${(e: Event) => { this._fileEdit = { ...edit, documentType: (e.target as HTMLSelectElement).value }; }}>
                ${Object.entries(DOCUMENT_TYPES).map(([k, v]) => html`<option value=${k} ?selected=${k === edit.documentType}>${v}</option>`)}
              </select>
            </label>`
          : nothing}
        ${this._busy ? html`<div class="note" style="margin-top: 12px">${this._busy}</div>` : nothing}
        <div class="buttons">
          <button type="button" @click=${close} ?disabled=${!!this._busy}>Cancel</button>
          <button type="submit" class="primary" ?disabled=${!!this._busy}>Save</button>
        </div>
      </form>
    </div>`;
  }

  private _renderConfirm(c: Confirmation) {
    return html`<div class="dialog-scrim" @click=${(e: Event) => { if (e.target === e.currentTarget && !this._busy) this._confirm = null; }}>
      <div class="dialog" role="dialog" aria-labelledby="confirm-title">
        <h2 id="confirm-title">${c.title}</h2>
        ${c.body ? html`<div>${c.body}</div>` : nothing}
        ${c.files.length
          ? html`<ul>
              ${c.files.map((f) => html`<li>${f.original_name}${f.kind === "document" ? ` (${DOCUMENT_TYPES[f.document_type ?? "other"]})` : ""}</li>`)}
            </ul>`
          : nothing}
        ${this._busy ? html`<div class="note" style="margin-top: 12px">${this._busy}</div>` : nothing}
        <div class="buttons">
          ${c.downloadAll ? html`<button @click=${() => this._downloadAll(c.downloadAll!)}>Download all</button>` : nothing}
          <span class="spacer"></span>
          <button @click=${() => { this._confirm = null; }} ?disabled=${!!this._busy}>Cancel</button>
          <button class="danger" @click=${this._runConfirmed} ?disabled=${!!this._busy}>${c.label ?? "Delete"}</button>
        </div>
      </div>
    </div>`;
  }

  /** How much space the binder's files take, under the appliance list. */
  private _renderMenuButton() {
    if (hasMenuButton()) {
      return html`<ha-menu-button .hass=${this.hass} .narrow=${this.narrow}></ha-menu-button>`;
    }
    return html`<button
      class="menu"
      aria-label="Open the sidebar"
      @click=${() => this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }))}
    >
      <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path fill="currentColor" d=${MENU_ICON}></path></svg>
    </button>`;
  }

  private _renderBackButton() {
    return html`<button class="back" aria-label="All appliances" @click=${() => this._select(null)}>
      <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path fill="currentColor" d=${BACK_ICON}></path></svg>
    </button>`;
  }

  private _renderStorage(storage: StorageUsage) {
    if (!storage.files) return nothing;
    const room = storage.free_bytes !== null ? storage.bytes + storage.free_bytes : null;
    const share = room ? Math.min(100, (storage.bytes / room) * 100) : null;
    const parts = [];
    if (storage.documents) parts.push(`${storage.documents} ${storage.documents === 1 ? "document" : "documents"}, ${formatBytes(storage.document_bytes)}`);
    if (storage.photos) parts.push(`${storage.photos} ${storage.photos === 1 ? "photo" : "photos"}, ${formatBytes(storage.photo_bytes)}`);
    return html`<div class="storage">
      <span><span class="total">${formatBytes(storage.bytes)}</span> in ${storage.files} ${storage.files === 1 ? "file" : "files"}</span>
      <span>${parts.join(" · ")}</span>
      ${share !== null && storage.free_bytes !== null
        ? html`<span class="bar" role="img" aria-label=${`${share.toFixed(1)}% of the disk's remaining space`}>
              <span style=${`width:${share}%`}></span>
            </span>
            <span>${formatBytes(storage.free_bytes)} still free on the disk</span>`
        : nothing}
    </div>`;
  }

  private _renderList() {
    const canWrite = this._config?.can_write ?? false;
    const toolbar = html`<div class="toolbar">
      ${canWrite ? html`<button class="action" @click=${() => { this._editing = null; }}>Add appliance</button>` : nothing}
      ${this._appliances.length ? html`<button class="action" @click=${this._export}>Export binder</button>` : nothing}
      ${this._appliances.length
        ? html`<span class="spacer"></span>
            <span class="views" role="group" aria-label="How appliances are listed">
              <button aria-pressed=${this._view === "cards"} @click=${() => this._setView("cards")}>Cards</button>
              <button aria-pressed=${this._view === "rows"} @click=${() => this._setView("rows")}>Rows</button>
            </span>`
        : nothing}
    </div>`;
    if (!this._appliances.length) {
      return html`<main>
        ${toolbar}
        <div class="empty">
          ${canWrite
            ? "No appliances yet."
            : html`No appliances yet.<br />An administrator can add one.`}
        </div>
      </main>`;
    }
    const groups = new Map<string, Appliance[]>();
    for (const a of this._filtered) {
      const key = a.area_name ?? "No area";
      groups.set(key, [...(groups.get(key) ?? []), a]);
    }
    return html`<main>
      ${toolbar}
      ${this._config ? this._renderStorage(this._config.storage) : nothing}
      ${this._error ? html`<div class="note error">${this._error}</div>` : nothing}
      ${groups.size
        ? [...groups.entries()]
            .sort(([a], [b]) => (a === "No area" ? 1 : b === "No area" ? -1 : a.localeCompare(b)))
            .map(([area, items]) => html`<h2 class="area">${area}</h2>${this._view === "rows" ? this._renderRows(items) : this._renderGrid(items)}`)
        : html`<div class="empty">No appliances match.</div>`}
    </main>`;
  }

  private _renderDetail(a: Appliance) {
    const canWrite = this._config?.can_write ?? false;
    const docs = a.files.filter((f) => f.kind === "document");
    const photos = a.files.filter((f) => f.kind === "photo");
    const lang = this.hass.language;
    const model = [a.manufacturer, a.model].filter(Boolean).join(" ");
    return html`<main class="detail">
      ${this._error ? html`<div class="note error">${this._error}</div>` : nothing}
      ${this._busy && !this._confirm && !this._fileEdit ? html`<div class="note">${this._busy}</div>` : nothing}
      <div class="title">
        <h1>${a.name}</h1>
        ${canWrite
          ? html`<span class="actions">
              <button class="action" @click=${() => { this._editing = a; }}>Edit</button>
              <button class="quiet danger" @click=${() => this._deleteAppliance(a)}>Delete</button>
            </span>`
          : nothing}
      </div>
      <div class="subtitle">${[model, a.area_name].filter(Boolean).join(" · ")}</div>
      <dl>
        ${a.model_id ? html`<dt>Model number</dt><dd>${a.model_id}</dd>` : nothing}
        ${a.serial_number ? html`<dt>Serial number</dt><dd>${a.serial_number}</dd>` : nothing}
        ${a.purchase_date
          ? html`<dt>Purchased</dt><dd>${formatDate(a.purchase_date, lang)}${a.retailer ? ` from ${a.retailer}` : ""}${
              a.purchase_price !== null ? ` for ${a.purchase_price.toLocaleString(lang)}` : ""
            }</dd>`
          : nothing}
        ${a.warranty_end
          ? html`<dt>Warranty</dt><dd>${formatDate(a.warranty_end, lang)}. ${warrantyText(a)}</dd>`
          : nothing}
        ${(() => {
          const site = websiteLink(a.website);
          return site
            ? html`<dt>Website</dt><dd><a href=${site.href} target="_blank" rel="noopener noreferrer">${site.label}</a></dd>`
            : nothing;
        })()}
        ${a.files.length
          ? html`<dt>Storage</dt><dd>${formatBytes(a.storage.bytes)} in ${a.storage.files} ${a.storage.files === 1 ? "file" : "files"}</dd>`
          : nothing}
      </dl>
      ${a.notes ? html`<section><h2>Notes</h2><pre class="notes">${a.notes}</pre></section>` : nothing}

      <section>
        <ab-maintenance
          .hass=${this.hass}
          .appliance=${a}
          .suggestions=${this._config?.suggested_tasks?.[a.category] ?? []}
          .canWrite=${canWrite}
          ?narrow=${this.narrow}
          @changed=${() => void this._refresh()}
          @remove-task=${(e: CustomEvent<{ task: MaintenanceTask; remove: () => Promise<unknown> }>) => this._removeTask(e.detail.task, e.detail.remove)}
        ></ab-maintenance>
      </section>

      <section>
        <h2>
          Documents
          <span class="spacer"></span>
          ${canWrite
            ? html`
                <span class="select">
                  <select class="action" .value=${this._uploadType} @change=${(e: Event) => { this._uploadType = (e.target as HTMLSelectElement).value; }}>
                    ${Object.entries(DOCUMENT_TYPES).map(([k, v]) => html`<option value=${k}>${v}</option>`)}
                  </select>
                </span>
                <label class="action">Upload PDF<input type="file" accept=".pdf,application/pdf" multiple @change=${(e: Event) => this._upload(e, this._uploadType)} /></label>
              `
            : nothing}
          ${a.files.length ? html`<button class="action" @click=${() => this._downloadAll(a)}>Download all</button>` : nothing}
        </h2>
        ${docs.length
          ? docs.map(
              (f) => html`
                <div class="doc">
                  <button class="name" title=${f.original_name} @click=${() => this._open(f)}>${f.original_name}</button>
                  <span class="meta">${DOCUMENT_TYPES[f.document_type ?? "other"]} · ${formatBytes(f.size)}</span>
                  <button class="quiet" @click=${() => this._download(f)}>Download</button>
                  ${canWrite ? html`<button class="quiet" @click=${() => this._editFile(f)}>Rename</button>` : nothing}
                  ${canWrite ? html`<button class="quiet danger" @click=${() => this._delete(f)}>Delete</button>` : nothing}
                </div>
              `,
            )
          : html`<div class="meta" style="color: var(--secondary-text-color)">No documents.</div>`}
      </section>

      <section>
        <h2>
          Photos
          <span class="spacer"></span>
          ${canWrite
            ? html`
                <label class="action">Add photo<input type="file" accept="image/*" multiple @change=${(e: Event) => this._upload(e, "other")} /></label>
                <label class="action">Take picture<input type="file" accept="image/*" capture="environment" @change=${(e: Event) => this._upload(e, "other")} /></label>
              `
            : nothing}
        </h2>
        ${photos.length
          ? html`<div class="photos">
              ${photos.map(
                (f) => html`
                  <div class="photo">
                    ${this._photoUrls.has(f.file_id)
                      ? html`<img src=${this._photoUrls.get(f.file_id)!.url} alt=${f.original_name} loading="lazy" @click=${() => this._open(f)} />`
                      : nothing}
                  </div>
                `,
              )}
            </div>`
          : html`<div style="color: var(--secondary-text-color)">No photos.</div>`}
      </section>
    </main>`;
  }

  private _setView(view: ListView): void {
    this._view = view;
    try {
      localStorage.setItem(VIEW_KEY, view);
    } catch {
      // Private browsing or a full store: the choice lasts until the page is closed.
    }
  }

  /** Appliances as rows: a small photo, the name and model, and what needs attention. */
  private _renderRows(items: Appliance[]) {
    return html`<div class="rows">
      ${items.map((a) => {
        const photo = newestPhoto(a);
        const url = photo ? this._photoUrls.get(photo.file_id)?.url : undefined;
        const model = [a.manufacturer, a.model].filter(Boolean).join(" ");
        const line = listLine(a);
        return html`<button class="row" @click=${() => this._select(a.appliance_id)}>
          <span class="thumb">${url ? html`<img src=${url} alt="" loading="lazy" />` : nothing}</span>
          <span class="text">
            <span>${a.name}</span>
            ${model ? html`<span class="sub">${model}</span>` : nothing}
          </span>
          ${line ? html`<span class="sub status ${line.due ? "due" : ""}">${line.text}</span>` : nothing}
        </button>`;
      })}
    </div>`;
  }

  /** Appliances as cards: photo, name, model and area, and what needs attention. */
  private _renderGrid(items: Appliance[]) {
    return html`<div class="grid">
      ${items.map((a) => {
        const photo = newestPhoto(a);
        const url = photo ? this._photoUrls.get(photo.file_id)?.url : undefined;
        // The area is the heading above the card, so the card says only what the appliance is.
        const model = [a.manufacturer, a.model].filter(Boolean).join(" ");
        const line = listLine(a);
        return html`<button class="card" @click=${() => this._select(a.appliance_id)}>
          <div class="image">
            ${url ? html`<img src=${url} alt="" loading="lazy" />` : categoryLabel(a.category)}
          </div>
          <div class="text">
            <span>${a.name}</span>
            ${model ? html`<span class="sub">${model}</span>` : nothing}
            ${line ? html`<span class="sub ${line.due ? "due" : ""}">${line.text}</span>` : nothing}
          </div>
        </button>`;
      })}
    </div>`;
  }

  private _renderViewer(viewer: Viewer) {
    const staticUrl = this.panel.config?.static_url ?? "/appliance_binder_static";
    if (viewer.file.kind === "document") {
      return html`<div class="overlay">
        <ab-pdf-viewer
          .src=${viewer.url}
          .staticUrl=${staticUrl}
          .fileName=${viewer.file.original_name}
          .downloadUrl=${viewer.downloadUrl}
          .linkUrl=${viewer.linkUrl}
          @close=${() => { this._viewer = null; }}
        ></ab-pdf-viewer>
      </div>`;
    }
    const canWrite = this._config?.can_write ?? false;
    return html`<div class="overlay image">
      <div class="bar">
        <button @click=${() => { this._viewer = null; }}>Close</button>
        <span>${viewer.file.original_name}${viewer.file.width && viewer.file.height ? ` (${viewer.file.width} × ${viewer.file.height})` : ""}</span>
        ${canWrite ? html`<button @click=${() => this._editFile(viewer.file)}>Rename</button>` : nothing}
        ${canWrite ? html`<button @click=${() => this._delete(viewer.file)}>Delete</button>` : nothing}
        <a href=${viewer.downloadUrl} download=${viewer.file.original_name}>Download</a>
      </div>
      <img src=${viewer.url} alt=${viewer.file.original_name} />
    </div>`;
  }
}

declare global {
  interface HTMLElementTagNameMap {
    "appliance-binder-panel": ApplianceBinderPanel;
  }
}

// Home Assistant re-imports the module when the panel's URL changes on a
// reconnect, so a second definition must not throw.
if (!customElements.get("appliance-binder-panel")) {
  customElements.define("appliance-binder-panel", ApplianceBinderPanel);
}
