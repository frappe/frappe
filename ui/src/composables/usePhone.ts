import { createSharedComposable, useMediaQuery } from "@vueuse/core";

/**
 * True below Tailwind's `sm` breakpoint (640px), where menus and pickers open as a BottomSheet.
 * Shared: one media-query listener for the page, however many controls ask; it stops when the last
 * of them unmounts.
 */
export const usePhone = createSharedComposable(() => useMediaQuery("(max-width: 639.98px)"));
