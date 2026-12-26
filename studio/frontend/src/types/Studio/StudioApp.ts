export interface StudioApp {
	creation: string
	name: string
	modified: string
	owner: string
	modified_by: string
	docstatus: 0 | 1 | 2
	idx?: number
	/**	App Name : Data	*/
	app_name: string
	/**	The app's folder in `<frappe_app>/studio`. The server computes it. */
	folder_name: string
	/**	App Title : Data */
	app_title: string
	/**	Route : Data */
	route: string
	/**	App Home : Link to the Studio Page */
	app_home: string
	/**	Favicon : Attach Image */
	favicon?: string
	/**	Show on Desktop : Check */
	show_on_desktop: 0 | 1
	/**	Publish as Island : Check */
	publish_as_island: 0 | 1
	/**	Data Source Version : Select. v1 or empty: data sources are frappe-ui resources. v2: its data composables */
	data_source_version: "v1" | "v2"
	/**	Is Standard : Check */
	is_standard: 0 | 1
	/**	Frappe App : Target Frappe App for export */
	frappe_app?: string
}

export type NewStudioApp = Pick<StudioApp, "app_title" | "route" | "app_name"> & {
	app_name_placeholder?: string
}