import { field_menu } from "./field_menu.js";
import { h, withDirectives, vModelText, computed, ref, nextTick, watch } from "vue";

export default {
	name: "TemplateInput",
	props: {
		modelValue: { type: Array, required: true },
		fields: { type: Array, default: () => [] },
	},
	setup(props) {
		const row = ref(null);
		const slash = ref(null);
		function focus_last(e) {
			if (e.target === row.value)
				row.value.querySelector(".pfb-tpl-text:last-of-type")?.focus();
		}

		function build_normalized(src) {
			const out = [];
			if (!src.length || src[0].t !== "s") out.push({ t: "s", v: "" });
			src.forEach((tok, i) => {
				out.push(tok);
				if (tok.t === "f" && (!src[i + 1] || src[i + 1].t === "f"))
					out.push({ t: "s", v: "" });
			});
			if (out[out.length - 1].t !== "s") out.push({ t: "s", v: "" });
			return out;
		}

		const display = ref(build_normalized(props.modelValue));
		watch(
			() => props.modelValue,
			(v) => (display.value = build_normalized(v))
		);

		function commit() {
			props.modelValue.splice(0, props.modelValue.length, ...display.value);
		}

		let only_empty_text = computed(
			() => display.value.length === 1 && display.value[0].t === "s" && !display.value[0].v
		);

		function field_label(fieldname) {
			return props.fields.find((f) => f.value === fieldname)?.label || fieldname;
		}

		let slash_matches = computed(() => {
			if (!slash.value) return [];
			const q = slash.value.query.toLowerCase();
			return props.fields.filter(
				(f) => !q || f.label.toLowerCase().includes(q) || f.value.toLowerCase().includes(q)
			);
		});

		function on_input(e, i) {
			const value = e.target.value;
			const caret = e.target.selectionStart;
			if (slash.value && slash.value.i === i && value[slash.value.start] === "/") {
				slash.value.query = value.slice(slash.value.start + 1, caret);
				slash.value.highlight = 0;
			} else if (props.fields.length && value[caret - 1] === "/") {
				slash.value = { i, start: caret - 1, query: "", highlight: 0 };
			} else {
				slash.value = null;
			}
			commit();
		}

		function close_slash() {
			slash.value = null;
		}

		function pick(f) {
			if (!slash.value) return;
			const { i, start, query } = slash.value;
			const text = display.value[i].v;
			const pos = display.value.slice(0, i).filter((t) => t.t === "s").length;
			display.value.splice(
				i,
				1,
				{ t: "s", v: text.slice(0, start) },
				{ t: "f", v: f.value },
				{ t: "s", v: text.slice(start + 1 + query.length) }
			);
			display.value = build_normalized(display.value);
			slash.value = null;
			commit();
			focus_slot(pos + 1, 0);
		}

		function on_key(e, i) {
			if (slash.value) {
				const n = slash_matches.value.length;
				if (e.key === "ArrowDown" && n) {
					e.preventDefault();
					slash.value.highlight = (slash.value.highlight + 1) % n;
					return;
				}
				if (e.key === "ArrowUp" && n) {
					e.preventDefault();
					slash.value.highlight = (slash.value.highlight - 1 + n) % n;
					return;
				}
				if (e.key === "Enter" && n) {
					e.preventDefault();
					pick(slash_matches.value[slash.value.highlight]);
					return;
				}
				if (e.key === "Escape") {
					e.preventDefault();
					slash.value = null;
					return;
				}
			}
			const inputs = [...row.value.querySelectorAll(".pfb-tpl-text")];
			const pos = inputs.indexOf(e.target);
			const collapsed = e.target.selectionStart === e.target.selectionEnd;
			const at_start = collapsed && e.target.selectionStart === 0;
			const at_end = collapsed && e.target.selectionStart === e.target.value.length;

			if (e.key === "ArrowRight" && at_end && inputs[pos + 1]) {
				e.preventDefault();
				inputs[pos + 1].focus();
				inputs[pos + 1].setSelectionRange(0, 0);
			} else if (e.key === "ArrowLeft" && at_start && inputs[pos - 1]) {
				e.preventDefault();
				const prev = inputs[pos - 1];
				prev.focus();
				prev.setSelectionRange(prev.value.length, prev.value.length);
			} else if (e.key === "Backspace" && at_start && display.value[i - 1]?.t === "f") {
				e.preventDefault();
				const caret = display.value[i - 2]?.v.length ?? 0;
				remove(i - 1);
				focus_slot(Math.max(pos - 1, 0), caret);
			} else if (e.key === "Delete" && at_end && display.value[i + 1]?.t === "f") {
				e.preventDefault();
				const caret = e.target.value.length;
				remove(i + 1);
				focus_slot(pos, caret);
			}
		}

		function focus_slot(pos, caret) {
			nextTick(() => {
				const input = row.value?.querySelectorAll(".pfb-tpl-text")[pos];
				if (input) {
					input.focus();
					input.setSelectionRange(caret, caret);
				}
			});
		}

		function remove(i) {
			display.value.splice(i, 1);
			const a = display.value;
			for (let j = a.length - 1; j > 0; j--) {
				if (a[j].t === "s" && a[j - 1].t === "s") {
					a[j - 1].v += a[j].v;
					a.splice(j, 1);
				}
			}
			display.value = build_normalized(a);
			commit();
		}
		function render_token(tok, i) {
			if (tok.t === "f")
				return h("span", { key: i, class: "es-badge" }, [
					field_label(tok.v),
					h("span", {
						class: "es-badge__affix",
						onClick: () => remove(i),
						innerHTML: frappe.utils.icon("x", "xs"),
					}),
				]);
			const last = i === display.value.length - 1;
			return withDirectives(
				h("input", {
					key: i,
					class: ["pfb-tpl-text", { "pfb-tpl-text--fill": last }],
					type: "text",
					"onUpdate:modelValue": (v) => (tok.v = v),
					style: last ? null : { width: tok.v.length + "ch" },
					placeholder: only_empty_text.value ? __("Type text, / for a field") : "",
					onInput: (e) => on_input(e, i),
					onKeydown: (e) => on_key(e, i),
					onBlur: close_slash,
				}),
				[[vModelText, tok.v]]
			);
		}
		return () =>
			h("div", { class: "pfb-tpl" }, [
				h(
					"div",
					{ class: "table-multiselect pfb-tpl-row", ref: row, onClick: focus_last },
					display.value.map(render_token)
				),
				slash.value
					? field_menu(slash_matches.value, slash.value.highlight, pick, true)
					: null,
			]);
	},
};
