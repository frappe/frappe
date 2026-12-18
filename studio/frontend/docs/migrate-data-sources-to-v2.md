# Migrating data sources to version 2

A page's data sources are Frappe UI objects. Each Studio app has a **Data Source
Version** setting that selects which objects its pages get:

| Data source | v1 | v2 |
| --- | --- | --- |
| Document List | `createListResource` | `useList` |
| Document | `createDocumentResource` | `useDoc` |
| API Resource | `createResource` | `useCall` |

The v1 objects call the `frappe.client` methods, which Frappe removes in version
18. The v2 objects call API v2. Move each app to v2 before you upgrade to
version 18.

## Automatic changes

During site migration, every app that exists is set to v1, so its pages work as
before. An app that you create after the upgrade starts on v2.

An exported app without `data_source_version` in its app JSON also runs as v1.

## Move an app to v2

1. Change the page scripts, event scripts and bindings that use a member from
   the tables below.
2. Open the app's settings in Studio and set **Data Source Version** to v2. In
   an exported app, this writes `"data_source_version": "v2"` to the app JSON.
3. Build an exported app again with `bench build-studio-app <app-name>`. A
   production build contains the Studio runtime, and a build from before this
   release always uses v1.
4. Check every page, its actions and the browser console.

These members are the same in both versions: `data`, `doc`, `loading`, `error`,
`reload()`, `fetch()` without arguments, `next()`, `hasNextPage`,
`insert.submit(values)`, `setValue.submit({ name, ...values })` on a list, and
`setValue.submit(values)` on a document. A document's whitelisted methods stay
at `source.<method>.submit(params)`.

### All data sources

| v1 | v2 |
| --- | --- |
| `submit(params, { onSuccess, onError })` | `submit(params)` returns a promise. Use `await` with `try` and `catch`. |
| `error.messages[0]` | `error.message`, and `error.title` for an error from the server |
| `update({ filters })`, `update({ params })` | Not available. Bind the value with `{{ }}` in the data source's filters or params. The data source loads again when the value changes. |

### Document List

| v1 | v2 |
| --- | --- |
| `list.loading`, `list.fetched` | `loading`, `isFinished` |
| `delete.submit(name)` | `delete.submit({ name })` |
| `runDocMethod.submit({ method, name })` | Not available. Use `useDoctype(doctype).runDocMethod.submit({ name, method, params })` in the page script. |
| `setValue` followed by `runDocMethod` with `submit` | `setValue.submit({ name, docstatus: 1 })` saves and submits in one request. |
| A transform that returns something other than an array | The result is ignored. Return an array. |
| `reload()` after `next()` loads all the loaded rows again | `reload()` adds the last page again, so rows repeat. A changed filter adds its rows to the old ones. Do not use `next()` on a list that reloads or has bound filters. |
| `insert.submit(values)` always loads the list again | The list loads again only with **Auto fetch**. Without it, call `reload()` after the insert. |
| A `like` filter is sent as saved | A `like` value without `%` gets `%` on both sides, so `Hi` matches as `%Hi%`. |
| Filters go in the request body | Filters go in the URL. A very long filter, such as `in` with hundreds of names, can exceed the server's URL limit. |

In v2, `setValue.isLoading(name)` and `delete.isLoading(name)` give the loading
state of one row.

### Document

| v1 | v2 |
| --- | --- |
| `save.submit()` | `setValue.submit(values)` |
| `setValueDebounced.submit(values)` | `setValue.submit(values)` with your own debounce |
| `get.loading` | `loading` |
| A whitelisted method needs read permission on the document | It needs write permission. |
| Filters can find a Single DocType | Set the document name to the DocType name. |
| A document name can contain `#`, `?` or `%` | Do not use v2 for such a document. The name is not encoded in the URL, so a request for `test#2` goes to the document `test`. This includes `setValue`, `delete` and whitelisted methods. |
| A whitelisted method named like a member of the object, such as `reload` or `delete` | The page fails to load. Call the method with `useCall` in the page script. |

### API Resource

| v1 | v2 |
| --- | --- |
| `fetch(params)`, `reload(params)` | `submit(params)`. `fetch()` and `reload()` ignore arguments. |
| `fetched` | `isFinished` |
| A response in `message` | The URL must return `data`, as API v2 does. Studio changes a method path and an `/api/method/...` URL to `/api/v2/method/...`. It sends any other URL as saved. |

## Auto fetch

Without **Auto fetch**, a v2 data source loads only when a script calls
`fetch()`, `reload()` or `submit()`, the same as v1. It does not load again when
a bound filter or param changes, or after `insert.submit(values)`.
