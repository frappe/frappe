import { h } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["df"],
	setup(props, { slots }) {
		return () => preview(props.df, slots, h("div", { class: "signature-field" }));
	},
};
