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
		const badge = frappe.ui.badge.html({
			label: allowed ? __("Allowed") : __("Not allowed"),
			theme: allowed ? "green" : "red",
		});
		return `<section class="pi-result" aria-live="polite">
			<h2 class="pi-verdict">${right_label(this.frm.doc.permission_type)} ${badge}</h2>
			<ol class="pi-rail">${stages.map((stage) => this.stage_html(stage)).join("")}</ol>
		</section>`;
	}

	stage_html(stage) {
		const icon = { grant: "check", pass: "check", deny: "x", miss: "minus" }[stage.status];
		// solid, like the decided node, so it doesn't read as one more role
		const tag = stage.decided ? badge(__("Decided here"), "solid") : "";
		// role chips get their own line, so the tag stays beside the title
		const reason = has_role_chips(stage)
			? `<span class="pi-reason pi-reason-block">${this.roles_html(stage)}</span>`
			: `<span class="pi-reason">${this.reason_html(stage)}</span>`;
		return `<li class="pi-stage" data-status="${stage.status}" ${
			stage.decided ? "data-decided" : ""
		}>
			<span class="pi-node">${icon ? frappe.utils.icon(icon, "xs") : ""}</span>
			<span class="pi-stage-title">${frappe.utils.escape_html(stage.title)}</span>
			${reason}
			${tag}
		</li>`;
	}

	reason_html(stage) {
		const escape = frappe.utils.escape_html;
		if (stage.stage === "hooks" && stage.status === "deny") {
			const method = stage.data.hooks.at(-1).method;
			const short_name = method.split(".").slice(-2).join(".");
			return `<code title="${escape(method)}">${escape(short_name)}</code> ${__(
				"returned False"
			)}`;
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
		let lead = granted_by.map((role) => badge(__(role)));
		if (!lead.length) {
			lead = creator_only.length
				? creator_only.map((role) => badge(__("{0}, creator only", [__(role)])))
				: [frappe.utils.escape_html(stage.reason)];
		}

		const others = roles.filter((r) => !granted_by.includes(r) && !creator_only.includes(r));
		const toggle = { attrs: { "data-action": "toggle-roles" } };
		if (others.length <= 4 || this.all_roles) {
			const less = others.length > 4 ? link_button(__("Less"), toggle) : "";
			return [...lead, ...others.map((role) => badge(__(role), "outline")), less].join("");
		}
		const n = others.length;
		const has_lead = granted_by.length || creator_only.length;
		const more = has_lead ? __("+{0} more", [n]) : __("+{0} roles", [n]);
		return lead.join("") + link_button(more, toggle);
	}

	make_access_select() {
		const $wrapper = this.frm.get_field("access").$wrapper;
		// the Select control's markup, so its arrow and spacing apply
		$wrapper.html(`<div class="frappe-control form-group" data-fieldtype="Select">
			<div class="clearfix"><label class="control-label">${__("Access")}</label></div>
			<div class="control-input-wrapper"><div class="control-input flex align-center">
				<button type="button" class="form-control pi-access"></button>
				<div class="select-icon">${frappe.utils.icon("chevrons-up-down", "sm")}</div>
			</div></div>
		</div>`);
		this.$access = $wrapper.find(".pi-access");
		new frappe.ui.Dropdown({
			trigger: this.$access,
			align: "end",
			options: () =>
				this.access_options().map((ptype) => ({
					label: right_label(ptype),
					selected: ptype === this.frm.doc.permission_type,
					css_class: `pi-access-option indicator ${this.access_color(ptype)}`,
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

function has_role_chips(stage) {
	return stage.stage === "roles" && stage.status !== "skip" && stage.data.applies !== false;
}

function badge(label, variant = "subtle") {
	return frappe.ui.badge.html({ label, variant, size: "sm" });
}

function link_button(label, opts) {
	return frappe.ui.button.html({ label, variant: "ghost", size: "xs", ...opts });
}

function loading_html() {
	const bar = (width) => frappe.ui.skeleton.html({ width, height: "12px", css_class: "mb-4" });
	return `<section class="pi-result">${bar("120px")}${bar("60%")}${bar("45%")}${bar(
		"70%"
	)}</section>`;
}
