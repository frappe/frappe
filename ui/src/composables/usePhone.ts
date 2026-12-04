import { useMediaQuery } from "@vueuse/core";

/** True below Tailwind's `sm` breakpoint, where menus open as a BottomSheet. */
export function usePhone() {
  return useMediaQuery("(max-width: 639.98px)");
}
