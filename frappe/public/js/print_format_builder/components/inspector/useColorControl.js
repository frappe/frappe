const HEX_COLOR = /^#[0-9a-f]{6}$/i;

function to_hex(text) {
	if (HEX_COLOR.test(text)) return text;
	const context = document.createElement("canvas").getContext("2d");
	const [on_black, on_white] = ["#000000", "#ffffff"].map((start) => {
		context.fillStyle = start;
		context.fillStyle = text;
		return context.fillStyle;
	});
	return on_black === on_white && HEX_COLOR.test(on_black) ? on_black : null;
}

export function show_color(control, value) {
	control.set_input((value && to_hex(value)) || value || "");
}

export function mountColorControl(
	host,
	{ value = "", placeholder = "", fieldname = "color", onChange, onRefuse }
) {
	if (!host) return null;
	host.innerHTML = "";
	const control = frappe.ui.form.make_control({
		parent: host,
		df: {
			fieldtype: "Color",
			fieldname,
			placeholder,
			change() {
				onChange(control.get_value() || "");
			},
		},
		render_input: true,
		only_input: true,
	});
	// ControlData re-validates on every `input` event and wipes a partially
	// typed hex code before it's finished, so an unfinished colour waits here
	// until the box is left.
	control.change = (e) => {
		const text = (control.get_value() || "").trim();
		const color = text && to_hex(text);
		if (e.type === "input") {
			if (color === text) onChange(text);
		} else if (color === null) {
			onRefuse(text);
		} else {
			control.set_input(color);
			onChange(color);
		}
	};
	show_color(control, value);
	control.picker?.color_picker_wrapper?.addEventListener("click", (e) => {
		if (e.target.closest(".swatch")) control.popover?.close();
	});
	return control;
}
