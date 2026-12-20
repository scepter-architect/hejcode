import time

from .counters import CounterField, Counters
from .settings import Settings


class StatusBar:

	def __init__(self, term, style):
		self.term = term
		self.style = style
		self.busy = False
		self.counters = Counters()
		self._busy_prev = False
		self._work_start: float | None = None
		self.model_getter = None
		self.chat_getter = None
		self.activity_getter = None
		self.keep_getter = None
		self.cancel_getter = None
		self.context_getter = None
		self.retry_getter = None
		self.safety_getter = None

		self._anim_pos = Settings._ANIM_WIDTH // 2
		self._anim_dir = 1
		self._anim_last = 0.0

	def isWorking(self) -> bool:
		if self.busy:
			return True
		return bool(self.activity_getter()) if self.activity_getter else False

	def tick(self, now: float) -> None:
		working = self.isWorking()
		if working and not self._busy_prev:
			self._work_start = now
		elif not working and self._busy_prev:
			self.work_seconds += now - self._work_start
			self._work_start = None
		self._busy_prev = working
		if working and now - self._anim_last >= Settings._ANIM_INTERVAL:
			self._anim_last = now
			p = self._anim_pos + self._anim_dir
			if p < 0 or p >= Settings._ANIM_WIDTH:
				self._anim_dir = -self._anim_dir
				p = self._anim_pos + self._anim_dir
			self._anim_pos = p

	def flushBusySpan(self) -> None:
		if self._work_start is not None:
			now = time.monotonic()
			self.work_seconds += now - self._work_start
			self._work_start = now

	tokens_total = CounterField("tokens_total")
	tool_calls = CounterField("tool_calls")
	work_seconds = CounterField("work_seconds")
	compress_count = CounterField("compress_count")
	tool_calls_lifetime = CounterField("tool_calls_lifetime")
	work_seconds_lifetime = CounterField("work_seconds_lifetime")
	tokens_lifetime = CounterField("tokens_lifetime")

	def resetCounters(self) -> None:
		self.counters.tool_calls = 0
		self.counters.work_seconds = 0.0
		self.counters.tool_calls_lifetime = 0
		self.counters.work_seconds_lifetime = 0.0
		self.counters.tokens_lifetime = 0
		if self._work_start is not None:
			self._work_start = time.monotonic()

	def foldLifetime(self) -> None:
		self.counters.foldLifetime()

	def text(self) -> str:
		t = self.term
		port = self.model_getter() if self.model_getter else None
		cid = self.chat_getter() if self.chat_getter else None
		parts = []
		if port:
			ports = f"{Settings.ICON_MAIN}:{port}"
			if cid:
				ports += f" · {Settings.ICON_BOT} {cid}"
			parts.append(f" {ports}")
		parts.append(" /help")
		status = "".join(parts)
		if self.isWorking():
			if self.cancel_getter is not None and self.cancel_getter():
				status = " " + self.style("status") + "cancelling... |" + status
			else:
				status = (
					" "
					+ self.knightRider()
					+ self.style("status")
					+ " Esc = cancel |"
					+ status
				)
		retries = self.retry_getter() if self.retry_getter else 0
		if retries > 0:
			status += f" | retrying ({retries})"
		if self.tool_calls or self.tool_calls_lifetime:
			status += f" | tools {self.tool_calls}"
			if self.tool_calls_lifetime:
				status += f" ({self.tool_calls_lifetime})"
		work = self.workTimeText()
		if work or self.work_seconds_lifetime:
			status += f" | {Settings.ICON_TIMER} {work or '0:00'}"
			if self.work_seconds_lifetime:
				status += f" ({self.formatDuration(self.work_seconds_lifetime)})"
		if self.tokens_total or self.tokens_lifetime:
			tok = self.tokenEstimateText() or "0"
			status += f" | ~{tok} tok"
			if self.tokens_lifetime:
				status += f" ({self.tokenEstimateText(self.tokens_lifetime)})"
		if self.context_getter is not None:
			ctx = self.context_getter()
			if ctx:
				status += f" | ctx {self.tokenEstimateText(ctx)}"
		if self.compress_count:
			status += f" | C={self.compress_count}"
		if self.keep_getter is not None and self.keep_getter():
			status += f" | {Settings.ICON_KEEP} keep"
		safety = self.safety_getter() if self.safety_getter is not None else Settings.SAFETY_MODE
		status += f" | {Settings.ICON_SAFETY_ON} safety:on" if safety else f" | {Settings.ICON_SAFETY_OFF} safety:off"
		return self.style("status") + status + t.normal

	def knightRider(self) -> str:
		head = self.style("racer_head")
		trail = self.style("racer_trail")
		trail_soft = self.style("racer_trail_soft")
		rail = self.style("racer_rail")
		t = self.term
		cells = []
		for i in range(Settings._ANIM_WIDTH):
			d = (self._anim_pos - i) * self._anim_dir
			if d == 0:
				cells.append(t.normal + head + "●")
			elif d == 1:
				cells.append(t.normal + trail + "●")
			elif d == 2:
				cells.append(t.normal + trail + "•")
			elif d == 3:
				cells.append(t.normal + trail_soft + "·")
			else:
				cells.append(t.normal + rail + "·")
		return "".join(cells) + t.normal

	def workTimeText(self) -> str:
		secs = self.work_seconds
		if self._work_start is not None:
			secs += time.monotonic() - self._work_start
		if secs < 1.0:
			return ""
		return self.formatDuration(secs)

	def formatDuration(self, secs: float) -> str:
		secs = int(secs)
		h, rem = divmod(secs, 3600)
		m, s = divmod(rem, 60)
		if h:
			return f"{h}:{m:02d}:{s:02d}"
		return f"{m}:{s:02d}"

	def tokenEstimateText(self, tok: float | None = None) -> str:
		tok = max(0, int(self.tokens_total if tok is None else tok))
		if not tok:
			return ""
		if tok >= 100_000:
			return f"{tok // 1000}k"
		if tok >= 1_000:
			return f"{tok / 1000:.1f}k"
		return str(tok)
