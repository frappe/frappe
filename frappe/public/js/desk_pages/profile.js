import { Vue, mount_page, on_phone_visit } from "./phone_page.js";
const { computed, h, onUnmounted, reactive, ref, watch } = Vue;

function icon(name, size = 20) {
	return h(
		"svg",
		{
			width: size,
			height: size,
			"aria-hidden": "true",
			fill: "none",
			stroke: "currentColor",
			"stroke-width": 2,
			"stroke-linecap": "round",
			"stroke-linejoin": "round",
		},
		[h("use", { href: "#icon-" + name })]
	);
}

function button(label, onClick, attrs = {}) {
	return h("button", { type: "button", onClick, ...attrs }, label);
}

function row(symbol, label, onClick, value) {
	return button(
		h("span", { class: "profile-row-inner" }, [
			h("span", { "data-slot": "profile-row-prefix" }, icon(symbol)),
			h("span", { class: "profile-row-body" }, [
				h("span", { "data-slot": "profile-row-label" }, label),
				value && h("span", { "data-slot": "profile-row-value" }, String(value)),
				icon("chevron-right", 16),
			]),
		]),
		onClick,
		{ "data-slot": "profile-row" }
	);
}

function group(rows, label) {
	return h("section", { "data-slot": "profile-group" }, [
		label && h("div", { "data-slot": "profile-group-label" }, label),
		h("nav", rows),
	]);
}

