# @framework/ui

Shared Vue components and utilities for Frappe apps that depend on the backend. This is an extension of frappe-ui for framework specific components that all apps need. Lives at `frappe/ui` in framework and is consumed by other apps (studio, builder, hrms, …) as a local package - **never published to npm**.

Code is shipped as raw `.vue`/`.ts` source (no build step) and compiled by the consuming app's bundler, exactly like `frappe-ui`. `vue`, `vue-router` and `frappe-ui` are **peer dependencies** so the host app's single copy of each is reused — this avoids
duplicate Vue instances and mismatched router contexts.

## Consuming this package from another Frappe app

Frappe apps are independent git repos sitting side by side under the bench `apps/`
folder, so the package is linked by **relative path** using yarn's `link:` protocol
(a symlink — not `file:`, not a registry install). Three small changes in the
consuming frontend:

### 1. Declare the dependency — `package.json`

```jsonc
{
  "dependencies": {
    "@framework/ui": "link:../../frappe/ui"
  }
}
```

The path is relative to the file's own directory. From `studio/frontend` that is
`../../frappe/ui`; adjust the `../` depth for your app. Then:

```bash
yarn install   # creates node_modules/framework/ui -> ../../frappe/ui
```

### 2. Resolve the import for TypeScript — `tsconfig.json`

`moduleResolution: node` does not read the package `exports` map, so map the specifier
to source (relative to `baseUrl`):

```jsonc
"paths": {
  "@framework/ui": ["../../frappe/ui/src/index.ts"],
  "@framework/ui/island": ["../../frappe/ui/island/index.js"],
  "@framework/ui/*": ["../../frappe/ui/src/*"]
}
```

The `paths` key must match the package name `@framework/ui` (also the key under
`dependencies`) so the specifier resolves the same way in TypeScript and the bundler.

The wildcard maps a subpath into `src/`, which is where every component lives. The mount
contract does not, so it needs the entry above it. `moduleResolution: bundler` reads the
`exports` map and needs neither.

The host app must already provide the peers (`vue`, `vue-router`, `frappe-ui`) — every
Frappe frontend does.

### 3. Add the bundled Vite plugin — `vite.config.js`

```js
import frameworkUI from "@framework/ui/vite";

export default defineConfig({
  plugins: [frameworkUI()], // pass { dedupe: [...] } to add app-specific singletons
});
```

The plugin does two things, both consequences of raw source compiled in place by the
host bundler:

- **Dedupes shared singletons.** Bare imports of `vue`, `vue-router`, `frappe-ui`,
  `reka-ui` and `dompurify` resolve by realpath into a _second_ copy unless deduped —
  breaking provide/inject context (reka-ui especially) and doubling Vue.
- **Resolves this package's own dependencies against the host app.** `leaflet`,
  `cropperjs` and the rest are declared in this package's `package.json`, but a bench
  installs `node_modules` beside the host frontend and never beside the frappe repo,
  so walking up from this package's realpath finds nothing. The plugin re-runs the
  host's resolver for bare specifiers Vite could not resolve itself.

## Usage

```vue
<script setup lang="ts">
import { Link } from "@framework/ui";
</script>

<template>
  <Link doctype="User" v-model="owner" />
</template>
```

Subpaths work too (via the `./*` export), e.g. `import { FormLayout } from '@framework/ui/FormLayout'`.

### Flow's chat — `@framework/ui/FlowChat`

A frappe-ui app shows Flow's chat on one of its pages by compiling it into its own Vue tree. The chat shows the conversation only, on the app's theme, dialogs and toasts; the app keeps its sidebar, header and address. Desk, and an app that must work without frappe, use the launcher's island instead.

```vue
<script setup>
import { FlowChat } from "@framework/ui/FlowChat";
</script>

<template>
  <!-- path: the chat's route, such as /s/<session>; asked: the chat the page asked for -->
  <FlowChat
    :path="path"
    :asked="session"
    @navigate="(to) => (path = to)"
    @title="(title) => (header.title = title)"
    @actions="(actions) => (header.actions = actions)"
  />
</template>
```

It needs, beyond the steps above:

