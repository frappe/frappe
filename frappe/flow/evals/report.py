# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""The tables `flow-eval` prints, and the rule that calls a change better, same, worse or unclear."""

import json
import math
import re
import statistics
import sys
from pathlib import Path

import click

LABEL = re.compile(r"^[A-Za-z0-9_-]+$")
FOLDER = re.compile(r"^[A-Za-z0-9_-]+(\.with|\.without)?$")


def verdict(a: int, n_a: int, b: int, n_b: int, errors: int = 0) -> str:
	"""`a` of `n_a` counted runs passed in the first arm, `b` of `n_b` in the second. Better or
	worse when a one-sided Fisher exact test gives p <= 0.05: at 3 runs only 0/3 against 3/3."""
	if errors or not n_a or not n_b:
		return "unclear"
	if (a, b) in ((n_a, n_b), (0, 0)):
		return "same"
	if _fisher(a, n_a, b, n_b) <= 0.05:
		return "better"
	if _fisher(b, n_b, a, n_a) <= 0.05:
		return "worse"
	return "unclear"


def _fisher(a: int, n_a: int, b: int, n_b: int) -> float:
	"""The chance that the second arm passes `b` or more times if both arms were the same."""
	passed, total = a + b, n_a + n_b
	return sum(
		math.comb(passed, x) * math.comb(total - passed, n_b - x) for x in range(b, min(passed, n_b) + 1)
	) / math.comb(total, n_b)


MARKS = {"pass": "✓", "fail": "✗", "error": "!", "skipped": "\u2013"}
PLAIN = {"✓": "p", "✗": "f", "\u2013": "-", "·": "|", "…": "..."}
COLORS = {"pass": "green", "fail": "red", "error": "yellow", "better": "green", "worse": "red"}
MAX_MARKS = 10  # past this many runs a cell shows counts


def check_table(results: list[dict], verbose: bool = False) -> str:
	"""One row a case, then what each failing step expected and got."""
	from flow_harness.tools.builtins.common import DEFAULT_MAX_BYTES

	rows, notes = [["case", "result", "steps"]], []
	for r in results:
		word = {"pass": "pass", "fail": "fail", "error": "error"}.get(r["status"], "skipped")
		steps, last = r["steps"], (r["steps"] or [None])[-1]
		if word == "skipped":
			text = r["status"]
		elif word == "pass":
			refused = sum("refused" in step["word"] for step in steps)
			text = f"{len(steps)} step{'s' * (len(steps) != 1)}" + f", {refused} refused as expected" * bool(
				refused
			)
		elif last:
			text = f"step {last['n']} of {r['total']} {'failed' if word == 'fail' else 'raised an error'}"
		else:
			text = "setup() raised an error"
		rows.append([r["case"], f"{MARKS[word]} {_paint(word, word)}", text])
		if word in ("fail", "error"):
			if last:
				notes += [
					f"{r['case']}, step {last['n']}: {last['tool']} {last['target']}".rstrip(),
					*([f"  expected  {last['expected']}"] if last["expected"] else []),
					f"  got       {_first(last['got'], 200)}",
				]
			else:
				notes.append(f"{r['case']}, setup(): {r['detail']}")
		for step in steps:
			if step["bytes"] > DEFAULT_MAX_BYTES / 2:
				notes.append(
					f"{r['case']}, step {step['n']}: a {step['bytes']:,}-byte result; "
					f"one over {DEFAULT_MAX_BYTES:,} bytes is cut before the model sees it"
				)
	played = [r for r in results if r["status"] != "no PATH"]
	summary = f"{sum(r['status'] == 'pass' for r in played)} of {len(played)} cases pass"
	summary += f", {len(results) - len(played)} skipped" * (len(results) > len(played))
	tables = [_table(rows)]
	if verbose:
		steps = [
			[r["case"], f"{s['n']} {s['tool']} {s['target']}".rstrip(), s["word"], f"{s['bytes']:,}"]
			for r in results
			for s in r["steps"]
		]
		tables.append(_table([["case", "step", "result", "bytes"], *steps], right=3))
	return _out("\n\n".join([*tables, *(["\n".join(notes)] if notes else []), summary]))


