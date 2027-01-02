const FULL_HEIGHT_PAGE_CLASS = "full-height-page";

let leaving_to = null;
let leaving = null;

frappe.pages["print-format-builder"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Print Format Editor"),
		single_column: true,
	});

	$(wrapper).on("hide", () => {
		document.body.classList.remove(FULL_HEIGHT_PAGE_CLASS);
		frappe.app?.sidebar?.unfold_after_leaving_page();
	});

	// hot reload in development
	if (frappe.boot.developer_mode) {
		frappe.hot_update = frappe.hot_update || [];
		frappe.hot_update.push(() => load_print_format_builder(wrapper));
	}
};

frappe.pages["print-format-builder"].on_page_show = function (wrapper) {
	document.body.classList.add(FULL_HEIGHT_PAGE_CLASS);
	frappe.app?.sidebar?.fold_for_page();
	load_print_format_builder(wrapper);
};

function load_print_format_builder(wrapper) {
	let route = frappe.get_route();
	let $parent = $(wrapper).find(".layout-main-section");

	if (route.length < 2) {
		frappe.set_route("List", "Print Format");
		return;
	}

	const current = frappe.print_format_builder;
	if (current?.has_unsaved_changes?.() && route[1] !== leaving_to) {
		if (current.print_format === route[1]) return;
		if (leaving) {
			leaving.target = route[1];
			leaving.restored = true;
			frappe.route_flags.replace_route = true;
			frappe.set_route("print-format-builder", current.print_format);
			return;
		}
		leaving = { target: route[1], restored: false };
		current.flush().then(
			() => {
				const { target, restored } = leaving;
				leaving = null;
				leaving_to = target;
				restored
					? frappe.set_route("print-format-builder", target)
					: load_print_format_builder(wrapper);
			},
			() => {
				const { target, restored } = leaving;
				leaving = null;
				if (!restored) history.back();
				current.warn_unsaved(() => {
					leaving_to = target;
					frappe.set_route("print-format-builder", target);
				});
			}
		);
		return;
	}
	leaving = null;
	leaving_to = null;
	const { flow_request } = frappe.provide("frappe.printing");
	delete frappe.printing.flow_request;
	current?.destroy?.();
	$parent.empty();

	wrapper.page.set_breadcrumbs([
		{ label: __("Print Format"), href: "/desk/print-format" },
		{ label: route[1] },
	]);
	wrapper.page.set_title(route[1]);

	frappe.model.with_doc("Print Format", route[1], () => {
		if (frappe.get_route()[1] !== route[1]) return;
		const doc = frappe.get_doc("Print Format", route[1]);
		if (
			doc?.__onload?.renders_from_file ||
			doc?.custom_format ||
			doc?.print_designer ||
			(doc?.standard === "Yes" && !frappe.boot.developer_mode)
		) {
			if (doc.__onload?.renders_from_file) {
				frappe.msgprint(
					__(
						"{0} is rendered from an HTML file and cannot be edited in the Print Format Editor.",
						[route[1].bold()]
					)
				);
			} else if (doc.print_designer) {
				frappe.msgprint(
					__(
						"{0} was made with Print Designer. Convert it to an editor format before you edit it in the Print Format Editor.",
						[route[1].bold()]
					)
				);
			} else if (!doc.custom_format) {
				frappe.msgprint(
					__("{0} is a standard format. Duplicate it to make changes.", [
						route[1].bold(),
					])
				);
			}
			frappe.route_flags.replace_route = true;
			frappe.set_route("Form", "Print Format", route[1]);
			return;
		}
		mount_print_format_builder(
			wrapper,
			$parent,
			route[1],
			flow_request?.print_format === route[1] ? flow_request : null
		);
	});
}

function mount_print_format_builder(wrapper, $parent, print_format, flow_request) {
	frappe.require("print_format_builder.bundle.js").then(() => {
		if (frappe.get_route()[1] !== print_format) return;
		frappe.print_format_builder = new frappe.ui.PrintFormatBuilder({
			wrapper: $parent,
			page: wrapper.page,
			print_format,
			flow_request,
		});
	});
}
