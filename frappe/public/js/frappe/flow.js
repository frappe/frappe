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
	const $wrapper = $(`<div class="mt-3">
		<button class="es-button" data-variant="subtle" data-size="sm">
			${frappe.utils.icon("flow", "sm")}
			<span class="es-button__label">${__("Ask Flow")}</span>
		</button>
	</div>`);
	$wrapper.find("button").on("click", async function () {
		$(this).prop("disabled", true);
		try {
			await frappe.flow.ask_about_error(error);
		} finally {
			$(this).prop("disabled", false);
		}
	});
	return $wrapper;
};

/** Opens a chat in which Flow explains why the server threw `error` and how to fix it. */
frappe.flow.ask_about_error = async function (error) {
	const session = await frappe.xcall("frappe.flow.api.api.create_session");
	await frappe.xcall("frappe.flow.api.api.run", {
		session: session.name,
		message: get_error_prompt(error),
	});
	frappe.hide_msgprint();
	window.flow.open({ session: session.name });
};

function get_error_prompt(error) {
	const lines = [
		__(
			"I got this error. Explain why it happened and how I can fix it. Talk about my records, fields and settings, not source code."
		),
		__("Error: {0}", [frappe.utils.html2text(error.title || "")]),
		__("Message: {0}", [frappe.utils.html2text(error.message)]),
		__("Page: {0}", [frappe.get_route_str()]),
	];
	if (error.request_path) {
		lines.push(__("Request: {0}", [error.request_path]));
	}
	if (error.flow_skill) {
		lines.push(__("Load the {0} skill first.", [error.flow_skill]));
	}
	return lines.join("\n");
}
