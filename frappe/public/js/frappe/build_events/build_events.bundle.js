const container = document.getElementById("build-events-overlay");
let timeout;

const style = document.createElement("style");
style.textContent = `
#build-events-overlay .build-error-overlay {
	position: fixed;
	top: 0;
	left: 0;
	width: 100%;
	height: 100%;
	z-index: 9999;
	margin: 0;
	background: rgba(0, 0, 0, 0.66);
	--monospace: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, Courier, monospace;
	--dim: var(--gray-400);
}
#build-events-overlay .window {
	font-family: var(--monospace);
	line-height: 1.5;
	width: 800px;
	color: #d8d8d8;
	margin: 30px auto;
	padding: 25px 40px;
	position: relative;
	background: #181818;
	border-radius: 6px 6px 8px 8px;
	box-shadow: 0 19px 38px rgba(0, 0, 0, 0.3), 0 15px 12px rgba(0, 0, 0, 0.22);
	overflow: hidden;
	border-top: 8px solid var(--red);
}
#build-events-overlay pre {
	font-family: var(--monospace);
	font-size: 13px;
	margin-top: 0;
	margin-bottom: 1em;
	overflow-x: auto;
	scrollbar-width: none;
}
#build-events-overlay .frame {
	color: var(--yellow);
}
#build-events-overlay .stack {
	font-size: 13px;
	color: var(--dim);
}
#build-events-overlay .file-link {
	text-decoration: underline !important;
	cursor: pointer;
}
#build-events-overlay .build-success-message {
	position: fixed;
	z-index: 9999;
	bottom: 0;
	right: 0;
	background: rgba(0, 0, 0, 0.6);
	border-radius: var(--radius);
	padding: 0.5rem 1rem;
	color: white;
	font-weight: 500;
	margin: 1rem;
}
`;
container.append(style);

frappe.realtime.on("build_event", (data) => {
	if (data.success) {
		// remove executed cache for rebuilt files
		let changed_files = data.changed_files;
		if (Array.isArray(changed_files)) {
			for (let file of changed_files) {
				if (file.includes(".bundle.")) {
					let parts = file.split(".bundle.");
					if (parts.length === 2) {
						let filename = parts[0].split("/").slice(-1)[0];

						frappe.assets._executed = frappe.assets._executed.filter(
							(asset) => !asset.includes(`${filename}.bundle`)
						);
					}
				}
			}
		}
		// update assets json
		frappe
			.call({
				method: "frappe.sessions.get_boot_assets_json",
				type: "GET",
			})
			.then((r) => {
				if (r.message) {
					frappe.boot.assets_json = r.message;

					if (frappe.hot_update) {
						frappe.hot_update.forEach((callback) => {
							callback();
						});
					}
				}
			});
		show_build_success(data);
	} else if (data.error) {
		show_build_error(data);
	}
});

function show_build_success({ live_reload }) {
	clearTimeout(timeout);
	const message = document.createElement("div");
	message.className = "flex justify-between build-success-message align-center";
	message.textContent = "Compiled successfully";
	container.replaceChildren(style, message);
	if (live_reload) {
		window.location.reload();
		return;
	}

	const refresh = document.createElement("a");
	refresh.href = "/";
	refresh.className = "ml-4 text-white underline";
	refresh.textContent = "Refresh";
	refresh.onclick = (event) => {
		event.preventDefault();
		window.location.reload();
	};
	message.append(refresh);
	timeout = setTimeout(() => message.remove(), 10000);
}

function show_build_error({ formatted, error, stack }) {
	clearTimeout(timeout);
	const overlay = document.createElement("div");
	overlay.className = "build-error-overlay";
	overlay.onclick = (event) => {
		if (event.target === overlay) overlay.remove();
	};

	const panel = document.createElement("div");
	panel.className = "window";
	overlay.append(panel);
	for (const [i, message] of formatted.entries()) {
		const frame = document.createElement("pre");
		frame.className = "frame";
		panel.append(frame);

		// Source excerpts may contain markup. Only the editor link is interactive.
		const location = error.errors?.[i]?.location;
		const label = location && `${location.file}:${location.line}:${location.column}`;
		const start = label ? message.indexOf(label) : -1;
		if (start === -1) {
			frame.textContent = message;
			continue;
		}

		const link = document.createElement("a");
		link.className = "file-link";
		link.textContent = label;
		link.onclick = () => frappe.realtime.emit("open_in_editor", location);
		frame.append(message.slice(0, start), link, message.slice(start + label.length));
	}

	const trace = document.createElement("pre");
	trace.className = "stack";
	trace.textContent = stack;
	panel.append(trace);
	container.replaceChildren(style, overlay);
}
