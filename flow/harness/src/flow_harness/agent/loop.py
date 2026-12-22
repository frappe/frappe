"""The agent loop: ask the model, run the tools it asks for, repeat — until it stops
calling tools, a cap trips, or a gated tool pauses the run.

`run` and `resume` only yield events and raise errors. The session saves them as they
arrive, so the transcript the loop reads for the next model call is always current.

A tool call can be intercepted three ways, and they do different jobs:
  - `before_tool_call` / `after_tool_call`: plain in-process callbacks, never saved.
    `before` can change the arguments or answer the call itself; `after` can rewrite
    the result.
  - extension tool hooks (`inputs.extension_runtime`): block a call or rewrite its arguments
    before the confirm gate — so an approval prompt always shows what will actually
    run — and rewrite its result after it ran. A resumed approval re-checks blocking
    only: the approved arguments are never rewritten behind the approval.
  - the confirm gate: the durable pause. A gated call is not run — the loop finishes
    the turn, yields `ApprovalRequired` + `RunEnded(reason="paused")`, and returns.
    The pause is in the log, so `resume` can arrive later, from any client, even
    after a restart. In approval mode `auto`, the reviewer (`agent/auto_review.py`) gets the
    gated call first: allowed, it runs and its result records the verdict; else it
    pauses as usual, with the reason in its prompt. A `subagent` call is reviewed too,
    though it is not gated, so a task is judged before the child takes it as its own.

Order per call: bad arguments, before hook, extension hooks, confirm gate, then run it,
before the next call is looked at. Consecutive calls of tools marked `concurrent` are the
exception: they are held and run together once a call of another kind, or the end of the
turn's calls, follows.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any

from flow_harness.agent.auto_review import REVIEW_FAILED, Verdict, review_call
from flow_harness.agent.client_tools import call_client
from flow_harness.agent.compaction import (
	KEEP_RECENT_TOKENS,
	CompactionPlan,
	calculate_compaction_input_limit,
	compact_events,
	estimate_context_tokens,
	estimate_message_tokens,
	plan_all,
	plan_keep_recent,
)
from flow_harness.events import (
	AnyEvent,
	ApprovalRequired,
	AssistantMessage,
	AttachmentContent,
	Compaction,
	CompactionReason,
	PendingCall,
	ReasoningEffort,
	Retry,
	RunEnded,
	RunStarted,
	ToolCall,
	ToolResult,
	TranscriptMessage,
	Usage,
	UserMessage,
)
from flow_harness.extensions.hooks import PreToolUseDecision
from flow_harness.model import Model, ModelRequest, ProviderError, get_model
from flow_harness.model.auth import resolve_model_auth
from flow_harness.model.cancellation import ModelCancelled, await_with_cancellation, iterate_with_cancellation
from flow_harness.model.credentials import CredentialStore
from flow_harness.model.reasoning import reasoning_params
from flow_harness.session.config import SessionConfig
from flow_harness.session.transcript import PendingApproval
from flow_harness.tools import SubagentOutcome, Tool, ToolContext
from flow_harness.tools.builtins.common import DEFAULT_MAX_BYTES, DEFAULT_MAX_LINES, truncate
from flow_harness.tools.builtins.subagent import subagent
from flow_harness.tools.tool import display_template_variables

if TYPE_CHECKING:
	from flow_harness.extensions import ExtensionRuntime

_logger = logging.getLogger(__name__)
MAX_SAVED_BYTES = 5 * 1024 * 1024


@dataclass
class HookDecision:
	"""A `before_tool_call` hook's decision. If `result` is set the call is short-circuited
	(a policy block or a synthetic result); elif `args` is set the call's arguments are
	rewritten and it proceeds; both unset = proceed unchanged."""

	args: dict | None = None
	result: str | None = None
	is_error: bool = False


# before(call, ctx) -> HookDecision | None (sync or async); after(call, result) -> str | None
BeforeHook = Callable[[ToolCall, ToolContext], Any]
AfterHook = Callable[[ToolCall, ToolResult], Any]
# what a steering drain hands the loop: the next queued message, or None when drained
NextSteering = Callable[[], UserMessage | None]


@dataclass(frozen=True)
class _CallToRun:
	"""A call past every check, about to run."""

	call: ToolCall
	rewritten: bool  # a hook changed the arguments
	verdict: Verdict | None = None  # the reviewer let it through


@dataclass
class TokenBudget:
	"""What a run may spend, shared by a session and the sub-agents inside it.

	Attributes:
		limit: Ceiling on the running total; None for no ceiling.
		spent: Fresh input and output tokens so far. Adapters report cache reads
			within the input count, and providers discount them heavily, so they
			are taken back out; cache creation stays in, since it is charged.
	"""

	limit: int | None
	spent: int = 0

	def add(self, usage: Usage) -> None:
		self.spent += max(usage.input_tokens - usage.cache_read_tokens, 0) + usage.output_tokens

	@property
	def exhausted(self) -> bool:
		return self.limit is not None and self.spent >= self.limit


@dataclass(frozen=True)
class LoopInputs:
	"""Everything a run needs from its session, prepared once at admission.

	``messages`` is the live provider-facing transcript the session's reducer
	maintains; the loop only reads it. A child has its own config copy, but its
	approval gate reads the session's live approval mode through ``approval_config``.
	"""

	config: SessionConfig
	messages: list[TranscriptMessage]
	credential_store: CredentialStore
	abort: asyncio.Event
	model_name: str  # the session's effective selection at admission, not config
	credential_id: str | None = None
	reasoning_effort: ReasoningEffort | None = None
	approval_config: SessionConfig | None = None
	allowed_roots: tuple[str, ...] = ()
	ignore_hidden_files: bool = False
	read_only_roots: tuple[str, ...] = ()
	session_id: str = ""
	model: Model | None = None
	context_tokens: int | None = None
	context_message_count: int = 0
	next_steering: NextSteering | None = None
	before_tool_call: BeforeHook | None = None
	after_tool_call: AfterHook | None = None
	resolve_attachment: Callable[[str], bytes] | None = None
	store_image: Callable[[str, bytes], Awaitable[AttachmentContent]] | None = None
	# where a result too big to show whole is saved for read and grep
	results_dir: str | None = None
	run_subagent: (
		Callable[[LoopInputs, str, str, str | None, str | None], Awaitable[SubagentOutcome]] | None
	) = None
	server_tools: dict[str, Tool] | None = None
	extension_runtime: ExtensionRuntime | None = None
	budget: TokenBudget | None = None
	# a run that reaches max_turns asks the model once more with this, running no tools
	last_turn_prompt: str | None = None


_ABORTED = json.dumps(
	{"status": "aborted", "message": "Tool not executed. The run was aborted before this call ran."}
)
_NO_TURNS_LEFT = json.dumps({"status": "skipped", "message": "Tool not executed. No turns were left."})
_TRUNCATED = json.dumps(
	{
		"status": "truncated",
		"message": "Tool not executed.",
		"instruction": (
			"The response hit the output token limit, so these arguments may be "
			"incomplete. Re-issue the call with complete arguments."
		),
	}
)


async def run(message: UserMessage, inputs: LoopInputs) -> AsyncIterator[AnyEvent]:
	"""One new run: open the protocol, add the user message, then take turns."""
	yield RunStarted(run_id=uuid.uuid4().hex[:12])
	yield message
	async for event in _loop(inputs):
		yield event


async def compact(instructions: str | None, inputs: LoopInputs) -> AsyncIterator[AnyEvent]:
	"""One manual compaction as a full operation: summarize everything, fold, end."""
	yield RunStarted(run_id=uuid.uuid4().hex[:12])
	model = inputs.model or await _authenticated_model(inputs)
	await model.load_model_limits(inputs.abort)
	plan = plan_all(inputs.messages)
	if plan is None:
		raise RuntimeError("nothing to compact")
	async for event in compact_events(
		model,
		plan,
		compaction_reason="manual",
		cancellation=inputs.abort,
		summary_instructions=instructions,
		resolve_attachment=inputs.resolve_attachment,
		# thinking would use up the summary's output cap
		params=reasoning_params(inputs.model_name, "off"),
	):
		yield event
	yield RunEnded(reason="done")


async def resume(
	approval: PendingApproval, answers: dict[str, str], inputs: LoopInputs, *, stop_on_deny: bool = False
) -> AsyncIterator[AnyEvent]:
	"""Continue a paused run by settling its approval batch, then take turns.

	The session validates ``answers`` against the pending batch before calling this.
	Each answer maps a tool_call_id to a decision: "Approve" runs the tool, "Deny"
	skips it and the model replies to the user, or halts the run with ``stop_on_deny``,
	any other text redirects the model.
	"""
	yield RunStarted(run_id=uuid.uuid4().hex[:12])
	tools = inputs.server_tools or {}
	ctx = _tool_context(inputs)
	denied = False
	for pending in approval.calls:
		_raise_if_aborted(inputs.abort)
		call = ToolCall(id=pending.id, name=pending.name, arguments=pending.args)
		answer = answers[pending.id]
		if answer == "Approve":
			# A gate added since the pause still gets its veto; the approved arguments
			# run exactly as approved, so a resume-time rewrite is ignored.
			verdict = await _hook_verdict(call, ctx, inputs)
			if verdict.block:
				result = _result(call, _blocked(verdict.reason), is_error=True)
			else:
				result = await _run_call(_CallToRun(call, pending.rewritten), tools, ctx, inputs)
		else:
			# the reviewer trusts the answer in details, never content a tool could fake
			details: dict[str, object] = {"user_answer": answer}
			if pending.rewritten:
				details["effective_arguments"] = dict(call.args)
			if answer == "Deny":
				result = _result(call, _denied(pending.prompt), is_error=True, details=details)
				denied = True
			else:
				result = _result(call, _redirect(answer), details=details)
		_raise_if_aborted(inputs.abort)
		yield result

	if denied and stop_on_deny:
		yield RunEnded(reason="denied")
		return
	async for event in _loop(inputs):
		yield event


def tool_schemas(tools: dict[str, Tool], config: SessionConfig) -> list[dict]:
	"""The tools offered to the model; a client tool's display template stays out."""
	schemas = [tool.to_schema() for tool in tools.values()]
	for client_tool in config.client_tools:
		schemas.append({key: value for key, value in client_tool.items() if key != "display_template"})
	return schemas


