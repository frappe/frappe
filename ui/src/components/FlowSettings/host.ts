import { call as frappeCall } from "frappe-ui";
import { inject, reactive, type InjectionKey, type Ref } from "vue";
import { translate as __ } from "../../utils/translate";

/** What Flow's boot call reports that settings read. */
export interface FlowBoot {
	permissions?: Record<string, string[]>;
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
	state: { boot: FlowBoot };
	changed(doctype: string): void;
	renamed(doctype: string, from: string, to: string): void;
	takeNewRecord(key: string): boolean;
	prefs?: Record<string, unknown>;
	setPref?(key: string, value: unknown): void;
	/** The settings' page has the window to itself, so General shows the theme. */
	ownsWindow?: boolean;
	/** A key meant for the page around the settings, which keeps its own Cmd+S. */
	isPageKey?(event: KeyboardEvent, el: Element | null): boolean;
}

// /flow provides its page object under this name, so it is the host as it is
export const FLOW_SETTINGS_HOST = "flowPage";

/** How a form under FlowSettingsPanel reports its unsaved edits to the panel's `dirty`. */
export const FLOW_SETTINGS_DIRTY: InjectionKey<(dirty: Ref<boolean>) => void> =
	Symbol("flowSettingsDirty");

let fallback: FlowSettingsHost | null = null;

/** The provided host, else one that loads Flow's boot once for every panel and reports nowhere. */
export function useFlowSettingsHost(): FlowSettingsHost {
	const host = inject<FlowSettingsHost | null>(FLOW_SETTINGS_HOST, null);
	if (host) return host;
	if (fallback) return fallback;
	const state = reactive<{ boot: FlowBoot }>({ boot: {} });
	call<FlowBoot>("frappe.flow.api.api.boot").then(
		(boot) => (state.boot = boot),
		() => (fallback = null), // the next panel asks again
	);
	fallback = {
		state,
		can: (doctype, ptype) => (state.boot.permissions?.[doctype] ?? []).includes(ptype),
		changed: () => {},
		renamed: () => {},
		takeNewRecord: () => false,
	};
	return fallback;
}

interface FrappeError {
	messages?: string[];
	message?: string;
}

/** frappe-ui's call, failing with the server's message as plain text for the forms to show. */
export async function call<T = unknown>(method: string, args: Record<string, unknown> = {}) {
	try {
		return await frappeCall<T>(method, args);
	} catch (error) {
		const { messages, message } = (error ?? {}) as FrappeError;
		const text = messages?.find(Boolean) ?? message ?? __("Request failed");
		// Frappe messages may carry markup (<code>…</code>)
		throw new Error(String(text).replace(/<[^>]+>/g, ""));
	}
}
