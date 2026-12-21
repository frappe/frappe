frappe.ui.form.ControlDynamicLink = class ControlDynamicLink extends frappe.ui.form.ControlLink {
	get_options() {
		let options = "";
		// a cell has grid_row; its row's expanded form has it on the layout
		const grid_row = this.grid_row || this.layout?.grid_row;
		if (this.df.get_options) {
			options = this.df.get_options(this);
		} else if (grid_row) {
			// a dialog's table rows are not in locals
			options = grid_row.doc[this.df.options];
		} else if (this.docname == null && cur_dialog) {
			//for dialog box
			options = cur_dialog.get_value(this.df.options);
		} else if (!cur_frm) {
			if (cur_list && cur_list.parent === cur_page?.page) {
				// for list page
				options = cur_list.page.fields_dict[this.df.options].get_input_value();
			} else if (cur_page) {
				const selector = `input[data-fieldname="${this.df.options}"]`;
				let input = $(cur_page.page).find(selector);
				options = input.length
					? input.val()
					: frappe.model.get_value(this.df.parent, this.docname, this.df.options);
			}
		} else {
			options = frappe.model.get_value(this.df.parent, this.docname, this.df.options);
		}

		if (frappe.model.is_single(options)) {
			frappe.throw(__("{0} is not a valid DocType for Dynamic Link", [options.bold()]));
		}

		return options;
	}
};
