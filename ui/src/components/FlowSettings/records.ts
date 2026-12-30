import { refDebounced } from "@vueuse/core";
import { dialog, toast } from "frappe-ui";
import { computed, inject, onBeforeUnmount, onMounted, ref, watch, type Ref } from "vue";
import { translate as __ } from "../../utils/translate";
import { FLOW_SETTINGS_DIRTY, call, useFlowSettingsHost } from "./host";
import { newDoc, type Action, type Field, type FlowDoc, type Spec } from "./specs";

// What a list of records and a record's form do, for settings and for the setup forms in the
// launcher's panel, each in its own layout.

const PAGE_LENGTH = 200;

interface DocMethodAnswer {
	docs?: unknown;
	message?: unknown;
}

// A spec's records, searched by `query` (a ref) and a page at a time. A reload keeps the
// current rows on screen until its own arrive.
export function useRecordList(
	spec: Spec,
	{
		query,
		filters = () => ({}),
		app = () => undefined,
	}: {
		query: Ref<string>;
		filters?: () => Record<string, unknown>;
		app?: () => string | string[] | undefined;
	},
) {
	const page = useFlowSettingsHost();
	const debouncedQuery = refDebounced(query, 300);
	const hasEnabled = spec.fields.some((field) => field.name === "enabled");
	const rows = ref<FlowDoc[]>([]);
	const loaded = ref(false);
	const loading = ref(false);
	const error = ref("");
	const hasMore = ref(false);
	let request = 0;

	// Frappe's `in` reads a null app as "": a record with no app shows in every app's list
	const allFilters = () => {
		const own = spec.byApp && app();
		return own ? { ...filters(), app: ["in", [...[own].flat(), ""]] } : filters();
	};

	// by value: a getter may hand back an equal object anew
	watch([debouncedQuery, () => JSON.stringify(allFilters())], () => load(), {
		immediate: true,
	});
	onBeforeUnmount(() => request++);

	async function load(append = false) {
		if (append && loading.value) return;
		const own = ++request;
		loading.value = true;
		error.value = "";
		const query = debouncedQuery.value.trim().replace(/[\\%_]/g, "\\$&");
		try {
			const data = await call<FlowDoc[]>("frappe.client.get_list", {
				doctype: spec.doctype,
				fields: hasEnabled ? [...(spec.listFields ?? []), "enabled"] : spec.listFields,
				filters: allFilters(),
				or_filters: query
					? (spec.searchFields ?? spec.listFields ?? []).map((field) => [
							field,
							"like",
							`%${query}%`,
						])
					: [],
				order_by: `${spec.orderBy ?? `${spec.titleField} asc`}, name asc`,
				limit_start: append ? rows.value.length : 0,
				limit_page_length: PAGE_LENGTH + 1,
			});
			if (own !== request) return;
			hasMore.value = data.length > PAGE_LENGTH;
			if (!append) rows.value = [];
			rows.value.push(...data.slice(0, PAGE_LENGTH));
			loaded.value = true;
		} catch (err) {
			if (own !== request) return;
			if (!append) rows.value = []; // so Retry starts over
			error.value = (err as Error).message;
		} finally {
			if (own === request) loading.value = false;
		}
	}

	// a deleted record goes now, not when the reload lands
	function drop(name: string | null) {
		rows.value = rows.value.filter((row) => row.name !== name);
		load();
	}

	const saving = new Set<FlowDoc["name"]>();
	// the switch moves once the save may go; a failed save puts it back; a click while the
	// row still saves is ignored, so two saves never race
	async function setEnabled(row: FlowDoc, on: boolean) {
		if (saving.has(row.name)) return;
		const title = String(row[spec.titleField ?? "name"] || row.name);
		if (!on && !(await confirmTurnOff(title, spec.offMessage))) return;
		const was = row.enabled;
		row.enabled = on ? 1 : 0;
		saving.add(row.name);
		try {
			await call("frappe.client.set_value", {
				doctype: spec.doctype,
				name: row.name,
				fieldname: "enabled",
				value: on ? 1 : 0,
			});
			page.changed(spec.doctype);
		} catch (err) {
			row.enabled = was;
			toast.error((err as Error).message);
		} finally {
			saving.delete(row.name);
		}
	}

	return {
		rows,
		loaded,
		loading,
		error,
		hasMore,
		hasEnabled,
		debouncedQuery,
		load,
		drop,
		setEnabled,
	};
}

