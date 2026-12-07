import { describe, expect, it } from "vitest";
import {
  cursorKeyAction,
  editorKeyAction,
  keepsBrowserMenu,
} from "../cellKeys";

function key(key: string, init: KeyboardEventInit = {}) {
  return new KeyboardEvent("keydown", { key, cancelable: true, ...init });
}

describe("cursorKeyAction", () => {
  it("moves on arrows and Tab", () => {
    expect(cursorKeyAction(key("ArrowDown"))).toEqual({
      type: "move",
      step: [1, 0],
    });
    expect(cursorKeyAction(key("ArrowLeft"))).toEqual({
      type: "move",
      step: [0, -1],
    });
    expect(cursorKeyAction(key("Tab"))).toEqual({ type: "move", step: [0, 1] });
    expect(cursorKeyAction(key("Tab", { shiftKey: true }))).toEqual({
      type: "move",
      step: [0, -1],
    });
  });

  it("edits on Enter and F2, types on a printable key, clears on Delete and Backspace", () => {
    expect(cursorKeyAction(key("Enter"))).toEqual({ type: "activate" });
    expect(cursorKeyAction(key("F2"))).toEqual({ type: "activate" });
    expect(cursorKeyAction(key("a"))).toEqual({ type: "type", text: "a" });
    expect(cursorKeyAction(key("Delete"))).toEqual({ type: "clear" });
    expect(cursorKeyAction(key("Backspace"))).toEqual({ type: "clear" });
    expect(cursorKeyAction(key("Escape"))).toEqual({ type: "leave" });
  });

  it("leaves shortcuts with a modifier to the browser", () => {
    expect(cursorKeyAction(key("c", { metaKey: true }))).toBeNull();
    expect(cursorKeyAction(key("v", { ctrlKey: true }))).toBeNull();
    expect(cursorKeyAction(key("ArrowDown", { shiftKey: true }))).toBeNull();
  });
});

describe("editorKeyAction", () => {
  it("cancels on Esc and commits down on Enter, sideways on Tab", () => {
    expect(editorKeyAction(key("Escape"))).toEqual({ type: "cancel" });
    expect(editorKeyAction(key("Enter"))).toEqual({
      type: "commit",
      step: [1, 0],
    });
    expect(editorKeyAction(key("Tab", { shiftKey: true }))).toEqual({
      type: "commit",
      step: [0, -1],
    });
    expect(editorKeyAction(key("ArrowDown"))).toBeNull();
    expect(editorKeyAction(key("Enter", { shiftKey: true }))).toBeNull();
  });

  it("leaves the keys to an open picker", () => {
    const input = document.createElement("input");
    input.setAttribute("aria-expanded", "true");
    document.body.appendChild(input);
    const event = key("Enter", { bubbles: true });
    input.addEventListener("keydown", (e) =>
      expect(editorKeyAction(e)).toBeNull()
    );
    input.dispatchEvent(event);
    input.remove();
  });
});

describe("keepsBrowserMenu", () => {
  function menuOn(target: Element, init: MouseEventInit = {}) {
    let event!: MouseEvent;
    target.addEventListener("contextmenu", (e) => (event = e as MouseEvent), {
      once: true,
    });
    target.dispatchEvent(
      new MouseEvent("contextmenu", { bubbles: true, ...init })
    );
    return event;
  }

  it("keeps it on Shift and inside a field, and takes it elsewhere", () => {
    const cell = document.createElement("div");
    const input = document.createElement("input");
    cell.appendChild(input);
    document.body.appendChild(cell);
    expect(keepsBrowserMenu(menuOn(cell, { shiftKey: true }), null)).toBe(true);
    expect(keepsBrowserMenu(menuOn(input), null)).toBe(true);
    expect(keepsBrowserMenu(menuOn(cell), null)).toBe(false);
    cell.remove();
  });
});

describe("keys during composition and printable keys", () => {
  it("leaves keys an input method takes to it, Safari's keyCode 229 included", () => {
    const safari = new KeyboardEvent("keydown", {
      key: "a",
      keyCode: 229,
    } as KeyboardEventInit);
    expect(cursorKeyAction(safari)).toBeNull();
    const enter = new KeyboardEvent("keydown", {
      key: "Enter",
      keyCode: 229,
    } as KeyboardEventInit);
    expect(editorKeyAction(enter)).toBeNull();
  });

  it("types Space and emoji, and keeps named keys out", () => {
    expect(cursorKeyAction(key(" "))).toEqual({ type: "type", text: " " });
    expect(cursorKeyAction(key("😀"))).toEqual({ type: "type", text: "😀" });
    expect(cursorKeyAction(key("PageDown"))).toBeNull();
  });

  it("keeps the browser menu on a picker's trigger", () => {
    const trigger = document.createElement("button");
    trigger.dataset.slot = "trigger";
    document.body.appendChild(trigger);
    const event = new MouseEvent("contextmenu", { bubbles: true });
    trigger.addEventListener("contextmenu", (e) =>
      expect(keepsBrowserMenu(e as MouseEvent, null)).toBe(true)
    );
    trigger.dispatchEvent(event);
    trigger.remove();
  });
});
