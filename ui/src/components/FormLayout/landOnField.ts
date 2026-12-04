// Lands the reader on a form field: its tab first, then its cell, polled for while the tab's panel mounts.
import { nextTick } from "vue";
import { focusField } from "../Fields/focusField";
import { identifyTabs } from "./tabIdentity";
import type { FormLayoutSchema } from "./types";

export interface LandOnFieldOptions {
  /** Shows the tab with this identity (`identifyTabs`); the host's `v-model:tab` setter. */
  showTab?: (identity: string) => void;
  /** Where the form is drawn; defaults to the document. */
  root?: ParentNode | null;
  /** Puts the cursor in the field's control. Defaults to true. */
  cursor?: boolean;
}

// The one landing still waiting for a lazy control; the next landing stops it.
let stopWaiting = () => {};

/** True once the field's cell is in view, with the cursor in its control unless `cursor` is false. */
export async function landOnField(
  layout: FormLayoutSchema,
  fieldname: string,
  { showTab, root, cursor = true }: LandOnFieldOptions = {}
): Promise<boolean> {
  stopWaiting();
  const tab = tabOf(layout, fieldname);
  if (tab) showTab?.(tab.identity);
  const selector = `.field[data-fieldname="${fieldname}"]`;
  // The strip mounts a tab's panel a frame after the model moves.
  for (let frame = 0; frame < 10; frame++) {
    await nextTick();
    const cell = (root ?? document).querySelector<HTMLElement>(selector);
    // A form locked while its save runs takes no cursor until the lock lifts.
    if (cell && !cell.closest("[inert]")) {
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
