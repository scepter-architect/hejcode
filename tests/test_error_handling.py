"""Error-handling and diagnostics regression tests.

Covers the stability work on the failure paths:

- transient vs permanent error classification (a deterministic payload
  rejection must NOT join the retry loop), the retry attempt cap and
  the growing backoff
- tool failures (results starting with "error:") always reach the chat
  log and the pane, whatever SHOW_TOOL_RESULTS says
- cancelled-path errors leave a trace instead of vanishing
  (x_completion's orphan thread, the worker's cancel branch)
- ChatLog.note as the one-line trace for swallowed callback exceptions
  (x_collectStream's on_text boundary)
- StderrSink grouping: one multi-line write becomes ONE log entry
  with the ANSI escapes stripped
- a round that carries no server usage is noted once per chat
- the App layer: the tool_result error line and the quiet-but-logged
  cancel path

Everything runs offline through the conftest fakes; the only real code
exercised is the client, chatlog and App worker loop.
"""

import json
import threading
import time

import litellm
import pytest
from conftest import (
	RecordingCompletion,
	_chunk,
	_delta,
	_tc_delta,
	_usage,
	make_client,
)
from test_autocompress import make_app

import hejcode.client as client_mod
from hejcode.cancel import ClientCancelled
from hejcode.chatlog import ChatLog, StderrSink
from hejcode.client import ChatClient, StreamConsumerContext
from hejcode.settings import Settings
from hejcode.tools import Tools


def resolved(client, extra_ports=()):
	"""Seed the session model-id cache so no completion call touches
	the network for resolution."""
	client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
	for port in extra_ports:
		client._modelresolver._resolved[port] = (f"openai/model-{port}", True)


@pytest.fixture
def logging_on(tmp_path, monkeypatch):
	"""Enable logging into a per-test directory; yields the directory
	(a fresh one per use; callers close their ChatLog handles)."""
	logs = tmp_path / "logs"
	monkeypatch.setattr(Settings, "LOGS_DIR", str(logs))
	monkeypatch.setattr(Settings, "LOGGING_ENABLED", True)
	return logs


def read_logs(logs):
	with ChatLog._lock:
		for cid in list(ChatLog._handles):
			ChatLog.x_closeLocked(cid)
	return "\n".join(p.read_text() for p in logs.glob("*.txt"))


# --- transient vs permanent classification ----------------------------------------


def _ise(msg):
	return litellm.InternalServerError(
		message=msg, llm_provider="openai", model="m"
	)


class TestErrorClassification:
	def test_payload_rejections_are_not_transient(self):
		# the observed 500 storm: a server that cannot serialize or
		# parse what we send fails identically on every re-send
		assert not ChatClient.isTransient(
			_ise("OpenAIException - Object of type function is not "
				"JSON serializable")
		)
		assert not ChatClient.isTransient(
			_ise("failed to parse tool call arguments as JSON")
		)

	def test_genuine_hiccups_stay_transient(self):
		assert ChatClient.isTransient(_ise("upstream hiccup, try again later"))
		assert ChatClient.isTransient(_ise("connection error"))

	def test_context_overflow_wins(self):
		assert not ChatClient.isTransient(_ise("context window exceeded"))

	def test_isPermanentError_matches_settings_patterns(self):
		assert ChatClient.isPermanentError(_ise("X is NOT valid JSON y"))
		assert not ChatClient.isPermanentError(_ise("nothing special"))
	def test_vision_refusal_is_not_transient(self):
		refused = _ise(
			"OpenAIException - image input is not supported "
			"-- hint: models with vision require the mmproj file"
		)
		assert ChatClient.isVisionError(refused)
		assert not ChatClient.isTransient(refused)
		# case-insensitive match on the shorter phrasings
		assert ChatClient.isVisionError(_ise("provide the MMProj please"))
		assert ChatClient.isVisionError(
			_ise("Error: image input not supported")
		)
		assert not ChatClient.isVisionError(_ise("upstream hiccup"))
		# the pane line says what happened instead of a generic 500
		assert "rejects image input" in ChatClient.describeError(refused)

	def test_image_parts_are_dropped_only_while_image_blind(self):
		msg = {
			"role": "tool",
			"tool_call_id": "x1",
			"content": [
				{"type": "text", "text": "loading image: x"},
				{
					"type": "image_url",
					"image_url": {"url": "data:image/jpeg;base64,AAA"},
				},
			],
		}
		client, _chat = make_client()
		# vision supported: the parts pass through untouched (same object)
		api = client.x_apiMessages([msg])
		assert api == [msg]
		assert api[0] is msg
		# image-blind: every image part becomes the drop-note text part
		client.vision_supported = False
		api = client.x_apiMessages([msg])
		assert api[0]["content"] == [
			{"type": "text", "text": "loading image: x"},
			{"type": "text", "text": Settings.IMAGE_DROPPED_NOTE},
		]
		# stored history is never mutated
		assert msg["content"][1]["type"] == "image_url"

