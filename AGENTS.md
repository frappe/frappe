# Agent instructions

Frappe is a web framework: Python backend, MariaDB or Postgres, and the desk: the JavaScript UI where signed-in users work with forms, lists, reports and workspaces. ERPNext, HRMS, CRM and other apps are built on it, so every change here affects them.

## Layout

- `frappe/`: the Python package. `model/`, `database/`, `utils/` and `core/` are the framework core, `desk/` is the server side of the desk, `patches.txt` lists data patches.
- `frappe/public/`: desk JavaScript and styles, bundled by `esbuild/`. Forms, lists and controls are under `js/frappe/`.
- `ui/`: `@framework/ui`, Vue components that need the Frappe backend, shared by Studio and other apps.
- `studio/`: Studio, a visual builder for Vue apps on Frappe data. `studio/frontend/` is the editor; its Python package is `frappe/studio/`.
- `flow/`: Flow, an AI assistant inside a Frappe site and a Python framework for agents and tools. `flow/frontend/` is its UI; its Python package is `frappe/flow/`.
- `realtime/`: the Node Socket.IO server that pushes live updates to the browser.
- `playwright/tests/`: UI tests.

## Commands

Run the `bench` commands from the bench folder. Run `pre-commit` from the Frappe checkout at `apps/frappe`. The package manager is `yarn`.

- Build desk assets: `bench build --app frappe`.
- Python tests: `bench --site <site> run-tests --app frappe --module <module>`.
- UI tests: `bench --site <site> run-ui-tests frappe`.
- Lint and format: `pre-commit run --files <changed files>`.

## Read this first, by task

- Fixing a bug from an issue or a report: [bug_fix.md](bug_fix.md), before you write code.
- Reviewing a pull request: [code_review.md](code_review.md), in order.
- Changing the Studio editor at `studio/frontend/` or its Python package at `frappe/studio/`: [studio/AGENTS.md](studio/AGENTS.md).
- Building or editing a Studio app or page (block trees, data bindings, page scripts, exported apps): [skills/studio-app-building/SKILL.md](skills/studio-app-building/SKILL.md).
- Creating or changing a print format: [skills/print-formats/SKILL.md](skills/print-formats/SKILL.md).
- Writing or changing Python tests, or fixing a flaky or order-dependent one: [skills/writing-tests/SKILL.md](skills/writing-tests/SKILL.md).
- Adding a feature, setting, DocType, hook or API, or doing a large refactor: get agreement in an issue first.

## Making the change

- Before you write a helper, control or CSS class, grep `frappe.utils`, `frappe.ui`, `frappe.model`, the desk components and the CSS for one that already does the job. Grep every function, CSS class, token and icon name you use before you use it. Never guess a name.
- Fix the cause, where the bad value is produced. Do not add a `try/except`, an `isinstance` check, an `if x:` guard or an `!important` where the error shows up. When one side sends a value the other side cannot use, find the contract between them (what the other callers send, what the code and its comments say each side expects) and fix the side that breaks it. If you cannot reach the cause, say so in the pull request.
- Grep the buggy expression across the repo and fix every copy: JS and Python, DocField and Custom Field, form, list, report and print, every caller of the function you change.
- Existing sites already have the bad data. When the bug wrote wrong rows or left orphan rows, add a patch to `patches.txt` that cleans them up.
- Before you remove a guard, override or fallback, read the commit that added it and prove every case it handled is gone.
- Grep the tests that call the function you changed, directly or through a wrapper such as a whitelisted method. Existing tests that rely on the old behaviour will fail, so update them in the same pull request. Never weaken a test to make your change pass: do not delete it, loosen an assertion, or move a case from rejected to accepted, unless the old behaviour is the bug. Then say so in the pull request.
- When you find dead code in the path, delete it. Do not build around it. Delete what your change leaves unused.
- Before you change a public function, whitelisted method, hook or JS API, grep its callers in frappe, erpnext and hrms. Add new arguments last, with a default. Never flip a default.
- Smallest correct diff. No reformatting, renames or moves in code you did not need to touch. One fix per pull request.
- No comments that narrate the code, the bug or your change ("Fix for #123", "now we also check ..."). Keep a short comment only for a non-obvious workaround. Some files already have long comments; do not copy that style.
- Use `frappe.read_doc` for a document you send to the user: it checks read permission and removes the fields the user cannot read. Use `frappe.get_doc` for a document you change. `frappe.read_doc` does not exist on `version-16`: in a backport, call `frappe.get_doc`, then `doc.check_permission("read")` and `doc.apply_fieldlevel_read_permissions()`.
- Business logic and validation on the server. Change DocType JSON through the UI, never by hand. Every user-facing string goes through `_()` or `__()`. Validation errors use `frappe.throw(msg, title=_(...))`.
- Desk UI: `frappe.utils.icon()`, `es-button`, `es-badge`, `var(--*)` tokens instead of literal values, no inline styles, no `!important`.
- Tests: new features come with a test that fails without the change. A bug fix gets one only when the fix is not obvious from the diff or the same bug has come back before; small, obvious fixes and CI or tooling changes ship without one. Run tests as a normal user, not Administrator, with `example.com` data. Do not mock the function that decides the result. Presentation-only changes ship with a before and after screenshot instead; text or markup a caller depends on is behaviour and still needs a test.

## Before you open the pull request

- Run `pre-commit run --files <changed files>`, and `bench --site <site> run-tests --app frappe --module <module>` for the code you touched. After you push, fix every CI failure your change causes.
- Review your diff against [code_review.md](code_review.md), section by section, and fix what you find. Maintainers review every pull request against it.
- Read the final diff line by line: no debug code, no unrelated files.
- List every comment line your diff adds (`git diff develop -U0 | grep -E '^\+\s*(#|//|/\*|\*)'`). Delete each one that says what the code does, what was wrong before, or why you changed it. That belongs in the pull request. Keep a docstring that tells callers something the signature does not, such as a limit or a side effect.
- Target `develop`. Backports go through Mergify. The title and every commit use [Conventional Commits](https://www.conventionalcommits.org/): `fix:`, `feat:`, `refactor:`, `perf:`, `chore:`, and `!` for a breaking change.

## The pull request description

A reviewer should know in twenty seconds what changed and how to check it. Fill in the template:

```
<one line: what was broken, as a user sees it>

- <why it happened: the cause>
- <what changed, as a user sees it>
- <how you tested it: the steps or the test you ran, or "not run">

Closes #<issue>
```

- A UI change needs a before and after screenshot or a short video.
- No checklist of steps you did not run. Do not paste the diff or name every file you touched.
- Keep the description in sync with the final diff.

## Never

- Claim you ran, reproduced or tested something you did not.
- Add a field, flag, setting or endpoint when an existing one already does the job.
- Put ERPNext, CRM or Drive logic inside the framework.
- Use `ignore_permissions=True` or a blanket role grant to fix a workflow.
- Commit inside document events.
- Add work to every request or desk boot for a rare case.