const component = {
	props: {
		route: { type: Array, default: () => [] },
		query: { type: Object, default: () => ({}) },
	},
	emits: ["title", "actions"],
	setup(props, { emit }) {
		const frappe = window.frappe;
		const __ = window.__;
		const me = frappe.session.user;

		// Each settings section is a screen below the profile: /desk/profile/preferences. The
		// fields, the values and the saving all come from the settings dialog's own module
		// (frappe.ui.user_settings), so a section reads and saves the same on either.
		const SCREENS = {
			personal: __("Personal Info"),
			email: __("Email"),
			preferences: __("Preferences"),
			lists: __("Lists"),
			forms: __("Forms"),
			reports: __("Reports"),
			"session-defaults": __("Session Defaults"),
		};
		const screen = computed(() =>
			Object.hasOwn(SCREENS, props.route[0]) ? props.route[0] : null
		);
		const go = (...route) => frappe.set_route("profile", ...route);

		const settings = ref(null);
		const user_data = reactive({});
		const language = ref("");

		// the user_info desk keeps, which a save of the name or the photo updates
		const user = ref(frappe.user_info(me));
		const refresh_user = () => (user.value = { ...frappe.user_info(me) });

		// Bumped when the page is hidden, so a load still running from an earlier visit writes nothing
		let load_id = 0;

		// Everything is written at the end, `settings` last: the controls show once it is set, and an
		// edit made before the saved values arrived would be overwritten by them.
		async function load() {
			const id = load_id;
			// Direct visits preload settings. In-app navigation loads them on demand.
			if (!frappe.ui.user_settings) await import("../frappe/ui/user_settings_dialog.js");
			const user_settings = frappe.ui.user_settings;
			const initial = frappe.app.profile_settings;
			delete frappe.app.profile_settings;
			const values = (await initial) || (await user_settings.load());
			// only the display name; the code stands in if the lookup fails
			const language_name = await Promise.resolve(
				user_settings.language_name(values.language)
			).catch(() => values.language);
			if (id !== load_id) return;

			Object.assign(user_data, values);
			// desk's user_info is from boot, so a name or photo changed on the User form is not in it
			user.value = { ...user.value, fullname: values.full_name, image: values.user_image };
			language.value = language_name;
			Object.assign(name_form, pick_name(values));
			settings.value = user_settings;
		}

		const switches = (section) => settings.value?.switches(section) || [];

		function toggle(fieldname, on) {
			const before = user_data[fieldname];
			user_data[fieldname] = on ? 1 : 0;
			settings.value.save(fieldname, user_data[fieldname]).catch(() => {
				user_data[fieldname] = before;
			});
		}

		const pick_name = (data) => ({
			first_name: data.first_name || "",
			middle_name: data.middle_name || "",
			last_name: data.last_name || "",
			username: data.username || "",
		});
		const name_form = reactive(pick_name({}));
		const saving = ref(false);
		const name_changed = computed(() =>
			Object.keys(name_form).some((key) => name_form[key] !== (user_data[key] || ""))
		);

		function save_name() {
			saving.value = true;
			// a native promise: frappe.call's jQuery one has no finally
			Promise.resolve(settings.value.save_profile(user_data, name_form))
				.then(refresh_user)
				.finally(() => (saving.value = false));
		}

		function change(fieldname, after) {
			settings.value.change(fieldname, user_data, (value) => {
				user_data[fieldname] = value;
				after?.(value);
			});
		}

		function change_language() {
			change("language", (code) =>
				settings.value.language_name(code).then((name) => (language.value = name))
			);
		}

		// Gameplan's Theme row: a tap moves to the next theme, in this order.
		const THEMES = {
			light: { label: __("Light"), value: "Light", icon: "sun" },
			dark: { label: __("Dark"), value: "Dark", icon: "moon" },
			automatic: { label: __("Automatic"), value: "Automatic", icon: "monitor-smartphone" },
		};
		const THEME_CYCLE = Object.keys(THEMES);
		const theme_mode = ref(
			document.documentElement.getAttribute("data-theme-mode") || "light"
		);

		// Each tap shows its theme at once; only where the taps stop is saved. A save per tap could
		// reach the server out of order and keep a theme that is no longer on screen.
		let theme_save;
		function cycle_theme() {
			const next =
				THEME_CYCLE[(THEME_CYCLE.indexOf(theme_mode.value) + 1) % THEME_CYCLE.length];
			theme_mode.value = next;
			document.documentElement.setAttribute("data-theme-mode", next);
			clearTimeout(theme_save);
			theme_save = setTimeout(
				() =>
					frappe.xcall("frappe.core.doctype.user.user.switch_theme", {
						theme: THEMES[next].value,
					}),
				600
			);
		}

		const session_defaults = frappe.boot.session_defaults || [];
		const can_configure_defaults = frappe.model.can_read("Session Default Settings");

		// The settings tabs, listed directly as Gameplan lists its own.
		const SETTINGS_ROWS = [
			{ screen: "personal", icon: "user" },
			{ screen: "email", icon: "mail" },
			{ screen: "preferences", icon: "sliders-horizontal" },
			{ screen: "lists", icon: "list" },
			{ screen: "forms", icon: "file-text" },
			{ screen: "reports", icon: "table" },
			{ screen: "session-defaults", icon: "settings-2" },
		];

		// The sidebar user menu options this page does not list in its first group. Settings is
		// the rows above, the dock is not on a phone to manage, and Reload and Logout close the
		// Settings group.
		const MENU_NOT_LISTED = ["settings", "workspace-selector", "reload", "logout"];
		const menu = (frappe.app.sidebar?.user_menu_options() || []).flatMap(
			(group) => group.options
		);
		const reload = menu.find((option) => option.name === "reload");
		const logout = menu.find((option) => option.name === "logout");
		const MORE = menu.filter(
			(option) =>
				!MENU_NOT_LISTED.includes(option.name) && (!option.condition || option.condition())
		);
		const MENU_ICONS = { "my-space": "lock" };

		function open(option) {
			if (option.href) frappe.set_route(option.href);
			else option.onclick?.();
		}

		// a screen change below the page is a new route too, and must not load the values again
		let loading;

		// Desk keeps this page mounted while another one shows, and the User form there can change
		// these values, so a return loads them again. The controls wait for that load as they do
		// for the first.
		const wrapper = window.$(frappe.pages["profile"]);
		const forget_values = () => {
			load_id++;
			loading = null;
			settings.value = null;
		};
		wrapper.on("hide", forget_values);
		onUnmounted(() => {
			forget_values();
			wrapper.off("hide", forget_values);
		});

		on_phone_visit(props, () => {
			// No header on a phone, as Gameplan's page has none: the screens bring their own bar.
			// The same call the desktop page makes for its own header; it hides this page's only.
			frappe.pages["profile"]?.page?.page_head.hide();

			emit("actions", []);
			loading ||= load().catch(() => (loading = null));
		});

		watch(screen, (name) => emit("title", SCREENS[name] || __("Profile")), {
			immediate: true,
		});

		function photo() {
			const { image, fullname } = user.value;
			const name = fullname || me;
			const initials = name
				.split(/\s+/)
				.filter(Boolean)
				.slice(0, 2)
				.map((word) => word[0])
				.join("")
				.toUpperCase();
			return h("div", { class: "profile-photo" }, [
				image ? h("img", { src: image, alt: name }) : initials,
			]);
		}

		function home() {
			const theme = THEMES[theme_mode.value] || THEMES.light;
			return [
				h("header", { "data-slot": "profile-header" }, [
					photo(),
					h("div", { class: "profile-name" }, user.value.fullname),
					button(__("View profile"), () => frappe.set_route("Form", "User", me)),
				]),
				MORE.length > 0 &&
					group(
						MORE.map((option) =>
							row(MENU_ICONS[option.name] || "circle-dot", option.label, () =>
								open(option)
							)
						)
					),
				group(
					[
						...SETTINGS_ROWS.map(({ screen, icon }) =>
							row(icon, SCREENS[screen], () => go(screen))
						),
						row(theme.icon, __("Theme"), cycle_theme, theme.label),
						reload && row("rotate-ccw", __("Reload"), () => open(reload)),
						logout && row("log-out", __("Log out"), () => open(logout)),
					],
					__("Settings")
				),
			];
		}

		function defaults() {
			const edit = () => frappe.ui.toolbar.setup_session_defaults();
			return [
				session_defaults.length
					? group(
							session_defaults.map((field) =>
								row("bookmark", field.label, edit, field.default || __("Not set"))
							),
							__("Current values")
					  )
					: h("p", __("No session defaults configured.")),
				group([
					session_defaults.length > 0 && row("pencil", __("Edit"), edit),
					can_configure_defaults &&
						row("settings", __("Configure"), () =>
							frappe.set_route("Form", "Session Default Settings")
						),
				]),
			];
		}

		function input(key, label) {
			return h("label", [
				label,
				key === "first_name" &&
					h("span", { class: "required-mark", "aria-hidden": "true" }),
				h("input", {
					type: "text",
					required: key === "first_name",
					value: name_form[key],
					onInput: (event) => {
						name_form[key] = event.target.value;
					},
				}),
			]);
		}

		function personal() {
			return [
				h("div", { class: "profile-picture" }, [
					photo(),
					button(__("Change photo"), () => settings.value.upload_image(refresh_user)),
				]),
				h("section", { class: "profile-fields" }, [
					input("first_name", __("First Name")),
					input("middle_name", __("Middle Name")),
					input("last_name", __("Last Name")),
					input("username", __("Username")),
					button(saving.value ? __("Saving...") : __("Save"), save_name, {
						disabled:
							saving.value || !name_changed.value || !name_form.first_name.trim(),
						"aria-busy": saving.value,
					}),
				]),
				group([
					row("key-round", __("Change Password"), () =>
						frappe.ui.show_change_password_dialog(me)
					),
				]),
			];
		}

		function section() {
			if (screen.value === "session-defaults") return defaults();
			if (!settings.value) {
				return [
					h(
						"section",
						{ "aria-busy": "true", "aria-label": __("Loading...") },
						Array.from({ length: 5 }, () => h("div", { class: "profile-skeleton" }))
					),
				];
			}
			if (screen.value === "personal") return personal();
			return [
				group(
					switches(screen.value).map(({ fieldname, label, description }) =>
						button(
							[
								h("span", [label, h("small", description)]),
								h("span", { class: "profile-track", "aria-hidden": "true" }),
							],
							() => toggle(fieldname, !user_data[fieldname]),
							{
								key: fieldname,
								role: "switch",
								"aria-checked": !!user_data[fieldname],
							}
						)
					)
				),
				screen.value === "email" &&
					group(
						[
							row(
								"signature",
								__("Email Signature"),
								() => change("email_signature"),
								user_data.email_signature ? __("Set") : __("Not set")
							),
						],
						__("Signature")
					),
				screen.value === "preferences" &&
					group(
						[
							row("languages", __("Language"), change_language, language.value),
							row(
								"globe",
								__("Time Zone"),
								() => change("time_zone"),
								user_data.time_zone
							),
						],
						__("Locale")
					),
			];
		}

		return () =>
			h(
				"div",
				// Each section starts at the top even when the user scrolled the menu.
				{ "data-slot": "profile", key: screen.value || "home" },
				screen.value
					? [
							h("div", { class: "profile-heading" }, [
								button([icon("chevron-left")], () => go(), {
									"aria-label": __("Back to Profile"),
								}),
								h("h1", SCREENS[screen.value]),
							]),
							...section(),
					  ]
					: home()
			);
	},
};

export function mount(container, props) {
	return mount_page(component, container, props);
}