# --- the vision refusal flips the session image-blind once -------------------------


class TestVisionRefusalFlips:
	def test_completion_refusal_flips_flags_and_logs_once(
			self, logging_on, monkeypatch):
		# Tools.vision_supported is class-global and fresh_edit_state
		# does not reset it, so route both writes through monkeypatch
		monkeypatch.setattr(Tools, "vision_supported", True)
		refused = _ise(
			"OpenAIException - image input is not supported "
			"-- hint: models with vision require the mmproj file"
		)

		def fail(**params):
			raise refused

		monkeypatch.setattr(litellm, "completion", fail)
		client, _chat = make_client()
		assert client.vision_supported and Tools.vision_supported
		with pytest.raises(litellm.InternalServerError):
			client.x_completion(None, log_chat_id="vis", model="openai/x")
		assert not client.vision_supported
		assert not Tools.vision_supported
		# a repeat refusal must not append a second notice
		with pytest.raises(litellm.InternalServerError):
			client.x_completion(None, log_chat_id="vis", model="openai/x")
		text = read_logs(logging_on)
		assert text.count(Settings.VISION_DISABLED_NOTICE) == 1

	def test_view_image_short_circuits_while_image_blind(self, tmp_path,
			monkeypatch):
		missing = tmp_path / "absent.png"
		monkeypatch.setattr(Tools, "vision_supported", False)
		result = Tools.dispatch("view_image", {"path": str(missing)})
		# answered before PIL and before touching the path
		assert result == Settings.IMAGE_UNAVAILABLE_RESULT
		assert not missing.exists()


class TestRetryCapAndBackoff:
	def _run(self, logs, monkeypatch, limit, backoff, cap, attempts):
		monkeypatch.setattr(Settings, "LOGS_DIR", str(logs))
		monkeypatch.setattr(Settings, "LOGGING_ENABLED", True)
		monkeypatch.setattr(Settings, "TRANSIENT_RETRY_LIMIT", limit)
		monkeypatch.setattr(Settings, "TRANSIENT_RETRY_BACKOFF", backoff)
		monkeypatch.setattr(Settings, "TRANSIENT_RETRY_BACKOFF_CAP", cap)
		waits = []
		monkeypatch.setattr(client_mod.time, "sleep", waits.append)
		client, _chat = make_client()
		resolved(client)
		error = _ise("upstream hiccup")
		rec = RecordingCompletion([error] * attempts)
		client.x_completion = rec
		retries = []
		with pytest.raises(litellm.InternalServerError):
			for kind, payload in client.x_streamChat("go"):
				if kind == "retry":
					retries.append(payload[0])
		return retries, waits

	def test_gives_up_at_the_limit(self, tmp_path, monkeypatch):
		logs = tmp_path / "logs"
		retries, _waits = self._run(logs, monkeypatch, limit=3, backoff=0,
			cap=0, attempts=6)
		assert retries == [1, 2]
		text = read_logs(logs)
		assert "giving up after 3 retries" in text

	def test_backoff_doubles_up_to_the_cap(self, tmp_path, monkeypatch):
		logs = tmp_path / "logs"
		_events, waits = self._run(logs, monkeypatch, limit=5, backoff=2,
			cap=6, attempts=8)
		# 2, 4, 6 (capped), 6 before the 5th attempt gives up
		assert waits == [2, 4, 6, 6]

	def test_no_limit_means_endless(self, tmp_path, monkeypatch):
		logs = tmp_path / "logs"
		# limit 0: retry forever -- cap the specs so exhaustion would
		# raise IndexError; the test drives four retry events and the
		# cancel instead ends the loop
		monkeypatch.setattr(Settings, "LOGS_DIR", str(logs))
		monkeypatch.setattr(Settings, "LOGGING_ENABLED", True)
		monkeypatch.setattr(Settings, "TRANSIENT_RETRY_LIMIT", 0)
		monkeypatch.setattr(Settings, "TRANSIENT_RETRY_BACKOFF", 0)
		monkeypatch.setattr(client_mod.time, "sleep", lambda _s: None)
		client, _chat = make_client()
		resolved(client)
		error = _ise("upstream hiccup")
		rec = RecordingCompletion([error] * 6)
		client.x_completion = rec
		cancel = threading.Event()
		events = []
		with pytest.raises(ClientCancelled):
			for event in client.x_streamChat("go", cancel):
				events.append(event)
				if len([k for k, _v in events if k == "retry"]) >= 3:
					cancel.set()
		assert [c for c, _d in
			[v for k, v in events if k == "retry"]] == [1, 2, 3]
		assert "giving up" not in read_logs(logs)


