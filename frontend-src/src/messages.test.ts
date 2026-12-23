import { describe, expect, it } from "vitest";
import { pdfErrorText, uploadErrorText } from "./messages";

describe("uploadErrorText", () => {
  it("maps the statuses the upload view answers with", () => {
    expect(uploadErrorText(413)).toBe("The file is too large.");
    expect(uploadErrorText(415)).toBe("This type of file is not supported.");
    expect(uploadErrorText(403)).toBe("You are not allowed to upload files.");
    expect(uploadErrorText(503)).toBe("Appliance Binder is not running. Try again in a moment.");
    expect(uploadErrorText(500)).toBe("The upload failed. Try again.");
  });
});

describe("pdfErrorText", () => {
  it("never shows PDF.js text", () => {
    const cases: [unknown, string][] = [
      [{ name: "PasswordException", message: "No password given" }, "This PDF is protected with a password."],
      [{ name: "InvalidPDFException", message: "Invalid PDF structure." }, "This file is not a readable PDF."],
      [{ name: "FormatError" }, "This file is not a readable PDF."],
      [{ name: "ResponseException", status: 401 }, "The link to this PDF has expired. Open it again."],
      [{ name: "ResponseException", status: 404, missing: true }, "This file is no longer in the binder."],
      [{ name: "ResponseException", status: 503 }, "Appliance Binder is not running. Try again in a moment."],
      [{ name: "ResponseException", status: 0 }, "This PDF could not be loaded. Check the connection and try again."],
      [new Error("Unexpected server response (500)"), "This PDF could not be opened."],
      [undefined, "This PDF could not be opened."],
    ];
    for (const [err, text] of cases) expect(pdfErrorText(err)).toBe(text);
  });
});
