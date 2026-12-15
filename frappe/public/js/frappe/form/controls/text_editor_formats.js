import Quill from "quill";
import ImageResize from "./text_editor_image_resize";
import MagicUrl from "quill-magic-url";
import Mention from "./quill-mention/quill.mention";

Quill.register("modules/imageResize", ImageResize);
Quill.register("modules/magicUrl", MagicUrl);
const CodeBlockContainer = Quill.import("formats/code-block-container");
CodeBlockContainer.tagName = "PRE";
Quill.register(CodeBlockContainer, true);
const Embed = Quill.import("blots/embed");

class BreakBlot extends Embed {}
BreakBlot.blotName = "Break";
BreakBlot.tagName = "br";

Quill.register(BreakBlot);

// toolbar icons: swap Quill's stock SVGs for the app's lucide set (the same
// glyphs frappe-ui's TextEditor uses). Display-only — Quill still binds every
// handler through the ql-* classes, and app-supplied toolbars get them too.
const quill_icons = Quill.import("ui/icons");
const toolbar_icon = (name) => frappe.utils.icon(name, "sm", "", "", "", true);
Object.assign(quill_icons, {
	bold: toolbar_icon("bold"),
	italic: toolbar_icon("italic"),
	underline: toolbar_icon("underline"),
	strike: toolbar_icon("strikethrough"),
	blockquote: toolbar_icon("quote"),
	"code-block": toolbar_icon("code"),
	code: toolbar_icon("code"),
	link: toolbar_icon("link-2"),
	image: toolbar_icon("image-plus"),
	video: toolbar_icon("video"),
	clean: toolbar_icon("eraser"),
	color: toolbar_icon("paint-bucket"),
	background: toolbar_icon("highlighter"),
	formula: toolbar_icon("sigma"),
	table: toolbar_icon("table-properties"),
});
Object.assign(quill_icons.list, {
	ordered: toolbar_icon("list-ordered"),
	bullet: toolbar_icon("list"),
	check: toolbar_icon("list-check"),
});
Object.assign(quill_icons.indent, {
	"+1": toolbar_icon("list-indent-increase"),
	"-1": toolbar_icon("list-indent-decrease"),
});
Object.assign(quill_icons.direction, {
	"": toolbar_icon("pilcrow-right"),
	rtl: toolbar_icon("pilcrow-left"),
});
Object.assign(quill_icons.align, {
	"": toolbar_icon("text-align-start"),
	center: toolbar_icon("text-align-center"),
	right: toolbar_icon("text-align-end"),
	justify: toolbar_icon("text-align-justify"),
});
Object.assign(quill_icons.script, {
	sub: toolbar_icon("subscript"),
	super: toolbar_icon("superscript"),
});
for (let level = 1; level <= 6; level++) {
	quill_icons.header[String(level)] = toolbar_icon(`heading-${level}`);
}

// font size
let font_sizes = [
	false,
	"8px",
	"9px",
	"10px",
	"11px",
	"12px",
	"13px",
	"14px",
	"15px",
	"16px",
	"18px",
	"20px",
	"22px",
	"24px",
	"32px",
	"36px",
	"40px",
	"48px",
	"54px",
	"64px",
	"96px",
	"128px",
];
const Size = Quill.import("attributors/style/size");
Size.whitelist = font_sizes;
Quill.register(Size, true);

// table
const Table = Quill.import("formats/table-container");
const superCreate = Table.create.bind(Table);
Table.create = (value) => {
	const node = superCreate(value);
	node.classList.add("table");
	node.classList.add("table-bordered");
	return node;
};

Quill.register(Table, true);

// link without href
var Link = Quill.import("formats/link");
var Image = Quill.import("formats/image");

class MyImage extends Image {
	static create(value) {
		let node = super.create(value);
		let attrs = ["style", "align", "src"];
		attrs.forEach((a) => {
			if (value[a]) node.setAttribute(a, value[a]);
		});
		return node;
	}
	static value(node) {
		return {
			align: node.align,
			style: node.style.cssText,
			// node.src is the resolved (always-absolute) property; getAttribute returns the
			// attribute as written. Using node.src here bakes the current site's host into the
			// image src on every paste/drag-drop/resize (any Quill value->create round trip),
			// turning a relative /private/files/... URL permanently into an absolute one.
			src: node.getAttribute("src"),
		};
	}
}

Quill.register(MyImage, true);
class MyLink extends Link {
	static create(value) {
		let node = super.create(value);
		value = this.sanitize(value);
		node.setAttribute("href", value);
		if (value.startsWith("/") || value.indexOf(window.location.host)) {
			// no href if internal link
			node.removeAttribute("target");
		}
		return node;
	}
}

Quill.register(MyLink, true);

// image uploader
const Uploader = Quill.import("modules/uploader");
Uploader.DEFAULTS.mimetypes.push("image/gif", "image/webp");

// inline style
const BackgroundStyle = Quill.import("attributors/style/background");
const ColorStyle = Quill.import("attributors/style/color");
const FontStyle = Quill.import("attributors/style/font");
const AlignStyle = Quill.import("attributors/style/align");
const DirectionStyle = Quill.import("attributors/style/direction");
Quill.register(BackgroundStyle, true);
Quill.register(ColorStyle, true);
Quill.register(FontStyle, true);
Quill.register(AlignStyle, true);
Quill.register(DirectionStyle, true);

// direction class
const DirectionClass = Quill.import("attributors/class/direction");
Quill.register(DirectionClass, true);

// replace font tag with span
const Inline = Quill.import("blots/inline");

class CustomColor extends Inline {
	constructor(domNode, value) {
		super(domNode, value);
		this.domNode.style.color = this.domNode.color;
		domNode.outerHTML = this.domNode.outerHTML
			.replace(/<font/g, "<span")
			.replace(/<\/font>/g, "</span>");
	}
}

CustomColor.blotName = "customColor";
CustomColor.tagName = "font";

Quill.register(CustomColor, true);

Quill.register("modules/mention", Mention, true);

frappe.Quill = Quill;
