export default function makeWebLink(Vue) {
	const { h, ref, watch } = Vue;
	return {
		emits: ["hide-web-link"],
		setup(_props, { emit, expose }) {
			let url = ref("");
			let web_link_input = ref(null);
			let error_message = ref("");

			watch(url, () => {
				error_message.value = "";
			});

			function invalid_input(error) {
				error_message.value = error;
				web_link_input.value?.focus();
			}

			expose({ url, invalid_input });
			return () =>
				h(
					"div",
					{
						class: "file-web-link",
						style: { marginBottom: error_message.value ? "0" : "0.5rem" },
					},
					[
						h(
							"a",
							{
								href: "",
								class: "text-muted text-medium",
								onClick(e) {
									e.preventDefault();
									emit("hide-web-link");
								},
							},
							__("← Back to upload files")
						),
						h("div", { class: "input-group" }, [
							h("input", {
								ref: web_link_input,
								type: "text",
								class: [
									"form-control mr-1",
									{ "is-invalid": error_message.value },
								],
								placeholder: __("Attach a web link"),
								value: url.value,
								onInput: (e) => (url.value = e.target.value),
							}),
						]),
						error_message.value &&
							h(
								"div",
								{ class: "text-small text-danger pt-1 whitespace-pre-wrap" },
								frappe.utils.html2text(error_message.value)
							),
					]
				);
		},
	};
}
