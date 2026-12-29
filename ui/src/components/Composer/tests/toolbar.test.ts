import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick } from "vue";
import type { App, Component } from "vue";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { Bold, H2, Italic, Paragraph, type TiptapEditor } from "frappe-ui/editor";
import CommentComposer from "../CommentComposer/CommentComposer.vue";
import ListGroupButton from "../toolbar/ListGroupButton.vue";
import MenuButton from "../toolbar/MenuButton.vue";
import { runInEditor } from "../toolbar/runInEditor";

// jsdom has no layout; ProseMirror measures a Range when focus scrolls the selection into view.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
Range.prototype.getBoundingClientRect = () => new DOMRect();
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
);

const apps: App[] = [];
const editors: Editor[] = [];

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  for (const editor of editors.splice(0)) editor.destroy();
  document.body.innerHTML = "";
});

async function mount(component: Component, props: Record<string, unknown> = {}) {
  const root = document.createElement("div");
  document.body.appendChild(root);
  const app = createApp({ render: () => h(component, props) });
  app.mount(root);
  apps.push(app);
  await nextTick();
  return root;
}

function createEditor() {
  const element = document.createElement("div");
  document.body.appendChild(element);
  const editor = new Editor({
    element,
    extensions: [StarterKit],
    content: "<p>Hello</p>",
    editorProps: { attributes: { tabindex: "0" } },
  });
  editors.push(editor);
  return editor as unknown as TiptapEditor;
}

const buttonLabels = (root: HTMLElement) =>
  Array.from(root.querySelectorAll("button")).map((button) =>
    button.getAttribute("aria-label")
  );

describe("composer toolbar", () => {
  it("shows the full row when no toolbar is passed", async () => {
    const labels = buttonLabels(await mount(CommentComposer));
    expect(labels).toEqual(expect.arrayContaining(["Paragraph", "Heading 2", "Bold"]));
  });

  it("shows only the passed items", async () => {
    const labels = buttonLabels(await mount(CommentComposer, { toolbar: [Bold, Italic] }));
    expect(labels).toEqual(expect.arrayContaining(["Bold", "Italic"]));
    expect(labels).not.toContain("Paragraph");
    expect(labels).not.toContain("Heading 2");
  });
});

describe("ListGroupButton", () => {
  it("follows the list the cursor is in", async () => {
    const editor = createEditor();
    const root = await mount(ListGroupButton, { editor });
    const trigger = root.querySelector("button")!;
    expect(trigger.getAttribute("aria-pressed")).toBe("false");
    expect(trigger.querySelector(".lucide-list")).not.toBeNull();

    editor.commands.toggleOrderedList();
    await nextTick();

    expect(trigger.getAttribute("aria-pressed")).toBe("true");
    expect(trigger.querySelector(".lucide-list-ordered")).not.toBeNull();
  });
});

describe("MenuButton", () => {
  it("marks the item the cursor is in", async () => {
    const editor = createEditor();
    editor.commands.setHeading({ level: 2 });
    const props = { editor, label: "Text style", icon: "", items: [Paragraph, H2] };
    const root = await mount(MenuButton, props);
    root.querySelector("button")!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
    await vi.waitFor(() => expect(document.querySelector("[role=menuitem]")).not.toBeNull());
    const checked = Array.from(document.querySelectorAll("[role=menuitem][data-state=checked]"));
    expect(checked.map((item) => item.textContent?.trim())).toEqual(["Heading 2"]);
  });

  it("anchors a picked item's popup to the menu button", async () => {
    const editor = createEditor();
    const action = vi.fn();
    const props = { editor, label: "More", icon: "", items: [{ label: "Table", action }] };
    const root = await mount(MenuButton, props);
    root.querySelector("button")!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
    await vi.waitFor(() => expect(document.querySelector("[role=menuitem]")).not.toBeNull());
    (document.querySelector("[role=menuitem]") as HTMLElement).click();
    await vi.waitFor(() => expect(action).toHaveBeenCalled());
    const trigger = action.mock.calls[0][1].trigger as HTMLElement;
    expect(trigger.contains(root.querySelector("button"))).toBe(true);
    await vi.waitFor(() => expect(editor.isFocused).toBe(true));
  });
});

describe("runInEditor", () => {
  function setup() {
    const editor = createEditor();
    const trigger = document.createElement("button");
    trigger.setAttribute("aria-haspopup", "menu");
    const input = document.createElement("input");
    document.body.append(trigger, input);
    return { editor, trigger, input };
  }

  const isInEditor = (editor: TiptapEditor) =>
    editor.view.dom.contains(document.activeElement);

  it("returns focus to the editor when the menu refocuses its trigger", async () => {
    const { editor, trigger } = setup();
    runInEditor(editor, () => {});
    trigger.focus();
    await vi.waitFor(() => expect(isInEditor(editor)).toBe(true));
  });

  it("ignores focus that lands outside a menu trigger", async () => {
    const { editor, input } = setup();
    runInEditor(editor, () => input.focus());
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(document.activeElement).toBe(input);
  });
});
