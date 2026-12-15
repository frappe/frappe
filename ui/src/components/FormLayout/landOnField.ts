// Lands the reader on a form field: its tab first, then its cell, polled for while the tab's panel mounts.
import { nextTick } from "vue";
import { focusField } from "../Fields/focusField";
import { identifyTabs } from "./tabIdentity";
import type { FormLayoutSchema } from "./types";

export interface LandOnFieldOptions {
  /** Shows the tab with this identity (`identifyTabs`); the host's `v-model:tab` setter. */
  showTab?: (identity: string) => void;
  /** Where the form is drawn; the document when absent. A `null` root (not mounted yet) lands nowhere. */
  root?: ParentNode | null;
  /** Puts the cursor in the field's control. Defaults to true. */
  cursor?: boolean;
}

// Each landing takes a number; an older one still polling stops once a newer one starts.
let landings = 0;
// The one landing still waiting for a lazy control; the next landing stops it.
let stopWaiting = () => {};

/**
 * True once the field's cell is in view, with the cursor in its control unless `cursor` is false.
 * False when the form does not draw the field, or draws it in a closed section.
 */
export async function landOnField(
  layout: FormLayoutSchema,
  fieldname: string,
  { showTab, root = document, cursor = true }: LandOnFieldOptions = {}
): Promise<boolean> {
  stopWaiting();
  const landing = ++landings;
  const tab = tabOf(layout, fieldname);
  if (tab) showTab?.(tab.identity);
  const selector = `.field[data-fieldname="${CSS.escape(fieldname)}"]`;
  // The strip mounts a tab's panel a frame after the model moves.
  for (let frame = 0; frame < 10 && landing === landings; frame++) {
    await nextTick();
    const cell = root?.querySelector<HTMLElement>(selector);
    // A form locked while its save runs takes no cursor until the lock lifts.
    if (cell && !cell.closest("[inert]")) {
      if (cell.closest('.form-section-content[data-state="closed"]')) return false;
      cell.scrollIntoView({ block: "center" });
      if (cursor) stopWaiting = focusField(cell);
      return true;
    }
    await new Promise(requestAnimationFrame);
  }
  return false;
}

function tabOf(layout: FormLayoutSchema, fieldname: string) {
  return identifyTabs(layout).find((tab) =>
    tab.sections.some((section) =>
      section.columns.some((column) => column.fields.some((field) => field.fieldname === fieldname))
    )
  );
}