async def _loop(inputs: LoopInputs) -> AsyncIterator[AnyEvent]:
	"""The turn core shared by `run` and `resume`."""
	config, abort = inputs.config, inputs.abort
	model = inputs.model or await _authenticated_model(inputs)
	params = reasoning_params(inputs.model_name, inputs.reasoning_effort)
	if config.auto_compact:
		await model.load_model_limits(abort)
	tools = inputs.server_tools or {}
	schemas = tool_schemas(tools, config)
	tool_display_templates = {
		tool.name: tool.display_template for tool in tools.values() if tool.display_template is not None
	}
	for client_tool in config.client_tools:
		if template := client_tool.get("display_template"):
			try:
				display_template_variables(template)
			except (TypeError, ValueError):
				continue  # a malformed one would end the run when rendered
			tool_display_templates[client_tool["function"]["name"]] = template
	ctx = _tool_context(inputs)

	budget = inputs.budget or TokenBudget(config.token_budget)
	reviewer = _Reviewer(inputs)
	context = _ContextTracker(
		usage_tokens=inputs.context_tokens,
		usage_message_count=inputs.context_message_count,
	)
	request = ModelRequest(
		messages=inputs.messages,
		tools=schemas,
		tool_display_templates=tool_display_templates,
		system_prompt=config.system_prompt or "",
		stream=config.stream,
		cancellation=abort,
		resolve_attachment=inputs.resolve_attachment,
		params=params,
	)
	for _ in range(config.max_turns):
		_raise_if_aborted(abort)
		for message in _drain(inputs.next_steering):
			yield message

		async for event in _counted_compaction(model, inputs, schemas, context, budget):
			yield event
		if budget.exhausted:
			yield RunEnded(reason="budget")
			return

		turn = _Turn()
		async for event in _checked_turn(model, request, inputs, context, budget, turn):
			yield event
		assistant = turn.assistant
		if assistant.stop_reason == "aborted":
			yield RunEnded(reason="aborted")
			return

		if not assistant.tool_calls:
			steered = False
			for message in _drain(inputs.next_steering):
				steered = True
				yield message
			if steered:
				continue
			yield RunEnded(reason="length" if assistant.stop_reason == "length" else "done")
			return

		if assistant.stop_reason == "length":
			# truncated arguments can still parse, so no call in this turn is safe to run
			for call in assistant.tool_calls:
				yield _result(call, _TRUNCATED, is_error=True)
		else:
			gated: list[PendingCall] = []
			async for event in _settle_calls(assistant.tool_calls, tools, ctx, inputs, gated, reviewer):
				if isinstance(event, Usage):  # a review's spend counts against the run
					budget.add(event)
				yield event
			if gated:  # free tools already ran; now wait for the human
				_raise_if_aborted(abort)
				yield ApprovalRequired(calls=gated)
				yield RunEnded(reason="paused")
				return

		if budget.exhausted:
			yield RunEnded(reason="budget")
			return

	if inputs.last_turn_prompt is None:
		yield RunEnded(reason="max_turns")
		return
	async for event in _last_turn(model, request, inputs, schemas, context, budget):
		yield event


