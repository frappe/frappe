# Print Format Editor layout

`format_data` is a JSON object. `frappe/utils/print_format_generator.py` reads it, `frappe/templates/print_format/print_format.html` and `macros/*.html` print it. Keys that are not listed here are ignored or dropped.

```json
{
	"header": {"columns": [{"fields": [...]}]},
	"sections": [
		{"label": "", "columns": [{"label": "", "width": 50, "fields": [...]}, {"width": 50, "fields": [...]}]}
	],
	"footer": {"columns": [{"fields": [...]}]},
	"page": {"size": "A4", "orientation": "Portrait"},
	"letter_head": "Example Letter Head",
	"global_variables": "{% set customer_group = frappe.db.get_value('Customer', doc.customer, 'customer_group') %}"
}
```

## Top level

| Key | Value |
| --- | --- |
| `header`, `footer` | A zone: `{"columns": [...]}`. Printed at the top and bottom of the page. Takes the same columns (with `width`) and fields as a section. `show_on` picks the pages: `every_page`, `first_page`, `last_page` or `after_first_page`. Leave it out to follow Print Settings. |
| `sections` | List of sections, printed in order. |
| `page` | `size`: a Print Settings `pdf_page_size` value such as `A4`, `A5`, `Letter`, `Legal`. For any other size, such as a label or a receipt: `{"size": "Custom", "width": 80, "height": 200}` in mm. `orientation`: `Portrait` or `Landscape`. Leave it out to use Print Settings. |
| `letter_head` | Name of a Letter Head. An empty string prints none. Leave the key out to follow the document. |
| `global_variables` | Jinja with top level `{% set name = ... %}` statements. Rendered once per print with `doc` and the usual print Jinja globals such as `frappe`, and every name it sets is available in every HTML block. Guard against empty values: `{% set greeting = 'Dear ' ~ (doc.customer_name or '') %}`. Do slow lookups here, not in each block. |
| `background` | `{"image": "/files/example.png", "opacity": 30}`. A page background image. |

## Copies

The Print Format's `copies` table, outside `format_data`, prints one copy per row in one PDF: `[{"label": "Original"}, {"label": "Duplicate"}]`.

- `copy_label` is the label of the copy being printed: in HTML blocks, Jinja formats, letter heads, `visible_if` and Typst blocks. A Static Text block takes `{copy_label}`.
- It is the label as saved, and empty when the format has no rows or where no copy is printed, as in report letter heads.
- `global_variables` run once per copy.

## Sections

| Key | Value |
| --- | --- |
| `label`, `show_label` | Section heading. `show_label: "hide"` keeps the label for the editor but does not print it. A section with a label and no values is skipped. |
| `columns` | List of columns. `width` is a relative weight (flex grow), so `[50, 50]` and `[1, 1]` are the same. To push a block to the right, put an empty column before it, as the totals in the full example do. |
| `gap` | Space between columns in px. Default 20. |
| `justify` | `space-between`, `space-evenly`, `center` or `right-end`. |
| `field_orientation` | `left-right` prints each label beside its value. Default is label above value. |
| `margin`, `padding` | `{"top": 0, "right": 0, "bottom": 0, "left": 0}` in px. |
| `background`, `radius` | A CSS colour, and a corner radius in px. |
| `field_borders` | `1` prints the section as a grid of bordered cells. With it: `cell_padding` (px, default 8), `border_color`, and `grid_borders`: `all` (default), `rows` (no lines between columns) or `columns` (no lines between rows). This is for fields, not tables; a table has its own borders. |
| `page_break` | `true` starts a new page before the section. |
| `keep_together` | `true` keeps the section on one page. |
| `visible_if` | Python expression on `doc`, for example `doc.discount_amount > 0`. `doc` is a plain dict here, so read a child table with `doc.get("items")`, not `doc.items`. |
| `custom_style` | Extra CSS declarations for the section. |