- `frameworkUI()` in the Vite config. It resolves the chat's imports against the app, as it does this package's own.
- Flow's packages, which are optional peers of this package: `@lobehub/icons-static-svg`, `highlight.js` 11, `socket.io-client`, and `@codemirror/lang-json`, `@codemirror/lang-python` and `@codemirror/lint`.
- Tailwind's `content` to cover the chat's source: `../../frappe/flow/frontend/src/**/*.{vue,js}` and `../../frappe/flow/harness/ui/core/src/**/*.{vue,js}`.

While the chat is on the page, the launcher's panel stays closed, and Cmd/Ctrl+I, `data-flow-toggle` and `window.flow.open({ session })` go to this chat.

### Ask users to reload after an update — `watchForAppUpdate`

A tab that stays open while the site is updated keeps running the old build. `watchForAppUpdate` shows a toast with a Reload button when that happens. Call it once, where the app connects its socket:

```js
import { watchForAppUpdate } from "@framework/ui";

const stop = watchForAppUpdate(socket, {
  title: __("CRM has been updated"),
  bootVersion: window._version_number,
});
```

The toast shows on Frappe's `version-update` event, and when the server's build differs from `bootVersion` after a socket reconnect or a failed import. Without `bootVersion`, only the event shows it. Pages built on Frappe's `base.html` or `desk.html` already set `window._version_number`. Any other page passes `frappe.utils.get_build_version()` from its context. It does nothing on the Vite dev server. The app needs frappe-ui's `<ToastProvider />` or `<FrappeUIProvider>`.

## Desk islands

An **island** is a Vue UI unit. An app builds it, and a host mounts it in a shadow root. The app owns the bundle. The island carries its own Vue, its own frappe-ui and everything else it imports, so the page needs nothing loaded before the island. Framework owns one **seam**, the contract between a host and the app: a name, a URL and a `mount(el, context)` export. See [the decisions](island/decisions/).

The pieces:

| Piece | Where |
| --- | --- |
| `mountVueIsland`, the mount contract | `@framework/ui/island` |
| `buildIslands`, the build preset | `@framework/ui/vite/island` |
| `mountIsland`, the host loop | `@framework/ui/island/host` |
| `frappe.ui.mount_island`, the desk loader | framework |
| `<Island>`, the Vue host | `@framework/ui/island/Island.vue` |

The desk loader and `<Island>` wrap the one host loop. They differ only in how they resolve a name. See [decision 0008](island/decisions/0008-one-host-loop-two-hosts.md).

### 1. Write an entry — `@framework/ui/island`

```js
// apps/insights/frontend/src/islands/dashboard.js
import { mountVueIsland } from "@framework/ui/island";
import Dashboard from "./Dashboard.vue";

export const mount = (el, context) =>
  mountVueIsland(el, { ...context, component: Dashboard });
```

`mountVueIsland` opens the shadow root, adopts the app's stylesheet, mirrors the host theme, gives frappe-ui's overlays a portal target inside the root, and returns the handle. Pass `configure(app)` to register plugins and global components. Pass `routes` if the island needs navigation of its own; they run on a memory history, or on the `history` you pass, such as a web history for an island that fills its page.

Inside a component, `useHost()` returns the host context: `locale`, `timezone`, `user`, `theme`, `navigate`. Every field is optional, so a component still renders in a unit test.

### 2. Build it — `@framework/ui/vite/island`

```js
// apps/insights/frontend/build-islands.mjs
import { buildIslands } from "@framework/ui/vite/island";

await buildIslands({
  app: "insights",
  root: import.meta.dirname,
  entries: {
    "insights.chart": "src/islands/chart.ts",
    "insights.dashboard": "src/islands/dashboard.ts",
  },
  production: process.argv.includes("--production"),
  watch: process.argv.includes("--watch"),
});
```

One build takes all of an app's entries, so Rollup shares chunks between them. Output lands in `sites/assets/<app>/dist/island/`. Each entry registers `<name>.island.js` and `<name>.island.css` in `assets.json`, and that is what registers the island: the entry name is the island's name. Names share one namespace with every other app on the bench, so prefix them with the app. Two builds writing one key is an error the build reports. See [decision 0014](island/decisions/0014-assets-json-is-the-island-registry.md).

