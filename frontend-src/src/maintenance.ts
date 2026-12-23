import { LitElement, css, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import { addTask, logTask, removeTask, updateTask } from "./api";
import type { Appliance, HomeAssistant, MaintenanceTask, SuggestedTask } from "./types";

const formatDate = (iso: string | null, language: string) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(language, { year: "numeric", month: "short", day: "numeric" }) : "";

export function dueText(task: MaintenanceTask): string {
  if (task.days_until_due === null) return "Not logged yet";
  if (task.days_until_due < 0) return `Overdue by ${-task.days_until_due} days`;
  if (task.days_until_due === 0) return "Due today";
  if (task.days_until_due === 1) return "Due tomorrow";
  return `Due in ${task.days_until_due} days`;
}

interface Draft {
  taskId: string | null; // null: adding
  name: string;
  interval_days: string;
  last_done: string;
  notes: string;
}

const today = () => new Date().toLocaleDateString("sv-SE"); // YYYY-MM-DD, local

/** The Maintenance section of an appliance page. Fires `changed` after any edit. */
export class MaintenanceSection extends LitElement {
  @property({ attribute: false }) hass!: HomeAssistant;
  @property({ attribute: false }) appliance!: Appliance;
  @property({ attribute: false }) suggestions: SuggestedTask[] = [];
  @property({ type: Boolean }) canWrite = false;

  @state() private _draft: Draft | null = null;
  @state() private _error = "";
  @state() private _busy = false;
  @state() private _historyOpen = new Set<string>();

  static styles = css`
    h2 {
      font-size: 16px;
      font-weight: 500;
      margin: 0 0 8px;
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }
    h2 .spacer {
      flex: 1;
    }
    button.action {
      font: inherit;
      white-space: nowrap;
      color: var(--primary-color);
      background: none;
      border: 1px solid var(--primary-color);
      border-radius: 4px;
      padding: 6px 12px;
      cursor: pointer;
    }
    button.quiet {
      font: inherit;
      color: var(--secondary-text-color);
      background: none;
      border: none;
      padding: 4px 8px;
      cursor: pointer;
      white-space: nowrap;
    }
    button.quiet.danger:hover {
      color: var(--error-color);
    }
    button:disabled {
      opacity: 0.6;
      cursor: default;
    }
    .task {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 10px 0;
      border-top: 1px solid var(--divider-color);
    }
    .task:last-of-type {
      border-bottom: 1px solid var(--divider-color);
    }
    .task .text {
      flex: 1;
      min-width: 0;
    }
    .task .name {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .meta {
      color: var(--secondary-text-color);
      font-size: 13px;
    }
    .meta.due {
      color: var(--warning-color, #c77700);
    }
    .muted {
      color: var(--secondary-text-color);
    }
    button.history {
      font: inherit;
      font-size: 13px;
      color: var(--primary-color);
      background: none;
      border: none;
      padding: 0;
      cursor: pointer;
    }
    ul.history {
      margin: 6px 0 0;
      padding-left: 18px;
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    ul.history li {
      margin: 2px 0;
    }
    .suggestions {
      margin-top: 12px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      font-size: 13px;
      color: var(--secondary-text-color);
    }
    .suggestions button {
      font: inherit;
      font-size: 13px;
      color: var(--primary-color);
      background: none;
      border: 1px dashed var(--primary-color);
      border-radius: 4px;
      padding: 3px 8px;
      cursor: pointer;
    }
    form {
      display: grid;
      grid-template-columns: 2fr 1fr 1fr;
      gap: 8px 12px;
      align-items: end;
      padding: 12px;
      margin: 8px 0;
      border-radius: 4px;
      background: var(--secondary-background-color);
    }
    form label {
      display: flex;
      flex-direction: column;
      gap: 4px;
      font-size: 13px;
      color: var(--secondary-text-color);
      min-width: 0;
    }
    form .wide {
      grid-column: 1 / -1;
    }
    form .buttons {
      grid-column: 1 / -1;
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }
    :host([narrow]) form {
      grid-template-columns: 1fr;
    }
    input, textarea {
      font: inherit;
      color: var(--primary-text-color);
      background: var(--card-background-color);
      border: 1px solid var(--divider-color);
      border-radius: 4px;
      padding: 6px 8px;
      min-width: 0;
      box-sizing: border-box;
    }
    .note {
      padding: 8px 12px;
      border-radius: 4px;
      margin-bottom: 8px;
      background: var(--secondary-background-color);
      color: var(--error-color);
    }
  `;

  private _startAdd(name = "", interval = ""): void {
    this._error = "";
    this._draft = { taskId: null, name, interval_days: interval, last_done: today(), notes: "" };
  }

  private _startEdit(task: MaintenanceTask): void {
    this._error = "";
    this._draft = {
      taskId: task.task_id,
      name: task.name,
      interval_days: String(task.interval_days),
      last_done: task.last_done ?? "",
      notes: task.notes ?? "",
    };
  }

  private _set(field: keyof Draft, value: string): void {
    if (this._draft) this._draft = { ...this._draft, [field]: value };
  }

  private async _run(action: () => Promise<unknown>): Promise<void> {
    if (this._busy) return;
    this._busy = true;
    this._error = "";
    try {
      await action();
      this.dispatchEvent(new CustomEvent("changed"));
    } catch (err) {
      this._error = err instanceof Error ? err.message : ((err as { message?: string })?.message ?? String(err));
    } finally {
      this._busy = false;
    }
  }

  private _submit(event: Event): void {
    event.preventDefault();
    const d = this._draft;
    if (!d) return;
    const interval = Math.round(Number(d.interval_days));
    if (!d.name.trim()) {
      this._error = "Enter what needs doing.";
      return;
    }
    if (!(interval >= 1)) {
      this._error = "Enter how often, in days.";
      return;
    }
    const fields = { name: d.name, interval_days: interval, last_done: d.last_done || null, notes: d.notes || null };
    void this._run(async () => {
      if (d.taskId) await updateTask(this.hass, d.taskId, fields);
      else await addTask(this.hass, this.appliance.appliance_id, fields);
      this._draft = null;
    });
  }

  private _toggleHistory(taskId: string): void {
    const open = new Set(this._historyOpen);
    if (!open.delete(taskId)) open.add(taskId);
    this._historyOpen = open;
  }

  private _log(task: MaintenanceTask): void {
    void this._run(() => logTask(this.hass, task.task_id));
  }

  private _remove(task: MaintenanceTask): void {
    this.dispatchEvent(new CustomEvent("remove-task", { detail: { task, remove: () => removeTask(this.hass, task.task_id) } }));
  }

  protected render() {
    const a = this.appliance;
    const lang = this.hass.language;
    const existing = new Set(a.tasks.map((t) => t.name.toLowerCase()));
    const suggestions = this.suggestions.filter((s) => !existing.has(s.name.toLowerCase()));
    return html`
      <h2>
        Maintenance
        <span class="spacer"></span>
        ${this.canWrite && !this._draft ? html`<button class="action" @click=${() => this._startAdd()}>Add task</button>` : nothing}
      </h2>
      ${this._error ? html`<div class="note" role="alert">${this._error}</div>` : nothing}
      ${this._draft ? this._renderForm(this._draft) : nothing}
      ${a.tasks.length
        ? a.tasks.map(
            (t) => html`
              <div class="task">
                <div class="text">
                  <div class="name">${t.name}</div>
                  <div class="meta ${t.is_due ? "due" : ""}">
                    ${dueText(t)}${t.next_due ? ` (${formatDate(t.next_due, lang)})` : ""} · every ${t.interval_days} days${
                      t.last_done ? ` · last done ${formatDate(t.last_done, lang)}` : ""
                    }
                  </div>
                  ${t.notes ? html`<div class="meta">${t.notes}</div>` : nothing}
                  ${t.history.length
                    ? html`<button class="history" @click=${() => this._toggleHistory(t.task_id)}>
                          ${this._historyOpen.has(t.task_id) ? "Hide history" : `History (${t.history.length})`}
                        </button>
                        ${this._historyOpen.has(t.task_id)
                          ? html`<ul class="history">
                              ${t.history.map(
                                (h) => html`<li>${formatDate(h.done_on, lang)}${h.note ? `: ${h.note}` : ""}</li>`,
                              )}
                            </ul>`
                          : nothing}`
                    : nothing}
                </div>
                ${this.canWrite
                  ? html`
                      <button class="quiet" ?disabled=${this._busy} @click=${() => this._log(t)}>Done today</button>
                      <button class="quiet" @click=${() => this._startEdit(t)}>Edit</button>
                      <button class="quiet danger" @click=${() => this._remove(t)}>Remove</button>
                    `
                  : nothing}
              </div>
            `,
          )
        : html`<div class="muted">No maintenance tasks.</div>`}
      ${this.canWrite && suggestions.length
        ? html`<div class="suggestions">
            Suggested for this kind of appliance:
            ${suggestions.map(
              (s) => html`<button @click=${() => this._startAdd(s.name, String(s.interval_days))}>${s.name}, every ${s.interval_days} days</button>`,
            )}
          </div>`
        : nothing}
    `;
  }

  private _renderForm(d: Draft) {
    return html`<form @submit=${this._submit} @keydown=${(e: KeyboardEvent) => { if (e.key === "Escape") this._draft = null; }}>
      <label>
        Task
        <input type="text" maxlength="200" .value=${d.name} @input=${(e: Event) => this._set("name", (e.target as HTMLInputElement).value)} />
      </label>
      <label>
        Every (days)
        <input type="number" min="1" max="3660" step="1" .value=${d.interval_days} @input=${(e: Event) => this._set("interval_days", (e.target as HTMLInputElement).value)} />
      </label>
      <label>
        Last done
        <input type="date" .value=${d.last_done} @input=${(e: Event) => this._set("last_done", (e.target as HTMLInputElement).value)} />
      </label>
      <label class="wide">
        Notes
        <input type="text" maxlength="2000" .value=${d.notes} @input=${(e: Event) => this._set("notes", (e.target as HTMLInputElement).value)} />
      </label>
      <div class="buttons">
        <button type="button" class="quiet" @click=${() => { this._draft = null; }} ?disabled=${this._busy}>Cancel</button>
        <button type="submit" class="action" ?disabled=${this._busy}>${d.taskId ? "Save" : "Add"}</button>
      </div>
    </form>`;
  }
}

declare global {
  interface HTMLElementTagNameMap {
    "ab-maintenance": MaintenanceSection;
  }
}

if (!customElements.get("ab-maintenance")) {
  customElements.define("ab-maintenance", MaintenanceSection);
}
