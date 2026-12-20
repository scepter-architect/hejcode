"""Thread-boundary regression tests for the three races found in the
review: the settled-before-append side-quest handle (keep mode could
die silently), manual /compress racing a submitted turn (history
corruption), and the cancel Event being cleared across turns (orphan
streams escaping their late-close).

Run from the project root:

    .venv/bin/python -m pytest tests -q
"""

import threading
from types import SimpleNamespace

from test_autocompress import make_app


def _settled_handle(chat_id="bbbb", note="a note", *, finished=True):
	"""A side-quest handle frozen at the moment it settles."""
	return SimpleNamespace(
		cancelled=False,
		error=None,
		output=note,
		chat_id=chat_id,
		target_chat_id=chat_id,
		finished=threading.Event() if not finished else _setEvent(),
		cancel=threading.Event(),
	)


def _setEvent():
	ev = threading.Event()
	ev.set()
	return ev


class TestSettledHandleDiscard:
	"""/async and /why: a quest that settles before the UI thread could
	append its handle must not linger in the side-quest list (a stale
	entry reads as "someone working" forever: keep mode never fires,
	the busy hint spins, and Esc force-calls abort)."""

	def test_fast_async_quest_is_discarded(self, monkeypatch):
		app = make_app()
		app.receiver_port = app.client.model_port

		def stub(req, on_event=None):
			handle = _settled_handle()
			req.on_done(handle)  # settles (and erases) before the append
			return handle

		app.client.sideQuestAsync = stub
		app.submit("/async think about it")
		assert app.sidequests == []

	def test_fast_why_quest_is_discarded(self, monkeypatch):
		app = make_app()
		app.receiver_port = app.client.model_port
		app.client.chat.messages.append({"role": "user", "content": "work"})

		def stub(req, on_event=None):
			handle = _settled_handle(note="an answer")
			req.on_done(handle)  # settles (and erases) before the append
			return handle

		app.client.sideQuestAsync = stub
		app.submit("/why")
		assert app.sidequests == []

	def test_running_quest_stays_listed(self):
		app = make_app()
		app.receiver_port = app.client.model_port

		def stub(req, on_event=None):
			return _settled_handle(finished=False)

		app.client.sideQuestAsync = stub
		app.submit("/async think about it")
		assert len(app.sidequests) == 1


class TestCompressIsBusy:
	"""Manual /compress holds no busy flag but owns the chat: its
	clear(seed=...) mid-turn would swap the history under a live turn
	(dangling tool turns the server then rejects). Plain-text
	submissions are refused while one runs, and the compress itself is
	deliberately uncancellable."""

	def _started(self, app, monkeypatch):
		started = []
		monkeypatch.setattr(app, "x_startWorker", lambda text: started.append(text))
		return started

	def test_plain_text_refused_during_compress(self, monkeypatch):
		app = make_app()
		app.compressing.set()
		started = self._started(app, monkeypatch)
		app.submit("hello model")
		assert started == []
		assert app.pending == []
		assert any("compressing" in text for _k, text in app._posted)

	def test_offer_text_refused_during_compress(self, monkeypatch):
		app = make_app()
		app.compressing.set()
		started = self._started(app, monkeypatch)
		app.x_offerText("hello from the gui")
		assert started == []
		assert app.pending == []

	def test_esc_on_manual_compress_is_a_noop_notice(self):
		app = make_app()
		app.compressing.set()
		app.x_onCancel()
		assert not app.cancel.is_set()  # nothing was cancelled
		assert app.keep_held is False  # no cancel-block either
		assert any("cannot cancel a compress" in text for _k, text in app._posted)

	def test_double_compress_refuses(self, monkeypatch):
		app = make_app()
		app.client.chat.messages.append({"role": "user", "content": "x"})
		app.compressing.set()
		spawned = []
		monkeypatch.setattr(
			"hejcode.commands.threading.Thread",
			lambda **kw: spawned.append(kw) or SimpleNamespace(start=lambda: None),
		)
		app.commands.x_cmdCompress("")
		assert spawned == []
		assert any("already compressing" in text for _k, text in app._posted)

	def test_overflow_during_manual_compress_starts_no_second_compress(
		self, monkeypatch
	):
		"""An idle overflow (e.g. from a side-quest) landing while a
		manual /compress runs must not start a second concurrent
		compress; the threshold re-triggers at the next boundary."""
		app = make_app()
		app.compressing.set()
		spawned = []
		monkeypatch.setattr(
			"hejcode.compress.threading.Thread",
			lambda **kw: spawned.append(kw) or SimpleNamespace(start=lambda: None),
		)
		app.x_stopForCompress("side-quest overflow")
		assert spawned == []
		assert not app.cancel.is_set()
		assert any("already running" in text for _k, text in app._posted)

	def test_esc_during_auto_compress_suppresses_resume(self, monkeypatch):
		"""busy held (worker's finally), compress runs anyway; an Esc in
		the compress phase must stop the auto-resume, not the
		compress."""
		app = make_app()
		app.busy.set()
		app.compress_requested.set()
		monkeypatch.setattr(app.client, "streamChat", lambda *a, **k: iter([]))
		app.pending.append("queued while compressing")

		def fake_run(source):
			app.cancel.set()  # the user hits Esc during the compress
			return True

		monkeypatch.setattr(app, "x_autoCompressRun", fake_run)
		started = self._started(app, monkeypatch)
		app.x_worker("go", "test")
		assert started == []  # no continuation turn
		assert app.pending == ["queued while compressing"]  # cancel-block
		assert not app.busy.is_set()
		assert not app.cancel.is_set()  # app-visible flag reset


class TestPerTurnCancelEvent:
	"""The cancel flag is a fresh Event per turn, never cleared: an
	orphan x_completion thread of a cancelled request still holds the
	old, SET Event, so its late-arriving stream gets closed and its
	late error logged instead of being mistaken for a healthy new
	turn."""

	def test_startworker_swaps_in_fresh_event(self, monkeypatch):
		app = make_app()
		old = app.cancel
		old.set()  # previous turn was cancelled
		captured = []

		class _Thread:
			def __init__(self, *, target, args, **kw):
				captured.append(args)

			def start(self):
				pass

		monkeypatch.setattr("hejcode.worker.threading.Thread", _Thread)
		app.x_startWorker("next turn")
		_turn_text, _chat_id, cancel = captured[0]
		assert cancel is not old
		assert not cancel.is_set()  # the new turn starts uncancelled
		assert old.is_set()  # the old Event stays lit for its orphan
		assert app.cancel is cancel

	def test_worker_honors_its_bound_event_after_phase_swap(self, monkeypatch):
		"""The worker bound an already-cancelled Event: it unwinds as a
		cancellation and swaps a fresh Event in for the app to see;
		the bound Event stays lit forever for orphan threads."""
		app = make_app()
		bound = threading.Event()
		bound.set()  # Esc landed before the worker even bound it
		monkeypatch.setattr(
			app.client, "streamChat", lambda *a, **k: iter([("text", "hi")])
		)
		app.x_worker("go", "test", bound)
		assert any("request cancelled" in text for _k, text in app._posted)
		assert bound.is_set()  # the orphan's signal is never erased
		assert app.cancel is not bound
		assert not app.cancel.is_set()
