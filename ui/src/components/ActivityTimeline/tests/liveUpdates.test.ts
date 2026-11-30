import { describe, expect, it, vi } from "vitest";
import type { Activity } from "../types";

const handlers: Record<string, (payload: unknown) => void> = {};
vi.mock("../../../socket", () => ({
  getSocketInstance: () => ({
    on: (event: string, handler: (payload: unknown) => void) => {
      handlers[event] = handler;
    },
    off: () => {},
  }),
  subscribeToDoc: () => () => {},
}));
// no DOM here; stripHtml's real entity decoding is covered in stripHtml.test.ts
vi.mock("../utils", () => ({
  getAssignee: () => undefined,
  stripHtml: (html: string) => html.replaceAll("&amp;", "&"),
}));

const { createLiveUpdates } = await import("../liveUpdates");
const { addPendingActivity } = await import("../pendingRows");

let ticket = 0;

/** A ticket with your comment still saving, and a refetch that returns `feedAfterRefetch`. */
function holdingTicket(feedAfterRefetch: () => Activity[]) {
  const docname = String(++ticket);
  const resource = { data: [] as Activity[], fetched: true };
  let settleRefresh = () => {};
  const refresh = () =>
    new Promise<void>((resolve) => {
      settleRefresh = () => {
        resource.data = feedAfterRefetch();
        resolve();
      };
    });
  createLiveUpdates("HD Ticket", docname, resource as never, undefined, refresh)();
  addPendingActivity("HD Ticket", docname, {
    type: "comment",
    timestamp: "2026-09-28 12:00:00",
    data: { name: "", content: "mine" },
  } as never);

  const send = (action: string, name: string) =>
    handlers.docinfo_update({
      action,
      key: "comments",
      doc: { name, reference_doctype: "HD Ticket", reference_name: docname, creation: "" },
    });
  const keys = () => resource.data.map((a) => a.key);
  const refetch = async () => {
    settleRefresh();
    await Promise.resolve();
  };
  return { send, keys, refetch };
}

describe("live rows held back while your comment saves", () => {
  it("are not drawn until the refetch lands", async () => {
    const t = holdingTicket(() => [{ key: "comment:theirs" } as Activity]);
    t.send("add", "theirs");
    expect(t.keys()).toEqual([]);
    await t.refetch();
    expect(t.keys()).toEqual(["comment:theirs"]);
  });

  it("come back when the refetch leaves them out", async () => {
    // a failed fetch, or an email dated older than the first page
    const t = holdingTicket(() => []);
    t.send("add", "theirs");
    await t.refetch();
    expect(t.keys()).toEqual(["comment:theirs"]);
  });

  it("stay gone when deleted before the refetch lands", async () => {
    const t = holdingTicket(() => []);
    t.send("add", "theirs");
    t.send("delete", "theirs");
    await t.refetch();
    expect(t.keys()).toEqual([]);
  });
});

describe("live tag rows", () => {
  function tagTicket(feed: Activity[]) {
    const docname = String(++ticket);
    const resource = { data: feed, fetched: true };
    const refresh = vi.fn(() => Promise.resolve());
    createLiveUpdates("HD Ticket", docname, resource as never, undefined, refresh)();
    refresh.mockClear(); // subscribe's own catch-up refetch
    const send = (name: string, content: string, comment_type = "Tag") =>
      handlers.docinfo_update({
        action: "add",
        key: "tag_logs",
        doc: {
          name,
          content,
          comment_type,
          reference_doctype: "HD Ticket",
          reference_name: docname,
          creation: "",
        },
      });
    return { resource, refresh, send };
  }

  it("take a colour the feed already knows", () => {
    const t = tagTicket([
      { type: "tag_log", key: "tag_log:1", data: { tag: "VIP", color: "Red" } } as Activity,
    ]);
    t.send("2", "VIP", "Tag Removed");
    expect(t.resource.data[1]).toMatchObject({
      type: "tag_log",
      key: "tag_log:2",
      data: { action: "removed", tag: "VIP", color: "Red" },
    });
    expect(t.refresh).not.toHaveBeenCalled();
  });

  it("decode a sanitized tag name", () => {
    const t = tagTicket([
      { type: "tag_log", key: "tag_log:1", data: { tag: "R&D", color: "Blue" } } as Activity,
    ]);
    t.send("2", "R&amp;D");
    expect(t.resource.data[1]).toMatchObject({ data: { tag: "R&D", color: "Blue" } });
  });

  it("refetch when the colour is unknown", () => {
    const t = tagTicket([]);
    t.send("1", "New");
    expect(t.resource.data[0]).toMatchObject({ key: "tag_log:1", data: { tag: "New" } });
    expect(t.refresh).toHaveBeenCalled();
  });
});
