# ActivityTimeline

A controlled, slot-driven timeline that renders a document's activity feed — emails,
comments, assignment/attachment/workflow logs, and folded version history — as a single
vertical thread. The component only renders; the `useActivityTimeline` composable owns
fetching, caching, realtime updates, and email pagination.

## The mental model

1. **Presentational.** `<ActivityTimeline>` takes an `activities` array and renders it.
   It never fetches, never subscribes, never persists. Give it rows, it draws the thread.
2. **Composable owns the data layer.** `useActivityTimeline(doctype, docname)` fetches the
   feed, keeps it live over the socket (`doc_subscribe` / `docinfo_update` / `doc_update`),
   caches per `doctype:docname` (and per `visibleTypes` filter), and hands back a
   ready-to-spread props object.
3. **Slots for everything custom.** Any row can be overridden by type, and consumer-defined
   activity types render through `#item-{type}` — so an app can drop its own events into the
   same thread without touching this component.

> The common path is one line of wiring: spread the composable's return into the component.

## Quick start

```vue
<script setup lang="ts">
import {
  ActivityTimeline,
  TimelineContainer,
  useActivityTimeline,
} from "@framework/ui";

const { activities, loading } = useActivityTimeline(
  "HD Ticket",
  route.params.ticketId
);
</script>

<template>
  <TimelineContainer>
    <ActivityTimeline :activities="activities" :loading="loading" />
  </TimelineContainer>
</template>
```

