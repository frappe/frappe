# Tag

`Tag` draws one tag chip with its colour dot. `TagPicker` edits the tags of one document for one app.

```vue
<TagPicker
  v-model:open="tagsOpen"
  doctype="HD Ticket"
  :docname="ticket.name"
  app="helpdesk"
  :tags="ticket._user_tags"
  @change="ticket.reload()"
/>
```

## TagPicker

| Prop       | Type      | Notes                                                            |
| ---------- | --------- | ---------------------------------------------------------------- |
| `doctype`  | `string`  |                                                                  |
| `docname`  | `string`  | The picker reloads the tags when it changes.                     |
| `app`      | `string`  | The picker lists this app's tags. Tags added here join this app. |
| `tags`     | `string?` | The document's `_user_tags`. Left out, the picker loads it.      |
| `open`     | `boolean` | `v-model:open`, e.g. for a keyboard shortcut.                    |
| `disabled` | `boolean` |                                                                  |

- One editing session runs from open to close. The close sends one
  `frappe.desk.doctype.tag.tag.update_document_tags` call with all adds and removes,
  then emits `change` with the document's new tags.
- A failed save shows a toast and puts back the saved tags.
- Live: `update_document_tags` sends `doc_update`. Each open picker of that document then
  loads its tags again, even with a `tags` prop. An open session keeps its edits, and
  `change` fires only for this picker's own saves.
- `useTagSession` (internal) holds the tags and the session, so it is tested without a DOM.
- Typing a new name offers "Create". The user then picks a colour. A name with a comma is refused.
- Applied tags of other apps show too. When the picker closes, they join this app.
- Slot `search-suffix` sits at the end of the search box, e.g. for a shortcut hint.

## Tag

Props `label` and `color` (a Tag `color` value, Gray when empty). Slot `suffix`.

## Colours

`TAG_COLORS` maps each Tag `color` option to a literal Tailwind class. `colorToken(color)`
gives the dot class, Gray when the colour is empty or unknown.
