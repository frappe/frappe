import { computed, effectScope, reactive, watch } from "vue";
import { createResource, frappeRequest } from "frappe-ui";

/** The bundled Lucide sprite desk loads through `app_include_icons`; its symbol ids are `icon-<name>`. */
export const LUCIDE_SPRITE_URL = "/assets/frappe/icons/lucide/icons.svg";
/** Desk's sprite (`desk.html`, `base.html`): the bundled icon files, then the Custom Icons from boot, as `icon-<name>`. */
export const DESK_SPRITE_ID = "all-symbols";
/** frappe-ui's `spritePlugin` sprite: lucide-static's symbols under bare ids, `mail`. */
export const FRAPPE_UI_SPRITE_ID = "lucide-sprite";
export const CUSTOM_ICONS_URL =
  "frappe.core.doctype.custom_icon.custom_icon.get_custom_icons";

// Not desk's or frappe-ui's sprite: the kit owns what it puts here.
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

interface CustomIconPage {
  icons: CustomIcon[];
  has_more: boolean;
}

/** The API returns 500 Custom Icons a page; a page load reads at most this many pages. */
const CUSTOM_ICON_PAGES = 5;

/** The icon names the page's sprite holds, by section. `version` counts the sprite's changes. */
export const iconSets = reactive({
  lucide: [] as string[],
  custom: [] as string[],
  version: 0,
});

// The bundled names and how the page's sprite spells their ids; desk and the kit's own copy use `icon-`.
let bundled = new Set<string>();
let bundledPrefix = "icon-";
let lucideLoad: Promise<void> | null = null;
let customIcons: unknown = null;

/**
 * Fills the page's sprite once; later calls join the first. A sprite already on the page is used: desk's, else
 * frappe-ui's. Only a page with neither fetches the Lucide sprite. Custom Icons come from desk's boot, else from
 * one cached GET.
 */
export function loadIcons(): Promise<void> {
  // Detached: the first caller's unmount must not stop the watch that fills the sprite.
  customIcons ??= effectScope(true).run(loadCustomIcons)!;
  lucideLoad ??= loadLucide();
  return lucideLoad;
}

/** The sprite id that draws a bare icon name on this page. */
export function symbolId(name: string): string {
  return bundled.has(name) ? `${bundledPrefix}${name}` : `icon-${name}`;
}

function loadLucide(): Promise<void> {
  const desk = document.getElementById(DESK_SPRITE_ID);
  if (desk) return followDeskSprite(desk);
  const frappeUI = document.getElementById(FRAPPE_UI_SPRITE_ID);
  if (frappeUI?.querySelector("symbol[id]")) {
    setBundled(symbolIds(frappeUI), "");
    return Promise.resolve();
  }
  return fetchLucide();
}

// Desk fetches its icon files after the page loads, so its sprite may still be filling.
function followDeskSprite(sprite: HTMLElement): Promise<void> {
  const read = () =>
    setBundled(
      symbolIds(sprite)
        .filter((id) => id.startsWith("icon-"))
        .map((id) => id.slice(5)),
      "icon-"
    );
  new MutationObserver(read).observe(sprite, {
    childList: true,
    subtree: true,
  });
  read();
  return Promise.resolve();
}

function fetchLucide(): Promise<void> {
  return fetch(LUCIDE_SPRITE_URL, { credentials: "same-origin" })
    .then((response) => {
      if (!response.ok)
        throw new Error(`${response.status} ${response.statusText}`);
      return response.text();
    })
    .then((svg) => {
      spritePart("lucide").innerHTML = svg;
      setBundled(
        [...svg.matchAll(/<symbol[^>]*\sid="icon-([^"]+)"/g)].map(
          (match) => match[1]
        ),
        "icon-"
      );
    })
    .catch((error) => {
      lucideLoad = null;
      console.error(
        `[framework-ui] could not load the icon sprite from ${LUCIDE_SPRITE_URL}`,
        error
      );
    });
}

function loadCustomIcons() {
  const boot = (window as { frappe?: { boot?: { custom_icons?: unknown } } })
    .frappe?.boot?.custom_icons;
  // Desk's boot already put these symbols in its sprite.
  if (document.getElementById(DESK_SPRITE_ID) && Array.isArray(boot)) {
    setCustomNames(boot.map((icon: { name: string }) => icon.name));
    return boot;
  }
  return fetchCustomIcons();
}

// Cached by frappe-ui: a later page draws the last answer at once, and one refresh pages through again.
function fetchCustomIcons() {
  const resource = createResource({
    url: CUSTOM_ICONS_URL,
    method: "GET",
    cache: "Custom Icons",
    resourceFetcher: fetchCustomIconPages,
  });
  const icons = computed(
    () => (resource.data as CustomIconPage | undefined)?.icons
  );
  watch(icons, (next) => next && setCustomIcons(next), { immediate: true });
  if (!resource.fetched && !resource.loading) resource.fetch();
  return resource;
}

// Every page of the API, up to a bound: a site with more Custom Icons than that keeps its first ones.
async function fetchCustomIconPages(options: {
  params?: Record<string, unknown>;
}): Promise<CustomIconPage> {
  const icons: CustomIcon[] = [];
  for (let page = 0; page < CUSTOM_ICON_PAGES; page++) {
    const answer: CustomIconPage = await frappeRequest({
      ...options,
      params: { ...options.params, start: icons.length },
    });
    icons.push(...answer.icons);
    if (!answer.has_more) return { icons, has_more: false };
  }
  return { icons, has_more: true };
}

function setCustomIcons(icons: CustomIcon[]) {
  spritePart("custom").innerHTML = icons.map((icon) => icon.symbol).join("");
  setCustomNames(icons.map((icon) => icon.icon_name));
}

function setCustomNames(names: string[]) {
  iconSets.custom = names;
  setLucide();
}

function setBundled(names: string[], prefix: string) {
  bundled = new Set(names);
  bundledPrefix = prefix;
  setLucide();
}

// As desk's own picker does: every bundled symbol that is not a Custom Icon.
function setLucide() {
  const custom = new Set(iconSets.custom);
  iconSets.lucide = [...bundled].filter((name) => !custom.has(name));
  iconSets.version++;
}

function symbolIds(sprite: Element): string[] {
  return [...sprite.querySelectorAll("symbol[id]")].map((symbol) => symbol.id);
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
