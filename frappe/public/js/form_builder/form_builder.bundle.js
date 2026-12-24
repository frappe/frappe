import { createApp, watchEffect } from "vue";
import { createPinia } from "pinia";
import { useStore } from "./store";
import FormBuilderComponent from "./FormBuilder.vue";
import { registerGlobalComponents } from "./globals.js";

class FormBuilder {
	constructor({
		wrapper,
		frm,
		doctype,
		customize,
		is_layout,
		is_web_form,
		tab_fieldname,
		get_source_field_values,
		is_source_field,
		validate_page_limit,
		force_read_only,
		creates_fields,
	}) {
		this.$wrapper = $(wrapper);
		this.frm = frm;
		this.page = frm.page;
		this.doctype = doctype;
		this.customize = customize;
		this.is_layout = is_layout || false;
		this.is_web_form = is_web_form || false;
		// tab hosting the builder, older callers rely on the label fallback below
		this.tab_fieldname = tab_fieldname;
		// web forms: (source_df, fieldnames) => values of a field picked from the source doctype
		this.get_source_field_values = get_source_field_values;
		// web forms: (df) => true when a source doctype field can go on the form
		this.is_source_field = is_source_field;
		// web forms: (page_count) => throws when the form has too many pages
		this.validate_page_limit = validate_page_limit;
		// host's standing read-only answer, unlike `read_only` below, which tracks the preview toggle
		this.force_read_only = force_read_only || false;
		this.read_only = false;
		this.creates_fields = creates_fields || false;

		this.init();
	}

	init(refresh) {
		// set page title (the frm already has one in layout/web form mode)
		if (!this.is_layout && !this.is_web_form) {
			this.page.set_title(__(this.doctype));
		}

		this.setup_page_actions();
		!refresh && this.setup_app();
		refresh && this.update_store();
		refresh && this.move_app();
		this.watch_changes();
	}

	get_host_tab() {
		return this.store.frm.layout?.tabs?.find((tab) =>
			this.tab_fieldname ? tab.df.fieldname === this.tab_fieldname : tab.label === "Form"
		);
	}

	setup_page_actions() {
		this.preview_btn?.remove();
		// web forms preview through the sidebar's "See on Website" link
		if (this.is_web_form) return;

		this.preview_btn = this.page.add_button(__("Show Preview"), () => {
			this.get_host_tab()?.set_active();
			this.store.preview = !this.store.preview;

			if (this.store.read_only && !this.read_only) {
				return;
			}

			this.store.read_only = this.store.preview;
			this.read_only = true;

			// toggle preview btn text
			this.preview_btn.text(this.store.preview ? __("Hide Preview") : __("Show Preview"));
		});
	}

	setup_app() {
		// create a pinia instance
		let pinia = createPinia();

		// create a vue instance
		let app = createApp(FormBuilderComponent);
		SetVueGlobals(app);
		app.use(pinia);

		// create a store
		this.store = useStore();
		this.update_store();

		// register global components
		registerGlobalComponents(app);

		// mount the app
		this.$form_builder = app.mount(this.$wrapper.get(0));
		this.$app_container = this.$wrapper;
	}

	move_app() {
		if (this.$wrapper.is(this.$app_container)) return;
		this.$wrapper.append(this.$app_container.contents());
		this.$app_container = this.$wrapper;
	}

	update_store() {
		this.store.doctype = this.doctype;
		this.store.is_customize_form = this.customize;
		this.store.is_layout_form = this.is_layout;
		this.store.is_web_form = this.is_web_form;
		this.store.tab_fieldname = this.tab_fieldname;
		this.store.get_source_field_values = this.get_source_field_values;
		this.store.is_source_field = this.is_source_field;
		this.store.validate_page_limit = this.validate_page_limit;
		this.store.force_read_only = this.force_read_only;
		this.store.creates_fields = this.creates_fields;
		this.store.read_only = this.force_read_only || this.store.read_only;
		this.store.page = this.page;
		this.store.frm = this.frm;
	}

	watch_changes() {
		// init(true) reuses this instance for the next form, so drop the old effect first
		this.stop_watching_changes?.();
		this.stop_watching_changes = watchEffect(() => {
			if (this.store.dirty || this.frm.is_dirty()) {
				this.frm.dirty();
			} else {
				// redraw rather than clear, or the doc's own status (Published) goes too
				this.frm.toolbar.set_indicator();
			}

			if (this.store.read_only) {
				let message = this.store.preview ? __("Preview Mode") : __("Read Only");
				this.page.set_indicator(message, "orange");
			}
		});
	}
}

frappe.provide("frappe.ui");
frappe.ui.FormBuilder = FormBuilder;
export default FormBuilder;
