// A reply's headers and quote, as desk v1 fills them.
import { describe, expect, it } from "vitest";
import { quoteEmail, replyDraft, replyFill } from "../emailReply";

const ME = "ann@example.com";
const EMAIL = {
  name: "COMM-1",
  subject: "Quote",
  sender: "bob@example.com",
  to: "ann@example.com, carl@example.com",
  cc: "dee@example.com",
  bcc: "eve@example.com",
  content: "<p>Hi</p>",
};

describe("replyFill", () => {
  it("Reply answers the sender alone", () => {
    expect(replyFill(EMAIL, ME, false)).toEqual({
      to: ["bob@example.com"],
      cc: [],
      bcc: [],
      subject: "Re: Quote",
    });
  });

  it("Reply all copies the other recipients and Cc, without the user's own address", () => {
    expect(replyFill(EMAIL, "ANN@example.com", true)).toEqual({
      to: ["bob@example.com"],
      cc: ["carl@example.com", "dee@example.com"],
      bcc: ["eve@example.com"],
      subject: "Re: Quote",
    });
  });

  it("answers the recipients of an email the user sent", () => {
    const mine = { ...EMAIL, sender: ME, to: "bob@example.com" };
    expect(replyFill(mine, ME, false).to).toEqual(["bob@example.com"]);
    expect(replyFill(mine, ME, true)).toMatchObject({
      to: ["bob@example.com"],
      cc: ["dee@example.com"],
      bcc: ["eve@example.com"],
    });
  });

  it("answers bare addresses of named ones", () => {
    const named = {
      ...EMAIL,
      sender: "Bob Stone <bob@example.com>",
      to: '"Ann, Sales" <Ann@Example.com>,  Carl <carl@example.com> ',
    };
    expect(replyFill(named, ME, true)).toMatchObject({
      to: ["bob@example.com"],
      cc: ["carl@example.com", "dee@example.com"],
    });
  });

  it("adds no second Re:", () => {
    expect(
      replyFill({ ...EMAIL, subject: "RE: Quote" }, ME, false).subject
    ).toBe("RE: Quote");
    expect(
      replyFill({ ...EMAIL, subject: "Re:Quote" }, ME, false).subject
    ).toBe("Re:Quote");
  });
});

describe("quoteEmail", () => {
  it("quotes an On … wrote: line over the email's text", () => {
    const quoted = quoteEmail(
      { ...EMAIL, content: "<p>One</p><div>Two</div>" },
      "2026-09-20 10:00:00"
    );
    expect(quoted).toBe(
      "<p>On September 20, 2026 10:00 AM, bob@example.com wrote:</p><p>One<br>Two</p>"
    );
  });

  it("names only the sender of an email with no time", () => {
    expect(quoteEmail(EMAIL)).toBe("<p>bob@example.com wrote:</p><p>Hi</p>");
  });

  it("clips the text at desk v1's 20 KiB", () => {
    const quoted = quoteEmail({
      ...EMAIL,
      content: `<p>${"a".repeat(30000)}</p>`,
    });
    expect(quoted).toBe(
      `<p>bob@example.com wrote:</p><p>${"a".repeat(20 * 1024)}</p>`
    );
  });

  it("keeps the email's markup out, as text", () => {
    const html =
      `<style>p{color:red}</style><p><b>Bold</b> <img src="x" onerror="alert(1)">` +
      `<script>alert(2)</script>&lt;i&gt;</p>`;
    expect(quoteEmail({ ...EMAIL, content: html })).toBe(
      "<p>bob@example.com wrote:</p><p>Bold &lt;i&gt;</p>"
    );
  });
});

describe("replyDraft", () => {
  it("threads the reply on the email and quotes it", () => {
    const email = { type: "email" as const, key: "email:COMM-1", data: EMAIL };
    expect(replyDraft(email, ME)).toEqual({
      to: ["bob@example.com"],
      cc: [],
      bcc: [],
      subject: "Re: Quote",
      inReplyTo: "COMM-1",
      quoted: "<p>bob@example.com wrote:</p><p>Hi</p>",
    });
  });
});
