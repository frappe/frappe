frappe.ui.form.on("User", {
	setup: function (frm) {
		frm.set_query("default_workspace", () => {
			return {
				filters: {
					for_user: ["in", ["", frappe.session.user]],
				},
			};
		});
	},
	before_load: function (frm) {
		let update_tz_options = function () {
			frm.fields_dict.time_zone.set_data(frappe.all_timezones);
		};

		if (!frappe.all_timezones) {
			frappe.call({
				method: "frappe.core.doctype.user.user.get_timezones",
				type: "GET",
				callback: function (r) {
					frappe.all_timezones = r.message.timezones;
					update_tz_options();
				},
			});
		} else {
			update_tz_options();
		}
	},

	time_zone: function (frm) {
		if (frm.doc.time_zone && frm.doc.time_zone.startsWith("Etc")) {
			frm.set_df_property(
				"time_zone",
				"description",
				__("Note: Etc timezones have their signs reversed.")
			);
		}
	},

	module_profile: function (frm) {
		if (frm.doc.module_profile) {
			frappe.call({
				method: "frappe.core.doctype.user.user.get_module_profile",
				args: {
					module_profile: frm.doc.module_profile,
				},
				type: "GET",
				callback: function (data) {
					frm.set_value("block_modules", []);
					$.each(data.message || [], function (i, v) {
						let d = frm.add_child("block_modules");
						d.module = v.module;
					});

					// if I am able to edit module profile,
					// module editor should always be available, but just in case
					if (frm.module_editor) {
						frm.module_editor.disable = 1;
						frm.module_editor.show();
					}
				},
			});
		}
	},

	onload: function (frm) {
		frm.can_edit_roles = has_access_to_edit_user();

		if (frm.is_new() && frm.roles_editor) {
			frm.roles_editor.reset();
		}

		frm.fields_dict.new_password?.$input?.attr("autocomplete", "new-password");

		if (
			frm.can_edit_roles &&
			!frm.is_new() &&
			["System User", "Website User"].includes(frm.doc.user_type)
		) {
			if (!frm.roles_editor) {
				const role_area = $('<div class="role-editor">').appendTo(
					frm.fields_dict.roles_html.wrapper
				);

				frm.roles_editor = new frappe.RoleEditor(
					role_area,
					frm,
					frm.doc.role_profiles && frm.doc.role_profiles.length ? 1 : 0
				);

				if (frm.doc.user_type == "System User" && frm.doc.__onload?.all_modules) {
					var module_area = $("<div>").appendTo(frm.fields_dict.modules_html.wrapper);
					frm.module_editor = new frappe.ModuleEditor(
						frm,
						module_area,
						frm.doc.module_profile ? 1 : 0
					);
				}
			} else {
				frm.roles_editor.show();
			}
		}
	},
	refresh: function (frm) {
		let doc = frm.doc;

		frappe.xcall("frappe.apps.get_apps", undefined, "GET").then((r) => {
			let apps = r?.map((r) => r.name) || [];
			frm.set_df_property("default_app", "options", ["", ...apps]);
		});

		if (frm.is_new()) {
			frm.set_value("time_zone", frappe.sys_defaults.time_zone);
		}

		if (
			["System User", "Website User"].includes(frm.doc.user_type) &&
			!frm.is_new() &&
			!frm.roles_editor &&
			frm.can_edit_roles
		) {
			frm.reload_doc();
			return;
		}

		frm.toggle_display(["sb1", "sb3", "modules_access"], false);
		if (frm.is_new() && has_access_to_edit_user()) {
			frm.toggle_display(["sb1", "sb3", "modules_access"], true);
		}
		frm.trigger("setup_impersonation");

		if (!frm.is_new()) {
			if (has_access_to_edit_user()) {
				frm.add_custom_button(
					__("Set User Permissions"),
					function () {
						frappe.route_options = {
							user: doc.name,
						};
						frappe.set_route("List", "User Permission");
					},
					__("Permissions"),
					"default",
					"shield"
				);

				frm.add_custom_button(
					__("View Permitted Documents"),
					() =>
						frappe.set_route("query-report", "Permitted Documents For User", {
							user: frm.doc.name,
						}),
					__("Permissions")
				);

				frm.add_custom_button(
					__("View Doctype Permissions"),
					() =>
						frappe.set_route("query-report", "User Doctype Permissions", {
							user: frm.doc.name,
						}),
					__("Permissions")
				);

				frm.toggle_display(["sb1", "sb3", "modules_access"], true);
			}

			if (cint(frm.doc.enabled) && frm.has_perm("write")) {
				frm.add_custom_button(
					__("Change Password"),
					() =>
						frappe.ui.show_change_password_dialog(frm.doc.name, () =>
							frm.reload_doc()
						),
					__("Password"),
					"default",
					"key-round"
				);
			}

			if (frm.doc.__onload?.can_request_email_change) {
				frm.add_custom_button(__("Change Email"), () => frm.events.change_email(frm));
			}

			frm.add_custom_button(
				__("Reset Password"),
				function () {
					frappe.call({
						method: "frappe.core.doctype.user.user.reset_password",
						args: {
							user: frm.doc.email,
						},
					});
				},
				__("Password"),
				"default",
				"key-round"
			);

			if (frappe.user.has_role("System Manager")) {
				frappe.db.get_single_value("LDAP Settings", "enabled").then((value) => {
					if (value === 1 && frm.doc.name != "Administrator") {
						frm.add_custom_button(
							__("Reset LDAP Password"),
							function () {
								const d = new frappe.ui.Dialog({
									title: __("Reset LDAP Password"),
									fields: [
										{
											label: __("New Password"),
											fieldtype: "Password",
											fieldname: "new_password",
											reqd: 1,
										},
										{
											label: __("Confirm New Password"),
											fieldtype: "Password",
											fieldname: "confirm_password",
											reqd: 1,
										},
										{
											label: __("Logout All Sessions"),
											fieldtype: "Check",
											fieldname: "logout_sessions",
										},
									],
									primary_action: (values) => {
										if (values.new_password !== values.confirm_password) {
											frappe.throw(__("Passwords do not match!"));
										}
										return frappe
											.call(
												"frappe.integrations.doctype.ldap_settings.ldap_settings.reset_password",
												{
													user: frm.doc.email,
													password: values.new_password,
													logout: values.logout_sessions,
												}
											)
											.then(() => d.hide());
									},
								});
								d.show();
							},
							__("Password")
						);
					}
				});
			}

			if (
				frappe.defaults.is_enabled("enable_two_factor_auth") &&
				(frappe.session.user == doc.name || frappe.user.has_role("System Manager"))
			) {
				frm.add_custom_button(
					__("Reset OTP Secret"),
					function () {
						frappe.call({
							method: "frappe.twofactor.reset_otp_secret",
							args: {
								user: frm.doc.name,
							},
						});
					},
					__("Password")
				);
			}

			frm.trigger("enabled");

			if (frm.roles_editor && frm.can_edit_roles) {
				frm.roles_editor.disable =
					frm.doc.role_profiles && frm.doc.role_profiles.length ? 1 : 0;
				frm.roles_editor.show();
			}

			if (frm.module_editor) {
				frm.module_editor.disable = frm.doc.module_profile ? 1 : 0;
				frm.module_editor.show();
			}

			if (frappe.session.user == doc.name) {
				// update display settings
				if (doc.user_image) {
					frappe.boot.user_info[frappe.session.user].image = frappe.utils.get_file_link(
						doc.user_image
					);
				}
			}
		}
		if (frm.doc.user_emails && frappe.model.can_create("Email Account")) {
			var found = 0;
			for (var i = 0; i < frm.doc.user_emails.length; i++) {
				if (frm.doc.email == frm.doc.user_emails[i].email_id) {
					found = 1;
				}
			}
			if (!found) {
				frm.add_custom_button(__("Create User Email"), function () {
					if (!frm.doc.email) {
						frappe.msgprint(__("Email is mandatory to create User Email"));
						return;
					}
					frm.events.create_user_email(frm);
				});
			}
		}

		if (frappe.route_flags.unsaved === 1) {
			delete frappe.route_flags.unsaved;
			for (let i = 0; i < frm.doc.user_emails.length; i++) {
				frm.doc.user_emails[i].idx = frm.doc.user_emails[i].idx + 1;
			}
			frm.dirty();
		}
		frm.trigger("time_zone");
	},
	validate: function (frm) {
		if (frm.roles_editor) {
			frm.roles_editor.set_roles_in_table();
		}
	},
	enabled: function (frm) {
		var doc = frm.doc;
		if (!frm.is_new() && has_access_to_edit_user()) {
			frm.toggle_display(["sb1", "sb3", "modules_access"], doc.enabled);
			frm.set_df_property("enabled", "read_only", 0);
		}

		frm.toggle_enable(
			"email",
			frm.is_new() || (frm.doc.name !== "Guest" && frappe.user.has_role("System Manager"))
		);
	},
	change_email(frm) {
		const method = (name) => `frappe.core.doctype.user.user.${name}`;
		const code_fields = ["current_email_code", "new_email_code"];

		const dialog = new frappe.ui.Dialog({
			title: __("Change Email"),
			dismissible: "static",
			fields: [
				{
					fieldname: "new_email",
					fieldtype: "Data",
					options: "Email",
					label: __("New Email"),
					description: __(
						"We'll send a verification code to this email and to your current email."
					),
				},
				{
					fieldname: "current_email_code",
					fieldtype: "Data",
					label: __("Current Email Code"),
					length: 6,
				},
				{
					fieldname: "new_email_code",
					fieldtype: "Data",
					label: __("New Email Code"),
					length: 6,
				},
			],
		});

		const server_message = (r) => JSON.parse(JSON.parse(r._server_messages)[0]).message;
		const show_error = (r) => dialog.set_alert(server_message(r), "danger");
		const error_handlers = {
			ValidationError: show_error,
			InvalidEmailAddressError: show_error,
		};

		const show_fields = (fieldnames) => {
			for (const name of ["new_email", ...code_fields]) {
				dialog.set_df_property(name, "hidden", !fieldnames.includes(name));
				dialog.set_df_property(name, "reqd", fieldnames.includes(name));
			}
			dialog.set_focus(dialog.get_field(fieldnames[0]));
		};

		const ask_for_new_email = (label) => {
			show_fields(["new_email"]);
			dialog.clear_alert();

			const provider = frm.doc.__onload?.social_login_provider;
			if (provider) {
				dialog.set_alert(
					__(
						"You sign in with {0}. Make sure you can still sign in after this change, or you could get locked out.",
						[frappe.utils.escape_html(provider)]
					),
					"warning"
				);
			}

			dialog.get_secondary_btn().addClass("hide");
			dialog.set_primary_action(label, ({ new_email }) =>
				frappe
					.call({
						method: method("request_email_change"),
						args: { new_email },
						btn: dialog.get_primary_btn(),
						error_handlers,
					})
					.then(({ message: current_email }) =>
						ask_for_codes(current_email, new_email.trim().toLowerCase())
					)
			);
		};

		const ask_for_codes = (current_email, new_email) => {
			const escape = frappe.utils.escape_html;

			dialog.clear_alert();
			for (const name of code_fields) {
				dialog.set_value(name, "");
				dialog.get_field(name).$input.attr({
					inputmode: "numeric",
					autocomplete: "one-time-code",
				});
			}

			dialog.set_df_property(
				"current_email_code",
				"label",
				__("Code sent to {0}", [escape(current_email)])
			);
			dialog.set_df_property(
				"current_email_code",
				"description",
				__("If you can't get emails there, ask a System Manager to change your email.")
			);
			dialog.set_df_property(
				"new_email_code",
				"label",
				__("Code sent to {0}", [escape(new_email)])
			);
			show_fields(code_fields);

			dialog.set_secondary_action(() => ask_for_new_email(__("Send Verification Codes")));
			dialog.set_secondary_action_label(__("Back"));

			dialog.set_primary_action(__("Change Email"), (values) =>
				frappe
					.call({
						method: method("confirm_email_change"),
						args: {
							current_email_code: values.current_email_code,
							new_email_code: values.new_email_code,
						},
						btn: dialog.get_primary_btn(),
						error_handlers: {
							...error_handlers,
							LinkExpired: (r) => {
								ask_for_new_email(__("Send New Codes"));
								dialog.set_alert(server_message(r), "warning");
							},
						},
					})
					.then(() => {
						dialog.hide();
						frm.reload_doc();
						frappe.show_alert({
							message: __("Your email is now {0}", [escape(new_email)]),
							indicator: "green",
						});
					})
			);
		};

		ask_for_new_email(__("Send Verification Codes"));
		dialog.show();
	},
	create_user_email: function (frm) {
		frappe.call({
			method: "frappe.core.doctype.user.user.has_email_account",
			args: {
				email: frm.doc.email,
			},
			type: "GET",
			callback: function (r) {
				if (!Array.isArray(r.message) || !r.message.length) {
					frappe.route_options = {
						email_id: frm.doc.email,
						awaiting_password: 1,
						enable_incoming: 1,
					};
					frappe.model.with_doctype("Email Account", function (doc) {
						doc = frappe.model.get_new_doc("Email Account");
						frappe.route_flags.linked_user = frm.doc.name;
						frappe.route_flags.delete_user_from_locals = true;
						frappe.set_route("Form", "Email Account", doc.name);
					});
				} else {
					frappe.route_flags.create_user_account = frm.doc.name;
					frappe.set_route("Form", "Email Account", r.message[0]["name"]);
				}
			},
		});
	},
	revoke_api_keys(frm) {
		if (frm.is_dirty()) {
			frappe.msgprint(__("Save or discard your changes before revoking API keys."));
			return;
		}

		frappe.confirm(
			__(
				"Revoke the API key and secret for this user? Integrations using these credentials will stop working."
			),
			() =>
				frappe
					.xcall("frappe.core.doctype.user.user.revoke_api_keys", { user: frm.doc.name })
					.then(() => frm.reload_doc())
		);
	},
	generate_keys: function (frm) {
		frappe.call({
			method: "frappe.core.doctype.user.user.generate_keys",
			args: {
				user: frm.doc.name,
			},
			callback: function (r) {
				if (r.message) {
					show_api_key_dialog(r.message.api_key, r.message.api_secret);
					frm.reload_doc();
				}
			},
		});
	},
	after_save: function (frm) {
		/**
		 * Checks whether the effective value has changed.
		 *
		 * @param {Array.<string>} - Tuple with new override, previous override,
		 *   and optionally fallback.
		 * @returns {boolean} - Whether the resulting value has effectively changed
		 */
		const has_effectively_changed = ([new_override, prev_override, fallback = undefined]) => {
			const prev_effective = prev_override || fallback;
			const new_effective = new_override || fallback;
			return new_override !== undefined && prev_effective !== new_effective;
		};

		const doc = frm.doc;
		const boot = frappe.boot;
		const attr_tuples = [
			[doc.language, boot.user.language, boot.sysdefaults.language],
			[doc.time_zone, boot.time_zone.user, boot.time_zone.system],
			[doc.desk_theme, boot.user.desk_theme], // No system default.
		];

		if (doc.name === frappe.session.user && attr_tuples.some(has_effectively_changed)) {
			frappe.msgprint(__("Refreshing..."));
			window.location.reload();
		}
	},
	setup_impersonation: function (frm) {
		if (
			(frappe.session.user === "Administrator" || frm.has_perm("impersonate")) &&
			frm.doc.name !== frappe.session.user &&
			!frm.is_new()
		) {
			frm.add_custom_button(__("Impersonate"), () => {
				if (frm.doc.restrict_ip) {
					frappe.msgprint({
						message:
							"There's IP restriction for this user, you can not impersonate as this user.",
						title: "IP restriction is enabled",
					});
					return;
				}
				frappe.prompt(
					[
						{
							fieldname: "reason",
							fieldtype: "Small Text",
							label: "Reason for impersonating",
							description: __("Note: This will be shared with user."),
							reqd: 1,
						},
					],
					(values) => {
						frappe
							.xcall("frappe.core.doctype.user.user.impersonate", {
								user: frm.doc.name,
								reason: values.reason,
							})
							.then(() => window.location.reload());
					},
					__("Impersonate as {0}", [frm.doc.full_name]),
					__("Confirm")
				);
			});
		}
	},
});

