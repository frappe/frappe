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
		this.copy_button = this.frm.add_custom_button(__("Copy log"), () =>
			frappe.utils.copy_to_clipboard(this.result.log)
		);
		this.copy_button.prepend(frappe.utils.icon("copy", "sm"));
		this.inspect();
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
		field.$wrapper.toggleClass("pi-field-error", Boolean(message));
		field.$wrapper.find(".help-box").toggleClass("text-extra-muted", !message);
	}

	render() {
		this.update_access_select();
		this.copy_button?.prop("disabled", !this.result);
		const $wrapper = this.frm.get_field("result").$wrapper;
		$wrapper.attr("aria-busy", this.state === "loading" ? "true" : null);
		$wrapper.html(this.body_html());
	}

	body_html() {
		switch (this.state) {
			case "empty":
				return `<div class="pi-blank">${__("Pick a DocType and a user")}</div>`;
			case "loading":
				return loading_html();
			case "failed":
				return `<div class="pi-blank">${__(
					"Could not inspect permissions. Check the inputs and try again."
				)}</div>`;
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
		const tag = stage.decided ? `<span class="pi-tag">${__("Decided here")}</span>` : "";
		return `<li class="pi-stage" data-status="${stage.status}" ${
			stage.decided ? "data-decided" : ""
		}>
			<span class="pi-node">${icon ? frappe.utils.icon(icon, "xs") : ""}</span>
			<span class="pi-stage-title">${frappe.utils.escape_html(stage.title)}</span>
			<span class="pi-reason">${this.reason_html(stage)}</span>
			${tag}
		</li>`;
	}

	reason_html(stage) {
		const escape = frappe.utils.escape_html;
		if (stage.stage === "roles" && stage.status !== "skip" && stage.data.applies !== false) {
			return this.roles_html(stage);
		}
		if (stage.stage === "hooks" && stage.status === "deny") {
			const method = stage.data.hooks.at(-1).method;
			const short_name = method.split(".").slice(-2).join(".");
			return `<code title="${escape(method)}">${escape(short_name)}</code> ${__(
				"returned False"
			)}`;
		}
		if (stage.stage === "user_permissions" && stage.status === "deny") {
			return `${escape(stage.reason)} <a class="pi-link" data-action="user-permissions">${__(
				"View"
			)}</a>`;
		}
		return escape(stage.reason);
	}

	// the roles that decided come first; the rest fold away, since users often have 60 or more
	roles_html(stage) {
		const escape = frappe.utils.escape_html;
		const { roles, granted_by, creator_only } = stage.data;
		let lead;
		if (granted_by.length) {
			lead = granted_by.map(
				(role) => `<span class="pi-chip" data-strong>${escape(__(role))}</span>`
			);
		} else if (creator_only.length) {
			lead = creator_only.map(
				(role) =>
					`<span class="pi-chip">${escape(__(role))} <small>${__(
						"creator only"
					)}</small></span>`
			);
		} else {
			lead = [`<span>${escape(stage.reason)}</span>`];
		}

		const others = roles.filter(
			(role) => !granted_by.includes(role) && !creator_only.includes(role)
		);
		if (others.length <= 4 || this.all_roles) {
			const chips = others.map(
				(role) => `<span class="pi-chip" data-muted>${escape(__(role))}</span>`
			);
			const less =
				others.length > 4
					? `<button type="button" class="pi-more" data-action="toggle-roles">${__(
							"Less"
					  )}</button>`
					: "";
			return [...lead, ...chips, less].join("");
		}
		const more =
			granted_by.length || creator_only.length
				? __("+{0} more", [others.length])
				: __("+{0} roles", [others.length]);
		return `${lead.join(
			""
		)}<button type="button" class="pi-more" data-action="toggle-roles">${more}</button>`;
	}

	make_access_select() {
		const $wrapper = this.frm.get_field("access").$wrapper;
		$wrapper.html(`<div class="form-group">
			<div class="clearfix"><label class="control-label">${__("Access")}</label></div>
			<div class="control-input-wrapper"><div class="control-input">
				<button type="button" class="form-control pi-access"></button>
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
		$result.off("click.pi").on("click.pi", "[data-action]", (e) => {
			if (e.currentTarget.dataset.action === "toggle-roles") {
				this.all_roles = !this.all_roles;
				this.render();
			} else {
				this.open_user_permissions();
			}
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
				<span class="pi-access-value">${right_label(ptype)}</span>
				${frappe.utils.icon("chevrons-up-down", "sm")}`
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

	open_user_permissions() {
		const stage = this.result.stages.find((s) => s.stage === "user_permissions");
		frappe.set_route("List", "User Permission", {
			user: this.frm.doc.user,
			allow: stage.data.doctype,
		});
	}
}

function right_label(ptype) {
	return __(frappe.unscrub(ptype || ""));
}

function loading_html() {
	const row = (width) => `<div class="pi-skeleton-stage">
		${frappe.ui.skeleton.html({ width: "24px", height: "24px" })}
		${frappe.ui.skeleton.html({ width, height: "10px" })}
	</div>`;
	return `<section class="pi-result">
		${frappe.ui.skeleton.html({ width: "120px", height: "14px", css_class: "pi-skeleton-verdict" })}
		${row("60%")}${row("45%")}${row("70%")}
	</section>`;
}
