// The floating writer's record and the drafts it keeps per record.
import { afterEach, describe, expect, it } from "vitest";
import {
  addRecipients,
  clearEmailDraft,
  closeEmail,
  emailDraftPreview,
  emailDraftRevision,
  emailWriterState,
  getEmailDraft,
  hasEmailDraft,
  loadEmailSignature,
  openEmail,
  openEmailAway,
  openEmailTemplates,
  readEmailDraft,
  setEmailDraft,
  saveEmailDraft,
  storedEmailDraft,
  takeTemplatesAsk,
} from "../emailStore";

afterEach(async () => {
  closeEmail();
  for (const name of ["L-1", "L-2"]) clearEmailDraft("Lead", name);
  await loadEmailSignature();
});

describe("openEmailAway", () => {
  it("opens the writer on the record, addressed to the value", () => {
    openEmailAway("Lead", "L-1", "a@x.com");
    expect(emailWriterState).toMatchObject({
      doctype: "Lead",
      name: "L-1",
      open: true,
    });
    expect(readEmailDraft("Lead", "L-1").to).toEqual(["a@x.com"]);
  });

  it("adds the address to the To of an unsent draft and keeps the rest of it", () => {
    setEmailDraft("Lead", "L-1", {
      to: ["b@x.com"],
      subject: "Hi",
      content: "Body",
    });
    openEmailAway("Lead", "L-1", ["a@x.com"]);
    expect(readEmailDraft("Lead", "L-1")).toMatchObject({
      to: ["b@x.com", "a@x.com"],
      subject: "Hi",
      content: "Body",
    });
  });

  it("adds an address once, whatever its case, and redraws the writer only for a change", () => {
    setEmailDraft("Lead", "L-1", { to: ["b@x.com"] });
    const before = emailDraftRevision("Lead", "L-1");
    addRecipients("Lead", "L-1", ["a@x.com", "A@x.com"]);
    expect(readEmailDraft("Lead", "L-1").to).toEqual(["b@x.com", "a@x.com"]);
    expect(emailDraftRevision("Lead", "L-1")).toBe(before + 1);
    addRecipients("Lead", "L-1", ["B@x.com"]);
    expect(emailDraftRevision("Lead", "L-1")).toBe(before + 1);
  });

  it("stores nothing for a record with no draft and no address", () => {
    addRecipients("Lead", "L-1", ["a@x.com"]);
    openEmailAway("Lead", "L-2", "");
    expect(storedEmailDraft("Lead", "L-1")).toBeUndefined();
    expect(storedEmailDraft("Lead", "L-2")).toBeUndefined();
  });
});

describe("another record's open", () => {
  it("switches the writer to it and keeps the first record's draft", () => {
    openEmailAway("Lead", "L-1", "a@x.com");
    saveEmailDraft("Lead", "L-1", {
      to: ["a@x.com"],
      content: "<p>Half written</p>",
    });
    openEmailAway("Lead", "L-2", "b@x.com");

    expect(emailWriterState).toMatchObject({ name: "L-2", open: true });
    expect(readEmailDraft("Lead", "L-1").content).toBe("<p>Half written</p>");
    expect(readEmailDraft("Lead", "L-2").to).toEqual(["b@x.com"]);
  });
});

describe("openEmail", () => {
  it("puts the given fields over a stored draft and redraws the writer", () => {
    saveEmailDraft("Lead", "L-1", { content: "<p>Kept</p>", subject: "Old" });
    const before = emailDraftRevision("Lead", "L-1");
    openEmail("Lead", "L-1", { subject: "Re: New", inReplyTo: "COMM-1" });
    expect(readEmailDraft("Lead", "L-1")).toMatchObject({
      content: "<p>Kept</p>",
      subject: "Re: New",
      inReplyTo: "COMM-1",
    });
    expect(emailDraftRevision("Lead", "L-1")).toBe(before + 1);
  });

  it("keeps the draft on close", () => {
    openEmail("Lead", "L-1", { content: "<p>Kept</p>" });
    closeEmail();
    expect(emailWriterState.open).toBe(false);
    expect(readEmailDraft("Lead", "L-1").content).toBe("<p>Kept</p>");
  });
});

describe("openEmailTemplates", () => {
  it("opens the writer as openEmail does and asks its writer for the template picker", () => {
    openEmailTemplates("Lead", "L-1", { subject: "Hi" });
    expect(emailWriterState).toMatchObject({
      doctype: "Lead",
      name: "L-1",
      open: true,
      templatesAsked: true,
    });
    expect(readEmailDraft("Lead", "L-1").subject).toBe("Hi");
  });

  it("hands the ask once, and only to the open record's writer", () => {
    openEmailTemplates("Lead", "L-1");
    expect(takeTemplatesAsk("Lead", "L-2")).toBe(false);
    expect(takeTemplatesAsk("Lead", "L-1")).toBe(true);
    expect(takeTemplatesAsk("Lead", "L-1")).toBe(false);
  });

  it("drops an ask no writer took when the writer closes or opens again", () => {
    openEmailTemplates("Lead", "L-1");
    closeEmail();
    expect(emailWriterState.templatesAsked).toBe(false);
    openEmailTemplates("Lead", "L-1");
    openEmail("Lead", "L-2");
    expect(emailWriterState.templatesAsked).toBe(false);
  });
});

describe("a page's own draft calls", () => {
  it("seeds a draft without opening the writer, its addresses read as the writer keeps them", () => {
    const before = emailDraftRevision("Lead", "L-1");
    setEmailDraft("Lead", "L-1", {
      content: "<p>Old note</p>",
      to: "Ada <a@x.com>, b@x.com" as unknown as string[],
    });
    expect(emailWriterState.open).toBe(false);
    expect(emailDraftRevision("Lead", "L-1")).toBe(before + 1);
    expect(getEmailDraft("Lead", "L-1")).toMatchObject({
      content: "<p>Old note</p>",
      to: ["a@x.com", "b@x.com"],
      subject: "",
      attachments: [],
    });
  });

  it("reads no draft as undefined and no preview", () => {
    expect(getEmailDraft("Lead", "L-1")).toBeUndefined();
    expect(emailDraftPreview("Lead", "L-1")).toBe("");
  });

  it("previews the draft's first line without the host's signature", async () => {
    await loadEmailSignature(() => '<div class="signature">-- Ann</div>');
    setEmailDraft("Lead", "L-1", { content: "<p>Hi Ada.</p><p>-- Ann</p>" });
    expect(emailDraftPreview("Lead", "L-1")).toBe("Hi Ada...");
  });

  it("counts a draft of only the host's signature as no draft, with no preview", async () => {
    await loadEmailSignature(async () => "<p>-- Ann</p>");
    setEmailDraft("Lead", "L-1", { content: "<p></p><p>-- Ann</p>" });
    expect(hasEmailDraft("Lead", "L-1")).toBe(false);
    expect(emailDraftPreview("Lead", "L-1")).toBe("");
  });

  it("keeps the last signature when a read fails", async () => {
    await loadEmailSignature(() => "<p>-- Ann</p>");
    await loadEmailSignature(() => Promise.reject(new Error("offline")));
    setEmailDraft("Lead", "L-1", { content: "<p>-- Ann</p>" });
    expect(hasEmailDraft("Lead", "L-1")).toBe(false);
  });
});