// Asks once before a switch turns `title` off (what stops is `message`); turning on asks nothing.
export function confirmTurnOff(title: string, message?: string) {
	return new Promise<boolean>((resolve) => {
		dialog.danger({
			title: __("Turn off {0}", [title]),
			size: "lg",
			message,
			confirmLabel: __("Turn off"),
			cancelLabel: __("Cancel", [], "Secondary button in warning dialog"),
			onConfirm: () => resolve(true),
			onCancel: () => resolve(false),
		});
	});
}

// One document of `props.spec`'s doctype: loaded by `props.name` (or the single), or a blank new
// one. Multi-link fields are edited as name lists and written back as child rows. It reports
// to `emit` as "saved" and "deleted"; Cmd+S / Ctrl+S saves, as in the Desk, where `form` (the
// form element) sits: a page's record doesn't save under a dialog's. A new record belongs to
// `props.app`, the first when a host names several.
export function useRecord(
	props: { spec: Spec; name?: string | null; app?: string | string[] },
	emit: (event: "saved" | "deleted", doc?: FlowDoc) => void,
) {
	const page = useFlowSettingsHost();
	const doc = ref<FlowDoc | null>(null);
	const original = ref("");
	const error = ref("");
	const saving = ref(false);
	const running = ref<string | null>(null);
	const form = ref<HTMLFormElement | null>(null);

	const isNew = computed(() => !props.spec.single && !doc.value?.name);
	const canWrite = computed(() => page.can(props.spec.doctype, isNew.value ? "create" : "write"));
	// an app's own record is deleted only with the app
	const canDelete = computed(
		() =>
			!isNew.value &&
			!props.spec.single &&
			!doc.value?.is_system_generated &&
			page.can(props.spec.doctype, "delete"),
	);
	// a record not loaded, or that failed to load, has no edits
	const dirty = computed(() => !!doc.value && JSON.stringify(doc.value) !== original.value);
	inject(FLOW_SETTINGS_DIRTY, null)?.(dirty);
	const visibleFields = computed(() =>
		props.spec.fields.filter((field) => !field.when || field.when(doc.value!)),
	);
	// none until the record is in: a rule may read it
	const actions = computed(() =>
		(doc.value ? (props.spec.actions ?? []) : []).filter(
			(action) => !action.when || action.when(doc.value!),
		),
	);
	const multilinks = computed(() =>
		props.spec.fields.filter((field) => field.type === "multilink"),
	);
	const renameField = computed(() => props.spec.fields.find((field) => field.rename)?.name);

	function isLocked(field: Field) {
		return !!field.locked?.(doc.value!);
	}

	function adopt(data: FlowDoc) {
		const value = { ...data };
		for (const field of multilinks.value)
			value[field.name] = ((data[field.name] ?? []) as FlowDoc[]).map((row) => row[field.child!]);
		doc.value = value;
		original.value = JSON.stringify(value);
	}

	async function load() {
		error.value = "";
		try {
			if (props.spec.single)
				adopt(
					await call<FlowDoc>("frappe.client.get", {
						doctype: props.spec.doctype,
					}),
				);
			else if (props.name)
				adopt(
					await call<FlowDoc>("frappe.client.get", {
						doctype: props.spec.doctype,
						name: props.name,
					}),
				);
			else {
				const [app] = [props.app ?? []].flat();
				adopt({ ...newDoc(props.spec), ...(props.spec.byApp && app ? { app } : {}) });
			}
		} catch (err) {
			error.value = (err as Error).message;
		}
	}
	onMounted(load);

	// pressed in the form's own dialog, or outside any for a form in none
	function onKey(event: KeyboardEvent) {
		if (page.isPageKey?.(event, form.value)) return;
		if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
			event.preventDefault();
			const dialogOf = (el: EventTarget | null) =>
				(el as Element | null)?.closest?.("[role=dialog]") ?? null;
			// in the island's shadow root, event.target is only the root's host
			const target = event.composedPath()[0];
			if (canWrite.value && dialogOf(target) === dialogOf(form.value)) save();
		}
	}
	onMounted(() => window.addEventListener("keydown", onKey));
	onBeforeUnmount(() => window.removeEventListener("keydown", onKey));

	function payload(source: FlowDoc = doc.value!) {
		const value: FlowDoc = { ...source, doctype: props.spec.doctype };
		for (const field of multilinks.value)
			value[field.name] = ((source[field.name] ?? []) as string[]).map((name) => ({
				[field.child!]: name,
			}));
		// a JSON column rejects "": an empty editor means no value at all
		for (const field of props.spec.fields)
			if (field.language === "json" && !value[field.name]) value[field.name] = null;
		return value;
	}

	const warn = (text: string) => (error.value = text);
	async function save() {
		if (saving.value || !dirty.value) return;
		saving.value = true;
		error.value = "";
		try {
			if (!(await confirmed())) return;
			const from = doc.value!.name!;
			const to = renameTo();
			const method = isNew.value ? "frappe.client.insert" : "frappe.client.save";
			const saved = to
				? await rename(to)
				: await call<FlowDoc>(method, { doc: payload() }, warn);
			adopt(saved);
			if (to) page.renamed(props.spec.doctype, from, to);
			page.changed(props.spec.doctype);
			toast.success(
				to ? __("Renamed") : method === "frappe.client.insert" ? __("Created") : __("Saved"),
			);
			emit("saved", saved);
		} catch (err) {
			error.value = (err as Error).message;
		} finally {
			saving.value = false;
		}
	}

	// a spec may ask before a save with side effects
	async function confirmed() {
		const ask = await props.spec.confirmSave?.(
			doc.value!,
			JSON.parse(original.value),
			page.state.boot,
		);
		if (!ask) return true;
		return new Promise<boolean>((resolve) => {
			dialog.confirm({
				title: ask.title,
				size: "lg",
				message: ask.message,
				actions: [
					{
						label: __("Cancel", [], "Secondary button in warning dialog"),
						variant: "outline",
						onClick: () => resolve(false),
					},
					{ label: ask.label, variant: "solid", onClick: () => resolve(true) },
				],
				onCancel: () => resolve(false),
			});
		});
	}

	// a saved record is named after its rename field, so changing that field renames it
	function renameTo() {
		const field = renameField.value;
		if (isNew.value || !field) return null;
		const to = String(doc.value![field] ?? "").trim();
		return to && to !== doc.value!.name && to !== JSON.parse(original.value)[field] ? to : null;
	}

	// the other edits save under the current name first; Frappe's rename then moves every
	// link to the record and sets the field to the new name
	async function rename(to: string) {
		const field = renameField.value!;
		const rest = { ...doc.value, [field]: JSON.parse(original.value)[field] };
		if (JSON.stringify(rest) !== original.value) {
			const saved = await call<FlowDoc>("frappe.client.save", { doc: payload(rest) }, warn);
			adopt(saved);
			// these edits stand even if the rename fails
			page.changed(props.spec.doctype);
			emit("saved", saved);
			doc.value![field] = to;
		}
		await call("frappe.client.rename_doc", {
			doctype: props.spec.doctype,
			old_name: doc.value!.name,
			new_name: to,
		});
		return call<FlowDoc>("frappe.client.get", {
			doctype: props.spec.doctype,
			name: to,
		});
	}

	function remove() {
		const title = doc.value![props.spec.titleField!] || doc.value!.name;
		dialog.danger({
			title: __("Delete this {0}?", [props.spec.singular]),
			size: "lg",
			message: __("“{0}” will be permanently removed.", [title]),
			onConfirm: async ({ close }: { close: () => void }) => {
				try {
					await call("frappe.client.delete", {
						doctype: props.spec.doctype,
						name: doc.value!.name,
					});
					page.changed(props.spec.doctype);
					toast.success(__("Deleted"));
					close();
					emit("deleted");
				} catch (err) {
					error.value = (err as Error).message;
					close();
				}
			},
		});
	}

	// a doc method's answer; frappe returns the whole body when it also sends docs
	async function runAction(action: Action) {
		running.value = action.label;
		error.value = "";
		try {
			const result = await call<DocMethodAnswer>("run_doc_method", {
				dt: props.spec.doctype,
				dn: doc.value!.name,
				method: action.method,
				args: action.args ?? {},
			});
			const message = (result?.docs ? result.message : result) as {
				message?: string;
			} | null;
			toast.success(message?.message ?? action.success ?? __("Done"));
			await load();
		} catch (err) {
			error.value = (err as Error).message;
		} finally {
			running.value = null;
		}
	}

	return {
		doc,
		original,
		form,
		error,
		saving,
		running,
		isNew,
		canWrite,
		canDelete,
		dirty,
		visibleFields,
		actions,
		isLocked,
		save,
		remove,
		runAction,
	};
}
