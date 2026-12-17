import { h, computed, inject, onMounted } from "vue";

export default {
	setup() {
		const store = inject("$store");
		const { print_format } = store;
		const { has_draft } = store.draft;
		const { list: versions, viewing: viewing_version } = store.versions;

		const published = computed(() => {
			const { published_on, published_by, modified, modified_by } = print_format.value;
			if (published_on) return { on: published_on, by: published_by };
			return has_draft.value ? {} : { on: modified, by: modified_by };
		});
		const published_when = computed(() =>
			published.value.on ? when(published.value.on) : ""
		);
		const published_by = computed(() => published.value.by);

		function when(value) {
			return frappe.datetime.prettyDate(value);
		}

		function view(version) {
			store.versions.view(version);
		}

		function view_published() {
			view({ published: true, label: __("Published version"), when: published_when.value });
		}

		function restore(v) {
			frappe.confirm(
				__(
					"Replace your current draft with {0}? Nothing prints differently until you Save & Apply.",
					[frappe.utils.bold(v.label || when(v.creation))]
				),
				() => store.versions.restore(v.name)
			);
		}

		function remove(v) {
			frappe.confirm(
				__("Delete the version {0}? This cannot be undone.", [
					frappe.utils.bold(v.label || when(v.creation)),
				]),
				() => store.versions.remove(v.name)
			);
		}

		function discard() {
			frappe.confirm(
				__("Discard your unapplied changes and go back to what this format prints?"),
				() => store.draft.discard()
			);
		}

		onMounted(() => store.versions.load());
		function action(title, icon, run, theme) {
			return h("button", {
				class: "es-button pfb-history-action",
				"data-size": "xs",
				"data-variant": "ghost",
				"data-theme": theme,
				"data-icon-button": "true",
				title,
				onClick(e) {
					e.stopPropagation();
					run();
				},
				innerHTML: frappe.utils.icon(icon, "sm"),
			});
		}
		function row(kind, current, label, meta, onClick, actions = [], owner, key = kind) {
			return h(
				"div",
				{
					key,
					class: [
						"pfb-history-row pfb-history-row--link",
						{ "pfb-history-row--current": current },
					],
					onClick,
				},
				[
					h("span", { class: "pfb-history-dot", "data-kind": kind }),
					h("div", { class: "pfb-history-text" }, [
						h("div", { class: "pfb-history-name" }, label),
						h("div", { class: "pfb-history-meta" }, meta),
					]),
					...actions,
					owner && h("span", { innerHTML: frappe.avatar(owner, "avatar-xs") }),
				]
			);
		}
		return () => {
			const draft = has_draft.value;
			const current = viewing_version.value;
			const published_label =
				(draft ? __("What prints now") : __("Current version")) +
				(published_when.value ? " · " + published_when.value : "");
			return h("div", { class: "pfb-history-list" }, [
				draft &&
					row(
						"current",
						!current,
						__("Current version"),
						__("Working draft · not applied yet"),
						() => store.versions.exit()
					),
				row(
					"published",
					current?.published || (!draft && !current),
					__("Published version"),
					published_label,
					() => (draft ? view_published() : store.versions.exit()),
					[
						draft &&
							action(
								__("Discard the draft and go back to this"),
								"rotate-ccw",
								discard
							),
					],
					published_by.value
				),
				versions.value.length > 0 &&
					h("div", { class: "pfb-history-label" }, __("Saved versions")),
				...versions.value.map((v) => {
					const manual = v.type === "Manual";
					const label = v.label || __("Saved");
					return row(
						manual ? "named" : "saved",
						current?.name === v.name,
						label,
						(manual ? "" : __("Save & Apply") + " · ") + when(v.creation),
						() => view({ ...v, label, when: when(v.creation) }),
						[
							action(__("Restore this version as your draft"), "rotate-ccw", () =>
								restore(v)
							),
							action(__("Delete this version"), "trash", () => remove(v), "red"),
						],
						v.owner,
						v.name
					);
				}),
			]);
		};
	},
};
