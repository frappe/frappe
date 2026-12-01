// Height animates through grid rows (0fr ↔ 1fr), which needs no measured height.
export const ROW_ENTER =
  "overflow-hidden transition-[grid-template-rows,opacity] duration-200 ease-in-out motion-reduce:transition-none";
export const ROW_LEAVE =
  "overflow-hidden transition-[grid-template-rows,opacity] duration-200 ease-in-out motion-reduce:transition-none";
export const ROW_HIDDEN = "!grid-rows-[0fr] opacity-0";
