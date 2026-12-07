import { nextTick, onBeforeUnmount, ref, toRaw, watch } from "vue";
import { focusField } from "../Fields/focusField";
import { placeCaret, placeCaretAtPoint, textOffsetAt } from "./openAtClick";

export interface SidePanelRowOptions {
  /** The value the editor opens on; a cancel puts it back unless the record changed it meanwhile. */
  value: () => unknown;
  /** A live edit of the open editor; it writes the value as given, at once. */
  update: (value: unknown) => void;
  /** The control's change: the editor closes and the host saves. */
  commit: (value: unknown) => void;
  /** Puts the opening value back after a cancel, or the record's newer value, and drops any pending edit. */
  restore: (value: unknown) => void;
  /** Whether the row opens an editor: not read-only, and has something to pick from. */
  canEdit: () => boolean;
  /** The row opens somewhere else, such as Details or a preview: Enter and Space open it, focus and typing do not. */
  opensElsewhere?: () => boolean;
  openElsewhere?: () => void;
  /** The editor is a textarea: the caret lands where the click was. */
  multiline?: () => boolean;
  /** The editor is a rich-text body: the caret lands at the click's point once it has focus. */
  richText?: () => boolean;
  /** The text the row shows at rest; a click's offset in it is the caret's only when it is the value. */
  shownText?: () => string;
  /** The row at rest, which takes focus back when Enter or Esc closes the editor. */
  restElement: () => HTMLElement | null;
  /** The multi-line text at rest, whose click offset places the caret. */
  restText?: () => HTMLElement | null;
}

// A picker's popover is portalled out of the cell, so focus landing in it is not the user leaving the field.
const POPOVER =
  '[role="dialog"],[role="listbox"],[role="menu"],[data-reka-popper-content-wrapper],[data-slot="table-menu"]';

/**
 * The open, commit and cancel of a side panel row. Each editable row is one tab stop: a focus that is
 * not a press opens its editor with no popover; Enter and Alt+↓ open it, and so does typing, which
 * keeps the key that opened it. Esc puts the opening value back, unless the record changed the value
 * meanwhile; Enter or Esc leave focus on the row.
 */
