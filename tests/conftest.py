"""Shared fixtures and fake completion builders for the hejcode tests.

Everything here is offline: litellm is never called. Tests drive
ChatClient by replacing client.x_completion with one of the fake
builders, which yield SimpleNamespace chunks shaped like litellm stream
deltas (the same shape the real stream reports through litellm's
wrapper, minus the wrapper).

Payload inspection lives here too: RecordingCompletion captures the
messages list every fake completion call receives (deep-copied at call
time, so later history mutations cannot rewrite what was sent) and
check_payload() runs the structural invariants every payload must hold
-- the guards that keep long multi-round chats from drifting.
"""

from types import SimpleNamespace

import pytest

from hejcode.chats import Chat
from hejcode.client import ChatClient
from hejcode.settings import Settings
from hejcode.tools import Tools


@pytest.fixture(autouse=True)
def models():
	"""A populated model server list for every test (the real list comes
	from models.json, loaded only by main.main -- tests never read the
	file)."""
	old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
	Settings.MODELS = {
		"1234": {
			"url": "http://localhost:1234/v1",
			"api_key": "1234",
			"model_name_shard": "qwen3.8",
		},
		"1236": {
			"url": "http://localhost:1236/v1",
			"api_key": "1236",
			"model_name_shard": "qwen3.8",
		},
	}
	Settings.DEFAULT_MODEL_PORT = "1234"
	yield
	Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port


@pytest.fixture
def show_reasoning():
	"""Reasoning display on for one test (the shipped default is off:
	Settings.SHOW_REASONING = False)."""
	old = Settings.SHOW_REASONING
	Settings.SHOW_REASONING = True
	yield
	Settings.SHOW_REASONING = old


@pytest.fixture(autouse=True)
def quiet_logging():
	old = Settings.LOGGING_ENABLED
	Settings.LOGGING_ENABLED = False
	yield
	Settings.LOGGING_ENABLED = old


@pytest.fixture(autouse=True)
def fresh_edit_state():
	Tools.resetEditState()
	old_safety = Settings.SAFETY_MODE
	Settings.SAFETY_MODE = False
	yield
	Settings.SAFETY_MODE = old_safety
	Tools.resetEditState()

def make_client():
	"""A fresh ChatClient plus an empty systemless chat (standalone
	history manipulations); turns bind to client.chat."""
	client = ChatClient()
	chat = Chat(seed_system=False)
	return client, chat


def _delta(content=None, reasoning=None, tool_calls=None):
	"""One stream delta: content text, reasoning_content text and/or
	OpenAI-shaped tool-call fragments."""
	return SimpleNamespace(
		content=content,
		reasoning_content=reasoning,
		reasoning=None,
		tool_calls=tool_calls,
	)


def _tc_delta(index, tc_id, name, arguments):
	"""One delta carrying an OpenAI-shaped tool call fragment."""
	return SimpleNamespace(
		content=None,
		reasoning_content=None,
		reasoning=None,
		tool_calls=[
			SimpleNamespace(
				index=index,
				id=tc_id,
				function=SimpleNamespace(name=name, arguments=arguments),
			)
		],
	)


def _chunk(delta=None, usage=None):
	"""One fake litellm stream chunk (empty choices = usage-only)."""
	choices = [] if delta is None else [SimpleNamespace(delta=delta)]
	return SimpleNamespace(choices=choices, usage=usage)


def _usage(prompt_tokens):
	return SimpleNamespace(prompt_tokens=prompt_tokens)


def final_stream(chunks):
	"""A one-round fake completion: yields `chunks` on every call."""

	class _Stream:
		def __iter__(self):
			return iter(chunks)

	return lambda cancel, **params: _Stream()


def thinking_stream(rounds):
	"""A multi-round fake completion: `rounds` is a list of delta
	lists; the i-th call yields round i's chunks."""
	state = {"i": -1}

	def fake_completion(cancel, **params):
		state["i"] += 1
		chunks = [_chunk(delta) for delta in rounds[state["i"]]]

		class _Stream:
			def __iter__(self):
				return iter(chunks)

		return _Stream()

	return fake_completion


# --- payload recording and validation -----------------------------------------


