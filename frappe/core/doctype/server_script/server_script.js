// Copyright (c) 2019, Frappe Technologies and contributors
// For license information, please see license.txt

frappe.ui.form.on("Server Script", {
	setup: function (frm) {
		frm.trigger("setup_help");
	},
	refresh: function (frm) {
		if (frm.doc.script_type != "Scheduler Event") {
			frm.dashboard.hide();
		}

		if (!frm.is_new()) {
			frm.add_custom_button(__("Compare Versions"), () => {
				new frappe.ui.DiffView("Server Script", "script", frm.doc.name);
			});
		}

		setTimeout(() => {
			frappe
				.call("frappe.core.doctype.server_script.server_script.get_autocompletion_items")
				.then((r) => r.message)
				.then((items) => {
					frm.set_df_property("script", "autocompletions", items);
				});
		}, 100);

		frm.trigger("check_safe_exec");
		frm.trigger("toggle_enable_rate_limit");
		if (frm.is_new()) {
			frm.saved_script_source = null;
			frm.saved_script_name = null;
		} else if (!frm.is_dirty() || frm.saved_script_name !== frm.doc.name) {
			frm.saved_script_source = frm.doc.script_source;
			frm.saved_script_name = frm.doc.name;
		}
		frm.trigger("toggle_file_source");

		const editor_url = frm.doc.script_source === "File" && frm.doc.__onload?.editor_url;
		if (editor_url) {
			frm.add_custom_button(__("Open in Editor"), () =>
				window.open(editor_url, "_blank", "noopener,noreferrer")
			);
		}
	},

	script_source(frm) {
		const moving_to_file =
			!frm.is_new() &&
			frm.saved_script_source !== "File" &&
			frm.doc.script_source === "File";
		if (moving_to_file) {
			frappe.confirm(
				__(
					"Switching to File moves this script's code to the server and cannot be undone. Continue?"
				),
				() => frm.trigger("toggle_file_source"),
				() => frm.set_value("script_source", frm.saved_script_source || "Database")
			);
			return;
		}
		frm.trigger("toggle_file_source");
	},

	toggle_file_source(frm) {
		const is_file = frm.doc.script_source === "File";
		frm.set_df_property("script", "read_only", is_file ? 1 : 0);
		frm.set_df_property(
			"script_source",
			"read_only",
			frm.saved_script_source === "File" ? 1 : 0
		);
		if (is_file && frm.doc.__onload?.file_path) {
			frm.set_intro(
				__("This script's code lives on the server at {0}. Edit it there.", [
					frm.doc.__onload.file_path,
				]),
				"blue"
			);
		}
	},

	script_type(frm) {
		frm.trigger("toggle_enable_rate_limit");
	},

	enable_rate_limit(frm) {
		frm.trigger("toggle_enable_rate_limit");
	},

	toggle_enable_rate_limit(frm) {
		const required = frm.doc.script_type === "API" && frm.doc.allow_guest;
		frm.set_df_property(
			"enable_rate_limit",
			"read_only",
			required && frm.doc.enable_rate_limit ? 1 : 0
		);
	},

	check_safe_exec(frm) {
		frappe
			.xcall("frappe.core.doctype.server_script.server_script.enabled", undefined, "GET")
			.then((enabled) => {
				if (enabled === false) {
					let docs_link =
						"https://frappeframework.com/docs/user/en/desk/scripting/server-script";
					let docs = `<a href=${docs_link}>${__("Official Documentation")}</a>`;

					frm.dashboard.clear_comment();
					let msg = __("Server Scripts feature is not available on this site.") + " ";
					msg += __("To enable server scripts, read the {0}.", [docs]);
					frm.dashboard.add_comment(msg, "yellow", true);
				}
			});
	},

	allow_guest(frm) {
		if (frm.doc.allow_guest && !frm.doc.enable_rate_limit) {
			frm.set_value("enable_rate_limit", 1);
		} else {
			frm.trigger("toggle_enable_rate_limit");
		}
	},

	setup_help(frm) {
		const help_field = frm.get_field("help_html");
		help_field.html(`
<h4>DocType Event</h4>
<p>Add logic for standard doctype events like Before Insert, After Submit, etc.</p>
<pre><code class="language-python">
# set property
if "test" in doc.description:
	doc.status = 'Closed'

# validate
if "validate" in doc.description:
	raise frappe.ValidationError

# auto create another document
if doc.allocated_to:
	frappe.get_doc(dict(
		doctype = 'ToDo'
		owner = doc.allocated_to,
		description = doc.subject
	)).insert()
</code></pre>

<h5>Payment processing</h5>
<p>Payment processing events have a special state. See the <a href="https://github.com/frappe/payments/blob/develop/payments/controllers/payment_controller.py">PaymentController in Frappe Payments</a> for details.</p>
<pre><code class="language-python">
# retreive payment session state
ps = doc.flags.payment_session

if ps.is_success:
	if ps.changed: # could be an idempotent run
		doc.set_as_paid()
	# custom process return values
	doc.flags.payment_session.result = {
		"message": "Thank you for your payment",
		"action": {
			"href": "https://shop.example.com",
			"label": "Return to shop"
		}
	}
if ps.is_pre_authorized:
	if ps.changed: # could be an idempotent run
		...
if ps.is_processing:
	if ps.changed: # could be an idempotent run
		...
if ps.is_declined:
	if ps.changed: # could be an idempotent run
		...
</code></pre>

<p>The <i>On Payment Failed</i> (<code>on_payment_failed</code>) event only transports the error message which the controller implementation had extracted from the transaction.</p>

<pre><code class="language-python">
msg = doc.flags.payment_failure_message
doc.my_failure_message_field = msg
</code></pre>

<hr>

<h4>API Call</h4>
<p>Respond to <code>/api/method/&lt;method-name&gt;</code> calls, just like whitelisted methods</p>
<pre><code class="language-python">
# respond to API

if frappe.form_dict.message == "ping":
	frappe.response['message'] = "pong"
else:
	frappe.response['message'] = "ok"
</code></pre>

<hr>

<h4>Permission Query</h4>
<p>Add conditions to the where clause of list queries.</p>
<p>Generate dynamic conditions and set it in the conditions variable:</p>

<pre><code class="language-python">
tenant_id = frappe.db.get_value(...) # -> 2
conditions = f'tenant_id = {tenant_id}'
</code></pre>

<p>The resulting select query is:</p>

<pre><code class="language-sql">
select name from \`tabPerson\`
where tenant_id = 2
order by creation desc
</code></pre>

<hr>

<h4>Workflow Task</h4>
<p>Execute when a particular <a href="/desk/workflow-action-master">Workflow Action Master</a> is executed.</p>
<p>Gets the document which the action is being applied on in the <code>doc</code> variable.</p>
<pre><code class="language-python">
# create a customer with the same name as the given document
customer = frappe.new_doc("Customer")
customer.customer_name = doc.first_name + " " + doc.last_name # we get this doc from the workflow action
customer.customer_type = "Company"
customer.save()
</code></pre>

<hr>

<h4>Environment Variables</h4>
<p>Store credentials like API keys in the <i>Environment Variables</i> table instead of the script. Values are stored encrypted and never shown in the form, exports or the REST API.</p>
<p>Any code that runs server-side scripts can still read them, so only give script-writing roles such as Script Manager to trusted users.</p>
<p>Read a variable as <code>frappe.env.KEY</code>. Keys must start with a letter and contain only letters, digits and underscores, and cannot be a reserved name.</p>
<pre><code class="language-python">
response = frappe.make_get_request(
	"https://api.example.com/orders",
	headers={"Authorization": f"Bearer {frappe.env.API_TOKEN}"},
)
</code></pre>`);
		frappe.utils.highlight_pre(help_field.$wrapper);
	},
});
