// A record's email draft: its addresses, what counts as untouched, and a failed send merged back.
import { describe, expect, it } from "vitest";
import {
  addressList,
  asEmailDraft,
  draftPreview,
  hasOwnBody,
  isFreshEmailDraft,
  mergeEmailDrafts,
} from "../emailDraft";

describe("the draft's addresses", () => {
  it("reads a comma-separated string or a list, trimmed, with no blanks or repeats", () => {
    expect(
      addressList(" a@example.com, ,b@example.com,A@example.com ")
    ).toEqual(["a@example.com", "b@example.com"]);
    expect(addressList(["a@example.com", 3, " c@example.com"])).toEqual([
      "a@example.com",
      "c@example.com",
    ]);
    expect(asEmailDraft({ to: "a@example.com", cc: undefined }).cc).toEqual([]);
  });

  it("reads a named address as the bare one, a comma in a quoted name kept whole", () => {
    const text =
      ' "Doe, Jo" < jo@example.com >, Bob <bob@example.com>,bob@example.com ';
    expect(addressList(text)).toEqual(["jo@example.com", "bob@example.com"]);
    expect(asEmailDraft({ cc: ["Dee <dee@example.com>"] }).cc).toEqual([
      "dee@example.com",
    ]);
  });

  it("ends an address at a newline or a semicolon too", () => {
    expect(addressList("a@example.com\nb@example.com;c@example.com")).toEqual([
      "a@example.com",
      "b@example.com",
      "c@example.com",
    ]);
    expect(addressList('"Doe\nJo" <jo@example.com>')).toEqual([
      "jo@example.com",
    ]);
  });

  it("drops a part with no address in it, as an unclosed quote leaves", () => {
    expect(addressList('"Smith, John <j@example.com>')).toEqual([
      "j@example.com",
    ]);
    expect(addressList("undisclosed-recipients, b@example.com")).toEqual([
      "b@example.com",
    ]);
  });

  it("reads an address after an unclosed bracket", () => {
    expect(addressList("<a@example.com, b@example.com")).toEqual([
      "a@example.com",
      "b@example.com",
    ]);
  });
});

describe("a failed send merged back", () => {
  it("puts the failed body before a newer one, the newer keeping its headers", () => {
    const failed = asEmailDraft({
      to: ["a@example.com"],
      subject: "Old",
      content: "<p>First</p>",
      inReplyTo: "COMM-1",
    });
    const current = asEmailDraft({
      to: ["b@example.com", "a@example.com"],
      subject: "New",
      content: "<p>Second</p>",
    });
    expect(mergeEmailDrafts(failed, current)).toMatchObject({
      to: ["a@example.com", "b@example.com"],
      subject: "New",
      content: "<p>First</p><p>Second</p>",
      inReplyTo: "COMM-1",
    });
  });

  it("merges the quote with the thread it answers", () => {
    const failed = asEmailDraft({
      inReplyTo: "COMM-1",
      quoted: "<p>First</p>",
    });
    expect(mergeEmailDrafts(failed, asEmailDraft({})).quoted).toBe(
      "<p>First</p>"
    );
    const current = asEmailDraft({ inReplyTo: "COMM-2" });
    expect(mergeEmailDrafts(failed, current)).toMatchObject({
      inReplyTo: "COMM-2",
      quoted: "",
    });
  });
});

describe("an untouched draft", () => {
  it("is fresh with a blank body under the fresh headers, whoever the sender", () => {
    const fresh = asEmailDraft({ subject: "Acme" });
    expect(
      isFreshEmailDraft(
        { ...fresh, from: "me@example.com", content: "<p></p>" },
        fresh
      )
    ).toBe(true);
  });

  it("is not fresh with a quote, a recipient or an image", () => {
    const fresh = asEmailDraft({ subject: "Acme" });
    expect(isFreshEmailDraft({ ...fresh, quoted: "<p>Hi</p>" }, fresh)).toBe(
      false
    );
    expect(isFreshEmailDraft({ ...fresh, to: ["a@example.com"] }, fresh)).toBe(
      false
    );
    expect(
      isFreshEmailDraft(
        { ...fresh, content: '<p><img src="x.png"></p>' },
        fresh
      )
    ).toBe(false);
  });
});

describe("a body of its own", () => {
  const signed = asEmailDraft({ content: "<p></p><p>-- Ann</p>" });

  it("is not just the signature a fresh open starts with", () => {
    expect(hasOwnBody(signed, signed.content)).toBe(false);
    expect(isFreshEmailDraft(signed, signed)).toBe(true);
    expect(
      hasOwnBody(
        { ...signed, content: "<p>Hi</p><p>-- Ann</p>" },
        signed.content
      )
    ).toBe(true);
  });

  it("finds the signature by its text, as the editor drops its classes and wrapper", () => {
    const signature = '<div class="signature">-- Ann<br>Acme sales</div>';
    const redrawn = (content: string) => ({ ...signed, content });
    expect(hasOwnBody(signed)).toBe(true);
    expect(hasOwnBody(redrawn("<p>-- Ann<br>Acme sales</p>"), signature)).toBe(
      false
    );
    expect(
      hasOwnBody(
        redrawn("<p></p><p>-- Ann</p><p>Acme sales</p><p></p>"),
        signature
      )
    ).toBe(false);
    expect(hasOwnBody(redrawn("<p>-- Ann</p>"), signature)).toBe(true);
    expect(
      hasOwnBody(redrawn("<p>Hi-- Ann<br>Acme sales</p>"), signature)
    ).toBe(true);
  });

  it("finds a signature of only an image by the image", () => {
    const logo = '<p><img src="logo.png"></p>';
    expect(hasOwnBody({ ...signed, content: `<p></p>${logo}` }, logo)).toBe(
      false
    );
    expect(
      hasOwnBody(
        { ...signed, content: `<p><img src="a.png"></p>${logo}` },
        logo
      )
    ).toBe(true);
  });

  it("counts an image or an attachment", () => {
    const fresh = asEmailDraft({});
    expect(hasOwnBody({ ...fresh, content: '<p><img src="x.png"></p>' })).toBe(
      true
    );
    const file = {
      name: "F-1",
      file_name: "a.pdf",
      file_url: "/f",
      file_type: "PDF",
    };
    expect(hasOwnBody({ ...fresh, attachments: [file] })).toBe(true);
  });
});

describe("draftPreview", () => {
  const signature = "<p>-- Ann</p>";

  it("shows the first line of text, the signature left out, trailing dots given way", () => {
    expect(
      draftPreview("<p></p><p>Hi there.</p><p>More</p><p>-- Ann</p>", signature)
    ).toBe("Hi there...");
    expect(draftPreview("<p></p>")).toBe("");
  });

  it("is empty for a body of only the signature", () => {
    expect(draftPreview("<p></p><p>-- Ann</p>", signature)).toBe("");
    expect(draftPreview("-- Ann", signature)).toBe("");
  });

  it("leaves out a signature above the body, as a reply may have it", () => {
    expect(draftPreview("<p>-- Ann</p><p>Thanks</p>", signature)).toBe(
      "Thanks..."
    );
  });
});
