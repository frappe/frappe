// import blocks
import Header from "#desk/frappe/views/workspace/blocks/header.js";
import Paragraph from "#desk/frappe/views/workspace/blocks/paragraph.js";
import Card from "#desk/frappe/views/workspace/blocks/card.js";
import Chart from "#desk/frappe/views/workspace/blocks/chart.js";
import Shortcut from "#desk/frappe/views/workspace/blocks/shortcut.js";
import Spacer from "#desk/frappe/views/workspace/blocks/spacer.js";
import Onboarding from "#desk/frappe/views/workspace/blocks/onboarding.js";
import QuickList from "#desk/frappe/views/workspace/blocks/quick_list.js";
import NumberCard from "#desk/frappe/views/workspace/blocks/number_card.js";
import CustomBlock from "#desk/frappe/views/workspace/blocks/custom_block.js";

// import tunes
import HeaderSize from "#desk/frappe/views/workspace/blocks/header_size.js";

frappe.provide("frappe.workspace_block");

frappe.workspace_block.blocks = {
	header: Header,
	paragraph: Paragraph,
	card: Card,
	chart: Chart,
	shortcut: Shortcut,
	spacer: Spacer,
	onboarding: Onboarding,
	quick_list: QuickList,
	number_card: NumberCard,
	custom_block: CustomBlock,
};

frappe.workspace_block.tunes = {
	header_size: HeaderSize,
};
