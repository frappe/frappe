export interface TextEditorProps {
	/** Editor content as HTML */
	content?: string | null
	placeholder?: string
	/** Classes for the content area */
	editorClass?: string
	editable?: boolean
	autofocus?: boolean
	/** Show a formatting menu over the selected text */
	bubbleMenu?: boolean
	/** Show a toolbar above the content */
	fixedMenu?: boolean
}

export interface TextEditorEmits {
	change: [content: string]
	focus: [event: FocusEvent]
	blur: [event: FocusEvent]
}
