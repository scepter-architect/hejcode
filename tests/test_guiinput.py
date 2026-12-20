"""The /input window command and its delivery path (App.x_offerText).

The real Tk window is never opened here: main.GuiInput is replaced with a
fake that records show()/hide() calls, so the tests exercise the contract
around it -- the visibility flag as the only state, idempotent open,
queue-friendly commands, and how one delivered string reaches the pending
queue or a fresh worker. The real Tk path needs a display and lives in
the manual smoke script.

Every test runs under the conftest `models` fixture; App is built bare via
make_app (test_autocompress).
"""

import time

from test_autocompress import make_app

from hejcode.settings import Settings


class FakeGui:
	"""Stand-in for GuiInput: records calls, tracks visibility itself."""

	def __init__(self, send_cb, notify_cb):
		self.send_cb = send_cb
		self.notify_cb = notify_cb
		self.shown = False
		self.stopped = False
		self.starts = 0

	def start(self):
		self.starts += 1

	def show(self):
		self.start()
		self.shown = True

	def hide(self):
		self.shown = False

	def visible(self):
		return self.shown

	def stopWindow(self):
		self.stopped = True


def stub_gui(monkeypatch):
	"""Route App.x_cmdInput's construction through FakeGui and return a
	helper giving the app its recorded instance (None until built)."""
	built = []

	def factory(send_cb, notify_cb):
		gui = FakeGui(send_cb, notify_cb)
		built.append(gui)
		return gui

	monkeypatch.setattr("hejcode.commands.GuiInput", factory)
	return lambda: built[-1] if built else None


class TestInputCommand:
	"""/input on|off/bare: the visibility flag is the state."""

	def test_bare_before_any_open_reports_closed(self):
		app = make_app()
		app.x_commandPrompt("/input", "")
		assert any(
			"gui input window closed" in text for _, text in app._posted
		)

	def test_off_without_window_reports_not_open(self):
		app = make_app()
		app.x_commandPrompt("/input", "off")
		assert any(
			"gui input window is not open" in text for _, text in app._posted
		)

	def test_bad_argument_refuses(self):
		app = make_app()
		app.x_commandPrompt("/input", "sideways")
		assert any(kind == "error" and "usage:" in text for kind, text in app._posted)

	def test_on_shows_the_window_and_bare_then_reports_open(self, monkeypatch):
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.x_commandPrompt("/input", "on")
		gui = get_gui()
		assert gui is not None and gui.visible()
		app._posted.clear()
		app.x_commandPrompt("/input", "")
		assert any("gui input window open" in text for _, text in app._posted)

	def test_on_is_idempotent(self, monkeypatch):
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.x_commandPrompt("/input", "on")
		app._posted.clear()
		app.x_commandPrompt("/input", "on")
		assert get_gui().starts == 1  # no second window
		assert any("already open" in text for _, text in app._posted)

	def test_off_hides_and_keeps_the_instance(self, monkeypatch):
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.x_commandPrompt("/input", "on")
		gui = get_gui()
		app.x_commandPrompt("/input", "off")
		assert not gui.visible()
		app._posted.clear()
		app.x_commandPrompt("/input", "")
		assert any("gui input window closed" in text for _, text in app._posted)

	def test_reopen_reuses_the_same_window(self, monkeypatch):
		"""Hide then show again: one instance, so the draft survives -- the
		window is not rebuilt behind the user."""
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.x_commandPrompt("/input", "on")
		first = get_gui()
		app.x_commandPrompt("/input", "off")
		app.x_commandPrompt("/input", "on")
		assert get_gui() is first
		assert first.visible()

	def test_quit_stops_the_window_thread(self, monkeypatch):
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.x_commandPrompt("/input", "on")
		gui = get_gui()
		app.submit("/quit")
		assert gui.stopped is True

	def test_queue_friendly_while_busy(self, monkeypatch):
		"""/input works while a turn runs (showing the window is most
		useful exactly then) instead of getting the busy rejection."""
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.busy.set()
		before = len(app._posted)
		app.submit("/input on")
		assert len(app._posted) == before + 1  # one notice, no rejection
		assert get_gui() is not None
		assert not any(
			"busy: a request is already running" in text
			for _, text in app._posted
		)

	def test_completion_offers_input(self):
		app = make_app()
		assert "/input" in app.x_commands("/in")

	def test_help_lists_input(self):
		assert "/input [on|off]" in Settings.HELP_TEXT


