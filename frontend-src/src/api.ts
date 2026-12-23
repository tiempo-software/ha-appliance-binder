import type { Appliance, BinderConfig, HomeAssistant } from "./types";

export const fetchConfig = (hass: HomeAssistant) =>
  hass.callWS<BinderConfig>({ type: "appliance_binder/config" });

export const fetchAppliances = (hass: HomeAssistant) =>
  hass.callWS<Appliance[]>({ type: "appliance_binder/appliances" });

export const signFile = (hass: HomeAssistant, fileId: string, download = false) =>
  hass.callWS<{ url: string; expires_in: number }>({
    type: "appliance_binder/files/sign",
    file_id: fileId,
    download,
  });

export const signArchive = (hass: HomeAssistant, applianceId: string) =>
  hass.callWS<{ url: string }>({
    type: "appliance_binder/archive/sign",
    appliance_id: applianceId,
  });

export const deleteFile = (hass: HomeAssistant, fileId: string) =>
  hass.callWS<{ deleted: string }>({
    type: "appliance_binder/files/delete",
    file_id: fileId,
  });

export async function uploadFile(
  hass: HomeAssistant,
  applianceId: string,
  file: File,
  documentType: string,
): Promise<void> {
  const body = new FormData();
  body.append("appliance_id", applianceId);
  body.append("document_type", documentType);
  body.append("file", file, file.name);
  const response = await hass.fetchWithAuth("/api/appliance_binder/upload", {
    method: "POST",
    body,
  });
  if (!response.ok) {
    let message = `Upload failed (${response.status})`;
    try {
      const data = (await response.json()) as { message?: string };
      if (data.message) message = data.message;
    } catch {
      // keep the status message
    }
    throw new Error(message);
  }
}

export function subscribeUpdates(hass: HomeAssistant, callback: () => void) {
  return hass.connection.subscribeEvents(() => callback(), "appliance_binder_updated");
}
