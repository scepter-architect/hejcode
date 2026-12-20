"""Tests for the auto-compress flow: server-reported usage capture,
the threshold check (ChatClient.compressDue), the mid-turn
	"compress_due" event, and the
	App-level stop-compress-resume sequence.

Run from the project root:

    .venv/bin/python -m pytest tests -q
"""

import json

from conftest import (
	_chunk,
	_delta,
	_usage,
	make_client,
)
from conftest import (
	final_stream as _final_stream,
)

from hejcode.client import ChatClient, RoundState, StreamRoundContext
from hejcode.settings import Settings

# --- stream_options / usage capture -----------------------------------------


class TestUsageParams:
	def test_stream_options_sent_when_enabled(self):
		client, _chat = make_client()
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
		params = client.x_completionParams(stream=True)
		assert params["stream_options"] == {"include_usage": True}

	def test_stream_options_omitted_when_disabled(self):
		old = Settings.STREAM_INCLUDE_USAGE
		Settings.STREAM_INCLUDE_USAGE = False
		try:
			client, _chat = make_client()
			client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
			params = client.x_completionParams(stream=True)
			assert "stream_options" not in params
		finally:
			Settings.STREAM_INCLUDE_USAGE = old

	def test_extra_headers_sent_from_entry(self):
		headers = {"HTTP-Referer": "http://localhost:7860", "X-Title": "Hejcode"}
		entry = {
			"http_referer": headers["HTTP-Referer"],
			"x_title": headers["X-Title"],
		}
		client, _chat = make_client()
		old = Settings.MODELS[client.model_port]
		Settings.MODELS[client.model_port] = dict(old, **entry)
		try:
			client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
			params = client.x_completionParams(stream=True)
			assert params["extra_headers"] == headers
		finally:
			Settings.MODELS[client.model_port] = old

	def test_extra_headers_absent_without_entry_headers(self):
		client, _chat = make_client()
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
		params = client.x_completionParams(stream=True)
		assert "extra_headers" not in params

	def test_temperature_default_and_per_entry_override(self):
		client, _chat = make_client()
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
		old = Settings.MODELS[client.model_port]
		Settings.MODELS[client.model_port] = dict(old, temperature=0.2)
		try:
			assert client.x_completionParams(stream=True)["temperature"] == 0.2
			Settings.MODELS[client.model_port] = old
			assert (
				client.x_completionParams(stream=True)["temperature"]
				== Settings.TEMPERATURE
			)
		finally:
			Settings.MODELS[client.model_port] = old


class TestUsageCapture:
	def _run_round(self, client, chat, chunks):
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)

		class _Stream:
			def __iter__(self):
				return iter(chunks)

		client.x_completion = lambda cancel, **params: _Stream()
		list(
			client.x_runRound(StreamRoundContext(chat=chat, round=RoundState()))
		)

	def test_final_usage_only_chunk_captured(self):
		client, chat = make_client()
		self._run_round(
			client,
			chat,
			[_chunk(_delta("hello")), _chunk(usage=_usage(123_456))],
		)
		assert chat.last_prompt_tokens == 123_456

	def test_usage_on_content_chunk_captured(self):
		client, chat = make_client()
		self._run_round(
			client, chat, [_chunk(_delta("hi"), usage=_usage(500))]
		)
		assert chat.last_prompt_tokens == 500

	def test_zero_and_missing_usage_ignored(self):
		client, chat = make_client()
		self._run_round(
			client,
			chat,
			[_chunk(_delta("hi"), usage=_usage(0)), _chunk(_delta("!"))],
		)
		assert chat.last_prompt_tokens == 0

	def test_clear_resets_real_count(self):
		client, chat = make_client()
		chat.last_prompt_tokens = 99_999
		client.clear(chat=chat)
		assert chat.last_prompt_tokens == 0


# --- the threshold check -----------------------------------------------------


