frappe.provide("frappe.ui");

const BOOT_USER_FIELDS = [
	"first_name",
	"last_name",
	"email_signature",
	"language",
	"filter_button_opens",
	"mute_sounds",
	"send_me_a_copy",
	"send_read_receipt",
	"show_absolute_datetime_in_timeline",
];

frappe.ui.show_user_settings = async function (default_tab) {
	let user_data;
	try {
		user_data = await _load_user_data();
	} catch (e) {
		frappe.ui.toast({
			message: __("Failed to load settings"),
			type: "error",
		});
		console.error(e);
		return;
	}

	// Discard any prior instance so we don't accumulate modals in the DOM.
	frappe.ui._user_settings_dialog?.$wrapper?.remove();

	const d = new frappe.ui.SettingsDialog({
		title: __("My Settings"),
		default_tab: default_tab || "profile",
		tabs: [
			{
				group: __("My Settings"),
				items: [
					_profile_tab(user_data),
					_email_tab(user_data),
					_appearance_tab(user_data),
					_preferences_tab(user_data),
					_lists_tab(user_data),
					_forms_tab(user_data),
					_reports_tab(user_data),
					_session_defaults_tab(),
					_connect_ai_tab(),
					_keyboard_shortcuts_tab(),
				],
			},
		],
	});

	frappe.ui._user_settings_dialog = d;
	d.show();
};

// The phone Profile page (desk/page/profile) draws these sections as screens of its own, so
// the two read one set of fields and save the same way.
frappe.ui.user_settings = {
	load: _load_user_data,
	save: _save_user,
	switches: (section) => _switches()[section],
	save_profile: _save_profile,
	upload_image: (on_success) => _upload_user_image(frappe.session.user, on_success),
	language_name: _language_name,
	// opens the small dialog that edits one field: language, time_zone or email_signature
	change(fieldname, user_data, on_save) {
		_change_user_field({ ..._CHANGEABLE[fieldname](user_data), on_save });
	},
};

async function _load_user_data() {
	if (!frappe.all_timezones) {
		const { message } = await frappe.call({
			method: "frappe.core.doctype.user.user.get_timezones",
			type: "GET",
		});
		frappe.all_timezones = message?.timezones || [];
	}

	// All from the server, not boot: the User form and this module both change them
	// after boot, and the profile page loads them again when it is shown again.
	const response = await frappe.db.get_value("User", frappe.session.user, [
		"full_name",
		"user_image",
		"first_name",
		"middle_name",
		"last_name",
		"username",
		"thread_notify",
		"time_zone",
		"notifications",
		"search_bar",
		"bulk_actions",
		"view_switcher",
		"form_sidebar",
		"timeline",
		"dashboard",
		"form_navigation_buttons",
		"report_split_view",
		"show_my_space",
		"dock_mode",
		"email_signature",
		"language",
		"mute_sounds",
		"send_me_a_copy",
		"send_read_receipt",
		"show_absolute_datetime_in_timeline",
		"filter_button_opens",
	]);
	return response.message;
}

// ─── helpers ──────────────────────────────────────────────────────────────────

function _save_user(fieldname_or_dict, value) {
	return frappe.db
		.set_value("User", frappe.session.user, fieldname_or_dict, value)
		.then((res) => {
			frappe.ui.toast({
				message: __("Saved"),
				description: __("Refresh to see changes"),
				type: "success",
				action: {
					label: __("Refresh"),
					onclick: () => location.reload(),
				},
			});
			if (frappe.boot.user) {
				// Update the user data in the boot user object
				if (typeof fieldname_or_dict === "string") {
					// If this is a boot user field, update the boot user object
					if (BOOT_USER_FIELDS.includes(fieldname_or_dict)) {
						frappe.boot.user[fieldname_or_dict] = value;
					}
				} else {
					// Loop over the fields and update the boot user object
					Object.keys(fieldname_or_dict).forEach((key) => {
						if (BOOT_USER_FIELDS.includes(key)) {
							frappe.boot.user[key] = fieldname_or_dict[key];
						}
					});
				}
			}
			return Promise.resolve(res);
		})
		.catch((e) => {
			frappe.ui.toast({ message: __("Failed to save"), type: "error" });
			console.error(e);
			throw e;
		});
}

