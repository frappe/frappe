import { h } from "vue"

// A native element by its tag name. `<component :is="'button'">` looks the name up in the app's
// components first, so in an app that registers `Button` for all its pages it draws that
// component, with that component's look, in place of the element.
export default function NativeTag(props, { attrs, slots }) {
	return h(props.tag, attrs, slots.default?.())
}

NativeTag.props = { tag: { type: String, required: true } }