async def _last_turn(
	model: Model,
	request: ModelRequest,
	inputs: LoopInputs,
	schemas: list[dict],
	context: _ContextTracker,
	budget: TokenBudget,
) -> AsyncIterator[AnyEvent]:
	"""One more turn past max_turns for the answer; any call it makes is closed unrun."""
	_raise_if_aborted(inputs.abort)
	async for event in _counted_compaction(model, inputs, schemas, context, budget):
		yield event
	if budget.exhausted:
		yield RunEnded(reason="budget")
		return
	yield UserMessage(content=inputs.last_turn_prompt or "")
	turn = _Turn()
	async for event in _checked_turn(model, request, inputs, context, budget, turn):
		yield event
	if turn.assistant.stop_reason == "aborted":
		yield RunEnded(reason="aborted")
		return
	for call in turn.assistant.tool_calls:
		yield _result(call, _NO_TURNS_LEFT, is_error=True)
	yield RunEnded(reason="max_turns")


@dataclass
class _Turn:
	"""Where `_checked_turn` leaves the model's reply."""

	assistant: AssistantMessage | None = None


async def _checked_turn(
	model: Model,
	request: ModelRequest,
	inputs: LoopInputs,
	context: _ContextTracker,
	budget: TokenBudget,
	turn: _Turn,
) -> AsyncIterator[AnyEvent]:
	"""`_counted_turn`, raising on a failed reply and closing the calls of an aborted one."""
	async for event in _counted_turn(model, request, inputs, context, budget):
		if isinstance(event, AssistantMessage):
			turn.assistant = event
		yield event
	if turn.assistant is None:
		raise RuntimeError("model stream ended without an assistant message")
	if turn.assistant.stop_reason == "error":
		raise RuntimeError(turn.assistant.error_message or "model response failed")
	if turn.assistant.stop_reason == "aborted":
		for call in turn.assistant.tool_calls:  # close any calls the aborted turn carries
			yield _result(call, _ABORTED, is_error=True)


