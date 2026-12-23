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
  notes: string | null;
  files: StoredFile[];
}

export interface BinderConfig {
  can_write: boolean;
  storage_root: string;
  is_default_root: boolean;
  entry_id: string;
}
