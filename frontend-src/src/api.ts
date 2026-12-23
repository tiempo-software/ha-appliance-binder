import type { Appliance, AppliancePayload, BinderConfig, FileFields, HomeAssistant, MaintenanceTask, StoredFile, TaskFields } from "./types";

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

export const signExport = (hass: HomeAssistant) =>
  hass.callWS<{ url: string }>({ type: "appliance_binder/export/sign" });

export const createAppliance = (hass: HomeAssistant, fields: AppliancePayload) =>
  hass.callWS<{ appliance_id: string }>({ type: "appliance_binder/appliances/create", ...fields });

export const updateAppliance = (hass: HomeAssistant, applianceId: string, fields: AppliancePayload) =>
  hass.callWS<{ appliance_id: string; changed: boolean }>({
    type: "appliance_binder/appliances/update",
    appliance_id: applianceId,
    ...fields,
  });

export const deleteAppliance = (hass: HomeAssistant, applianceId: string) =>
  hass.callWS<{ deleted: string }>({ type: "appliance_binder/appliances/delete", appliance_id: applianceId });

export const addTask = (hass: HomeAssistant, applianceId: string, fields: TaskFields) =>
  hass.callWS<MaintenanceTask>({ type: "appliance_binder/tasks/add", appliance_id: applianceId, ...fields });

export const updateTask = (hass: HomeAssistant, taskId: string, fields: Partial<TaskFields>) =>
  hass.callWS<MaintenanceTask>({ type: "appliance_binder/tasks/update", task_id: taskId, ...fields });

export const removeTask = (hass: HomeAssistant, taskId: string) =>
  hass.callWS<{ removed: string }>({ type: "appliance_binder/tasks/remove", task_id: taskId });

export const logTask = (hass: HomeAssistant, taskId: string, doneOn: string | null = null, note: string | null = null) =>
  hass.callWS<MaintenanceTask>({ type: "appliance_binder/tasks/log", task_id: taskId, done_on: doneOn, note });

export const updateFile = (hass: HomeAssistant, fileId: string, fields: FileFields) =>
  hass.callWS<StoredFile>({ type: "appliance_binder/files/update", file_id: fileId, ...fields });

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
    let message = uploadErrorText(response.status);
    try {
      const data = (await response.json()) as { message?: string };
      if (data.message) message = `${data.message}.`;
    } catch {
      // keep the message for the status
    }
    console.error("Appliance Binder: upload failed", response.status, message);
    throw new Error(message);
  }
}

/** What to tell the user when the server gave no message of its own. */
export function uploadErrorText(status: number): string {
  switch (status) {
    case 401:
    case 403:
      return "You are not allowed to upload files.";
    case 413:
      return "The file is too large.";
    case 415:
      return "This type of file is not supported.";
    case 503:
      return "Appliance Binder is not running. Try again in a moment.";
    default:
      return "The upload failed. Try again.";
  }
}

export function subscribeUpdates(hass: HomeAssistant, callback: () => void) {
  return hass.connection.subscribeEvents(() => callback(), "appliance_binder_updated");
}
