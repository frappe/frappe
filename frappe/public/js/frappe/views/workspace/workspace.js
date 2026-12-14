// sentinel class on the injected "this workspace is hidden" notice block, so it can be
// rendered for Workspace Managers but stripped before the content is saved.
const HIDDEN_NOTICE_MARKER = "workspace-hidden-notice";

const VIEW_API = { styles: { block: "cdx-block" }, i18n: { t: (text) => text } };

// `content` arrives as a JSON string on the boot payload. Parse it defensively: one row with
// mangled content (see the seeding comment in `initialize_new_page`) would otherwise throw out of
// the constructor, take the whole desk down and leave no way to fix it.
function parse_content(workspace) {
	if (typeof workspace.content != "string") return;
	try {
		workspace.content = JSON.parse(workspace.content);
	} catch (e) {
		console.error(`Workspace "${workspace.name}" has unreadable content`, e);
		workspace.content = [];
	}
}

frappe.standard_pages["Workspaces"] = function () {
	var wrapper = frappe.container.add_page("Workspaces");

	frappe.ui.make_app_page({
		parent: wrapper,
		name: "Workspaces",
		title: __("Workspace"),
		single_column: true,
		hide_sidebar: false,
	});

	frappe.workspace = new frappe.views.Workspace(wrapper);
	$(wrapper).bind("show", function () {
		frappe.workspace.show();
	});
};