## Fields

Every field is a dict in a column's `fields`. Every block that is not a DocType field (Static Text, HTML, Divider, Spacer, Image, Barcode, Repeater) carries `"custom": 1` and a `fieldname` that is unique in the layout. `label` is optional for these.

### Props every field takes

| Key | Value |
| --- | --- |
| `fieldname`, `fieldtype`, `label` | For a DocType field, copy `fieldname` and `fieldtype` from the DocType meta. `label` is the printed label, so write your own or copy the meta label. |
| `show_label` | `show` (default), `hide`, or `inline` (label beside the value). |
| `align` | `left`, `center` or `right`. |
| `font_size` | px. |
| `bold` | `true` for bold. |
| `label_color`, `value_color` | Hex colours like `#1a5fb4`. |
| `hide_colon` | `true` drops the colon after the label when the format shows colons (`show_label_colon`). |
| `label_justify`, `label_gap` | Label placement and gap (px) when the label is beside the value. |
| `show_empty` | `true` prints the label even when the value is empty. |
| `date_format` | For Date and Datetime fields: `dd-mm-yyyy`, or `dd MMM yyyy` for a month name. `mmm` in small letters stops the print. |
| `allow_page_break` | `true` lets a long text field split across pages. |
| `visible_if` | Python expression on `doc`. |
| `custom_style` | Extra CSS declarations, for example `"margin-top: 8px; color: #555;"`. |

### Field types

| `fieldtype` | Props | Prints |
| --- | --- | --- |
| Any DocType field type | `fieldname` of the document | The formatted value, through `doc.get_formatted`. |
| `Linked Field` | `link_path: "customer.customer_group"` | A field of the linked document, one hop. Respects permissions. |
| `Static Text` | `text` | Fixed text. `{fieldname}` and `{link_field.fieldname}` in the text become the document's values, for example `"Invoice {name} for {customer_name}"`. `{name}` is the document name. In the header and footer, `{page}` and `{page_count}` print the page number and the page count, for example `"Page {page} of {page_count}"`, unless the DocType has a field of that name. Chrome and PlutoPrint fill them only when Print Settings `repeat_header_footer` is on. New lines print as line breaks. |
| `HTML` | `html` | A Jinja template rendered with `doc` and the `global_variables` names. Use it for anything the other blocks cannot express. Not printable with Typst. |
| `Table` | `fieldname` and `options` of the child table, `table_columns` | The child table. See below. |
| `Repeater` | `source` (child table fieldname), `repeater_columns` | Child rows with your own cell text. Each column: `template` (list of `{"t": "f", "v": "<fieldname>"}` for a value or `{"t": "t", "v": "text"}` for text), `align`, `color` (hex), `width` (percent). |
| `Image` | `image_url`, `width` (CSS length like `40mm`) | A fixed image, or the field's own image value. |
| `Barcode` | `barcode_format` (`CODE128`, `CODE39`, `EAN13`, `EAN8`, `EAN14`, `UPCA`, `ISBN13`, `ITF`, `GS1_128` or `QR`), `barcode_field` or `barcode_value`, `show_text`, `width` | A barcode or QR code of a field or a fixed value. `{fieldname}` and `{link_field.fieldname}` in `barcode_value` become the document's raw values, for example `"{item_code}-{batch_no}"`. EAN, UPC and ISBN values may leave out their check digit; a wrong one prints nothing. A `GS1_128` value has no brackets around its application identifiers, for example `0109501101530003`. |
| `Divider` | `custom_style` | A horizontal line. |
| `Spacer` | `height` (px) | Vertical space. |
| `Field Template` | `field_template` (a Print Format Field Template) | A shared template. |
| `Typst` | `typst` | Raw Typst markup. Typst renderer only. |

In a Typst block, write `{{ doc.field_name }}` in text. Inside Typst code, use the `typst_str` filter, which adds the quotes itself: `#text({{ doc.field_name | typst_str }})`. For a number, convert it: `float({{ doc.field_name | typst_str }})`.

