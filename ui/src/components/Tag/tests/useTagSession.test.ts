import { beforeEach, describe, expect, it, vi } from "vitest";
import { effectScope, reactive, ref } from "vue";
import type { TagPickerProps } from "../types";

const { call, toastError, handlers, subscribeToDoc } = vi.hoisted(() => ({
  call: vi.fn(),
  toastError: vi.fn(),
  handlers: {} as Record<string, (payload: unknown) => void>,
  subscribeToDoc: vi.fn(),
}));
vi.mock("frappe-ui", () => ({ call, toast: { error: toastError } }));
vi.mock("../../../socket", () => ({
  getSocketInstance: () => ({
    on: (event: string, handler: (payload: unknown) => void) => {
      handlers[event] = handler;
    },
    off: (event: string) => delete handlers[event],
  }),
  subscribeToDoc,
}));

const { useTagSession } = await import("../useTagSession");

// _user_tags per ticket, as the server holds them
let server: Record<string, string>;
let failSave: boolean;

function fakeServer(method: string, args: Record<string, any>) {
  if (method === "frappe.client.get_value")
    return { _user_tags: server[args.filters] };
  if (method === "frappe.client.get_list") return [];
  if (method.endsWith(".update_document_tags")) {
    if (failSave) throw { messages: ["Not permitted"] };
    const names = (server[args.docname] || "").split(",").filter(Boolean);
    const added = args.added.map((t: { name: string }) => t.name);
    server[args.docname] = [...names, ...added]
      .filter((t) => !args.removed.includes(t))
      .join(",");
    return server[args.docname];
  }
  throw new Error(`unexpected call ${method}`);
}

const settle = () => new Promise((resolve) => setTimeout(resolve));

async function picker(extra: Partial<TagPickerProps> = {}) {
  const props = reactive<TagPickerProps>({
    doctype: "HD Ticket",
    docname: "1",
    app: "helpdesk",
    ...extra,
  });
  const open = ref(false);
  const colorOpen = ref(false);
  const onSaved = vi.fn();
  const scope = effectScope();
  const session = scope.run(() =>
    useTagSession(props, open, colorOpen, onSaved),
  )!;
  await settle();
  const getValueCalls = () =>
    call.mock.calls.filter(([m]) => m === "frappe.client.get_value").length;
  return { props, open, session, onSaved, scope, getValueCalls };
}

/** Another agent saves tags on ticket `name`; the server then sends doc_update. */
async function otherUserSets(name: string, tags: string) {
  server[name] = tags;
  handlers.doc_update({ doctype: "HD Ticket", name, modified: "" });
  await settle();
}

beforeEach(() => {
  vi.clearAllMocks();
  server = { "1": "vip", "2": "billing" };
  failSave = false;
  call.mockImplementation(async (method, args) => fakeServer(method, args));
  subscribeToDoc.mockImplementation(() => vi.fn());
});

describe("loading", () => {
  it("loads the document's tags itself when no tags prop is given", async () => {
    const { session } = await picker();
    expect(session.localTags.value).toEqual(["vip"]);
  });

  it("uses the tags prop and does not ask the server", async () => {
    const { session, getValueCalls } = await picker({ tags: "a,b" });
    expect(session.localTags.value).toEqual(["a", "b"]);
    expect(getValueCalls()).toBe(0);
  });

  it("loads the new document's tags and room when the docname changes", async () => {
    const { props, session } = await picker();
    const leaveFirst = subscribeToDoc.mock.results[0].value;
    props.docname = "2";
    await settle();
    expect(session.localTags.value).toEqual(["billing"]);
    expect(leaveFirst).toHaveBeenCalled();
    expect(subscribeToDoc).toHaveBeenLastCalledWith(
      expect.anything(),
      "HD Ticket",
      "2",
    );
  });
});

describe("colours", () => {
  it("asks only for colours it does not know, once per tag", async () => {
    const { props, open, session, onSaved } = await picker({ tags: "vip" });
    // like helpdesk, the parent echoes the saved tags back through the prop at once
    onSaved.mockImplementation((tags: string[]) => (props.tags = tags.join(",")));
    open.value = true;
    await settle();
    session.localTags.value = ["vip", "urgent"];
    open.value = false;
    await settle();
    const asked = call.mock.calls
      .filter(([m]) => m === "frappe.client.get_list")
      .map(([, args]) => args.filters.name[1]);
    expect(asked).toEqual([["vip"], ["urgent"]]);
  });
});

