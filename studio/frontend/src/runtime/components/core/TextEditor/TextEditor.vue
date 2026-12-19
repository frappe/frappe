<template>
	<Editor
		:model-value="content"
		:extensions="extensions"
		:placeholder="placeholder"
		:editable="editable"
		:autofocus="autofocus"
		:upload-function="upload"
		@change="(value) => emit('change', value as string)"
		@focus="(event) => emit('focus', event)"
		@blur="(event) => emit('blur', event)"
	>
		<template #default="{ editor }">
			<div class="relative w-full" v-bind="$attrs">
				<EditorBubbleMenu v-if="bubbleMenu" :items="commentToolbar" />
				<EditorFixedMenu
					v-if="fixedMenu"
					class="w-full overflow-x-auto rounded-t-6 border border-outline-elevation-2"
					:items="fixedMenuItems"
				/>
				<EditorTableMenu />
				<slot name="top" :editor="editor" />
				<EditorContent :class="editorClass" />
				<slot name="bottom" :editor="editor" />
			</div>
		</template>
	</Editor>
</template>

<script setup lang="ts">
import { upload } from "frappe-ui"
import {
	AlignCenter,
	AlignLeft,
	AlignRight,
	Blockquote,
	Bold,
	BulletList,
	Editor,
	EditorBubbleMenu,
	EditorContent,
	EditorFixedMenu,
	EditorTableMenu,
	FontColor,
	H2,
	H3,
	HorizontalRule,
	InlineCode,
	InsertImage,
	InsertLink,
	InsertTable,
	InsertVideo,
	Italic,
	OrderedList,
	Paragraph,
	Redo,
	RichTextKit,
	Separator,
	Strike,
	Undo,
	commentToolbar,
} from "frappe-ui/editor"
import type { TextEditorEmits, TextEditorProps } from "./types"

defineOptions({ inheritAttrs: false })

withDefaults(defineProps<TextEditorProps>(), {
	content: null,
	editorClass: "prose-sm",
	editable: true,
	bubbleMenu: false,
	fixedMenu: false,
})
const emit = defineEmits<TextEditorEmits>()

const extensions = [RichTextKit]
const fixedMenuItems = [
	Paragraph,
	H2,
	H3,
	Separator,
	Bold,
	Italic,
	Strike,
	FontColor,
	InsertLink,
	Separator,
	BulletList,
	OrderedList,
	Separator,
	AlignLeft,
	AlignCenter,
	AlignRight,
	Separator,
	InsertImage,
	InsertVideo,
	Blockquote,
	InlineCode,
	HorizontalRule,
	InsertTable,
	Separator,
	Undo,
	Redo,
]
</script>
