"""App-level command tests: the /why side-quest fork, busy-turn command
rejection, and model-name (nickname) resolution with its Tab completion.

App is built bare via App.__new__ with a stubbed ui (make_app, shared
with test_autocompress); side-quest dispatch is stubbed at
client.sideQuestAsync so nothing touches the network. Every test
runs under the conftest `models` fixture (ports 1234/1236, default
1234).
"""

import threading
from types import SimpleNamespace

from test_autocompress import make_app

from hejcode.settings import Settings


def with_nicknames():
	"""Give the fixture ports nicknames for the resolution tests."""
	Settings.MODELS["1234"]["nickname"] = "xilix"
	Settings.MODELS["1236"]["nickname"] = "skynet"


class TestModelNames:
	"""x_modelKey: an exact key wins, then the first case-insensitive
	nickname match; unknown args raise KeyError."""

	def test_exact_key_wins(self):
		assert __import__("main").App.x_modelKey("1234") == "1234"

	def test_nickname_resolves(self):
		with_nicknames()
		app = make_app()
		assert app.x_modelKey("skynet") == "1236"
		assert app.x_modelKey("XILIX") == "1234"  # case-insensitive

	def test_unknown_raises(self):
		app = make_app()
		try:
			app.x_modelKey("nope")
		except KeyError:
			pass
		else:
			raise AssertionError("KeyError expected")

	def test_model_command_switches_by_nickname(self):
		with_nicknames()
		app = make_app()
		app.x_commandPrompt("/model", "skynet")
		assert app.client.model_port == "1236"
		assert any(
			"model switched to :1236" in text for _, text in app._posted
		)

	def test_model_command_unknown_name_refuses(self):
		app = make_app()
		app.x_commandPrompt("/model", "skynet")
		assert app.client.model_port == "1234"
		assert any(
			kind == "error" and "unknown model 'skynet'" in text
			for kind, text in app._posted
		)

	def test_bare_model_list_shows_nicknames(self):
		with_nicknames()
		app = make_app()
		app.x_commandPrompt("/model", "")
		listed = [text for kind, text in app._posted if kind == "system"]
		assert any(":1236 (skynet)" in text for text in listed)

	def test_ports_hint_lists_nicknames(self):
		with_nicknames()
		app = make_app()
		hint = app.x_portsHint()
		assert ":1234 (xilix)" in hint
		assert ":1236 (skynet)" in hint

	def test_completion_offers_nicknames(self):
		with_nicknames()
		app = make_app()
		cands = app.x_commands("/model s")
        # one candidate per server: the nickname when the entry has
        # one, else its key (file order); typing "/model s" narrows to
        # the sole nickname match in the pane
		assert cands == ["/model xilix", "/model skynet"]
		assert "/model skynet".startswith("/model s")

	def test_completion_falls_back_to_keys(self):
		app = make_app()  # no nicknames in the fixture list
		cands = app.x_commands("/model 1")
		assert cands == ["/model 1234", "/model 1236"]

	def test_other_commands_not_model_completed(self):
		app = make_app()
		cands = app.x_commands("/focus ")
		assert all("skynet" not in c for c in cands)


class TestBusyRejection:
	def test_commands_rejected_while_busy(self):
		app = make_app()
		app.busy.set()
		app.submit("/status")
		assert any(
			"busy: a request is already running" in text
			for _, text in app._posted
		)