class TestCompressDue:
	def test_real_count_triggers_over_low_estimate(self):
		client = _seeded_client()
		chat = client.chat
		chat.last_prompt_tokens = Settings.AUTO_COMPRESS_TOKENS
		client.estimateTokens = lambda chat=None: 100
		assert client.compressDue(chat)

	def test_estimate_triggers_without_real_count(self, monkeypatch):
		client = _seeded_client()
		monkeypatch.setattr(
			client,
			"estimateTokens",
			lambda chat=None: Settings.AUTO_COMPRESS_TOKENS,
		)
		assert client.compressDue(client.chat)

	def test_below_threshold_false(self):
		client = _seeded_client()
		chat = client.chat
		chat.last_prompt_tokens = 100
		client.estimateTokens = lambda chat=None: 200
		assert not client.compressDue(chat)

	def test_disabled_at_zero(self):
		old = Settings.AUTO_COMPRESS_TOKENS
		Settings.AUTO_COMPRESS_TOKENS = 0
		try:
			client = _seeded_client()
			client.chat.last_prompt_tokens = 10**9
			assert not client.compressDue(client.chat)
		finally:
			Settings.AUTO_COMPRESS_TOKENS = old

	def test_nothing_to_compress(self):
		client, _chat = make_client()
		client.chat.last_prompt_tokens = Settings.AUTO_COMPRESS_TOKENS
		assert not client.compressDue(client.chat)


# --- the mid-turn boundary event ---------------------------------------------


class TestBoundaryEvent:
	def test_threshold_stops_before_next_completion(self):
		client = _seeded_client()
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
		chat = client.chat
		chat.last_prompt_tokens = Settings.AUTO_COMPRESS_TOKENS + 1

		def boom(cancel, **params):
			raise AssertionError("completion ran past the threshold")

		client.x_completion = boom
		events = list(client.x_streamChat("go"))
		assert [k for k, _ in events] == ["compress_due"]
		assert events[0][1] == Settings.AUTO_COMPRESS_TOKENS + 1

	def test_under_threshold_completes(self):
		client, _chat = make_client()
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
		client.x_completion = _final_stream([_chunk(_delta("done"))])
		events = list(client.x_streamChat("go"))
		assert events[-1] == ("done", None)
		assert ("compress_due",) not in [e[:1] for e in events]


def _seeded_client():
	"""A client whose main chat already holds a real exchange."""
	client = ChatClient()
	client.chat.messages.append({"role": "user", "content": "hi"})
	return client


# --- the App-level stop-compress-resume sequence ------------------------------


def make_app():
	"""A bare App (no UI construction) with stubbed ui + real client."""
	import main as main_mod

	app = main_mod.App.__new__(main_mod.App)
	posted: list[tuple[str, str]] = []

	class _UI:
		busy = False
		tool_calls = 0

		@staticmethod
		def post(kind, text):
			posted.append((kind, text))

		@staticmethod
		def dropQueuedNotice():
			pass

	app.ui = _UI
	app.client = ChatClient()
	app.busy = __import__("threading").Event()
	app.cancel = __import__("threading").Event()
	app.compressing = __import__("threading").Event()
	app.compress_requested = __import__("threading").Event()
	app.compress_source = "main chat threshold"
	app.pending = []
	import threading

	app.pending_lock = threading.Lock()
	app.keep_held = False
	app.gui = None
	app.retries = 0
	app.sidequests = []
	app.receiver_port = "1234"
	app.skills = {}
	app._posted = posted
	return app


class TestStopForCompress:
	def test_idle_compresses_right_away(self, monkeypatch):
		import time

		app = make_app()
		calls = []
		monkeypatch.setattr(
			app, "x_autoCompressIdle", lambda source: calls.append(source)
		)
		app.x_stopForCompress("side-quest pulse")
		assert app.compress_requested.is_set()
		assert app.compress_source == "side-quest pulse"
		for _ in range(200):  # the compress runs on a daemon thread
			if calls:
				break
			time.sleep(0.01)
		assert calls == ["side-quest pulse"]

	def test_busy_sends_cancel_and_abort(self, monkeypatch):
		import threading

		app = make_app()
		app.busy.set()
		aborted = []
		monkeypatch.setattr(app.client, "abort", lambda: aborted.append(1))
		monkeypatch.setattr(
			app, "x_autoCompressIdle",
			lambda source: threading.Event().wait(5),
		)
		app.x_stopForCompress("async side-quest")
		assert app.cancel.is_set()
		assert aborted == [1]
		assert not app.compressing.is_set()

	def test_idempotent(self):
		app = make_app()
		app.compress_requested.set()
		app.compress_source = "first"
		app.x_stopForCompress("second")
		assert app.compress_source == "first"


