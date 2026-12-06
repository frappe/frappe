# Flow evals

`bench flow-eval` tells you whether a change to what Flow's Assistant is given (a skill, a whitelisted API an agent calls, an error message, a tool) made it better at a task. You write the task as a small Python file, run it on your bench, and read a table.

**What you need:**

- A bench, and a **throwaway site** whose own `site_config.json` has `allow_flow_evals`. The command copies every table when it starts and puts them all back before each run and at the end, so anything else written to that site meanwhile is lost. Never set it on a site you work on.
  ```
  bench --site trial.evals.localhost set-config allow_flow_evals true
  ```
- For `flow-eval run`: a model on that site, with **your own API key or a local model's address** (Desk, Flow's settings, Flow Model). Frappe gives no key for this. The runs cost what any chat on that model costs.
- `flow-eval check` calls no model and needs no key; the site needs only a Flow Model row so that Flow has an Assistant.
- MariaDB. The bench running (`bench start`) and its flow server, for `run`.

## Write a case

A case is one file in `apps/<app>/evals/`, at the root of your app's repository, beside `skills/`. Do not put it inside a skill's folder: the Assistant can read every file there. Its name without `.py` is the case's name; a file whose name starts with `_` is not a case.

This one is an example, not a case Frappe ships: put yours in your own app.

```python
# apps/frappe/evals/my_todos.py
import frappe

ASK = "What is on my to-do list?"
USER = "anna@example.com"


def setup():
	frappe.get_doc(
		{
			"doctype": "User",
			"email": USER,
			"first_name": "Anna",
			"send_welcome_email": 0,
			"roles": [{"role": "Flow User"}],
		}
	).insert()
	frappe.set_user(USER)
	frappe.get_doc({"doctype": "ToDo", "description": "Send the Acme quote by Friday", "allocated_to": USER}).insert()


PATH = [
	("read_records", {"doctype": "ToDo", "fields": ["description"]}, "Acme quote"),
]


def check(run):
	assert "Acme" in run.reply, "the reply does not have the to-do"
```

- `ASK`: what the user types.
- `USER`: who asks. A normal user, never Administrator: every tool call runs with their permissions.
- `setup()`: makes the records the case needs, as Administrator, on a site just put back. It must make `USER`, with the role Flow User. What it returns is `run.setup`. Make the records the way the app makes them, with the fields its own lists filter on: a ToDo without `allocated_to` is on no one's list.
- `check(run)`: passes by returning, fails with an `AssertionError`, whose message the table of failures shows (its first line; the run file has all of it). It may read `frappe.db`. `run.reply` is the last message, `run.tool_calls` the calls in order (`.name`, `.args`, `.result`), `run.called(name, **args)` whether a call was made with those top-level arguments, `run.usage` the tokens and cost.
- `PATH` (optional): the tool calls a right agent would make, for `flow-eval check`. Each step is `(tool, args)` or `(tool, args, expect)`. `expect` is a string the result must contain, or a function of the result text. A step with an `expect` passes when it holds, even if the tool refused, so `("call_api", {"method": "raven.api.raven_message.send_message", "args": {…}}, "Join this thread")` says "this is refused, and the refusal names the next step". `PATH` may be a function of what `setup()` returned. A step cannot use an earlier step's result: make the record in `setup()`, return it, and write `PATH` as a function of it.
- A file whose name starts with `_` can hold helpers: the `evals/` folder is on `sys.path`, so a case can `from _people import make_users`.

A step names one of the Assistant's tools (`frappe/flow/tools/builtins.py`) with its arguments, as the model would call it. The ones a case uses most:

