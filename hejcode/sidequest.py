import re
import threading
from collections.abc import Callable
from dataclasses import dataclass

from .cancel import ClientCancelled
from .chatlog import ChatLog
from .chats import Chat
from .settings import Settings


@dataclass
class StreamConsumerContext:
	response: object
	cancel: threading.Event | None = None
	on_text: object | None = None
	log_chat_id: str | None = None

@dataclass
class SideQuestRequest:
	text: str
	prompt: str
	port: str | None = None
	max_tokens: int | None = None
	cancel: threading.Event | None = None
	on_text: Callable[[str], None] | None = None
	on_done: Callable[["SideQuestHandle"], None] | None = None
	log_chat_id: str | None = None


class SideQuestHandle:

	def __init__(self, chat_id: str):
		self.chat_id = chat_id
		self.finished = threading.Event()
		self.cancel = threading.Event()
		self.output: str | None = None
		self.error: BaseException | None = None
		self.cancelled = False

	def isDone(self) -> bool:
		return self.finished.is_set()

	def wait(self, timeout: float | None = None) -> bool:
		return self.finished.wait(timeout)

	def result(self, timeout: float | None = None) -> str:
		if not self.finished.wait(timeout):
			raise TimeoutError("side-quest still running")
		if self.cancelled:
			raise ClientCancelled
		if self.error is not None:
			raise self.error
		return self.output or ""


class SideQuestRunner:

	def __init__(self, client) -> None:
		self.client = client

	def buildPrompt(self, prompt: str, text: str) -> str:
		if "$text" in prompt:
			return prompt.replace("$text", text)
		return f"{prompt}\n\n{text}"

	def run(self, req: SideQuestRequest) -> str:
		client = self.client
		content = self.buildPrompt(req.prompt, req.text)
		response = client.x_completion(
			req.cancel,
			log_chat_id=req.log_chat_id,
			messages=[{"role": "user", "content": content}],
			**client.x_completionParams(
				stream=True,
				port=req.port,
				max_tokens=req.max_tokens or Settings.SIDEQUEST_MAX_TOKENS,
			),
		)
		rid = client.x_registerStream(response)
		try:
			return client.x_collectStream(
				StreamConsumerContext(
					response=response,
					cancel=req.cancel,
					on_text=req.on_text,
					log_chat_id=req.log_chat_id,
				)
			).strip()
		finally:
			client.x_unregisterStream(rid)

	def evaluateShellSafety(self, command: str) -> tuple[bool, str]:
		for pattern in Settings.SAFETY_PREFILTER_READ_ONLY:
			if re.match(pattern, command):
				return True, "prefilter recognized read-only command"
		try:
			reply = self.client.sideQuest(
				SideQuestRequest(text=command, prompt=Settings.SAFETY_EVAL_PROMPT)
			)
			first_line = reply.strip().splitlines()[0].strip() if reply.strip() else ""
			if first_line.upper().startswith("SAFE"):
				reason = first_line[4:].strip(": -") or "read-only command"
				return True, reason
			if first_line.upper().startswith("MUTATING"):
				reason = first_line[8:].strip(": -") or "mutating command"
				return False, reason
			return False, f"evaluator returned ambiguous verdict: {first_line or 'empty'}"
		except Exception as exc:
			return False, f"safety evaluation error: {exc}"

	def x_settleCancel(self, chat_id: str, handle: SideQuestHandle, emit) -> None:
		handle.cancelled = True
		ChatLog.log(chat_id, "system", "side-quest cancelled.")
		emit("system", "side-quest cancelled.")

	def start(
		self, req: SideQuestRequest, on_event=None
	) -> SideQuestHandle:
		client = self.client
		chat = Chat(seed_system=False)
		chat.id = Chat.newId(client.chats)
		chat.view_only = True
		client.chats[chat.id] = chat
		content = self.buildPrompt(req.prompt, req.text)
		chat.messages.append({"role": "user", "content": content})
		ChatLog.log(chat.id, "user", content)
		event = on_event or client.on_sidequest_event
		emit_state = {"failed": False}

		def emit(kind: str, text: str) -> None:
			if event is None:
				return
			try:
				event(chat.id, kind, text)
			except Exception as exc:
				if not emit_state["failed"]:
					emit_state["failed"] = True
					ChatLog.note(chat.id, "side-quest event callback failed", exc)

		emit("dispatch", content)
		handle = SideQuestHandle(chat.id)

		def run() -> None:
			streamed = False

			def on_text(delta: str) -> None:
				nonlocal streamed
				streamed = True
				emit("stream", delta)

			try:
				handle.output = self.run(
					SideQuestRequest(
						text=req.text,
						prompt=req.prompt,
						port=req.port,
						max_tokens=req.max_tokens,
						cancel=handle.cancel,
						on_text=on_text,
						log_chat_id=chat.id,
					)
				)
				chat.messages.append({"role": "assistant", "content": handle.output})
				ChatLog.log(chat.id, "assistant", handle.output)
				if not streamed:
					emit("assistant", handle.output)
			except ClientCancelled:
				self.x_settleCancel(chat.id, handle, emit)
			except Exception as exc:
				if handle.cancel.is_set():
					self.x_settleCancel(chat.id, handle, emit)
				else:
					handle.error = exc
					ChatLog.log(
						chat.id,
						"error",
						f"side-quest failed: {exc}\n{ChatLog.safeTraceback(exc)}",
					)
					emit("error", f"side-quest failed: {exc}")
			finally:
				handle.finished.set()
				if req.on_done is not None:
					try:
						req.on_done(handle)
					except Exception as exc:
						ChatLog.note(chat.id, "side-quest on_done callback failed", exc)
		threading.Thread(target=run, daemon=True).start()
		return handle