For pagination, bind `paginate` too — see [Pagination](#pagination). `TimelineContainer`
gives the timeline the bounded height its scroller needs — see
[Height and scrolling](#height-and-scrolling).

> The composable lives in the **consuming app**, not in `@framework/ui` — this keeps the
> shared renderer decoupled from where activities come from. `useActivityTimeline` binds its
> args once; remount with a `:key` to switch documents.

## The component

`<ActivityTimeline>` — renders the feed and the "Load more" affordance.

| Property      | Details                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Props**     | `activities: Array<Activity \| CustomActivity>` (required), `loading?: boolean`, `paginate?: Pagination`                                                                                                                                                                                                                                                                                                                         |
| **Loading**   | First-load spinner shows only while `loading` **and** `activities` is empty; cached rows stay visible during revalidation                                                                                                                                                                                                                                                                                                        |
| **Empty**     | Renders a built-in "No activity found" state when `activities` is empty and not loading; replace it via the `#empty` slot                                                                                                                                                                                                                                                                                                        |
| **Scrolling** | The component is its own scroll container (`column-reverse`): give it a bounded height — wrap it in `TimelineContainer`, or `flex-1 min-h-0` by hand — and it opens anchored at the newest row, stays pinned as content grows, and keeps the viewport still when older pages prepend — all natively, no scroll scripting. Unbounded, an ancestor scrolls it like any block and none of that works. DOM order stays chronological |
| **Exposes**   | `scrollToRow(key: string): boolean` — scrolls the row with that key into view and flashes it (deep links); returns `false` if the key isn't rendered. `scrollToLatest()` — jumps to the newest row (no flash); works in both scroll modes, so page-scroll layouts can call it on mount to open at the bottom                                                                                                                     |

### Height and scrolling

The timeline scrolls itself, so something must bound its height — otherwise it grows to
full content height, an ancestor scrolls it, and the bottom-anchored behavior can't work.
`TimelineContainer` is that something: drop it between your page's header and composer
and it fills the leftover space, handing the timeline a real height. Its one requirement:
its parent has a height. In a flex column (`flex h-full flex-col`) it takes the leftover
space between siblings; in any other bounded parent it fills it. Equivalent to putting
`flex-1 min-h-0` on the timeline yourself — use whichever reads better.

It also fades the top and bottom edges so rows don't cut off hard against the header and
composer; pass `:fade="false"` to turn that off.

```vue
<div class="flex h-full flex-col">
  <TicketHeader />
  <TimelineContainer>
    <ActivityTimeline :activities="activities" />
  </TimelineContainer>
  <ReplyComposer />
</div>
```

On a page that scrolls as a document (no bounded height anywhere), the timeline degrades
gracefully — the page scrolls it like any block and it opens at the top; call
`scrollToLatest()` on mount to open at the bottom. Pinning and stable prepends need the
bounded layout above.

### Slots

Every slot receives the row it renders, so overrides stay type-safe.

| Slot           | Payload                 | Use                                                         |
| -------------- | ----------------------- | ----------------------------------------------------------- |
| `#item-{type}` | `{ activity }`          | Replace the body for one activity type (built-in or custom) |
| `#icon-{type}` | `{ activity }`          | Replace the gutter icon/avatar for one type                 |
| `#default`     | `{ item }`              | Replace the body for **every** row (full custom renderer)   |
| `#empty`       | —                       | Replace the built-in "No activity yet" state                |
| `#load_more`   | `{ loading, loadMore }` | Replace the default "Load more" control                     |
| `#before-row`  | `{ activity, previous }` | A full-width line above a row; `previous` is the row above it (Load More left out) |

```vue
<ActivityTimeline :activities="activities">
  <!-- custom body for a bespoke row type -->
  <template #item-sla_breach="{ activity }">
    <SlaBreachRow :breach="activity.data" />
  </template>
  <!-- custom gutter icon for the same type -->
  <template #icon-sla_breach>
    <LucideTriangleAlert class="size-4 text-ink-red-3" />
  </template>
</ActivityTimeline>
```

## Activity types

Each row is a discriminated union on `type`; the discriminant picks the default renderer and
the `#item-{type}` / `#icon-{type}` slot names.

| `type`           | Renders       | `data` highlights                                     |
| ---------------- | ------------- | ----------------------------------------------------- |
| `email`          | `EmailItem`   | `subject`, `sender`, `content`, `attachments`         |
| `comment`        | `CommentItem` | `content`, `attachments`                              |
| `log`            | `LogItem`     | `subtype` (like / assigned / workflow / …), `text`    |
| `attachment_log` | `LogItem`     | `action` (added / removed), `fileName`, `fileUrl`     |
| `tag_log`        | `TagLogItem`  | `action` (added / removed), `tag`, `added`, `removed` |
| `version`        | `VersionItem` | folded field changes (`prefix`, `from`→`to`, `group`) |

Every activity also carries `key` (v-for key + scroll anchor, prefixed by type, e.g.
`comment:42`), an optional `timestamp`, `author`, and `icon`.

### `email` and `comment` `data`

The two rows you most often customize. Each is `{ type, key, timestamp, author, data }`
with a typed `data` payload:

```ts
// email — EmailActivity
{
  type: "email",
  key: "email:123",
  timestamp: "2026-07-01 10:00:00",
  author: { email, fullname, image },
  data: {
    name: string;          // Communication docname
    subject?: string;
    sender: string;
    to?: string;           // comma-joined recipients
    cc?: string;
    bcc?: string;
    content: string;       // HTML body
    deliveryStatus?: string;
    attachments?: { file_url: string; file_name?: string; is_private?: 0 | 1 }[];
  },
}

// comment — CommentActivity
{
  type: "comment",
  key: "comment:42",
  timestamp: "2026-07-01 10:05:00",
  author: { email, fullname, image },
  data: {
    name: string;          // Comment docname
    content: string;       // HTML
    attachments?: { file_url: string; file_name?: string; is_private?: 0 | 1 }[];
  },
}
```

### Built-in item components

`EmailItem` and `CommentItem` are exported so you can reuse the default row and only override
a region. Render one inside its `#item-{type}` slot and fill its region slots (`#actions` is
rendered only when you supply it — neither ships default buttons).

| Component     | Props                                                   | Emits                        | Region slots                                                     |
| ------------- | ------------------------------------------------------- | ---------------------------- | ---------------------------------------------------------------- |
| `EmailItem`   | `{ email, hideSubject? }`                               | —                            | `#header` (`{ email }`), `#actions`, `#footer` (`{ email }`)     |
| `CommentItem` | `{ comment, editable?, editorClass?, uploadFunction? }` | `save(content)`, `discard()` | `#header` (`{ comment }`), `#actions`, `#footer` (`{ comment }`) |

`CommentItem` renders through frappe-ui's `Editor` + `CommentKit` (from
`frappe-ui/editor`). While editing it autofocuses at the end of the text and saves on
Ctrl/⌘-Enter; Discard reverts to the saved content. `editorClass` (default
`"prose-sm max-w-none"`) lands on the editor content, `uploadFunction` (image uploads)
passes through to the editor.

`EmailItem`'s default header is responsive: from `sm` up it's one row (name, status,
time, actions); below that the time moves to its own line under the name, with
To/Cc/Bcc following, then the subject. Pass `hideSubject` where
every email in the thread has the same subject.

<<<<<<< HEAD
<<<<<<< HEAD
### Record rows with actions

`RecordEmailItem` and `RecordCommentItem` wrap the two built-in items with the actions a record's timeline needs. Render them in `#item-email` / `#item-comment`.

| Component           | Props                                                        | Emits       | Slots                                           |
| ------------------- | ------------------------------------------------------------ | ----------- | ----------------------------------------------- |
| `RecordEmailItem`   | `{ email, doctype, name, user, hideSubject?, menu?, busy? }` | `changed()` | `#actions` (`{ email }`), after Reply/Reply all |
| `RecordCommentItem` | `{ comment, user, editorClass?, uploadFunction? }`           | `changed()` | —                                               |

- `RecordEmailItem` adds Reply and Reply all. They open the record's email writer (`openEmail`) with `replyDraft(email, user, all)`. They are hidden on a pending email and on a `Scheduled` one. `user` is the session user's email address. `menu` (`ActionMenuGroup[]`) is the app's own actions, such as follow-ups: a ⋯ after the replies; `busy` spins it.
- A `Scheduled` email has Send now, Edit and Delete in that ⋯ (`frappe.core.doctype.communication.scheduled_email`; only the user who scheduled it). Send now and Delete ask first. Edit deletes it and opens the writer with it as the draft, unless the record already has a draft. Each emits `changed`: reload the feed then.
- `RecordCommentItem` gives the comment's author (`user` matches `author.email` or `author.name`) a ⋯ menu (`ActionMenu`, a BottomSheet on a phone) with Edit and Delete. Edit saves with `frappe.desk.form.utils.update_comment`. Delete asks first, then deletes the Comment. Both emit `changed`: reload the feed then.
- A right-click on either row opens the same actions at the cursor (`ActionContextMenu`, frappe-ui's `ContextMenu`), Reply and Reply all included. A phone has no right-click menu. A link, an editable field, selected text, or a row with no actions keeps the browser's menu.

```vue
<ActivityTimeline :activities="activities">
  <template #item-email="{ activity }">
    <RecordEmailItem :email="activity" doctype="CRM Lead" :name="lead" :user="session.email" />
  </template>
  <template #item-comment="{ activity }">
    <RecordCommentItem :comment="activity" :user="session.email" @changed="reload" />
  </template>
</ActivityTimeline>
```

`LogItem` / `VersionItem` are one-liners with no regions — replace the whole row via
=======
`TagLogItem` draws "Jane added tag <chip>" from a `tag_log` row. The chip dot takes the
Tag's `color`; a deleted Tag has no colour and draws gray. Live rows carry no colour, so
the feed reuses one it already holds for that tag, else it refetches.
=======
`TagLogItem` draws "Jane added tag Urgent" from a `tag_log` row: plain tag names, no colour
(the `Tag` component shows colours).
>>>>>>> f2ce3b5 (fix(timeline): show tag rows as plain text and fold adds and removes)

`LogItem` / `TagLogItem` / `VersionItem` are one-liners with no regions — replace the whole row via
>>>>>>> c714a3a (feat(timeline): show tag added and removed rows)
`#item-{type}` if you need to change them.

## Custom activities

To render an app-specific event, add a row whose `type` is your own string (typed as
`CustomActivity`) and provide the matching `#item-{type}` slot. Give it a prefixed `key` so
v-for and scroll-to stay stable, and a `timestamp` so it sorts into place. The composable only
returns the document's own activities, so you merge yours in yourself — see
[Example 4: Own activities](#4-own-activities).

### Rows from another record

A feed can show rows of a related record, such as a converted lead's rows on its deal. Set `from_record: { doctype, name }` on each such row. Paging skips these rows: they never count toward the email offset and never place the inline Load More row, because the next page holds only the record's own history. To mark where such rows start, draw a band in `#before-row`:

```vue
<ActivityTimeline :activities="activities" :paginate="paginate">
  <template #before-row="{ activity, previous }">
    <FromRecordBand
      v-if="activity.from_record && activity.from_record.name !== previous?.from_record?.name"
      :record="activity.from_record"
    />
  </template>
</ActivityTimeline>
```

## Pagination

Emails and milestones page in oldest-direction on demand; the remaining sources arrive whole
on the first load. `paginate` is the same object the composable returns; pass it through and
the component wires the "Load more" control for you. One control advances both paged sources.

| Property             | Details                                                                               |
| -------------------- | ------------------------------------------------------------------------------------- |
| `hasNextPage`        | `boolean` — whether older paged rows remain                                           |
| `isFetchingNextPage` | `boolean` — a page is in flight                                                       |
| `fetchNextPage()`    | Load and append the next older page                                                   |
| `isPagedRow?`        | `(activity) => boolean` — rows the next page extends; defaults to email rows          |
| `loadMore?`          | Affordance config — `position` (`"top"` \| `"bottom"` \| `"inline"`), `label`, `icon` |

`position: "inline"` injects a `load_more` row directly above the oldest row `isPagedRow`
matches; `top` / `bottom` render a standalone button. Omit `loadMore` for a default top button.

The control is configured through the `paginate.loadMore` object you pass. The composable
bakes in a default (`{ position: "inline", label: "Show previous activity", icon:
"lucide-chevrons-up" }`); override it by spreading the returned `paginate`:

```vue
<ActivityTimeline
  :activities="activities"
  :paginate="{
    ...paginate,
    loadMore: { ...paginate.loadMore, position: 'bottom' },
  }"
/>
```

To replace the control entirely (at every position it renders), use the `#load_more` slot
— scoped with `{ loading, loadMore }`:

```vue
<ActivityTimeline :activities="activities" :paginate="paginate">
  <template #load_more="{ loading, loadMore }">
    <Button variant="subtle" :loading="loading" @click="loadMore">Older messages</Button>
  </template>
</ActivityTimeline>
```

## The composable

`useActivityTimeline(doctype, docname, visibleTypes?)` → the data layer.

| Argument        | Details                                                                                                              |
| --------------- | -------------------------------------------------------------------------------------------------------------------- |
| `doctype`       | `string`                                                                                                             |
| `docname`       | `string`                                                                                                             |
| `visibleTypes?` | `VisibleTypes` = `Array<Activity["type"] \| { version: string[] }>` — only these activity types; omit for everything |

**Filtering.** `visibleTypes` is applied **server-side** (it reaches
`get_activity_timeline`): pagination runs over the merged feed, so client-side filtering
would break page math and ship rows that are never shown. Realtime-spliced rows pass
through the same filter for feed consistency. An entry may be a type name, or
`{ version: [...fieldnames] }` to narrow version rows to those fields — the allowlist
means _only these fields_, so doc-level version rows (submit/cancel) drop too. Child-table
changes carry the table's fieldname, so listing it keeps its row adds/removes/edits:

```ts
const { activities } = useActivityTimeline("HD Ticket", name, [
  "email",
  "comment",
  { version: ["status", "priority"] },
]);
```

Returns:

| Member       | Details                                                                                                               |
| ------------ | --------------------------------------------------------------------------------------------------------------------- |
| `activities` | `ComputedRef` — deduped, sorted, and grouped rows ready for the component                                             |
| `loading`    | `ComputedRef<boolean>`                                                                                                |
| `reload()`   | Refetch the feed; coalesced, so N callers in the same moment cost one request. Returns a promise                       |
| `paginate`   | `Pagination` — "Load more" controller for emails and milestones; bind it to the component only if you want pagination |

**Realtime.** While mounted it subscribes to the doc's socket room and patches the feed
live. Two server events drive it:

| Event            | Carries                     | What happens                               |
| ---------------- | --------------------------- | ------------------------------------------ |
| `docinfo_update` | the whole row (`as_dict()`) | spliced into the feed, no request          |
| `doc_update`     | `{doctype, name, modified}` | too thin to splice, so: a coalesced refetch |

Comments, likes, assignments, attachments and emails arrive whole via `docinfo_update`
(published by Comment and Communication). Everything else (a status change, an SLA field,
a version row) comes through `doc_update`.

Three things happen for you:

- **One subscription per document.** The socket wiring lives on the shared
  `doctype:docname` store and is reference-counted, so two components on the same document
  share one room, one set of handlers and one refetch.
- **Refetches are coalesced.** One save fires several `doc_update`s (`_comments`,
  `modified`, the field itself); they join a 300ms window and produce one request.
- **Reconnects heal.** A room is server-side state on a socket id and Redis pub/sub buffers
  nothing, so after a drop you are in no room and the gap is lost silently. On `connect`
  after a `disconnect` it rejoins every held room and fires one catch-up refetch. Same on
  mounting onto an already-fetched store.

> Reconnect healing only runs if socket.io actually reconnects: check your app's
> `reconnectionAttempts`, since a low value means it gives up after a short outage and
> `connect` never fires.

## Optimistic updates

A send is two round trips (create, then refetch), so the composer looks dead for a moment,
and with the socket down the row may not arrive at all. `addPendingActivity` puts it in the
feed immediately.

```ts
import { addPendingActivity } from "@framework/ui";

const row = addPendingActivity("HD Ticket", ticketId, {
  type: "comment",
  timestamp: dayjs().format("YYYY-MM-DD HH:mm:ss"),
  author: { email: user.email, fullname: user.full_name },
  data: { name: "", content },
});
// clear the composer now; the feed row is the only copy on screen

onSuccess: (res) => {
  const name = typeof res === "string" ? res : res?.message;
  name ? row.resolve(`comment:${name}`) : row.drop();
},
onError: () => {
  row.drop();
  content.value = draft; // put the composer back
},
```

`addPendingActivity(doctype, docname, activity)` takes any `Activity` or `CustomActivity`
minus `key`, and returns `{ resolve(key), drop() }`.

The pending row lives until a fetched row with the same `key` arrives, then vanishes in the
same tick the real one appears: no flicker, no duplicate. `resolve` swaps the throwaway key
(`pending:<uuid>`) for the one the server row will carry, so it needs the create endpoint to
return the new document's name. If yours doesn't, `drop()` on success and let the refetch
bring the row in.

Only call `resolve` on a response that confirms the write: if no matching row ever arrives,
the pending one stays on screen.

While a row of that type is in flight, live rows of the same type are not added to the feed:
one cannot be told apart from the row being waited for, and drawing both is a duplicate. They
come in on the refetch instead, a few hundred milliseconds later.

**Rendering.** Pending rows carry `pending: true` and render muted and non-interactive.
Anything keyed by document name (reactions, separately-fetched attachments) has nothing to
key on yet, so read it off the row while pending:

```ts
if (activity.pending)
  return { reactions: [], attachments: activity.data.attachments ?? [] };
```

**Replacing a row in flight.** Hold the handle in module scope and `drop()` the previous one
if a second send can start before the first resolves (a debounced editor, a retry).

## Smart folding

The composable returns the feed deduped by `key` and sorted oldest-first, but
**ungrouped** — the component folds version and assignment runs at render time, over the
rows the consumer actually passes in (after its own filtering and merging). The split of
responsibility is deliberate — the **backend ships each change as structured,
already-translated data** (what kind of change it is + the words), and the **frontend
owns all cross-row merging, before→after layout, and truncation**, because merging is a
cross-row decision that must recompute on every reload.

**Version folding** — consecutive same-author `version` rows ≤15 min apart collapse into
one summary (`VersionItem` renders it as an "N changes over M minutes" session group).
One sentence: _consecutive changes by the same author within 15 minutes fold into one
row._

- **Same field across saves** → net `first.from → last.to`; every hop is kept in `history`
  (revealed by a chevron). **No-op churn** (`H→B→H`) stays visible — the chevron shows
  the round trip.
- **Any visible row in between** (a comment, a call) **splits the fold**, as does a
  **>15 min gap** — the feed never reorders against other rows. Rows the consumer
  filters out before rendering can't split anything.
- Row **identity keys off the first row** (stable as the run grows, so Vue keeps its
  expanded state); the timestamp comes from the last.

**Assignment folding** — a run of consecutive same-author assignment logs nets per
assignee (+1 assigned, −1 removed): anyone who nets to zero (assigned then unassigned
within the run) is **dropped**, and named survivors **merge into one comma-joined row per
direction** (assigned / removed).

**Tag folding** — consecutive `tag_log` rows by the same author, ≤15 min apart, fold into
one row whose `data.added` / `data.removed` list the tag names ("added tags Urgent, VIP &
removed tag Billing"). A different author or any row in between splits the run. Override
the row with `#item-tag_log`; it receives the folded row.

| input                                      | output                                                |
| ------------------------------------------ | ----------------------------------------------------- |
| `status H→B→C→H`                           | `changed status H → H` (3 hops under the chevron)     |
| `status H→B→C→D`                           | `changed status H → D` (3 hops under the chevron)     |
| `status B→H`, `priority→Low`, `status H→A` | `+3 changes` → `status B → A` / `set priority to Low` |

The backend decides each change's _kind_ (`format_version_change` → `diff` vs `phrase`)
and applies field-level read permissions (`get_permitted_fields` / `is_field_visible`)
before the frontend folds — see `frappe/desk/form/activity.py`. The `VersionChange`
data shape is in [`types.ts`](./types.ts).

## Examples

### 1. Basic

Built-in rendering, no customization — the composable feeds the component.

```vue
<script setup lang="ts">
import {
  ActivityTimeline,
  TimelineContainer,
  useActivityTimeline,
} from "@framework/ui";

const props = defineProps<{ ticketId: string }>();
const { activities, loading, paginate } = useActivityTimeline(
  "HD Ticket",
  props.ticketId
);
</script>

<template>
  <TimelineContainer>
    <ActivityTimeline
      :activities="activities"
      :loading="loading"
      :paginate="paginate"
    />
  </TimelineContainer>
</template>
```

### 2. Basic + `#actions` slot

The timeline has no emits. Render the built-in `EmailItem` / `CommentItem` inside their
`#item-{type}` slot and wire interactions through the item's `#actions` region — the row is
already in scope from the outer slot, so `#actions` needs no props.

```vue
<script setup lang="ts">
import { ActivityTimeline, EmailItem, CommentItem } from "@framework/ui";
import { Button } from "frappe-ui";
import LucideReply from "~icons/lucide/reply";
// ...composable as above
</script>

<template>
  <ActivityTimeline :activities="activities" :loading="loading">
    <template #item-email="{ activity }">
      <EmailItem :email="activity">
        <template #actions>
          <Button variant="ghost" tooltip="Reply" @click="onReply(activity)">
            <template #icon><LucideReply class="text-ink-gray-7" /></template>
          </Button>
        </template>
      </EmailItem>
    </template>

    <template #item-comment="{ activity }">
      <CommentItem :comment="activity">
        <template #actions>
          <Button variant="ghost" icon="lucide-pencil" @click="onEdit(activity)" />
          <Button variant="ghost" icon="lucide-trash-2" @click="onDelete(activity)" />
        </template>
      </CommentItem>
    </template>
  </ActivityTimeline>
</template>
```

### 3. Basic + custom comment renderer

Replace the comment body entirely with your own component — the default `CommentItem` is not
rendered.

```vue
<template>
  <ActivityTimeline :activities="activities" :loading="loading">
    <template #item-comment="{ activity }">
      <MyComment :comment="activity.data" :author="activity.author" />
    </template>
    <!-- optional: also swap the gutter icon -->
    <template #icon-comment>
      <LucideMessageCircle class="size-4 text-ink-gray-5" />
    </template>
  </ActivityTimeline>
</template>
```

### 4. Own activities

Merge a consumer-defined row into the feed and render it via its `#item-{type}` slot. Re-sort
after merging so it lands in the right spot (the feed is oldest-first).

```vue
<script setup lang="ts">
import { ActivityTimeline, useActivityTimeline } from "@framework/ui";
import type { CustomActivity } from "@framework/ui";
import { computed } from "vue";

const { activities } = useActivityTimeline("HD Ticket", props.ticketId);

const breach: CustomActivity = {
  type: "sla_breach",
  key: "sla_breach:1",
  timestamp: "2026-07-01 14:00:00",
  author: { fullname: "SLA Bot" },
  data: { policy: "Priority-1 Response", minutesLate: 12 },
};

const feed = computed(() =>
  [...activities.value, breach].sort((a, b) =>
    (a.timestamp ?? "").localeCompare(b.timestamp ?? "")
  )
);
</script>

<template>
  <ActivityTimeline :activities="feed">
    <template #item-sla_breach="{ activity }">
      <SlaBreachRow :breach="activity.data" />
    </template>
    <template #icon-sla_breach>
      <LucideTriangleAlert class="size-4 text-ink-red-3" />
    </template>
  </ActivityTimeline>
</template>
```

### 5. Inline comment editing

`CommentItem` accepts `:editable` — when `true` it swaps its body for a `TextEditor` with
built-in Discard / Save buttons (its `#actions` are hidden while editing) and emits
`save(content)` / `discard()`. Track which row is editable yourself, keyed by `activity.key`.

```vue
<script setup lang="ts">
import { ActivityTimeline, CommentItem } from "@framework/ui";
import { Button } from "frappe-ui";
import { ref } from "vue";

const editingKey = ref<string | null>(null);

function onSave(activity, content: string) {
  // persist content...
  editingKey.value = null;
}
</script>

<template>
  <ActivityTimeline :activities="activities" :loading="loading">
    <template #item-comment="{ activity }">
      <CommentItem
        :comment="activity"
        :editable="editingKey === activity.key"
        @save="(content) => onSave(activity, content)"
        @discard="editingKey = null"
      >
        <!-- shown only when NOT editing -->
        <template #actions>
          <Button
            variant="ghost"
            icon="lucide-pencil"
            @click="editingKey = activity.key"
          />
        </template>
      </CommentItem>
    </template>
  </ActivityTimeline>
</template>
```

## Bring your own data layer

The composable is optional. If your activities come from somewhere else — a different
endpoint, a store, static data — build the `Array<Activity | CustomActivity>` yourself and
pass it straight to the component. You lose the built-in caching, realtime, and email
pagination, but everything about rendering (types, slots, empty/loading states) works the
same. Supply your own `paginate` object if you need "Load more".
