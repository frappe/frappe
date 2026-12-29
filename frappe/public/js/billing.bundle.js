let frappeCloudBaseEndpoint = "https://frappecloud.com";
let isFCUser = true;

$(document).ready(function () {
	const site_info = frappe.boot.site_info;
	if (site_info) {
		const trial_end_date = new Date(site_info.trial_end_date);
		frappeCloudBaseEndpoint = site_info.base_url;
		// isFCUser = site_info.is_fc_user;

		const today = new Date();
		const diffTime = trial_end_date - today;
		const trial_end_days = Math.ceil(diffTime / (1000 * 60 * 60 * 24));
		const trial_end_string =
			trial_end_days > 1 ? `${trial_end_days} days` : `${trial_end_days} day`;

		// the card template renders the message as-is, so the link can sit inside the sentence
		const partners_link = `<a class="frappe-card-link" href="${getFrappePartnersUrl()}" target="_blank" rel="noopener noreferrer">partners</a>`;
		let upgrade_message = `Please upgrade for uninterrupted services. Take help from our ${partners_link} to get started.`;
		const consulting_cta = site_info.consulting_cta;
		if (consulting_cta) {
			// a real href keeps the link focusable and activatable with Enter
			const talk_to_us_link = `<a class="frappe-card-link trial-talk-to-us" href="#">${__(
				"Talk to us"
			)}</a>`;
			upgrade_message = __(
				"Please upgrade for uninterrupted services. {0} to get started.",
				[talk_to_us_link]
			);
		}
		const banner_message = isFCUser
			? upgrade_message
			: "Please contact your system administrator to upgrade your plan.";
		let card_args = {
			title: `Your trial ends in ${trial_end_string}`,
			message: banner_message,
			outline: true,
			close_button: true,
			popper: true,
			primary_button_alignment: "right",
			primary_action_in_header: true,
			dismiss_key: `${frappe.boot.site_info.name}_trial_card_time`,
			dismiss_it_for: "day",
		};
		let visiblity_condition =
			frappe.boot.is_fc_site &&
			!!frappe.boot.setup_complete &&
			!frappe.is_mobile() &&
			frappe.user.has_role("System Manager");
		if (visiblity_condition && isFCUser) {
			let chat_bubble_visiblity = false;
			if (chat_bubble_visiblity && site_info.trial_end_date && trial_end_date > new Date()) {
				addChatBubble();
				toggleChatBubble(true);
			}
		}
		if (isFCUser) {
			$.extend(card_args, {
				primary_action_label: "Upgrade",
				primary_action_suffix_icon: "square-arrow-out-up-right",
				styles: {
					"frappe-card-button-bg-color": "var(--surface-gray-2)",
					"frappe-card-button-color": "var(--ink-gray-7)",
					"frappe-card-button-outline": "var(--ink-gray-7)",
				},
				primary_action: () => {
					openFrappeCloudDashboard();
				},
			});
		}
		const trial_active = site_info.trial_end_date && trial_end_date > new Date();
		$(document).on("sidebar_setup", function (event, data) {
			if (visiblity_condition && trial_active) {
				data.sidebar.add_card({
					...card_args,
					...getSidebarCardOverrides(trial_end_days),
					popper: false,
				});
			}
		});
		$(document).on("desktop_screen", function (event, data) {
			if (visiblity_condition) {
				if (trial_active) {
					card_args.parent = $(".icons-container").first();
					new frappe.ui.Card(card_args);
				}
				addManageBillingDropdown(data.desktop);

				$(".login-to-fc, .upgrade-plan-button").on("click", function () {
					openFrappeCloudDashboard();
				});
			}
		});
	}
});

let cloudTrial;

function getSidebarCardOverrides(days_left) {
	return {
		title: getSidebarTrialTitle(days_left),
		message: __("Upgrade to continue."),
		hide_icon: true,
		primary_action_in_header: false,
		primary_button_width: "full",
	};
}

function getCloudTrial() {
	const cloud_settings = frappe.boot.cloud_settings;
	if (!cloud_settings?.enabled || !frappe.boot.setup_complete || frappe.is_mobile()) {
		return Promise.resolve(null);
	}
	cloudTrial ??= frappe
		.call({
			method: "frappe.integrations.frappe_providers.cloud_settings.get_billing",
			type: "GET",
			silent: true,
		})
		.then((r) => r.message?.trial)
		.catch(() => null)
		.then((trial) => (trial?.state === "Active" && !trial.held ? trial : null));
	return cloudTrial;
}

