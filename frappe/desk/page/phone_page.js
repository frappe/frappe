/* global wrapper */
// The three phone pages include this in on_page_load. Desk keeps the wrapper across visits.
const page = frappe.ui.make_app_page({ parent: wrapper, single_column: true });
const container = $('<div class="island-page-body direct-desk-page">').appendTo(
	$(wrapper).find(".page-content")
)[0];
const name = wrapper.page_name;
const skeleton = $('<div class="island-page-skeleton" aria-busy="true">')
	.append("<div></div>".repeat(6))
	.appendTo(container);
let state;
let pending;
let title;

function set_title(value) {
	title = value;
	page.set_breadcrumbs([{ label: title }]);
	frappe.utils.set_title(title);
}

$(wrapper).on("hide", () => document.body.classList.remove("island-page"));
$(wrapper).on("show", async () => {
	if (!frappe.is_mobile()) {
		frappe.route_flags.replace_route = true;
		if (name === "profile") frappe.set_route("Form", "User", frappe.session.user);
		if (name === "notifications") frappe.set_route("List", "Notification Log");
		if (name === "search") {
			frappe.set_route("/desk");
			frappe.app.awesome_bar?.open();
		}
		return;
	}
	document.body.classList.add("island-page");
	if (title) set_title(title);
	const props = {
		route: frappe.get_route().slice(1),
		query: Object.fromEntries(new URLSearchParams(location.search)),
	};
	if (state) {
		Object.assign(state, props);
		return;
	}
	pending = props;
	try {
		// Only the compiled build gets its Vue runtime from the bottom bar.
		if (!frappe.boot.desk_source_modules) {
			const bar = frappe.assets.bundled_asset("bottom_bar.bundle.js");
			await frappe.assets.load_asset(bar, bar);
			if (!frappe.Vue?.createApp) throw new Error("Phone navigation did not load");
		}
		const { mount } = await import(
			"/assets/frappe/js/desk_pages/" +
				name +
				".js?v=" +
				encodeURIComponent(window._version_number)
		);
		if (state || pending !== props || frappe.get_route()[0] !== name) return;
		skeleton.remove();
		state = mount(container, {
			...props,
			onTitle: set_title,
			onActions: () => page.clear_menu(),
		});
	} catch (error) {
		console.error(error);
		container.textContent = __("Could not load this page. Please refresh.");
	}
});