async def _counted_compaction(
	model: Model, inputs: LoopInputs, schemas: list[dict], context: _ContextTracker, budget: TokenBudget
) -> AsyncIterator[AnyEvent]:
	"""`_auto_compact`, its usage counted against the budget."""
	async for event in _auto_compact(model, inputs, schemas, context):
		if isinstance(event, Usage):
			budget.add(event)
		yield event


async def _counted_turn(
	model: Model, request: ModelRequest, inputs: LoopInputs, context: _ContextTracker, budget: TokenBudget
) -> AsyncIterator[AnyEvent]:
	"""`_model_turn`, its usage counted against the budget and the context."""
	async for event in _model_turn(model, request, inputs, context):
		if isinstance(event, Usage):
			budget.add(event)
			if not event.standalone:
				context.observe_usage(event, len(inputs.messages))
				event = event.model_copy(update={"context_window": model.context_window})
		yield event


async def _auto_compact(
	model: Model, inputs: LoopInputs, schemas: list[dict], context: _ContextTracker
) -> AsyncIterator[AnyEvent]:
	"""Compact before a model call when the active context crosses its threshold."""
	config = inputs.config
	if not config.auto_compact or context.just_compacted:
		return
	system_prompt = config.system_prompt or ""
	compaction_threshold_tokens = _compact_threshold(config, model)
	if context.tokens(system_prompt, schemas, inputs.messages) <= compaction_threshold_tokens:
		return
	plan = _plan_compaction_preserving_recent_messages(
		inputs,
		model,
		system_prompt=system_prompt,
		tools=schemas,
	)
	if plan is None:
		return
	try:
		async for event in _compact_once(model, inputs, plan, "threshold", context):
			yield event
	except ModelCancelled:
		raise
	except Exception:
		return


async def _model_turn(
	model: Model, request: ModelRequest, inputs: LoopInputs, context: _ContextTracker
) -> AsyncIterator[AnyEvent]:
	"""One model turn. The first context overflow in a run compacts once and retries;
	every other failure propagates untouched."""
	terminal_seen = False
	try:
		async for event in iterate_with_cancellation(model.run(request), inputs.abort):
			terminal_seen = terminal_seen or isinstance(event, AssistantMessage)
			yield event
		return
	except ProviderError as error:
		if not (
			inputs.config.auto_compact
			and error.kind == "context_overflow"
			and not terminal_seen
			and not context.overflow_used
		):
			raise
		context.overflow_used = True
		plan = _plan_compaction_preserving_recent_messages(
			inputs,
			model,
			system_prompt=request.system_prompt,
			tools=request.tools,
		)
		if plan is None:
			raise
		try:
			async for event in _compact_once(model, inputs, plan, "overflow", context):
				yield event
		except ModelCancelled:
			raise
		except Exception:
			raise error from None
	# The failed request may already have streamed deltas. This is the existing UI
	# boundary that tells consumers to discard them before rendering the retry.
	yield Retry(status="started", attempt=2, max_attempts=2, kind="context_overflow")
	# the fold already shrank request.messages in place
	try:
		async for event in iterate_with_cancellation(model.run(request), inputs.abort):
			yield event
	except ProviderError as error:
		yield Retry(status="exhausted", attempt=2, kind=error.kind)
		raise


