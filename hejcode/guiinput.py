
import threading
from dataclasses import dataclass

from .chatlog import ChatLog
from .settings import Settings


@dataclass
class GuiRunContext:
	shown: threading.Event
	stop: threading.Event
	send_cb: object
	notify_cb: object


class GuiInput:

	def __init__(self, send_cb, notify_cb):
		self.send_cb = send_cb
		self.notify_cb = notify_cb
		self.shown = threading.Event()
		self.stop = threading.Event()
		self.thread = None

	def start(self) -> None:
		if self.thread is not None and self.thread.is_alive():
			return
		self.stop.clear()
		self.thread = threading.Thread(
			target=GuiInput.run,
			args=(
				GuiRunContext(
					shown=self.shown,
					stop=self.stop,
					send_cb=self.send_cb,
					notify_cb=self.notify_cb,
				),
			),
			daemon=True,
			name="gui-input",
		)
		self.thread.start()

	def show(self) -> None:
		self.shown.set()
		self.start()

	def hide(self) -> None:
		self.shown.clear()

	def visible(self) -> bool:
		return self.shown.is_set()

	def stopWindow(self) -> None:
		self.stop.set()

	@staticmethod
	def run(ctx: GuiRunContext) -> None:
		shown, notify_cb = ctx.shown, ctx.notify_cb
		try:
			import tkinter as tk
		except Exception as exc:
			shown.clear()
			notify_cb(f"gui input unavailable: {exc}")
			return
		try:
			root = tk.Tk()
		except Exception as exc:
			shown.clear()
			notify_cb(f"gui input window failed to open: {exc}")
			return
		try:
			GuiInput.x_build(root, ctx)
		except Exception as exc:
			shown.clear()
			notify_cb(f"gui input window failed to open: {exc}")

	@staticmethod
	def x_build(root, ctx: GuiRunContext) -> None:
		shown, stop, send_cb = ctx.shown, ctx.stop, ctx.send_cb
		import tkinter as tk
		from tkinter import font as tkfont

		root.title(Settings.GUI_TITLE)
		root.geometry(Settings.GUI_GEOMETRY)
		root.minsize(320, 120)

		text = tk.Text(
			root,
			wrap="word",
			undo=True,
			height=1,
			font=(
				tkfont.nametofont("TkFixedFont").actual()["family"],
				Settings.GUI_FONT_SIZE,
			),
		)
		text.pack(fill="both", expand=True, padx=6, pady=(6, 0))

		def send(_event=None):
			body = text.get("1.0", "end").strip()
			if not body:
				return "break"
			try:
				send_cb(body)
			except Exception as exc:
				text.insert("end", f"\n[hejcode: send failed: {exc}]\n")
				ChatLog.note(
					"internal", "gui input send callback failed", exc
				)
				return "break"
			text.delete("1.0", "end")
			return "break"

		strip = tk.Frame(root)
		strip.pack(fill="x", padx=6, pady=(2, 6))

		counter = tk.Label(strip, anchor="w", text="", foreground="gray50")
		counter.pack(side="left", fill="x", expand=True)

		button = tk.Button(strip, text="Send", command=send, underline=0)
		button.pack(side="right")

		def refreshCount(_event=None):
			chars = len(text.get("1.0", "end-1c"))
			tokens = round(chars / Settings.CHARS_PER_TOKEN)
			counter.config(text=f"{chars} chars · ~{tokens} tokens")

		def onModified(_event=None):
			text.edit_modified(False)
			refreshCount()

		text.bind("<<Modified>>", onModified)
		refreshCount()

		text.bind("<Return>", lambda _e: None)
		text.bind("<Control-Return>", send)

		def selectAll(_event=None):
			text.tag_remove("sel", "1.0", "end")
			text.tag_add("sel", "1.0", "end-1c")
			text.mark_set("insert", "1.0")
			return "break"

		text.bind("<Control-a>", selectAll)
		text.bind("<Command-a>", selectAll)

		def onClose():
			shown.clear()

		root.protocol("WM_DELETE_WINDOW", onClose)
		root.bind("<Escape>", lambda _e: onClose())
		root.withdraw()

		def tick():
			if stop.is_set():
				root.quit()
				return
			if shown.is_set():
				if root.state() != "normal":
					root.deiconify()
					text.focus_set()
			elif root.state() != "withdrawn":
				root.withdraw()
			root.after(int(Settings.GUI_TICK_SECONDS * 1000), tick)

		root.after(0, tick)
		root.mainloop()
