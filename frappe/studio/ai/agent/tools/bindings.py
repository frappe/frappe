"""Binding tools — wire a block's props to live data via `{{ }}` expressions.

Both are client-side: the loop validates the ref against the WorkingTree, then
emits the op for the canvas to apply on the block tree. The expression contract
is Studio's: a prop value of "{{ <expr> }}" is evaluated against the page's
data context — variables, resources (`<data_source>.data`), page-script
bindings, route/router, and globalUtils.
"""

from frappe.studio.ai.agent.registry import Tool

bind_prop = Tool(
	name="bind_prop",
	side="client",
	description=(
		"Add a {{ }} binding to a prop of a block that ALREADY EXISTS on the page. For a block you are "
		"creating this turn, put the binding in its props via add_block instead, since you cannot "
		"reference a new block's id. The expression is "
		"evaluated against the page's data context: data sources (as <data_source>.data, or <data_source>.doc for a 'Document'), variables, "
		"page-script bindings, and route/router. Pass the raw expression WITHOUT braces — e.g. "
		"prop='value', expression='counter' binds to the counter variable; "
		"expression='todos.data.length' shows a count. Inside a Repeater, bind to the current row "
		"with `dataItem.<field>` (e.g. expression='dataItem.title') — NOT `<source>.data.<field>`. "
		"Use this for scalar/text props; use set_repeater_data to feed a list into a Repeater."
	),
	parameters={
		"type": "object",
		"properties": {
			"component_id": {"type": "string", "description": "The target block's id."},
			"prop": {
				"type": "string",
				"description": "The component prop to bind, e.g. 'text', 'label', 'modelValue', 'value'.",
			},
			"expression": {
				"type": "string",
				"description": "The expression to bind to, WITHOUT {{ }} — e.g. 'todos.data.length' or 'counter'.",
			},
		},
		"required": ["component_id", "prop", "expression"],
	},
)

set_repeater_data = Tool(
	name="set_repeater_data",
	side="client",
	description=(
		"Point a Repeater that ALREADY EXISTS on the page at a Document-List data source so its single child block repeats once per "
		"record. Sets the Repeater's data to {{ <data_source_name>.data }} and its dataKey to the "
		"field that uniquely identifies each row (usually 'name'). The Repeater must have ONE child "
		"as the row template — do not add a child per record. Then bind that child's props (and its "
		"descendants') to the CURRENT ROW with bind_prop using `dataItem.<field>` expressions, e.g. "
		"bind_prop(prop='text', expression='dataItem.description'). For a Repeater you are CREATING this "
		"turn, set data and dataKey directly in its add_block props instead. For a tabular List, "
		"bind its ListRows child's 'items' prop to {{ <data_source>.data }}; its row template belongs in the default slot."
	),
	parameters={
		"type": "object",
		"properties": {
			"component_id": {"type": "string", "description": "The Repeater block's id."},
			"data_source_name": {
				"type": "string",
				"description": "The data source to repeat over (its rows come from <name>.data).",
			},
			"data_key": {
				"type": "string",
				"description": "Field that uniquely keys each row, usually 'name'.",
			},
		},
		"required": ["component_id", "data_source_name", "data_key"],
	},
)

sync_variable = Tool(
	name="sync_variable",
	side="client",
	description=(
		"Two-way bind an input's value to a variable (v-model — the UI's 'sync with variable'). Typing "
		"in the input updates the variable, and changing the variable updates the input. Use this for "
		"form inputs (TextInput, FormControl, Select, Checkbox, Switch, DatePicker, Slider, …) whose "
		"modelValue should mirror a variable — NOT bind_prop, which is a one-way read. The variable "
		"must already exist (create it first; see State & logic). For a block you are ADDING this turn, bake the same "
		'into its props instead: {"modelValue":{"$type":"variable","name":"<variable>"}}.'
	),
	parameters={
		"type": "object",
		"properties": {
			"component_id": {"type": "string", "description": "The input block's id (must already exist)."},
			"variable_name": {
				"type": "string",
				"description": "The variable to sync the input with (must already exist).",
			},
			"prop": {
				"type": "string",
				"description": "The v-model prop to sync — defaults to 'modelValue' (almost always correct).",
			},
		},
		"required": ["component_id", "variable_name"],
	},
)

TOOLS = [bind_prop, set_repeater_data, sync_variable]
