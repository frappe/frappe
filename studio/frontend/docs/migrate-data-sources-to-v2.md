# Migrating data sources to version 2

A page's data sources are Frappe UI objects. The app setting **Data Source
Version** selects which objects its pages get:

| Data source | v1 | v2 |
| --- | --- | --- |
| Document List | `createListResource` | `useList` |
| Document | `createDocumentResource` | `useDoc` |
| API Resource | `createResource` | `useCall` |

The v1 objects call the `frappe.client` methods, which Frappe removes in version
18. Move each app to v2 before you upgrade to version 18.

Site migration sets every app that exists to v1, so its pages work as before. An
exported app without `data_source_version` in its app JSON also runs as v1. A
new app starts on v2.

## Move an app to v2

1. Change the scripts and bindings that use a member from the tables below.
2. Set **Data Source Version** to v2 in the app's settings. In an exported app,
   this writes `"data_source_version": "v2"` to the app JSON.
3. Build an exported app again with `bench build-studio-app <app-name>`. A build
   from before this release always uses v1.
4. Check every page, its actions and the browser console.

### All data sources

| v1 | v2 |
| --- | --- |
| `submit(params, { onSuccess, onError })` | `await submit(params)` in `try` and `catch` |
| `error.messages[0]` | `error.message`, and `error.title` for a server error |
| `update({ filters })`, `update({ params })` | Bind the value with `{{ }}` in the filters or params. The data source loads again when the value changes. |

### Document List

| v1 | v2 |
| --- | --- |
| `list.loading`, `list.fetched` | `loading`, `isFinished` |
| `delete.submit(name)` | `delete.submit({ name })` |
| `runDocMethod.submit({ method, name })` | `useDoctype(doctype).runDocMethod.submit({ name, method, params })` in the page script |
| `setValue`, then `runDocMethod` with `submit` | `setValue.submit({ name, docstatus: 1 })` |
| `insert.submit(values)` loads the list again | Without **Auto fetch**, call `reload()` after the insert. |
| `reload()` after `next()` loads all the loaded rows again | `reload()` and a changed filter add rows to the loaded ones. Do not use `next()` on a list that reloads or has bound filters. |
| A transform can return any value | Return an array. Another value is ignored. |
| A `like` value is sent as saved | A value without `%` gets `%` on both sides. |
| Filters go in the request body | Filters go in the URL. Keep them short: an `in` filter with hundreds of names can exceed the URL limit. |

### Document

| v1 | v2 |
| --- | --- |
| `save.submit()` | `setValue.submit(values)` |
| `setValueDebounced.submit(values)` | `setValue.submit(values)` with your own debounce |
| `get.loading` | `loading` |
| A whitelisted method needs read permission | It needs write permission. |
| A whitelisted method can have any name | A name that the object already has, such as `reload` or `delete`, stops the page. Call that method with `useCall` in the page script. |
| Filters can find a Single DocType | Set the document name to the DocType name. |
| A name can contain `#`, `?` or `%` | Keep such a document on v1. The name is not encoded in the URL, so a request for `test#2` goes to the document `test`, also for `setValue` and `delete`. |

### API Resource

| v1 | v2 |
| --- | --- |
| `fetch(params)`, `reload(params)` | `submit(params)`. `fetch()` and `reload()` ignore arguments. |
| `fetched` | `isFinished` |
| The response is in `message` | The response must be in `data`, as in API v2. Studio changes a method path and an `/api/method/...` URL to `/api/v2/method/...`, and sends any other URL as saved. |
