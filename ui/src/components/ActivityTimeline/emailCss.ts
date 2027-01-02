// The host CSS an email iframe can use: fonts, theme variables, element base styles and the
// prose-f typography. Utility and component rules cannot style an email, and copying all of
// them (several hundred KB) into every email made each iframe slow to build.

interface EmailCss {
	// unreadable @imports first, where @import is valid, then the filtered rules
	css: string;
	// stylesheets whose rules cannot be read, such as another origin's: linked as they are
	unreadable: HTMLLinkElement[];
}

interface SheetEmailCss {
	count: number;
	css: string;
	// @imports of sheets whose rules cannot be read, such as another origin's: kept as they are
	imports: string[];
}

// a sheet's email CSS, rebuilt when its rule count changes; an edited <style> gets a new sheet
const sheetCss = new WeakMap<CSSStyleSheet, SheetEmailCss>();

/**
 * Put the host CSS an email can use into the iframe's head, as one style tag.
 * `onAsyncLoad` (height re-measure) runs when a linked or imported sheet loads.
 */
export function applyCssToIframe(iframe: HTMLIFrameElement, onAsyncLoad?: () => void): void {
	const doc = iframe.contentDocument;
	if (!doc?.head) return;
	const { css, unreadable } = getEmailCss();
	const anchor = doc.head.firstChild;
	const style = doc.createElement("style");
	style.textContent = css;
	if (onAsyncLoad) style.addEventListener("load", onAsyncLoad);
	doc.head.insertBefore(style, anchor);
	for (const link of unreadable) {
		const clone = link.cloneNode(true) as HTMLLinkElement;
		if (onAsyncLoad) clone.addEventListener("load", onAsyncLoad);
		doc.head.insertBefore(clone, anchor);
	}
}

export function getEmailCss(): EmailCss {
	let imports = "";
	let css = "";
	const unreadable: HTMLLinkElement[] = [];
	for (const sheet of document.styleSheets) {
		if (sheet.disabled) continue;
		const sheetEmailCss = getSheetEmailCss(sheet);
		if (sheetEmailCss) {
			imports += sheetEmailCss.imports.join("");
			css += sheetEmailCss.css;
		} else if (sheet.ownerNode instanceof HTMLLinkElement) unreadable.push(sheet.ownerNode);
	}
	return { css: imports + css, unreadable };
}

function getSheetEmailCss(sheet: CSSStyleSheet): SheetEmailCss | null {
	const rules = readRules(sheet);
	if (!rules) return null;
	const cached = sheetCss.get(sheet);
	if (cached?.count === rules.length) return cached;
	const imports: string[] = [];
	const media = sheet.media.mediaText;
	const filtered = filterRules(rules, sheet.href || document.baseURI, imports, media);
	const entry = { count: rules.length, css: withMedia(media, filtered), imports };
	sheetCss.set(sheet, entry);
	return entry;
}

/**
 * The rules an email can use. @imports whose rules cannot be read go to `imports` as they are,
 * under `media`, the condition of the sheets around them, as they leave those sheets.
 */
export function filterRules(
	rules: CSSRuleList | CSSRule[],
	base: string,
	imports: string[] = [],
	media = ""
): string {
	let css = "";
	for (const rule of rules) {
		if (rule instanceof CSSStyleRule) {
			if (isEmailSelector(rule.selectorText)) css += rule.cssText;
		} else if (rule instanceof CSSFontFaceRule) {
			css += absoluteUrls(rule.cssText, base);
		} else if (typeof CSSPropertyRule !== "undefined" && rule instanceof CSSPropertyRule) {
			css += rule.cssText;
		} else if (rule instanceof CSSMediaRule || rule instanceof CSSSupportsRule) {
			const inner = filterRules(rule.cssRules, base, imports, media);
			const at = rule instanceof CSSMediaRule ? "@media" : "@supports";
			if (inner) css += `${at} ${rule.conditionText}{${inner}}`;
		} else if (rule instanceof CSSImportRule) {
			const imported = rule.styleSheet && readRules(rule.styleSheet);
			const href = rule.styleSheet?.href || base;
			const inner = combineMedia(media, rule.media.mediaText);
			if (imported) css += withMedia(rule.media.mediaText, filterRules(imported, href, imports, inner));
			else imports.push(getImportText(rule, base, inner));
		} else if (typeof CSSLayerBlockRule !== "undefined" && rule instanceof CSSLayerBlockRule) {
			const inner = filterRules(rule.cssRules, base, imports, media);
			if (inner) css += `@layer ${rule.name}{${inner}}`;
		}
	}
	return css;
}

/**
 * Rules an email's markup can match: prose-f typography and the email wrapper, and rules on
 * elements alone (resets, theme variables on :root and [data-theme]). A class, an id or a
 * data attribute other than data-theme marks an app component's rule, unless it is only an
 * exclusion inside :not(), such as p:not(.prose *). A selector list is kept or dropped whole.
 */
export function isEmailSelector(selector: string): boolean {
	if (/\.prose-f(?![\w-])|\.email-content/.test(selector)) return true;
	const target = selector.replace(/:not\((?:[^()]|\([^()]*\))*\)/g, "");
	return !/[.#]/.test(target) && !/\[data-(?!theme)/.test(target);
}

function getImportText(rule: CSSImportRule, base: string, media: string): string {
	const layer = rule.layerName == null ? "" : ` layer${rule.layerName ? `(${rule.layerName})` : ""}`;
	const supports = rule.supportsText ? ` supports(${rule.supportsText})` : "";
	return `@import url("${new URL(rule.href, base).href}")${layer}${supports}${media ? ` ${media}` : ""};`;
}

/** Both media query lists at once, query by query; a pair that can never match is left out. */
export function combineMedia(outer: string, inner: string): string {
	if (!outer || outer === "all") return inner;
	if (!inner || inner === "all") return outer;
	const pairs = outer.split(",").flatMap((a) => inner.split(",").map((b) => [a.trim(), b.trim()]));
	const queries = pairs.map(([a, b]) => combineQueries(a, b)).filter(Boolean);
	return queries.length ? queries.join(", ") : "not all";
}

// one media type at most, first, as the syntax needs: print + (min-width) → print and (min-width)
function combineQueries(a: string, b: string): string | null {
	const [typeA, ...conditionsA] = splitQuery(a);
	const [typeB, ...conditionsB] = splitQuery(b);
	if (typeA && typeB && typeA !== typeB && typeA !== "all" && typeB !== "all") return null;
	const type = typeA && typeA !== "all" ? typeA : typeB;
	return [type, ...conditionsA, ...conditionsB].filter(Boolean).join(" and ");
}

// [media type or "", ...conditions]
function splitQuery(query: string): string[] {
	const parts = query.split(/\s+and\s+/i);
	return parts[0].startsWith("(") ? ["", ...parts] : parts;
}

function withMedia(media: string, css: string): string {
	return media && css ? `@media ${media}{${css}}` : css;
}

// a font's url() is relative to its stylesheet, which the iframe's inline style is not
function absoluteUrls(cssText: string, base: string): string {
	return cssText.replace(/url\((["']?)([^"')]+)\1\)/g, (match, _quote, url) => {
		try {
			return `url("${new URL(url, base).href}")`;
		} catch {
			return match;
		}
	});
}

function readRules(sheet: CSSStyleSheet): CSSRuleList | null {
	try {
		return sheet.cssRules;
	} catch {
		return null;
	}
}
