// A module's Sidebar, in the editor every navigation surface shares
// (`frappe.ui.ArrangementEditor`, which holds the layer switch, the list, the eye and the
// persistence). This file only describes what a Sidebar is: what its entries are, where its two
// layers live, and the fields a user may override on an entry, which the dock has none of.
//
// It arranges the sidebar on screen. A Sidebar belongs to a module, and the module's name
// addresses everything here: what is read, what is saved and what is reset. There is no picker,
// for the same reason the dock has no app switcher: you arrange the one you are looking at, and
// you reach another module's by going there.
//
// An entry is a `Sidebar Item`, named by its key. Unlike a dock entry it carries fields a user can
// override, and that set is short on purpose: a label and an icon. A reference stores overrides,
// never a copy. Storing the whole body would let one reorder freeze the site's labels and the
// app's links forever, which is why `Custom Sidebar` narrows what it keeps and why this offers
// exactly those two fields.
//
// Section membership is set here, by the drop: an entry dragged out from under a section stops
// being a member, and one dragged back under it becomes a member again. The editor sends the whole
// arrangement on screen; the server stores only what differs from the layer below, and a move
// into or out of a section is stored as where the entry went (`custom_sidebar/arrangement.py`).

// What differs between a Sidebar's two layers, in one place. The extra entry compared with the
// dock's is `reset`: hiding everything is not how a sidebar layer is emptied, because an empty
// arrangement is a meaningful state here. So Reset is an endpoint that drops the layer rather
// than a state the list can be put into.
const SIDEBAR_LAYERS = {
	user: {
		// What the editor opens on, with the stamps a save sends back so a save made over somebody
		// else's is refused rather than silently overwriting it.
		state: "frappe.desk.doctype.custom_sidebar.custom_sidebar.get_sidebar_layer",
		layer: "user",
		save: "frappe.desk.doctype.custom_sidebar.custom_sidebar.save_sidebar_customization",
		reset: "frappe.desk.doctype.custom_sidebar.custom_sidebar.reset_user_sidebar",
		label: () => __("Just for me"),
		saved: () => __("Sidebar updated"),
	},
	site: {
		state: "frappe.desk.doctype.custom_sidebar.custom_sidebar.get_sidebar_layer",
		layer: "site",
		save: "frappe.desk.doctype.custom_sidebar.custom_sidebar.save_site_sidebar",
		reset: "frappe.desk.doctype.custom_sidebar.custom_sidebar.reset_site_sidebar",
		label: () => __("For everyone"),
		condition: () => frappe.user.has_role("Workspace Manager"),
		saved: () => __("Sidebar updated for everyone"),
	},
	// The third layer is the base itself: the `Sidebar` its app ships, or the one computed from
	// the module's contents for a module no app shipped one for. Saving here writes that
	// document and exports its JSON into the app, which is why it is offered only in developer
	// mode -- the same condition `validate_app_content` puts on writing a `Sidebar` by any other
	// route, and the reason there is no role check beside it.
	//
	// It carries no `label` here. The other two are named after a circle of people and this one
	// is named after the app, which is not known until `prepare` has found the module, so
	// `layers` binds it.
	app: {
		read: "frappe.desk.doctype.sidebar.sidebar.get_app_sidebar_layer",
		save: "frappe.desk.doctype.sidebar.sidebar.save_app_sidebar",
		reset: "frappe.desk.doctype.sidebar.sidebar.reset_app_sidebar",
		condition: () => !!frappe.boot.developer_mode,
		saved: () => __("Sidebar saved to its app"),
		// This layer writes the `Sidebar` document itself, and a module may own more than one,
		// so its calls are addressed by shell as well as by module. See `layer_args`.
		takes_shell: true,
	},
};

// The third reset, which belongs to no layer: it removes every layer, so the module goes back to
// using the `Sidebar` its app ships. It is kept out of `SIDEBAR_LAYERS` because that map says
// where the layer being edited reads, saves and resets, and this is not about one layer.
const RESET_TO_STANDARD = "frappe.desk.doctype.custom_sidebar.custom_sidebar.reset_to_standard";

// What an added entry may point at: the desk's link kinds, each a `Sidebar Item Type`, in their
// own order. The layer's read says which of them this sidebar offers (`offered_item_types`), and
// a save refuses the rest.
const LINK_TYPES = ["DocType", "Page", "Report", "Workspace", "Dashboard", "URL"];

