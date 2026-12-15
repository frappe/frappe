// Copyright (c) 2024, Frappe Technologies and contributors
// For license information, please see license.txt

const call_debug = (frm) => {
	frm.trigger("debug");
};

frappe.ui.form.on("Permission Inspector", {
	refresh(frm) {
		frm.disable_save();
		render_result(frm);
	},
	docname: call_debug,
	ref_doctype(frm) {
		frm.doc.docname = ""; // Usually doctype change invalidates docname
		call_debug(frm);
		frm.trigger("add_custom_perm_types");
	},
	user: call_debug,
	permission_type: call_debug,
	debug(frm) {
		frm.inspection = null;
		frm.inspection_failed = false;
		frm.doc.output = "";
		frm.refresh_field("output");
		const request = (frm.inspection_request = Symbol());
		if (!(frm.doc.ref_doctype && frm.doc.user)) {
			render_result(frm);
			return;
		}

		// a slow response for older inputs must not replace a newer one
		render_loading(frm);
		frappe.call({
			method: "frappe.core.doctype.permission_inspector.permission_inspector.inspect",
			args: {
				ref_doctype: frm.doc.ref_doctype,
				docname: frm.doc.docname,
				user: frm.doc.user,
				permission_type: frm.doc.permission_type,
			},
			callback: (r) => {
				if (frm.inspection_request !== request) return;
				frm.inspection = r.message;
				frm.doc.output = r.message.output;
				frm.refresh_field("output");
			},
			always: () => {
				if (frm.inspection_request !== request) return;
				frm.inspection_failed = !frm.inspection;
				render_result(frm);
			},
		});
	},
	add_custom_perm_types(frm) {
		if (!frm.doc.ref_doctype) return;

		const doctype_ptype_map = frm.doc.__onload.doctype_ptype_map;
		if (!Object.keys(doctype_ptype_map).length) return;

		const standard_options = frm.meta.fields.find(
			(f) => f.fieldname === "permission_type"
		).options;
		const custom_options = doctype_ptype_map[frm.doc.ref_doctype]?.join("\n");

		frm.set_df_property(
			"permission_type",
			"options",
			`${standard_options}\n${custom_options}`
		);
	},
});

function render_loading(frm) {
	const $wrapper = frm.get_field("result").$wrapper;
	const block = (height) => frappe.ui.skeleton.html({ height, css_class: "rounded-lg" });
	$wrapper
		.attr("aria-busy", "true")
		.html(
			`<div class="flex flex-col gap-5">${block("64px")}${block("88px")}${block(
				"160px"
			)}</div>`
		);
}

function render_result(frm) {
	const $wrapper = frm.get_field("result").$wrapper.removeAttr("aria-busy").empty();
	const inspection = frm.inspection;

	if (frm.inspection_failed) {
		$wrapper.append(
			frappe.ui.empty_state({
				icon: "circle-x",
				title: __("Could not inspect permissions"),
				description: __("Check the error message, change the inputs and try again."),
			})
		);
		return;
	}

	if (!inspection) {
		$wrapper.append(
			frappe.ui.empty_state({
				icon: "shield-check",
				title: __("Inspect permissions"),
				description: __(
					"Select a document type and a user to see what the user can do and why."
				),
			})
		);
		return;
	}

	const $result = $('<div class="flex flex-col gap-6"></div>').appendTo($wrapper);
	$result.append(verdict(frm, inspection));
	$result.append(
		section(
			__("Access"),
			__("What {0} can do on {1}. Click an action to see how it was decided.", [
				inspection.user,
				target_label(frm),
			]),
			access_badges(frm, inspection.access)
		)
	);
	$result.append(
		section(
			__("Roles"),
			__("Roles assigned to {0}.", [inspection.user]),
			badge_row(inspection.roles.map((role) => ({ label: __(role) })))
		)
	);
	$result.append(
		section(
			__("How this was decided"),
			__("Each check, in the order it ran."),
			steps_list(inspection.steps)
		)
	);
}

function target_label(frm) {
	const doctype = __(frm.doc.ref_doctype);
	return frm.doc.docname ? `${doctype} ${frm.doc.docname}` : doctype;
}

