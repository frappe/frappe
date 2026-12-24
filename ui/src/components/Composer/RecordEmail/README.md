# Record email writer

One email writer for the app. Mount `EmailComposerHost` once. Each record keeps its own draft in the browser.

## Open the writer

| Call | What it does |
| --- | --- |
| `openEmail(doctype, name, draft?)` | Opens the writer on a record. On the record's page it docks in `RecordEmailDock`; elsewhere it floats. `draft`'s fields go over the stored draft. |
| `openEmailAway(doctype, name, to)` | Floats the writer on a record whose page is not on screen, such as a list row's. Adds `to` to the draft. |
| `openEmailTemplates(doctype, name, draft?)` | Opens the writer as `openEmail` does, with its template picker showing. Use it for an "Insert email template" command. |
| `closeEmail()` | Closes the writer. The draft stays. |

`openEmailTemplates` works whether the writer is already open or not: the writer shows the picker when it mounts, or at once when it is open. An open on another record, or a close, drops the request.

```ts
import { openEmailTemplates } from "@framework/ui/components/Composer";

openEmailTemplates("CRM Lead", lead.name);
```

## Drafts

`getEmailDraft`, `setEmailDraft`, `hasEmailDraft` and `emailDraftPreview` read and seed a record's draft. `emailWriterState` is the writer's record and whether it shows (read-only).

## Toolbar slots

| Slot | What it does |
| --- | --- |
| `emoji` | Replaces the emoji button. Its `insert` records the inserted text as an emoji in telemetry. |
| `actions` | Adds the app's own buttons after the emoji button. Its `insert` puts text at the cursor and sends nothing to telemetry, so use it for links and other private text. |

```vue
<EmailComposerHost v-bind="hooks">
	<template #actions="{ insert }">
		<Button variant="ghost" icon="lucide-calendar-plus" @click="insert(link)" />
	</template>
</EmailComposerHost>
```
