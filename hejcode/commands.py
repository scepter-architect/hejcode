import datetime
import os
import threading

from .chatlog import ChatLog
from .chats import Chat
from .client import ChatClient
from .guiinput import GuiInput
from .settings import Settings, SettingsError
from .sidequest import SideQuestRequest
from .skills import Skills


class CommandDispatch:
	def __init__(self, app) -> None:
		self.app = app

	def x_commandPrompt(self, cmd: str, arg: str) -> str | None:
		app = self.app
		entry = Settings.COMMANDS.get(cmd)
		handler = entry[0] if entry is not None else None
		if handler is not None:
			return getattr(app.commands, handler)(arg)
		skill_name = cmd[1:]
		if skill_name in app.skills:
			prompt = app.skills[skill_name]["body"]
			arg = arg.strip()
			if arg:
				prompt += f"\n\nUser request: {arg}"
			app.ui.post("system", f"skill /{skill_name} loaded, sending...")
			return prompt
		app.ui.post(
			"error",
			f"unknown command {cmd!r}; try /help or /skills",
		)
		return None

	def x_portArg(self, arg: str) -> str:
		return arg.strip().lstrip(":").lower()

	def x_resolveCommandPort(self, arg: str, noun: str = "port") -> str | None:
		try:
			return CommandDispatch.x_modelKey(arg)
		except KeyError:
			self.app.ui.post(
				"error",
				f"unknown {noun} {arg!r}; available: {CommandDispatch.x_portsHint()}",
			)
			return None

	@staticmethod
	def x_modelKey(arg: str) -> str:
		if arg in Settings.MODELS:
			return arg
		lowered = arg.lower()
		for key, entry in Settings.MODELS.items():
			nick = entry.get("nickname")
			if isinstance(nick, str) and nick.lower() == lowered:
				return key
		raise KeyError(arg)

	@staticmethod
	def x_portsHint() -> str:
		parts = []
		for key in sorted(Settings.MODELS):
			nick = Settings.MODELS[key].get("nickname")
			parts.append(f":{key} ({nick})" if nick else f":{key}")
		return ", ".join(parts)

	def x_listChats(self) -> None:
		app = self.app
		for cid, chat in sorted(
			app.client.chats.items(), key=lambda kv: kv[1].created
		):
			mark = "*" if cid == app.client.current_id else " "
			tag = "  [view-only]" if chat.view_only else ""
			app.ui.post("system", f"{mark} {cid}  {len(chat.messages)} msgs{tag}")

	def x_cmdClear(self, arg: str) -> None:
		app = self.app
		app.client.clear()
		ChatLog.newSession(app.client.current_id)
		app.ui.clearChat()
		app.ui.post("system", "chat cleared.")

	def x_cmdRedraw(self, arg: str) -> None:
		app = self.app
		app.ui.x_forceRedraw()
		app.ui.post("system", "redrawn.")

	def x_cmdNew(self, arg: str) -> None:
		app = self.app
		chat = app.client.newChat()
		app.ui.setChat(chat)
		app.ui.post("system", f"new chat {chat.id}")

	def x_cmdHelp(self, arg: str) -> None:
		self.app.ui.post("system", Settings.HELP_TEXT)

	def x_cmdCompress(self, arg: str) -> None:
		app = self.app
		if app.compressing.is_set():
			app.ui.post("system", "already compressing (it cannot be cancelled).")
			return
		if len(app.client.messages) <= 1:
			app.ui.post("system", "nothing to compress.")
			return
		app.ui.post("system", "compressing chat...")
		threading.Thread(target=app.x_compressWorker, daemon=True).start()

	def x_cmdModel(self, arg: str) -> None:
		app = self.app
		arg = self.x_portArg(arg)
		if not arg:
			for port, model in sorted(Settings.MODELS.items()):
				mark = "*" if port == app.client.model_port else " "
				shown = app.client.displayModel(port)
				nick = model.get("nickname")
				label = f":{port} ({nick})" if nick else f":{port}"
				app.ui.post("system", (f"{mark} {label} - {shown} @ {model['url']}"))
			return
		key = self.x_resolveCommandPort(arg, "model")
		if key is None:
			return
		model = app.client.setModel(key)
		shown = app.client.displayModel(key)
		app.ui.post("system", (f"model switched to :{key} ({shown} @ {model['url']})"))

	def x_cmdReload(self, arg: str) -> None:
		app = self.app
		try:
			Settings.loadModels()
		except SettingsError as exc:
			app.ui.post("error", f"reload failed: {exc}")
			return
		app.client.x_clearResolvedCache()
		app.skills = Skills.loadSkills()
		notes = []
		if app.client.model_port not in Settings.MODELS:
			app.client.model_port = Settings.DEFAULT_MODEL_PORT
			notes.append(f"active model reset to :{app.client.model_port}")
		ports = ", ".join(f":{p}" for p in sorted(Settings.MODELS))
		skills_note = (
			f"skills reloaded: {len(app.skills)}"
			if app.skills
			else f"skills reloaded: none in {Settings.SKILLS_DIR}"
		)
		app.ui.post(
			"system",
			(
				f"models.json reloaded: {ports}"
				+ (" (" + "; ".join(notes) + ")" if notes else "")
				+ f" ({skills_note})"
			),
		)

	def x_cmdHistory(self, arg: str) -> None:
		self.x_listChats()

	def x_cmdClose(self, arg: str) -> None:
		app = self.app
		cid = arg.strip().lower() or app.client.current_id
		if cid == app.client.current_id and app.busy.is_set():
			app.ui.post(
				"system",
				"this chat is working -- cancel first (Esc), then close.",
			)
			return
		try:
			app.client.closeChat(cid)
		except KeyError:
			app.ui.post("error", f"unknown chat id {cid!r}; try /history")
		except ValueError as exc:
			app.ui.post("system", str(exc))
		else:
			app.ui.setChat(app.client.chat)
			app.ui.post("system", f"chat {cid} closed.")

	def x_cmdFocus(self, arg: str) -> None:
		app = self.app
		arg = arg.strip().lower()
		if not arg:
			self.x_listChats()
			return
		try:
			chat = app.client.switchChat(arg)
		except KeyError:
			app.ui.post("error", f"unknown chat id {arg!r}; try /history")
			return
		app.ui.setChat(chat)
		app.ui.post("system", f"chat {arg} ({len(chat.messages)} messages)")

	def x_cmdStatus(self, arg: str) -> None:
		app = self.app
		port = app.client.model_port
		model = app.client.currentModel()
		shown = app.client.displayModel(port)
		app.ui.post("system", f"model :{port} ({shown} @ {model['url']})")
		app.ui.post("system", f"chat {app.client.current_id}")
		chat = app.client.chat
		calls_all = app.ui.status.tool_calls_lifetime
		tokens_all = app.ui.status.tokens_lifetime
		app.ui.post(
			"system",
			(
				f"messages {len(app.client.messages)} | "
				f"~{app.client.estimateTokens()} tok | "
				f"tool calls {app.ui.tool_calls}"
				+ (f" ({calls_all})" if calls_all else "")
				+ " | "
				f"{chat.tokens_total} tok total"
				+ (f" ({tokens_all})" if tokens_all else "")
				+ " | "
				f"compresses {chat.compress_count}"
				+ (f" | queued {len(app.pending)}" if app.pending else "")
			),
		)

	def x_cmdUndo(self, arg: str) -> None:
		app = self.app
		if not app.client.undoLastExchange():
			app.ui.post("system", "nothing to undo.")
			return
		app.ui.popToLastUser()
		app.ui.post("system", "last exchange undone (tool side effects remain).")

	@staticmethod
	def x_saveChat(chat_id: str, messages: list) -> str:
		os.makedirs(Settings.SAVED_DIR, exist_ok=True)
		name = f"chat_{chat_id}_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt"
		path = os.path.join(Settings.SAVED_DIR, name)
		with open(path, "w", encoding="utf-8") as f:
			f.write(Chat.renderHistory(messages))
		return path

	def x_cmdSave(self, arg: str) -> None:
		app = self.app
		if len(app.client.messages) <= 1:
			app.ui.post("system", "nothing to save.")
			return
		try:
			path = CommandDispatch.x_saveChat(app.client.chat.id, app.client.messages)
			app.ui.post("system", f"chat saved to {path}")
		except OSError as exc:
			app.ui.post("error", f"save failed: {exc}")

	def x_cmdSkills(self, arg: str) -> None:
		app = self.app
		if app.skills:
			for name, skill in sorted(app.skills.items()):
				desc = skill["description"] or "(no description)"
				app.ui.post("system", f"/{name} - {desc}")
		else:
			app.ui.post("system", f"no skills found in {Settings.SKILLS_DIR}.")

	def x_cmdInput(self, arg: str) -> None:
		app = self.app
		want = arg.strip().lower()
		if want not in ("", "on", "off"):
			app.ui.post("error", "usage: /input on|off (bare shows state).")
			return
		if want == "":
			up = app.gui is not None and app.gui.visible()
			if up:
				app.ui.post("system", "gui input window open.")
			else:
				app.ui.post("system", "gui input window closed.")
			return
		if want == "off":
			if app.gui is None or not app.gui.visible():
				app.ui.post("system", "gui input window is not open.")
				return
			app.gui.hide()
			app.ui.post("system", "gui input window hidden (draft kept).")
			return
		if app.gui is None:
			app.gui = GuiInput(
				app.x_offerText, lambda note: app.ui.post("error", note)
			)
		if app.gui.visible():
			app.ui.post("system", "gui input window already open.")
			return
		app.gui.show()
		app.ui.post(
			"system",
			(
				"gui input window opening -- Send (or Ctrl+Enter) delivers "
				"the text to the chat; /input off hides it (draft kept)."
			),
		)

	def x_cmdSafety(self, arg: str) -> None:
		app = self.app
		want = arg.strip().lower()
		if want == "":
			app.ui.post("system", f"safety is {'on' if Settings.SAFETY_MODE else 'off'}.")
		elif want == "on":
			Settings.SAFETY_MODE = True
			app.ui.post("system", "safety mode on.")
		elif want == "off":
			Settings.SAFETY_MODE = False
			app.ui.post("system", "safety mode off.")
		else:
			app.ui.post("error", "usage: /safety [on|off]")

	def x_receiver(self, arg: str) -> None:
		app = self.app
		arg = self.x_portArg(arg)
		if not arg:
			model = Settings.MODELS.get(app.receiver_port)
			if model:
				shown = app.client.displayModel(app.receiver_port)
				app.ui.post(
					"system",
					(f"receiver :{app.receiver_port} ({shown} @ {model['url']})"),
				)
			else:
				app.ui.post(
					"error",
					f"receiver port {app.receiver_port!r} is not in Settings.MODELS",
				)
			return
		key = self.x_resolveCommandPort(arg, "port")
		if key is None:
			return
		app.receiver_port = key
		model = Settings.MODELS[key]
		shown = app.client.displayModel(key)
		app.ui.post(
			"system",
			(
				f"receiver set to :{key} ({shown} @ {model['url']}); "
				"/async and /why will send there."
			),
		)

	def x_keep(self, arg: str) -> None:
		self.app.keepmode.set(arg)

	def x_sidequestPort(self) -> str:
		app = self.app
		port = app.receiver_port
		if port in Settings.MODELS:
			return port
		fallback = app.client.model_port
		app.ui.post(
			"system",
			f"receiver port {port!r} unavailable; using :{fallback}.",
		)
		return fallback

	def x_settleSideQuest(self, handle, label: str) -> None:
		app = self.app
		try:
			app.sidequests.remove(handle)
		except ValueError:
			pass
		if app.client.current_id == handle.chat_id:
			return
		if handle.cancelled:
			app.ui.post("system", f"{label} cancelled.")
		elif handle.error is not None:
			app.ui.post(
				"error",
				f"{label} failed: {ChatClient.describeError(handle.error)}",
			)
			if ChatClient.isContextError(handle.error):
				app.x_stopForCompress(label)
		else:
			app.ui.post("sidequest", handle.output or "(empty response)")
	def x_startAsync(self, arg: str) -> None:
		app = self.app
		prompt = arg.strip()
		if not prompt:
			app.ui.post(
				"system", "usage: /async <prompt> -- the text becomes the prompt"
			)
			return
		port = self.x_sidequestPort()

		def done(handle) -> None:
			self.x_settleSideQuest(handle, "async side-quest")

		handle = app.client.sideQuestAsync(
			SideQuestRequest(text="", prompt=prompt, port=port, on_done=done)
		)
		app.x_registerSideQuest(handle)
		if app.client.current_id != handle.chat_id:
			app.ui.post(
				"system", f"async side-quest {handle.chat_id} dispatched to :{port}..."
			)

	def x_why(self, arg: str) -> None:
		app = self.app
		chat = app.client.chat
		if len(chat.messages) <= 1:
			app.ui.post("system", "nothing to ask about yet.")
			return
		port = self.x_sidequestPort()
		question = arg.strip()
		prompt = Settings.WHY_PROMPT
		text = Chat.renderHistory(chat.messages)
		if question:
			text += f"\n\nQuestion: {question}"

		def done(handle) -> None:
			self.x_settleSideQuest(handle, "/why")

		handle = app.client.sideQuestAsync(
			SideQuestRequest(
				text=text,
				prompt=prompt,
				port=port,
				max_tokens=Settings.WHY_MAX_TOKENS,
				on_done=done,
			)
		)
		app.x_registerSideQuest(handle)
		app.ui.post(
			"system",
			f"/why dispatched to :{port} -- side-quest chat {handle.chat_id}.",
		)