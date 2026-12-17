import { h } from "vue";
import { useSelectedField } from "./useSelectedField.js";

export default {
	name: "TypstBlockRow",
	setup() {
		const { selected_field } = useSelectedField();
		const hint = __(
			"Write Typst here. Use {0} for values from the document. Check the PDF preview to see the result.",
			["{{ doc.field_name }}"]
		);
		return () => [
			h("textarea", {
				class: "form-control form-control-sm pfb-typst-input",
				placeholder: "#text(weight: 'bold')[Hello]",
				spellcheck: false,
				rows: 8,
				value: selected_field.value.typst || "",
				onInput: (e) => (selected_field.value.typst = e.target.value),
			}),
			h("div", { class: "pfb-insp-hint text-muted" }, hint),
		];
	},
};
