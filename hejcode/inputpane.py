

from .chats import Chat


class InputPane:

	@staticmethod
	def x_word_left(buf: str, pos: int) -> int:
		p = max(0, min(pos, len(buf)))
		while p > 0 and buf[p - 1].isspace():
			p -= 1
		while p > 0 and not buf[p - 1].isspace():
			p -= 1
		return p

	@staticmethod
	def x_word_right(buf: str, pos: int) -> int:
		p = max(0, min(pos, len(buf)))
		n = len(buf)
		while p < n and not buf[p].isspace():
			p += 1
		while p < n and buf[p].isspace():
			p += 1
		return p

	@staticmethod
	def x_common_prefix(strs: list[str]) -> str:
		pre = strs[0]
		for s in strs[1:]:
			while not s.startswith(pre):
				pre = pre[:-1]
				if not pre:
					break
		return pre

	def __init__(self, term, style):
		self.term = term
		self.style = style
		self.buffer = ""
		self.cursor = 0
		self.completions_getter = None
		self.history: list[str] = []
		self._hist_idx: int | None = None
		self._draft = ""


	def take(self) -> str:
		text = self.buffer
		self.buffer = ""
		self.cursor = 0
		self._hist_idx = None
		self._draft = ""
		return text

	def insert(self, s: str) -> None:
		self._hist_idx = None
		p = self.cursor
		self.buffer = self.buffer[:p] + s + self.buffer[p:]
		self.cursor = p + len(s)

	def backspace(self) -> None:
		self._hist_idx = None
		if self.cursor > 0:
			p = self.cursor - 1
			self.buffer = self.buffer[:p] + self.buffer[p + 1 :]
			self.cursor = p

	def deleteChar(self) -> None:
		self._hist_idx = None
		p = self.cursor
		if p < len(self.buffer):
			self.buffer = self.buffer[:p] + self.buffer[p + 1 :]

	def left(self) -> None:
		self.cursor = max(0, self.cursor - 1)

	def right(self) -> None:
		self.cursor = min(len(self.buffer), self.cursor + 1)

	def wordLeft(self) -> None:
		self.cursor = InputPane.x_word_left(self.buffer, self.cursor)

	def wordRight(self) -> None:
		self.cursor = InputPane.x_word_right(self.buffer, self.cursor)

	def breakHistory(self) -> None:
		self._hist_idx = None


	def tabComplete(self) -> None:
		buf = self.buffer
		if not buf.startswith("/"):
			return
		cands = self.completions_getter(buf) if self.completions_getter else None
		if not cands:
			return
		matches = [c for c in cands if c.startswith(buf)]
		if not matches:
			return
		if len(matches) == 1:
			self.buffer = matches[0] + " "
			self.cursor = len(self.buffer)
			return
		shared = InputPane.x_common_prefix(matches)
		if len(shared) > len(buf):
			self.buffer = shared
			self.cursor = len(self.buffer)


	def recordCommand(self, text: str) -> None:
		if not text.startswith("/"):
			return
		if self.history and self.history[-1] == text:
			return
		self.history.append(text)

	def historyPrev(self) -> None:
		if self._hist_idx is None:
			self._draft = self.buffer
			self._hist_idx = len(self.history)
		if not self.history:
			self._hist_idx = None
			return
		self._hist_idx = max(0, self._hist_idx - 1)
		self.buffer = self.history[self._hist_idx]
		self.cursor = len(self.buffer)

	def historyNext(self) -> None:
		if self._hist_idx is None:
			return
		self._hist_idx += 1
		if self._hist_idx >= len(self.history):
			self._hist_idx = None
			self.buffer = self._draft
		else:
			self.buffer = self.history[self._hist_idx]
		self.cursor = len(self.buffer)


	def parts(self, w: int) -> tuple[str, str, int]:
		t = self.term
		prompt = "> "
		avail = max(1, w - len(prompt) - 1)
		buf, pos = self.buffer, self.cursor
		if len(buf) <= avail:
			skip = 0
		else:
			skip = min(max(0, pos - avail + 1), max(0, len(buf) - avail))
		shown = Chat.x_sanitize(buf)[skip : skip + avail]
		divider = self.style("divider") + "─" * w + t.normal
		line = self.style("prompt") + prompt + t.normal + shown + t.normal
		return divider, line, len(prompt) + (pos - skip)
