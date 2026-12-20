"""History-vs-payload regression tests.

What the client stores in a chat's history must be exactly what reaches
the completion endpoint -- translated (thinking into
labeled API roles) but never dropped, duplicated, reordered or
rewritten, especially on long multi-round toolchain chats where every
round re-sends the whole conversation.

Everything runs offline: litellm is never called. Each test drives
ChatClient with a RecordingCompletion scripted round by round, snapshots
the history at every completion call, and validates

    payload == x_apiMessages(history-as-of-that-call)

plus the structural invariants of check_payload() (role set, system
prompt exactly once, tool_call_id pairing) and prefix growth between
rounds (nothing rewritten between rounds). Only the real tool dispatch
runs, so tool results in the faked rounds are genuine.
"""

import copy
import json
import threading

import pytest
from conftest import (
	RecordingCompletion,
	_delta,
	_tc_delta,
	check_payload,
	check_prefix_growth,
	make_client,
)

from hejcode.cancel import ClientCancelled
from hejcode.chatlog import ChatLog
from hejcode.chats import Chat
from hejcode.client import ChatClient
from hejcode.settings import Settings


def resolved(client, extra_ports=()):
	"""Seed the session model-id cache so no completion call touches
	the network for resolution."""
	client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
	for port in extra_ports:
		client._modelresolver._resolved[port] = (f"openai/model-{port}", True)


def snapshotted(recording, chat):
	"""Wire the recording so every completion call deep-snapshots the
	chat's history at the moment the request was issued; returns the
	snapshot list (parallel to recording.payloads)."""
	snaps = []

	def snap(_i):
		snaps.append(copy.deepcopy(chat.messages))

	recording.on_call = snap
	return snaps


def api_at_call(client, recording, chat):
	"""For each recorded call: the payload must be the faithful
	translation of the history as it stood when the call was made."""
	snaps = snapshotted(recording, chat)
	return snaps, lambda: [
		client.x_apiMessages(snap) for snap in snaps
	]


# --- long multi-round turn -----------------------------------------------------


class TestLongMultiRoundTurn:
	"""Three rounds, tool batches and thinking; the guards that keep
	long toolchains from drifting."""

	def test_roles_and_payloads(self, tmp_path, show_reasoning):
		fa = tmp_path / "fa.txt"
		fa.write_text("alpha\n")
		fb = tmp_path / "fb.txt"
		fb.write_text("beta\n")
		edit_args = json.dumps(
			{
				"path": str(fa),
				"operation": "replace",
				"start": 1,
				"text": "ALPHA",
			}
		)
		rounds = [
			[
				_delta(reasoning="plan the reads"),
				_tc_delta(0, "t1", "read_file", json.dumps({"path": str(fa)})),
				_tc_delta(1, "t2", "read_file", json.dumps({"path": str(fb)})),
			],
			[
				_delta(reasoning="now edit"),
				_tc_delta(0, "t3", "edit_file", edit_args),
			],
			[_delta(content="final answer")],
		]
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		rec = RecordingCompletion(rounds)
		client.x_completion = rec
		events = list(client.x_streamChat("fix the files"))

        # every captured payload holds the structural invariants
		for payload in rec.payloads:
			check_payload(payload)
		check_prefix_growth(rec.payloads)
		assert len(rec.payloads) == 3

        # history roles: thinking before each assistant turn, tool
        # results directly after their tool-call turn, one final answer
		roles = [m["role"] for m in chat.messages]
		assert roles == [
			"system",
			"user",
			"thinking",
			"assistant",
			"tool",
			"tool",
			"thinking",
			"assistant",
			"tool",
			"assistant",
		]
        # tool results pair with the ids their assistant turn named
		assert chat.messages[3]["tool_calls"][0]["id"] == "t1"
		assert chat.messages[4]["tool_call_id"] == "t1"
		assert chat.messages[5]["tool_call_id"] == "t2"
		assert chat.messages[7]["tool_calls"][0]["id"] == "t3"
		assert chat.messages[8]["tool_call_id"] == "t3"
        # tool-call assistant turns carry no text; the final one does
		assert chat.messages[3]["content"] is None
		assert chat.messages[7]["content"] is None
		assert chat.messages[9]["content"] == "final answer"
		# tool results keep the real dispatch outputs in history (the
		# model must see them) even though SHOW_TOOL_RESULTS defaults
		# off -- hiding is pane + log only
		assert "alpha" in chat.messages[4]["content"]
		assert "beta" in chat.messages[5]["content"]
		assert chat.messages[8]["content"].startswith("ok:")
		# the turn delivered its events
		kinds = [k for k, _ in events]
		assert kinds[0] == "thinking" or "thinking" in kinds
		assert ("tool_start", [("read_file", {"path": str(fa)}),
							   ("read_file", {"path": str(fb)})]) in events
		assert events[-1] == ("done", None)

	def test_payload_is_history_at_call_time(self, tmp_path):
		fa = tmp_path / "fa.txt"
		fa.write_text("alpha\n")
		rounds = [
			[_tc_delta(0, "t1", "read_file", json.dumps({"path": str(fa)}))],
			[_delta(content="done")],
		]
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		rec = RecordingCompletion(rounds)
		client.x_completion = rec
		snaps, _ = api_at_call(client, rec, chat)
		list(client.x_streamChat("go"))

        # the payload sent at every call was exactly the history as it
        # stood at that call, translated
		for snap, payload in zip(snaps, rec.payloads):
			assert payload == client.x_apiMessages(snap)
        # the final round's payload is the history minus the final
        # assistant message (appended only after the stream ends)
		assert rec.payloads[-1] == client.x_apiMessages(
			chat.messages[:-1]
		)