export function useSidePanelRow(options: SidePanelRowOptions) {
  const editing = ref(false);
  /** A pointer opened the row, so a picker opens its popover too. */
  const pointerOpen = ref(false);
  /** The row's height at rest: an editor that loads lazily holds this much space until it draws. */
  const restHeight = ref(0);
  const wrapper = ref<HTMLElement | null>(null);
  const cell = ref<HTMLElement | null>(null);

  let opening: unknown;
  // The last value this row wrote: a record value that differs from it was changed outside the row.
  let draft: unknown;
  // Removing the focused input fires `change`, which would write the cancelled draft back.
  let cancelled = false;
  let clicked: number | null = null;
  let clickedAt: { x: number; y: number } | null = null;
  // A press focuses the row before its click opens the editor; the focus must not open it too.
  let pressed = false;
  // Enter or Esc closed the editor: the closed row keeps focus and stays shut.
  let keepFocus = false;
  let restoring = false;
  // Keys typed before the editor has focus, typed into it once it has.
  let typed = "";

  function open(event?: Event, picker = event instanceof MouseEvent) {
    if (options.opensElsewhere?.()) return options.openElsewhere?.();
    if (!options.canEdit()) return;
    opening = draft = options.value();
    cancelled = false;
    restHeight.value =
      options.restText?.()?.closest<HTMLElement>("[data-fieldname]")
        ?.offsetHeight ?? 0;
    const mouse = event instanceof MouseEvent ? event : null;
    clickedAt =
      mouse && options.richText?.()
        ? { x: mouse.clientX, y: mouse.clientY }
        : null;
    clicked = mouse ? clickOffset(mouse) : null;
    pointerOpen.value = picker;
    editing.value = true;
  }

  // The shown text is the value only when no formatting stands between them; a textarea turns
  // `\r\n` into `\n`, which would shift every offset after it.
  function clickOffset(event: MouseEvent) {
    const text = options.restText?.();
    const shown = String(opening ?? "");
    if (!text || shown !== options.shownText?.() || shown.includes("\r"))
      return null;
    return textOffsetAt(text, event.clientX, event.clientY);
  }

  function edit(value: unknown) {
    if (cancelled) return;
    keepOutsideChange();
    draft = value;
    options.update(value);
  }

  function commit(value: unknown) {
    if (cancelled) return;
    editing.value = false;
    options.commit(value);
  }

  // A value the record changed while the row was open (a reload, a pick that saved) is newer than
  // the opening one, so a cancel puts that value back instead.
  function keepOutsideChange() {
    const current = options.value();
    if (!Object.is(toRaw(current), toRaw(draft))) opening = current;
  }

  // Every keystroke already wrote the draft, so a cancel has to put the opening value back.
  function cancel() {
    if (!editing.value) return;
    keepFocus = true;
    cancelled = true;
    keepOutsideChange();
    options.restore(opening);
    editing.value = false;
  }

  function onRestFocus() {
    if (pressed || restoring || options.opensElsewhere?.()) return;
    open();
  }

  function onRestKey(event: KeyboardEvent) {
    const elsewhere = !!options.opensElsewhere?.();
    if ((event.altKey && event.key === "ArrowDown") || event.key === "Enter") {
      event.preventDefault();
      return open(undefined, true);
    }
    if (elsewhere && event.key === " ") {
      event.preventDefault();
      return open();
    }
    if (elsewhere || !options.canEdit() || !isTyping(event)) return;
    event.preventDefault();
    typed += event.key;
    open();
  }

  // A Link's open list would stay open while Tab walks to the row's × and ↗: start Tab from the row's last control.
  function onCellKey(event: KeyboardEvent) {
    if (event.key !== "Tab" || event.shiftKey) return;
    if (!cell.value?.querySelector('[aria-expanded="true"]')) return;
    const controls = cell.value.querySelectorAll<HTMLElement>(
      "input, textarea, select, button, a[href]",
    );
    controls[controls.length - 1]?.focus();
  }

  function onFocusout(event: FocusEvent) {
    const next = event.relatedTarget as HTMLElement | null;
    if (next && !isInside(next)) editing.value = false;
  }

  // The release is watched only from a press, so an idle row holds no document listener.
  function press() {
    pressed = true;
    document.addEventListener("pointerup", releasePress, true);
    document.addEventListener("pointercancel", releasePress, true);
  }

  function releasePress() {
    stopWatchingRelease();
    setTimeout(() => (pressed = false));
  }

  function stopWatchingRelease() {
    document.removeEventListener("pointerup", releasePress, true);
    document.removeEventListener("pointercancel", releasePress, true);
  }

  // A press on a blank part of the page moves focus nowhere, so `focusout` cannot tell it from a press in a popover.
  function onPressOutside(event: PointerEvent) {
    keepFocus = false;
    const target = event.target as HTMLElement | null;
    if (target && !isInside(target)) editing.value = false;
  }

  function isInside(node: HTMLElement) {
    return !!cell.value?.contains(node) || !!node.closest(POPOVER);
  }

  // A Select's list is portalled out of the cell, so its Enter is seen on the document.
  function rememberEnter(event: KeyboardEvent) {
    keepFocus =
      event.key === "Enter" && !(event.target instanceof HTMLTextAreaElement);
  }

  // reka's Select keeps Tab inside its portalled list; moving focus to the row's control first lets the Tab walk on.
  function leaveList(event: KeyboardEvent) {
    if (
      event.key !== "Tab" ||
      !(event.target as HTMLElement).closest('[role="listbox"]')
    )
      return;
    const control = cell.value?.querySelector<HTMLElement>(
      "input, textarea, select, button",
    );
    if (!control) return;
    event.stopPropagation();
    control.focus();
  }

  function holdTyping(event: KeyboardEvent) {
    const active = document.activeElement;
    const onRow = active === document.body || !!wrapper.value?.contains(active);
    if (!isTyping(event) || !onRow || cell.value?.contains(active)) return;
    event.preventDefault();
    typed += event.key;
  }

  function typeHeld() {
    if (typed) document.execCommand("insertText", false, typed);
    typed = "";
  }

  async function keepFocusOnRow() {
    keepFocus = false;
    await nextTick();
    restoring = true;
    options.restElement()?.focus();
    restoring = false;
  }

  const LISTENERS: [string, (event: any) => void][] = [
    ["pointerdown", onPressOutside],
    ["keydown", holdTyping],
    ["keydown", leaveList],
    ["keydown", rememberEnter],
  ];

  watch(editing, async (on, _previous, onCleanup) => {
    if (!on) return keepFocus ? keepFocusOnRow() : undefined;
    let stop = () => {};
    for (const [type, listener] of LISTENERS)
      document.addEventListener(type, listener, true);
    onCleanup(() => {
      typed = "";
      stop();
      for (const [type, listener] of LISTENERS)
        document.removeEventListener(type, listener, true);
    });
    await nextTick();
    if (cell.value) focusEditor(cell.value, (off) => (stop = off));
  });

  function focusEditor(host: HTMLElement, onStop: (stop: () => void) => void) {
    // The body loads on first use, so the caret waits for the focus it takes.
    const at = clickedAt;
    if (at)
      host.addEventListener(
        "focusin",
        () => placeCaretAtPoint(host, at.x, at.y),
        {
          once: true,
        },
      );
    onStop(focusField(host));
    const area = options.multiline?.() && host.querySelector("textarea");
    if (area) placeCaret(area, clicked);
    if (host.contains(document.activeElement)) return typeHeld();
    host.addEventListener("focusin", typeHeld, { once: true });
  }

  onBeforeUnmount(stopWatchingRelease);

  return {
    editing,
    pointerOpen,
    restHeight,
    wrapper,
    cell,
    open,
    edit,
    commit,
    cancel,
    press,
    onRestFocus,
    onRestKey,
    onCellKey,
    onFocusout,
  };
}

function isTyping(event: KeyboardEvent) {
  return (
    event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey
  );
}