# --- tool failures always surface --------------------------------------------------


class TestToolErrorsAlwaysLogged:
	def test_error_result_bypasses_show_gate(self, tmp_path, logging_on,
			monkeypatch):
		monkeypatch.setattr(Settings, "SHOW_TOOL_RESULTS", False)
		missing = str(tmp_path / "nope.txt")
		rounds = [
			[_tc_delta(0, "t1", "read_file", json.dumps({"path": missing}))],
			[_delta(content="done")],
		]
		client, _chat = make_client()
		resolved(client)
		client.x_completion = RecordingCompletion(rounds)
		list(client.x_streamChat("read it"))
		text = read_logs(logging_on)
		assert "=== tool ===" in text
		assert "error: file not found" in text
		tool = next(
			m for m in client.chat.messages if m["role"] == "tool"
		)
		assert tool["content"].startswith("error:")

	def test_ok_result_still_hidden_from_log(self, tmp_path, logging_on,
			monkeypatch):
		monkeypatch.setattr(Settings, "SHOW_TOOL_RESULTS", False)
		fa = tmp_path / "fa.txt"
		fa.write_text("quiet body\n")
		rounds = [
			[_tc_delta(0, "t1", "read_file", json.dumps({"path": str(fa)}))],
			[_delta(content="done")],
		]
		client, _chat = make_client()
		resolved(client)
		client.x_completion = RecordingCompletion(rounds)
		list(client.x_streamChat("read it"))
		text = read_logs(logging_on)
		assert "=== tool ===" not in text
		assert "quiet body" not in text

	def test_app_posts_error_result_as_warning(self):
		app = make_app()

		def fake_streamChat(user_text, cancel, take_pending=None):
			yield (
				"tool_result",
				[
					("c1", "grep", "ok result body"),
					("c2", "run_shell_command", "error: command timed out"),
				],
			)
			yield ("done", None)

		app.client.streamChat = fake_streamChat
		app.x_worker("go", app.client.current_id)
		posted = app._posted
		assert any(
			k == "error" and "command timed out" in t for k, t in posted
		)
		assert not any(
			k == "tool" and "ok result body" in t for k, t in posted
		)


# --- cancel paths leave a trace ----------------------------------------------------


