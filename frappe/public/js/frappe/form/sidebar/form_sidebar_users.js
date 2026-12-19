frappe.ui.form.SidebarUsers = class {
	constructor(opts) {
		$.extend(this, opts);
	}

	get_users(type) {
		let docinfo = this.frm.get_docinfo();
		return docinfo ? docinfo[type] || null : null;
	}

	refresh(data_updated, type) {
		this.parent =
			type == "viewers"
				? this.$wrapper.find(".form-viewers")
				: this.$wrapper.find(".form-typers");
		this.parent.empty();

		const users = this.get_users(type);
		users && this.show_in_sidebar(users, type, data_updated);
	}

	show_in_sidebar(users, type, show_alert) {
		let sidebar_users = [];
		let new_users = [];
		let current_users = [];

		users.current.forEach((username) => {
			if (username === frappe.session.user) {
				// current user
				return;
			}

			var user_info = frappe.user_info(username);
			sidebar_users.push({
				image: user_info.image,
				fullname: user_info.fullname,
				abbr: user_info.abbr,
				color: user_info.color,
				title:
					type == "viewers"
						? __("{0} is currently viewing this document", [user_info.fullname])
						: __("{0} is currently composing an email", [user_info.fullname]),
			});

			if (users.new.indexOf(username) !== -1) {
				new_users.push(user_info.fullname);
			}

			current_users.push(user_info.fullname);
		});

		if (sidebar_users.length) {
			this.parent.parent().removeClass("hidden");
			this.parent.append(
				frappe.render_template("users_in_sidebar", { users: sidebar_users })
			);
		} else {
			this.parent.parent().addClass("hidden");
		}

		// For typers always show the alert
		// For viewers show the alert to new user viewing this document
		const alert_users = type == "viewers" ? new_users : current_users;
		show_alert && this.show_alert(alert_users, type);
	}

	show_alert(users, type) {
		// Whole sentences, so that translations can be grammatically correct
		const viewing = type == "viewers";
		if (users.length === 1) {
			frappe.show_alert(
				viewing
					? __("{0} is currently viewing this document", [users[0]])
					: __("{0} is currently composing an email", [users[0]])
			);
		} else if (users.length) {
			const names = frappe.utils.comma_and(users);
			frappe.show_alert(
				viewing
					? __("{0} are currently viewing this document", [names])
					: __("{0} are currently composing an email", [names])
			);
		}
	}
};