// FieldGroup doesn't expose df.on_change cleanly, so we bind manually.
// Called from render(), by which point panel.fieldgroup is already set.
function _bind_switch_autosave(panel, fieldnames) {
	fieldnames.forEach((fn) => {
		const ctrl = panel.fieldgroup.fields_dict[fn];
		if (!ctrl || !ctrl.$input) return;
		ctrl.$input.on("change", () => _save_user(fn, ctrl.get_value()));
	});
}

// Each section's on/off settings: User fields saved the moment they change.
function _switches() {
	return {
		email: [
			{
				fieldname: "thread_notify",
				label: __("Send notifications for email threads"),
				description: __(
					"Get notified when there's a new reply in an email thread you're part of."
				),
			},
			{
				fieldname: "send_me_a_copy",
				label: __("Send me a copy of outgoing emails"),
				description: __("Receive a copy of every email you send in your inbox."),
			},
			{
				fieldname: "send_read_receipt",
				label: __("Request read receipts for outgoing emails"),
				description: __("Get notified when a recipient opens an email you send."),
			},
		],
		preferences: [
			{
				fieldname: "notifications",
				label: __("Allow notifications"),
				description: __(
					"Show desktop and in-app notifications for activity on your account."
				),
			},
			{
				fieldname: "search_bar",
				label: __("Show search bar"),
				description: __("Display the search bar in the navigation area for quick access."),
			},
			{
				fieldname: "show_my_space",
				label: __("Show My Space"),
				description: __("Add a link to your own private workspaces in the user menu."),
			},
			{
				fieldname: "mute_sounds",
				label: __("Mute sounds"),
				description: __(
					"Disable all notification and alert sounds across the application."
				),
			},
		],
		lists: [
			{
				fieldname: "bulk_actions",
				label: __("Allow bulk actions"),
				description: __(
					"Enable checkboxes to select multiple records and perform bulk operations."
				),
			},
			{
				fieldname: "view_switcher",
				label: __("Show view switcher"),
				description: __(
					"Allow switching between list, kanban, report, and other views from the toolbar"
				),
			},
		],
		forms: [
			{
				fieldname: "form_sidebar",
				label: __("Show sidebar"),
				description: __(
					"Display a sidebar in forms with attachments, preview image, tags, and other details."
				),
			},
			{
				fieldname: "timeline",
				label: __("Show timeline"),
				description: __(
					"Show the activity timeline with comments, emails, and version history."
				),
			},
			{
				fieldname: "dashboard",
				label: __("Show dashboard"),
				description: __(
					"Show a summary dashboard with charts and statistics, where available, at the top of forms."
				),
			},
			{
				fieldname: "show_absolute_datetime_in_timeline",
				label: __("Show absolute datetime in timeline"),
				description: __(
					"Display exact timestamps instead of relative time in the activity timeline."
				),
			},
			{
				fieldname: "form_navigation_buttons",
				label: __("Show navigation buttons"),
				description: __(
					"Show navigation buttons to view the previous and next record in the form toolbar."
				),
			},
		],
		reports: [
			{
				fieldname: "report_split_view",
				label: __("Split view"),
				description: __(
					"Open a linked document in a side panel instead of navigating away from the report. Not available on mobile."
				),
			},
		],
	};
}

function _switch_fields(section, user_data) {
	return _switches()[section].map((field) => ({
		fieldtype: "Switch",
		...field,
		default: user_data[field.fieldname],
	}));
}

function _bind_section_autosave(panel, section) {
	_bind_switch_autosave(
		panel,
		_switches()[section].map((field) => field.fieldname)
	);
}

function _section_heading(title, description) {
	const desc = description
		? `<div class="settings-dialog-section-description">${description}</div>`
		: "";
	return `<div class="settings-dialog-section-heading">
		<div class="settings-dialog-section-title">${title}</div>
		${desc}
	</div>`;
}

// ─── Profile ──────────────────────────────────────────────────────────────────

