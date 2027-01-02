<div align="center">
    <img src="../frappe/public/images/flow.png" alt="Flow Logo" height="80px" width="80px"/>
    <h2>Flow</h2>
    <p>AI agents for Frappe.</p>

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)

</div>

<img src="./.github/screenshot.png" alt="A Flow conversation building a Web Form" />

---

Flow puts an AI assistant inside your Frappe site. It knows your DocTypes, respects your permissions, and can operate your site in plain English — creating records, sending emails, building DocTypes, creating agents and tools, and setting up RAG chatbots.

**Set up a support agent:**
> *"Create an agent that resolves customer support issues. It should use the Support Ticket doctype and these files as its knowledge: [attach files]"*

Flow sets up the RAG pipeline, embeds and indexes the files, and keeps the DocType source in sync — automatically.


**Put reporting on autopilot:**
> *"Every weekday at 9am, email me a summary of yesterday's new leads with their contact details and source."*

**Do anything a user can do:**
> *"Find all overdue sales orders from last month and mark them as closed."*

---

## Framework

Flow also ships as a Python framework for building agents in code.

### Define a tool

```python
import frappe
from frappe.flow import ToolContext, tool

@tool(display_template="Listing open ToDos for {{ allocated_to }}")  # shown while it runs
def get_open_todos(allocated_to: str, *, ctx: ToolContext) -> list[dict]:
	"""List open ToDo items for a user."""
	return frappe.get_list(
		"ToDo",
		filters={"allocated_to": allocated_to, "status": "Open"},
		fields=["name", "description", "status"],
	)
```

### Show the model an image

```python
from frappe.flow import ToolContext, ToolImage, tool

@tool
def read_scan(file: str, *, ctx: ToolContext) -> ToolImage:
	"""Show the scanned page."""
	doc = frappe.get_doc("File", file)
	doc.check_permission()
	return ToolImage(doc.file_name, doc.get_content())  # or a list of them
```

### Run a slow tool in the background

```python
# Runs on the long queue instead of holding a web worker.
@tool(background=True)
def yearly_report(year: int, *, ctx: ToolContext) -> dict:
	"""Build the yearly sales report."""
	...
```

### Run an agent

```python
from frappe.flow import Agent

agent = Agent(
	name="Todo Assistant",
	instructions="You help with Frappe tasks.",
	tools=[get_open_todos],
)

run = agent.run("List open ToDo items assigned to me")
```

It runs on the site's default model, which the first model an admin adds becomes. `model="Claude Sonnet 5.5"` names a Flow Model of its own.

```python
# myapp/ai.py
def agents():
	return [agent]


# hooks.py
flow_agents = ["myapp.ai.agents"]
```

### Act when a run ends

```python
# Flow calls myapp.ai.save_draft(run) when the run ends.
agent.run("Draft a reply to ticket 42", on_complete="myapp.ai.save_draft")


# hooks.py
flow_on_complete = ["myapp.ai.save_draft"]
```

### Share a tool with agents made in the desk

```python
# hooks.py
flow_tools = ["myapp.ai.get_open_todos"]
```

### Ship skills with your app

Add `skills/<name>/SKILL.md` at the root of your app; the built-in assistant gets it.

```markdown
---
name: close-todos
description: Close overdue ToDos.
---

Close each open ToDo dated before today.
```

### Manage sessions

```python
session = agent.new_session(title="Todo assistant")
# Or continue one: session = load_session(session_name)

session.chat("What tasks do I have open?")
session.chat("Close the ones due before last Friday.")
```

---

## Setup

Flow ships with Frappe. Add a `Flow Provider` with your API key and a `Flow Model` with a model ID such as `anthropic/claude-sonnet-4-6`, and open `/flow` to start. For local providers like Ollama or LM Studio, set `Base URL` on the provider or model.

### Flow agent harness

Conversations run on the flow agent harness, a daemon from the [`frappe-flow`](https://pypi.org/project/frappe-flow/) package that is shared by every site on the bench. Creating a site starts it; `bench flow-server setup|start|stop|restart|status` manage it by hand, and nothing restarts it after a crash or a reboot. Its log is at `<bench>/logs/flow-server.log`.

To run it under Supervisor, set `"flow_server_manager": "supervisor"` in `common_site_config.json` and add `bench flow-server serve` as a Supervisor program with `autorestart=true` that logs to `logs/flow-server.log`. Flow leaves starting and stopping to Supervisor: restart that program after updating Frappe.

### Turn Flow off

`disable_flow` refuses every Flow API and stops triggers, tool calls and knowledge syncing. It takes up to a minute, with no restart:

```bash
bench set-config -g disable_flow 1            # every site on the bench
bench --site <site> set-config disable_flow 1 # one site
```

The flow server keeps running, but sites can only use it to delete chats, from Desk or by the scheduled cleanup. A reply already being written ends on its own; restart the server to end it at once. A background tool that has already started finishes; a normal restart of the workers waits for it. A running knowledge sync also finishes if you turned off one site. If you turned off the whole bench, it stops partway and shows as Failed; resync it once Flow is back on. Flow's records stay open in Desk, so an admin can still remove a key.

Set it to `0` to turn Flow back on.

## Code layout

Flow's server code is in [`frappe/flow`](../frappe/flow), and its realtime relay in [`realtime/flow_handlers.js`](../realtime/flow_handlers.js) and [`frappe/realtime/flow_handlers.py`](../frappe/realtime/flow_handlers.py). This folder holds the `/flow` page ([`frontend/`](frontend/)) and the flow agent harness ([`harness/`](harness/)), published on PyPI as [`frappe-flow`](https://pypi.org/project/frappe-flow/). For development, install the checkout into the bench:

```bash
bench pip install -e apps/frappe/flow/harness
```

## License

[MIT](../LICENSE)
