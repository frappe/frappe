import type { CommandMenuItem, TiptapEditor } from "frappe-ui/editor";

const RESTORE_WINDOW_MS = 300;

/**
 * Runs a menu command and keeps focus in the editor: a closing menu returns
 * focus to its button, where the next typed key would reach the host's
 * single-key shortcuts instead of the text.
 */
export function runInEditor(
  editor: TiptapEditor,
  action: CommandMenuItem["action"],
  trigger?: HTMLElement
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
  action(editor, { trigger });
}
