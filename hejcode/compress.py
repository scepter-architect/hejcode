import threading

from .chatlog import ChatLog
from .client import ChatClient
from .settings import Settings


class Compressor:
	def __init__(self, app) -> None:
		self.app = app
		self.compressing = threading.Event()
		self.compress_requested = threading.Event()
		self.compress_source = "main chat threshold"

	def worker(self, chat=None) -> bool:
		app = self.app
		target = chat if chat is not None else app.client.chat
		self.compressing.set()
		try:
			summary = app.client.summarize(chat=target)
			if not summary.strip():
				app.ui.post("error", "compress failed: empty summary")
				ChatLog.log(target.id, "error", "compress failed: empty summary")
				return False
			ChatLog.newSession(target.id)
			app.client.clear(seed=summary, chat=target)
			if target is app.client.chat:
				app.ui.clearChat(keep_counters=True)
				app.ui.post("user", summary)
				app.ui.post("system", "chat continues from the summary above.")
			else:
				app.ui.resetChatBuffer(target, keep_counters=True)
				app.ui.appendToChat(target, "user", summary)
				app.ui.appendToChat(
					target, "system", "chat continues from the summary above."
				)
				app.ui.post(
					"system", f"chat {target.id} compressed in the background."
				)
			return True
		except Exception as exc:
			app.ui.post("error", f"compress failed: {ChatClient.describeError(exc)}")
			app.x_logError(target.id, "compress failed", exc)
			return False
		finally:
			self.compressing.clear()

	def request(self, source: str) -> None:
		if self.compress_requested.is_set() or self.compressing.is_set():
			return
		self.compress_source = source
		self.compress_requested.set()

	def stopFor(self, source: str) -> None:
		app = self.app
		self.request(source)
		if app.busy.is_set() or app.client.turnActive:
			app.cancel.set()
			app.client.abort()
			app.ui.post(
				"system",
				(
					f"context limit on {source} -- stopping work to "
					"compress the main chat..."
				),
			)
			return
		if self.compressing.is_set():
			app.ui.post(
				"system",
				f"context limit on {source}: a compress is already running.",
			)
			return
		threading.Thread(
			target=app.x_autoCompressIdle,
			args=(source,),
			daemon=True,
		).start()

	def run(self, source: str) -> bool:
		app = self.app
		self.compress_requested.clear()
		chat = app.client.chat
		tokens = max(
			chat.last_prompt_tokens,
			app.client.estimateTokens(chat),
		)
		app.ui.post(
			"system",
			(
				f"auto-compress ({source}): ~{tokens} tokens reached, "
				"compressing the chat..."
			),
		)
		return app.x_compressWorker(chat=chat)

	def idle(self, source: str) -> None:
		if self.run(source):
			self.app.x_submitContinuation(
				"auto-compress: continuation submitted.",
				prompt=Settings.CONTINUATION_PROMPT,
			)

	def due(self) -> bool:
		return self.app.client.compressDue(self.app.client.chat)