function _profile_tab(user_data) {
	return {
		id: "profile",
		label: __("Profile"),
		icon: "user",
		title: __("Profile"),
		description: __("Manage your profile information and display picture."),
		actions: [
			{
				label: __("View Full Profile"),
				click() {
					frappe.ui._user_settings_dialog?.hide();
					frappe.set_route("Form", "User", frappe.session.user);
				},
			},
			{
				label: __("Save"),
				variant: "solid",
				click(panel) {
					const values = panel.get_values();
					if (!values) return;
					return _save_profile(user_data, values).then(() => panel.refresh());
				},
			},
		],
		render(panel) {
			const user = frappe.session.user;
			const full_name = frappe.user_info(user).fullname || user;
			const email = frappe.session.user_email || user;

			panel.body.html(`
				<div class="flex flex-wrap items-center gap-3 pt-4 pb-5">
					<div class="profile-avatar-upload relative flex shrink-0 rounded-full overflow-hidden cursor-pointer" title="${__(
						"Upload Photo"
					)}">
						${frappe.ui.avatar.html({
							image: frappe.user_info(user).image,
							label: full_name,
							size: "3xl",
						})}
						<div class="profile-avatar-overlay absolute inset-0 flex items-center justify-center">${frappe.utils.icon(
							"camera",
							"md"
						)}</div>
					</div>
					<div class="flex flex-col gap-0.5">
						<div class="text-lg-semibold text-ink-gray-8">${frappe.utils.escape_html(full_name)}</div>
						<div class="text-sm text-ink-gray-6">${frappe.utils.escape_html(email)}</div>
					</div>
					${frappe.ui.button.html({
						label: __("Change Password"),
						css_class: "change-password-btn ms-auto",
					})}
				</div>
			`);

			panel.add_fields([
				{
					fieldtype: "Data",
					fieldname: "first_name",
					label: __("First Name"),
					reqd: 1,
					default: user_data.first_name || "",
				},
				{ fieldtype: "Column Break" },
				{
					fieldtype: "Data",
					fieldname: "middle_name",
					label: __("Middle Name"),
					default: user_data.middle_name || "",
				},
				{ fieldtype: "Section Break" },
				{
					fieldtype: "Data",
					fieldname: "last_name",
					label: __("Last Name"),
					default: user_data.last_name || "",
				},
				{ fieldtype: "Column Break" },
				{
					fieldtype: "Data",
					fieldname: "username",
					label: __("Username"),
					default: user_data.username || "",
				},
			]);

			panel.body
				.find(".profile-avatar-upload")
				.on("click", () => _upload_user_image(user, () => panel.refresh()));
			panel.body
				.find(".change-password-btn")
				.on("click", () => frappe.ui.show_change_password_dialog(user));
		},
	};
}

// Saves the name fields and username, and the full name desk shows for the user.
function _save_profile(user_data, values) {
	// get_values() omits empty fields, but the server needs explicit empty
	// strings to clear previously-set values.
	const payload = {
		first_name: values.first_name || "",
		middle_name: values.middle_name || "",
		last_name: values.last_name || "",
		username: values.username || "",
	};
	return _save_user(payload).then(() => {
		Object.assign(user_data, payload);
		const fn = [payload.first_name, payload.middle_name, payload.last_name]
			.filter(Boolean)
			.join(" ");
		if (frappe.boot.user_info?.[frappe.session.user]) {
			frappe.boot.user_info[frappe.session.user].fullname = fn || frappe.session.user;
		}
	});
}

let _opening_uploader = false;

async function _upload_user_image(user, on_success) {
	// a second click while the User meta loads opens nothing
	if (_opening_uploader) return;
	_opening_uploader = true;
	try {
		await frappe.model.with_doctype("User");
	} finally {
		_opening_uploader = false;
	}
	new frappe.ui.FileUploader({
		doctype: "User",
		docname: user,
		fieldname: "user_image",
		allow_multiple: false,
		make_attachments_public:
			frappe.meta.get_docfield("User", "user_image")?.make_attachment_public ||
			frappe.get_meta("User")?.make_attachments_public,
		restrictions: {
			allowed_file_types: ["image/*"],
		},
		on_success: (file) => {
			_save_user("user_image", file.file_url).then(() => {
				if (frappe.boot.user_info?.[user]) {
					frappe.boot.user_info[user].image = file.file_url;
				}
				on_success(file);
			});
		},
	});
}