def run_table(
	arms: dict[str, list[dict]],
	header: str,
	cost: str = "",
	saved: str = "",
	again: str = "",
) -> str:
	"""Marks for each arm's runs, a verdict column when there are two arms, then why runs failed."""
	names, two = list(arms), len(arms) == 2
	cases = sorted({r["case"] for records in arms.values() for r in records})
	shared = set.intersection(*({r["case"] for r in records} for records in arms.values()))
	rows, verdicts = [["case", *names, *(["change"] if two else [])]], {}
	for case in cases:
		runs = {n: sorted((r for r in arms[n] if r["case"] == case), key=lambda r: r["n"]) for n in names}
		row = [case, *(_marks(rs) for rs in runs.values())]
		if two and case in shared:
			counts = [(_passed(rs), _counted(rs)) for rs in runs.values()]
			errors = sum(len(rs) - c for rs, (_, c) in zip(runs.values(), counts, strict=True))
			verdicts[case] = verdict(*counts[0], *counts[1], errors)
		rows.append(row + ([_paint(verdicts.get(case, ""), verdicts.get(case, ""))] if two else []))
	counted = {n: [r for r in arms[n] if r["case"] in shared] for n in names}
	passed = ", ".join(f"{_passed(rs)} of {len(rs)}" + f" {n}" * two for n, rs in counted.items())
	words = " · ".join(
		f"{list(verdicts.values()).count(w)} {w}" for w in ("better", "unclear", "same", "worse")
	)
	parts = [header, _table(rows) + "\n" + (f"{words} · passed {passed}" if two else f"passed {passed}")]
	if failed := _failures(arms):
		parts.append(_table([["case", "arm" if two else "label", "runs", "why it failed"], *failed]))
	if again and (unclear := [c for c, v in verdicts.items() if v == "unclear"]):
		only = " ".join(f"--only {c}" for c in unclear)
		parts.append(
			f"Next: {len(unclear)} case{'s are' if len(unclear) > 1 else ' is'} unclear. Run "
			f"{'them' if len(unclear) > 1 else 'it'} 6 times:\n  {again} {only} --runs 6 --label again"
		)
	tokens = ", ".join(_tokens(rs) + f" {n}" * two for n, rs in counted.items())
	parts.append(" · ".join(p for p in (cost, f"tokens a run (median): {tokens}", saved) if p))
	return _out("\n\n".join(p for p in parts if p))


def _marks(records: list[dict]) -> str:
	if not records:
		return "-"
	if len(records) <= MAX_MARKS:
		return "".join(_paint(r["status"], MARKS[r["status"]]) for r in records)
	errors = len(records) - _counted(records)
	return f"{_passed(records)}/{len(records)} passed" + f", {errors} errors" * bool(errors)


def _failures(arms: dict[str, list[dict]]) -> list[list[str]]:
	"""One row for each case, arm and reason, with how many runs gave it."""
	groups: dict[tuple, int] = {}
	for name, records in arms.items():
		for r in records:
			if r["status"] != "pass":
				why = ("error: " if r["status"] == "error" else "") + _first(r["detail"] or "no detail", 100)
				groups[(r["case"], name, why)] = groups.get((r["case"], name, why), 0) + 1
	rows, previous = [], None
	for (case, name, why), count in sorted(
		groups.items(), key=lambda g: (g[0][0], list(arms).index(g[0][1]))
	):
		rows.append([case if case != previous else "", name, str(count), why])
		previous = case
	return rows


def _passed(records: list[dict]) -> int:
	return sum(r["status"] == "pass" for r in records)


def _counted(records: list[dict]) -> int:
	return sum(r["status"] != "error" for r in records)


def _tokens(records: list[dict]) -> str:
	counted = [
		(r["usage"].get("input_tokens") or 0) + (r["usage"].get("output_tokens") or 0)
		for r in records
		if r["status"] != "error"
	]
	return f"{statistics.median(counted) if counted else 0:,.0f}"


def spent(records: list[dict]) -> float:
	return sum(r["usage"].get("cost") or 0 for r in records)


def _first(text: str, limit: int) -> str:
	line = next((line.strip() for line in str(text).splitlines() if line.strip()), "")
	return line if len(line) <= limit else line[: limit - 1] + "…"


def _table(rows: list[list[str]], right: int | None = None) -> str:
	from terminaltables import AsciiTable

	table = AsciiTable(rows)
	if right is not None:
		table.justify_columns = {right: "right"}
	return table.table


def _paint(status: str, text: str) -> str:
	"""Green or red in a terminal; plain when piped. Table widths ignore the colour codes."""
	if status in COLORS and sys.stdout.isatty():
		return click.style(text, fg=COLORS[status])
	return text


def _out(text: str) -> str:
	"""The text, with plain letters for the marks when the terminal's encoding cannot show them."""
	encoding = getattr(sys.stdout, "encoding", None) or "ascii"
	try:
		text.encode(encoding)
	except (UnicodeEncodeError, LookupError):
		text = text.translate(str.maketrans(PLAIN)).encode("ascii", "replace").decode()
	return text


def read_folder(root: Path, name: str) -> list[dict]:
	if not FOLDER.match(name):
		raise click.ClickException(f"{name} is not a label.")
	files = sorted((root / name).glob("*.json"))
	if not files:
		existing = sorted(p.name for p in root.glob("*") if p.is_dir()) if root.exists() else []
		raise click.ClickException(f"No runs saved as {name}. Saved: {', '.join(existing) or 'none'}.")
	return [json.loads(path.read_text()) for path in files]


def compare(root: Path, first: str, second: str) -> str:
	arms = {name: read_folder(root, name) for name in (first, second)}
	models = {
		name: next(((r["model"] or {}).get("name") for r in rs if r["model"]), "?")
		for name, rs in arms.items()
	}
	runs = {name: max(r["n"] for r in rs) for name, rs in arms.items()}
	cases = len({r["case"] for rs in arms.values() for r in rs})
	model = " and ".join(dict.fromkeys(models.values()))
	header = [f"{first} against {second} · {model} · {cases} case{'s' * (cases != 1)}"]
	header += [
		f"{name}: " + " · ".join(f"{a} {sha}" for a, sha in rs[0]["commits"].items())
		for name, rs in arms.items()
	]
	if len(set(runs.values())) > 1:
		header.append("warning: the two have different numbers of runs per case")
	cost = " · ".join(f"${spent(rs):.3f} {name}" for name, rs in arms.items())
	return run_table(arms, "\n".join(header), cost=cost)
