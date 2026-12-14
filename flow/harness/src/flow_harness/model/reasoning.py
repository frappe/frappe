"""Hands the session's thinking level to the model.

Levels are pi's: off / minimal / low / medium / high / xhigh / max. Each model class turns
the level into its API's fields; Codex's is set here. None sends nothing.
"""

from __future__ import annotations

from typing import Any

from flow_harness.events import ReasoningEffort


def reasoning_params(model: str, effort: ReasoningEffort | None) -> dict[str, Any] | None:
	"""Request params for the given effort, or None to send nothing."""
	if effort is None:
		return None
	provider = model.split("/", 1)[0]
	if provider == "codex":
		if effort == "off":
			return None
		# Codex refuses "minimal" on every model
		effort = {"minimal": "low", "max": "xhigh"}.get(effort, effort)
		return {"reasoning": {"effort": effort, "summary": "auto"}}
	return {"reasoning_effort": effort}
