// The list's Tag column isn't a field: its entry in saved columns keeps only its place and width.
export const TAG_COLUMN = "_user_tags";

const tag_field = () => ({ fieldname: TAG_COLUMN, label: __("Tag"), type: "Tag" });

export const is_tag_field = (field) => field?.fieldname === TAG_COLUMN;

/** Fields with the Tag entry where `previous` had it, else second, where the list shows it by default. */
export function with_tag_field(fields, previous = fields) {
	const old = previous.find(is_tag_field);
	const rest = fields.filter((f) => !is_tag_field(f));
	let index = 1;
	if (old) {
		// next to a neighbour that is still there, so removing other fields doesn't move it
		const i = previous.indexOf(old);
		const at = (fieldname) => rest.findIndex((f) => f.fieldname === fieldname);
		const after = at(previous[i - 1]?.fieldname);
		const before = at(previous[i + 1]?.fieldname);
		index = after !== -1 ? after + 1 : before !== -1 ? before : i;
	}
	rest.splice(Math.max(1, Math.min(index, rest.length)), 0, old || tag_field());
	return rest;
}
