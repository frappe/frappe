frappe.provide("frappe.multi_account");

Object.assign(frappe.multi_account, {
	channel: null,

	is_enabled() {
		return !!cint(frappe.boot?.sysdefaults?.allow_multiple_accounts);
	},

	call(method, args) {
		return frappe.xcall(`frappe.multi_account.${method}`, args);
	},

	list() {
		return this.call("list_accounts");
	},

	async switch_to(n) {
		this.leave(await this.call("switch_account", { n }));
	},

	async add() {
		this.leave(await this.call("begin_add_account"));
	},

	async sign_out(n) {
		const accounts = await this.call("sign_out", n === null ? {} : { n });
		this.notify_other_tabs();
		return accounts;
	},

	async sign_out_all() {
		await this.call("sign_out_all");
		this.leave("/login");
	},

	// Boot data, the CSRF token and the socket all belong to one user, so the page never
	// carries on after the account changes.
	leave(path) {
		this.notify_other_tabs();
		window.location.replace(path);
	},

	notify_other_tabs() {
		if (this.channel) this.channel.postMessage("changed");
	},

	has_account_changed() {
		const user = frappe.get_cookie("user_id");
		return !!(user && frappe.session?.user && user !== frappe.session.user);
	},

	watch_other_tabs() {
		if (this.channel !== null || !this.is_enabled()) return;
		this.channel = window.BroadcastChannel
			? new BroadcastChannel("frappe_multi_account")
			: false;
		if (this.channel) this.channel.onmessage = () => window.location.reload();

		const reload_if_changed = () => this.has_account_changed() && window.location.reload();
		window.addEventListener("focus", reload_if_changed);
		document.addEventListener("visibilitychange", () => {
			if (document.visibilityState === "visible") reload_if_changed();
		});
		// A tab opened as another account sends that account's CSRF token.
		$(document).ajaxError((event, xhr) => {
			if (xhr.responseJSON?.exc_type === "CSRFTokenError") reload_if_changed();
		});
	},

	show_dialog() {
		const dialog = new frappe.ui.Dialog({
			title: __("Switch account"),
			fields: [{ fieldtype: "HTML", fieldname: "accounts" }],
			primary_action_label: __("Add account"),
			primary_action: () => this.add(),
			secondary_action_label: __("Sign out of all accounts"),
			secondary_action: () => this.sign_out_all(),
		});
		this.show_list(dialog.get_field("accounts").$wrapper);
		dialog.show();
	},

	async show_list($wrapper, accounts) {
		const show = (rows) => this.show_list($wrapper, rows);
		this.render($wrapper, accounts || (await this.list()), {
			on_failed_switch: () => show(),
			on_sign_out: async (account) => {
				const remaining = await this.sign_out(account.n);
				if (account.active) this.leave("/login");
				else show(remaining);
			},
		});
	},

	render($wrapper, accounts, { on_sign_out, on_failed_switch } = {}) {
		$wrapper.empty().addClass("flex flex-col gap-3");
		for (const account of accounts) {
			const $row = $(`<div class="multi-account-row flex items-center justify-between gap-3">
				<button type="button" class="multi-account-pick flex items-center gap-3 flex-1 min-w-0 text-left border-0 bg-transparent p-0">
					<span class="flex flex-col min-w-0">
						<span class="text-base-semibold text-ink-gray-9 truncate"></span>
						<span class="text-sm text-ink-gray-5 truncate"></span>
					</span>
				</button>
			</div>`);
			const $pick = $row.find(".multi-account-pick");
			$pick.prepend(
				frappe.ui.avatar({
					image: account.user_image,
					label: account.full_name,
					size: "lg",
				})
			);
			$pick.find(".text-base-semibold").text(account.full_name);
			$pick.find(".text-sm").text(account.email);

			if (account.active) {
				$pick.prop("disabled", true);
				$row.append(frappe.ui.badge({ label: __("Active"), theme: "green" }));
			} else {
				$pick.on("click", () =>
					this.switch_to(account.n).catch(() => on_failed_switch?.())
				);
			}
			if (on_sign_out) {
				$row.append(
					frappe.ui.button({
						label: __("Sign out"),
						variant: "ghost",
						onclick: () => on_sign_out(account),
					})
				);
			}
			$wrapper.append($row);
		}
	},
});

$(() => frappe.multi_account.watch_other_tabs());
