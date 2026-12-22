// System Settings and the "Connect AI" tab in My Settings show the same help, so it is kept
// here and not written twice.
frappe.provide("frappe.ui");

frappe.ui.ai_agent_help = {
	docs_url: "https://docs.frappe.io/framework/guides-integration/mcp",

	mcp_endpoint() {
		return `${frappe.urllib.get_base_url()}/api/v2/mcp`;
	},

	docs_link_html() {
		return `<a href="${this.docs_url}" target="_blank" rel="noopener noreferrer">${__(
			"MCP guide"
		)}</a>`;
	},

	setup_copy_buttons($wrapper) {
		$wrapper.on("click", "[data-copy]", (e) => {
			frappe.utils.copy_to_clipboard($(e.currentTarget).attr("data-copy"));
		});
	},

	copy_row_html(text) {
		return `<div class="like-disabled-input flex items-center gap-1 my-2">
			<code class="nohighlight flex-1 min-w-0 text-ink-gray-5">${frappe.utils.escape_html(text)}</code>
			${frappe.ui.button.html({
				icon: "copy",
				variant: "ghost",
				title: __("Copy to Clipboard"),
				attrs: { "data-copy": text },
			})}
		</div>`;
	},

	frappectl_html() {
		return `
			<p>${__(
				"frappectl is a command-line client for Frappe sites, built for people and AI agents."
			)}</p>
			<p>${__("Install it:")}</p>
			${this.copy_row_html("uv tool install frappectl")}
			<p>${__("Sign in to this site:")}</p>
			${this.copy_row_html(`frappectl auth login ${frappe.urllib.get_base_url()}`)}
			<p>${__("Then use it:")}</p>
			${this.copy_row_html("frappectl doc list ToDo")}
			${this.copy_row_html("frappectl guide")}
			${this.copy_row_html("frappectl assistant claude")}
			<p>${__("For more information, see {0}.", [
				'<a href="https://github.com/frappe/frappectl" target="_blank" rel="noopener noreferrer">github.com/frappe/frappectl</a>',
			])}</p>
		`;
	},
};