// ─── Email ────────────────────────────────────────────────────────────────────

function _email_tab(user_data) {
	return {
		id: "email",
		label: __("Email"),
		icon: "mail",
		title: __("Email"),
		description: __("Configure your email settings."),
		fields: [
			..._switch_fields("email", user_data),
			{ fieldtype: "Section Break", label: __("Email Signature") },
			{
				fieldtype: "Text Editor",
				fieldname: "email_signature",
				default: user_data.email_signature || "",
			},
		],
		actions: [
			{
				label: __("Save"),
				variant: "solid",
				click(panel) {
					return _save_user("email_signature", panel.get_value("email_signature"));
				},
			},
		],
		render(panel) {
			_bind_section_autosave(panel, "email");
		},
	};
}

// ─── Appearance ───────────────────────────────────────────────────────────────

function _appearance_tab(user_data) {
	return {
		id: "appearance",
		label: __("Appearance"),
		icon: "sun",
		title: __("Appearance"),
		description: __("Theme and layout preferences."),
		render(panel) {
			panel.body.append(
				_section_heading(__("Theme"), __("Switch between light, dark, or system theme."))
			);

			// ThemeSwitcher renders the cards itself; we just embed its body.
			// The instance also constructs an unused frappe.ui.Dialog — discard
			// that wrapper to prevent it from leaking into the DOM.
			const theme_switcher = new frappe.ui.ThemeSwitcher();
			theme_switcher.dialog.$wrapper.remove();
			panel.body.append(theme_switcher.body);

			panel.body.append(
				_section_heading(
					__("Layout"),
					__("Choose whether forms should be displayed in compact or full width.")
				)
			);
			_render_layout_cards(panel);

			panel.body.append(
				_section_heading(
					__("Dock"),
					__(
						"Keep the app dock beside the sidebar, or let it slide in from the left edge."
					)
				)
			);
			_render_dock_cards(panel, user_data);
		},
	};
}

function _render_layout_cards(panel) {
	const is_full = JSON.parse(localStorage.container_fullwidth || "false");
	const options = [
		{ name: "compact", label: __("Compact"), full: false },
		{ name: "full", label: __("Full Width"), full: true },
	];

	const $grid = $(`<div class="flex gap-3 mb-4 max-w-lg"></div>`);

	options.forEach((opt) => {
		const selected = opt.full === is_full;
		const $card = $(`
			<div class="theme-card-wrapper${selected ? " selected" : ""}">
				<button type="button" class="theme-card">
					<div class="theme-card-preview">${_layout_preview_window(opt.name)}</div>
					<div class="theme-card-footer">
						<span class="theme-card-label">${opt.label}</span>
						<span class="theme-card-radio"></span>
					</div>
				</button>
			</div>
		`);

		$card.on("click", () => {
			if ($card.hasClass("selected")) return;
			$grid.find(".theme-card-wrapper").removeClass("selected");
			$card.addClass("selected");
			// Two cards, so clicking the other one always means toggling.
			frappe.ui.toolbar.toggle_full_width();
		});

		$grid.append($card);
	});

	panel.body.append($grid);
}

function _layout_preview_window(type) {
	// The compact variant insets its body (px-8) so the fields look narrower than full width.
	return _preview_window({ body_class: type === "compact" ? "px-8" : "" });
}

function _render_dock_cards(panel, user_data) {
	const current = user_data.dock_mode === "Floating" ? "Floating" : "Pinned";
	const options = [
		{ value: "Pinned", label: __("Pinned") },
		{ value: "Floating", label: __("Floating") },
	];

	const $grid = $(`<div class="flex gap-3 mb-4 max-w-lg"></div>`);

	options.forEach((opt) => {
		const $card = $(`
			<div class="theme-card-wrapper${opt.value === current ? " selected" : ""}">
				<button type="button" class="theme-card">
					<div class="theme-card-preview">${_dock_preview_window(opt.value)}</div>
					<div class="theme-card-footer">
						<span class="theme-card-label">${opt.label}</span>
						<span class="theme-card-radio"></span>
					</div>
				</button>
			</div>
		`);

		$card.on("click", () => {
			if ($card.hasClass("selected")) return;
			$grid.find(".theme-card-wrapper").removeClass("selected");
			$card.addClass("selected");
			user_data.dock_mode = opt.value;
			_save_user("dock_mode", opt.value);
			// The dock is on screen behind the dialog, so it moves as soon as a card is picked.
			frappe.boot.desk_settings.dock_mode = opt.value;
			frappe.app.sidebar?.dock?.set_pinned(opt.value === "Pinned");
		});

		$grid.append($card);
	});

	panel.body.append($grid);
}

