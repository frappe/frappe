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

	frappectl_html() {
		const base_url = frappe.utils.escape_html(frappe.urllib.get_base_url());
		return `
			<p>${__(
				"frappectl is a command-line client for Frappe sites, built for people and AI agents."
			)}</p>
			<p>${__("Install it:")}</p>
			<pre><code>uv tool install frappectl</code></pre>
			<p>${__("Sign in to this site:")}</p>
			<pre><code>frappectl auth login ${base_url}</code></pre>
			<p>${__("Then use it:")}</p>
			<pre><code>frappectl doc list ToDo
frappectl guide
frappectl assistant claude</code></pre>
			<p>${__("For more information, see {0}.", [
				'<a href="https://github.com/frappe/frappectl" target="_blank" rel="noopener noreferrer">github.com/frappe/frappectl</a>',
			])}</p>
		`;
	},
};
