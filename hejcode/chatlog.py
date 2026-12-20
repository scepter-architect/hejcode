
import datetime
import io
import logging
import os
import re
import secrets
import sys
import threading
import traceback
from typing import ClassVar

from .settings import Settings


class ChatLog:

	_lock = threading.Lock()
	_handles: ClassVar[dict[str, object]] = {}

	@staticmethod
	def safeTraceback(exc: BaseException) -> str:
		try:
			return traceback.format_exc()
		except BaseException as fmt_exc:
			return (
				f"{type(exc).__name__}: {exc}\n"
				f"(traceback formatting failed: {type(fmt_exc).__name__}: {fmt_exc})\n"
			)

	@staticmethod
	def note(chat_id: str, where: str, exc: BaseException) -> None:
		try:
			ChatLog.log(
				chat_id,
				"error",
				f"{where}: {type(exc).__name__}: {exc}",
			)
		except BaseException:
			pass

	@staticmethod
	def x_closeLocked(chat_id: str) -> None:
		fh = ChatLog._handles.pop(chat_id, None)
		if fh is not None:
			try:
				fh.close()
			except OSError:
				pass

	@staticmethod
	def x_openNewFileLocked(chat_id: str) -> None:
		ChatLog.x_closeLocked(chat_id)
		try:
			os.makedirs(Settings.LOGS_DIR, exist_ok=True)
			name = (
				f"{Settings.LOG_PREFIX}{chat_id}_"
				f"{datetime.datetime.now():%Y%m%d_%H%M%S}_"
				f"{secrets.token_hex(3)}{Settings.LOG_SUFFIX}"
			)
			ChatLog._handles[chat_id] = open(
				f"{Settings.LOGS_DIR}/{name}", "a", encoding="utf-8"
			)
		except OSError:
			ChatLog._handles.pop(chat_id, None)

	@staticmethod
	def newSession(chat_id: str) -> None:
		with ChatLog._lock:
			if not Settings.LOGGING_ENABLED:
				ChatLog.x_closeLocked(chat_id)
				return
			ChatLog.x_openNewFileLocked(chat_id)

	@staticmethod
	def log(chat_id: str, kind: str, text: str) -> None:
		if not Settings.LOGGING_ENABLED:
			return
		with ChatLog._lock:
			fh = ChatLog._handles.get(chat_id)
			if fh is None:
				ChatLog.x_openNewFileLocked(chat_id)
				fh = ChatLog._handles.get(chat_id)
				if fh is None:
					return
			try:
				fh.write(f"=== {kind} ===\n{text}")
				if text and not text.endswith("\n"):
					fh.write("\n")
				fh.flush()
			except OSError:
				pass

	_stderr_captured = False

	@staticmethod
	def captureStderr() -> None:
		if ChatLog._stderr_captured or not Settings.CAPTURE_STDERR:
			return
		ChatLog._stderr_captured = True
		try:
			logging.getLogger("LiteLLM").setLevel(logging.WARNING)
		except Exception:
			pass
		sink = StderrSink()
		original = sys.stderr
		sys.stderr = sink
		for logger in logging.Logger.manager.loggerDict.values():
			for handler in getattr(logger, "handlers", []):
				if getattr(handler, "stream", None) is original:
					try:
						handler.stream = sink
					except Exception:
						pass


class StderrSink:

	_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

	def __init__(self) -> None:
		self._lock = threading.Lock()
		self._buffer = ""

	def write(self, text: str) -> int:
		try:
			lines: list[str] = []
			with self._lock:
				self._buffer += text
				if "\n" in self._buffer:
					complete, self._buffer = self._buffer.rsplit("\n", 1)
					lines = [
						self._ANSI_RE.sub("", ln)
						for ln in complete.split("\n")
						if ln.strip()
					]
			if lines:
				ChatLog.log("stderr", "warning", "\n".join(lines))
		except Exception:
			with self._lock:
				self._buffer = ""
		return len(text)

	def flush(self) -> None:
		try:
			with self._lock:
				partial, self._buffer = self._buffer, ""
		except Exception:
			return
		if partial.strip():
			ChatLog.log("stderr", "warning", self._ANSI_RE.sub("", partial))

	def isatty(self) -> bool:
		return False

	def fileno(self) -> int:
		raise io.UnsupportedOperation("stderr is redirected to the chat log")

	@property
	def encoding(self) -> str:
		return "utf-8"
