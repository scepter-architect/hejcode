import queue
import re
import threading
import time

import blessed

from .chatlog import ChatLog
from .chats import Chat
from .inputpane import InputPane
from .scrollbar import ScrollbarState
from .settings import Settings
from .statusbar import StatusBar
from .textutil import LineHintContext, TextUtil


class UI:

	@staticmethod
	def x_match(key, kind: str) -> bool:
		if key.name and key.name in Settings._KEY_ALIASES[kind]:
			return True
		return str(key) in Settings._KEY_SEQS[kind]

	def __init__(self):
		self.term = blessed.Terminal()
		self.events: queue.Queue[tuple] = queue.Queue()
		self.on_submit = None
		self.on_cancel = None
		self.on_tick = None
		self.last_key_time = 0.0
		self.should_exit = False
		self._last_recover_note = ""

		self.status = StatusBar(self.term, self.x_style)
		self.input = InputPane(self.term, self.x_style)

		self._style_cache: dict[str, str] = {}

		self.lines: list[tuple[str, str]] = []
		self.view_follow = True
		self.view_anchor = 0
		self._last_total = 0
		self._last_viewport = 1
		self.view_chat = None
		self._streaming_open = False
		self._thinking_open = False

		self._last_geom: tuple[int, int] | None = None
		self._last_cells: dict | None = None
		self._page_rows = Settings.SCROLL_STEP

		self._lock = threading.Lock()

	@property
	def busy(self) -> bool:
		return self.status.busy

	@busy.setter
	def busy(self, v: bool) -> None:
		self.status.busy = v

	@property
	def tool_calls(self) -> int:
		return self.status.tool_calls

	@tool_calls.setter
	def tool_calls(self, v: int) -> None:
		self.status.tool_calls = v

	@property
	def work_seconds(self) -> float:
		return self.status.work_seconds

	@work_seconds.setter
	def work_seconds(self, v: float) -> None:
		self.status.work_seconds = v


	def post(self, kind: str, text: str) -> None:
		self.events.put((kind, UI.x_asText(text)))

	@staticmethod
	def x_asText(text: str) -> str:
		if isinstance(text, str):
			return text
		try:
			return str(text)
		except BaseException:
			return "<unprintable>"

	@staticmethod
	def x_coalesce(lines: list[tuple[str, str]], kind: str, text: str) -> None:
		if lines and lines[-1][0] == kind:
			k, t = lines[-1]
			lines[-1] = (k, t + text)
		else:
			lines.append((kind, text))

	def x_append(self, kind: str, text: str) -> None:
		with self._lock:
			text = Chat.x_sanitize(UI.x_asText(text))
			if kind == "stream":
				if self._streaming_open:
					UI.x_coalesce(self.lines, "assistant", text)
					return
				self.lines.append(("assistant", text))
				self._streaming_open = True
			elif kind == "thinking":
				if self._thinking_open:
					UI.x_coalesce(self.lines, "thinking", text)
					return
				self.lines.append(("thinking", text))
				self._thinking_open = True
			else:
				self._streaming_open = False
				self._thinking_open = False
				for ln in text.splitlines() or [""]:
					self.lines.append((kind, ln))
				if kind == "user":
					self.view_follow = True

	def setChat(self, chat) -> None:
		with self._lock:
			self.status.flushBusySpan()
			if self.view_chat is not None:
				self.view_chat.view_follow = self.view_follow
				self.view_chat.view_anchor = self.view_anchor
				self.view_chat.x_countersSnapshot().copyFrom(self.status.counters)
			if not chat.lines and len(chat.messages) > 1:
				chat.lines = Chat.viewFromHistory(chat.messages)
			self.view_chat = chat
			self.lines = chat.lines
			self.view_follow = chat.view_follow
			self.view_anchor = chat.view_anchor
			chat.counters.copyFrom(self.status.counters)
			self._streaming_open = False
			self._thinking_open = False

	def appendToChat(self, chat, kind: str, text: str) -> None:
		with self._lock:
			text = Chat.x_sanitize(UI.x_asText(text))
			if kind == "stream":
				UI.x_coalesce(chat.lines, "assistant", text)
				return
			for ln in text.splitlines() or [""]:
				chat.lines.append((kind, ln))

	def clearChat(self, keep_counters: bool = False) -> None:
		with self._lock:
			self.lines.clear()
			self.view_follow = True
			self.view_anchor = 0
			if self.view_chat is not None:
				if keep_counters:
					self.status.counters.foldLifetime()
					self.status.counters.tokens_total = 0
				else:
					self.status.counters.reset()
				self.view_chat.x_countersSnapshot().copyFrom(self.status.counters)

	def resetChatBuffer(self, chat, keep_counters: bool = False) -> None:
		with self._lock:
			chat.lines.clear()
			chat.view_follow = True
			chat.view_anchor = 0
			chat.x_countersSnapshot().reset(keep=keep_counters)

	def popToLastUser(self) -> bool:
		with self._lock:
			self._streaming_open = False
			self._thinking_open = False
			while self.lines:
				kind, _text = self.lines.pop()
				if kind == "user":
					return True
			return False

	def dropQueuedNotice(self) -> bool:
		with self._lock:
			for i in range(len(self.lines) - 1, -1, -1):
				if self.lines[i] == ("system", "queued."):
					del self.lines[i]
					return True
			return False

	def scroll(self, direction: int) -> None:
		with self._lock:
			self.x_scrollAnchor(direction * Settings.SCROLL_STEP)

	def scrollPage(self, direction: int) -> None:
		with self._lock:
			page = max(1, self._page_rows - 1)
			self.x_scrollAnchor(direction * page)

	def x_scrollAnchor(self, delta: int) -> None:
		bottom = max(0, self._last_total - self._last_viewport)
		if delta > 0:
			self.view_follow = False
			self.view_anchor = max(0, self.view_anchor - delta)
		elif self.view_follow:
			return
		else:
			top = min(bottom, self.view_anchor - delta)
			self.view_anchor = top
			if top >= bottom:
				self.view_follow = True

	def scrollHome(self) -> None:
		with self._lock:
			self.view_follow = False
			self.view_anchor = 0

	def scrollEnd(self) -> None:
		with self._lock:
			self.view_follow = True


	def x_style(self, role: str) -> str:
		t = self.term
		cached = self._style_cache.get(role)
		if cached is not None:
			return cached
		key, attr = Settings.STYLES[role]
		r, g, b = Settings.PALETTE[key]
		colors = t.number_of_colors
		if colors >= 1 << 24:
			seq = t.color_rgb(r, g, b)
		elif colors >= 256:
			seq = t.color(TextUtil.x_rgb256(r, g, b))
		else:
			idx = min(
				range(16),
				key=lambda i: (r - Settings._XTERM16[i][0]) ** 2
				+ (g - Settings._XTERM16[i][1]) ** 2
				+ (b - Settings._XTERM16[i][2]) ** 2,
			)
			seq = t.color(idx)
		if attr == "bold":
			seq += t.bold
		elif attr == "dim":
			seq += t.dim
		self._style_cache[role] = seq
		return seq

	def x_chatStyle(self, kind: str):
		return self.x_style(kind if kind in Settings.STYLES else "assistant")

	def x_prefix(self, kind: str) -> str:
		return Settings.LINE_PREFIXES.get(kind, "")

	def x_wrapLines(self, width: int, viewport: int):
		wrapped: list[tuple[str, str, str]] = []
		with self._lock:
			in_fence = False
			for kind, text in self.lines:
				text = UI.x_asText(text)
				prefix = self.x_prefix(kind)
				pre_width = TextUtil.dispWidth(prefix)
				avail = max(1, width - pre_width)
				is_md = kind == "assistant"
				for i, raw in enumerate(text.split("\n")):
					hint, in_fence = TextUtil.lineHint(
						LineHintContext(raw, in_fence, is_md, i == 0)
					)
					pre = prefix if i == 0 else " " * pre_width
					if not raw:
						wrapped.append((kind, pre, hint))
						continue
					while raw:
						chunk, raw = TextUtil.cutWidth(raw, avail)
						wrapped.append((kind, pre + chunk, hint))
						pre = " " * pre_width
			total = len(wrapped)
			if self.view_follow:
				top = max(0, total - viewport)
			else:
				top = min(self.view_anchor, max(0, total - viewport))
			self.view_anchor = top
			self._last_total = total
			self._last_viewport = viewport
		return wrapped, total, top

	def x_forceRedraw(self) -> None:
		with self._lock:
			self._last_cells = None

	def x_render(self) -> None:
		t = self.term
		h, w = self.term.height, self.term.width
		if (h, w) != self._last_geom:
			self._last_geom = (h, w)
			self._last_cells = None
		chat_h = max(3, h - Settings.INPUT_PANE_HEIGHT)
		rows, bars = self.x_renderChatRows(chat_h, w)
		self._page_rows = chat_h - 1
		status = self.status.text()
		divider, prompt, cursor_x = self.input.parts(w)

		out = []
		if self._last_cells is None:
			out.append(t.clear)
			self._last_cells = {}
		cells: dict[tuple[int, int], tuple[str, str]] = {}
		for i, (content, bar) in enumerate(zip(rows, bars)):
			cells[(i, 0)] = ("chat", content)
			cells[(i, w - 1)] = ("bar", bar)
		cells[(chat_h - 1, 0)] = ("status", status)
		cells[(chat_h, 0)] = ("divider", divider)
		cells[(chat_h + 1, 0)] = ("input", prompt)
		for (row, col), (kind, content) in cells.items():
			if self._last_cells.get((row, col)) == content:
				continue
			self._last_cells[(row, col)] = content
			out.append(t.move_xy(col, row))
			out.append(content)
			if kind != "bar":
				out.append(t.clear_eol)
		out.append(t.move_xy(cursor_x, chat_h + 1))
		print("".join(out), end="", flush=True)

	def x_renderChatRows(self, chat_h: int, w: int) -> tuple[list[str], list[str]]:
		t = self.term
		width = w - 2
		viewport = chat_h - 1
		wrapped, total, top = self.x_wrapLines(width, viewport)
		visible = wrapped[top : top + viewport]

		rows, bars = [], []
		bar_offset = max(0, total - viewport - top)
		for i in range(viewport):
			if i < len(visible):
				kind, line, hint = visible[i]
				if hint == "header":
					styled = self.x_style("header") + line + t.normal
				elif hint == "fence":
					styled = self.x_style("fence") + line + t.normal
				elif kind == "assistant":
					base = self.x_chatStyle(kind)
					styled = base + self.x_mdInline(line, base) + t.normal
				else:
					styled = self.x_chatStyle(kind) + line[:width] + t.normal
				rows.append(styled)
			else:
				rows.append("")
			bars.append(
				self.x_scrollbarChar(
					ScrollbarState(total, viewport, bar_offset, viewport), i
				)
			)
		return rows, bars

	def x_mdInline(self, text: str, base: str) -> str:
		t = self.term
		code = self.x_style("code")
		text = re.sub(r"\*\*(.+?)\*\*", lambda m: t.bold + m.group(1) + base, text)
		text = re.sub(r"`([^`]+)`", lambda m: code + m.group(1) + base, text)
		return text

	def x_scrollbarChar(self, state: ScrollbarState, row: int) -> str:
		t = self.term
		if state.total <= state.viewport:
			return self.x_style("thumb") + "│" + t.normal
		thumb = max(1, (state.viewport * state.viewport) // state.total)
		progress = 1 - state.offset / max(1, state.total - state.viewport)
		pos = int((state.track_h - thumb) * progress)
		if pos <= row < pos + thumb:
			return self.x_style("thumb") + "█" + t.normal
		return self.x_style("groove") + "▒" + t.normal

	def x_recoverFrame(self, exc: Exception) -> None:
		with self._lock:
			self._last_cells = None
		note = f"ui frame failed: {type(exc).__name__}: {exc}"
		cid = self.view_chat.id if self.view_chat is not None else "app"
		ChatLog.log(cid, "error", f"{note}\n{ChatLog.safeTraceback(exc)}")
		if note != self._last_recover_note:
			self._last_recover_note = note
			try:
				self.events.put(("error", note))
			except Exception:
				pass


	def run(self) -> None:
		t = self.term
		with t.fullscreen(), t.cbreak(), t.mouse_enabled(timeout=0.1):
			print(f"\x1b]2;{Settings.APP_TITLE}\x07", end="", flush=True)
			while not self.should_exit:
				while True:
					try:
						kind, text = self.events.get_nowait()
					except queue.Empty:
						break
					try:
						self.x_append(kind, text)
					except Exception as exc:
						self.x_recoverFrame(exc)

				try:
					with self._lock:
						if self.view_chat is not None:
							self.status.tokens_total = self.view_chat.tokens_total
							self.status.compress_count = self.view_chat.compress_count

					self.status.tick(time.monotonic())
					if self.on_tick:
						self.on_tick()

					self.x_render()
				except Exception as exc:
					self.x_recoverFrame(exc)

				try:
					key = t.inkey(timeout=0.05)
					if key:
						self.last_key_time = time.monotonic()
					self.x_dispatchKey(key)
				except Exception as exc:
					self.x_recoverFrame(exc)

	def x_dispatchKey(self, key) -> None:
		actions = {
			"pgup": lambda: self.scrollPage(1),
			"pgdown": lambda: self.scrollPage(-1),
			"home": self.scrollHome,
			"end": self.scrollEnd,
			"wheel_up": lambda: self.scroll(Settings.SCROLL_WHEEL_STEP),
			"wheel_down": lambda: self.scroll(-Settings.SCROLL_WHEEL_STEP),
			"up": self.input.historyPrev,
			"down": self.input.historyNext,
			"left": self.input.left,
			"right": self.input.right,
			"ctrl_left": self.input.wordLeft,
			"ctrl_right": self.input.wordRight,
			"enter": self.x_keyEnter,
			"backspace": self.input.backspace,
			"delete": self.input.deleteChar,
			"tab": self.x_keyTab,
		}
		for kind, action in actions.items():
			if UI.x_match(key, kind):
				action()
				return
		if str(key) == "\x1b":
			if self.on_cancel:
				self.on_cancel()
		elif key and not key.is_sequence:
			self.input.insert(str(key))

	def x_keyEnter(self) -> None:
		text = self.input.take()
		if text.strip():
			self.x_append("user", text)
			self.input.recordCommand(text)
			if self.on_submit:
				self.on_submit(text)

	def x_keyTab(self) -> None:
		self.input.tabComplete()
		self.input.breakHistory()