class RecordingCompletion:
	"""A fake client.x_completion replacement that records what it is
	asked to send.

	`rounds` is a list of round specs, served in call order:
	  - a list of deltas -> streamed as that call's chunks
	  - an Exception instance -> raised instead (transient-failure
	    simulation: the round retries and the next spec is served)

	Every call deep-copies params["messages"] into .payloads (so later
	history appends cannot rewrite what was already sent) and the rest
	of the params into .calls. hooks: `on_call(i)` runs before call i
	(0-based) streams -- mid-turn pointer flips, cancels.
	"""

	def __init__(self, rounds, on_call=None):
		self.rounds = list(rounds)
		self.on_call = on_call
		self.payloads: list[list[dict]] = []
		self.calls: list[dict] = []
		self._i = -1

	def __call__(self, cancel=None, **params):
		self._i += 1
		if self.on_call is not None:
			self.on_call(self._i)
		self.payloads.append(
			[
				{
					k: (copy_deep(v) if isinstance(v, (dict, list)) else v)
					for k, v in msg.items()
				}
				for msg in params["messages"]
			]
		)
		self.calls.append(
			{k: v for k, v in params.items() if k != "messages"}
		)
		spec = self.rounds[self._i]
		if isinstance(spec, Exception):
			raise spec
		chunks = [_chunk(delta) for delta in spec]

		class _Stream:
			def __iter__(self):
				return iter(chunks)

		return _Stream()


def copy_deep(value):
	"""Minimal deep copy for the SimpleNamespace-free message values
	(dicts, lists, strings) history messages carry."""
	if isinstance(value, dict):
		return {k: copy_deep(v) for k, v in value.items()}
	if isinstance(value, list):
		return [copy_deep(v) for v in value]
	return value


def check_payload(payload):
	"""The structural invariants every messages payload sent to the
	completion endpoint must hold -- the long-chat drift guards:

	- the system prompt appears exactly once, first
	- roles are limited to the API-facing set
	- every tool result's tool_call_id belongs to the nearest preceding
	  assistant turn carrying tool_calls, is never reused, and the
	  window between that assistant turn and its results is interrupted
	  only by more tool results
	- assistant tool-call turns precede >=1 tool result
	- stored thinking/internal messages arrive translated:
	  labeled assistant turns with their Settings label prefix
	"""
	assert payload, "payload is empty"
	assert payload[0]["role"] == "system"
	assert payload[0]["content"] == Settings.SYSTEM_PROMPT
	assert sum(
		1 for m in payload if m.get("role") == "system"
	) == 1, "system prompt sent more than once"

	api_roles = {"system", "user", "assistant", "tool"}
	pending_ids: dict[str, None] | None = None  # unpaired tool-call ids
	seen_tc_ids: set[str] = set()  # ids are globally unique per payload
	for i, msg in enumerate(payload):
		role = msg.get("role")
		assert role in api_roles, f"role {role!r} not API-facing (index {i})"
		if role == "assistant":
			tcs = msg.get("tool_calls") or []
			if tcs:
				for tc in tcs:
					assert tc["type"] == "function"
					assert isinstance(tc["id"], str) and tc["id"]
					assert tc["id"] not in seen_tc_ids, (
						f"tool-call id {tc['id']!r} reused at index {i}"
					)
					seen_tc_ids.add(tc["id"])
					fn = tc["function"]
					assert isinstance(fn["name"], str) and fn["name"]
					assert isinstance(fn["arguments"], str)
				pending_ids = {tc["id"]: None for tc in tcs}
			else:
				pending_ids = None
		elif role == "tool":
			assert pending_ids is not None, (
				f"tool result at index {i} has no preceding tool-call turn"
			)
			tcid = msg.get("tool_call_id")
			assert tcid in pending_ids, (
				f"tool result {tcid!r} (index {i}) does not pair with a "
				"preceding assistant tool call"
			)
			del pending_ids[tcid]  # each id pairs exactly once
		if role == "assistant":
			# labeled stored roles (thinking/internal) arrive as
			# assistant turns; a turn carrying a known label stem
			# must carry the full, well-formed "stem: " prefix -- exact
			# translation is verified by payload == x_apiMessages(...)
			content = msg.get("content")
			if isinstance(content, str):
				stripped = content.lstrip()
				for label in (Settings.THINKING_LABEL,):
					if stripped.startswith(f"[{label}"):
						assert stripped.startswith(f"[{label}]: "), (
							f"malformed label at index {i}: {content[:40]!r}"
						)
	assert not pending_ids, (
		f"assistant tool call(s) {sorted(pending_ids)} never got results"
	)


def check_prefix_growth(payloads):
	"""Within one turn history only grows by appends, so every captured
	payload must be a strict prefix of the next one (nothing reordered,
	nothing dropped, nothing rewritten between rounds)."""
	for i in range(len(payloads) - 1):
		prev, nxt = payloads[i], payloads[i + 1]
		assert nxt[: len(prev)] == prev, (
			"payload history was rewritten between rounds"
		)
