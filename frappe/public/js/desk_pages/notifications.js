import { Vue, mount_page, on_phone_visit } from "./phone_page.js";
const { h, onMounted, onUnmounted, ref } = Vue;

const icons = {
	Mention: "at-sign",
	Assignment: "user-check",
	Share: "share-2",
	"Energy Point": "zap",
};

function icon(name) {
	return h("svg", { class: "icon", "aria-hidden": "true" }, [
		h("use", { href: "#icon-" + name }),
	]);
}

// Notification subjects include bold document titles. Render text and bold text only.
// Never pass server markup, attributes or links through to the live DOM.
function subject(log) {
	const template = document.createElement("template");
	template.innerHTML = log.title || log.subject || "";
	return Array.from(template.content.childNodes, (node) =>
		node.nodeName === "B" ? h("b", node.textContent) : node.textContent
	);
}

function prefix(log) {
	if (!log.from_user) {
		return h("span", { class: "notice-icon" }, [icon(icons[log.type] || "bell")]);
	}
	const { image, fullname } = window.frappe.user_info(log.from_user);
	return image
		? h("img", { class: "notice-avatar", src: image, alt: fullname })
		: h("span", { class: "notice-avatar", title: fullname }, window.frappe.get_abbr(fullname));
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

		// The sidebar's notifications view (frappe.ui.Notifications): this page links and counts
		// through it, so the page, the panel and the unread badge agree.
		const view = frappe.app.sidebar?.notifications?.tabs?.notifications;

		const LIMIT = 100;
		const GET_LOGS =
			"frappe.desk.doctype.notification_log.notification_log.get_notification_logs";
		const MARK_AS_READ = "frappe.desk.doctype.notification_log.notification_log.mark_as_read";
		const MARK_ALL_AS_READ =
			"frappe.desk.doctype.notification_log.notification_log.mark_all_as_read";

		const logs = ref([]);
		const loading = ref(true);
		const active_tab = ref("unread");

		let generation = 0;
		function load() {
			// Desk keeps the page mounted. The sidebar handles badges while
			// this page is hidden, and the next visit requests fresh logs.
			if (frappe.container.page !== frappe.pages.notifications) return;
			const current = ++generation;
			if (!view) {
				loading.value = false;
				return;
			}
			// unread and read apart, so a run of newer read logs cannot push older unread ones out
			Promise.all([0, 1].map((read) => frappe.xcall(GET_LOGS, { limit: LIMIT, read }))).then(
				(pages) => {
					if (
						current !== generation ||
						frappe.container.page !== frappe.pages.notifications
					)
						return;
					pages.forEach((page) => frappe.update_user_info(page.user_info));
					logs.value = pages.flatMap((page) => page.notification_logs);
					loading.value = false;
				}
			);
		}

		// the badge moves by what was marked, as in the panel: the page holds at most LIMIT unread logs
		function mark_as_read(log) {
			log.read = 1;
			view.update_count_badge(Math.max(view.unread_count - 1, 0));
			frappe.call(MARK_AS_READ, { docname: log.name }).catch(() => {
				log.read = 0;
				view.update_count_badge(view.unread_count + 1);
			});
		}

		function mark_all_as_read() {
			frappe.confirm(__("Mark every notification as read?"), () =>
				frappe.call(MARK_ALL_AS_READ).then(() => {
					logs.value.forEach((log) => (log.read = 1));
					view.update_count_badge(0);
				})
			);
		}

		function open(log) {
			if (!log.read) mark_as_read(log);
			const link = view.get_item_link(log);
			if (!link.startsWith("/desk")) return (window.location.href = link);

			const url = new URL(link, window.location.origin);
			frappe.route_hash = url.hash;
			frappe.set_route(url.pathname + url.search);
		}

		onMounted(() => frappe.realtime.on("notification", load));
		onUnmounted(() => {
			generation++;
			frappe.realtime.off("notification", load);
		});

		on_phone_visit(props, () => {
			emit("title", __("Notifications"));
			emit("actions", []);
			load();
		});

		function tab(name, label) {
			return h(
				"button",
				{
					type: "button",
					"aria-pressed": active_tab.value === name,
					onClick: () => (active_tab.value = name),
				},
				label
			);
		}

		function row(log) {
			return h(
				"div",
				{
					class: "notice-row",
					key: log.name,
					"data-slot": "list-row",
					"data-unread": log.read ? undefined : "",
				},
				[
					h(
						"button",
						{ class: "notice-link", type: "button", onClick: () => open(log) },
						[
							prefix(log),
							h("span", { class: "notice-content" }, [
								h("span", subject(log)),
								log.document_type &&
									h(
										"span",
										{ class: "notice-target" },
										__(log.document_type) + " " + (log.document_name || "")
									),
							]),
							h(
								"time",
								{ datetime: log.creation },
								frappe.datetime.prettyDate(log.creation, true)
							),
						]
					),
					!log.read &&
						h(
							"button",
							{
								class: "notice-action",
								type: "button",
								"aria-label": __("Mark as read"),
								onClick: () => mark_as_read(log),
							},
							[icon("check")]
						),
				]
			);
		}

		function empty(unread) {
			const headline = !view
				? __("Notifications are turned off for you")
				: unread
				? __("You're caught up")
				: __("No read notifications");
			return h("div", { "data-slot": "notifications-empty" }, [
				h("div", { class: "notice-icon" }, [icon("bell-check")]),
				h("div", { class: "notice-headline" }, headline),
				view &&
					h(
						"div",
						unread
							? __("New notifications will show up here.")
							: __("Notifications you have read collect here.")
					),
			]);
		}

		return () => {
			const unread = active_tab.value === "unread";
			const visible = logs.value.filter((log) => !log.read === unread);
			return h("div", { class: "desk-notices", "data-slot": "notifications" }, [
				h("div", { "data-slot": "notifications-header" }, [
					h("div", { class: "notice-tabs" }, [
						tab("unread", __("Unread")),
						tab("read", __("Read")),
					]),
					unread &&
						visible.length > 0 &&
						h(
							"button",
							{
								class: "notice-action",
								type: "button",
								onClick: mark_all_as_read,
							},
							__("Mark all as read")
						),
				]),
				loading.value && !logs.value.length
					? h("div", { "data-slot": "notifications-loading", "aria-busy": "true" }, [
							h("span", { class: "sr-only" }, __("Loading...")),
							...[1, 2, 3].map(() => h("div", { class: "notice-placeholder" })),
					  ])
					: visible.length
					? visible.map(row)
					: empty(unread),
			]);
		};
	},
};

export function mount(container, props) {
	return mount_page(component, container, props);
}