class TestCancelledErrorLogging:
	def test_orphan_thread_error_is_logged(self, logging_on, monkeypatch):
		def slow_fail(**params):
			time.sleep(0.15)
			raise litellm.APIConnectionError(
				message="boom", llm_provider="openai", model="m"
			)

		monkeypatch.setattr(litellm, "completion", slow_fail)
		client, _chat = make_client()
		cancel = threading.Event()
		cancel.set()  # the caller is gone before the request settles
		with pytest.raises(ClientCancelled):
			client.x_completion(cancel, log_chat_id="cx", model="openai/x")
		deadline = time.monotonic() + 2
		while time.monotonic() < deadline:
			if "log_cx_" in " ".join(p.name for p in logging_on.glob("*")):
				break
			time.sleep(0.02)
		text = read_logs(logging_on)
		assert "cancelled completion failed late" in text
		assert "could not reach the model server" in text

	def test_worker_cancel_path_logs_instead_of_pass(self, logging_on):
		app = make_app()
		app.cancel.set()

		def failing_streamChat(user_text, cancel, take_pending=None):
			raise RuntimeError("stream closed by abort")
			yield  # keep it a generator

		app.client.streamChat = failing_streamChat
		app.x_worker("go", app.client.current_id)
		text = read_logs(logging_on)
		assert "cancelled turn ended with" in text
		assert "stream closed by abort" in text
		# the pane gets the plain cancellation notice, no error line
		assert not [k for k, _t in app._posted if k == "error"]


# --- swallowed callback exceptions: one-line traces --------------------------------


class TestCallbackTraces:
	def test_note_writes_one_line(self, logging_on):
		ChatLog.note("nt", "something failed at a boundary", ValueError("v"))
		text = read_logs(logging_on)
		assert "=== error ===" in text
		assert "something failed at a boundary: ValueError: v" in text

	def test_on_text_failure_noted_once(self, logging_on):
		client, _chat = make_client()
		chunks = [_chunk(_delta(content="a")), _chunk(_delta(content="b"))]

		def bad(delta):
			raise KeyError("k")

		# x_collectStream swallows, but the first failure leaves a mark
		out = client.x_collectStream(
			StreamConsumerContext(response=chunks, on_text=bad, log_chat_id="oy")
		)
		assert out == "ab"
		text = read_logs(logging_on)
		assert text.count("stream on_text callback failed") == 1


# --- StderrSink: readable blocks, no ANSI noise ------------------------------------


class TestStderrSinkGrouping:
	def test_multiline_write_is_one_entry(self, logging_on):
		sink = StderrSink()
		sink.write(
			"\x1b[92m12:00:00 - LiteLLM:WARNING\x1b[0m: boom\n"
			"Traceback (most recent call last):\n"
			'  File "x.py", line 1, in f\n'
			"TypeError: bad\n"
		)
		text = read_logs(logging_on)
		assert text.count("=== warning ===") == 1
		assert "Traceback (most recent call last):" in text
		assert "TypeError: bad" in text
		assert "\x1b[" not in text

	def test_flush_writes_the_partial_tail(self, logging_on):
		sink = StderrSink()
		sink.write("no newline yet")
		sink.flush()
		text = read_logs(logging_on)
		assert "no newline yet" in text


# --- usage gap at end of stream -----------------------------------------------------


class TestUsageGapNotice:
	def test_missing_usage_noted_once_per_chat(self, logging_on, monkeypatch):
		monkeypatch.setattr(Settings, "STREAM_INCLUDE_USAGE", True)
		monkeypatch.setattr(Settings, "AUTO_COMPRESS_TOKENS", 0)
		client, _chat = make_client()
		resolved(client)
		client.x_completion = RecordingCompletion([[_delta(content="hi")]])
		list(client.x_streamChat("go"))
		client.x_completion = RecordingCompletion([[_delta(content="hi2")]])
		list(client.x_streamChat("again"))
		text = read_logs(logging_on)
		assert text.count("no server usage this round") == 1

	def test_usage_chunk_prevents_the_notice(self, logging_on, monkeypatch):
		monkeypatch.setattr(Settings, "STREAM_INCLUDE_USAGE", True)
		chunks = [_chunk(_delta(content="ok"), usage=_usage(555))]

		class _Stream:
			def __iter__(self):
				return iter(chunks)

		client, _chat = make_client()
		resolved(client)
		client.x_completion = lambda cancel=None, **params: _Stream()
		list(client.x_streamChat("go"))
		assert client.chat.last_prompt_tokens == 555
		text = read_logs(logging_on)
		assert "no server usage" not in text