class TestAutoCompressRun:
	def test_compresses_main_chat_and_reports(self, monkeypatch):
		app = make_app()
		app.client.chat.messages.append({"role": "user", "content": "hi"})
		ran = []

		def fake_worker(cancel=None, chat=None):
			ran.append(chat)
			return True

		monkeypatch.setattr(app, "x_compressWorker", fake_worker)
		app.client.chat.last_prompt_tokens = 120_000
		assert app.x_autoCompressRun("main chat threshold")
		assert ran == [app.client.chat]
		assert not app.compress_requested.is_set()
		assert any("120000" in t or "120,000" in t for _, t in app._posted)

	def test_failure_returns_false(self, monkeypatch):
		app = make_app()
		monkeypatch.setattr(app, "x_compressWorker", lambda *a, **k: False)
		assert not app.x_autoCompressRun("x")


class TestWorkerFlow:
	def _worker(self, app, events, monkeypatch):
		"""Run app.x_worker once against a canned streamChat."""
		app.client.streamChat = lambda *a, **k: iter(events)
		started = []
		monkeypatch.setattr(
			app, "x_startWorker", lambda text: started.append(text)
		)
		continued = []
		monkeypatch.setattr(
			app,
			"x_submitContinuation",
			lambda note, prompt=None: continued.append((note, prompt)),
		)
		compressed = []
		monkeypatch.setattr(
			app,
			"x_autoCompressRun",
			lambda source: compressed.append(source) or True,
		)
		app.x_worker("go", "test")
		return started, continued, compressed

	def test_compress_due_compresses_and_resumes(self, monkeypatch):
		app = make_app()
		app.pending.append("queued while busy")
		started, continued, compressed = self._worker(
			app,
			[("compress_due", 116_000), ("done", None)],
			monkeypatch,
		)
        # stop-compress-resume: the compress ran, the continuation went
        # out, queued input was NOT dropped (the continuation turn
        # drains it at its boundary)
		assert compressed == ["main chat threshold"]
		assert continued == [
			(
				"auto-compress: continuation submitted.",
				Settings.CONTINUATION_PROMPT,
			)
		]
		assert started == []
		assert app.pending == ["queued while busy"]
		assert not app.cancel.is_set()
		assert not app.busy.is_set()

	def test_context_overflow_failure_compresses(self, monkeypatch):
		app = make_app()

		def fail_stream(*a, **k):
			raise RuntimeError("context window exceeded")

		app.client.streamChat = fail_stream
		started, continued, compressed = [], [], []
		monkeypatch.setattr(
			app, "x_startWorker", lambda text: started.append(text)
		)
		monkeypatch.setattr(
			app,
			"x_submitContinuation",
			lambda note, prompt=None: continued.append((note, prompt)),
		)
		monkeypatch.setattr(
			app,
			"x_autoCompressRun",
			lambda source: compressed.append(source) or True,
		)
		monkeypatch.setattr(app, "x_autoCompressDue", lambda: False)
		app.x_worker("go", "test")
		assert compressed == ["context overflow"]
		assert continued == [
			(
				"auto-compress: continuation submitted.",
				Settings.CONTINUATION_PROMPT,
			)
		]
		assert not app.busy.is_set()

	def test_user_cancel_drops_pending_no_compress(self, monkeypatch):
		app = make_app()
		app.pending.append("queued")
		app.cancel.set()  # user pressed Esc mid-turn
		started, continued, compressed = self._worker(
			app, [("done", None)], monkeypatch
		)
		assert compressed == []
		assert continued == []
		assert started == []
		assert app.pending == []  # queued input dropped by the cancel
		assert not app.compress_requested.is_set()

	def test_turn_end_threshold_compresses(self, monkeypatch):
		app = make_app()
		monkeypatch.setattr(app, "x_autoCompressDue", lambda: True)
		_started, continued, compressed = self._worker(
			app, [("done", None)], monkeypatch
		)
		assert compressed == ["main chat threshold"]
		assert continued == [
			(
				"auto-compress: continuation submitted.",
				Settings.CONTINUATION_PROMPT,
			)
		]


# --- the /reload command ---------------------------------------------------------


def _write_models(tmp_path, data):
	f = tmp_path / "models.json"
	f.write_text(json.dumps(data), encoding="utf-8")
	return f


def _entry(port):
	return {
		"url": f"http://localhost:{port}/v1",
		"api_key": "",
		"model_name_shard": "shard",
	}


