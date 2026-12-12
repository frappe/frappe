import { describe, expect, it } from "vitest";
import { canReply, isCommentAuthor } from "../rowActions";
import type { CommentActivity, EmailActivity } from "../types";

function email(deliveryStatus?: string, pending = false): EmailActivity {
  return {
    type: "email",
    key: "e1",
    timestamp: "2026-12-07 10:00:00",
    pending,
    data: {
      name: "e1",
      sender: "lena@example.com",
      content: "Hi",
      deliveryStatus,
    },
  } as EmailActivity;
}

function comment(
  author: { email?: string; name?: string },
  pending = false,
): CommentActivity {
  return {
    type: "comment",
    key: "c1",
    timestamp: "2026-12-07 10:00:00",
    pending,
    author,
    data: { name: "c1", content: "<p>Hi</p>" },
  } as CommentActivity;
}

describe("canReply", () => {
  it("allows a reply to an email that went out or came in", () => {
    expect(canReply(email("Sent"))).toBe(true);
    expect(canReply(email("Received"))).toBe(true);
    expect(canReply(email())).toBe(true);
  });

  it("hides reply on an email that is still sending or waits to go out", () => {
    expect(canReply(email("Sent", true))).toBe(false);
    expect(canReply(email("Scheduled"))).toBe(false);
  });
});

describe("isCommentAuthor", () => {
  it("matches the user by email address or user id", () => {
    const own = comment({ email: "admin@example.com", name: "Administrator" });
    expect(isCommentAuthor(own, "admin@example.com")).toBe(true);
    expect(isCommentAuthor(own, "Administrator")).toBe(true);
  });

  it("does not match another user, no user, or a comment still saving", () => {
    const own = comment({ email: "admin@example.com" });
    expect(isCommentAuthor(own, "lena@example.com")).toBe(false);
    expect(isCommentAuthor(own, "")).toBe(false);
    expect(
      isCommentAuthor(
        comment({ email: "admin@example.com" }, true),
        "admin@example.com",
      ),
    ).toBe(false);
    expect(isCommentAuthor(comment({}), "admin@example.com")).toBe(false);
  });
});