### Tables

```json
{
	"fieldname": "items", "fieldtype": "Table", "options": "Sales Invoice Item", "label": "Items",
	"table_columns": [
		{"fieldname": "item_name", "fieldtype": "Data", "label": "Item", "width": 50},
		{"fieldname": "qty", "fieldtype": "Float", "label": "Qty", "width": 15},
		{"fieldname": "amount", "fieldtype": "Currency", "label": "Amount", "width": 35}
	],
	"table_style": "lined", "table_bordered": true, "table_header": "styled"
}
```

| Key | Value |
| --- | --- |
| `table_columns` | Columns in order. `width` is a percent. Numbers are right aligned on their own; a column has no `align`. A column takes `date_format`, `column_condition` (Python on `doc`, hides the column), and `merged_fields` (more fields in the same cell, see below). The row number is `{"fieldname": "idx", "fieldtype": "Data", "label": "No.", "width": 5}`. An empty column to write in by hand is `{"fieldname": "__blank", "fieldtype": "Blank", "label": "Received", "width": 15}`. |
| `table_style`, `table_bordered` | Together they set the look the editor offers. Grid (every cell boxed): `lined` and `true`. Rows (lines between rows only): `lined` and `false`. Striped: `striped` and `false`. None: `plain` and `false`. Defaults are `lined` and `true`. |
| `table_header` | `styled` (default, shaded), `plain`, or `none` (no header row). |
| `table_header_bg`, `table_border_color` | CSS colours. |
| `table_cell_padding`, `table_radius`, `table_min_height` | px. |
| `row_condition` | Python on `row` and `doc`, for example `row.qty > 0`. Rows where it is false are left out. |

A column with no value in any row is left out of the print, and the remaining widths are scaled to 100%. A `Blank` column always prints.

### Merged columns

`merged_fields` puts several fields of the row in one cell, for example a photo, a name, a code and a description. The column's own field is always the first line, in bold. Do not repeat it in the list.

```json
{
	"fieldname": "item_name", "fieldtype": "Data", "label": "Item", "width": 50,
	"merge_direction": "vertical", "image_size": 40,
	"merged_fields": [
		{"fieldname": "image", "fieldtype": "Attach Image", "style": "secondary"},
		{"fieldname": "code", "fieldtype": "Data", "style": "mono-sm"},
		{"fieldname": "description", "fieldtype": "Text Editor", "style": "muted-sm"},
		{"fieldname": "colour", "fieldtype": "Data", "style": "muted-sm", "show_label": 1}
	]
}
```

- `style`: `primary` (bold), `secondary` (normal), `mono-sm` (small, monospace, for codes) or `muted-sm` (small, grey).
- `show_label: 1` prints the field's label before the value and leaves the line out when the value is empty. Use it for optional facts.
- `merge_direction`: `vertical` (default, one line per field) or `horizontal` (side by side, for example quantity and unit).
- The first `Attach Image` or `Attach` field prints on the left as a thumbnail, `image_size` px wide (16 to 200, default 40). A row without an image prints its initials.
- The whole column is left out when its own field is empty in every row, so lead with a field that always has a value.

### Boxes that touch

Tax forms and ledgers are one big box cut by lines. Copy this example and keep its `margin`, `gap` and `custom_style` values: they close the spaces and stop double lines.

- Draw each line once. The first box keeps its top line. Every box below another box or a table takes `border-top: none;`. Only a box right above a table takes `border-bottom: none;`, because the table draws that line.
- Side by side boxes are columns of one section. Each field is a cell with a line under it. Fields that share a cell, such as a name and its address, take `border-bottom: none; padding-bottom: 0;`, except the last one.
- Set the format's `font_size` to 12. Cells next to each other line up through the same `min-height`.
- When the sender is inside a box, set the layout's `letter_head` to `""`, or it prints twice.
- A row under the table, such as a tax or a total, is a box with the table's column widths and Static Text `" "` in its empty cells. A table column that is empty in every row does not print, and then the widths no longer match, so leave such a column out of both.