frappe.ui.SidebarManager = class SidebarManager extends frappe.ui.ArrangementEditor {
	get layers() {
		// Spread first, so the app's layer keeps its place at the end of the switch: after the
		// two circles of people, because it is wider than either -- it goes wherever the app
		// goes rather than everywhere on this site.
		const layers = {
			...SIDEBAR_LAYERS,
			app: { ...SIDEBAR_LAYERS.app, label: () => __("For {0}", [this.app_of_sidebar()]) },
		};

		// The Private shell holds the pages this user made, so the only circle of people it has
		// is one person. A layer for everyone would arrange every user's own pages at once, which
		// is not something anybody could mean, and the app's layer writes a document an app
		// ships, which this shell is not drawn from at all.
		if (this.is_private_shell()) {
			for (const name of ["site", "app"]) {
				layers[name] = { ...layers[name], condition: () => false };
			}
		}

		return layers;
	}

	is_private_shell() {
		return this.module === frappe.ui.PRIVATE_SHELL;
	}

	// The app this sidebar is exported into, which is what its layer is called after. Both a
	// shipped sidebar and a computed one carry it, so there is nearly always an answer; a module
	// no app places has none, and the layer is called after the app in the abstract.
	app_of_sidebar() {
		return (frappe.boot.module_sidebars[this.shell] || {}).app || __("the app");
	}

	// Whether a layer above the one being edited is arranging this sidebar for the person
	// looking at it. `customized` is set on the boot entry when the resolution applied any.
	is_customized() {
		return !!(frappe.boot.module_sidebars[this.shell] || {}).customized;
	}

	prepare() {
		// The sidebar on screen, which is the only one to arrange. The user menu does not offer
		// this when no module is shown.
		//
		// There are two names, because a `Custom Sidebar` is anchored to a module while the desk
		// shows a shell. `shell` is what is on screen and what the payload is keyed by; `module`
		// is what every endpoint here takes. They are the same string unless the sidebar was
		// renamed, and the entry carries the module where they differ.
		this.shell = frappe.app.sidebar.current_module;
		this.module = frappe.app.sidebar.current_module_def();
	}

	title() {
		return __("Manage {0} Sidebar", [this.title_of_module()]);
	}

	// What the sidebar on screen is called: its `Sidebar`'s title, which an app or a layer may
	// have relabelled, falling back to the shell's own name.
	title_of_module() {
		return (frappe.boot.module_sidebars[this.shell] || {}).label || this.shell;
	}

	// Offered only to users who may curate for everyone, because it discards the site's
	// arrangement and every user's own. It sits on the dialog rather than beside the pane's
	// Reset, because the two do different things: one drops the layer you are editing, this one
	// removes every layer on the module.
	extra_actions() {
		return this.can_curate_site
			? {
					secondary_action_label: __("Reset to Standard"),
					secondary_action: () => this.reset_to_standard(),
			  }
			: {};
	}

	// The dialog's secondary action is fixed when the dialog is built, and this one applies to
	// two layers of the three: on the app's layer you *are* what the app ships, so "Reset to
	// Standard" has nothing left to say and the pane offers Clear Customizations instead.
	//
	// Only when there is a button to toggle. Without the right to curate for everyone
	// `extra_actions` gave the dialog no secondary action at all, and un-hiding that button
	// would show an empty one.
	render() {
		super.render();

		if (this.can_curate_site) {
			this.dialog.get_secondary_btn().toggleClass("hide", this.layer === "app");
		}
	}

	// The app's layer is the bottom one, so a site or user arrangement sits on top of what is
	// being edited and wins. Saying so matters most to the person least likely to suspect it:
	// on this layer they think of themselves as editing the real thing, and the arrangement
	// shadowing them is quite often their own.
	pane_note() {
		if (this.layer !== "app" || !this.is_customized()) return "";

		return __(
			"This sidebar is customized on this site, and that arrangement is applied on top of what you save here."
		);
	}

	// The way out of what `pane_note` reports. It is `reset_to_standard` under another name: the
	// same action the two layers above run from the dialog's secondary button, which this layer
	// hides. Offered only to someone who may drop an arrangement made for everyone, because that
	// is what it does and what its endpoint checks.
	extra_pane_actions() {
		if (this.layer !== "app" || !this.is_customized() || !this.can_curate_site) return [];

		return [
			{
				label: __("Clear Customizations"),
				title: __(
					"Drop the site's arrangement of this sidebar and every person's own, so what you save here is what shows."
				),
				onClick: () => this.reset_to_standard(),
			},
		];
	}

	reset_to_standard() {
		if (!this.loaded) return;

		frappe.confirm(
			__(
				"Put <b>{0}</b> back to the sidebar its app ships? This removes the site's arrangement and every person's own, so nobody keeps a customization of this module.",
				[frappe.utils.escape_html(this.title_of_module())]
			),
			async () => {
				this.apply(await frappe.xcall(RESET_TO_STANDARD, { module: this.module }));
				// From the app's layer this clears what was shadowing the arrangement on
				// screen, and there is still an arrangement to work on, so the editor re-reads
				// and stays open. From either layer above, the layer being edited is one of the
				// things just dropped and there is nothing left to look at.
				if (this.layer === "app") this.load();
				else this.dialog.hide();

				frappe.show_alert({
					message: __("{0} is back to standard", [
						frappe.utils.escape_html(this.title_of_module()),
					]),
					indicator: "green",
				});
			}
		);
	}

	copy() {
		// What Reset falls back to, per layer. The app's layer has one too: the sidebar computed
		// from the module's contents, which is what a module with no `Sidebar` document shows
		// and what this layer started from.
		const below = {
			user: __("the site's"),
			site: __("what the apps ship"),
			app: __("the sidebar generated from this module's contents"),
		}[this.layer];
		const reset_confirm = {
			user: __(
				"Put this sidebar back to the site's arrangement? Everything you have arranged here is dropped."
			),
			site: __(
				"Put this sidebar back to what the apps ship? Everything the site has arranged here is dropped, for everyone."
			),
			app: __(
				"Stop shipping this sidebar with {0}? Its document and its exported file are both removed, and the module goes back to the sidebar generated from its contents.",
				[this.app_of_sidebar()]
			),
		};
		const reset_done = {
			user: __("Sidebar reset to the site's"),
			site: __("Sidebar reset for everyone"),
			app: __("Sidebar is no longer shipped with {0}", [this.app_of_sidebar()]),
		};

		return {
			list_head: __("Entries"),
			add_label: __("Add"),
			list_sub:
				this.layer === "app"
					? __(
							"Drag to reorder, and under a section to put an entry in it. The eye takes an entry off the sidebar; the pencil renames one and says how a section draws."
					  )
					: __(
							"Drag to reorder, and under a section to put an entry in it. The eye takes an entry off the sidebar; the pencil renames it."
					  ),
			reset_title: __("Drop this arrangement and go back to {0}.", [below]),
			reset_confirm: reset_confirm[this.layer],
			reset_done: reset_done[this.layer],
			list_empty: __("This module has nothing to arrange"),
			preview_head: __("Preview"),
			preview_sub: __("The sidebar as this arrangement leaves it."),
			preview_empty: __("Nothing on the sidebar"),
			load_error: __("Could not load the sidebar. Please try again."),
		};
	}

	// The layer as it arranges the sidebar, keeping hidden entries. See `layer_arrangement`. An
	// unarranged layer answers with the layer below it as that layer renders, so opening this and
	// saving unchanged writes back what was already there rather than un-hiding what a lower
	// layer hid.
	// How a call on the layer being edited is addressed. Both names are already held by
	// `prepare`: a `Custom Sidebar` is anchored to a module, so the two layers above take the
	// module alone, and there is one layer per module however many sidebars it owns. The app
	// layer writes the sidebar document, and the module does not say which of a module's
	// sidebars that is, so it is told the one on screen. Without it the server takes whichever
	// comes first by name, and the editor arranges, saves over and resets a sidebar nobody was
	// looking at.
	//
	// The two layers above are told the sidebar on screen too, since a layer is keyed by the
	// sidebar it changes: a module with two sidebars has a layer for each.
	layer_args() {
		const args = { module: this.module };
		if (this.layer_config.takes_shell) args.shell = this.shell;
		else args.sidebar = this.shell;

		return args;
	}

	async read() {
		const items = await this.read_items();

		this.entries = new Map(items.map((item) => [item.key, item]));
		// The layer's own order, with hidden entries kept in place. This read returns every
		// entry, so a hidden one is an ordinary row here and stays where it was left rather than
		// moving to the end.
		this.arrange(
			items.map((item) => item.key),
			items.filter((item) => item.hidden).map((item) => item.key)
		);
	}

	async read_items() {
		const config = this.layer_config;
		if (!config.state) {
			this.stamps = null;
			this.item_types = null;
			return frappe.xcall(config.read, this.layer_args(), "QUERY");
		}

		const args = { ...this.layer_args(), layer: config.layer };
		const state = await frappe.xcall(config.state, args, "QUERY");
		this.stamps = { modified: state.modified, site_modified: state.site_modified };
		this.item_types = state.item_types || null;
		return state.items;
	}

	// A `Custom Sidebar` row can carry an item of its own, so a sidebar layer can add as well as
	// order and hide: a link, or a section to drop links into. No other surface can do this.
	can_add() {
		return true;
	}

	// The same identity the server computes (`item_key`): a row that leads somewhere is named by
	// the columns it already has, and one that leads nowhere, such as a section, by its type and
	// label. It is computed here only so an entry has a key between being added and being saved.
	// Everything read back carries the server's own key, a hash of those same two columns.
	item_key(item) {
		if (!this.is_linked(item)) return [item.type || "", item.label || ""].join("|");

		const key = ["type", "link_type", "link_to", "url", "filters"]
			.map((field) => item[field] || "")
			.join("|");

		// A Page item's route is part of where it points, and the server appends it the same
		// way: only when it is set, so an item without one keeps the key it has always had.
		return item.route ? `${key}|${item.route}` : key;
	}

	// Whether this sidebar lets a layer add items of `item_type`. The app's own layer is the
	// sidebar itself, so its editor offers every desk kind.
	offers(item_type) {
		return !this.item_types || this.item_types.includes(item_type);
	}

	// Whether an entry leads anywhere. A section does not, which is what makes it a different
	// kind of row. See `is_linked` on the server, which tests the same two columns.
	is_linked(entry) {
		return !!(entry.link_to || entry.url);
	}

	add() {
		if (!this.loaded) return;

		const dialog = new frappe.ui.Dialog({
			title: __("Add to the Sidebar"),
			fields: [
				// A section is the other kind of row a sidebar holds: it leads nowhere and names
				// the entries under it. It is offered here rather than behind its own button,
				// because both answer one question, what to put on the sidebar, and everything
				// below this field is what a link needs and a section does not.
				{
					fieldtype: "Select",
					fieldname: "kind",
					label: __("Kind"),
					options: [
						{ value: "Link", label: __("Link") },
						{ value: "Section", label: __("Section") },
					].filter(({ value }) =>
						value === "Link"
							? LINK_TYPES.some((type) => this.offers(type))
							: this.offers(value)
					),
					default: LINK_TYPES.some((type) => this.offers(type)) ? "Link" : "Section",
					reqd: 1,
				},
				{
					fieldtype: "Select",
					fieldname: "link_type",
					label: __("Links To"),
					options: LINK_TYPES.filter((type) => this.offers(type)),
					default: LINK_TYPES.find((type) => this.offers(type)),
					depends_on: 'eval:doc.kind == "Link"',
					mandatory_depends_on: 'eval:doc.kind == "Link"',
				},
				{
					fieldtype: "Dynamic Link",
					fieldname: "link_to",
					label: __("Item", null, "Workspace Sidebar"),
					options: "link_type",
					depends_on: 'eval:doc.kind == "Link" && doc.link_type != "URL"',
					mandatory_depends_on: 'eval:doc.kind == "Link" && doc.link_type != "URL"',
					// Only shared workspaces are offered. A private page is already in the
					// list, put there by the page itself, and one belonging to somebody else is
					// a page this user cannot open (`drop_private_workspaces`).
					get_query: () =>
						dialog.get_value("link_type") === "Workspace"
							? { filters: { public: 1 } }
							: {},
					// The label is what the entry is called rather than what it points at, but
					// the two usually match, so it is prefilled and left editable.
					change: () => {
						if (!dialog.get_value("label")) {
							dialog.set_value("label", dialog.get_value("link_to"));
						}
					},
				},
				{
					fieldtype: "Data",
					fieldname: "url",
					label: __("URL"),
					depends_on: 'eval:doc.kind == "Link" && doc.link_type == "URL"',
					mandatory_depends_on: 'eval:doc.kind == "Link" && doc.link_type == "URL"',
				},
				{ fieldtype: "Data", fieldname: "label", label: __("Label"), reqd: 1 },
				// A section header draws no icon on the sidebar, so it is not offered one. The
				// rename dialog follows the same rule.
				{
					fieldtype: "Icon",
					fieldname: "icon",
					label: __("Icon"),
					depends_on: 'eval:doc.kind == "Link"',
				},
			],
			primary_action_label: __("Add"),
			primary_action: (values) => {
				if (this.place(values)) dialog.hide();
			},
		});

		dialog.show();
	}

	// Put the entry on the sidebar, or report that it is already there. Returns whether the
	// dialog can close.
	//
	// An entry the arrangement already holds is not added twice: two rows sharing an identity are
	// one item, and the merge would keep the first and drop the second. If it is currently
	// hidden, un-hiding it is almost certainly what the user meant, so it goes back on.
	place(values) {
		const entry =
			values.kind === "Section"
				? // `collapsible` is the column's own default, and a section that arrives without
				  // it is one that cannot be folded away -- which is not what the desk draws for
				  // every section an app ships. The pencil can change it either way afterwards.
				  { added: 1, type: "Section Break", label: values.label, collapsible: 1 }
				: {
						added: 1,
						type: "Link",
						link_type: values.link_type,
						link_to: values.link_type === "URL" ? null : values.link_to,
						url: values.link_type === "URL" ? values.url : null,
						label: values.label,
						icon: values.icon || null,
				  };
		entry.key = this.item_key(entry);

		if (this.entries.has(entry.key)) {
			const shown = !this.hidden.has(entry.key);
			if (!shown) {
				this.hidden.delete(entry.key);
				this.render_panes();
			}
			frappe.show_alert({
				message: shown
					? __("{0} is already on the sidebar", [
							frappe.utils.escape_html(this.entries.get(entry.key).label),
					  ])
					: __("{0} was hidden, and is back on the sidebar", [
							frappe.utils.escape_html(this.entries.get(entry.key).label),
					  ]),
				indicator: "orange",
			});
			return shown ? false : true;
		}

		this.entries.set(entry.key, entry);
		this.order.push(entry.key);
		// It is appended, and where an entry lands is what decides which section it is in. That
		// is what makes "add a section, then add what goes in it" work with no extra step: the
		// section is appended last, and the next entry added lands directly under it.
		this.on_move(entry.key);
		this.render_panes();
		return true;
	}

	// An entry this layer added is removed by deleting it, not by hiding it. Nothing below holds
	// it, so a row that adds an entry and hides it says nothing, and a person who adds an entry
	// and changes their mind wants it gone. An entry added by a lower layer is a reference from
	// here, so it hides like any other. `is_own_add` is the base's seam for exactly that, and it
	// draws the cross and wires it to `remove`.
	is_own_add(key) {
		return !!this.entries.get(key)?.added;
	}

	// The app's layer gets a cross as well as an eye, because up there the two mean different
	// things and both are wanted. Its arrangement *is* the base, so a row left out of it is gone
	// -- from the document's table and from the file the save exports -- while the eye ships the
	// row switched off, which a layer above can switch back on. On the two layers above there is
	// no such choice: a row left out means "no opinion" and the base shows through regardless, so
	// hiding is the only way to take something off.
	//
	// A row this layer added is not given a second cross; it already carries one of its own.
	can_remove(key) {
		return this.layer === "app" && !this.is_own_add(key);
	}

	// A private page cannot be taken out of the Private shell. That shell is where every page its
	// owner made appears, so a row removed here would come back on the next boot, derived from the
	// page itself: the removal would look like it worked and then undo itself. The page can still
	// be reordered and relabelled here, hidden from the sidebar of the module it is a guest in,
	// and deleted outright from the page itself.
	is_pinned(key) {
		return this.is_private_shell() && this.entries.get(key)?.link_type === "Workspace";
	}

	// After the eye, so the destructive control is not the first one under the cursor.
	list_item(key) {
		const $el = super.list_item(key);
		if (this.can_remove(key)) $el.append(this.remove_button(key));
		// A pinned row keeps the handle and loses both controls: it is arranged here and taken off
		// nowhere.
		if (this.is_pinned(key)) $el.find(".ws-item-remove, .ws-item-eye").remove();

		return $el;
	}

	// Removing a section takes the heading away and leaves the entries that were under it.
	// Membership is stored per row, so they would go on claiming a section that is no longer
	// there. The rule is `on_move`'s -- the row above decides -- re-applied from where the
	// removed row was, forward, until a row that was not a member of anything.
	remove(key) {
		const at = this.order.indexOf(key);
		const was_section = this.is_section(key);
		super.remove(key);

		if (!was_section) return;

		let orphaned = false;
		for (const following of this.order.slice(at)) {
			// Read before `on_move` writes it: the first row that was never a member ends the
			// run, and every one before it has just been re-derived against the row above.
			if (!this.entries.get(following)?.child) break;

			this.on_move(following);
			orphaned = true;
		}

		if (orphaned) this.render_panes();
	}

	// A section header is an entry like any other, arranged, hidden and relabelled the same way,
	// but it leads nowhere. An editor that let you drag one around without marking it as a
	// section would look like it had lost your links.
	is_section(key) {
		return this.entries.get(key).type === "Section Break";
	}

	item_extras(key) {
		return this.is_section(key) ? `<span class="ws-item-chip">${__("Section")}</span>` : "";
	}

<<<<<<< HEAD
	// Members of a section sit under it on the sidebar, so they sit under it here.
	item_classes(key) {
		return this.entries.get(key).child ? "ws-item-child" : "";
=======
	// Whether a section can be folded, which is whether the sidebar draws it a chevron. Links carry
	// `collapsible` too, and the sidebar ignores it on them, so this does as well.
	foldable(entry) {
		if (entry.type !== "Section Break") return false;
		return !!(entry.collapsible || (entry.indent && entry.show_arrow));
	}

	// Folding is for getting around a long list while editing, and is not saved. Each section
	// starts the way the sidebar on screen shows it, or, when it shows no such section, the way
	// the sidebar starts it. `read` clears it, so a layer starts its own way.
	folded_sections() {
		this.folded ??= new Set(
			this.order.filter((k) => this.is_section(k) && this.starts_folded(this.entries.get(k)))
		);
		return this.folded;
	}

	starts_folded(entry) {
		const shown = frappe.app.sidebar.items.find(
			(item) => item.item.type === "Section Break" && item.item.label === entry.label
		);
		return shown ? !!shown.collapsed : !!entry.keep_closed;
	}

	is_folded(key) {
		return this.folded_sections().has(key) && this.foldable(this.entries.get(key));
	}

	toggle_fold(key) {
		const folded = this.folded_sections();
		if (folded.has(key)) folded.delete(key);
		else folded.add(key);
		this.render_list();
	}

	// An entry that lands in a folded section would vanish as it landed, so the section opens.
	unfold_around(key) {
		const section = this.section_of(key);
		if (section) this.folded_sections().delete(section);
	}

	// A section carries the entries under it, so it moves as the group the sidebar draws.
	carried(key) {
		if (!this.is_section(key)) return [];
		const carried = [];
		for (const following of this.order.slice(this.order.indexOf(key) + 1)) {
			if (!this.entries.get(following).child) break;
			carried.push(following);
		}
		return carried;
	}

	// A section's chevron sits just before the row's controls, so the cross is at the end of every
	// row.
	list_row(key) {
		const $row = super.list_row(key);
		$row.find(".sidebar-item-control .ws-fold").insertBefore(
			$row.children(".ws-row-controls")
		);
		return $row;
	}

	row_classes(key) {
		const entry = this.entries.get(key);
		const section = this.section_of(key);
		return [
			this.is_section(key) && !entry.indent ? "ws-row-heading" : "",
			section && this.entries.get(section).indent ? "ws-row-nested" : "",
			section && this.is_folded(section) ? "ws-row-folded" : "",
		].join(" ");
	}

	// An entry draws the way the sidebar draws it, from the sidebar's own template, so the list is
	// what the sidebar will look like. It is given no route, so nothing in it navigates.
	//
	// The chevrons are the exception. The sidebar adds those in `enable_collapsible` rather than in
	// the template, so the same two shapes are added here, and here they fold the list.
	row_content(key) {
		const entry = this.entries.get(key);
		const section = this.section_of(key);
		// Mirrors `TypeLink.make`: an entry nested under an indented section draws no icon, and an
		// entry without one of its own draws the default.
		const hide_icon = !!(section && this.entries.get(section).indent);
		const item = { ...entry, icon: entry.icon || (hide_icon ? null : "list") };

		const $content = $(
			frappe.render_template("sidebar_item", { item, path: null, hide_icon })
		);
		$content.find(".nested-container").remove();

		if (this.foldable(entry)) {
			const folded = this.is_folded(key);
			const closed_icon = frappe.utils.is_rtl() ? "chevron-left" : "chevron-right";
			const $fold = $(`<button type="button" class="btn-reset drop-icon ws-fold"></button>`)
				.attr("aria-label", folded ? __("Expand") : __("Collapse"))
				.html(frappe.utils.icon(folded ? closed_icon : "chevron-down", "sm"))
				.on("click", () => this.toggle_fold(key));

			if (entry.collapsible) $content.find(".sidebar-item-control").first().append($fold);
			else $content.find(".item-anchor").first().prepend($fold);
		}

		return $content;
>>>>>>> 74444ab (fix: mirror chevrons in RTL in grid pagination, sections and sidebar)
	}

	// Where an entry lands decides which section it is in: the row above it is either the section
	// header or another member of that section, and either way the entry joins them. Dropped
	// under a top-level entry, or at the top of the list, it belongs to no section.
	//
	// Only the entry that moved is re-read. Membership is stored per row, so re-deriving it for
	// untouched rows would overwrite what the lower layers said about them. A top-level entry
	// sitting after a section is a valid arrangement, and opening this and saving unchanged must
	// leave it as it was.
	//
	// A section header is never a member of a section: the desk draws one level of nesting, so a
	// `Section Break` marked `child` would claim a parent it never gets.
	on_move(key) {
		const entry = this.entries.get(key);
		if (!entry || this.is_section(key)) return;

		const above = this.order[this.order.indexOf(key) - 1];
		entry.child = above && (this.is_section(above) || this.entries.get(above).child) ? 1 : 0;
	}

	decorate_item($el, key) {
		let $edit = $(
			`<button class="ws-item-edit" title="${__("Rename")}">${frappe.utils.icon(
				"pencil",
				"sm"
			)}</button>`
		);
		$edit.on("click", () => this.edit_entry(key));
		$el.append($edit);
	}

	// The sidebar draws a label and nothing beside it, since `sidebar_item.html` renders no
	// leading icon, so the editor does the same. Drawing one here would show a mark on every row
	// that never appears on the sidebar itself, making the preview wrong.
	entry_icon() {
		return "";
	}

	// A section draws as a header in the preview, the way the sidebar draws it. Its indented
	// shape does not: that one is a row of its own with its entries nested under it, so it
	// previews as a row. Which shape a section is in is the thing `section_shape_fields` sets,
	// and a preview that drew both the same way would answer none of the questions it is asked.
	preview_item(key) {
		if (!this.is_section(key) || this.entries.get(key).indent) return super.preview_item(key);

		return $(
			`<div class="ws-preview-section">${frappe.utils.escape_html(
				this.entries.get(key).label
			)}</div>`
		);
	}

	// Whether the layer being edited holds this entry itself rather than a reference to one,
	// which is what decides how much of it can be changed here.
	//
	// A reference row in a `Custom Sidebar` carries a label and an icon and nothing else
	// (`REFERENCE_FIELDS`). The app's own layer holds the item, and so does a row the layer being
	// edited added (`ADDED_ITEM_FIELDS`), and only those can say how a section draws.
	owns_the_item(entry) {
		return this.layer === "app" || !!entry.added;
	}

	// Whether an entry draws an icon on the sidebar, which is the question `sidebar_item.html`
	// answers: a link always does, and a section only in its indented shape, where `show_arrow`
	// draws its chevron in the icon's place.
	draws_an_icon(entry) {
		return entry.type !== "Section Break" || !!(entry.indent && !entry.show_arrow);
	}

	// How a section draws, for a layer that holds the item rather than a reference to one. Each
	// field mirrors `sidebar_item.html` and `enable_collapsible`, including which of them stop
	// meaning anything while another is set:
	//
	// - `indent` picks the shape. Without it a section is a heading over a divider; with it the
	//   section is a row of its own with its entries nested under it.
	// - `collapsible` puts a chevron after the label and lets the section be folded away. It is
	//   read first, so `show_arrow` has nothing left to do while it is on.
	// - `show_arrow` is the indented shape's own toggle: a chevron before the label, drawn in
	//   place of the icon and the trailing control.
	// - `keep_closed` says which way it starts, and needs one of those two to mean anything.
	section_shape_fields(entry) {
		return [
			{ fieldtype: "Section Break", label: __("Appearance") },
			{
				fieldtype: "Check",
				fieldname: "indent",
				label: __("Indent"),
				default: entry.indent,
				description: __(
					"Draw it as a row with its entries nested under it, rather than as a heading over them."
				),
			},
			{
				fieldtype: "Check",
				fieldname: "collapsible",
				label: __("Collapsible"),
				default: entry.collapsible,
			},
			{
				fieldtype: "Check",
				fieldname: "show_arrow",
				label: __("Show Arrow"),
				default: entry.show_arrow,
				depends_on: "eval: doc.indent && !doc.collapsible",
			},
			{
				fieldtype: "Check",
				fieldname: "keep_closed",
				label: __("Start Closed"),
				default: entry.keep_closed,
				depends_on: "eval: doc.collapsible || (doc.indent && doc.show_arrow)",
			},
		];
	}

	// Those four as the dialog leaves them, with the ones it was hiding cleared rather than left
	// as they were. `get_values` reads every field whatever `depends_on` is doing, so a
	// `show_arrow` set before `indent` was turned off would come back and still draw its chevron.
	section_shape_values(values) {
		const indent = values.indent ? 1 : 0;
		const collapsible = values.collapsible ? 1 : 0;
		const show_arrow = indent && !collapsible && values.show_arrow ? 1 : 0;

		return {
			indent,
			collapsible,
			show_arrow,
			keep_closed: (collapsible || show_arrow) && values.keep_closed ? 1 : 0,
		};
	}

	// The icon field, for the entries that draw one. A dialog that is also deciding the shape
	// follows it as it changes; one that is not reads the shape the entry is already in, since
	// neither flag can move from there.
	icon_field(entry, shape) {
		if (!shape && !this.draws_an_icon(entry)) return [];

		return [
			{
				fieldtype: "Icon",
				fieldname: "icon",
				label: __("Icon"),
				default: entry.icon,
				// An empty field means no override, not "no icon" (see `overrides()`). Say so,
				// or clearing it looks broken.
				description: __("Leave it empty to keep the one it inherits."),
				...(shape ? { depends_on: "eval: doc.indent && !doc.show_arrow" } : {}),
			},
		];
	}

	// The per-entry fields, which are what this editor has and the dock's does not. A label and
	// an icon on every layer, because those are what a reference row may carry; on a layer that
	// holds the item, a section also says how it draws. See `owns_the_item`.
	edit_entry(key) {
		const entry = this.entries.get(key);
		const shape = this.is_section(key) && this.owns_the_item(entry);
		const dialog = new frappe.ui.Dialog({
			title: shape ? __("Edit Section") : __("Rename Entry"),
			fields: [
				{
					fieldtype: "Data",
					fieldname: "label",
					label: __("Label"),
					default: entry.label,
					reqd: 1,
				},
				...(shape ? this.section_shape_fields(entry) : []),
				...this.icon_field(entry, shape),
			],
			primary_action_label: __("Done"),
			primary_action: (values) => {
				if (!this.rename(key, values.label)) {
					frappe.show_alert({
						message: __("There is already a section called {0}.", [
							frappe.utils.escape_html(values.label),
						]),
						indicator: "orange",
					});
					return;
				}

				// Written to the entry rather than looked up by `key`, which a rename may have
				// just changed.
				if (shape) Object.assign(entry, this.section_shape_values(values));

				// Against the shape as it now stands, so an entry that has just stopped drawing
				// an icon keeps the one it had rather than being cleared: turn the arrow back
				// off and the icon is there again.
				if (this.draws_an_icon(entry)) entry.icon = values.icon || null;

				dialog.hide();
				this.render_panes();
			},
		});
		dialog.show();
	}

	// Relabel an entry, re-keying it if the label is what names it.
	//
	// A section this layer added is the item rather than a reference to one, and an item that
	// leads nowhere is named by its type and label, so renaming one changes its identity and the
	// list has to move it to the new key. Renaming onto a name another section already has is
	// refused, because the merge treats two sections of one name as one section and the second
	// would disappear on save.
	//
	// Everything else is named by where it points, so a relabel there is only a relabel.
	rename(key, label) {
		const entry = this.entries.get(key);
		const was = entry.label;
		entry.label = label;

		const fresh = this.item_key(entry);
		if (!entry.added || this.is_linked(entry) || fresh === key) return true;

		if (this.entries.has(fresh)) {
			entry.label = was;
			return false;
		}

		entry.key = fresh;
		this.entries.delete(key);
		this.entries.set(fresh, entry);
		this.order = this.order.map((k) => (k === key ? fresh : k));
		if (this.hidden.delete(key)) this.hidden.add(fresh);
		return true;
	}

	// The whole ordered arrangement on screen, which is what this layer's save takes, not a
	// delta. Each entry goes back as it came, plus its flag. Which values are overrides and which
	// were inherited is settled on the server against the layer below, which is the only place
	// both sides of the comparison are known.
	save_args() {
		const rows = this.arranged_rows((key, hidden) => this.stored_row(key, hidden));

		const stamps = {};
		for (const [name, value] of Object.entries(this.stamps || {})) {
			if (value !== undefined) stamps[name] = value || "";
		}

		return { ...this.layer_args(), ...stamps, items: JSON.stringify(rows) };
	}

	// One row as it goes back: the entry as it came, plus where the arrangement leaves it.
	//
	// An added row that leads nowhere goes back without its key. A section is named by a hash of
	// its type and label, and the server computes that hash (`unlinked_key`). Sending the
	// editor's own version of that identity would store a second name for the same thing, and a
	// base section with the same label would no longer match it.
	stored_row(key, hidden) {
		const row = { ...this.entries.get(key), hidden };
		if (row.added && !this.is_linked(row)) row.key = null;

		return row;
	}

	// A sidebar with nothing navigable left locks the user out: the module is dropped from the
	// payload, and the dock entry, the desktop tile and the menu item that opens this editor go
	// with it, so the Reset that would undo it is unreachable. Section headers do not count,
	// which is the rule `resolve_sidebar` uses to drop a module.
	//
	// This is reported rather than prevented by disabling Save, because a Save that silently does
	// nothing is worse than a refusal, and Reset is next to it and is probably what the user
	// wanted.
	async save() {
		if (!this.loaded) return;
		this.sync_order();

		if (!this.selection.some((key) => !this.is_section(key))) {
			frappe.msgprint({
				title: __("Nothing left to navigate to"),
				message: __(
					"A sidebar needs at least one entry that leads somewhere. Put one back, or use Reset to drop this arrangement."
				),
				indicator: "orange",
			});
			return;
		}

		await super.save();
	}

	// Reset drops this layer outright: a user goes back to the site's arrangement, and the site
	// goes back to what the apps ship. It is its own write rather than a state of the panes, and
	// it is confirmed because it discards work rather than replacing it.
	reset() {
		if (!this.loaded) return;
		const copy = this.copy();

		frappe.confirm(copy.reset_confirm, async () => {
			this.apply(await frappe.xcall(this.layer_config.reset, this.layer_args()));
			this.dialog.hide();
			frappe.show_alert({ message: copy.reset_done, indicator: "green" });
		});
	}

	// Every write here returns the desk state it invalidated, so the shell is redrawn in place
	// rather than reloaded.
	apply(payload) {
		if (payload.module_sidebars) frappe.boot.module_sidebars = payload.module_sidebars;
		if (payload.entity_module) frappe.boot.entity_module = payload.entity_module;

		const sidebar = frappe.app.sidebar;
		sidebar.all_sidebar_items = frappe.boot.module_sidebars;

		// A module can disappear between opening this and saving, if someone deleted its last
		// report or the site layer hid it while this was open. `save` refuses to cause that, but
		// it is not the only way it happens. There is no shell left to redraw and the rest of the
		// boot is stale in ways this payload does not carry, so reload rather than render a
		// module that is gone.
		if (!frappe.boot.module_sidebars[this.shell]) {
			window.location.reload();
			return;
		}

		sidebar.setup(sidebar.current_module);
		sidebar.refresh();
	}
};
