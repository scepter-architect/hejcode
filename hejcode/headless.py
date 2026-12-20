import argparse
import importlib.util
import queue
import time

from .chatlog import ChatLog
from .settings import Settings


class HeadlessRunner:
	def __init__(self, app) -> None:
		self.app = app

	@staticmethod
	def buildParser() -> argparse.ArgumentParser:
		parser = argparse.ArgumentParser(description="hejcode LLM chat client")
		parser.add_argument(
			"--headless",
			action="store_true",
			help="run without the terminal UI; prompts via -p, events to stdout",
		)
		parser.add_argument(
			"-p",
			"--prompt",
			action="append",
			default=[],
			help="a prompt to submit (repeatable; --headless only)",
		)
		parser.add_argument(
			"--timeout",
			type=float,
			default=900.0,
			help="headless run timeout in seconds (default 900)",
		)
		parser.add_argument(
			"--check",
			action="store_true",
			help="report which model servers are reachable and exit",
		)
		return parser

	@staticmethod
	def runCheck(app) -> int:
		print(f"hejcode: {Settings.MODELS_FILE}")
		for port, entry in sorted(Settings.MODELS.items()):
			nick = entry.get("nickname")
			label = f":{port} ({nick})" if nick else f":{port}"
			model_id, matched = app.client.x_resolveModel(port)
			state = "ok" if matched else "down"
			print(f"  {state:<4} {label:<16} {entry['url']}")
			print(
				f"       model: {model_id}"
				if matched
				else f"       note: no model matched "
				f"{entry['model_name_shard']!r} (server down or "
				f"nothing loaded); would fall back to {model_id}"
			)
		print(
			f"  startup model: :{app.client.model_port}"
			f" | receiver: :{Settings.SIDEQUEST_ASYNC_PORT}"
		)
		if importlib.util.find_spec("_tkinter") is None:
			print("  note: tkinter is unavailable; /input is disabled")
		return 0

	def run(self, prompts: list[str], timeout: float) -> int:
		app = self.app
		ChatLog.newSession(app.client.current_id)
		app.ui.on_submit = app.submit
		app.ui.on_cancel = app.x_onCancel
		app.ui.setChat(app.client.chat)
		deadline = time.monotonic() + timeout
		stream_buffer: list[str] = []

		def flush_stream() -> None:
			if stream_buffer:
				print("[assistant] " + "".join(stream_buffer), flush=True)
				stream_buffer.clear()

		def drain() -> None:
			while True:
				try:
					kind, text = app.ui.events.get_nowait()
				except queue.Empty:
					return
				if kind == "stream":
					stream_buffer.append(text)
					continue
				flush_stream()
				print(f"[{kind}] {text}", flush=True)

		for prompt in prompts:
			print(f"=== prompt: {prompt}", flush=True)
			app.submit(prompt)
			while (
				app.busy.is_set()
				or app.client.turnActive
				or not app.ui.events.empty()
			):
				drain()
				if time.monotonic() > deadline:
					flush_stream()
					print("[headless] timeout -- cancelling", flush=True)
					app.x_onCancel()
					for _ in range(100):
						drain()
						time.sleep(0.1)
						if not app.busy.is_set():
							return 3
					return 3
				time.sleep(0.05)
			drain()
			flush_stream()
		print("[headless] done.", flush=True)
		return 0

	@staticmethod
	def runHeadless(app, prompts: list[str], timeout: float) -> int:
		return HeadlessRunner(app).run(prompts, timeout)
