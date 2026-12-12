# List View (shared @framework/ui)

The domain of the reusable doctype list-view experience being extracted from CRM
into `@framework/ui`: the toolbar controls a user manipulates to shape a list
(sort, filter, columns, quick filters) and the composite that assembles them.

## Language

**List View Controls**:
The toolbar pieces a user manipulates to shape a doctype list — **SortBy**,
**Filter**, **Column Settings**, **Quick Filter**, and **Group By**. Each is an independent,
controlled component that owns one slice of view state.
_Avoid_: "view controls" (CRM's name; it carries the CRM-specific Views concept).

**Sort**:
A single ordering rule: a `fieldname` plus a `direction` (`asc`/`desc`). A list's
ordering is an ordered list of Sorts.
_Avoid_: order, ordering rule.

**order_by**:
The Frappe wire form of an ordering — a comma-joined string like
`"modified desc, name asc"`. The serialized form of a list of **Sort**s.
_Avoid_: sort string.

**Filter**:
A precise, fieldtype-aware condition on a doctype field, set through the Filter
control's popover. The full/advanced way to narrow a list.

**Quick Filter**:
A pre-chosen field surfaced inline in the toolbar for one-tap narrowing. A
convenience projection over **Filter**s — a Quick Filter and its matching
**Filter** describe the same underlying condition and stay in sync.
_Avoid_: inline filter.

**Group By**:
The fields a list is grouped by, in order, plus its **Aggregate**s. Grouped, the list
shows one summary row per distinct combination of those fields' values instead of its
records — desk's report view group by. `null` means ungrouped.
_Avoid_: group by view (CRM's name for a list whose records sit under group headings).

**Aggregate**:
A summary column of a grouped list: a function (`count`, `sum`, `avg`, `min`, `max`)
and, for all but `count`, the field it runs on.
_Avoid_: total, rollup.

**Column**:
One shown column in the list: a `fieldname`, a (user-overridable) `label`, and an
optional CSS `width` (`"11rem"`, `"120px"`). The Column Settings control's state is
an ordered list of Columns — presence means shown, array order is display order, and
`width` is the slice a column resize co-writes. A column's `align`/`type`/`options`
are not stored here; they are derived from **Meta** at render/serialize time.
_Avoid_: field, column setting (the control, not the datum), key (CRM's `key` ≙ `fieldname`).

**Field Options**:
The list of a doctype's fields a control offers (e.g. SortBy's sortable fields).
Derived client-side from doctype **Meta**, not from a CRM endpoint.
_Avoid_: sort_options, filterable fields (CRM endpoint names).

**Meta**:
A doctype's field definitions, fetched via the shared `useDoctypeMeta`
composable. The single source from which Field Options are derived.

**Controlled component**:
A control that owns only its own state slice via `v-model` plus a `doctype`,
emits changes, and never touches a data-fetching resource or persistence. The
host wires fetching, persistence, and cross-control sync.
_Avoid_: connected component, smart component.

**View Snapshot**:
The serialized, persist-able capture of a List View's state — its **Filter**s,
**Sort**s, **Column**s, surfaced **Quick Filter** fields, and **Group By**. The unit a host's
persistence layer is handed. It carries **no identity, ownership, or named-View
concept** — whether this is a "standard", public, pinned, or named **View**, and
who owns it, belongs entirely to the consuming app. The library tops out here and
never owns a saved **View** entity; the host wires _when_ and _where_ to save it
([ADR-0007](docs/adr/0007-persistence-deferred-to-host-library-tops-out-at-view-snapshot.md)).
_Avoid_: view, saved view, view settings (all carry CRM's Views concept).

**Composite List View**:
The shared module (`ListView/`) that assembles the controls into a full list view
behind a `useListView` state composable. The home of the integration "shell" story
used to chase pixel parity with CRM. Kept for now; the desk list page composes the
**List module** and the controls directly instead.

**Shell story**:
The combined story in the Composite List View module that mounts the controls
together against a real doctype to verify pixel parity with CRM's list view.
Distinct from each control's own isolated story.

**List module**:
The experimental module (`experimental/List/`, subpath `./experimental/List`) that holds
the table (`List`), the footer (`ListFooter`) and the selection bar (`ListBulkBar`) a
doctype list page composes beside the controls. Experimental: its API can change with
no deprecation window until the desk list page has settled it. The
host lays them out, fetches the rows, and binds the same **Column**s and **Sort**s the
controls edit; the table itself fetches and stores nothing.

**Header menu**:
The right-click menu on a `List` header cell (none on a phone). The List runs Sort, Remove
sort and Reset width itself; it emits `column-filter`, `column-group-by`, `column-insert`,
`column-move` and `column-hide`, and shows a row only when the host listens to its event.
Insert column opens a field picker from `insertableColumns`; Group by shows on the columns in
`groupByFieldnames` (checked on `groupedFieldname`); Filter by on `filterableFieldnames` when
set. A column with `menu: false` has no menu and no drag.

**Column drag**:
Dragging a header cell (past 4px, so a click still sorts) reorders columns when the host listens
to `column-move`; none on a phone. The other columns slide to make room and the dragged column,
faded, sits where it would land (no drop line); a host that draws its own header and rows binds
`useColumnDrag`'s `columnStyle(fieldname)` on each cell. The drop emits `column-move`
`{ fieldname, before }`, the same shape as the menu's Move left/right: the column sits just
before `before`, or last when it is null. The host reorders in the handler. Escape cancels and
the columns slide back.

**Keyboard row**:
The row a host's keys act on, drawn as the row's hover surface with a 2px bar on its leading
edge and marked `data-keyboard-row`. The `List` owns it (`v-model:keyboard-row`, the row's key or
null) but binds no key: the host calls the exposed `moveKeyboardRow(1 | -1)` and
`openKeyboardRow({ newTab })` from its own key handling. With no keyboard row, down starts at the
first row in view and up at the last; it stops at both ends and scrolls the row into view clear of
the sticky header and the viewport's `scroll-padding`. Opening is a click on the row (its
`rowLink`); a row that virtual scrolling has not drawn is first scrolled into view and drawn at the
next frame. `newTab` opens the link in a new tab. The row goes when its key leaves `rows`. None on a
phone. A host that draws its own rows (a grouped list) uses `useKeyboardRow` and the attribute.
_Avoid_: cursor, active row (frappe-ui's `v-model:active` is a selected-looking row).

## Example dialogue

— "When I change the SortBy chip, does it write `order_by` back to the resource?"
— "No. SortBy is a **controlled component** — its `v-model` is a list of
**Sort**s. It just emits the new array; the host serializes it to **order_by**
and refetches."
— "And where do the sortable fields come from — the `sort_options` endpoint?"
— "No CRM endpoint. **Field Options** are derived from the doctype's **Meta**."
— "If I set a **Quick Filter** for Status, does the Status **Filter** update too?"
— "Yes — a Quick Filter is a projection over Filters; they describe the same
condition and stay in sync once the shared composable lands."

# Email Accounts (shared @framework/ui)

The settings panel for a site's mailboxes (`EmailAccounts/`), shared so any app can host it.

## Language

**Email Account**:
A mailbox the site sends from or receives into, as Frappe's Email Account doctype stores it.
_Avoid_: email config, email setup.

**One-click sign-in**:
Connecting a mailbox by signing in to its provider through Frappe Cloud
(`email_oauth.initiate_mailbox_connect`), with no password or OAuth app to set up. Only on
Frappe Cloud v2 sites. The panel asks the site which services can sign in this way
(`email_oauth.get_one_click_services`, cached for 10 minutes; empty elsewhere). Picking one of those services signs
in; any other opens the form. When
Frappe Cloud can't sign the service in right now, the panel opens the form with a note saying so.
Gmail asks for the address first: a personal @gmail.com address opens the form for an app
password, and a company address signs in with Google, with the steps its Google Workspace admin
takes once to allow Frappe.
_Avoid_: relay connect, OAuth connect (OAuth also covers an account's own app).

**Auth kind**:
How an account authenticates: **Password**, **Frappe Mail** (API key), **OAuth** (one-click
sign-in, whose Connected App's token URI starts with `frappe-cloud-relay:`), or
**OAuth: custom app** (a Connected App the site set up itself).

**Account status**:
An account's state, shown on its row in the list. **Needs reconnect**: an OAuth account
with no token left (Frappe drops the token when the provider rejects its refresh); its row
shows a "Mail stopped" badge after the name, and Reconnect (or Open in Desk) in place of the
toggles. Anything else is **Active**, and its row's **Receive** and **Send** toggles say which
way it works. When both are off, its row is dimmed and shows a "Disabled" badge after the name.

**Reconnect**:
Signing an existing OAuth account in again, from its edit screen or its Desk form, which moves
it to a fresh token without creating a new account. An **OAuth** account runs one-click
sign-in again, only while its service can sign in in one click; otherwise it is reconnected in Desk. An
**OAuth: custom app** account runs its own Connected App's flow
(`initiate_web_application_flow`) as its connected user, on any site; signing in for another
user needs write access to the Connected App.
_Avoid_: re-authorize (Desk's name for a custom app's flow).

**Default incoming / Default outgoing**:
The one account replies come into and the one account mail is sent from, picked once for
the whole list rather than on each account.
Turning off a direction on the default account asks first, as nothing is then the default for it.
