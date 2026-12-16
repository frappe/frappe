import EditorJS from "@editorjs/editorjs";
import Undo from "editorjs-undo";
import "./frappe/views/workspace/workspace_edit.js";

frappe.workspace_editor = { EditorJS, Undo };
