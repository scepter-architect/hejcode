#!/usr/bin/env python3

import json
import sys
import threading

from hejcode.chatlog import ChatLog
from hejcode.client import ChatClient
from hejcode.commands import CommandDispatch
from hejcode.compress import Compressor
from hejcode.headless import HeadlessRunner
from hejcode.keepmode import KeepMode
from hejcode.lazy import LazyComponent
from hejcode.settings import Settings, SettingsError
from hejcode.skills import Skills
from hejcode.ui import UI
from hejcode.worker import TurnWorker


class App:
	keepmode = LazyComponent(KeepMode)

	@property
	def keep_on(self):
		return self.keepmode.keep_on

	@keep_on.setter
	def keep_on(self, v):
		self.keepmode.keep_on = v

	@property
	def keep_held(self):
		return self.keepmode.keep_held

	@keep_held.setter
	def keep_held(self, v):
		self.keepmode.keep_held = v

	compressor = LazyComponent(Compressor)
	commands = LazyComponent(CommandDispatch)
	worker = LazyComponent(TurnWorker)

	@property
	def compressing(self):
		return self.compressor.compressing

	@compressing.setter
	def compressing(self, v):
		self.compressor.compressing = v

	@property
	def compress_requested(self):
		return self.compressor.compress_requested

	@compress_requested.setter
	def compress_requested(self, v):
		self.compressor.compress_requested = v

	@property
	def compress_source(self):
		return self.compressor.compress_source

	@compress_source.setter
	def compress_source(self, v):
		self.compressor.compress_source = v

	@staticmethod
	def x_logError(chat_id: str, label: str, exc: BaseException) -> None:
		ChatLog.log(
			chat_id,
			"error",
			f"{label}: {exc}\n{ChatLog.safeTraceback(exc)}",
		)

	@staticmethod
	def x_toolBrief(name: str, args: dict) -> str:
		if name == "run_shell_command":
			brief = str(args.get("command", ""))
		elif name == "edit_file":
			rng = str(args.get("start", "?"))
			if args.get("end") not in (None, args.get("start")):
				rng += f"-{args['end']}"
			brief = f"{args.get('path', '?')} {args.get('operation', '?')} lines {rng}"
		else:
			brief = json.dumps(args, ensure_ascii=False)
		brief = " ".join(brief.split())
		if len(brief) > Settings.TOOL_BRIEF_MAX:
			brief = brief[: Settings.TOOL_BRIEF_MAX - 3] + "..."
		return brief

	def __init__(self) -> None:
		ChatLog.captureStderr()
		self.client = ChatClient()
		self.ui = UI()
		self.skills = Skills.loadSkills()
		self.busy = threading.Event()
		self.cancel = threading.Event()
		self.pending: list[str] = []
		self.pending_lock = threading.Lock()
		self.sidequests: list = []
		self.receiver_port = Settings.SIDEQUEST_ASYNC_PORT
		self.gui = None
		self.retries = 0
		self.client.on_sidequest_event = self.x_sideQuestEvent
		threading.excepthook = self.x_threadExcepthook

	def x_threadExcepthook(self, args: threading.ExceptHookArgs) -> None:
		exc = args.exc_value
		if exc is None or isinstance(exc, SystemExit):
			return
		try:
			name = args.thread.name if args.thread is not None else "?"
			note = f"thread {name} crashed: {type(exc).__name__}: {exc}"
			ChatLog.log(
				self.client.current_id,
				"error",
				f"{note}\n{ChatLog.safeTraceback(exc)}",
			)
			self.ui.post("error", note)
		except Exception:
			pass

	def x_sideQuestEvent(self, cid: str, kind: str, text: str) -> None:
		chat = self.client.chats.get(cid)
		if chat is not None:
			self.ui.appendToChat(chat, kind, text)

	def x_compressWorker(self, chat=None) -> bool:
		return self.compressor.worker(chat=chat)

	def x_requestCompress(self, source: str) -> None:
		self.compressor.request(source)

	def x_stopForCompress(self, source: str) -> None:
		self.compressor.stopFor(source)

	def x_submitContinuation(self, note: str, prompt: str | None = None) -> None:
		self.worker.submitContinuation(note, prompt)

	def x_autoCompressRun(self, source: str) -> bool:
		return self.compressor.run(source)

	def x_autoCompressIdle(self, source: str) -> None:
		self.compressor.idle(source)

	def x_autoCompressDue(self) -> bool:
		return self.compressor.due()

	@staticmethod
	def x_modelKey(arg: str) -> str:
		return CommandDispatch.x_modelKey(arg)

	@staticmethod
	def x_portsHint() -> str:
		return CommandDispatch.x_portsHint()

	def x_commandPrompt(self, cmd: str, arg: str) -> str | None:
		return self.commands.x_commandPrompt(cmd, arg)

	def x_refuseViewOnly(self) -> bool:
		if self.client.chat.view_only:
			self.ui.post(
				"error",
				f"chat {self.client.current_id} is a view-only side-quest "
				"-- /focus another chat (or /new) to type.",
			)
			return True
		return False

	def x_refuseWhileCompressing(self) -> bool:
		if self.compressing.is_set():
			self.ui.post(
				"system",
				"busy: compressing the chat (it cannot be cancelled; wait).",
			)
			return True
		return False

	def x_queuePending(self, text: str) -> None:
		with self.pending_lock:
			self.pending.append(text)
		self.ui.post("system", "queued.")

	def x_offerText(self, text: str) -> None:
		self.keep_held = False
		if text.startswith("/"):
			self.ui.post(
				"error",
				"gui input sends text only; commands go in the terminal input.",
			)
			return
		if not text.strip():
			return
		if self.x_refuseViewOnly():
			return
		self.ui.post("user", text)
		if self.busy.is_set():
			self.x_queuePending(text)
			return
		if self.x_refuseWhileCompressing():
			return
		self.x_startWorker(text)

	def x_takePending(self) -> list:
		return self.worker.takePending()

	def x_worker(
		self, user_text: str, turn_chat_id: str, cancel: threading.Event | None = None
	) -> None:
		self.worker.x_worker(user_text, turn_chat_id, cancel)

	def x_startWorker(self, user_text: str) -> None:
		self.worker.start(user_text)

	def x_keepTick(self) -> None:
		self.keepmode.tick()

	def x_registerSideQuest(self, handle) -> None:
		self.sidequests.append(handle)
		self.x_discardSettled(handle)

	def x_discardSettled(self, handle) -> None:
		if handle.finished.is_set():
			try:
				self.sidequests.remove(handle)
			except ValueError:
				pass

	def x_onCancel(self) -> None:
		self.worker.onCancel()

	def submit(self, user_text: str) -> None:
		self.keep_held = False
		cmd = None
		if user_text.startswith("/"):
			cmd, _, arg = user_text.partition(" ")
			cmd = Settings.COMMAND_ALIASES.get(cmd.lower(), cmd.lower())
			entry = Settings.COMMANDS.get(cmd)
			if entry is not None:
				_handler, pre_busy = entry
				if cmd == "/quit":
					self.ui.post("system", "bye.")
					self.ui.should_exit = True
					if self.gui is not None:
						self.gui.stopWindow()
					return
				if pre_busy:
					self.x_commandPrompt(cmd, arg)
					return
		if cmd is None and self.x_refuseViewOnly():
			return
		if self.busy.is_set():
			if cmd is not None:
				self.ui.post(
					"system", "busy: a request is already running (Esc cancels)."
				)
				return
			self.x_queuePending(user_text)
			return
		if cmd is None and self.x_refuseWhileCompressing():
			return
		if cmd is not None:
			user_text = self.x_commandPrompt(cmd, arg)
			if user_text is None:
				return
		self.x_startWorker(user_text)

	def run(self) -> None:
		ChatLog.newSession(self.client.current_id)
		_ = (self.keepmode, self.compressor, self.commands, self.worker)
		self.ui.on_submit = self.submit
		self.ui.on_cancel = self.x_onCancel
		self.ui.status.model_getter = lambda: self.client.model_port
		self.ui.status.chat_getter = lambda: self.client.current_id
		self.ui.status.activity_getter = lambda: bool(self.sidequests)
		self.ui.status.keep_getter = lambda: self.keep_on
		self.ui.status.cancel_getter = lambda: self.cancel.is_set()
		self.ui.status.context_getter = (
			lambda: self.client.contextTokens(self.client.chat)
		)
		self.ui.status.retry_getter = lambda: self.retries
		self.ui.on_tick = self.x_keepTick
		self.ui.input.completions_getter = self.x_commands
		self.ui.setChat(self.client.chat)
		self.ui.run()

	def x_runHeadless(self, prompts: list[str], timeout: float) -> int:
		return HeadlessRunner.runHeadless(self, prompts, timeout)

	def x_commands(self, buf: str = "") -> list[str]:
		cmd = buf.partition(" ")[0].lower()
		resolved = Settings.COMMAND_ALIASES.get(cmd, cmd)
		if resolved in Settings.CHAT_ARG_COMMANDS:
			return [
				f"{cmd} {cid}"
				for cid, _ in sorted(
					self.client.chats.items(), key=lambda kv: kv[1].created
				)
			]
		if resolved in Settings.MODELS_ARG_COMMANDS:
			return [
				f"{cmd} {entry.get('nickname') or key}"
				for key, entry in sorted(Settings.MODELS.items())
			]
		commands = list(Settings.COMMANDS)
		commands += [f"/{name}" for name in sorted(self.skills)]
		return commands


def main() -> None:
	args = HeadlessRunner.buildParser().parse_args()
	try:
		Settings.loadModels()
	except SettingsError as exc:
		print(f"hejcode: {exc}", file=sys.stderr)
		sys.exit(1)
	app = App()
	if args.check:
		sys.exit(HeadlessRunner.runCheck(app))
	if args.headless:
		sys.exit(app.x_runHeadless(args.prompt, args.timeout))
	app.run()


if __name__ == "__main__":
	main()
