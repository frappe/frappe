import { Vue, mount_page, on_phone_visit } from "./phone_page.js";
const { h, onUnmounted, ref, vModelText, watch, withDirectives } = Vue;

const ICONS = {
	New: "plus",
	"In List": "list-filter",
	List: "list",
	Form: "file-text",
	Report: "chart-column",
	"query-report": "chart-column",
	Page: "file",
	Workspace: "layout-grid",
	Workspaces: "layout-grid",
	Dashboard: "gauge",
	Calendar: "calendar",
	Tree: "network",
	Layout: "panels-top-left",
	Executable: "zap",
	Search: "search",
};

function icon(name) {
	return h("svg", { "aria-hidden": "true" }, [h("use", { href: "#icon-" + name })]);
}

function result_icon(option) {
	const route = Array.isArray(option.route) ? option.route[0] : option.route?.split("/")[0];
	return icon(ICONS[option.default] || ICONS[option.type] || ICONS[route] || "history");
}

// Desk highlights matches in its own labels. App hook results are always plain text.
function content(option, text) {
	return option.from_hook ? { textContent: text } : { innerHTML: text };
}

const component = {
	props: { route: Array, query: Object },
	emits: ["title", "actions"],
	setup(props, { emit }) {
		const awesome_bar = frappe.app.awesome_bar;
		const text = ref("");
		const results = ref([]);
		const input = ref(null);
		let seq = 0;
		let timer;

		function search() {
			if (!awesome_bar) return;
			const txt = text.value.trim().replace(/\s\s+/g, " ");
			const at = ++seq;
			results.value = awesome_bar
				.get_options(txt)
				.filter((option) => !Array.isArray(option.route) || option.route[0] !== "search");

			if (txt.length > 1 && frappe.boot.has_awesomebar_search) {
				awesome_bar.get_hook_results(txt).then((items) => {
					if (at !== seq || !items.length) return;
					const hooks = items.map((item) => ({ ...item, from_hook: true }));
					results.value = awesome_bar.merge_hook_results(results.value, hooks);
				});
			}
		}

		function cancel() {
			clearTimeout(timer);
			seq++;
		}

		watch(text, () => {
			cancel();
			timer = setTimeout(search, 50);
		});
		const wrapper = window.$(frappe.pages.search);
		wrapper.on("hide", cancel);
		onUnmounted(() => {
			cancel();
			wrapper.off("hide", cancel);
		});

		on_phone_visit(props, () => {
			cancel();
			emit("title", __("Search"));
			emit("actions", []);
			search();
			input.value?.focus();
		});

		function row(option) {
			return h(
				"button",
				{
					type: "button",
					onClick(event) {
						awesome_bar.open_option(option, event);
						text.value = "";
					},
				},
				[
					result_icon(option),
					h("span", { class: "search-label" }, [
						h("span", content(option, option.label || option.value)),
						option.description && option.description !== option.value
							? h("small", content(option, option.description))
							: null,
					]),
				]
			);
		}

		return () => {
			const query = text.value.trim();
			return h("section", { class: "direct-search", "data-slot": "search" }, [
				h("div", { "data-slot": "search-input" }, [
					icon("search"),
					withDirectives(
						h("input", {
							ref: input,
							type: "text",
							placeholder: __("Search or type a command"),
							"aria-label": __("Search"),
							"onUpdate:modelValue": (value) => (text.value = value),
						}),
						[[vModelText, text.value]]
					),
				]),
				h("p", query.length > 1 ? __("Results") : __("Recent")),
				results.value.length
					? results.value.slice(0, 99).map(row)
					: h(
							"div",
							{ class: "search-empty" },
							!awesome_bar
								? __("Search is turned off for you")
								: query
								? __("Nothing matches {0}", [query])
								: __("Nothing recent yet")
					  ),
			]);
		};
	},
};

export function mount(container, props) {
	return mount_page(component, container, props);
}
