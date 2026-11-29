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
  const keepInEditor = (event: FocusEvent) => {
    if (!editor.view.dom.contains(event.target as Node)) editor.commands.focus();
  };
  document.addEventListener("focusin", keepInEditor);
  setTimeout(() => document.removeEventListener("focusin", keepInEditor), RESTORE_WINDOW_MS);
  action(editor);
}