frappe.ui.form.on("User Email", {
	email_account(frm, cdt, cdn) {
		let child_row = locals[cdt][cdn];
		frappe.model.get_value(
			"Email Account",
			child_row.email_account,
			"auth_method",
			(value) => {
				child_row.used_oauth = value.auth_method === "OAuth";
				frm.refresh_field("user_emails", cdn, "used_oauth");
			}
		);
	},
});

frappe.ui.form.on("User Role Profile", {
	role_profiles_add: function (frm) {
		if (frm.doc.role_profiles.length > 0) {
			if (frm.roles_editor) {
				frm.roles_editor.disable = 1;
			}
			frm.call("populate_role_profile_roles").then(() => {
				if (frm.roles_editor) {
					frm.roles_editor.show();
				}
			});
		}
	},
	role_profiles_remove: function (frm) {
		if (frm.doc.role_profiles.length == 0) {
			if (frm.roles_editor) {
				frm.roles_editor.disable = 0;
				frm.roles_editor.show();
			}
		}
	},
});

function has_access_to_edit_user() {
	return has_common(frappe.user_roles, get_roles_for_editing_user());
}

function get_roles_for_editing_user() {
	return (
		frappe
			.get_meta("User")
			.permissions.filter((perm) => perm.permlevel >= 1 && perm.write)
			.map((perm) => perm.role) || ["System Manager"]
	);
}