```json
"letter_head": "",
"sections": [
	{
		"margin": {"top": 0, "bottom": 0}, "gap": 0, "field_borders": 1, "border_color": "#000000", "cell_padding": 4,
		"custom_style": "border-radius: 0; border-bottom: none;",
		"columns": [
			{"width": 50, "fields": [
				{"fieldname": "company", "fieldtype": "Link", "label": "Company", "show_label": "hide", "bold": true, "custom_style": "border-bottom: none; padding-bottom: 0;"},
				{"fieldname": "company_address", "fieldtype": "Small Text", "label": "Address", "show_label": "hide"},
				{"fieldname": "buyer_text", "fieldtype": "Static Text", "custom": 1, "text": "Buyer", "custom_style": "border-bottom: none; padding-bottom: 0;"},
				{"fieldname": "full_name", "fieldtype": "Data", "label": "Name", "show_label": "hide", "bold": true, "custom_style": "border-bottom: none; padding-bottom: 0;"},
				{"fieldname": "address", "fieldtype": "Small Text", "label": "Address", "show_label": "hide"}
			]},
			{"width": 25, "fields": [
				{"fieldname": "name", "fieldtype": "Data", "label": "Number", "show_empty": true, "custom_style": "min-height: 46px;"},
				{"fieldname": "ref_text", "fieldtype": "Static Text", "custom": 1, "text": "A label with no field", "custom_style": "min-height: 46px;"}
			]},
			{"width": 25, "fields": [
				{"fieldname": "order_date", "fieldtype": "Date", "label": "Dated", "show_empty": true, "custom_style": "min-height: 46px;"},
				{"fieldname": "due_date", "fieldtype": "Date", "label": "Due", "show_empty": true, "custom_style": "min-height: 46px;"}
			]}
		]
	},
	{
		"margin": {"top": 0, "bottom": 0},
		"columns": [{"fields": [{
			"fieldname": "items", "fieldtype": "Table", "label": "Items", "options": "Example Order Item", "show_label": "hide", "font_size": 11,
			"table_style": "lined", "table_bordered": true, "table_header": "plain", "table_border_color": "#000000", "table_radius": 0, "table_cell_padding": 4,
			"custom_style": "margin: 0;",
			"table_columns": [
				{"fieldname": "idx", "fieldtype": "Data", "label": "No.", "width": 6},
				{"fieldname": "item_name", "fieldtype": "Data", "label": "Item", "width": 54},
				{"fieldname": "qty", "fieldtype": "Float", "label": "Qty", "width": 15},
				{"fieldname": "amount", "fieldtype": "Currency", "label": "Amount", "width": 25}
			]
		}]}]
	},
	{
		"margin": {"top": 0, "bottom": 0}, "gap": 0, "field_borders": 1, "border_color": "#000000", "cell_padding": 4,
		"custom_style": "border-radius: 0; border-top: none;",
		"columns": [
			{"width": 6, "fields": [{"fieldname": "blank_1", "fieldtype": "Static Text", "custom": 1, "text": " "}]},
			{"width": 54, "fields": [{"fieldname": "total_text", "fieldtype": "Static Text", "custom": 1, "text": "Total", "align": "right"}]},
			{"width": 15, "fields": [{"fieldname": "total_qty", "fieldtype": "Float", "label": "Qty", "show_label": "hide", "align": "right", "bold": true}]},
			{"width": 25, "fields": [{"fieldname": "total", "fieldtype": "Currency", "label": "Total", "show_label": "hide", "align": "right", "bold": true}]}
		]
	}
]
```

## A full example

A document with a table of items and a total. The field names are only examples: take yours from `frappe.get_meta(doctype)`.

