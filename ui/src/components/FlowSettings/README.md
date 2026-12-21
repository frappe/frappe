# FlowSettings

Flow's settings screens: General, Models (with the provider setup), Agents, Skills, Tools,
Triggers, Knowledge and Memories. Each one lists, opens and saves its records through Frappe's
own methods (`frappe.client.*`, `frappe.desk.search.search_link`) and Flow's API
(`frappe.flow.api.api.*`), so any app can show them.

## Install

The host app must install these packages. `@framework/ui` lists them as optional peers, so a
package manager does not add them:

- `@lobehub/icons-static-svg`: the provider logos on Models.
- `@codemirror/lang-json`, `@codemirror/lang-python`, `@codemirror/lint`: the code fields of a model,
  tool, trigger or knowledge source.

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
  `memories` or `advanced`. `advanced` is one page for what an app leaves out of its own
  settings: Skills, Tools, Triggers, Memories and General, as tabs under one heading. A tab for a
  doctype the user cannot read is hidden. General always shows.
- **`title`**: replaces the panel's heading, such as "AI agents" for `agents`.
- **`app`**: the app's name, such as `helpdesk`, or a list of names with the host's own first. The
  lists of Agents, Skills and Triggers (also inside `advanced`) then show only those apps' records
  and the records with no app, and a record made there belongs to the first app. Other apps' records
  stay hidden. The other panels, and the pickers inside a record, ignore it, so an app can pass the
  same `app` to every panel. /flow leaves it out, lists everything, and makes records with no app.
  It is a view filter, not a permission: the hidden records stay readable through /flow and the
  API.
- **`dirty`**: true while a record's form in the panel has unsaved changes, false after a save,
  after leaving the form, and when the panel unmounts. The host uses it to guard its own
  navigation, such as closing its settings dialog.
- A panel shows only what the user may do. With no host, the panel loads Flow's `boot` once, for
  all panels, to learn the user's permissions, user and file types. It loads `boot` again after a
  save or delete of a Flow Model, Agent, Provider, Tool or Settings, as /flow does. The host hides a tab
  the user may not read.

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
A list's Enabled switch, a model's switch and a provider's Turn off ask once before they turn a
record off, and save at once when they turn one on.
