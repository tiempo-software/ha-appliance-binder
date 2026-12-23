import type { Connection, HassUser } from "home-assistant-js-websocket";

// The subset of the Home Assistant `hass` object the panel uses.
export interface HomeAssistant {
  connection: Connection;
  user?: HassUser;
  language: string;
  themes?: { darkMode?: boolean };
  callWS<T>(msg: Record<string, unknown>): Promise<T>;
  fetchWithAuth(path: string, init?: RequestInit): Promise<Response>;
  hassUrl(path?: string): string;
  config?: { time_zone?: string };
}

export interface Route {
  prefix: string;
  path: string;
}

export interface PanelInfo {
  config: { entry_id: string; static_url: string } | null;
  url_path: string;
}

export interface StoredFile {
  file_id: string;
  appliance_id: string;
  kind: "document" | "photo";
  document_type: string | null;
  original_name: string;
  content_type: string;
  extension: string;
  size: number;
  sha256: string;
  uploaded_at: string;
  width: number | null;
  height: number | null;
}

export interface Appliance {
  appliance_id: string;
  subentry_id: string;
  name: string;
  category: string;
  manufacturer: string | null;
  model: string | null;
  model_id: string | null;
  serial_number: string | null;
  area_id: string | null;
  area_name: string | null;
  purchase_date: string | null;
  purchase_price: number | null;
  retailer: string | null;
  warranty_months: number | null;
  warranty_end: string | null;
  warranty_days_left: number | null;
  under_warranty: boolean | null;
  warranty_end_explicit: string | null;
  notes: string | null;
  website: string | null;
  storage: Omit<StorageUsage, "free_bytes">;
  files: StoredFile[];
  tasks: MaintenanceTask[];
}

export interface MaintenanceTask {
  task_id: string;
  appliance_id: string;
  name: string;
  interval_days: number;
  last_done: string | null;
  next_due: string | null;
  days_until_due: number | null;
  is_due: boolean;
  notes: string | null;
  history: { done_on: string; logged_at: string; note: string | null }[];
}

export interface SuggestedTask {
  name: string;
  interval_days: number;
}

export interface TaskFields {
  name: string;
  interval_days: number;
  last_done: string | null;
  notes: string | null;
}

export interface Area {
  area_id: string;
  name: string;
}

export interface StorageUsage {
  files: number;
  bytes: number;
  documents: number;
  document_bytes: number;
  photos: number;
  photo_bytes: number;
  free_bytes: number | null;
}

export interface BinderConfig {
  can_write: boolean;
  /** The README's Help section; "" when the manifest has no documentation URL. */
  help_url: string;
  is_default_root: boolean;
  storage: StorageUsage;
  areas: Area[];
  /** Categories people typed themselves, for the form's suggestions. */
  categories_in_use: string[];
  suggested_tasks: Record<string, SuggestedTask[]>;
}

// The form's working copy: every field as text, "" for unset.
export interface ApplianceFields {
  name: string;
  category: string;
  manufacturer: string;
  model: string;
  model_id: string;
  serial_number: string;
  area: string;
  purchase_date: string;
  purchase_price: string;
  retailer: string;
  warranty_months: string;
  warranty_end: string;
  website: string;
  notes: string;
}

// What the server accepts for create and update.
export interface AppliancePayload {
  name: string;
  category: string;
  manufacturer: string;
  model: string;
  model_id: string;
  serial_number: string;
  area: string | null;
  purchase_date: string | null;
  purchase_price: number | null;
  retailer: string;
  warranty_months: number | null;
  warranty_end: string | null;
  website: string;
  notes: string;
}

// What can be changed about a stored file after upload.
export interface FileFields {
  name?: string;
  document_type?: string;
}