# --- consecutive turns on a long chat ------------------------------------------


class TestTurnAccumulation:
	def test_three_turns_nothing_lost_or_reordered(self, tmp_path):
		f = tmp_path / "f.txt"
		f.write_text("data\n")
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		rec = RecordingCompletion(
			[
				[_delta(content="answer one")],
				[_tc_delta(0, "t1", "read_file", json.dumps({"path": str(f)}))],
				[_delta(content="answer two")],
				[_delta(content="answer three")],
			]
		)
		client.x_completion = rec
		list(client.x_streamChat("turn one"))
		list(client.x_streamChat("turn two"))
		list(client.x_streamChat("turn three"))

		for payload in rec.payloads:
			check_payload(payload)
        # history only grows by appends: every payload (including
        # across turn boundaries) is a prefix of the next
		check_prefix_growth(rec.payloads)
		roles = [m["role"] for m in chat.messages]
		assert roles == [
			"system",
			"user",
			"assistant",
			"user",
			"assistant",
			"tool",
			"assistant",
			"user",
			"assistant",
		]
        # each turn's content appears exactly once
		contents = [
			m.get("content") or "" for m in chat.messages
		] + [tc["function"]["name"] for m in chat.messages for tc in m.get("tool_calls") or []]
		for text in ("turn one", "answer one", "turn two", "answer two",
					 "turn three", "answer three"):
			assert contents.count(text) == 1, text
        # the last turn's final payload = full history minus its final
        # assistant message
		assert rec.payloads[-1] == client.x_apiMessages(
			chat.messages[:-1]
		)


# --- round-boundary injection ---------------------------------------------------


class TestBoundaryInjection:
	def test_queued_users_injected_at_round_boundary(self):
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		# while round 0 streams, the user queues two messages
		pending = []

		def take_pending():
			out, pending[:] = pending[:], []
			return out

		def arrive_during_round_one(i):
			if i == 0:
				pending.extend(["queued one", "queued two"])

		rec = RecordingCompletion(
			[
				[_tc_delta(0, "t1", "read_file", json.dumps({"path": "/dev/null"}))],
				[_delta(content="final")],
			],
			on_call=arrive_during_round_one,
		)
		client.x_completion = rec
		list(
			client.x_streamChat(
				"go", take_pending=take_pending
			)
		)
		roles = [m["role"] for m in chat.messages]
		assert roles == [
			"system",
			"user",
			"assistant",
			"tool",
			"user",
			"user",
			"assistant",
		]
		assert [m["content"] for m in chat.messages[4:6]] == [
			"queued one",
			"queued two",
		]
		# round 1 already saw the queued input, right after the tool
		# results of round 0
		p1 = rec.payloads[1]
		check_payload(p1)
		kinds = [m["role"] for m in p1]
		assert kinds[3:] == [
			"tool",
			"user",
			"user",
		]

	def test_cancelled_turn_injects_nothing(self):
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		cancel = threading.Event()
		cancel.set()
		client.x_injectPending(
			chat, take_pending=lambda: ["never lands"], cancel=cancel
		)
		assert [m["role"] for m in chat.messages] == ["system"]


# --- turn binding under viewport churn ------------------------------------------