function _dock_preview_window(mode) {
	const tiles = '<span class="dock-preview-tile"></span>'.repeat(4);
	// Pinned: a rail of tiles as its own column, left of the sidebar. Floating: a tray of the
	// same tiles hovering over the sidebar's left edge.
	return mode === "Pinned"
		? _preview_window({ before_sidebar: `<div class="dock-preview-rail">${tiles}</div>` })
		: _preview_window({ overlay: `<div class="dock-preview-tray">${tiles}</div>` });
}

function _preview_window({ body_class = "", before_sidebar = "", overlay = "" } = {}) {
	const field = `<div class="theme-preview-field">
		<div class="theme-preview-label"></div>
		<div class="theme-preview-input"></div>
	</div>`;

	// The mock browser window: a "frame" tucked into the surface with the window
	// inset from its top + start edges (ps-5/pt-4), and the window drawing only
	// its top + start borders so the rest bleeds off.
	return `<div class="flex flex-1 bg-surface-base ps-5 pt-4 rounded-ss-sm">
		<div class="w-full flex flex-col overflow-hidden bg-surface-base border-t border-s rounded-ss-sm">
			<div class="theme-preview-titlebar">
				<span class="theme-preview-dot theme-preview-dot--red"></span>
				<span class="theme-preview-dot theme-preview-dot--yellow"></span>
				<span class="theme-preview-dot theme-preview-dot--green"></span>
			</div>
			<div class="theme-preview-content${overlay ? " dock-preview-floating" : ""}">
				${before_sidebar}
				<div class="theme-preview-sidebar"></div>
				<div class="theme-preview-main">
					<div class="theme-preview-header">
						<div class="theme-preview-header-title"></div>
						<div class="theme-preview-header-action"></div>
					</div>
					<div class="theme-preview-body ${body_class}">
						${field}${field}${field}${field}
					</div>
				</div>
				${overlay}
			</div>
		</div>
	</div>`;
}

// ─── Preferences ──────────────────────────────────────────────────────────────

function _preferences_tab(user_data) {
	return {
		id: "preferences",
		label: __("Preferences"),
		icon: "settings",
		title: __("Preferences"),
		description: __("Language, timezone and notification preferences."),
		fields: _switch_fields("preferences", user_data),
		render(panel) {
			_bind_section_autosave(panel, "preferences");

			panel.body.append(_section_heading(__("Locale")));

			const $lang = _add_preference_row(panel.body, {
				label: __("Language"),
				value: user_data.language,
				button_label: __("Change Language"),
				onClick() {
					_change_user_field({
						..._CHANGEABLE.language(user_data),
						on_save(value) {
							user_data.language = value;
							_set_language_label($lang, value);
						},
					});
				},
			});
			_set_language_label($lang, user_data.language);

			const $tz = _add_preference_row(panel.body, {
				label: __("Time Zone"),
				value: user_data.time_zone,
				button_label: __("Change Time Zone"),
				onClick() {
					_change_user_field({
						..._CHANGEABLE.time_zone(user_data),
						on_save(value) {
							user_data.time_zone = value;
							$tz.find(".preference-value").text(value || "");
						},
					});
				},
			});
		},
	};
}

