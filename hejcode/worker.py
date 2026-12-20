import threading

from .cancel import ClientCancelled
from .client import ChatClient
from .settings import Settings


class TurnWorker:
	def __init__(self, app) -> None:
		self.app = app

	def start(self, user_text: str) -> None:
		app = self.app
		with app.pending_lock:
			if app.busy.is_set():
				app.pending.append(user_text)
				return
			app.busy.set()
			app.cancel = threading.Event()
		cancel = app.cancel
		app.ui.busy = True
		threading.Thread(
			target=app.x_worker,
			args=(user_text, app.client.current_id, cancel),
			daemon=True,
		).start()

	def x_worker(
		self, user_text: str, turn_chat_id: str, cancel: threading.Event | None = None
	) -> None:
		app = self.app
		cancel = app.cancel if cancel is None else cancel
		try:
			for kind, payload in app.client.streamChat(
				user_text, cancel, take_pending=app.x_takePending
			):
				if cancel.is_set():
					raise ClientCancelled
				self.x_dispatchWorkerEvent(kind, payload)
		except ClientCancelled:
			pass
		except Exception as exc:
			self.x_handleWorkerError(exc, turn_chat_id, cancel)
		finally:
			self.x_finalizeWorkerTurn(cancel.is_set(), app.compress_requested.is_set())

	def x_dispatchWorkerEvent(self, kind: str, payload: object) -> None:
		app = self.app
		if kind == "text":
			app.ui.post("stream", payload)
		elif kind == "thinking":
			app.ui.post("thinking", payload)
		elif kind == "tool_start":
			app.ui.tool_calls += len(payload)
			for name, args in payload:
				app.ui.post("tool", f"{name}: {app.x_toolBrief(name, args)}")
		elif kind == "tool_result":
			for _cid, name, result in payload:
				if result.startswith("error:"):
					app.ui.post("error", f"{name} -> {result}")
				elif Settings.SHOW_TOOL_RESULTS:
					app.ui.post("tool", f"{name} ->\n{result}")
		elif kind == "resolved":
			port, shard, model_id = payload
			app.ui.post("system", f"resolved {shard!r} -> {model_id} @ :{port}")
		elif kind == "compress_due":
			app.x_requestCompress("main chat threshold")
			app.ui.post(
				"system",
				(
					f"context threshold reached (~{payload} tokens) "
					"-- stopping work to compress the main chat..."
				),
			)
		elif kind == "retry":
			count, desc = payload
			app.retries = count
			if count == 1:
				limit = Settings.TRANSIENT_RETRY_LIMIT
				hint = (
					f"giving up after {limit} retries"
					if limit
					else "retrying until the server recovers"
				)
				app.ui.post(
					"system",
					(
						f"transient failure: {desc} -- retrying with "
						f"a growing backoff, {hint} (Esc cancels)."
					),
				)

	def x_handleWorkerError(
		self, exc: BaseException, turn_chat_id: str, cancel: threading.Event
	) -> None:
		app = self.app
		if cancel.is_set():
			app.x_logError(turn_chat_id, "cancelled turn ended with", exc)
		elif ChatClient.isContextError(exc):
			app.ui.post("error", f"context overflow: {exc}")
			app.x_logError(turn_chat_id, "context overflow", exc)
			app.x_requestCompress("context overflow")
		else:
			app.ui.post(
				"error", f"request failed: {ChatClient.describeError(exc)}"
			)
			app.x_logError(turn_chat_id, "request failed", exc)

	def x_finalizeWorkerTurn(self, cancelled: bool, auto: bool) -> None:
		app = self.app
		app.retries = 0
		resume = False
		if cancelled and not auto:
			app.ui.post("system", "request cancelled.")
			app.cancel = threading.Event()
			with app.pending_lock:
				dropped, app.pending = app.pending, []
			if dropped:
				self.dropQueued(dropped)
				app.ui.post(
					"system", (f"{len(dropped)} queued message(s) dropped.")
				)
		elif auto or app.x_autoCompressDue():
			app.cancel = threading.Event()
			resume = app.x_autoCompressRun(app.compress_source)
			if app.cancel.is_set():
				resume = False
				cancelled = True
				app.cancel = threading.Event()
		app.busy.clear()
		app.ui.busy = False
		if resume:
			app.x_submitContinuation(
				"auto-compress: continuation submitted.",
				prompt=Settings.CONTINUATION_PROMPT,
			)
		else:
			pending = [] if cancelled else self.takePending()
			if pending:
				app.x_startWorker(pending[0])

	def takePending(self) -> list:
		app = self.app
		with app.pending_lock:
			pending, app.pending = app.pending, []
		self.dropQueued(pending)
		return pending

	def dropQueued(self, queued: list) -> None:
		for _text in queued:
			self.app.ui.dropQueuedNotice()

	def submitContinuation(self, note: str, prompt: str | None = None) -> None:
		app = self.app
		app.keep_held = False
		prompt = prompt or Settings.KEEP_PROMPT
		app.ui.post("user", prompt)
		app.ui.post("system", note)
		app.x_startWorker(prompt)

	def onCancel(self) -> None:
		app = self.app
		if app.compressing.is_set() and not app.busy.is_set():
			app.ui.post("system", "compressing: Esc cannot cancel a compress.")
			return
		if app.busy.is_set():
			app.cancel.set()
			app.ui.post("system", "cancelling...")
		for handle in app.sidequests:
			handle.cancel.set()
		if app.cancel.is_set() or app.sidequests:
			app.client.abort()
		app.keep_held = True
