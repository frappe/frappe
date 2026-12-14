import { computed, effectScope, reactive, watch } from "vue";
import { createResource, frappeRequest } from "frappe-ui";

/** The bundled Lucide sprite desk loads through `app_include_icons`; its symbol ids are `icon-<name>`. */
export const LUCIDE_SPRITE_URL = "/assets/frappe/icons/lucide/icons.svg";
export const CUSTOM_ICONS_URL =
  "frappe.core.doctype.custom_icon.custom_icon.get_custom_icons";

// Not desk's `all-symbols` or frappe-ui's `lucide-sprite`: the kit owns what it puts here.
const SPRITE_ID = "framework-ui-icon-sprite";

/** Offered with no search: six rows of everyday icons. */
export const COMMON_ICONS = [
	"activity", "clock", "list", "mail", "message-square", "message-circle", "phone", "square-check",
	"sticky-note", "paperclip", "link", "file-text", "printer", "calendar", "users", "user",
	"building", "briefcase", "handshake", "target", "flag", "star", "heart", "zap",
	"bell", "bookmark", "tag", "folder", "inbox", "send", "share-2", "chart-bar",
	"chart-line", "wallet", "receipt", "truck", "package", "map-pin", "globe", "house",
	"settings", "search", "circle-check", "layout-grid", "image", "video", "book-open", "credit-card",
]; // prettier-ignore

interface CustomIcon {
  icon_name: string;
  symbol: string;
}

/** The icon names the page's sprite holds, by section. `version` counts the sprite's changes. */
export const iconSets = reactive({
  lucide: [] as string[],
  custom: [] as string[],
  version: 0,
});

let lucideLoad: Promise<void> | null = null;
let customIcons: ReturnType<typeof createResource> | null = null;

/** Loads the Lucide sprite and the site's Custom Icons into the page once; later calls join the first. */
export function loadIcons(): Promise<void> {
  // Detached: the first caller's unmount must not stop the watch that fills the sprite.
  customIcons ??= effectScope(true).run(loadCustomIcons)!;
  lucideLoad ??= loadLucide();
  return lucideLoad;
}

function loadLucide(): Promise<void> {
  return fetch(LUCIDE_SPRITE_URL, { credentials: "same-origin" })
    .then((response) => {
      if (!response.ok)
        throw new Error(`${response.status} ${response.statusText}`);
      return response.text();
    })
    .then((svg) => {
      spritePart("lucide").innerHTML = svg;
      iconSets.lucide = [
        ...svg.matchAll(/<symbol[^>]*\sid="icon-([^"]+)"/g),
      ].map((match) => match[1]);
      iconSets.version++;
    })
    .catch((error) => {
      lucideLoad = null;
      console.error(
        `[framework-ui] could not load the icon sprite from ${LUCIDE_SPRITE_URL}`,
        error
      );
    });
}

// Cached by frappe-ui: a later page draws the last answer at once, and one GET refreshes it.
function loadCustomIcons() {
  const resource = createResource({
    url: CUSTOM_ICONS_URL,
    method: "GET",
    cache: "Custom Icons",
    resourceFetcher: frappeRequest,
  });
  const icons = computed(
    () => (resource.data as { icons?: CustomIcon[] } | undefined)?.icons
  );
  watch(icons, (next) => next && setCustomIcons(next), { immediate: true });
  if (!resource.fetched && !resource.loading) resource.fetch();
  return resource;
}

function setCustomIcons(icons: CustomIcon[]) {
  spritePart("custom").innerHTML = icons.map((icon) => icon.symbol).join("");
  iconSets.custom = icons.map((icon) => icon.icon_name);
  iconSets.version++;
}

/** Test-only: forget the sprite, so each test loads its own. */
export function resetIcons() {
  lucideLoad = null;
  customIcons = null;
  iconSets.lucide = [];
  iconSets.custom = [];
  iconSets.version = 0;
  document.getElementById(SPRITE_ID)?.remove();
}

// Lucide comes first: of two symbols with one id the first wins, and desk lets the bundled icon win too.
function spritePart(part: "lucide" | "custom"): Element {
  const sprite = document.getElementById(SPRITE_ID) ?? createSprite();
  return sprite.querySelector(`[data-part="${part}"]`)!;
}

function createSprite(): HTMLElement {
  const sprite = document.createElement("div");
  sprite.id = SPRITE_ID;
  sprite.hidden = true;
  sprite.setAttribute("aria-hidden", "true");
  sprite.innerHTML =
    '<div data-part="lucide"></div><svg xmlns="http://www.w3.org/2000/svg" data-part="custom"></svg>';
  document.body.prepend(sprite);
  return sprite;
}