The build runs on the app's own Vite, `@vitejs/plugin-vue`, Tailwind, autoprefixer, TypeScript and frappe-ui. All six are peer dependencies of this package. See [decision 0005](island/decisions/0005-the-preset-resolves-its-tooling-from-the-app.md).

### 3. Mount it — `frappe.ui.mount_island`

Desk mounts the island by name:

```js
const island = frappe.ui.mount_island("insights.dashboard", el, {
  dashboard: "sales",
  onTitle: (title) => frappe.utils.set_title(title),
});
island.update({ filters });
```

The third argument is the island's props object. The header of `island/host.js` defines its shape and the handle. See [decision 0009](island/decisions/0009-an-island-takes-vues-props-object.md).

### Hosting an island from a Vue app

A frappe-ui app hosts the same island with `<Island>`:

```vue
<script setup>
import Island from "@framework/ui/island/Island.vue";
</script>

<template>
  <Island
    name="insights.dashboard"
    :dashboard="dashboard"
    :context="{ user, locale, navigate }"
    @title="title = $event"
    @actions="actions = $event"
    @navigate="router.push($event)"
  />
</template>
```

`name` is the island's name. The component resolves it through `frappe.utils.island.get_island_assets`, which also finds Studio apps published as islands under `frappe.studio.<app_name>`. See [decision 0019](island/decisions/0019-resolve-studio-islands-on-demand.md). Every attribute but `name` and `context` is the island's props object. A change to it updates the island in place. `class` and `style` stay on the host element. `context` is what `useHost()` returns inside the island. The mount contract adds `theme` to it. `@error` fires with the `Error` when a load fails, and the component then renders nothing.

The component imports Vue and nothing else, so an app on an older frappe-ui can still host an island.

### What a page island reports

A page island fills a page. It draws no page header. It reports two things, and each host sets its own **chrome** from them. Chrome is the page title and the page menu around the island.

- `title`, a `string` or `null`.
- `actions`, an `Action[]`. An `Action` is `{ label, icon? }` plus either an `onClick` or an `href`.

An `onClick` runs in the island. An `href` is a URL to a page outside the host app. The host decides what a link out of the app does. Desk opens it in a new tab.

Both are plain events. A Vue host binds `@title` and `@actions`. A desk caller passes `onTitle` and `onActions`. An island that fills less than a page reports neither. See [decision 0010](island/decisions/0010-a-page-island-reports-title-and-actions.md).

### A desk page drawn by an island

The steps above are what an app does to put an island on a page it wrote itself. A desk **route** drawn by an island needs none of them. Set a `Page` to type **Frappe UI** and desk does the rest: it builds the page, mounts the island, and sets the head from what the island reports. There is no entry list and no frontend to set up. See [decision 0012](island/decisions/0012-a-desk-page-can-be-an-island.md).

Saving the Page writes the starter beside its json, in place of the page script every other type gets:

```
insights/insights/insights/page/sales_dashboard/
├── sales_dashboard.json          type: "Frappe UI"
├── sales_dashboard.island.js     the entry, already written
└── sales_dashboard.vue           the component, yours to edit
```

Then `bench build`, and `/app/sales-dashboard` is the page. `bench watch` rebuilds on save and re-mounts the island in place, with no reload.

The component receives the part of the URL below the page, and reports its chrome:

```vue
<script setup>
defineProps({ route: Array, query: Object });
const emit = defineEmits(["title", "actions"]);
</script>
```

`route` is the segments after the page name and `query` its parameters. Both update in place, so a route change re-renders the component instead of re-mounting the island. `useHost()` works as it does in any island.

The island is named `<app>.page.<page name>`, derived from the Page on both sides, so `<Island name="insights.page.sales-dashboard">` hosts the same page inside a frappe-ui app.

**What a page island may import.** Framework builds these, one build per app into `sites/assets/<app>/dist/island/pages/`, rooted at `apps/frappe/island-toolchain/`. So a page island compiles against `frappe-ui`, `@framework/ui`, `vue` and what those bring, and nothing of the app's own. See [decision 0013](island/decisions/0013-framework-builds-page-islands.md) and [decision 0018](island/decisions/0018-each-app-builds-its-page-islands.md).

