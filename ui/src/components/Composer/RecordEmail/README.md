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