frappe.views.Workspace = class Workspace {
	static HIDDEN_NOTICE_MARKER = HIDDEN_NOTICE_MARKER;

	constructor(wrapper) {
		this.wrapper = $(wrapper);
		this.page = wrapper.page;
		this.workspaces = frappe.boot.workspaces.pages;

		this.blocks = frappe.workspace_block.blocks;
		this.is_read_only = true;
		this.pages = {};
		this.current_page = {};
		this.sidebar_items = {
			public: {},
			private: {},
		};
		this.prepare_container();
		this.sidebar = frappe.app.sidebar;
		this.cached_pages = $.extend(true, {}, frappe.boot.workspaces);
		this.has_access = frappe.boot.workspaces.has_access;
		this.has_create_access = frappe.boot.workspaces.has_create_access;
		this.setup();
		this.show();
		this.register_awesomebar_shortcut();
	}
	setup() {
		const me = this;
		this.workspaces.map((workspace) => {
			workspace.is_editable = !workspace.public || me.has_access;
			parse_content(workspace);
		});
	}

	setup_sidebar() {
		if (this._page) {
			this.sidebar.setup(this._page.name);
		}
	}

	prepare_container() {
		this.body = this.wrapper.find(".layout-main-section");
		this.$page = $(`<div class="editor-js-container"></div>`).appendTo(this.body);
	}

	show() {
		if (!this.workspaces) {
			// pages not yet loaded, call again after a bit
			setTimeout(() => this.show(), 100);
			return;
		}

		// `/desk/private` names the shell and nothing in it, so it opens where the shell opens: on
		// the first item that leads anywhere, by the rule every other shell follows. That is a page
		// of this user's most of the time, and whatever they put above it when it is not.
		//
		// The empty state is for when the desk itself goes nowhere: a shell holding nothing, and one
		// whose first item leaves the desk, which opens in a tab of its own and leaves this pane to
		// be drawn.
		if (this.is_private_shell_route()) {
			if (!this.sidebar.open_landing(frappe.ui.PRIVATE_SHELL, { replace: true })) {
				return this.show_empty_private_shell();
			}
			return;
		}

		let page = this.get_page_to_show();
		if (this._page?.name === page.name) return; // already shown

		if (!frappe.router.current_route[0]) {
			frappe.route_flags.replace_route = true;
			frappe.set_route(this.route_to(page));
			return;
		}

		this.page.set_title(__(page.name));
		this.show_page(page);
	}

	get_data(page) {
		return frappe
			.call({
				method: "frappe.desk.desktop.get_desktop_page",
				args: {
					// send sorted min requirements to increase chance of cache hit
					page: { name: page.name, title: page.title, public: page.public },
				},
				type: "GET",
			})
			.then((data) => {
				this.page_data = data.message;

				// caching page data
				this.pages[page.name] && delete this.pages[page.name];
				this.pages[page.name] = data.message;

				if (!this.page_data || Object.keys(this.page_data).length === 0) return;
				if (this.page_data.charts && this.page_data.charts.items.length === 0) return;

				return frappe.dashboard_utils.get_dashboard_settings().then((settings) => {
					if (settings) {
						let chart_config = settings.chart_config
							? JSON.parse(settings.chart_config)
							: {};
						this.page_data.charts.items.map((chart) => {
							chart.chart_settings = chart_config[chart.chart_name] || {};
						});
						this.pages[page.name] = this.page_data;
					}
				});
			});
	}

	get_page_to_show() {
		let default_page;

		if (
			localStorage.current_page &&
			this.workspaces.filter((page) => page.name == localStorage.current_page).length != 0
		) {
			default_page = {
				name: localStorage.current_page,
				public: localStorage.is_current_page_public != "false",
			};
		} else if (Object.keys(this.workspaces).length !== 0) {
			default_page = {
				name: this.workspaces[0].name,
				public: this.workspaces[0].public,
			};
		} else {
			default_page = { name: "Build", public: true };
		}

		const route = frappe.get_route();
		const page = (route[1] == "private" ? route[2] : route[1]) || default_page.name;
		const is_public = route[1] ? route[1] != "private" : default_page.public;

		return { name: page, public: is_public };
	}

	// Where a page is, as a route. A public page is named by its name and a private one by its
	// title, since the name of a private page carries its owner's email (see
	// `router.private_workspace`).
	route_to(page) {
		const stored = this.workspaces.find((p) => p.name == page.name);
		if (page.public) return frappe.router.slug(page.name);

		return "private/" + frappe.router.slug(stored ? stored.title : page.name);
	}

	// Whether the route is the Private shell with no page named: `/desk/private`.
	is_private_shell_route() {
		const route = frappe.get_route();
		return route[0] === "Workspaces" && route[1] === "private" && !route[2];
	}

	// The Private shell with nothing in it yet. Every other shell disappears when it is empty; this
	// one is reached from the user menu, so it is here and says what it is for.
	show_empty_private_shell() {
		this._page = null;
		this.remove_page_skeleton();
		this.body.find("#editorjs").remove();
		this.page.set_title(__("Private"));
		frappe.breadcrumbs.add({ type: "Custom", label: __("Private"), route: "#" });

		if (this.body.find(".private-shell-empty").length) return;

		frappe.ui
			.empty_state({
				icon: "layout-grid",
				title: __("No private workspaces yet"),
				description: __("A private workspace is yours alone. Only you can see it."),
				css_class: "private-shell-empty min-h-96",
				actions: [
					{
						label: __("New Workspace"),
						variant: "solid",
						icon: "plus",
						onclick: () =>
							this.load_edit_tools().then(() => this.initialize_new_page()),
					},
				],
			})
			.appendTo(this.body.find(".editor-js-container"));
	}

	async show_page(page) {
		// The Private shell's empty state, if it was drawn. Making the first private page leaves it
		// on screen otherwise, above the page it just opened.
		this.body.find(".private-shell-empty").remove();

		if (!this.body.find("#editorjs")[0]) {
			$(`
				<div id="editorjs" class="desk-page page-main-content"></div>
			`).appendTo(this.body.find(".editor-js-container"));
		}

		if (this.workspaces.length) {
			this.create_page_skeleton();

			let current_page = this.workspaces.find((p) => p.name == page.name);
			this._page = current_page;
			const me = this;
			// private workspaces are stored as `${title}-${for_user}`; show just the title
			let header_dropdown = `${__(this._page.title)}`;
			this.page.set_breadcrumbs([{ label: header_dropdown }]);
			if (!this.add_workspace_controls) {
				this.workspace_actions_button = this.page.add_action_icon("ellipsis", "", "");

				$(this.workspace_actions_button).data("es-tooltip").destroy();
				$(this.workspace_actions_button).removeClass("btn-default");
				new frappe.ui.Dropdown({
					trigger: $(this.workspace_actions_button),
					// The button sits at the end of the page header, so the menu hangs back
					// under it rather than running off the edge.
					align: "end",
					options: [
						{
							label: __("Edit"),
							icon: "pencil",
							onclick: async () => {
								if (!this.editor) await this.load_editor();
								this.is_read_only = false;
								await this.editor.readOnly.toggle();
								this.editor.isReady.then(() => {
									this.setup_customization_buttons(this._page);
									this.make_blocks_sortable();
								});
							},
							condition: () => {
								return current_page.is_editable;
							},
						},
						{
							label: __("New"),
							icon: "plus",
							onclick: () =>
								this.load_edit_tools().then(() => this.initialize_new_page()),
							condition: () => {
								return this.has_create_access;
							},
						},
						{
							label: __("Manage"),
							icon: "settings",
							onclick: () =>
								this.load_edit_tools().then(() =>
									this.open_workspace_manager(current_page)
								),
							condition: () => {
								// available whenever the user can manage at least one workspace
								// (a Workspace Manager, or anyone with their own private pages)
								return this.workspaces.some((p) => p.is_editable);
							},
						},
						{
							label: __("Reset to Standard"),
							icon: "rotate-ccw",
							onclick: () =>
								this.load_edit_tools().then(() =>
									this.reset_workspace_customization(current_page)
								),
							condition: () => {
								return current_page.is_customized && this.has_access;
							},
						},
					],
				});
				this.add_workspace_controls = true;
			}

			this.wrapper.find(".workspace-header").hide();
			this.wrapper
				.find(".editor-js-container")
				.get(0)
				.style.setProperty("margin-top", "var(--margin-sm)");

			// set app
			let app;
			if (!this._page.public) {
				app = "private";
			} else {
				// Derived from the module; there is no `Workspace.app` any more.
				app =
					(this._page.module &&
						frappe.boot.module_app[frappe.router.slug(this._page.module)]) ||
					"frappe";
			}

			parse_content(current_page);

			this.content = current_page.content && [...current_page.content];
			this.content && this.add_custom_cards_in_content();
			this.content && this.add_hidden_notice_in_content(current_page);
			this.add_mount_notice(current_page);

			$(".item-anchor").addClass("disable-click");

			if (this.pages && this.pages[current_page.name]) {
				this.page_data = this.pages[current_page.name];
			} else {
				await frappe.after_ajax(() => this.get_data(current_page));
			}

			this.setup_actions(page);

			this.prepare_editorjs();
			$(".item-anchor").removeClass("disable-click");

			this.remove_page_skeleton();
			this.wrapper.find(".workspace-title").html(__(this._page.title));
			this.wrapper
				.find(".workspace-icon")
				.html(frappe.utils.icon(this._page.icon || "folder", "md"));

			localStorage.current_page = current_page.name;
			localStorage.is_current_page_public = current_page.public ? "true" : "false";
		}
	}

	add_custom_cards_in_content() {
		let index = -1;
		this.content.find((item, i) => {
			if (item.type == "card") index = i;
		});
		if (index !== -1) {
			this.content.splice(index + 1, 0, {
				type: "card",
				data: { card_name: "Custom Documents", col: 4 },
			});
			this.content.splice(index + 2, 0, {
				type: "card",
				data: { card_name: "Custom Reports", col: 4 },
			});
		}
	}

	prepare_editorjs() {
		if (this.editor) {
			this.editor.isReady.then(() => {
				this.editor.configuration.tools.chart.config.page_data = this.page_data;
				this.editor.configuration.tools.shortcut.config.page_data = this.page_data;
				this.editor.configuration.tools.card.config.page_data = this.page_data;
				this.editor.configuration.tools.onboarding.config.page_data = this.page_data;
				this.editor.configuration.tools.quick_list.config.page_data = this.page_data;
				this.editor.configuration.tools.number_card.config.page_data = this.page_data;
				this.editor.configuration.tools.custom_block.config.page_data = this.page_data;
				this.editor.render({ blocks: this.content || [] });
			});
		} else {
			this.render_view();
		}
	}

	render_view() {
		const blocks = this.content?.length ? this.content : this.get_default_blocks();
		const tools = this.get_tools();
		const $editor = $(
			`<div class="codex-editor"><div class="codex-editor__redactor"></div></div>`
		);
		this.body.find("#editorjs").empty().append($editor);
		const $redactor = $editor.children();
		for (const { type, data } of blocks) {
			const tool = tools[type];
			if (!tool) continue;
			const Tool = tool.class || tool;
			const block = new Tool({
				data: data || {},
				config: tool.config || {},
				api: VIEW_API,
				readOnly: true,
			});
			$(`<div class="ce-block"><div class="ce-block__content"></div></div>`)
				.appendTo($redactor)
				.children()
				.append(block.render());
			block.rendered?.();
		}
	}

	load_edit_tools() {
		return frappe.require("workspace_editor.bundle.js");
	}

	async load_editor() {
		await this.load_edit_tools();
		this.body.find("#editorjs").empty();
		this.initialize_editorjs(this.content);
		await this.editor.isReady;
	}

	setup_actions(page) {
		let current_page = this.workspaces.filter((p) => p.name == page.name)[0];

		if (!this.is_read_only) {
			this.setup_customization_buttons(current_page);
			return;
		}

		this.clear_page_actions();
		if (current_page.is_editable) {
			this.body.find(".btn-edit-workspace").removeClass("hide");
		} else {
			this.body.find(".btn-edit-workspace").addClass("hide");
		}
		// need to add option for icons in inner buttons as well
		if (this.has_create_access) {
			this.body.find(".btn-new-workspace").removeClass("hide");
		} else {
			this.body.find(".btn-new-workspace").addClass("hide");
		}
	}

	add_hidden_notice_in_content(page) {
		// A hidden workspace is dropped from everyone else's sidebar; a Workspace Manager
		// still sees it. Prepend a display-only text block explaining why. The sentinel
		// span lets save_page() strip it so it is never persisted into the workspace.
		if (!page.is_hidden || !this.has_access) return;
		if (
			this.content.some(
				(b) => b.type == "paragraph" && b.data?.text?.includes(HIDDEN_NOTICE_MARKER)
			)
		) {
			return;
		}
		this.content.unshift({
			type: "paragraph",
			data: {
				text: `<span class="${HIDDEN_NOTICE_MARKER}">${__(
					"This workspace is hidden from other users. You can see it because you're a Workspace Manager."
				)}</span>`,
				col: "12",
			},
		});
	}

	// A workspace with no `app` is in no app's sidebar, so it's only reachable through global
	// search or Manage Workspaces. Prompt whoever lands on it: a dialog offering to place it for
	// anyone who can, and an explanation for anyone who cannot. Both are dismissible: being
	// unmounted is worth raising but not worth trapping someone over.
	async add_mount_notice(page) {
		// standard workspaces are mounted by the app that ships them, via their module
		if (!page || page.module || page.standard || page.type !== "Workspace") return;
		// show_page runs on every navigation, so do not stack dialogs on the same workspace.
		if (this.mount_dialog && this.mount_dialog.page_name === page.name) return;
		// ...and once it's been waved off, leave it alone for the rest of the session rather
		// than re-asking every time the workspace is opened
		if (this.dismissed_mount_prompts?.has(page.name)) return;

		// mirrors `can_edit_workspace` on the server: a Workspace Manager may mount anything,
		// anyone may mount their own private workspace
		const can_mount =
			this.has_access || (!page.public && page.for_user === frappe.session.user);

		if (!can_mount) {
			// there's nothing for them to act on, so say it once and don't raise it again
			this.dismissed_mount_prompts = this.dismissed_mount_prompts || new Set();
			this.dismissed_mount_prompts.add(page.name);
			frappe.msgprint({
				title: __("Not in any app"),
				indicator: "orange",
				message: __(
					"This workspace isn't in any app's sidebar, so it can only be found through search. Ask a Workspace Manager to add it to an app."
				),
			});
			return;
		}

		await this.load_edit_tools();
		await this.prompt_assign_module(page);
	}

	clear_page_actions() {
		this.page.clear_primary_action();
		this.page.clear_secondary_action();
		this.page.clear_inner_toolbar();

		// switch headers
		if (!this.body.hasClass("edit-mode")) {
			this.wrapper.find(".workspace-header").removeClass("hidden");
		}
	}

	setup_pages(all_pages) {
		all_pages.forEach((page) => {
			page.is_editable = !page.public || this.has_access;
			parse_content(page);
		});

		if (all_pages) {
			// The router resolves `/desk/private/<title>` against this list.
			frappe.boot.allowed_workspaces = all_pages;
			frappe.workspaces = {};
			frappe.workspace_list = [];
			frappe.workspace_map = {};
			for (let page of all_pages) {
				// `app` is derived, not stored, but callers still read it off the page object.
				if (page.module) {
					page.app = frappe.boot.module_app[frappe.slug(page.module)];
				}
				// store the full page (matching desk.js setup_workspaces) so consumers like the
				// sidebar header have title/icon/for_user, not just name/public
				frappe.workspaces[frappe.router.slug(page.name)] = page;
				frappe.workspace_map[page.name] = page;
				frappe.workspace_list.push(page);
			}
		}
	}
	get_tools() {
		return {
			header: {
				class: this.blocks["header"],
				inlineToolbar: ["HeaderSize", "bold", "italic", "link"],
				config: {
					default_size: 4,
				},
			},
			paragraph: {
				class: this.blocks["paragraph"],
				inlineToolbar: ["HeaderSize", "bold", "italic", "link"],
				config: {
					placeholder: __("Choose a block or continue typing"),
				},
			},
			chart: {
				class: this.blocks["chart"],
				config: {
					page_data: this.page_data || [],
				},
			},
			card: {
				class: this.blocks["card"],
				config: {
					page_data: this.page_data || [],
				},
			},
			shortcut: {
				class: this.blocks["shortcut"],
				config: {
					page_data: this.page_data || [],
				},
			},
			onboarding: {
				class: this.blocks["onboarding"],
				config: {
					page_data: this.page_data || [],
				},
			},
			quick_list: {
				class: this.blocks["quick_list"],
				config: {
					page_data: this.page_data || [],
				},
			},
			number_card: {
				class: this.blocks["number_card"],
				config: {
					page_data: this.page_data || [],
				},
			},
			custom_block: {
				class: this.blocks["custom_block"],
				config: {
					page_data: this.page_data || [],
				},
			},
			spacer: this.blocks["spacer"],
			HeaderSize: frappe.workspace_block.tunes["header_size"],
		};
	}

	get_default_blocks() {
		let message = __("Welcome to the {0} workspace", [this.page.title]);
		let default_block = [
			{
				type: "header",
				data: { text: message },
			},
		];
		if (this.has_access) {
			default_block.push({
				type: "paragraph",
				data: {
					text: __("Click on {0} to edit", [frappe.utils.icon("ellipsis")]),
				},
			});
		}
		return default_block;
	}

	reload() {
		delete this.pages[this._page.name];
		this._page = null;
		this.setup_pages(frappe.boot.workspaces.pages);
		this.show();
		if (this.undo) this.undo.readOnly = true;
	}

	create_page_skeleton() {
		if (this.body.find(".workspace-skeleton").length) return;

		this.body.prepend(frappe.render_template("workspace_loading_skeleton"));
		this.body.find(".codex-editor").addClass("hidden");
	}

	remove_page_skeleton() {
		this.body.find(".codex-editor").removeClass("hidden");
		this.body.find(".workspace-skeleton").remove();
	}

	register_awesomebar_shortcut() {
		"abcdefghijklmnopqrstuvwxyz".split("").forEach((letter) => {
			const default_shortcut = {
				action: (e) => {
					$("#navbar-modal-search").click();
					return false; // don't prevent default = type the letter in awesomebar
				},
				page: this.page,
			};
			frappe.ui.keys.add_shortcut({ shortcut: letter, ...default_shortcut });
			frappe.ui.keys.add_shortcut({ shortcut: `shift+${letter}`, ...default_shortcut });
		});
	}
};
