// Sentences for the user when a request fails. The technical detail goes to
// the console, never on screen.

/** What to tell the user about a failed upload when the server gave no message. */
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

/** A sentence for a PDF.js error. */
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