function getCloudTrialCardArgs(trial) {
	const cloud_settings = frappe.boot.cloud_settings;
	const partners_link = `<a class="frappe-card-link" href="${getFrappePartnersUrl()}" target="_blank" rel="noopener noreferrer">${__(
		"partners"
	)}</a>`;
	return {
		title: getCloudTrialTitle(trial.days_left),
		message: __(
			"Please upgrade for uninterrupted services. Take help from our {0} to get started.",
			[partners_link]
		),
		outline: true,
		close_button: true,
		primary_button_alignment: "right",
		primary_action_in_header: true,
		dismiss_key: `${cloud_settings.site_name}_trial_card_time`,
		dismiss_it_for: "day",
		primary_action_label: __("Upgrade"),
		styles: {
			"frappe-card-button-bg-color": "var(--surface-gray-2)",
			"frappe-card-button-color": "var(--ink-gray-7)",
			"frappe-card-button-outline": "var(--ink-gray-7)",
		},
		primary_action: () => frappe.ui.cloud_settings.open(cloud_settings, { tab: "billing" }),
	};
}

$(document).on("desktop_screen", function () {
	getCloudTrial().then((trial) => {
		if (!trial) return;
		new frappe.ui.Card({
			...getCloudTrialCardArgs(trial),
			parent: $(".icons-container").first(),
			popper: true,
		});
	});
});

$(document).on("sidebar_setup", function (event, data) {
	const sidebar = data.sidebar;
	getCloudTrial().then((trial) => {
		if (!trial) return;
		const card = {
			...getCloudTrialCardArgs(trial),
			...getSidebarCardOverrides(trial.days_left),
		};
		if (sidebar.cards.some((c) => c.title === card.title)) return;
		sidebar.add_card(card);
		sidebar.add_sidebar_cards();
	});
});

function getSidebarTrialTitle(days_left) {
	if (days_left <= 0) return __("Trial ends today");
	if (days_left === 1) return __("Trial ends in 1 day");
	return __("Trial ends in {0} days", [days_left]);
}

function getCloudTrialTitle(days_left) {
	if (days_left <= 0) return __("Your trial ends today");
	if (days_left === 1) return __("Your trial ends in 1 day");
	return __("Your trial ends in {0} days", [days_left]);
}

$(document).on("click", ".trial-talk-to-us", function (event) {
	event.preventDefault();
	frappe.require("talk_to_us.bundle.js", () => {
		frappe.ui.talk_to_us.show();
	});
});

function setErrorMessage(message) {
	$("#fc-login-error").text(message);
}

function addManageBillingDropdown(desktop) {
	desktop.add_menu_item({
		label: __("Manage Billing"),
		icon: "receipt-text",
		condition: function () {
			return frappe.boot.is_fc_site;
		},
		onClick: function () {
			return openFrappeCloudDashboard();
		},
	});
}
function openFrappeCloudDashboard() {
	window.open(
		`${frappeCloudBaseEndpoint}/dashboard/sites/${frappe.boot.site_info.name}`,
		"_blank"
	);
}

function getFrappePartnersUrl() {
	// the partner list filters on country names from the Country doctype,
	// which is what System Settings stores as the system default
	const country = frappe.boot.sysdefaults?.country;
	return country
		? `https://frappe.io/partners/list?country=${encodeURIComponent(country)}`
		: "https://frappe.io/partners/regions";
}

function addChatBubble() {
	const all_apps = frappe.utils.get_installed_apps();
	const desk_apps = ["erpnext", "hrms"];

	const apps_allowed = desk_apps.some((app) => all_apps.includes(app));
	if (apps_allowed) {
		let chat_banner = document.createElement("script");
		chat_banner.setAttribute("id", "chat_widget_trigger");
		chat_banner.innerHTML =
			'window.chatwootSettings = {"position":"right","launcherTitle":"Chat with us", darkMode: "auto"}; (function(d,t){var BASE_URL="https://chat.frappe.cloud";var g=d.createElement(t),s=d.getElementsByTagName(t)[0];g.src=BASE_URL+"/packs/js/sdk.js";g.async=true;s.parentNode.insertBefore(g,s);g.onload=function(){window.chatwootSDK.run({websiteToken:"LdmfJzftdJGEcFjoTqk8CrSq",baseUrl:BASE_URL})}})(document,"script");';
		document.body.append(chat_banner);
		const root = document.documentElement;
		root.style.setProperty("--s-700", "var(--gray-500)");

		// Add padding to the main section to avoid overlapping with the chat bubble
		const main_section = document.getElementsByClassName("main-section");

		if (main_section) {
			main_section[0].style.paddingBottom = "90px";
		}
	}
}

function toggleChatBubble(toggle) {
	if (toggle) {
		$(".woot-widget-holder").show();
		$("#cw-bubble-holder").show();
	} else {
		$(".woot-widget-holder").hide();
		$("#cw-bubble-holder").hide();
	}
}
