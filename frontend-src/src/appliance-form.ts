import { LitElement, css, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import { createAppliance, updateAppliance, uploadFile } from "./api";
import { CATEGORY_LABELS, categoryLabel } from "./labels";
import type { Appliance, ApplianceFields, Area, HomeAssistant } from "./types";

type Field = keyof ApplianceFields;

const TEXT_MAX = 200;
const NOTES_MAX = 5000;
const WEBSITE_MAX = 2000;

const CATEGORY_MAX = 60;

// The form holds the category as the text shown in the field: the name of a
// built-in one, or whatever was typed. The server maps a name to its key.
const emptyFields = (): ApplianceFields => ({
  name: "",
  category: CATEGORY_LABELS.other,
  manufacturer: "",
  model: "",
  model_id: "",
  serial_number: "",
  area: "",
  purchase_date: "",
  purchase_price: "",
  retailer: "",
  warranty_months: "",
  warranty_end: "",
  website: "",
  notes: "",
});

const fieldsFrom = (a: Appliance): ApplianceFields => ({
  name: a.name,
  category: categoryLabel(a.category),
  manufacturer: a.manufacturer ?? "",
  model: a.model ?? "",
  model_id: a.model_id ?? "",
  serial_number: a.serial_number ?? "",
  area: a.area_id ?? "",
  purchase_date: a.purchase_date ?? "",
  purchase_price: a.purchase_price === null ? "" : String(a.purchase_price),
  retailer: a.retailer ?? "",
  warranty_months: a.warranty_months === null ? "" : String(a.warranty_months),
  warranty_end: a.warranty_end_explicit ?? "",
  website: a.website ?? "",
  notes: a.notes ?? "",
});

/**
 * The add and edit form. Fires `saved` with `{ applianceId }` once the server
 * has the change (and, when adding, any chosen files are uploaded), or
 * `cancel`.
 */
export class ApplianceForm extends LitElement {
  @property({ attribute: false }) hass!: HomeAssistant;
  @property({ attribute: false }) appliance: Appliance | null = null;
  @property({ attribute: false }) areas: Area[] = [];
  @property({ attribute: false }) categoriesInUse: string[] = [];

  @state() private _fields: ApplianceFields = emptyFields();
  @state() private _error = "";
  @state() private _busy = "";
  @state() private _pulse = false;
  private _manual: File | null = null;
  private _photo: File | null = null;
  // The fields as they were when the form opened, to tell an untouched form
  // from one with unsaved changes.
  private _initial = "";

  static styles = css`
    :host {
      position: fixed;
      inset: 0;
      z-index: 20;
      display: flex;
      align-items: flex-start;
      justify-content: center;
      overflow: auto;
      padding: 24px 12px;
      box-sizing: border-box;
      background: rgba(0, 0, 0, 0.4);
    }
    form {
      width: 100%;
      max-width: 560px;
      background: var(--card-background-color);
      color: var(--primary-text-color);
      border-radius: 8px;
      padding: 20px 24px 16px;
      box-sizing: border-box;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.3);
    }
    /* A click outside a form with unsaved changes nudges it instead of
       closing it, the same as Home Assistant's own dialogs. */
    form:focus {
      outline: none;
    }
    form.pulse {
      animation: pulse 250ms ease-out;
    }
    @keyframes pulse {
      50% {
        transform: scale(1.02);
      }
    }
    h2 {
      font-size: 20px;
      font-weight: 400;
      margin: 0 0 16px;
    }
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px 16px;
    }
    .grid .wide {
      grid-column: 1 / -1;
    }
    :host([narrow]) .grid {
      grid-template-columns: 1fr;
    }
    label {
      display: flex;
      flex-direction: column;
      gap: 4px;
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    input, select, textarea {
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
    input:focus, select:focus, textarea:focus {
      outline: 2px solid var(--primary-color);
      outline-offset: -1px;
    }
    textarea {
      min-height: 72px;
      resize: vertical;
    }
    .hint {
      font-size: 12px;
    }
    .files {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
      margin-top: 8px;
    }
    .files label {
      flex-direction: row;
      align-items: center;
      gap: 8px;
      font-size: 14px;
      color: var(--primary-color);
      border: 1px solid var(--primary-color);
      border-radius: 4px;
      padding: 6px 12px;
      cursor: pointer;
    }
    .files input {
      display: none;
    }
    .files .chosen {
      color: var(--secondary-text-color);
      font-size: 13px;
    }
    .buttons {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
      margin-top: 20px;
    }
    button {
      font: inherit;
      border-radius: 4px;
      padding: 8px 16px;
      cursor: pointer;
      border: 1px solid var(--primary-color);
      color: var(--primary-color);
      background: none;
    }
    button.primary {
      background: var(--primary-color);
      color: var(--text-primary-color, white);
    }
    button:disabled {
      opacity: 0.6;
      cursor: default;
    }
    .note {
      padding: 8px 12px;
      border-radius: 4px;
      margin-bottom: 12px;
      background: var(--secondary-background-color);
    }
    .note.error {
      color: var(--error-color);
    }
  `;

  connectedCallback(): void {
    super.connectedCallback();
    this.addEventListener("pointerdown", this._outsideClick);
    this.addEventListener("keydown", this._escape);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    this.removeEventListener("pointerdown", this._outsideClick);
    this.removeEventListener("keydown", this._escape);
  }

  private _escape = (event: KeyboardEvent): void => {
    if (event.key === "Escape") this._cancel();
  };

  protected willUpdate(changed: Map<string, unknown>): void {
    if (changed.has("appliance")) {
      this._fields = this.appliance ? fieldsFrom(this.appliance) : emptyFields();
      this._initial = JSON.stringify(this._fields);
      this._error = "";
    }
  }

  private get _dirty(): boolean {
    return JSON.stringify(this._fields) !== this._initial || this._manual !== null || this._photo !== null;
  }

  // The host element is the scrim; the form sits inside it.
  private _outsideClick = (event: PointerEvent): void => {
    if (event.composedPath()[0] !== this || this._busy) return;
    // Cancelling the pointer event keeps the browser from moving focus to
    // the page, so Escape still reaches the form afterwards.
    event.preventDefault();
    if (!this._dirty) {
      this._cancel();
      return;
    }
    this.renderRoot.querySelector<HTMLElement>("form")?.focus();
    this._pulse = false;
    void this.updateComplete.then(() => { this._pulse = true; });
  };

  protected firstUpdated(): void {
    this.renderRoot.querySelector<HTMLInputElement>("input[name=name]")?.focus();
  }

  private _set(field: Field, value: string): void {
    this._fields = { ...this._fields, [field]: value };
  }

  private _input(field: Field, label: string, opts: { type?: string; max?: number; wide?: boolean; hint?: string; step?: string; min?: string } = {}) {
    return html`<label class=${opts.wide ? "wide" : ""}>
      ${label}
      <input
        name=${field}
        type=${opts.type ?? "text"}
        .value=${this._fields[field]}
        maxlength=${opts.max ?? TEXT_MAX}
        step=${opts.step ?? nothing}
        min=${opts.min ?? nothing}
        autocomplete="off"
        @input=${(e: Event) => this._set(field, (e.target as HTMLInputElement).value)}
      />
      ${opts.hint ? html`<span class="hint">${opts.hint}</span>` : nothing}
    </label>`;
  }

  private _file(kind: "manual" | "photo", event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    if (kind === "manual") this._manual = file;
    else this._photo = file;
    this.requestUpdate();
  }

  private async _submit(event: Event): Promise<void> {
    event.preventDefault();
    if (this._busy) return;
    const f = this._fields;
    if (!f.name.trim()) {
      this._error = "Enter a name.";
      return;
    }
    this._error = "";
    this._busy = this.appliance ? "Saving…" : "Adding…";
    const payload = {
      name: f.name,
      category: f.category,
      manufacturer: f.manufacturer,
      model: f.model,
      model_id: f.model_id,
      serial_number: f.serial_number,
      area: f.area || null,
      purchase_date: f.purchase_date || null,
      purchase_price: f.purchase_price === "" ? null : Number(f.purchase_price),
      retailer: f.retailer,
      warranty_months: f.warranty_months === "" ? null : Math.round(Number(f.warranty_months)),
      warranty_end: f.warranty_end || null,
      website: f.website,
      notes: f.notes,
    };
    try {
      let applianceId: string;
      if (this.appliance) {
        await updateAppliance(this.hass, this.appliance.appliance_id, payload);
        applianceId = this.appliance.appliance_id;
      } else {
        ({ appliance_id: applianceId } = await createAppliance(this.hass, payload));
        for (const [file, type] of [[this._manual, "manual"], [this._photo, "other"]] as const) {
          if (!file) continue;
          this._busy = `Uploading ${file.name}…`;
          await uploadFile(this.hass, applianceId, file, type);
        }
      }
      this.dispatchEvent(new CustomEvent("saved", { detail: { applianceId } }));
    } catch (err) {
      this._error = err instanceof Error ? err.message : (err as { message?: string }).message ?? String(err);
    } finally {
      this._busy = "";
    }
  }

  private _cancel(): void {
    if (this._busy) return;
    this.dispatchEvent(new CustomEvent("cancel"));
  }

  protected render() {
    const editing = this.appliance !== null;
    return html`<form
      tabindex="-1"
      class=${this._pulse ? "pulse" : ""}
      @animationend=${() => { this._pulse = false; }}
      @submit=${this._submit}
    >
      <h2>${editing ? "Edit appliance" : "Add appliance"}</h2>
      ${this._error ? html`<div class="note error" role="alert">${this._error}</div>` : nothing}
      ${this._busy ? html`<div class="note">${this._busy}</div>` : nothing}
      <div class="grid">
        ${this._input("name", "Name", { wide: true })}
        <label>
          Category
          <input
            name="category"
            list="category-options"
            .value=${this._fields.category}
            maxlength=${CATEGORY_MAX}
            autocomplete="off"
            @input=${(e: Event) => this._set("category", (e.target as HTMLInputElement).value)}
          />
          <datalist id="category-options">
            ${Object.values(CATEGORY_LABELS).map((v) => html`<option value=${v}></option>`)}
            ${this.categoriesInUse.map((v) => html`<option value=${v}></option>`)}
          </datalist>
          <span class="hint">Pick one or type your own.</span>
        </label>
        <label>
          Area
          <select name="area" .value=${this._fields.area} @change=${(e: Event) => this._set("area", (e.target as HTMLSelectElement).value)}>
            <option value="" ?selected=${!this._fields.area}>No area</option>
            ${this.areas.map((a) => html`<option value=${a.area_id} ?selected=${a.area_id === this._fields.area}>${a.name}</option>`)}
          </select>
        </label>
        ${this._input("manufacturer", "Manufacturer")}
        ${this._input("model", "Model")}
        ${this._input("model_id", "Model number", { hint: "From the rating plate, if different from the model." })}
        ${this._input("serial_number", "Serial number")}
        ${this._input("purchase_date", "Purchase date", { type: "date" })}
        ${this._input("purchase_price", "Purchase price", { type: "number", step: "0.01", min: "0" })}
        ${this._input("retailer", "Retailer")}
        ${this._input("warranty_months", "Warranty length (months)", { type: "number", step: "1", min: "0", hint: "Counted from the purchase date." })}
        ${this._input("warranty_end", "Warranty end date", { type: "date", hint: "Overrides the warranty length." })}
        ${this._input("website", "Website", { wide: true, max: WEBSITE_MAX, hint: "The maker's page for this appliance or its support page." })}
        <label class="wide">
          Notes
          <textarea name="notes" maxlength=${NOTES_MAX} .value=${this._fields.notes} @input=${(e: Event) => this._set("notes", (e.target as HTMLTextAreaElement).value)}></textarea>
        </label>
      </div>
      ${editing
        ? nothing
        : html`<div class="files">
            <label>Manual (PDF)<input type="file" accept=".pdf,application/pdf" @change=${(e: Event) => this._file("manual", e)} /></label>
            ${this._manual ? html`<span class="chosen">${this._manual.name}</span>` : nothing}
            <label>Photo<input type="file" accept="image/*" @change=${(e: Event) => this._file("photo", e)} /></label>
            ${this._photo ? html`<span class="chosen">${this._photo.name}</span>` : nothing}
          </div>`}
      <div class="buttons">
        <button type="button" @click=${this._cancel} ?disabled=${!!this._busy}>Cancel</button>
        <button type="submit" class="primary" ?disabled=${!!this._busy}>${editing ? "Save" : "Add"}</button>
      </div>
    </form>`;
  }
}

declare global {
  interface HTMLElementTagNameMap {
    "ab-appliance-form": ApplianceForm;
  }
}

if (!customElements.get("ab-appliance-form")) {
  customElements.define("ab-appliance-form", ApplianceForm);
}
