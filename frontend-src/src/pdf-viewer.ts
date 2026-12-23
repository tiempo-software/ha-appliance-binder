import { LitElement, css, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import * as pdfjs from "pdfjs-dist";
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from "pdfjs-dist";

let workerConfigured = false;

/** Renders a PDF with page navigation, zoom and text search. */
/** A sentence for the user; the PDF.js detail goes to the console. */
export function pdfErrorText(err: unknown): string {
  const { name, status, missing } = (err ?? {}) as { name?: string; status?: number; missing?: boolean };
  if (name === "PasswordException") return "This PDF is protected with a password.";
  if (name === "InvalidPDFException" || name === "FormatError") return "This file is not a readable PDF.";
  if (name === "ResponseException") {
    if (missing || status === 404) return "This file is no longer in the binder.";
    if (status === 401 || status === 403) return "The link to this PDF has expired. Open it again.";
    if (status === 503) return "Appliance Binder is not running. Try again in a moment.";
    return "This PDF could not be loaded. Check the connection and try again.";
  }
  return "This PDF could not be opened.";
}

export class AbPdfViewer extends LitElement {
  @property() src = "";
  @property() staticUrl = "";
  @property() fileName = "";
  @property() downloadUrl = "";

  @state() private _doc: PDFDocumentProxy | null = null;
  @state() private _page = 1;
  @state() private _pageSize = { width: 612, height: 792 }; // page 1 at scale 1
  @state() private _pages = 0;
  @state() private _scale = 1;
  @state() private _error = "";
  @state() private _query = "";
  @state() private _matches: number[] = [];
  @state() private _matchIndex = -1;
  @state() private _searching = false;

  private _observer?: IntersectionObserver;
  private _scrollFrame = 0;
  private _task: PDFDocumentLoadingTask | null = null;
  private _rendered = new Map<number, number>(); // page -> scale rendered at
  private _rendering = new Set<number>();
  private _fitWidth = true;

  static styles = css`
    :host {
      display: flex;
      flex-direction: column;
      height: 100%;
      background: var(--primary-background-color);
      color: var(--primary-text-color);
    }
    .toolbar {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 8px 12px;
      border-bottom: 1px solid var(--divider-color);
      background: var(--card-background-color);
      flex-wrap: wrap;
    }
    .title {
      flex: 1 1 200px;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      font-weight: 500;
    }
    .group {
      display: flex;
      align-items: center;
      gap: 4px;
    }
    button, input, a.button {
      font: inherit;
      color: inherit;
      background: none;
      border: 1px solid var(--divider-color);
      border-radius: 4px;
      padding: 4px 8px;
      cursor: pointer;
      text-decoration: none;
    }
    button:disabled {
      opacity: 0.4;
      cursor: default;
    }
    input[type="number"] {
      width: 3.5em;
      text-align: center;
    }
    input[type="search"] {
      width: 10em;
    }
    .pages {
      flex: 1;
      overflow: auto;
      padding: 12px;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 12px;
      background: var(--secondary-background-color, #e5e5e5);
    }
    .page {
      background: white;
      box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3);
      position: relative;
    }
    .page canvas {
      display: block;
    }
    .status {
      padding: 24px;
      text-align: center;
      color: var(--secondary-text-color);
    }
    .error {
      color: var(--error-color);
    }
    .matches {
      color: var(--secondary-text-color);
      font-size: 0.9em;
    }
  `;

  connectedCallback(): void {
    super.connectedCallback();
    if (!workerConfigured) {
      pdfjs.GlobalWorkerOptions.workerSrc = `${this.staticUrl}/pdfjs/pdf.worker.min.mjs`;
      workerConfigured = true;
    }
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    this._observer?.disconnect();
    void this._task?.destroy();
  }

  protected updated(changed: Map<string, unknown>): void {
    if (changed.has("src") && this.src) {
      void this._load();
    }
    if (changed.has("_doc") || changed.has("_scale")) {
      this._rendered.clear();
      this._observePages();
    }
  }

  private async _load(): Promise<void> {
    this._error = "";
    this._doc = null;
    this._pages = 0;
    this._page = 1;
    this._matches = [];
    this._matchIndex = -1;
    void this._task?.destroy();
    try {
      const task = pdfjs.getDocument({
        url: this.src,
        cMapUrl: `${this.staticUrl}/pdfjs/cmaps/`,
        cMapPacked: true,
        standardFontDataUrl: `${this.staticUrl}/pdfjs/standard_fonts/`,
      });
      this._task = task;
      const doc = await task.promise;
      const first = await doc.getPage(1);
      const { width, height } = first.getViewport({ scale: 1 });
      this._pageSize = { width, height };
      this._doc = doc;
      this._pages = doc.numPages;
      await this.updateComplete;
      if (this._fitWidth) await this._fitToWidth();
    } catch (err) {
      if ((err as { name?: string })?.name === "AbortException") return;
      console.error("Appliance Binder: could not open PDF", err);
      this._error = pdfErrorText(err);
    }
  }

  private async _fitToWidth(): Promise<void> {
    if (!this._doc) return;
    const container = this.renderRoot.querySelector(".pages") as HTMLElement | null;
    if (!container) return;
    const page = await this._doc.getPage(1);
    const viewport = page.getViewport({ scale: 1 });
    const available = container.clientWidth - 24;
    this._setScale(Math.max(0.3, Math.min(3, available / viewport.width)));
  }

  private _observePages(): void {
    this._observer?.disconnect();
    const container = this.renderRoot.querySelector(".pages") as HTMLElement | null;
    if (!container || !this._doc) return;
    this._observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const num = Number((entry.target as HTMLElement).dataset.page);
          if (entry.isIntersecting) void this._renderPage(num);
        }
      },
      { root: container, rootMargin: "400px 0px", threshold: 0 },
    );
    for (const el of container.querySelectorAll(".page")) this._observer.observe(el);
    this._updateCurrentPage();
  }

  /** The current page is the last one whose top is above a third of the viewport. */
  private _updateCurrentPage(): void {
    const container = this.renderRoot.querySelector(".pages") as HTMLElement | null;
    if (!container || !this._pages) return;
    const line = container.scrollTop + container.clientHeight / 3;
    let current = 1;
    for (const el of container.querySelectorAll<HTMLElement>(".page")) {
      if (el.offsetTop <= line) current = Number(el.dataset.page);
      else break;
    }
    this._page = current;
  }

  private _onScroll(): void {
    if (this._scrollFrame) return;
    this._scrollFrame = requestAnimationFrame(() => {
      this._scrollFrame = 0;
      this._updateCurrentPage();
    });
  }

  private async _renderPage(num: number): Promise<void> {
    const doc = this._doc;
    if (!doc || this._rendering.has(num) || this._rendered.get(num) === this._scale) return;
    const wrapper = this.renderRoot.querySelector(`.page[data-page="${num}"]`);
    const canvas = wrapper?.querySelector("canvas");
    if (!canvas) return;
    this._rendering.add(num);
    try {
      const page = await doc.getPage(num);
      const ratio = window.devicePixelRatio || 1;
      const viewport = page.getViewport({ scale: this._scale });
      canvas.width = Math.floor(viewport.width * ratio);
      canvas.height = Math.floor(viewport.height * ratio);
      canvas.style.width = `${Math.floor(viewport.width)}px`;
      canvas.style.height = `${Math.floor(viewport.height)}px`;
      const context = canvas.getContext("2d");
      if (!context) return;
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      await page.render({ canvasContext: context, viewport, canvas }).promise;
      this._rendered.set(num, this._scale);
    } finally {
      this._rendering.delete(num);
    }
  }

  private _goTo(num: number): void {
    if (!this._pages) return;
    const target = Math.min(this._pages, Math.max(1, num));
    const el = this.renderRoot.querySelector(`.page[data-page="${target}"]`);
    el?.scrollIntoView({ block: "start" });
    this._page = target;
    requestAnimationFrame(() => this._updateCurrentPage());
  }

  private _zoom(delta: number): void {
    this._fitWidth = false;
    this._setScale(Math.min(4, Math.max(0.3, this._scale + delta)));
  }

  /** Change the scale and keep the page the reader was on at the top. */
  private _setScale(scale: number): void {
    const page = this._page;
    this._scale = Math.round(scale * 100) / 100;
    void this.updateComplete.then(() => this._goTo(page));
  }

  private async _search(): Promise<void> {
    const doc = this._doc;
    const query = this._query.trim().toLowerCase();
    this._matches = [];
    this._matchIndex = -1;
    if (!doc || query.length < 2) return;
    this._searching = true;
    try {
      const found: number[] = [];
      for (let num = 1; num <= doc.numPages; num++) {
        const page = await doc.getPage(num);
        const content = await page.getTextContent();
        const text = content.items
          .map((item) => ("str" in item ? item.str : ""))
          .join(" ")
          .toLowerCase();
        if (text.includes(query)) found.push(num);
        if (query !== this._query.trim().toLowerCase()) return; // query changed
      }
      this._matches = found;
      if (found.length) {
        this._matchIndex = 0;
        this._goTo(found[0]);
      }
    } finally {
      this._searching = false;
    }
  }

  private _nextMatch(step: number): void {
    if (!this._matches.length) return;
    this._matchIndex = (this._matchIndex + step + this._matches.length) % this._matches.length;
    this._goTo(this._matches[this._matchIndex]);
  }

  private _close(): void {
    this.dispatchEvent(new CustomEvent("close", { bubbles: true, composed: true }));
  }

  protected render() {
    return html`
      <div class="toolbar">
        <button @click=${this._close} title="Close">Close</button>
        <span class="title" title=${this.fileName}>${this.fileName}</span>
        <span class="group">
          <button @click=${() => this._goTo(this._page - 1)} ?disabled=${this._page <= 1}>Previous</button>
          <input
            type="number"
            min="1"
            max=${this._pages || 1}
            .value=${String(this._page)}
            @change=${(e: Event) => this._goTo(Number((e.target as HTMLInputElement).value))}
          />
          <span>of ${this._pages || "…"}</span>
          <button @click=${() => this._goTo(this._page + 1)} ?disabled=${this._page >= this._pages}>Next</button>
        </span>
        <span class="group">
          <button @click=${() => this._zoom(-0.2)} aria-label="Zoom out">−</button>
          <span>${Math.round(this._scale * 100)}%</span>
          <button @click=${() => this._zoom(0.2)} aria-label="Zoom in">+</button>
          <button @click=${() => { this._fitWidth = true; void this._fitToWidth(); }}>Fit width</button>
        </span>
        <span class="group">
          <input
            type="search"
            placeholder="Find in document"
            .value=${this._query}
            @input=${(e: Event) => { this._query = (e.target as HTMLInputElement).value; }}
            @keydown=${(e: KeyboardEvent) => { if (e.key === "Enter") void this._search(); }}
          />
          <button @click=${this._search} ?disabled=${this._searching}>Find</button>
          ${this._matches.length
            ? html`
                <button @click=${() => this._nextMatch(-1)}>Previous match</button>
                <button @click=${() => this._nextMatch(1)}>Next match</button>
                <span class="matches">${this._matchIndex + 1} of ${this._matches.length} pages</span>
              `
            : this._query && !this._searching && this._doc
              ? html`<span class="matches">No matches</span>`
              : nothing}
        </span>
        <span class="group">
          <a class="button" href=${this.src} target="_blank" rel="noopener">Open in new tab</a>
          ${this.downloadUrl
            ? html`<a class="button" href=${this.downloadUrl} download=${this.fileName}>Download</a>`
            : nothing}
        </span>
      </div>
      <div class="pages" @scroll=${this._onScroll}>
        ${this._error
          ? html`<div class="status error">${this._error}</div>`
          : !this._doc
            ? html`<div class="status">Loading…</div>`
            : Array.from({ length: this._pages }, (_, i) => i + 1).map(
                (num) => html`<div
                  class="page"
                  data-page=${num}
                  style=${`width:${Math.floor(this._pageSize.width * this._scale)}px;min-height:${Math.floor(this._pageSize.height * this._scale)}px`}
                >
                  <canvas></canvas>
                </div>`,
              )}
      </div>
    `;
  }
}

declare global {
  interface HTMLElementTagNameMap {
    "ab-pdf-viewer": AbPdfViewer;
  }
}

if (!customElements.get("ab-pdf-viewer")) {
  customElements.define("ab-pdf-viewer", AbPdfViewer);
}