class TestReloadCommand:
	"""The /reload command: models.json is re-read, ports that vanished
	are re-pointed (active model -> startup default, modes off) and the
	model-id cache is cleared; a bad file keeps the old list."""

	def test_reload_swaps_servers_and_clears_cache(self, tmp_path):
		f = _write_models(
			tmp_path, {"7000": _entry("7000"), "5000": _entry("5000")}
		)
		old_file, old_port = Settings.MODELS_FILE, Settings.DEFAULT_MODEL_PORT
		try:
			app = make_app()
			app.client.model_port = "1234"  # vanishing with the new file
			app.client._modelresolver._resolved["1234"] = ("openai/x", True)
			Settings.MODELS_FILE = f
			app.x_commandPrompt("/reload", "")
			assert list(Settings.MODELS) == ["7000", "5000"]
            # the vanished port falls back to the file's first port
			assert app.client.model_port == "7000"
			assert Settings.DEFAULT_MODEL_PORT == "7000"
            # the session cache no longer claims to know "1234"
			assert "1234" not in app.client._modelresolver._resolved
			assert any(
				kind == "system" and "models.json reloaded" in text
				for kind, text in app._posted
			)
		finally:
			Settings.MODELS_FILE = old_file
			Settings.DEFAULT_MODEL_PORT = old_port

	def test_reload_bad_file_keeps_old_list(self, tmp_path):
		f = tmp_path / "models.json"
		f.write_text("{nope", encoding="utf-8")
		old_file = Settings.MODELS_FILE
		try:
			app = make_app()
			Settings.MODELS_FILE = f
			app.x_commandPrompt("/reload", "")
			assert list(Settings.MODELS) == ["1234", "1236"]
			assert app.client.model_port == "1234"
			assert any(
				kind == "error" and "reload failed" in text
				for kind, text in app._posted
			)
		finally:
			Settings.MODELS_FILE = old_file

	def test_reload_resets_gone_sidequest_port(self, tmp_path):
		f = _write_models(tmp_path, {"7000": _entry("7000")})
		old_file, old_port = Settings.MODELS_FILE, Settings.DEFAULT_MODEL_PORT
		old_async = Settings.SIDEQUEST_ASYNC_PORT
		try:
			app = make_app()
			Settings.SIDEQUEST_ASYNC_PORT = "1236"
			Settings.MODELS_FILE = f
			app.x_commandPrompt("/reload", "")
			assert Settings.SIDEQUEST_ASYNC_PORT == Settings.DEFAULT_MODEL_PORT
		finally:
			Settings.MODELS_FILE = old_file
			Settings.DEFAULT_MODEL_PORT = old_port
			Settings.SIDEQUEST_ASYNC_PORT = old_async

	def test_reload_kept_ports_stay_untouched(self, tmp_path):
		f = _write_models(
			tmp_path, {"1234": _entry("1234"), "1236": _entry("1236")}
		)
		old_file, old_port = Settings.MODELS_FILE, Settings.DEFAULT_MODEL_PORT
		try:
			app = make_app()
			app.client.model_port = "1236"
			Settings.MODELS_FILE = f
			app.x_commandPrompt("/reload", "")
			assert app.client.model_port == "1236"
		finally:
			Settings.MODELS_FILE = old_file
			Settings.DEFAULT_MODEL_PORT = old_port

	def test_reload_rescans_skills(self, tmp_path, monkeypatch):
		old_dir = Settings.SKILLS_DIR
		(tmp_path / "skills").mkdir()
		(tmp_path / "skills" / "greet.md").write_text(
			"say hello", encoding="utf-8"
		)
		try:
			monkeypatch.setattr(
				Settings, "SKILLS_DIR", str(tmp_path / "skills")
			)
			app = make_app()
			app.skills = {}
			app.x_commandPrompt("/reload", "")
			assert set(app.skills) == {"greet"}
			assert app.skills["greet"]["body"] == "say hello"
			assert any(
				kind == "system" and "skills reloaded: 1" in text
				for kind, text in app._posted
			)
            # a second reload picks up edits and removals
			(tmp_path / "skills" / "greet.md").unlink()
			app.x_commandPrompt("/reload", "")
			assert app.skills == {}
			assert any(
				kind == "system" and "skills reloaded: none" in text
				for kind, text in app._posted
			)
		finally:
			Settings.SKILLS_DIR = old_dir


# --- work-stat lifetime totals (current (total) across compactions) ------------


