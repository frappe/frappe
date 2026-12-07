// SidePanel — the sections and rows of a record's side panel. The app draws each
// row's control; the row owns the label column, the value box and the open arrow.
export { default as SidePanelSection } from "./SidePanelSection.vue";
export { default as SidePanelField } from "./SidePanelField.vue";

// A row that draws the registry's control for its field, and the open, commit and cancel
// it runs on, for a host that draws its own row around its own save.
export { default as SidePanelFieldRow } from "./SidePanelFieldRow.vue";
export { useSidePanelRow } from "./useSidePanelRow";
export type { SidePanelRowOptions } from "./useSidePanelRow";
