// Copyright (c) 2024, Frappe Technologies and contributors
// For license information, please see license.txt

const views = new WeakMap();
const view = (frm) => views.get(frm);

frappe.ui.form.on("Permission Inspector", {
	setup(frm) {
		views.set(frm, new PermissionInspectorView(frm));
	},
	refresh(frm) {
		frm.disable_save();
		view(frm).refresh();
	},
	ref_doctype(frm) {
		// a record of the old DocType means nothing for the new one
		frm.doc.docname = "";
		frm.refresh_field("docname");
		view(frm).inspect();
	},
	docname: (frm) => view(frm).inspect(),
	user: (frm) => view(frm).inspect(),
	permission_type: (frm) => view(frm).inspect(),
});

class PermissionInspectorView {
	constructor(frm) {
		this.frm = frm;
		this.result = null;
		this.state = "empty"; // empty | loading | ready | not_found | failed
		this.all_roles = false;
	}

	refresh() {
		this.make_access_select();
		this.log_button = this.frm.add_custom_button(__("Show Raw Log"), () => this.show_log());
		this.inspect();
	}

	show_log() {
		// a read-only Code field comes with a copy button
		new frappe.ui.Dialog({
			title: __("Raw Log"),
			size: "large",
			fields: [
				{ fieldtype: "Code", fieldname: "log", read_only: 1, default: this.result.log },
			],
		}).show();
	}

	args() {
		const { ref_doctype, docname, user, permission_type } = this.frm.doc;
		if (!ref_doctype || !user) return null;
		return { ref_doctype, docname: docname || null, user, permission_type };
	}

	inspect() {
		const args = this.args();
		this.result = null;
		this.all_roles = false;
		this.set_doc_error(null);
		this.state = args ? "loading" : "empty";
		this.render();
		if (!args) return;

		// answers for older inputs must not replace the current one
		const current = () => JSON.stringify(args) === JSON.stringify(this.args());
		frappe.call({
			method: "frappe.core.doctype.permission_inspector.permission_inspector.get_permission_trace",
			args,
			callback: (r) => {
				if (!current()) return;
				if (r.message.not_found) {
					this.state = "not_found";
					this.set_doc_error(r.message.not_found);
				} else {
					this.state = "ready";
					this.result = r.message;
				}
				this.render();
			},
			error_callback: () => {
				if (!current()) return;
				this.state = "failed";
				this.render();
			},
		});
	}

	set_doc_error(message) {
		const field = this.frm.get_field("docname");
		field.df.invalid = Boolean(message);
		field.set_invalid();
		field.set_description(message ? frappe.utils.escape_html(message) : "");
	}

	render() {
		this.update_access_select();
		this.log_button?.prop("disabled", !this.result);
		const $wrapper = this.frm.get_field("result").$wrapper;
		$wrapper.attr("aria-busy", this.state === "loading" ? "true" : null);
		$wrapper.html(this.body_html());
	}

	body_html() {
		switch (this.state) {
			case "empty":
				return frappe.ui.empty_state.html({ title: __("Pick a DocType and a user") });
			case "loading":
				return loading_html();
			case "failed":
				return frappe.ui.empty_state.html({
					title: __("Could not inspect permissions"),
					description: __("Check the inputs and try again."),
				});
			case "ready":
				return this.result_html();
			default:
				return "";
		}
	}

	result_html() {
		const { allowed, stages } = this.result;
		const verdict = frappe.ui.badge.html({
			label: allowed ? __("Allowed") : __("Not allowed"),
			theme: allowed ? "green" : "red",
		});
		// a table keeps the reasons in one column without any CSS
		return `<section class="pb-2" aria-live="polite">
			<h2 class="flex align-center text-lg-semibold mb-3">
				${right_label(this.frm.doc.permission_type)}<span class="ml-2">${verdict}</span>
			</h2>
			<table class="pi-rail table table-borderless table-sm w-auto mb-0">
				<tbody>${stages.map((stage) => this.stage_html(stage)).join("")}</tbody>
			</table>
		</section>`;
	}

	stage_html(stage) {
		const skipped = stage.status === "skip";
		const icon = {
			grant: "circle-check",
			pass: "circle-check",
			deny: "circle-x",
			miss: "circle-minus",
			skip: "circle-dashed",
		}[stage.status];
		// solid, so it doesn't read as one more role
		const tag = stage.decided
			? `<div class="mt-1">${badge(__("Decided here"), "solid")}</div>`
			: "";
		return `<tr class="${skipped ? "text-extra-muted" : ""}">
			<td class="pl-0">${frappe.utils.icon(icon, "md", "", "", "d-block", true)}</td>
			<td class="whitespace-nowrap pr-4 ${skipped ? "" : "text-base-semibold"}">
				${frappe.utils.escape_html(stage.title)}${tag}
			</td>
			<td>${this.reason_html(stage)}</td>
		</tr>`;
	}

