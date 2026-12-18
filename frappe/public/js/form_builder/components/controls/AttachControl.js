import { h } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["df"],
	setup(props, { slots }) {
		return () =>
			preview(
				props.df,
				slots,
				h("button", { class: "btn btn-sm btn-default" }, __("Attach"))
			);
	},
};