class TestTurnBinding:
	def test_mid_turn_current_repoint_keeps_history_on_turn_chat(self, tmp_path):
		fa = tmp_path / "fa.txt"
		fa.write_text("alpha\n")
		client, _chat = make_client()
		resolved(client)
		turn_chat = client.chat
		other = client.newChat()
		client.switchChat(turn_chat.id)  # the turn starts in turn_chat

		def repoint_current_at_round_two(i):
			if i == 1:
				# the user switches chats (like /focus <id>) after
				# round 0's appends, before round 1 streams
				client.switchChat(other.id)

		rec = RecordingCompletion(
			[
				[_tc_delta(0, "t1", "read_file", json.dumps({"path": str(fa)}))],
				[_delta(content="final")],
			],
			on_call=repoint_current_at_round_two,
		)
		client.x_completion = rec
		list(client.x_streamChat("go"))

		# current repointed, but the running turn stayed bound: the whole
		# exchange landed in the chat it started in
		assert client.current_id == other.id
		roles = [m["role"] for m in turn_chat.messages]
		assert roles == [
			"system",
			"user",
			"assistant",
			"tool",
			"assistant",
		]
		assert turn_chat.messages[-1]["content"] == "final"
		# the newly focused chat's history was never touched
		assert other.messages == [
			{"role": "system", "content": Settings.SYSTEM_PROMPT}
		]
		for payload in rec.payloads:
			check_payload(payload)


# --- cancellation ---------------------------------------------------------------


class TestCancelMidTurn:
	def test_cancel_round_one_appends_nothing(self, tmp_path):
		fa = tmp_path / "fa.txt"
		fa.write_text("alpha\n")
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		cancel = threading.Event()

		def cancel_at_round_two(i):
			if i == 1:
				cancel.set()

		rec = RecordingCompletion(
			[
				[_tc_delta(0, "t1", "read_file", json.dumps({"path": str(fa)}))],
				[_delta(content="final")],
			],
			on_call=cancel_at_round_two,
		)
		client.x_completion = rec
		with pytest.raises(ClientCancelled):
			list(client.x_streamChat("go", cancel=cancel))

        # round 0's appends are real history; round 1 contributed
        # nothing (no partial text, no thinking, no assistant turn)
		roles = [m["role"] for m in chat.messages]
		assert roles == ["system", "user", "assistant", "tool"]
		assert all("final" not in str(m.get("content")) for m in chat.messages)

	def test_cancel_before_first_round_appends_only_user(self, tmp_path):
		fa = tmp_path / "fa.txt"
		fa.write_text("alpha\n")
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		cancel = threading.Event()

		def cancel_at_round_one(_i):
			cancel.set()

		rec = RecordingCompletion(
			[
				[_tc_delta(0, "t1", "read_file", json.dumps({"path": str(fa)}))],
			],
			on_call=cancel_at_round_one,
		)
		client.x_completion = rec
		with pytest.raises(ClientCancelled):
			list(client.x_streamChat("go", cancel=cancel))
		assert [m["role"] for m in chat.messages] == ["system", "user"]
        # the user turn itself stays: /undo must be able to drop it


# --- degenerate rounds -----------------------------------------------------------


class TestEmptyRound:
	def test_empty_round_retries_then_recovers(self):
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		rec = RecordingCompletion(
			[[], [_delta(content="recovered")]]
		)
		client.x_completion = rec
		events = list(client.x_streamChat("go"))
		assert ("text", "recovered") in events
		assert events[-1] == ("done", None)
        # the empty round polluted nothing: the same payload was sent
        # twice and the recovered answer is the only assistant turn
		assert len(rec.payloads) == 2
		assert rec.payloads[0] == rec.payloads[1]
		assert [m["role"] for m in chat.messages] == [
			"system",
			"user",
			"assistant",
		]

	def test_second_empty_round_ends_turn_without_history(self):
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		rec = RecordingCompletion([[], []])
		client.x_completion = rec
		events = list(client.x_streamChat("go"))
		assert events == [
			("text", Settings.EMPTY_RESPONSE_NOTICE),
			("done", None),
		]
		assert [m["role"] for m in chat.messages] == ["system", "user"]


# --- /compress -------------------------------------------------------------------