**A page the app draws itself.** A page that needs the app's own components names one of the app's islands instead, in the Page's `island` field:

```json
{ "doctype": "Page", "name": "insights-dashboard", "type": "Frappe UI", "island": "insights.dashboard" }
```

Framework then builds nothing for the page and scaffolds nothing beside its json, so the page needs no folder and need not be Standard. Desk mounts the named island and the page keeps everything the type gives it: the mount, the unmount, the route race, `route` and `query` as props, and the head. The island is the app's own, so it takes its content from props and not from the desk route.

**Framework's own islands.** Desk draws its charts with `frappe.chart`, an island framework builds from a fixed table in `ui/vite/island/framework.js`, on the same toolchain, into `dist/island/`. `bench build` runs that build on every bench, and its failure fails the command. See [decision 0015](island/decisions/0015-framework-builds-its-own-islands.md). Apps draw with `frappe.ui.chart(el, config)`. `frappe.Chart`, `frappe.utils.make_chart` and `frappe.ui.RealtimeChart` are deprecated, see [decision 0016](island/decisions/0016-desk-charts-are-frappe-ui-charts.md).

**The toolchain installs itself.** The first build on a bench runs `yarn install` in `apps/frappe/island-toolchain/`. If the install fails, `bench build` fails and names the command to run by hand.

### CSS

The app ships one stylesheet for all its islands. Tailwind scans the modules the bundle is built from, so there is no `content` option. Under `watch` every rebuild scans again, so a newly imported file is in the next stylesheet. See [decision 0003](island/decisions/0003-tailwind-scans-the-module-list-not-a-glob.md) and [decision 0004](island/decisions/0004-an-app-ships-one-island-stylesheet.md).

Pass `tailwindPlugins` for the app's own Tailwind plugins, by module specifier. Without them, the app's `@container` variants compile to nothing.

### Overlays

Apply the reka-ui patch this package ships. Without it, a popover opened over a dialog closes the dialog under it:

```jsonc
"postinstall": "patch-package && patch-package --patch-dir node_modules/@framework/ui/patches"
```

See [decision 0007](island/decisions/0007-reka-ui-is-patched-to-read-the-shadow-root.md).

Overlays render in the browser's top layer, above the host's chrome whatever stacking context the island sits in. The mount target must be in the document, and the browser needs the popover API: Safari 17, Chrome 114.

### Icons

`~icons/lucide/<name>` works, through frappe-ui's resolver.

### Budget

`budget` sets the JS plus CSS bytes one island may load: its entry chunk, the chunks it statically imports, and the app's stylesheet. An island over the budget makes the build **warn**. The default is a backstop, not a target. `DEFAULT_BUDGET` in `vite/island/index.js` records the measurements behind it. Pin `budget` to your own first clean build plus slack. `forbiddenImports` names an import that fails the build.

### Watch

`watch: true` rebuilds into the same place and registers again. A rebuild does not fire frappe's `hot_update` yet. See the TODO in `vite/island/assets.js`.

`node ui/vite/island/tests/verify.mjs <app-frontend>` builds a fixture app's islands and reads the output back. Name any frontend where `yarn install` ran. The fixture borrows its tooling.

## Adding to the package

1. Create the component/utility under `src/`.
2. Re-export it from [`src/index.ts`](src/index.ts) (`export { Foo } from './components/Foo'`).

## Notes & troubleshooting

- **"Failed to resolve import '@framework/ui'"** after a rename or fresh link: re-run
  `yarn install` and restart the dev server so the new symlink enters Vite's module graph.
  Also confirm the import specifier matches the package name `@framework/ui`.
- **A build that fails on an asset import** from one of this package's own dependencies
  (e.g. leaflet's marker images) while the dev server passes: the host app is missing the
  plugin from step 3, and only a stray `apps/frappe/ui/node_modules` was hiding it. Vite
  keeps a project-root resolution fallback for JS but not for `css` and `?url` asset
  imports, so those are the first to break on a fresh setup.
- **`vue`/`vue-router`/`frappe-ui` imports inside this package** are resolved by the host
  app (peers + `resolve.dedupe`), so the package cannot be built or type-checked in
  isolation — work on it from within a consuming app.