class TestStatusBarLifetime:
	def _bar(self):
		from hejcode.statusbar import StatusBar

		class _Term:
			normal = ""

		return StatusBar(_Term(), lambda role: "")

	def test_fold_moves_current_into_totals(self):
		bar = self._bar()
		bar.tool_calls = 60
		bar.work_seconds = 304.0
		bar.tokens_total = 12_300
		bar.foldLifetime()
		assert bar.tool_calls == 0
		assert bar.tool_calls_lifetime == 60
		assert bar.work_seconds == 0.0
		assert bar.work_seconds_lifetime == 304.0
		assert bar.tokens_total == 0
		assert bar.tokens_lifetime == 12_300

	def test_fold_accumulates_across_compactions(self):
		bar = self._bar()
		bar.tool_calls = 60
		bar.tokens_total = 900
		bar.foldLifetime()
		bar.tool_calls = 7
		bar.tokens_total = 300
		bar.foldLifetime()
		assert bar.tool_calls_lifetime == 67
		assert bar.tokens_lifetime == 1_200

	def test_reset_clears_totals(self):
		bar = self._bar()
		bar.tool_calls_lifetime = 60
		bar.work_seconds_lifetime = 304.0
		bar.tokens_lifetime = 12_300
		bar.resetCounters()
		assert bar.tool_calls_lifetime == 0
		assert bar.work_seconds_lifetime == 0.0
		assert bar.tokens_lifetime == 0

	def test_text_shows_current_and_total(self):
		bar = self._bar()
		bar.tool_calls_lifetime = 60
		bar.work_seconds_lifetime = 304.0
		bar.tokens_lifetime = 15_300
		text = bar.text()
		assert "tools 0 (60)" in text
		assert "0:00 (5:04)" in text
		assert "~0 tok (15.3k)" in text

	def test_text_omits_parens_without_totals(self):
		bar = self._bar()
		bar.tool_calls = 3
		bar.tokens_total = 1_200
		text = bar.text()
		assert "tools 3" in text
		assert "(60)" not in text
		assert "~1.2k tok" in text

	def test_text_shows_context_when_getter_reports(self):
		bar = self._bar()
		bar.context_getter = lambda: 112_640
		text = bar.text()
		assert "ctx 112k" in text

	def test_text_hides_context_without_getter_or_zero(self):
		bar = self._bar()
		assert "ctx" not in bar.text()
		bar.context_getter = lambda: 0
		assert "ctx" not in bar.text()


class TestStatusBarChatId:
	"""The chat-id indicator next to the model port: shown when a
	chat_getter reports an id, omitted otherwise."""

	def _bar(self, cid):
		from hejcode.statusbar import StatusBar

		class _Term:
			normal = ""

		bar = StatusBar(_Term(), lambda role: "")
		bar.model_getter = lambda: "1234"
		bar.chat_getter = lambda: cid
		return bar

	def test_text_shows_port_and_chat_id(self):
		text = self._bar("abcd").text()
		assert f"{Settings.ICON_MAIN}:1234 · {Settings.ICON_BOT} abcd" in text

	def test_text_without_chat_id(self):
		text = self._bar(None).text()
		assert f"{Settings.ICON_MAIN}:1234" in text
		assert Settings.ICON_BOT not in text

	def test_text_without_model_getter_omits_chat_id(self):
		bar = self._bar("abcd")
		bar.model_getter = None
		assert Settings.ICON_BOT not in bar.text()

class TestStatusBarSafety:
	def _bar(self, safety_getter=None):
		from hejcode.statusbar import StatusBar

		class _Term:
			normal = ""

		bar = StatusBar(_Term(), lambda role: "")
		bar.safety_getter = safety_getter
		return bar

	def test_status_bar_safety_on_default(self):
		Settings.SAFETY_MODE = True
		bar = self._bar()
		assert f"{Settings.ICON_SAFETY_ON} safety:on" in bar.text()

	def test_status_bar_safety_off_default(self):
		Settings.SAFETY_MODE = False
		bar = self._bar()
		assert f"{Settings.ICON_SAFETY_OFF} safety:off" in bar.text()

	def test_status_bar_safety_getter_override(self):
		bar = self._bar(safety_getter=lambda: True)
		assert f"{Settings.ICON_SAFETY_ON} safety:on" in bar.text()
		bar.safety_getter = lambda: False
		assert f"{Settings.ICON_SAFETY_OFF} safety:off" in bar.text()