| Tool | Arguments |
|---|---|
| `read_records` | `doctype`, `filters`, `fields`, `limit`, `order_by` |
| `describe` | `doctype`, `name` (a record's fields, permissions and actions) |
| `create` | `doctype`, `records` (a list of dicts) |
| `update` | `doctype`, `names`, `values` |
| `call_api` | `method` (a whitelisted method's dotted path), `args` |
| `find_apis` | `query` |

## Check without a model

```
$ bench --site trial.evals.localhost flow-eval check frappe
+----------+--------+--------+
| case     | result | steps  |
+----------+--------+--------+
| my_todos | ✓ pass | 1 step |
+----------+--------+--------+

1 of 1 cases pass
```

Each step runs through Flow's own tool callback as `USER`, exactly as a model's call would. The table has a row a case; under it, each failing step says what it expected and what the model would be given: a refusal, missing rows, an error that names no next step. A result over half the size at which Flow cuts it (51,200 bytes) gets a line of its own. `-v` lists every step with the size of its result. It exits 1 when a case fails. `check(run)` is never called here, since there is no reply: a pass means the `PATH` worked, not that the case would pass with a model.

## Run with a model

```
$ bench --site trial.evals.localhost flow-eval run frappe --skill print-formats --max-cost 0.10
Running 6 chats one after another; stops at $0.10.
Skill frappe/print-formats · GPT-6 Luna · frappe 03a7d0cc1f · 1 case, 3 runs each

+----------+---------+------+--------+
| case     | without | with | change |
+----------+---------+------+--------+
| my_todos | ✓✓✓     | ✓✓✓  | same   |
+----------+---------+------+--------+
0 better · 0 unclear · 1 same · 0 worse · passed 3 of 3 without, 3 of 3 with

$0.003 of $0.10 · tokens a run (median): 20,524 without, 20,873 with · saved in sites/trial.evals.localhost/private/flow-evals/latest.*
```

Each case's `ASK` goes through Flow's chat API as `USER`, with tool calls approved, 3 times (`--runs`). With `--skill`, every case runs with that skill off and on, saved as `<label>.without` and `<label>.with`. Each run is a mark, in run order: `✓` passed, `✗` failed, `!` an error (`p` and `f` where the terminal cannot show `✓` and `✗`); past 10 runs the cell shows counts. A second table groups the failures by case, arm and reason. When a case is `unclear`, the command to run it again 6 times is printed whole. A case that has nothing to do with the skill, as here, should come out `same`.

How a case is called:

| Word | When |
|---|---|
| `better` | the second arm passed more, and a one-sided Fisher exact test on the two pass counts gives p ≤ 0.05: at 3 runs only 0/3 against 3/3, at 6 runs 0/6 against 4/6 or 1/6 against 5/6 |
| `worse` | the same the other way round |
| `same` | both arms passed every run, or both failed every run |
| `unclear` | anything else, or a run ended in an `error` (the provider's or the case's own code); the output prints the command that runs them again 6 times |

A run that times out (`--timeout`, 300 s), hits the iteration limit or is denied is a `fail`. Each run is saved as JSON in `sites/<site>/private/flow-evals/<label>/`, with the reply, the tool calls and their results, the usage, a hash of the prompt and each app's commit; `prompt.txt` holds the system prompt of the label's first run; `prompt_hash` tells you whether later runs were given the same one.

`flow-eval run --help` lists every option: `--skill`, `--runs`, `--only`, `--model`, `--label`, `--timeout` and `--max-cost`. `--max-cost` (1 dollar by default) stops the command once the runs have cost that much; it can overshoot by one run. Two provider errors in a row stop it too.

## A code change

`--skill` turns one skill off in the same checkout. For a change to code, run once on the base branch and once on yours, with labels, and compare:

```
git -C apps/raven switch develop
# restart the web server, and migrate if the schema differs
bench --site trial.evals.localhost flow-eval run raven --only missed_messages --label base --max-cost 0.10

git -C apps/raven switch pr-2407
# restart the web server, and migrate if the schema differs
bench --site trial.evals.localhost flow-eval run raven --skill raven --label pr2 --max-cost 0.40

bench --site trial.evals.localhost flow-eval compare base pr2.without
```

The cases are untracked files in `apps/raven/evals/`, so they stay put when the branch changes; commit them on both branches, or copy them in, if yours are tracked. The web server runs the tools, so restart it after a switch, and migrate when the schema changed. A change that is half skill and half code gives three arms: `base` on the base branch, and `pr.without` and `pr.with` from `flow-eval run myapp --skill myskill --label pr` on your branch. `compare base pr.without` is what the code did; the `--skill` table is what the skill added; `compare base pr.with` is the whole change.

```
$ bench --site trial.evals.localhost flow-eval run frappe --max-cost 0.10
$ bench --site trial.evals.localhost flow-eval compare latest latest.with
latest against latest.with · GPT-6 Luna · 1 case
latest: frappe c5ab20fcc0 · raven e2ae015c
latest.with: frappe c5ab20fcc0 · raven e2ae015c

+----------+--------+-------------+--------+
| case     | latest | latest.with | change |
+----------+--------+-------------+--------+
| my_todos | ✓✓✓    | ✓✓✓         | same   |
+----------+--------+-------------+--------+
0 better · 0 unclear · 1 same · 0 worse · passed 3 of 3 latest, 3 of 3 latest.with

$0.001 latest · $0.001 latest.with · tokens a run (median): 14,990 latest, 20,865 latest.with
```

## Limits

- One turn per case. No approval cards (every call is approved), no `read_screen` (no page is open), no background jobs.
- The restore puts back every table and keeps API discovery warm, and nothing else: not files, not Flow's memory and knowledge indexes, not an app's own search index, not an auto-increment's next value. A case that reads an index kept in a file rebuilds it in its `setup()` with the app's own function, such as `RavenSearch().build_index()` after `drop_index()`; otherwise Raven's search returns messages from an earlier run.
- Runs go one after another: about 16 s a run on GPT-6 Luna (median), plus about half a second to put the site back.
- MariaDB only.

## What it costs

On GPT-6 Luna, 51 runs of Raven's cases cost $0.105 in all: $0.0016 a run (median), about 71,000 tokens. So 12 cases run 3 times with and without a skill (72 runs) cost about $0.15 on Luna; a dearer model costs more in proportion. The one-time copy took 5.6 s on a site with frappe and Raven (333 tables).

The cost the command shows, and the one `--max-cost` stops on, is LiteLLM's estimate from its own price table, not your provider's bill. About 95% of a run's input is cache reads, which the table counts at a tenth of the input price: a provider that bills them in full charges about six times what the table shows (one of Raven's runs: $0.0069 shown, $0.042 at the full input price).