class TestCompressFlow:
	def test_summarize_payload_translates_history_without_mutating(self):
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		chat.messages += [
			{"role": "user", "content": "question"},
			{"role": "thinking", "content": "deliberation"},
			{"role": "assistant", "content": "answer"},
		]
		before = copy.deepcopy(chat.messages)
		rec = RecordingCompletion([[_delta("the summary")]])
		client.x_completion = rec

		summary = client.summarize()

		assert summary == "the summary"
        # payload = translated history + the compress instruction as a
        # user turn
		assert rec.payloads[0] == client.x_apiMessages(chat.messages) + [
			{"role": "user", "content": Settings.COMPRESS_PROMPT}
		]
		check_payload(rec.payloads[0])
        # summarize never touches history
		assert chat.messages == before

	def test_seeded_clear_bumps_and_reshapes(self):
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		chat.messages.append({"role": "user", "content": "question"})
		client.clear(seed="handoff notes")
		assert chat.messages == [
			{"role": "system", "content": Settings.SYSTEM_PROMPT},
			{
				"role": "user",
				"content": "Summary from previous context:\n\nhandoff notes",
			},
		]
		assert chat.compress_count == 1
        # a bare clear resets the compaction counter
		client.clear()
		assert [m["role"] for m in chat.messages] == ["system"]
		assert chat.compress_count == 0


# --- the human-readable views ------------------------------------------------------


class TestRenderHistory:
	def test_every_role_rendered_in_order(self):
		messages = [
			{"role": "system", "content": Settings.SYSTEM_PROMPT},
			{"role": "user", "content": "first question"},
			{"role": "thinking", "content": "deliberation"},
			{
				"role": "assistant",
				"content": None,
				"tool_calls": [
					{
						"id": "t1",
						"type": "function",
						"function": {
							"name": "read_file",
							"arguments": '{"path": "x.py"}',
						},
					}
				],
			},
			{"role": "tool", "tool_call_id": "t1", "content": "file body"},
			{"role": "assistant", "content": "final answer"},
		]
		text = Chat.renderHistory(messages)
		assert "=== user ===" in text
		assert "=== thinking ===" in text
		assert "=== assistant ===" in text
		assert "=== tool: read_file ===" in text
		assert "calling read_file(" in text
        # contents all present
		for needle in (
			"first question",
			"deliberation",
			"file body",
			"final answer",
		):
			assert needle in text
        # order preserved
		markers = [
			text.index(m)
			for m in (
				"first question",
				"deliberation",
				"=== tool:",
				"final answer",
			)
		]
		assert markers == sorted(markers)


# --- /undo after tool rounds --------------------------------------------------------


class TestUndoAfterTools:
	def test_undo_drops_the_whole_exchange(self):
		client, _chat = make_client()
		chat = client.chat
		chat.messages += [
			{"role": "user", "content": "question"},
			{"role": "thinking", "content": "deliberation"},
			{
				"role": "assistant",
				"content": None,
				"tool_calls": [
					{
						"id": "t1",
						"type": "function",
						"function": {"name": "read_file", "arguments": "{}"},
					}
				],
			},
			{"role": "tool", "tool_call_id": "t1", "content": "out"},
			{"role": "assistant", "content": "answer"},
		]
		assert client.undoLastExchange() is True
		assert [m["role"] for m in chat.messages] == ["system"]

	def test_undo_drops_trailing_thinking(self):
		client, _chat = make_client()
		chat = client.chat
		chat.messages += [
			{"role": "user", "content": "question"},
			{"role": "assistant", "content": "answer"},
			{"role": "thinking", "content": "deliberation"},
		]
		assert client.undoLastExchange() is True
		assert [m["role"] for m in chat.messages] == ["system"]
	def test_undo_without_a_user_turn_leaves_history(self):
		client, _chat = make_client()
		chat = client.chat
		chat.messages.append({"role": "assistant", "content": "orphan"})
        # no user message to stop at: everything above the first
        # message is popped, and the pop reports False
		assert client.undoLastExchange() is False
		assert [m["role"] for m in chat.messages] == ["system"]

# --- hidden tool results --------------------------------------------------------


class TestHiddenToolResults:
	"""SHOW_TOOL_RESULTS off: the raw output stays out of the chat
	log, but history always keeps it -- the model must see what the
	tools returned."""

	def _run(self, tmp_path, monkeypatch, body, show):
		logs = tmp_path / "logs"
		monkeypatch.setattr(Settings, "LOGS_DIR", str(logs))
		monkeypatch.setattr(Settings, "LOGGING_ENABLED", True)
		monkeypatch.setattr(Settings, "SHOW_TOOL_RESULTS", show)
		fa = tmp_path / "fa.txt"
		fa.write_text(body + "\n")
		rounds = [
			[_tc_delta(0, "t1", "read_file", json.dumps({"path": str(fa)}))],
			[_delta(content="done")],
		]
		client, _chat = make_client()
		resolved(client)
		rec = RecordingCompletion(rounds)
		client.x_completion = rec
		list(client.x_streamChat("read it"))
		with ChatLog._lock:
			ChatLog.x_closeLocked(client.current_id)
		log_text = "\n".join(p.read_text() for p in logs.glob("*.txt"))
		tool_msgs = [
			m for m in client.chat.messages if m["role"] == "tool"
		]
		return tool_msgs, log_text

	def test_hidden_from_log_not_history(self, tmp_path, monkeypatch):
		tool_msgs, log_text = self._run(
			tmp_path, monkeypatch, "secret body", show=False
		)
		assert "secret body" in tool_msgs[0]["content"]
		assert "=== tool ===" not in log_text
		assert "secret body" not in log_text

	def test_shown_logs_when_enabled(self, tmp_path, monkeypatch):
		tool_msgs, log_text = self._run(
			tmp_path, monkeypatch, "visible body", show=True
		)
		assert "visible body" in tool_msgs[0]["content"]
		assert "=== tool ===" in log_text
		assert "visible body" in log_text