class TestWhyCommand:
	"""/why: fork the current transcript into an async side-quest chat
	on the receiver port; runs alongside a busy turn (like /async); the
	answer is displayed when it settles and the handle is pruned from
	the side-quest list -- nothing is injected into the current chat."""

	@staticmethod
	def _stub_dispatch(app):
		"""Replace client.sideQuestAsync with a capture; returns
		(calls, fake_handle). The recorded on_done settles the fake."""
		handle = SimpleNamespace(
			cancelled=False, error=None, output=None, chat_id="bbbb",
			finished=threading.Event(),
		)
		calls = []

		def stub(req):
			calls.append(req)
			return handle

		app.client.sideQuestAsync = stub
		return calls, handle

	def test_dispatches_transcript_to_receiver(self):
		app = make_app()
		app.receiver_port = "1236"
		app.client.chat.messages.append(
			{"role": "user", "content": "work in progress"}
		)
		calls, handle = self._stub_dispatch(app)
		app.busy.set()  # runs alongside the busy turn
		app.submit("/why")
		assert app.busy.is_set()  # no turn was started
		req = calls[0]
		assert req.port == "1236"
		assert req.prompt == Settings.WHY_PROMPT
		assert req.max_tokens == Settings.WHY_MAX_TOKENS
		assert req.text.startswith("=== system ===")
		assert "work in progress" in req.text
		assert "Question:" not in req.text
		assert app.sidequests == [handle]
		assert any(
			"/why dispatched to :1236" in text for _, text in app._posted
		)

	def test_question_is_appended_to_transcript(self):
		app = make_app()
		app.receiver_port = "1234"
		app.client.chat.messages.append(
			{"role": "user", "content": "work in progress"}
		)
		calls, _handle = self._stub_dispatch(app)
		app.submit("/why is this taking so long?")
		assert calls[0].text.endswith(
			"\n\nQuestion: is this taking so long?"
		)

	def test_settled_answer_is_displayed_and_pruned(self):
		app = make_app()
		app.receiver_port = "1234"
		app.client.chat.messages.append(
			{"role": "user", "content": "work in progress"}
		)
		calls, handle = self._stub_dispatch(app)
		app.submit("/why")
		handle.output = "recognize the progress; check the tests next"
		calls[0].on_done(handle)
		# displayed as a side-quest line (never injected into history)
		# and the handle is pruned from the side-quest list
		assert app.sidequests == []
		assert any(
			kind == "sidequest" and "recognize the progress" in text
			for kind, text in app._posted
		)

	def test_settled_failure_is_reported(self):
		app = make_app()
		app.receiver_port = "1234"
		app.client.chat.messages.append(
			{"role": "user", "content": "work in progress"}
		)
		calls, handle = self._stub_dispatch(app)
		app.submit("/why")
		handle.error = RuntimeError("server gone")
		calls[0].on_done(handle)
		assert any(
			kind == "error" and "/why failed" in text
			for kind, text in app._posted
		)

	def test_empty_chat_refuses(self):
		app = make_app()
		app.receiver_port = "1234"
		calls, _handle = self._stub_dispatch(app)
		app.submit("/why")
		assert calls == []
		assert any(
			"nothing to ask about yet" in text for _, text in app._posted
		)

	def test_bad_receiver_port_falls_back(self):
		app = make_app()
		app.receiver_port = "9999"
		app.client.chat.messages.append(
			{"role": "user", "content": "work in progress"}
		)
		calls, _handle = self._stub_dispatch(app)
		app.submit("/why")
		assert calls[0].port == app.client.model_port
		assert any(
			"unavailable; using" in text for _, text in app._posted
		)

	def test_help_lists_why(self):
		assert "/why [question]" in Settings.HELP_TEXT


class TestRedraw:
	"""/redraw: force a full repaint. The handler defers the whole job
	to the UI (drop the render-in-place diff cache) and then posts a
	notice so it lands on the fresh screen; it is queue-friendly (works
	while a turn runs, no busy rejection)."""

	def _app_with_redraw_spy(self, app):
		calls = []

		def force_redraw():
			calls.append(1)

		app.ui.x_forceRedraw = force_redraw
		return calls

	def test_handler_repaints_then_posts(self):
		app = make_app()
		calls = self._app_with_redraw_spy(app)
		app.commands.x_cmdRedraw("")
		assert calls == [1]
		assert app._posted[-1] == ("system", "redrawn.")

	def test_dispatched_via_command_handlers(self):
		assert Settings.COMMANDS["/redraw"][0] == "x_cmdRedraw"

	def test_while_busy_not_rejected(self):
		app = make_app()
		app.busy.set()
		calls = self._app_with_redraw_spy(app)
		app.submit("/redraw")
		assert calls == [1]  # the repaint ran despite the busy turn
		assert not any("busy:" in text for _, text in app._posted)

	def test_help_lists_redraw(self):
		assert "/redraw" in Settings.HELP_TEXT

	def test_tab_completes(self):
		# x_commands returns the full candidate list; the UI filters
		# it by prefix
		app = make_app()
		assert "/redraw" in app.x_commands("")


class TestSafetyCommand:
	def test_query_status(self):
		app = make_app()
		Settings.SAFETY_MODE = True
		app.commands.x_cmdSafety("")
		assert app._posted[-1] == ("system", "safety is on.")
		Settings.SAFETY_MODE = False
		app.commands.x_cmdSafety("")
		assert app._posted[-1] == ("system", "safety is off.")

	def test_toggle_on_and_off(self):
		app = make_app()
		app.commands.x_cmdSafety("off")
		assert Settings.SAFETY_MODE is False
		assert app._posted[-1] == ("system", "safety mode off.")
		app.commands.x_cmdSafety("on")
		assert Settings.SAFETY_MODE is True
		assert app._posted[-1] == ("system", "safety mode on.")

	def test_invalid_argument_shows_usage(self):
		app = make_app()
		Settings.SAFETY_MODE = True
		app.commands.x_cmdSafety("invalid")
		assert Settings.SAFETY_MODE is True
		assert app._posted[-1] == ("error", "usage: /safety [on|off]")

	def test_queue_friendly_while_busy(self):
		app = make_app()
		app.busy.set()
		app.submit("/safety off")
		assert Settings.SAFETY_MODE is False
		assert app._posted[-1] == ("system", "safety mode off.")

	def test_help_lists_safety(self):
		assert "/safety [on|off]" in Settings.HELP_TEXT

	def test_tab_completes(self):
		app = make_app()
		assert "/safety" in app.x_commands("")