def _plan_compaction_preserving_recent_messages(
	inputs: LoopInputs,
	model: Model,
	*,
	system_prompt: str,
	tools: list[dict] | None,
) -> CompactionPlan | None:
	"""Keep the normal 20k tail, scaled to the room messages actually have."""
	compaction_threshold_tokens = min(
		_compact_threshold(inputs.config, model),
		calculate_compaction_input_limit(model),
	)
	non_message_tokens = estimate_context_tokens(system_prompt, tools, ())
	message_threshold_tokens = max(1, compaction_threshold_tokens - non_message_tokens)
	# Small windows need a smaller tail and room for the summary itself.
	keep_recent_tokens = min(
		KEEP_RECENT_TOKENS,
		max(1, message_threshold_tokens // 4),
	)
	return plan_keep_recent(inputs.messages, keep_recent_tokens=keep_recent_tokens)


def _compact_threshold(config: SessionConfig, model: Model) -> int:
	if config.compact_threshold_tokens is not None:
		return config.compact_threshold_tokens
	if model.auto_compact_threshold_tokens is not None:
		return model.auto_compact_threshold_tokens
	return calculate_compaction_input_limit(model)


async def _compact_once(
	model: Model,
	inputs: LoopInputs,
	plan: CompactionPlan,
	reason: CompactionReason,
	context: _ContextTracker,
) -> AsyncIterator[AnyEvent]:
	"""Run one compaction and update context after its durable event."""
	async for event in compact_events(
		model,
		plan,
		compaction_reason=reason,
		cancellation=inputs.abort,
		resolve_attachment=inputs.resolve_attachment,
		# thinking would use up the summary's output cap
		params=reasoning_params(inputs.model_name, "off"),
	):
		if isinstance(event, Compaction):
			context.mark_compacted()
		yield event


@dataclass
class _ContextTracker:
	"""Provider context usage plus guards that prevent compaction loops."""

	usage_tokens: int | None = None
	usage_message_count: int = 0
	just_compacted: bool = False
	overflow_used: bool = False

	def observe_usage(self, usage: Usage, message_count: int) -> None:
		# A completed model turn is enough to permit a later compaction even when the
		# provider omits token counts and yields an empty Usage event.
		self.just_compacted = False
		reported = usage.input_tokens + usage.output_tokens
		if reported > 0:
			self.usage_tokens = reported
			self.usage_message_count = message_count

	def mark_compacted(self) -> None:
		self.usage_tokens = None
		self.just_compacted = True

	def tokens(self, system_prompt: str, tools: list[dict], messages: list[TranscriptMessage]) -> int:
		if self.usage_tokens is None:
			return estimate_context_tokens(system_prompt, tools, messages)
		trailing = sum(estimate_message_tokens(m) for m in messages[self.usage_message_count :])
		return self.usage_tokens + trailing


async def _settle_calls(
	calls: tuple[ToolCall, ...],
	tools: dict[str, Tool],
	ctx: ToolContext,
	inputs: LoopInputs,
	gated: list[PendingCall],
	reviewer: _Reviewer,
) -> AsyncIterator[AnyEvent]:
	"""Settle one turn's tool calls in order: hooks, the gate, then the run. Consecutive
	`concurrent` tools are held and run together; a gated call lands in `gated` for the
	approval pause instead of running."""
	batch: list[_CallToRun] = []
	for call in calls:
		_raise_if_aborted(inputs.abort)
		if batch and not _concurrent(call, tools):  # a plain call waits for the held batch to finish
			async for result in _run_batch(batch, tools, ctx, inputs):
				yield result
			batch = []
		runnable: list[_CallToRun] = []
		async for event in _settle_call(call, tools, ctx, inputs, gated, runnable, reviewer):
			yield event
		if not runnable:
			continue
		if _concurrent(call, tools):
			batch.append(runnable[0])
		else:
			yield await _run_call(runnable[0], tools, ctx, inputs)
	if batch:
		async for result in _run_batch(batch, tools, ctx, inputs):
			yield result


def _concurrent(call: ToolCall, tools: dict[str, Tool]) -> bool:
	tool = tools.get(call.name)
	return tool is not None and tool.concurrent


async def _run_batch(
	batch: list[_CallToRun], tools: dict[str, Tool], ctx: ToolContext, inputs: LoopInputs
) -> AsyncIterator[ToolResult]:
	"""Run a batch together, yielding each result as it lands; leaving early cancels the rest."""
	tasks = [asyncio.create_task(_run_call(runnable, tools, ctx, inputs)) for runnable in batch]
	try:
		for finished in asyncio.as_completed(tasks):
			yield await finished
	finally:
		for task in tasks:
			task.cancel()
		await asyncio.gather(*tasks, return_exceptions=True)


async def _run_call(
	runnable: _CallToRun, tools: dict[str, Tool], ctx: ToolContext, inputs: LoopInputs
) -> ToolResult:
	call = runnable.call
	result = await _finished_call(call, tools, ctx, inputs)
	if runnable.rewritten:  # the durable ToolCall keeps the model's arguments; record what ran
		result = result.model_copy(
			update={"details": {**result.details, "effective_arguments": dict(call.args)}}
		)
	if runnable.verdict is not None:  # kept in the transcript for audit; the chat shows nothing
		result = result.model_copy(update={"details": {**result.details, "review": {"decision": "allow"}}})
	return result


async def _settle_call(
	call: ToolCall,
	tools: dict[str, Tool],
	ctx: ToolContext,
	inputs: LoopInputs,
	gated: list[PendingCall],
	runnable: list[_CallToRun],
	reviewer: _Reviewer,
) -> AsyncIterator[AnyEvent]:
	"""Take one tool call up to its run: bad-args feedback, before-hook, extension hooks,
	confirm gate, and in auto mode the reviewer, which also judges every delegation. A call
	that may run lands in `runnable`; one waiting for the user in `gated`."""
	if call.error:  # model emitted malformed args — feed the error back so it can retry
		yield _result(call, call.error, is_error=True)
		return

	if inputs.before_tool_call is not None:
		decision = await _maybe_await(inputs.before_tool_call(call, ctx), inputs.abort)
		_raise_if_aborted(inputs.abort)
		if decision is not None and decision.result is not None:
			yield _capped(_result(call, decision.result, is_error=decision.is_error))
			return
		if decision is not None and decision.args is not None:
			call = call.model_copy(update={"arguments": decision.args})

	# Extension hooks run before the gate so an approval prompt (and the durable
	# PendingCall) always shows the arguments that will actually run.
	rewritten = False
	verdict = await _hook_verdict(call, ctx, inputs)
	if verdict.block:
		yield _result(call, _blocked(verdict.reason), is_error=True)
		return
	if verdict.arguments is not None:
		call = call.model_copy(update={"arguments": dict(verdict.arguments)})
		rewritten = True
	reviewer.call_args_by_id[call.id] = call.args

	# A delegation is reviewed in auto mode though it is not gated: its task text is judged
	# against the user's words here, and the child then takes that task as its instruction.
	delegating = _approval_mode(inputs) == "auto" and call.name == subagent.name and call.name in tools
	if delegating or _needs_confirmation(inputs, call.name, tools):
		prompt, needs_user = await _confirmation_prompt(call, tools, inputs)
		_raise_if_aborted(inputs.abort)
		if prompt is None:
			runnable.append(_CallToRun(call, rewritten))
			return
		if _approval_mode(inputs) == "auto" and not needs_user:
			verdict, usage = await reviewer.review(call, tools)
			_raise_if_aborted(inputs.abort)
			if usage is not None:
				yield usage
			if verdict.allowed:
				runnable.append(_CallToRun(call, rewritten, verdict))
				return
			prompt = f"{prompt}\n\nNot auto-approved: {verdict.reason}"
		gated.append(
			PendingCall(id=call.id, name=call.name, args=call.args, prompt=prompt, rewritten=rewritten)
		)
		return
	runnable.append(_CallToRun(call, rewritten))


async def _hook_verdict(call: ToolCall, ctx: ToolContext, inputs: LoopInputs) -> PreToolUseDecision:
	"""One extension `tool_call` dispatch; an empty verdict when no extension hooks exist."""
	if inputs.extension_runtime is None or not inputs.extension_runtime.has_tool_hooks:
		return PreToolUseDecision()
	verdict = await await_with_cancellation(
		inputs.extension_runtime.run_tool_call_hooks(call, ctx), inputs.abort
	)
	_raise_if_aborted(inputs.abort)
	return verdict


async def _finished_call(
	call: ToolCall, tools: dict[str, Tool], ctx: ToolContext, inputs: LoopInputs
) -> ToolResult:
	"""Dispatch one approved call, run extension result hooks, give the after-hook its say."""
	_raise_if_aborted(inputs.abort)
	result = await await_with_cancellation(_dispatch(call, tools, ctx, inputs), inputs.abort)
	_raise_if_aborted(inputs.abort)
	dispatched = result.content
	if inputs.extension_runtime is not None and inputs.extension_runtime.has_tool_hooks:
		result = await await_with_cancellation(
			inputs.extension_runtime.run_tool_result_hooks(call, result), inputs.abort
		)
		_raise_if_aborted(inputs.abort)
	if inputs.after_tool_call is not None:
		rewritten = await _maybe_await(inputs.after_tool_call(call, result), inputs.abort)
		_raise_if_aborted(inputs.abort)
		if rewritten is not None:
			result = result.model_copy(update={"content": rewritten})
	changed = result.content != dispatched
	saved = None
	if inputs.results_dir and "read" in (inputs.server_tools or {}) and _over_cap(result, changed=changed):
		try:
			saved = await asyncio.to_thread(_save_result, inputs.results_dir, call.id, result.content)
		except OSError:
			_logger.warning("Could not save the whole result of call %s", call.id, exc_info=True)
	return _capped(result, changed=changed, saved=saved)


async def _dispatch(
	call: ToolCall, tools: dict[str, Tool], ctx: ToolContext, inputs: LoopInputs
) -> ToolResult:
	try:
		tool = tools.get(call.name)
		if tool is not None:
			# Tool.__call__ validates/coerces args; the context names the call for tools that need it
			outcome = await tool(**call.args, ctx=replace(ctx, tool_call_id=call.id))
			return _result(
				call,
				outcome.content,
				is_error=outcome.is_error,
				details=outcome.details,
				attachments=outcome.attachments,
			)
		if inputs.config.callback_url:
			response = await call_client(inputs.config, inputs.session_id, call, mode="execute")
			return _result(call, response.get("content", ""), is_error=bool(response.get("is_error", False)))
		return _result(call, f"[unknown tool: {call.name}]", is_error=True)
	except Exception as error:  # tool errors go back to the model, not the floor
		return _result(call, f"[tool error: {error}]", is_error=True)


def _over_cap(result: ToolResult, *, changed: bool) -> bool:
	"""Too big to show whole, and not already cut by its tool unless a hook changed it."""
	if "truncation" in result.details and not changed:
		return False
	content = result.content
	return content.count("\n") >= DEFAULT_MAX_LINES or len(content.encode()) > DEFAULT_MAX_BYTES


def _save_result(directory: str, call_id: str, content: str) -> tuple[str, bool]:
	"""Write a result, up to MAX_SAVED_BYTES, where read and grep can reach it; return its path
	and whether it is whole. JSON goes one value per line, since a tool's JSON arrives as a
	single line that read cannot page through."""
	os.makedirs(directory, mode=0o700, exist_ok=True)
	# providers may reuse a call id across turns, or send none
	name = re.sub(r"[^A-Za-z0-9_-]", "_", call_id)
	path = os.path.join(directory, f"{name}-{uuid.uuid4().hex[:8]}.txt")
	if len(content) <= MAX_SAVED_BYTES:
		try:
			content = json.dumps(json.loads(content), indent=1, ensure_ascii=False)
		except ValueError:
			pass
	data = content.encode()
	whole = len(data) <= MAX_SAVED_BYTES
	if not whole:
		data = data[:MAX_SAVED_BYTES].rsplit(b"\n", 1)[0]
	with open(path, "wb") as file:
		file.write(data)
	return path, whole


def _capped(
	result: ToolResult, *, changed: bool = False, saved: tuple[str, bool] | None = None
) -> ToolResult:
	"""Cut an oversized result to its start and end, unless its tool already cut it and
	no hook changed it."""
	if not _over_cap(result, changed=changed):
		return result
	_, truncation = truncate(result.content, keep="head")
	lines, size = DEFAULT_MAX_LINES // 5, DEFAULT_MAX_BYTES // 5  # the end gets a fifth of the budget
	head, head_cut = truncate(result.content, keep="head", max_lines=lines * 4, max_bytes=size * 4)
	tail, tail_cut = truncate(result.content, keep="tail", max_lines=lines, max_bytes=size)
	note = (
		f"[Cut the middle: showing the first {_size(len(head.encode()))} and the last "
		f"{_size(len(tail.encode()))} of {_size(truncation['total_bytes'])}. "
		+ (
			f"{'The whole result' if saved[1] else f'The first {_size(MAX_SAVED_BYTES)} of the result'} "
			f"is saved in {saved[0]}: read it in parts with read's offset and limit, "
			"or find lines in it with grep. "
			if saved
			else "To see more, call again asking for less: fewer fields, filters, a limit or a count. "
		)
		+ "Don't repeat a call that changed data.]"
	)
	shown = head_cut["output_lines"] + tail_cut["output_lines"]
	truncation["output_lines"] = min(shown, truncation["total_lines"])  # both ends may hold part of one line
	return result.model_copy(
		update={
			"content": f"{head}\n\n{note}\n\n{tail}",
			"details": {**result.details, "truncation": truncation},
		}
	)


def _size(n: int) -> str:
	return f"{n / 1024**2:.1f} MB" if n >= 1024**2 else f"{max(1, round(n / 1024))} KB"


async def _confirmation_prompt(
	call: ToolCall, tools: dict[str, Tool], inputs: LoopInputs
) -> tuple[str | None, bool]:
	"""Build the human-facing approval prompt. Server tools may define their own via
	`Tool.confirm_prompt`; client tools can supply one over the callback, or answer
	`{"requires_confirmation": false}` for a call that needs no approval (None); else generic.
	The second value is the client's `needs_user`: the card itself takes the user's input, so
	no reviewer may answer it for them."""
	tool = tools.get(call.name)
	if tool is not None and tool.confirm_prompt is not None:
		try:
			if prompt := tool.confirm_prompt(call.args):  # only a client may say no card is needed
				return prompt, False
		except Exception:
			pass
	if inputs.config.callback_url and call.name not in tools:
		try:
			response = await await_with_cancellation(
				call_client(inputs.config, inputs.session_id, call, mode="confirm"), inputs.abort
			)
			if response.get("requires_confirmation") is False:
				return None, False
			if response.get("prompt"):
				return response["prompt"], bool(response.get("needs_user"))
		except ModelCancelled:
			raise
		except Exception:
			pass
	return f"Approve `{call.name}`?\n\n" + json.dumps(call.args, indent=2, default=str), False


def _needs_confirmation(inputs: LoopInputs, name: str, tools: dict[str, Tool]) -> bool:
	"""Approval mode is the session's live setting; the confirm list is the run's own."""
	if _approval_mode(inputs) == "auto_approve":
		return False
	if name in inputs.config.confirm_tools:
		return True
	tool = tools.get(name)
	return bool(tool and tool.requires_confirmation)


def _approval_mode(inputs: LoopInputs) -> str:
	return (inputs.approval_config or inputs.config).approval_mode


class _Reviewer:
	"""The run's auto-reviewer: its model is built on the first gated call, then kept."""

	def __init__(self, inputs: LoopInputs) -> None:
		self._inputs = inputs
		self._model: Model | None = None
		self._tool_definitions: dict[str, dict] | None = None
		self.call_args_by_id: dict[str, dict] = {}  # what each call will run with, after any hook rewrite

	async def review(self, call: ToolCall, tools: dict[str, Tool]) -> tuple[Verdict, Usage | None]:
		inputs = self._inputs
		try:
			if self._model is None:
				self._model = await _review_model(inputs)
			if self._tool_definitions is None:
				self._tool_definitions = {
					s["function"]["name"]: s for s in tool_schemas(tools, inputs.config)
				}
			return await await_with_cancellation(
				review_call(
					self._model,
					inputs.messages,
					call.id,
					call.name,
					call.args,
					self._tool_definitions,
					inputs.config.review_instructions,
					self.call_args_by_id,
				),
				inputs.abort,
			)
		except ModelCancelled:
			raise
		except Exception:  # fail closed: the user decides
			_logger.warning("Auto-review of call %s failed", call.id, exc_info=True)
			return Verdict(False, REVIEW_FAILED), None


async def _review_model(inputs: LoopInputs) -> Model:
	"""The small model with its own credentials, else the session's; reasoning off."""
	small = inputs.config.small_model
	name = small.model if small else inputs.model_name
	auth = await await_with_cancellation(
		resolve_model_auth(
			name,
			inputs.credential_store,
			provider_id=None if small else inputs.credential_id,
			api_key=small.api_key if small else inputs.config.api_key,
			api_base=small.api_base if small else inputs.config.api_base,
		),
		inputs.abort,
	)
	return get_model(
		name,
		api_key=auth.api_key,
		api_base=auth.base_url,
		headers=auth.headers,
		params={
			**(small.model_params if small else inputs.config.model_params),
			**(reasoning_params(name, "off") or {}),
		},
		refresh_auth=auth.refresh,
		api=(small.api if small else inputs.config.api) or auth.api,
		session_id=inputs.session_id,
	)


async def _authenticated_model(inputs: LoopInputs) -> Model:
	auth = await await_with_cancellation(
		resolve_model_auth(
			inputs.model_name,
			inputs.credential_store,
			provider_id=inputs.credential_id,
			api_key=inputs.config.api_key,
			api_base=inputs.config.api_base,
		),
		inputs.abort,
	)
	_raise_if_aborted(inputs.abort)
	return get_model(
		inputs.model_name,
		api_key=auth.api_key,
		api_base=auth.base_url,
		headers=auth.headers,
		params=inputs.config.model_params,
		refresh_auth=auth.refresh,
		api=inputs.config.api or auth.api,
		session_id=inputs.session_id,
	)


def _tool_context(inputs: LoopInputs) -> ToolContext:
	return ToolContext(
		cwd=inputs.config.cwd,
		allowed_roots=inputs.allowed_roots,
		ignore_hidden_files=inputs.ignore_hidden_files,
		read_only_roots=inputs.read_only_roots,
		abort=inputs.abort,
		store_image=inputs.store_image,
		# the runner needs this run's inputs; a tool only names the call, task, agent and child
		run_subagent=partial(inputs.run_subagent, inputs) if inputs.run_subagent is not None else None,
		web_search=inputs.config.web_search,
	)


def _drain(next_steering: NextSteering | None) -> Iterator[UserMessage]:
	if next_steering is None:
		return
	while (text := next_steering()) is not None:
		yield text


def _blocked(reason: str | None) -> str:
	return json.dumps({"status": "blocked", "message": reason or "Blocked by an extension."})


def _denied(prompt: str) -> str:
	"""The decision envelope of a denied call. `action` is the first line of its approval
	prompt, the words the user said no to."""
	return json.dumps(
		{
			"status": "denied",
			"message": "User denied this tool call. It was not executed.",
			"action": prompt.split("\n", 1)[0].strip(),
			"instruction": (
				"Do not retry it or try another way. In one short reply, say in the user's words "
				"what was not done, without naming tools, functions or code, and ask whether "
				"they want to change anything."
			),
		}
	)


def _redirect(feedback: str) -> str:
	return json.dumps(
		{
			"status": "redirect",
			"message": "Tool not executed.",
			"user_feedback": feedback,
			"instruction": "The user wants changes before this proceeds. Adjust and try again.",
		}
	)


def _result(
	call: ToolCall,
	content: str,
	*,
	is_error: bool = False,
	details: dict | None = None,
	attachments: list[AttachmentContent] | None = None,
) -> ToolResult:
	return ToolResult(
		tool_call_id=call.id,
		name=call.name,
		content=content,
		is_error=is_error,
		details=details or {},
		attachments=attachments or [],
	)


async def _maybe_await(value: Any, abort: asyncio.Event) -> Any:
	return await await_with_cancellation(value, abort) if inspect.isawaitable(value) else value


def _raise_if_aborted(abort: asyncio.Event) -> None:
	if abort.is_set():
		raise ModelCancelled
