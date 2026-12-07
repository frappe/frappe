// The floating writer's record and the drafts it keeps per record.
import { afterEach, describe, expect, it } from "vitest";
import {
  addRecipients,
  clearEmailDraft,
  closeEmail,
  emailDraftRevision,
  emailWriterState,
  openEmail,
  openEmailAway,
  readEmailDraft,
  replaceEmailDraft,
  saveEmailDraft,
  storedEmailDraft,
} from "../emailStore";

afterEach(() => {
  closeEmail();
  for (const name of ["L-1", "L-2"]) clearEmailDraft("Lead", name);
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
    replaceEmailDraft("Lead", "L-1", {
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
    replaceEmailDraft("Lead", "L-1", { to: ["b@x.com"] });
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