function show_api_key_dialog(api_key, api_secret) {
	const dialog = new frappe.ui.Dialog({
		title: __("API Keys"),
		fields: [
			{
				label: __("API Key"),
				fieldname: "api_key",
				fieldtype: "Code",
				read_only: 1,
				default: api_key,
			},
			{
				label: __("API Secret"),
				fieldname: "api_secret",
				fieldtype: "Code",
				read_only: 1,
				default: api_secret,
			},
		],
		size: "large",
		primary_action_label: __("Download"),
		primary_action: () => {
			frappe.tools.downloadify(
				[
					["api_key", "api_secret"],
					[api_key, api_secret],
				],
				"System Manager",
				"frappe_api_keys"
			);

			dialog.hide();
		},
		secondary_action_label: __("Copy token to clipboard"),
		secondary_action: () => {
			const token = `${api_key}:${api_secret}`;
			frappe.utils.copy_to_clipboard(token);
			dialog.hide();
		},
	});

	dialog.show();
	dialog.show_message(
		__("Store the API secret securely. It won't be displayed again."),
		"yellow",
		1
	);
}

frappe.ui.form.on("User Session Display", {
	sign_out(frm, doctype, name) {
		frappe
			.xcall("frappe.core.doctype.user.user.clear_session", { sid_hash: name })
			.then(() => frm.reload_doc());
	},
});
