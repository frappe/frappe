import type { TiptapEditor } from "frappe-ui/editor";

// covers the menu's close, which restores focus to its button a tick or two later
const RESTORE_WINDOW_MS = 300;

/**
 * Runs a menu command and keeps focus in the editor: a closing menu returns
 * focus to its button, where the next typed key would reach the host's
 * single-key shortcuts instead of the text.
 */
export function runInEditor(
  editor: TiptapEditor,
  action: (editor: TiptapEditor) => unknown
) {
  const stop = () => document.removeEventListener("focusin", keepInEditor);
  function keepInEditor(event: FocusEvent) {
    if (!(event.target instanceof Element)) return;
    if (!event.target.matches('[aria-haspopup="menu"]')) return;
    stop();
    editor.commands.focus();
  }
  document.addEventListener("focusin", keepInEditor);
  setTimeout(stop, RESTORE_WINDOW_MS);
  action(editor);
}