describe("saving", () => {
  it("sends one batch on close and reports it", async () => {
    const { open, session, onSaved } = await picker();
    open.value = true;
    await settle();
    session.localTags.value = ["urgent"];
    open.value = false;
    await settle();
    expect(server["1"]).toBe("urgent");
    expect(onSaved).toHaveBeenCalledWith(["urgent"]);
  });

  it("shows the new document's tags when the docname changes mid-save", async () => {
    const { props, open, session, onSaved } = await picker();
    let answerSave!: () => void;
    call.mockImplementation(async (method, args) => {
      if (method.endsWith(".update_document_tags"))
        await new Promise<void>((r) => (answerSave = r));
      return fakeServer(method, args);
    });
    open.value = true;
    await settle();
    session.localTags.value = ["vip", "urgent"];
    open.value = false;
    await settle();
    props.docname = "2";
    await settle();
    answerSave();
    await settle();
    expect(server["1"]).toBe("vip,urgent");
    expect(session.localTags.value).toEqual(["billing"]);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("shows the new document's tags when a save fails after the docname changed", async () => {
    const { props, open, session } = await picker();
    let failNow!: () => void;
    call.mockImplementation(async (method, args) => {
      if (method.endsWith(".update_document_tags")) {
        await new Promise<void>((r) => (failNow = r));
        throw { messages: ["Not permitted"] };
      }
      return fakeServer(method, args);
    });
    open.value = true;
    await settle();
    session.localTags.value = ["vip", "urgent"];
    open.value = false;
    await settle();
    props.docname = "2";
    await settle();
    failNow();
    await settle();
    expect(toastError).toHaveBeenCalled();
    expect(session.localTags.value).toEqual(["billing"]);
  });

  it("puts the saved tags back and shows a toast when the save fails", async () => {
    const { open, session, onSaved } = await picker();
    failSave = true;
    open.value = true;
    await settle();
    session.localTags.value = ["vip", "urgent"];
    open.value = false;
    await settle();
    expect(toastError).toHaveBeenCalledWith("Not permitted");
    expect(session.localTags.value).toEqual(["vip"]);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("refuses a tag name with a comma", async () => {
    const { session } = await picker();
    expect(session.acceptsTagName("vip,urgent")).toBe(false);
    expect(toastError).toHaveBeenCalledWith("Tag cannot contain commas");
    expect(session.acceptsTagName("vip urgent")).toBe(true);
  });
});

describe("live updates", () => {
  it("shows another user's tags with no reload and no change event", async () => {
    const { session, onSaved } = await picker();
    await otherUserSets("1", "vip,urgent");
    expect(session.localTags.value).toEqual(["vip", "urgent"]);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("reloads even when the parent passes the tags", async () => {
    const { session } = await picker({ tags: "vip" });
    await otherUserSets("1", "vip,urgent");
    expect(session.localTags.value).toEqual(["vip", "urgent"]);
  });

  it("ignores updates of other documents", async () => {
    const { session, getValueCalls } = await picker();
    const before = getValueCalls();
    await otherUserSets("2", "spam");
    expect(getValueCalls()).toBe(before);
    expect(session.localTags.value).toEqual(["vip"]);
  });

  it("keeps an open session and saves only its own edits", async () => {
    const { open, session } = await picker();
    open.value = true;
    await settle();
    session.localTags.value = ["vip", "mine"];
    await otherUserSets("1", "vip,theirs");
    expect(session.localTags.value).toEqual(["vip", "mine"]);

    open.value = false;
    await settle();
    expect(session.localTags.value).toEqual(["vip", "theirs", "mine"]);
  });

  it("keeps its own save when a reload read the tags before it", async () => {
    const { open, session } = await picker();
    // hold the save and the reload, then answer the save first
    let answerSave!: () => void;
    let answerReload!: () => void;
    call.mockImplementation(async (method, args) => {
      if (method.endsWith(".update_document_tags"))
        await new Promise<void>((r) => (answerSave = r));
      if (method === "frappe.client.get_value") {
        const stale = fakeServer(method, args);
        await new Promise<void>((r) => (answerReload = r));
        return stale;
      }
      return fakeServer(method, args);
    });
    open.value = true;
    await settle();
    session.localTags.value = ["vip", "new"];
    open.value = false;
    await settle();
    handlers.doc_update({ doctype: "HD Ticket", name: "1", modified: "" });
    await settle();
    answerSave();
    await settle();
    answerReload();
    await settle();
    expect(session.localTags.value).toEqual(["vip", "new"]);
  });

  it("keeps the newest reload when two reloads answer out of order", async () => {
    const { session } = await picker();
    const answers: (() => void)[] = [];
    call.mockImplementation(async (method, args) => {
      const result = fakeServer(method, args);
      if (method === "frappe.client.get_value")
        await new Promise<void>((r) => answers.push(r));
      return result;
    });
    await otherUserSets("1", "vip,old");
    await otherUserSets("1", "vip,newest");
    answers[1]();
    await settle();
    answers[0]();
    await settle();
    expect(session.localTags.value).toEqual(["vip", "newest"]);
  });

  it("stops listening once the picker is gone", async () => {
    const { scope } = await picker();
    const leave = subscribeToDoc.mock.results[0].value;
    scope.stop();
    expect(handlers.doc_update).toBeUndefined();
    expect(leave).toHaveBeenCalled();
  });
});
