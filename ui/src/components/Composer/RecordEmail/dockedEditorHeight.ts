import { computed, ref } from "vue";
import { useStorage, useWindowSize } from "@vueuse/core";

const MIN_HEIGHT = 112;
const MAX_HEIGHT_RATIO = 0.6;

/**
 * The docked writer's body height the user dragged to, in pixels, kept in the browser for the
 * user; without a user, only until the writer closes. 0 leaves the body to its content, up to
 * 35vh. Read and set within 112px and 60% of the window.
 */
export function useDockedEditorHeight(user: string | null) {
  const stored = user
    ? useStorage(`framework-ui-email-editor-height-${user}`, 0)
    : ref(0);
  const { height: windowHeight } = useWindowSize();

  function clamp(pixels: number) {
    const max = windowHeight.value * MAX_HEIGHT_RATIO;
    return Math.round(Math.min(Math.max(pixels, MIN_HEIGHT), max));
  }

  const height = computed(() => (stored.value ? clamp(stored.value) : 0));
  const resize = (pixels: number) => (stored.value = clamp(pixels));
  return { height, resize };
}