function _add_preference_row(parent, { label, value, button_label, onClick }) {
	const $row = $(`
		<div class="flex justify-between items-center gap-8 py-2">
			<div class="flex flex-col min-w-0 gap-0.5">
				<div class="text-sm text-ink-gray-6">${label}</div>
				<div class="preference-value text-base text-ink-gray-8">${frappe.utils.escape_html(
					value || ""
				)}</div>
			</div>
			${frappe.ui.button.html({ label: button_label })}
		</div>
	`);
	$row.find("button").on("click", onClick);
	parent.append($row);
	return $row;
}

function _set_language_label($row, code) {
	_language_name(code).then((name) => $row.find(".preference-value").text(name));
}

function _language_name(code) {
	if (!code) return Promise.resolve("");
	return frappe.db
		.get_value("Language", code, "language_name")
		.then((r) => r.message?.language_name || code);
}

// The fields edited one at a time, in a small dialog of their own.
const _CHANGEABLE = {
	language: (user_data) => ({
		title: __("Change Language"),
		field: {
			fieldtype: "Link",
			fieldname: "language",
			label: __("Language"),
			options: "Language",
			default: user_data.language,
			reqd: 1,
		},
	}),
	time_zone: (user_data) => ({
		title: __("Change Time Zone"),
		field: {
			fieldtype: "Autocomplete",
			fieldname: "time_zone",
			label: __("Time Zone"),
			options: frappe.all_timezones,
			default: user_data.time_zone,
			reqd: 1,
		},
	}),
	filter_button_opens: (user_data) => ({
		title: __("Filter Button Opens"),
		field: _filter_button_field(user_data),
	}),
	email_signature: (user_data) => ({
		title: __("Email Signature"),
		field: {
			fieldtype: "Text Editor",
			fieldname: "email_signature",
			label: __("Email Signature"),
			default: user_data.email_signature || "",
		},
	}),
};

function _change_user_field({ field, title, on_save }) {
	const dialog = new frappe.ui.Dialog({
		title,
		fields: [field],
		primary_action_label: __("Save"),
		primary_action(values) {
			const new_value = values[field.fieldname];
			return _save_user(field.fieldname, new_value).then(() => {
				on_save(new_value);
				dialog.hide();
			});
		},
	});
	dialog.show();
}

// ─── Lists ────────────────────────────────────────────────────────────────────

// empty follows the list System Settings picks: the panel with the modern list, the rows with the classic one
function _filter_button_field(user_data) {
	const system = frappe.defaults.use_modern_list_view() ? "Filter Panel" : "Advanced Filters";
	return {
		fieldtype: "Select",
		fieldname: "filter_button_opens",
		label: __("Filter Button Opens"),
		description: __(
			"The Filter Panel lists every field with a picker for it. Advanced Filters shows the filter rows."
		),
		options: [
			{ label: __("System default ({0})", [__(system)]), value: "" },
			{ label: __("Filter Panel"), value: "Filter Panel" },
			{ label: __("Advanced Filters"), value: "Advanced Filters" },
		],
		default: user_data.filter_button_opens || "",
	};
}

function _lists_tab(user_data) {
	return {
		id: "lists",
		label: __("Lists"),
		icon: "list",
		title: __("Lists"),
		description: __("Configure list view behaviour."),
		fields: [_filter_button_field(user_data), ..._switch_fields("lists", user_data)],
		render(panel) {
			_bind_section_autosave(panel, "lists");
			_bind_switch_autosave(panel, ["filter_button_opens"]);
		},
	};
}

// ─── Forms ────────────────────────────────────────────────────────────────────

function _forms_tab(user_data) {
	return {
		id: "forms",
		label: __("Forms"),
		icon: "file",
		title: __("Forms"),
		description: __("Configure form view behaviour."),
		fields: _switch_fields("forms", user_data),
		render(panel) {
			_bind_section_autosave(panel, "forms");
		},
	};
}

// ─── Reports ──────────────────────────────────────────────────────────────────

function _reports_tab(user_data) {
	return {
		id: "reports",
		label: __("Reports"),
		icon: "table",
		title: __("Reports"),
		description: __("Configure report view behaviour."),
		fields: _switch_fields("reports", user_data),
		render(panel) {
			_bind_section_autosave(panel, "reports");
		},
	};
}

// ─── Session Defaults ─────────────────────────────────────────────────────────

