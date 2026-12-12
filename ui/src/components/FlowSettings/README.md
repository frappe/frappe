# FlowSettings

Flow's settings screens: General, Models (with the provider setup), Agents, Skills, Tools,
Triggers, Knowledge and Memories. Each one lists, opens and saves its records through Frappe's
own methods (`frappe.client.*`, `frappe.desk.search.search_link`) and Flow's API
(`frappe.flow.api.api.*`), so any app can show them.

## Usage

```vue
<script setup lang="ts">
import { ref } from "vue";
import { FlowSettingsPanel } from "@framework/ui/FlowSettings";

const unsaved = ref(false);
</script>

<template>
  <FlowSettingsPanel panel="models" v-model:dirty="unsaved" />
</template>
```

- **`panel`**: `general`, `models`, `agents`, `skills`, `tools`, `triggers`, `knowledge`,
  `memories` or `advanced`. `advanced` draws nothing yet.
- **`title`**: replaces the panel's heading, such as "AI agents" for `agents`.
- **`dirty`**: true while a record's form in the panel has unsaved changes, false after a save,
  after leaving the form, and when the panel unmounts. The host uses it to guard its own
  navigation, such as closing its settings dialog.
- A panel shows only what the user may do. With no host, the panel loads Flow's `boot` once, for
  all panels, to learn the user's permissions, user and file types. The host hides a tab the user
  may not read.

## Host

/flow provides its page object under `FLOW_SETTINGS_HOST` (`FlowSettingsHost`):

- `can`, `state.boot`: permissions and boot data, as Flow's `boot` returns them.
- `changed(doctype)`, `renamed(doctype, from, to)`: a record was saved, deleted or renamed, so
  the chat can refresh.
- `takeNewRecord(key)`: open that panel on a blank record ("Add a skill" from the chat).
- `prefs`, `setPref(key, value)`: the chat's preferences, for "Show each step separately".
- `ownsWindow`: the settings' page has the window to itself, so General shows the theme.
- `isPageKey(event, el)`: the key belongs to the page around the settings (the Cmd+I panel, or
  an app's page), so Cmd+S stays with that page.

An app provides nothing. Then `changed`, `renamed` and `takeNewRecord` do nothing, "Show each
step separately" saves through `frappe.flow.api.api.set_prefs`, and General leaves out the theme,
which the app owns.

The panel fills its container: a heading, a scrolling body and, on a form, a footer with Save.
Mount it in a container with a height, such as a settings dialog's content pane. Its toasts and
confirms render through frappe-ui's `toast` and `dialog`, so the app must mount
`FrappeUIProvider`. The code editor (CodeMirror) and the provider setup load on first use.