```json
{
	"header": {"columns": []},
	"sections": [
		{
			"margin": {"top": 16, "bottom": 16},
			"columns": [{"fields": [{"fieldname": "title_text", "fieldtype": "Static Text", "custom": 1, "text": "Order", "font_size": 28, "bold": true}]}]
		},
		{
			"margin": {"bottom": 24},
			"columns": [
				{"width": 1.4, "fields": [{"fieldname": "name", "fieldtype": "Data", "label": "Order number", "font_size": 12, "label_color": "#6b7280"}]},
				{"width": 1, "fields": [{"fieldname": "order_date", "fieldtype": "Date", "label": "Order date", "font_size": 12, "label_color": "#6b7280"}]},
				{"width": 1, "fields": [{"fieldname": "due_date", "fieldtype": "Date", "label": "Due date", "font_size": 12, "label_color": "#6b7280"}]}
			]
		},
		{
			"margin": {"bottom": 24},
			"columns": [
				{
					"fields": [
						{"fieldname": "to_label", "fieldtype": "Static Text", "custom": 1, "text": "For", "font_size": 12, "custom_style": "color: #6b7280;"},
						{"fieldname": "full_name", "fieldtype": "Data", "label": "Full Name", "show_label": "hide", "bold": true, "font_size": 14},
						{"fieldname": "address", "fieldtype": "Small Text", "label": "Address", "show_label": "hide", "font_size": 12}
					]
				}
			]
		},
		{
			"margin": {"bottom": 24},
			"columns": [
				{
					"fields": [
						{
							"fieldname": "items",
							"fieldtype": "Table",
							"label": "Items",
							"options": "Example Order Item",
							"show_label": "hide",
							"font_size": 12,
							"table_style": "lined",
							"table_bordered": false,
							"table_header": "styled",
							"table_cell_padding": 8,
							"table_columns": [
								{
									"fieldname": "item_name",
									"fieldtype": "Data",
									"label": "Item",
									"width": 50,
									"merged_fields": [{"fieldname": "description", "fieldtype": "Text Editor", "style": "muted-sm"}]
								},
								{"fieldname": "qty", "fieldtype": "Float", "label": "Qty", "width": 10},
								{"fieldname": "rate", "fieldtype": "Currency", "label": "Rate", "width": 20},
								{"fieldname": "amount", "fieldtype": "Currency", "label": "Amount", "width": 20}
							]
						}
					]
				}
			]
		},
		{
			"keep_together": true,
			"gap": 32,
			"columns": [
				{
					"width": 55,
					"fields": [
						{
							"fieldname": "notes_label",
							"fieldtype": "Static Text",
							"custom": 1,
							"text": "Notes",
							"font_size": 12,
							"custom_style": "color: #6b7280;",
							"visible_if": "doc.notes"
						},
						{"fieldname": "notes", "fieldtype": "Text Editor", "label": "Notes", "show_label": "hide", "font_size": 12}
					]
				},
				{
					"width": 45,
					"fields": [
						{
							"fieldname": "total",
							"fieldtype": "Currency",
							"label": "Total",
							"show_label": "inline",
							"hide_colon": true,
							"label_justify": "space-between",
							"align": "right",
							"font_size": 18,
							"bold": true,
							"custom_style": "border-top: 1px solid #111827; padding-top: 8px;"
						}
					]
				}
			]
		}
	],
	"footer": {
		"columns": [
			{"width": 1, "fields": [{"fieldname": "foot_name", "fieldtype": "Static Text", "custom": 1, "text": "{name}", "font_size": 10}]},
			{"width": 1, "fields": [{"fieldname": "foot_page", "fieldtype": "Static Text", "custom": 1, "text": "Page {page} of {page_count}", "font_size": 10, "align": "right"}]}
		]
	},
	"page": {"size": "A4", "orientation": "Portrait"}
}
```