function _session_defaults_tab() {
	const fields = frappe.boot.session_defaults || [];

	// Configure button is shown to everyone (feature discoverability). Users without
	// System Manager permission see a "Not Permitted" error on route change — expected.
	const actions = [
		{
			label: __("Configure"),
			click(panel) {
				panel.dialog?.hide();
				frappe.set_route("Form", "Session Default Settings", "Session Default Settings");
			},
		},
	];

	if (fields.length) {
		actions.push({
			label: __("Save"),
			variant: "solid",
			click(panel) {
				const values = panel.get_values();
				if (!values) return;
				fields.forEach((f) => {
					if (!values[f.fieldname]) values[f.fieldname] = "";
				});
				return frappe.call({
					method: "frappe.core.doctype.session_default_settings.session_default_settings.set_session_default_values",
					args: { default_values: values },
					callback(data) {
						if (data.message === "success") {
							frappe.ui.toast({
								message: __("Saved"),
								type: "success",
							});
							frappe.ui.toolbar.clear_cache();
						} else {
							frappe.ui.toast({
								message: __(
									"An error occurred while updating your session defaults."
								),
								type: "error",
							});
						}
					},
				});
			},
		});
	}

	return {
		id: "session-defaults",
		label: __("Session Defaults"),
		icon: "sliders-horizontal",
		title: __("Session Defaults"),
		description: __(
			"Set default values for the current session. Values set here will be autofilled in forms and reports."
		),
		fields: fields.length ? [...fields] : undefined,
		actions,
		render: fields.length
			? undefined
			: (panel) => {
					panel.body.html(
						`<div class="text-ink-gray-6">${__(
							"No session defaults configured."
						)}</div>`
					);
			  },
	};
}

// ─── Connect AI ───────────────────────────────────────────────────────────────

function _connect_ai_tab() {
	const help = frappe.ui.ai_agent_help;
	return {
		id: "connect-ai",
		label: __("Connect AI"),
		icon: "bot",
		title: __("Connect AI"),
		description: __("Let AI agents such as Claude or ChatGPT work on this site for you."),
		render(panel) {
			panel.body.append(
				_section_heading(
					__("MCP"),
					__("Connect AI clients that support MCP. For more information, see the {0}.", [
						help.docs_link_html(),
					])
				)
			);
			panel.body.append(_mcp_instructions());

			panel.body.append(_section_heading(__("frappectl")));
			panel.body.append(
				`<div class="text-base text-ink-gray-8">${help.frappectl_html()}</div>`
			);
		},
	};
}

function _mcp_instructions() {
	const $section = $(`<div class="flex flex-col gap-2 text-base text-ink-gray-8"></div>`);
	const endpoint = frappe.ui.ai_agent_help.mcp_endpoint();
	$section.append(`<p>${__("Add this URL as a remote MCP server in your AI client:")}</p>`);
	const $row = $(`
		<div class="flex items-center gap-2">
			<code class="flex-1 min-w-0 truncate">${frappe.utils.escape_html(endpoint)}</code>
			${frappe.ui.button.html({ label: __("Copy"), icon: "copy" })}
		</div>
	`).appendTo($section);
	$row.find("button").on("click", () => frappe.utils.copy_to_clipboard(endpoint));

	$section.append(
		`<p>${__(
			"The client opens the login page of this site and asks you to allow access."
		)}</p>`
	);
	return $section;
}

// ─── Keyboard Shortcuts ───────────────────────────────────────────────────────

function _keyboard_shortcuts_tab() {
	return {
		id: "keyboard-shortcuts",
		label: __("Keyboard Shortcuts"),
		icon: "keyboard",
		title: __("Keyboard Shortcuts"),
		description: __("Get around the system quickly with keyboard shortcuts."),
		render(panel) {
			frappe.ui.keys.get_shortcut_groups().forEach(({ heading, shortcuts }) => {
				const html = frappe.ui.keys.generate_shortcuts_html(shortcuts, heading);
				if (html) panel.body.append(html);
			});
			panel.body.append(
				`<div class="text-ink-gray-6 mt-2">${__(
					"Press Alt Key to trigger additional shortcuts in Menu and Sidebar"
				)}</div>`
			);
		},
	};
}
