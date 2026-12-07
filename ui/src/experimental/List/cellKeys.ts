export type Step = [rows: number, columns: number];

/** What a key does to the cell cursor, or `null` when the key is not the list's. */
export type CellKeyAction =
  | { type: "move"; step: Step }
  | { type: "activate" }
  | { type: "type"; text: string }
  | { type: "clear" }
  | { type: "toggle" }
  | { type: "leave" }
  | { type: "cancel" }
  | { type: "commit"; step: Step };

const ARROWS: Record<string, Step> = {
  ArrowUp: [-1, 0],
  ArrowDown: [1, 0],
  ArrowLeft: [0, -1],
  ArrowRight: [0, 1],
};

const FIELD_SELECTOR =
  'input, textarea, select, [contenteditable]:not([contenteditable="false"])';

/** A key on the selected cell, while no editor is open. */
export function cursorKeyAction(event: KeyboardEvent): CellKeyAction | null {
  if (event.isComposing || event.altKey) return null;
  const modified = event.ctrlKey || event.metaKey;
  if (modified) return null;
  if (ARROWS[event.key] && !event.shiftKey)
    return { type: "move", step: ARROWS[event.key] };
  if (event.key === "Tab")
    return { type: "move", step: [0, event.shiftKey ? -1 : 1] };
  if (event.key === "Enter" || event.key === "F2") return { type: "activate" };
  if (event.key === " ") return { type: "toggle" };
  if (event.key === "Escape") return { type: "leave" };
  if (event.key === "Delete" || event.key === "Backspace")
    return { type: "clear" };
  if (event.key.length === 1) return { type: "type", text: event.key };
  return null;
}

/** A key inside the open editor: Esc cancels, Enter commits down, Tab commits sideways. */
export function editorKeyAction(event: KeyboardEvent): CellKeyAction | null {
  if (event.isComposing || event.defaultPrevented || hasOpenPicker(event))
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

// A picker's own keys (Enter picks, Esc closes) belong to it while its list is open.
function hasOpenPicker(event: KeyboardEvent): boolean {
  const target = event.target as Element | null;
  return Boolean(
    target?.closest?.('[aria-expanded="true"], [data-state="open"]')
  );
}
