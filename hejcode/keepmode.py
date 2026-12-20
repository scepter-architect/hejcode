import time

from .settings import Settings


class KeepMode:
	def __init__(self, app) -> None:
		self.app = app
		self.keep_on = False
		self.keep_held = False
		self._keep_key_seen = 0.0
		self.keep_idle_since: float | None = None

	def set(self, arg: str) -> None:
		app = self.app
		arg = arg.strip().lower()
		if arg == "on":
			self.keep_on = True
			self.keep_held = False
			self.keep_idle_since = None
			app.ui.post(
				"system",
				(
					"keep on: a checkpoint message goes out after "
					f"{Settings.KEEP_IDLE_SECONDS}s of idle time."
				),
			)
		elif arg == "off":
			self.keep_on = False
			self.keep_idle_since = None
			app.ui.post("system", "keep off.")
		else:
			app.ui.post(
				"system",
				(f"keep is {'on' if self.keep_on else 'off'} (/keep on|off)."),
			)

	def tick(self) -> None:
		app = self.app
		if not self.keep_on or self.keep_held:
			return
		now = time.monotonic()
		if app.ui.last_key_time > self._keep_key_seen:
			self._keep_key_seen = app.ui.last_key_time
			self.keep_idle_since = None
		if (
			app.busy.is_set()
			or app.compressing.is_set()
			or app.sidequests
		):
			self.keep_idle_since = None
			return
		if self.keep_idle_since is None:
			self.keep_idle_since = now
			return
		if now - self.keep_idle_since < Settings.KEEP_IDLE_SECONDS:
			return
		self.keep_idle_since = None
		app.x_submitContinuation("keep mode: checkpoint submitted.")