class TestOfferText:
	"""x_offerText: the plain-text path of submit(), no command dispatch."""

	def test_idle_delivery_starts_a_worker(self, monkeypatch):
		app = make_app()
		started = []
		monkeypatch.setattr(app, "x_startWorker", lambda text: started.append(text))
		app.x_offerText("line one\nline two")
		assert started == ["line one\nline two"]
		assert app._posted[0] == ("user", "line one\nline two")

	def test_busy_delivery_queues(self, monkeypatch):
		app = make_app()
		started = []
		monkeypatch.setattr(app, "x_startWorker", lambda text: started.append(text))
		app.busy.set()
		app.x_offerText("queued from the window")
		assert started == []
		assert app.pending == ["queued from the window"]
		assert any(kind == "system" and text == "queued." for kind, text in app._posted)

	def test_command_text_is_refused(self, monkeypatch):
		app = make_app()
		started = []
		monkeypatch.setattr(app, "x_startWorker", lambda text: started.append(text))
		app.x_offerText("/clear")
		assert started == []
		assert app.pending == []
		assert any(
			kind == "error" and "sends text only" in text
			for kind, text in app._posted
		)

	def test_blank_text_is_ignored(self, monkeypatch):
		app = make_app()
		started = []
		monkeypatch.setattr(app, "x_startWorker", lambda text: started.append(text))
		app.x_offerText("   \n  ")
		assert started == []
		assert app._posted == []

	def test_view_only_chat_refuses(self, monkeypatch):
		app = make_app()
		started = []
		monkeypatch.setattr(app, "x_startWorker", lambda text: started.append(text))
		app.client.chat.view_only = True  # a side-quest chat is focused
		app.x_offerText("where does this go?")
		assert started == []
		assert app.pending == []
		assert any(
			kind == "error" and "view-only side-quest" in text
			for kind, text in app._posted
		)

	def test_delivery_releases_the_post_cancel_keep_block(self, monkeypatch):
		app = make_app()
		app.keep_held = True  # the state after an Esc
		monkeypatch.setattr(app, "x_startWorker", lambda text: None)
		app.x_offerText("back to work")
		assert app.keep_held is False

	def test_send_cb_from_the_window_reaches_the_app(self, monkeypatch):
		"""End-to-end through the fake window: the callback handed to
		GuiInput is App.x_offerText bound to the same app."""
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.x_commandPrompt("/input", "on")
		gui = get_gui()
		started = []
		monkeypatch.setattr(app, "x_startWorker", lambda text: started.append(text))
		gui.send_cb("hello from the window")
		assert started == ["hello from the window"]

	def test_notify_cb_posts_an_error_line(self, monkeypatch):
		"""The Tk-unavailable path: GuiInput reports through the notify
		callback, which lands as an error line in the pane."""
		get_gui = stub_gui(monkeypatch)
		app = make_app()
		app.x_commandPrompt("/input", "on")
		gui = get_gui()
		gui.notify_cb("gui input unavailable: no display")
		assert any(
			kind == "error" and "no display" in text for kind, text in app._posted
		)


class TestGuiLifetime:
	"""The real GuiInput object's own contract (no Tk needed to check the
	flag bookkeeping; the thread is stubbed at GuiInput.run)."""

	def test_visible_tracks_show_and_hide(self, monkeypatch):
		from hejcode.guiinput import GuiInput

		monkeypatch.setattr(GuiInput, "run", lambda *a: None)

		gui = GuiInput(lambda text: None, lambda note: None)
		assert not gui.visible()
		gui.show()
		assert gui.visible()
		gui.hide()
		assert not gui.visible()

	def test_failed_startup_leaves_the_flag_clear(self, monkeypatch):
		"""A thread body that fails instantly (the Tk-unavailable path
		clears the visibility Event): show() must not overwrite that."""
		def failing(ctx):
			ctx.shown.clear()
			ctx.notify_cb("gui input unavailable: no display")

		from hejcode.guiinput import GuiInput

		monkeypatch.setattr(GuiInput, "run", failing)

		gui = GuiInput(lambda text: None, lambda note: None)
		gui.show()
		for _ in range(100):
			if not gui.thread.is_alive():
				break
			time.sleep(0.01)
		assert not gui.visible()

	def test_stop_releases_the_thread(self, monkeypatch):
		"""A thread body that waits for the stop Event: stopWindow() must
		let it finish (the app's teardown path)."""
		seen = {}

		def fake_run(ctx):
			seen["stop"] = ctx.stop
			ctx.stop.wait(2.0)

		from hejcode.guiinput import GuiInput

		monkeypatch.setattr(GuiInput, "run", fake_run)

		gui = GuiInput(lambda text: None, lambda note: None)
		gui.show()
		for _ in range(100):
			if "stop" in seen:
				break
			time.sleep(0.01)
		assert "stop" in seen and not seen["stop"].is_set()
		gui.stopWindow()
		for _ in range(100):
			if not gui.thread.is_alive():
				break
			time.sleep(0.01)
		assert not gui.thread.is_alive()
