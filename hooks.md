### List of Hooks

#### Application Name and Details

1. `app_name` - slugified name e.g. "frappe"
1. `app_title` - full title name e.g. "Frappe"
1. `app_publisher`
1. `app_description`
1. `app_version`

#### Install

1. `before_install` - method
1. `after_install` - method

#### Disable / Enable

The site runs these hooks when it disables an app, and when it enables the app again. The app keeps its schema and its data. These hooks change only what the app does on the site.

1. `before_disable` - method, runs while the app is still active
2. `after_disable` - method, runs after the app becomes inactive
3. `before_enable` - method, runs while the app is still inactive
4. `after_enable` - method, runs after the app becomes active again

An app hides and shows its own customizations in these hooks. Call `frappe.custom.hide_customizations` from `before_disable`, and `frappe.custom.unhide_customizations` from `after_enable`. `bench migrate` runs `before_disable` again, so `before_disable` must give the same result each time.

A disable or an enable is one transaction. If a hook fails, the site keeps the state that it had before, and nothing the hook wrote remains.

#### Javascript / CSS Builds

1. `app_include_js` - include in "app"
1. `app_include_css` - assets/frappe/css/splash.css

1. `web_include_js` - assets/js/frappe-web.min.js
1. `web_include_css` - assets/css/frappe-web.css

#### Desktop

1. `get_desktop_icons` - method to get list of desktop icons
1. `awesomebar_search` - method(txt) returning extra Awesome Bar results (`label`, `description`, `route`, `index`). `route` may be a desk route list, an in-app path (`/desk/...`), or an `http(s)://` URL.
1. `add_to_apps_screen` - list of dicts, one per app to place on the apps screen. An app whose
   own UI is not the desk may add `desk_route`, a route back into the desk -- the workspace where
   it is configured, say. The apps screen renders it under the app's icon as a second link
   labelled "Open in Desk". It is passed through exactly as `route` is: a literal route the app
   owns, neither resolved nor permission-checked, so a workspace that gets renamed leaves a link
   that no longer lands.

#### Navigation an app ships

A sidebar belongs to a **module**. An app ships one `Sidebar` per module at
`<app>/<module>/sidebar/<module>/<module>.json`, exported by turning on `standard` in
developer mode. A module whose app ships none is not without navigation: its sidebar is
computed from what the module contains — its workspaces, doctypes, reports, dashboards and
pages — and stays in step with them.

Two folders an app used to ship are no longer read:

- **`<app>/workspace_sidebar/*.json`** — the flat, app-level sidebar fixtures. These stop
  being imported. Convert them with

  ```bash
  bench --site <site> convert-sidebar-fixtures --app <app>
  ```

  which merges each module's fixtures into one per-module export and writes it where the
  ordinary doc-files walk will find it. It never overwrites a file that is already there, so
  it is safe to run against an app part-way through converting by hand, and `--dry-run`
  reports without writing. The old folder is left alone; delete it once you are happy with the
  result. Until an app converts, its modules fall back to computed sidebars.

- **`<app>/desktop_icon/*.json`** — the icon-grid fixtures. These are still imported, but only
  onto a site that has chosen the icon grid, and the grid is being retired. Use
  `add_to_apps_screen` to place an app on the apps screen, and ship a `Dock` record to state
  which entries sit on its rail.

#### The dock an app ships

The dock (the rail down the left of the desk) is a **document**, not a hook. An app ships one
`Dock` record at `<app>/dock/<app>/<app>.json`, and its rows *are* the app's rail — a module the
record never names is off that rail, and no site and no person can bring it back.

Author it in Manage Dock on a developer-mode site and press **Export to App**; the file is written
for git to carry, and every later Save keeps it current. Deleting the file and running
`bench migrate` reaps the record, and the app is left with no rail at all: its sidebar grows a
switcher in the header instead.

A row names a **shell**, a **page**, or both — because a click does both things:

| row | what it does |
|---|---|
| `sidebar: Stock` | selects the `Stock` shell and opens its own landing route |
| `sidebar: Stock`, `link_type: Workspace`, `link_to: Stock Analytics` | selects that shell and opens that page |
| `link_type: Workspace`, `link_to: GST` | opens that page; the shell is derived from its module |
| `link_type: URL`, `url: https://…` | leaves the desk; no shell at all |

Every row carries its own `icon` and `title`. A row shipped `hidden: 1` is off by default, and a
site or a person can bring it back with one gesture in Manage Dock.

The site's arrangement and each person's own are laid over this. They may reorder, hide, relabel
and add anything they can already reach — what they may not do is re-point a row, because what a
row points at *is* its identity.

A **companion app** — one that extends a host app rather than standing on its own — says so with
`mount_on` on its own record, naming the host app. Its rows are appended to the host's rail in
installation order, as a default the site and the person may then reorder. Mounting keeps the
companion off the apps screen; declaring your own rail costs nothing.

#### Studio

1. `studio_app_boot` - dict of Studio app name to a method. The method returns a dict that a published
   Studio app starts with: it is served as `window.boot` before the first navigation, so page scripts
   and bindings read `boot.<key>`. Example: `studio_app_boot = {"helpdesk": "helpdesk.studio.boot.get_boot"}`.

#### Flow

1. `flow_agents` - list of methods that return `frappe.flow.Agent` objects. Flow saves them as Flow Agents
   after migrate and app installs. Example: `flow_agents = ["myapp.ai.agents"]`.
1. `flow_tools` - list of `@tool` functions. Flow saves each as a locked Flow Tool that any agent can use.
   Example: `flow_tools = ["myapp.ai.get_open_todos"]`.
1. `flow_on_complete` - list of functions that code may pass as `on_complete` when it runs an agent.
   Example: `flow_on_complete = ["myapp.ai.save_draft"]`.

#### Notifications

1. `notification_config` - method to get notification configuration

#### Gantt view

1. `gantt_calendar` - methods that give the Gantt view its holidays and the days people are away, as `frappe.desk.gantt.get_calendar` describes. Each takes `**kwargs`, so that more arguments can be added later, and checks what the user may see.

#### Sign-in

1. `validate_sign_in` - method(user, client), called before `user` gets a session on this site (`client` is `None`), and before an OAuth client gets an authorization code or a token for `user`, or renews one (`client` is the name of the OAuth Client). Raise an error, for example with `frappe.throw`, to refuse. The client learns only that access was denied, not why. Sessions and access tokens that already exist keep working.
1. `get_oauth_claims` - method(user, client, claims) returning the claims to send to the OAuth client about `user`, in place of `claims`. They go into the ID token, the userinfo response and token introspection. Frappe always sets `iss`.

#### Permissions

1. `permission_query_conditions:[doctype]` - method to return additional query conditions at time of report / list etc.
1. `has_permission:[doctype]` - method to call permissions to check at individual level