class TestChatViewFold:
	"""ui.clearChat / ui.resetChatBuffer: compress folds the current
	window into the lifetime totals; /clear wipes everything."""

	def _ui(self):
		import threading

		from hejcode.statusbar import StatusBar
		from hejcode.ui import UI

		class _Term:
			normal = ""

		ui = UI.__new__(UI)
		ui._lock = threading.Lock()
		ui.lines = []
		ui.view_follow = True
		ui.view_anchor = 0
		ui.view_chat = None
		ui.status = StatusBar(_Term(), lambda role: "")
		return ui

	def _chat(self):
		from hejcode.chats import Chat

		return Chat(seed_system=False)

	def test_compress_fold_focused_chat(self):
		ui = self._ui()
		chat = self._chat()
		ui.view_chat = chat
		ui.status.tool_calls = 60
		ui.status.work_seconds = 304.0
		ui.status.tokens_total = 12_300
		chat.tool_calls = 60
		chat.work_seconds = 304.0
		chat.tokens_total = 12_300
		ui.clearChat(keep_counters=True)
		assert ui.status.tool_calls == 0
		assert ui.status.tool_calls_lifetime == 60
		assert ui.status.work_seconds == 0.0
		assert ui.status.work_seconds_lifetime == 304.0
		assert ui.status.tokens_total == 0
		assert ui.status.tokens_lifetime == 12_300
		assert chat.tool_calls == 0
		assert chat.tool_calls_lifetime == 60
		assert chat.work_seconds == 0.0
		assert chat.work_seconds_lifetime == 304.0
		assert chat.tokens_total == 0
		assert chat.tokens_lifetime == 12_300

	def test_compress_fold_offscreen_chat(self):
		ui = self._ui()
		chat = self._chat()
		chat.tool_calls = 12
		chat.work_seconds = 61.0
		chat.tokens_total = 4_000
		ui.resetChatBuffer(chat, keep_counters=True)
		assert chat.tool_calls == 0
		assert chat.tool_calls_lifetime == 12
		assert chat.work_seconds == 0.0
		assert chat.work_seconds_lifetime == 61.0
		assert chat.tokens_total == 0
		assert chat.tokens_lifetime == 4_000

	def test_clear_wipes_totals(self):
		ui = self._ui()
		chat = self._chat()
		ui.view_chat = chat
		ui.status.tool_calls = 3
		ui.status.tool_calls_lifetime = 60
		ui.status.work_seconds_lifetime = 304.0
		ui.status.tokens_lifetime = 15_300
		chat.tool_calls_lifetime = 60
		chat.work_seconds_lifetime = 304.0
		chat.tokens_lifetime = 15_300
		ui.clearChat()
		assert ui.status.tool_calls == 0
		assert ui.status.tool_calls_lifetime == 0
		assert ui.status.work_seconds_lifetime == 0.0
		assert ui.status.tokens_lifetime == 0
		assert chat.tool_calls_lifetime == 0
		assert chat.work_seconds_lifetime == 0.0
		assert chat.tokens_lifetime == 0


class TestContextTokens:
	"""ChatClient.contextTokens: the compress threshold's count, cached
	per chat on the history version for the status bar's per-frame call."""

	def test_max_of_server_and_estimate(self, quiet_logging):
		client, chat = make_client()
		chat.messages.append({"role": "user", "content": "hello " * 500})
		est = client.estimateTokens(chat)
		chat.last_prompt_tokens = est + 10
		assert client.contextTokens(chat) == est + 10
		chat.last_prompt_tokens = 0
		client._history_version += 1  # invalidate the per-frame cache
		assert client.contextTokens(chat) == est
	def test_cached_until_history_version_bumps(self, quiet_logging):
		client, chat = make_client()
		chat.messages.append({"role": "user", "content": "hello " * 500})
		first = client.contextTokens(chat)
        # same version: served from cache even after the underlying
        # value would change
		chat.last_prompt_tokens = 999_999
		assert client.contextTokens(chat) == first
        # a history mutation bumps the version: cache invalidates
		client._history_version += 1
		assert client.contextTokens(chat) == 999_999

	def test_system_only_chat_reports_zero(self, quiet_logging):
		client, chat = make_client()
		assert len(chat.messages) <= 1
		assert client.contextTokens(chat) == 0
