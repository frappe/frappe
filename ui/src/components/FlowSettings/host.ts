import { frappeRequest, toast } from "frappe-ui";
import { inject, reactive, type InjectionKey, type Ref } from "vue";
import { translate as __ } from "../../utils/translate";

/** What Flow's boot call reports that settings read. */
export interface FlowBoot {
	permissions?: Record<string, string[]>;
	/** The enabled chat models; the first run ends when there is one. */
	models?: { name: string }[];
	/** The model of every agent without one of its own. */
	default_model?: string | null;
	/** An agent can't answer until an admin sets the default model, or turns it on. */
	default_model_needed?: boolean;
	/** The enabled providers, oldest first. */
	providers?: string[];
	/** The site offers its own key, to be accepted before Flow uses it. */
	site_key?: boolean;
	file_types?: string[];
	unavailable_tools?: string[];
	user?: {
		name: string;
		full_name?: string;
		email?: string;
		user_image?: string;
	};
	prefs?: Record<string, unknown>;
}

/** What the page around the settings gives them. /flow's page object has this shape. */
export interface FlowSettingsHost {
	can(doctype: string, ptype: string): boolean;
	/** `loading` and `error` are set only by the host that loads boot itself. */
	state: { boot: FlowBoot; loading?: boolean; error?: string };
	changed(doctype: string): void;
	renamed(doctype: string, from: string, to: string): void;
	takeNewRecord(key: string): boolean;
	prefs?: Record<string, unknown>;
	setPref?(key: string, value: unknown): void;
	/** The settings' page has the window to itself, so General shows the theme. */
	ownsWindow?: boolean;
	/** A key meant for the page around the settings, which keeps its own Cmd+S. */
	isPageKey?(event: KeyboardEvent, el: Element | null): boolean;
	/** Loads boot again, after `state.error`. */
	reload?(): Promise<void>;
}

// /flow provides its page object under this name, so it is the host as it is
export const FLOW_SETTINGS_HOST = "flowPage";

/** How a form under FlowSettingsPanel reports its unsaved edits to the panel's `dirty`. */
export const FLOW_SETTINGS_DIRTY: InjectionKey<(dirty: Ref<boolean>) => void> =
	Symbol("flowSettingsDirty");

/** Whether pages sit under the Advanced tabs, whether a record's page hides the tabs, and where
 * a tab's actions go (the Advanced heading row). */
export const FLOW_SETTINGS_TABS: InjectionKey<{
	on: Readonly<Ref<boolean>>;
	record: Ref<boolean>;
	actions: Readonly<Ref<HTMLElement | null>>;
	/** The open tab's text, shown under the Advanced heading. */
	description: Ref<string>;
}> = Symbol("flowSettingsTabs");

let fallback: FlowSettingsHost | null = null;
// what /flow's page.js reloads boot for
const BOOT_DOCTYPES = new Set([
	"Flow Model",
	"Flow Agent",
	"Flow Provider",
	"Flow Tool",
	"Flow Settings",
]);

/** The provided host, else one that loads Flow's boot for every panel, and again when a record
 * boot lists changes. */
export function useFlowSettingsHost(): FlowSettingsHost {
	const host = inject<FlowSettingsHost | null>(FLOW_SETTINGS_HOST, null);
	if (host) return host;
	if (fallback) {
		// a panel opened after a failed boot asks again
		if (fallback.state.error && !fallback.state.loading) fallback.reload?.();
		return fallback;
	}
	const state = reactive<FlowSettingsHost["state"]>({ boot: {} });
	let loaded = false;
	// as /flow's refreshModels: only the newest of overlapping reloads writes
	let request = 0;
	async function reload() {
		const own = ++request;
		// once boot is in, a reload keeps the panels' rows in view, and a failure is a toast
		state.loading = !loaded;
		state.error = "";
		try {
			const boot = await call<FlowBoot>("frappe.flow.api.api.boot");
			if (own !== request) return;
			state.boot = boot;
			loaded = true;
		} catch (error) {
			if (own !== request) return;
			if (loaded) toast.error((error as Error).message);
			else state.error = (error as Error).message;
		} finally {
			if (own === request) state.loading = false;
		}
	}
	fallback = {
		state,
		can: (doctype, ptype) => (state.boot.permissions?.[doctype] ?? []).includes(ptype),
		changed: (doctype) => {
			if (BOOT_DOCTYPES.has(doctype)) reload();
		},
		renamed: () => {},
		takeNewRecord: () => false,
		reload,
	};
	reload();
	return fallback;
}

interface FrappeError {
	messages?: string[];
	message?: string;
}

// Frappe messages may carry markup (<code>…</code>)
const plain = (text: unknown) => String(text).replace(/<[^>]+>/g, "");

/** frappe-ui's call, failing with the server's message as plain text for the forms to show. `warn`
 * shows a warning sent with a call that worked, such as a model saved that Knowledge can't use. */
export async function call<T = unknown>(
	method: string,
	args: Record<string, unknown> = {},
	warn: (message: string) => void = (message) => toast.warning(message),
) {
	const showWarnings = (messages: string[]) => {
		for (const { message, indicator } of messages.map((text) => JSON.parse(text)))
			if (indicator === "orange") warn(plain(message));
	};
	try {
		return await frappeRequest<T>({
			url: method,
			params: args,
			onServerMessages: showWarnings,
		});
	} catch (error) {
		const { messages, message } = (error ?? {}) as FrappeError;
		const text = messages?.find(Boolean) ?? message ?? __("Request failed");
		throw new Error(plain(text));
	}
}
