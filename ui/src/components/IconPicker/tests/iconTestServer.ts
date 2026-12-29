import { ref } from "vue";
import { vi } from "vitest";

/** A small stand-in for the Lucide sprite. */
export const LUCIDE_NAMES = [
  "mail",
  "mail-open",
  "map-pin",
  "inbox",
  "folder",
  "star",
];

export const SPRITE = `<svg id="frappe-symbols">${LUCIDE_NAMES.map(
  (name) =>
    `<symbol viewBox="0 0 24 24" id="icon-${name}"><path d="M0 0"/></symbol>`
).join("")}</svg>`;

/** What the custom icons API answers; set before the first `loadIcons()`. */
export const customAnswer = ref<
  | { icons: { icon_name: string; symbol: string }[]; has_more: boolean }
  | undefined
>();

export function customIcon(name: string) {
  return {
    icon_name: name,
    symbol: `<symbol id="icon-${name}" viewBox="0 0 16 16"><circle r="4"/></symbol>`,
  };
}

/** Answers the sprite request, and counts it. */
export function stubSpriteFetch() {
  const fetch = vi.fn(async () => new Response(SPRITE, { status: 200 }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

/** frappe-ui's `createResource`, answering from `customAnswer`. */
export function fakeCreateResource(options: { url: string }) {
  return {
    url: options.url,
    get data() {
      return customAnswer.value;
    },
    fetched: false,
    loading: false,
    fetch: vi.fn(),
  };
}

export async function settle() {
  for (let i = 0; i < 5; i++) await Promise.resolve();
  await new Promise((resolve) => setTimeout(resolve, 0));
}