function ptype_label(ptype) {
	return __(frappe.unscrub(ptype));
}

function verdict(frm, { allowed, user }) {
	const args = [user, ptype_label(frm.doc.permission_type), target_label(frm)];
	return frappe.ui.alert({
		theme: allowed ? "green" : "red",
		title: allowed ? __("Allowed") : __("Not allowed"),
		description: allowed
			? __("{0} has {1} access to {2}.", args)
			: __("{0} does not have {1} access to {2}.", args),
	});
}

function section(title, description, $content) {
	const escape = frappe.utils.escape_html;
	return $(`<section class="flex flex-col gap-3">
		<div class="flex flex-col gap-1">
			<div class="text-base-medium text-ink-gray-8">${escape(title)}</div>
			<div class="text-p-sm text-ink-gray-5">${escape(description)}</div>
		</div>
	</section>`).append($content);
}

function badge_row(badges) {
	if (!badges.length) {
		return $(`<div class="text-sm text-ink-gray-5">${__("None")}</div>`);
	}
	return $('<div class="flex flex-wrap gap-2"></div>').append(
		badges.map((opts) => frappe.ui.badge(opts))
	);
}

function access_badges(frm, access) {
	const $row = $('<div class="flex flex-wrap gap-2"></div>');
	for (const [ptype, allowed] of Object.entries(access)) {
		const label = ptype_label(ptype);
		$(
			'<button type="button" class="appearance-none border-0 bg-transparent p-0 cursor-pointer"></button>'
		)
			.attr("aria-pressed", String(ptype === frm.doc.permission_type))
			.attr(
				"aria-label",
				allowed ? __("{0}: allowed", [label]) : __("{0}: not allowed", [label])
			)
			.append(
				frappe.ui.badge({
					label,
					icon: allowed ? "check" : "x",
					theme: allowed ? "green" : "gray",
					variant: ptype === frm.doc.permission_type ? "outline" : "subtle",
					size: "lg",
				})
			)
			.on("click", () => frm.set_value("permission_type", ptype))
			.appendTo($row);
	}
	return $row;
}

function steps_list(steps) {
	const $list = $('<ol class="list-none m-0 p-0 border rounded-lg"></ol>');
	steps.forEach((step, index) => {
		const $item = $(`<li class="flex gap-3 px-4 py-3">
			<span class="flex shrink-0 size-5 items-center justify-center rounded-full bg-surface-gray-2 text-xs-medium text-ink-gray-6">${
				index + 1
			}</span>
		</li>`).appendTo($list);
		const $body = $('<div class="flex flex-col flex-1 min-w-0 gap-2"></div>')
			.append(
				`<div class="text-p-sm text-ink-gray-8 break-words">${frappe.utils.escape_html(
					step.message
				)}</div>`
			)
			.appendTo($item);
		if (index) $item.addClass("border-t");
		if (step.data != null) $body.append(step_data(step.data));
	});
	return $list;
}

function step_data(data) {
	if (Array.isArray(data)) {
		return badge_row(data.map((value) => ({ label: String(value) })));
	}
	if ($.isPlainObject(data)) {
		return permission_summary(data);
	}
	return $(
		`<code class="text-sm text-ink-gray-7">${frappe.utils.escape_html(String(data))}</code>`
	);
}

function permission_summary(perms) {
	const granted = (dict) =>
		Object.entries(dict)
			.filter(([key, value]) => key !== "has_if_owner_enabled" && typeof value === "number")
			.filter(([, value]) => value)
			.map(([ptype]) => ({ label: ptype_label(ptype), theme: "green", size: "sm" }));

	const $summary = $('<div class="flex flex-col gap-2"></div>').append(
		badge_row(granted(perms))
	);
	const if_owner = granted(perms.if_owner || {});
	if (if_owner.length) {
		$summary.append(
			$('<div class="flex flex-col gap-1.5"></div>')
				.append(`<div class="text-xs text-ink-gray-5">${__("Only if owner")}</div>`)
				.append(badge_row(if_owner))
		);
	}
	return $summary;
}
