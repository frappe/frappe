frappe.provide("frappe.flow");

/** Whether Flow can chat on this site. The same for every user; check access to Flow separately. */
frappe.flow.is_enabled = function () {
	return Boolean(frappe.boot.flow_enabled);
};

/** Whether to offer Flow to this user: it can chat, or they can connect an AI service to set it up. */
frappe.flow.can_offer = function () {
	return (
		frappe.model.can_read("Flow Session") &&
		(frappe.flow.is_enabled() ||
			(frappe.model.can_create("Flow Provider") && frappe.model.can_create("Flow Model")))
	);
};

/** Whether this user can ask Flow about an error from the server. */
frappe.flow.can_ask_about_error = function (error) {
	return Boolean(
		error.raise_exception &&
			window.flow &&
			frappe.flow.is_enabled() &&
			frappe.model.can_create("Flow Session")
	);
};

/** A button that asks Flow why the server threw `error`, a message from frappe.throw. */
frappe.flow.make_ask_about_error_button = function (error) {
	const prompt = get_error_prompt(error);
	const $wrapper = $(`<div class="mt-3">
		<button class="es-button" data-variant="subtle" data-size="sm">
			${frappe.utils.icon("flow", "sm")}
			<span class="es-button__label">${__("Ask Flow")}</span>
		</button>
	</div>`);
	$wrapper.find("button").on("click", async function () {
		$(this).prop("disabled", true);
		try {
			const session = await start_chat(prompt);
			// the dialog may show other messages by now
			if ($.contains(document, $wrapper[0])) frappe.hide_msgprint();
			window.flow.open({ session });
		} catch {
			frappe.show_alert({
				message: __("Flow could not start a chat."),
				indicator: "red",
			});
		} finally {
			$(this).prop("disabled", false);
		}
	});
	return $wrapper;
};

// silent, so a failure leaves the error dialog as it is
async function start_chat(message) {
	const opts = { silent: true };
	const session = await frappe.xcall("frappe.flow.api.api.create_session", {}, "POST", opts);
	try {
		await frappe.xcall(
			"frappe.flow.api.api.run",
			{ session: session.name, message },
			"POST",
			opts
		);
	} catch (error) {
		// else each failed click leaves an empty chat in the user's list. One whose turn started
		// anyway, its answer lost on the way back, stays.
		frappe
			.xcall(
				"frappe.flow.api.api.delete_session",
				{ session: session.name, only_if_empty: 1 },
				"POST",
				opts
			)
			.catch(() => {});
		throw error;
	}
	return session.name;
}

function get_error_prompt(error) {
	const lines = [
		__(
			"I got this error. Explain why it happened and how I can fix it. Talk about my records, fields and settings, not source code."
		),
		"",
		...quote_error(error),
		"",
	];
	const route = frappe.get_route();
	if (route) {
		lines.push(__("Page: {0}", [route.join("/")]));
	}
	if (error.request_path) {
		lines.push(__("Request: {0}", [error.request_path]));
	}
	if (error.flow_skill) {
		lines.push(__("Load the {0} skill first.", [error.flow_skill]));
	}
	return lines.join("\n");
}

function quote_error(error) {
	const default_title = __("Message", null, "Default title of the message dialog");
	const title = error.title === default_title ? "" : error.title;
	return [title, error.message]
		.filter(Boolean)
		.map(to_text)
		.join("\n")
		.split("\n")
		.map((line) => `> ${line}`);
}

function to_text(html) {
	const text = html
		.replace(/<br[^>]*>|<\/(p|div|li|tr|h[1-6]|blockquote)>/gi, "\n")
		.replace(/<\/t[dh]>/gi, " ");
	return frappe.utils.html2text(text).trim();
}