# --- malformed tool calls and transient retries ----------------------------------


class TestMalformedToolCallRecovery:
	"""A tool call whose arguments arrive as invalid JSON (server cut
	the generation mid-loop) must fail cleanly: history keeps "{}" so
	the next round's request parses, and the model learns of the
	failure through the call's tool result."""

	def test_broken_args_sanitized_next_round_succeeds(self):
		client, _chat = make_client()
		resolved(client)
		chat = client.chat
		broken = '{"path": "/tmp/x.txt", "offset"'  # truncated mid-loop
		rec = RecordingCompletion(
			[
				[_tc_delta(0, "t1", "read_file", broken)],
				[_delta(content="recovered")],
			]
		)
		client.x_completion = rec
		events = list(client.x_streamChat("go"))
		assert events[-1] == ("done", None)
		# the stored assistant turn carries sanitized arguments
		asst = next(m for m in chat.messages if m.get("tool_calls"))
		assert asst["tool_calls"][0]["function"]["arguments"] == "{}"
		# the model still sees the parse failure on the tool result
		tool = next(m for m in chat.messages if m["role"] == "tool")
		assert "failed to parse" in tool["content"]
		# and the follow-up request is valid: no raw garbage re-sent
		# (pre-fix, this payload carried the broken string and servers
		# rejected it before generating)
		assert broken not in json.dumps(rec.payloads[1])
		check_payload(rec.payloads[1])

	def test_prefix_growth_holds_with_sanitized_turn(self):
		client, _chat = make_client()
		resolved(client)
		rec = RecordingCompletion(
			[
				[_tc_delta(0, "t1", "read_file", '{"path"')],
				[_delta(content="done")],
			]
		)
		client.x_completion = rec
		list(client.x_streamChat("go"))
		check_prefix_growth(rec.payloads)


class TestTransientRetryVisibility:
	"""A transient round failure must leave a trace: every retry is
	logged with the error that caused it and the ("retry", ...) event
	carries the description (the pane's first-retry notice quotes it)."""

	def _run(self, tmp_path, monkeypatch, error):
		logs = tmp_path / "logs"
		monkeypatch.setattr(Settings, "LOGS_DIR", str(logs))
		monkeypatch.setattr(Settings, "LOGGING_ENABLED", True)
		monkeypatch.setattr(Settings, "TRANSIENT_RETRY_BACKOFF", 0)
		client, _chat = make_client()
		resolved(client)
		rec = RecordingCompletion([error, [_delta(content="ok")]])
		client.x_completion = rec
		events = list(client.x_streamChat("go"))
		with ChatLog._lock:
			ChatLog.x_closeLocked(client.current_id)
		log_text = "\n".join(p.read_text() for p in logs.glob("*.txt"))
		return events, log_text

	def test_retry_logged_with_description(self, tmp_path, monkeypatch):
		import litellm

		# a genuinely transient 500 (not a deterministic payload
		# rejection -- those are classified permanent and never
		# retry; see tests/test_error_handling.py)
		error = litellm.InternalServerError(
			message="upstream hiccup, try again later",
			llm_provider="openai",
			model="m",
		)
		events, log_text = self._run(tmp_path, monkeypatch, error)
		assert events[-1] == ("done", None)
		(count, desc) = next(v for k, v in events if k == "retry")
		assert count == 1
		assert "500" in desc
		assert "upstream hiccup" in desc
		assert "=== system ===" in log_text
		assert f"round failed ({desc})" in log_text
		assert "retry 1" in log_text

	def test_describe_error_5xx_branch(self):
		import litellm

		error = litellm.InternalServerError(
			message="boom", llm_provider="openai", model="m"
		)
		assert ChatClient.describeError(error).startswith(
			"the model server failed (500): "
		)
		assert "boom" in ChatClient.describeError(error)
