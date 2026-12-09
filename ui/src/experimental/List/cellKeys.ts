export type Step = [rows: number, columns: number];

/** What a key does to the cell cursor, or `null` when the key is not the list's. */
export type CellKeyAction =
  | { type: "move"; step: Step }
  | { type: "activate" }
  | { type: "open" }
  | { type: "type"; text: string }
  | { type: "clear" }
  | { type: "leave" }
  | { type: "cancel" }
  | { type: "commit"; step: Step };

const ARROWS: Record<string, Step> = {
  ArrowUp: [-1, 0],
  ArrowDown: [1, 0],
  ArrowLeft: [0, -1],
  ArrowRight: [0, 1],
};

/** Where a right-click keeps the browser's menu: a field, or a picker's trigger. */
const FIELD_SELECTOR =
  'input, textarea, select, [contenteditable]:not([contenteditable="false"]), [data-slot="trigger"]';

/** A key on the selected cell, while no editor is open. */
export function cursorKeyAction(event: KeyboardEvent): CellKeyAction | null {
  if (isComposing(event) || event.altKey) return null;
  const modified = event.ctrlKey || event.metaKey;
  if (modified) return event.key === "Enter" ? { type: "open" } : null;
  if (ARROWS[event.key] && !event.shiftKey)
    return { type: "move", step: ARROWS[event.key] };
  if (event.key === "Tab")
    return { type: "move", step: [0, event.shiftKey ? -1 : 1] };
  if (event.key === "Enter" || event.key === "F2") return { type: "activate" };
  if (event.key === "Escape") return { type: "leave" };
  if (event.key === "Delete" || event.key === "Backspace")
    return { type: "clear" };
  if (isPrintable(event.key)) return { type: "type", text: event.key };
  return null;
}

/** A key inside the open editor: Esc cancels, Enter commits down, Tab commits sideways. */
export function editorKeyAction(event: KeyboardEvent): CellKeyAction | null {
  if (isComposing(event) || event.defaultPrevented || hasOpenPicker(event))
    return null;
  if (event.key === "Escape") return { type: "cancel" };
  if (event.key === "Tab")
    return { type: "commit", step: [0, event.shiftKey ? -1 : 1] };
  const plainEnter =
    !event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey;
  if (event.key === "Enter" && plainEnter)
    return { type: "commit", step: [1, 0] };
  return null;
}

/** Whether a right-click keeps the browser's own menu: Shift held, in a field, or on selected text. */
export function keepsBrowserMenu(
  event: MouseEvent,
  textSelection: Selection | null = window.getSelection()
): boolean {
  if (event.shiftKey) return true;
  const target = event.target as Element | null;
  if (target?.closest?.(FIELD_SELECTOR)) return true;
  return (
    Boolean(textSelection?.toString()) &&
    Boolean(target && textSelection?.containsNode(target, true))
  );
}

// Safari reports keys that an input method takes with keyCode 229 and isComposing unset.
function isComposing(event: KeyboardEvent): boolean {
  return event.isComposing || event.keyCode === 229;
}

/** One character the key types, emoji included; named keys such as "Enter" are words. */
function isPrintable(key: string): boolean {
  return [...key].length === 1 || /\p{Extended_Pictographic}/u.test(key);
}

// A picker's own keys (Enter picks, Esc closes) belong to it while its list is open.
function hasOpenPicker(event: KeyboardEvent): boolean {
  const target = event.target as Element | null;
  return Boolean(
    target?.closest?.('[aria-expanded="true"], [data-state="open"]')
  );
}
