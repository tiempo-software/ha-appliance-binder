import { LitElement, css, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import { fetchAppliances, signFile, subscribeUpdates } from "./api";
import { formatBytes } from "./format";
import { CATEGORY_LABELS } from "./labels";
import type { Appliance, HomeAssistant } from "./types";

// Dashboard card: one appliance's summary; tapping it opens the panel.
// Loaded on every page through frontend.add_extra_js_url, so it stays small
// and does not import the panel or PDF.js.

const PANEL_PATH = "/appliance-binder";
const RESIGN_INTERVAL_MS = 5 * 60_000;
const SIGNED_URL_MARGIN_MS = 60_000;

interface CardConfig {
  type: string;
  appliance_id?: string;
  show_photo?: boolean;
}

const warrantyLine = (a: Appliance): string => {
  if (a.warranty_days_left === null) return "";
  if (a.warranty_days_left < 0) return "Warranty ended";
  if (a.warranty_days_left === 0) return "Warranty ends today";
  return `Warranty ends in ${a.warranty_days_left} days`;
};

const maintenanceLine = (a: Appliance): { text: string; due: boolean } | null => {
  const dated = a.tasks.filter((t) => t.days_until_due !== null);
  if (!dated.length) return null;
  const next = dated.reduce((best, t) => ((t.days_until_due ?? 0) < (best.days_until_due ?? 0) ? t : best));
  const d = next.days_until_due ?? 0;
  if (d < 0) return { text: `${next.name} overdue by ${-d} days`, due: true };
  if (d === 0) return { text: `${next.name} due today`, due: true };
  return { text: `${next.name} due in ${d} days`, due: false };
};

const countLine = (a: Appliance): string => {
  const docs = a.files.filter((f) => f.kind === "document").length;
  const photos = a.files.length - docs;
  const parts = [];
  if (docs) parts.push(docs === 1 ? "1 document" : `${docs} documents`);
  if (photos) parts.push(photos === 1 ? "1 photo" : `${photos} photos`);
  const bytes = a.files.reduce((sum, f) => sum + f.size, 0);
  return `${parts.join(", ")} · ${formatBytes(bytes)}`;
};

export class ApplianceBinderCard extends LitElement {
  @property({ attribute: false }) hass!: HomeAssistant;
  @state() private _config: CardConfig | null = null;
  @state() private _appliance: Appliance | null = null;
  @state() private _loaded = false;
  @state() private _unavailable = false;
  @state() private _photo: { fileId: string; url: string; expires: number } | null = null;

  private _unsubscribe?: Promise<() => void>;
  private _timer = 0;
  private _started = false;

  static getStubConfig(): Omit<CardConfig, "type"> {
    return { appliance_id: "" };
  }

  static getConfigElement(): HTMLElement {
    return document.createElement("appliance-binder-card-editor");
  }

  static styles = css`
    ha-card {
      cursor: pointer;
      overflow: hidden;
    }
    .row {
      display: flex;
      align-items: stretch;
      min-height: 88px;
    }
    .photo {
      flex: none;
      width: 112px;
      background: var(--secondary-background-color);
      object-fit: cover;
    }
    .text {
      flex: 1;
      min-width: 0;
      padding: 14px 16px;
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 2px;
    }
    .name {
      font-size: 16px;
      font-weight: 500;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .meta {
      color: var(--secondary-text-color);
      font-size: 13px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .meta.soon {
      color: var(--warning-color, #c77700);
    }
    .empty {
      padding: 16px;
      color: var(--secondary-text-color);
    }
  `;

  setConfig(config: CardConfig): void {
    this._config = config;
    this._appliance = null;
    this._photo = null;
    void this._refresh();
  }

  getCardSize(): number {
    return 2;
  }

  getGridOptions() {
    return { columns: 6, rows: 2, min_columns: 4, min_rows: 2 };
  }

  connectedCallback(): void {
    super.connectedCallback();
    this._timer = window.setInterval(() => void this._refreshPhoto(), RESIGN_INTERVAL_MS);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.clearInterval(this._timer);
    void this._unsubscribe?.then((unsub) => unsub());
    this._unsubscribe = undefined;
    this._started = false;
  }

  protected willUpdate(changed: Map<string, unknown>): void {
    if (changed.has("hass") && this.hass && !this._started) {
      this._started = true;
      void this._refresh();
      this._unsubscribe = subscribeUpdates(this.hass, () => void this._refresh());
    }
  }

  private async _refresh(): Promise<void> {
    if (!this.hass || !this._config) return;
    try {
      const appliances = await fetchAppliances(this.hass);
      this._appliance = appliances.find((a) => a.appliance_id === this._config?.appliance_id) ?? null;
      this._unavailable = false;
    } catch (err) {
      console.error("Appliance Binder card: could not load appliances", err);
      this._appliance = null;
      this._unavailable = true;
    }
    this._loaded = true;
    void this._refreshPhoto();
  }

  private async _refreshPhoto(): Promise<void> {
    const a = this._appliance;
    if (!a || this._config?.show_photo === false) {
      this._photo = null;
      return;
    }
    const photos = a.files.filter((f) => f.kind === "photo");
    if (!photos.length) {
      this._photo = null;
      return;
    }
    const latest = photos.reduce((best, f) => (f.uploaded_at > best.uploaded_at ? f : best));
    const now = Date.now();
    if (this._photo?.fileId === latest.file_id && this._photo.expires > now + SIGNED_URL_MARGIN_MS) return;
    const { url, expires_in } = await signFile(this.hass, latest.file_id);
    this._photo = { fileId: latest.file_id, url: this.hass.hassUrl(url), expires: now + expires_in * 1000 };
  }

  private _open(): void {
    const a = this._appliance;
    history.pushState(null, "", a ? `${PANEL_PATH}/${a.appliance_id}` : PANEL_PATH);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }

  protected render() {
    if (!this._config) return nothing;
    const a = this._appliance;
    if (!a) {
      return html`<ha-card @click=${this._open}>
        <div class="empty">
          ${!this._loaded
            ? ""
            : this._unavailable
              ? "Appliance Binder is not available."
              : this._config.appliance_id
                ? "Appliance not found."
                : "Choose an appliance."}
        </div>
      </ha-card>`;
    }
    const model = [a.manufacturer, a.model].filter(Boolean).join(" ") || CATEGORY_LABELS[a.category] || "";
    const warranty = warrantyLine(a);
    const soon = a.warranty_days_left !== null && a.warranty_days_left >= 0 && a.warranty_days_left <= 30;
    const maintenance = maintenanceLine(a);
    return html`<ha-card @click=${this._open} role="link" tabindex="0" aria-label=${`Open ${a.name} in Appliance Binder`}
      @keydown=${(e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this._open(); } }}>
      <div class="row">
        ${this._photo ? html`<img class="photo" src=${this._photo.url} alt="" />` : nothing}
        <div class="text">
          <div class="name">${a.name}</div>
          ${model ? html`<div class="meta">${model}${a.area_name ? ` · ${a.area_name}` : ""}</div>` : nothing}
          ${maintenance ? html`<div class="meta ${maintenance.due ? "soon" : ""}">${maintenance.text}</div>` : nothing}
          ${warranty ? html`<div class="meta ${soon ? "soon" : ""}">${warranty}</div>` : nothing}
          ${a.files.length ? html`<div class="meta">${countLine(a)}</div>` : nothing}
        </div>
      </div>
    </ha-card>`;
  }
}

/** The card's settings: pick the appliance. */
export class ApplianceBinderCardEditor extends LitElement {
  @property({ attribute: false }) hass!: HomeAssistant;
  @state() private _config: CardConfig | null = null;
  @state() private _appliances: Appliance[] = [];
  private _fetched = false;

  static styles = css`
    label {
      display: flex;
      flex-direction: column;
      gap: 4px;
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    select {
      font: inherit;
      font-size: 15px;
      color: var(--primary-text-color);
      background: var(--card-background-color);
      border: 1px solid var(--divider-color);
      border-radius: 4px;
      padding: 8px 10px;
    }
    .check {
      flex-direction: row;
      align-items: center;
      gap: 8px;
      margin-top: 12px;
      font-size: 14px;
      color: var(--primary-text-color);
    }
  `;

  setConfig(config: CardConfig): void {
    this._config = config;
  }

  protected willUpdate(changed: Map<string, unknown>): void {
    if (changed.has("hass") && this.hass && !this._fetched) {
      this._fetched = true;
      void fetchAppliances(this.hass).then((list) => { this._appliances = list; });
    }
  }

  private _change(patch: Partial<CardConfig>): void {
    const config = { ...this._config!, ...patch };
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }

  protected render() {
    if (!this._config) return nothing;
    const current = this._config.appliance_id ?? "";
    return html`
      <label>
        Appliance
        <select @change=${(e: Event) => this._change({ appliance_id: (e.target as HTMLSelectElement).value })}>
          <option value="" ?selected=${!current}>Choose an appliance</option>
          ${this._appliances.map(
            (a) => html`<option value=${a.appliance_id} ?selected=${a.appliance_id === current}>${a.name}${a.area_name ? ` (${a.area_name})` : ""}</option>`,
          )}
        </select>
      </label>
      <label class="check">
        <input type="checkbox" .checked=${this._config.show_photo !== false} @change=${(e: Event) => this._change({ show_photo: (e.target as HTMLInputElement).checked })} />
        Show the latest photo
      </label>
    `;
  }
}

declare global {
  interface HTMLElementTagNameMap {
    "appliance-binder-card": ApplianceBinderCard;
    "appliance-binder-card-editor": ApplianceBinderCardEditor;
  }
  interface Window {
    customCards?: { type: string; name: string; description: string; preview?: boolean }[];
  }
}

if (!customElements.get("appliance-binder-card")) {
  customElements.define("appliance-binder-card", ApplianceBinderCard);
  customElements.define("appliance-binder-card-editor", ApplianceBinderCardEditor);
  window.customCards = window.customCards ?? [];
  window.customCards.push({
    type: "appliance-binder-card",
    name: "Appliance Binder",
    description: "One appliance, with its next maintenance, warranty and files. Tap it to open the appliance.",
  });
}
