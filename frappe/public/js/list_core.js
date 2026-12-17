// A direct List visit needs the view switcher, including calendar and board menus.
import "./frappe/ui/listing.html";

import "./frappe/model/indicator.js";
import "./frappe/ui/filters/filter.js";
import "./frappe/ui/filters/filter_list.js";
import "./frappe/ui/filters/field_select.js";
import "./frappe/ui/tags.js";
import "./frappe/ui/tag_editor.js";
// import "./frappe/ui/liked_by.html";
import "../html/print_template.html";

import "./frappe/list/base_list.js";
import "./frappe/list/list_view.js";
import "./frappe/list/list_factory.js";

import "./frappe/list/list_view_select.js";
import "./frappe/list/list_sidebar_stat.html";
import "./frappe/list/list_view_permission_restrictions.html";

import "./frappe/views/kanban/kanban_view.js";
import "./frappe/views/file/file_view.js";

import "./frappe/views/kanban/kanban_board.html";
import "./frappe/views/kanban/kanban_column.html";
import "./frappe/views/kanban/kanban_card.html";

// Metadata can register calendar, tree and interaction settings on a plain
// list before the router loads the alternate views.
frappe.provide("frappe.views.calendar");
frappe.provide("frappe.views.calendars");
frappe.provide("frappe.treeview_settings");
frappe.provide("frappe.interaction_settings");
