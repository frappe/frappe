# EmailAccounts

The Email Accounts settings panel: list the site's mailboxes, pick the default incoming and
outgoing account, add a mailbox (password, Frappe Mail, custom IMAP/SMTP, or one-click
sign-in through Frappe Cloud), edit one, and reconnect a mailbox whose sign-in has expired.

It reads and writes **Email Account** through Frappe's own methods (`frappe.client.*`,
`email_oauth.initiate_mailbox_connect`, `connected_app.has_token`, the Connected App's
`initiate_web_application_flow`, `pull_emails`), so any app can host it. The host passes in only what
is app-specific.

## Usage

```vue
<script setup lang="ts">
import { EmailAccounts } from "@framework/ui/EmailAccounts";

const unsaved = ref(false);
</script>

<template>
  <EmailAccounts
    doctype="HD Ticket"
    v-model:dirty="unsaved"
    @created="(service) => onboarding.done('setup_email_account')"
  />
</template>
```

- **`doctype`**: the DocType incoming mail is appended to.
- **`providers`**: the Email Account `service` values to offer tiles for when adding an
  account, such as `["GMail", "Outlook.com", ""]`, where `""` is Custom email. All of them by
  default.
- **`extraFields`**: the host app's own Check fields on Email Account, such as CRM's
  `["create_lead_from_incoming_email"]`. Each shows as a switch under Receive and Send on the
  add and edit forms, with the label and description from Email Account's Meta, and saves with
  the account. A new account starts each at its Meta default and leaves it to the server until
  the switch is changed. Guided mode leaves them out, like Receive and Send.
- **`created(service, account)`**: a mailbox was added, with a password or API key, or by one-click
  sign-in, for host side effects such as onboarding steps and telemetry. `account` is the new
  Email Account once the list holds it. A reconnect is not a new mailbox and does not emit it.
- **`guided`**: for onboarding. The panel only adds a mailbox: it opens on the provider tiles,
  with no list, edit or header, and each tile says how it connects. For a Google Workspace
  address, a card explains the admin's one-time approval and lists their steps, with
  Sign in with Google below it; a personal Gmail address shows how to create an app password. The
  form leaves out the Receive and Send switches (both on) and signs in with a button below it,
  and a sign-in result shows above the tiles. Once a mailbox is added the panel shows it as
  connected. It fits its content's height; the host renders its own heading
  and actions around it.
- **`dirty`**: true while an add or edit form has unsaved changes, false on the list, after a
  save, after confirming Back, and when the panel unmounts. The panel's own Back asks before
  dropping changes; the host uses `dirty` to guard its own navigation, such as closing its
  settings dialog or switching to another settings screen. Unmounting the panel drops the draft.
- **One-click sign-in**: the panel asks the site which services can sign in in one click
  (`get_one_click_services`, cached by the site for 10 minutes; empty off Frappe Cloud V2), so the
  host sets nothing up for it. A signed-out mailbox that one-click sign-in made shows Reconnect only
  while its service is in that list; otherwise it links to Desk. When adding,
  picking one of them signs in through
  Frappe Cloud (`initiate_mailbox_connect`); any other tile opens its form. When Frappe Cloud
  can't sign the service in right now, the panel opens the form with a note saying so. Gmail first
  asks for the address in a dialog: @gmail.com and @googlemail.com open the form for an app
  password; any other address signs in with Google for that address (`login_hint`), shows the
  steps and client ID a Google Workspace admin needs, and offers "Set up manually". Signing in
  with another account adds nothing and reopens the dialog. Desk's own Add dialog
  also offers "Set up manually"; the panel doesn't. Sign-in leaves the page and lands back on it with
  `?email_oauth=<result>&email_oauth_mailbox=<address>&email_oauth_provider=<provider>` appended. The panel reads them when it
  mounts and removes them from the URL. The host's only job is to open the panel when the page
  loads with `email_oauth` in its URL. `connected` and `reconnected` show a toast; any other
  code shows a fixed message in the list, naming the mailbox only when it is an email address. A provider can have
  its own wording for a code, and a help link; any other provider gets the general wording.
- The panel saves and reloads by itself. When loading fails, the list shows the error with Retry.

## Your own UI

`<EmailAccounts>` needs nothing else. To render the accounts your own way, use the composable it
is built on:

```vue
<script setup lang="ts">
import { useEmailAccounts } from "@framework/ui/EmailAccounts";

const accounts = useEmailAccounts("HD Ticket");
onMounted(accounts.load);
</script>

<template>
  <MyRow v-for="a in accounts.accounts" :key="a.name" :account="a" @reconnect="accounts.reconnect(a)" />
</template>
```

It loads and saves Email Account, starts one-click sign-in and reconnects. When the page lands back
from a sign-in, `signIn` holds the result and the URL no longer does; a new mailbox becomes the
default where none is. Showing the result is up to you. `useOneClick()` gives the services that can
sign in in one click.

## Account states

See `CONTEXT.md` (**Auth kind**, **Account status**, **Reconnect**).

The panel fills its container's height, with a fixed header and a scrolling body, and adds no
outer padding: the host pads it to line up with its own settings screens. Its body bleeds 12px
into that padding on each side, for row hovers, focus rings and the scrollbar, so the host pads
it by at least that much. Mount it in a container with a height, such as a settings dialog's
content pane. Its toasts and its unsaved changes confirm render through frappe-ui's `toast` and
`dialog`, so the app must mount `FrappeUIProvider`.