	reason_html(stage) {
		const escape = frappe.utils.escape_html;
		if (stage.stage === "roles" && stage.status !== "skip" && stage.data.applies !== false) {
			return this.roles_html(stage);
		}
		if (stage.stage === "user_permissions" && stage.status === "deny") {
			const filters = new URLSearchParams({
				user: this.frm.doc.user,
				allow: stage.data.doctype,
			});
			return `${escape(stage.reason)} ${link_button(__("View"), {
				href: `/app/user-permission?${filters}`,
			})}`;
		}
		return escape(stage.reason);
	}

	// the roles that decided come first; the rest fold away, since users often have 60 or more
	roles_html(stage) {
		const { roles, granted_by, creator_only } = stage.data;
		const lead_roles = granted_by.length ? granted_by : creator_only;
		const label = (role) =>
			granted_by.length ? __(role) : __("{0}, creator only", [__(role)]);
		const lead = lead_roles.length
			? lead_roles.map((role) => badge(label(role)))
			: [frappe.utils.escape_html(stage.reason)];

		const others = roles.filter((role) => !lead_roles.includes(role));
		const toggle = { attrs: { "data-action": "toggle-roles" } };
		if (others.length <= 4 || this.all_roles) {
			const less = others.length > 4 ? link_button(__("Less"), toggle) : "";
			return [...lead, ...others.map((role) => badge(__(role), "outline")), less].join("");
		}
		const n = others.length;
		const more = lead_roles.length ? __("+{0} more", [n]) : __("+{0} roles", [n]);
		return lead.join("") + link_button(more, toggle);
	}

	make_access_select() {
		const $wrapper = this.frm.get_field("access").$wrapper;
		// the Select control's markup, so its arrow and spacing apply
		$wrapper.html(`<div class="frappe-control form-group" data-fieldtype="Select">
			<div class="clearfix"><label class="control-label">${__("Access")}</label></div>
			<div class="control-input-wrapper"><div class="control-input flex align-center">
				<button type="button" class="form-control flex align-center text-left"></button>
				<div class="select-icon">${frappe.utils.icon("chevrons-up-down", "sm")}</div>
			</div></div>
		</div>`);
		this.$access = $wrapper.find("button.form-control");
		new frappe.ui.Dropdown({
			trigger: this.$access,
			align: "end",
			options: () =>
				this.access_options().map((ptype) => ({
					label: right_label(ptype),
					selected: ptype === this.frm.doc.permission_type,
					css_class: `indicator ${this.access_color(ptype)}`,
					onclick: () => this.frm.set_value("permission_type", ptype),
				})),
		});

		const $result = this.frm.get_field("result").$wrapper;
		$result.off("click.pi").on("click.pi", "[data-action=toggle-roles]", () => {
			this.all_roles = !this.all_roles;
			this.render();
		});
	}

	update_access_select() {
		if (!this.$access) return;
		const ptype = this.frm.doc.permission_type;
		const state = { green: __("allowed"), red: __("not allowed"), gray: __("does not apply") };
		const color = this.result ? this.access_color(ptype) : null;
		this.$access
			.prop("disabled", !this.result)
			.attr(
				"aria-label",
				color ? `${__("Access")}: ${right_label(ptype)}, ${state[color]}` : __("Access")
			)
			.html(
				`${color ? `<span class="indicator ${color}"></span>` : ""}
				<span>${right_label(ptype)}</span>`
			);
	}

	// the rights that apply to the DocType, and the current one even when it doesn't
	access_options() {
		const options = Object.keys(this.result?.access || {});
		const current = this.frm.doc.permission_type;
		return options.includes(current) ? options : [...options, current];
	}

	access_color(ptype) {
		const access = this.result.access;
		if (!(ptype in access)) return "gray";
		return access[ptype] ? "green" : "red";
	}
}

function right_label(ptype) {
	return __(frappe.unscrub(ptype || ""));
}

function badge(label, variant = "subtle") {
	return frappe.ui.badge.html({ label, variant, size: "sm", css_class: "mr-1 mb-1" });
}

function link_button(label, opts) {
	return frappe.ui.button.html({ label, variant: "ghost", size: "xs", ...opts });
}

function loading_html() {
	const bar = (width) => frappe.ui.skeleton.html({ width, height: "12px", css_class: "mb-4" });
	return `<section class="pb-2">${bar("120px")}${bar("60%")}${bar("45%")}${bar(
		"70%"
	)}</section>`;
}
