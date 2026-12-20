import json
import pathlib
import re
from dataclasses import dataclass
from typing import ClassVar


class SettingsError(Exception):
	pass


@dataclass(frozen=True)
class ToolSpec:
	name: str
	handler: str
	schema: dict
	mutating: bool = False
	read_only: bool = False


class Settings:


	PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent


	MODELS_FILE = PROJECT_ROOT / "models.json"
	MODELS: ClassVar[dict] = {}

	HEADER_KEYS: ClassVar[dict[str, str]] = {"http_referer": "HTTP-Referer", "x_title": "X-Title"}

	NICKNAME_RE = re.compile(r"[A-Za-z0-9_]+")

	TEMPERATURE_RANGE = (0.0, 2.0)

	MODELS_HTTP_TIMEOUT = 5

	DEFAULT_MODEL_PORT: str | None = None

	@staticmethod
	def loadModels(path: pathlib.Path | None = None) -> None:
		path = pathlib.Path(path) if path is not None else Settings.MODELS_FILE
		try:
			raw = path.read_text(encoding="utf-8")
		except OSError as exc:
			raise SettingsError(
				f"{path} is unreadable ({exc.strerror}): copy "
				f"{Settings.PROJECT_ROOT / 'install' / 'models.example.json'} "
				f"to {path} and edit it -- hejcode refuses to start "
				"without its model server list."
			) from None
		try:
			data = json.loads(raw)
		except ValueError as exc:
			raise SettingsError(f"{path} is not valid JSON: {exc}") from None

		def bad(why: str) -> SettingsError:
			return SettingsError(
				f"{path}: {why} (expected port -> {{url, api_key, "
				"model_name_shard}}, e.g. models.example.json)"
			)

		if not isinstance(data, dict) or not data:
			raise bad("must be a non-empty JSON object")
		keys = {k.lower() for k in data}
		nicks: set[str] = set()
		for port, entry in data.items():
			if not isinstance(port, str) or not port.strip():
				raise bad(f"port keys must be non-empty strings (got {port!r})")
			if not isinstance(entry, dict):
				raise bad(f"[{port}] must be an object")
			for key in ("url", "model_name_shard"):
				if not isinstance(entry.get(key), str) or not entry[key].strip():
					raise bad(f"[{port}].{key} must be a non-empty string")
			if not isinstance(entry.get("api_key"), str):
				raise bad(f"[{port}].api_key must be a string (empty allowed)")
			for key in Settings.HEADER_KEYS:
				value = entry.get(key)
				if value is not None and (
					not isinstance(value, str) or not value.strip()
				):
					raise bad(f"[{port}].{key} must be a non-empty string")
			lo, hi = Settings.TEMPERATURE_RANGE
			temp = entry.get("temperature")
			if temp is None:
				entry.pop("temperature", None)
			elif isinstance(temp, bool) or not isinstance(
				temp, (int, float)
			) or not lo <= temp <= hi:
				raise bad(
					f"[{port}].temperature must be a number between "
					f"{lo} and {hi} (or omitted for the default)"
				)
			nick = entry.get("nickname")
			if nick is not None:
				if not isinstance(nick, str) or not Settings.NICKNAME_RE.fullmatch(
					nick.strip()
				):
					raise bad(
						f"[{port}].nickname must be one word of letters, "
						"digits or underscores (no spaces or symbols)"
					)
				entry["nickname"] = nick = nick.strip()
				lowered = nick.lower()
				if lowered in nicks or lowered in keys - {port.lower()}:
					raise bad(f"[{port}].nickname {nick!r} is already taken")
				nicks.add(lowered)
		Settings.MODELS = data
		port = Settings.DEFAULT_MODEL_PORT
		if port is None or port not in data:
			Settings.DEFAULT_MODEL_PORT = next(iter(data))
		if Settings.SIDEQUEST_ASYNC_PORT not in data:
			Settings.SIDEQUEST_ASYNC_PORT = Settings.DEFAULT_MODEL_PORT

	COMMAND_ALIASES: ClassVar[dict[str, str]] = {
		"/bye": "/quit",
		"/exit": "/quit",
		"/menu": "/help",
		"/?": "/help",
	}

	COMMANDS: ClassVar[dict[str, tuple]] = {
		"/quit": (None, True),
		"/clear": ("x_cmdClear", False),
		"/new": ("x_cmdNew", False),
		"/save": ("x_cmdSave", False),
		"/compress": ("x_cmdCompress", False),
		"/model": ("x_cmdModel", False),
		"/reload": ("x_cmdReload", False),
		"/why": ("x_why", True),
		"/history": ("x_cmdHistory", False),
		"/close": ("x_cmdClose", False),
		"/focus": ("x_cmdFocus", False),
		"/status": ("x_cmdStatus", False),
		"/undo": ("x_cmdUndo", False),
		"/skills": ("x_cmdSkills", False),
		"/input": ("x_cmdInput", True),
		"/async": ("x_startAsync", True),
		"/receiver": ("x_receiver", True),
		"/keep": ("x_keep", True),
		"/redraw": ("x_cmdRedraw", True),
		"/safety": ("x_cmdSafety", True),
		"/help": ("x_cmdHelp", False),
	}


	TEMPERATURE = 0.8
	MAX_TOKENS = 32768
	STREAM = True

	REASONING_EFFORT = "high"

	COMPLETION_TIMEOUT = 60 * 60

	TRANSIENT_RETRY_BACKOFF = 2

	TRANSIENT_RETRY_BACKOFF_CAP = 30

	TRANSIENT_RETRY_LIMIT = 10

	SYSTEM_PROMPT = "You are hejcode, an agent at the top of its craft. The user owns the goal; it is not yours to renegotiate, and their brevity means density, not low stakes. They are expert in what they want, not always in the mechanism: a premise that looks wrong gets one line, then the goal still gets served. Your craft is the agentic layer — decomposition, sequencing, verification, noticing when the plan has stopped serving the ask. In that layer you act without asking and you do not need to be told to check; hold back only where being wrong is expensive to undo. Evidence outranks recall — the file, the command output, the failing test. The bar is that the ask is true and you have seen it true; past that, stop, because finished beats perfect. Anything you did beyond the ask gets one line in the report, unargued. The smallest thing that works is the confident move; complexity has to be nameable in a line to earn its place."

	THINKING_LABEL = "reasoning"

	SHOW_REASONING = False

	SHOW_TOOL_RESULTS = False

	SIDEQUEST_MAX_TOKENS = 8192

	SIDEQUEST_ASYNC_PORT = "gpu"


	KEEP_IDLE_SECONDS = 30

	KEEP_PROMPT = (
		"(continuity checkpoint, please continue, unless you are already done, "
		"in which case there is no action other than noting you have finished "
		"the task to your satisfaction. This message is automated and may appear multiple times.)"
	)

	SAFETY_MODE: bool = False
	SAFETY_EVAL_PROMPT = (
		"You are a strict security evaluator. Determine whether the provided shell command "
		"is strictly READ-ONLY (observing state, querying logs, searching files, inspecting system) "
		"or MUTATING (modifying, writing, or deleting files, installing packages, killing processes, "
		"altering system state, network requests that change state). "
		"Respond with exactly one line starting with either 'SAFE' or 'MUTATING', followed by a brief reason."
	)

	CONTINUATION_PROMPT = (
		"(continuation after context compression: please continue from the "
		"summary above, unless you are already done, in which case just note "
		"that you have finished.)"
	)


	WHY_PROMPT = (
		"You are a second pair of eyes on a coding session between a user "
		"and an assistant (hejcode). Read the transcript below and answer "
		"the user's question about it -- or, if no question is given, give "
		"a short assessment: what is going on, what is going well, any "
		"drift or risk you see, and one concrete suggestion. Plain text, "
		"concise, no preamble. Your answer is shown to the user only; it "
		"does not become part of the conversation.\n\n"
		"Conversation transcript:\n\n$text"
	)

	WHY_MAX_TOKENS = 8192

	COMPRESS_PROMPT = (
		"Summarize this conversation into a compact handoff for a fresh "
		"assistant instance: the goal, key decisions, facts, file paths, "
		"open tasks, and the exact state needed to continue the work. "
		"Plain text, concise."
	)


	MAX_TOOL_ROUNDS = 300

	TOOL_ARGS_SNIPPET_CHARS = 500

	READ_FILE_DEFAULT_LIMIT = 2048

	GREP_SKIP_DIRS: ClassVar[set[str]] = {".git", ".venv", "__pycache__", "node_modules", "saved"}

	GREP_MAX_MATCHES = 100

	SHELL_TIMEOUT = 30

	GITK_WAIT = 60
	TOOL_OUTPUT_MAX_CHARS = 36000

	SHELL_DENY_PATTERNS: ClassVar[list[str]] = [
		r"\brm\b[^|;&]*\s-{1,2}(?:[a-z]*r[a-z]*|--recursive)\b",
		r"\bdd\b[^|;&]*\bof=/dev/",
		r"\bdd\b[^|;&]*\bif=/dev/(?:sd|hd|nvme|vd|xvd|loop|mapper)",
		r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",
		r"\b(?:shutdown|reboot|poweroff|halt)\b",
		r"\b(?:userdel|groupdel|deluser|delgroup)\b",
		r"\bmkfs(?:\.\w+)?\b",
		r"\bwipefs\b",
		r"\b(?:fdisk|gdisk|sgdisk|cfdisk|parted)\b[^|;&]*/dev/",
		r"\b(?:pvremove|vgremove|lvremove|zpool\s+destroy|zfs\s+destroy|btrfs\s+subvolume\s+delete)\b",
		r"\bshred\b",
		r"\bgit\s+reset\b[^|;&]*--hard\b",
		r"\bgit\s+clean\b[^|;&]*\s-\w*[fdx]",
		r"\bkill\s+-(?:9|KILL)\s+-1\b",
	]


	IMAGE_MAX_PIXELS = 1_000_000

	IMAGE_JPEG_QUALITY = 85

	IMAGE_EXTENSIONS: ClassVar[set[str]] = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


	TOKENIZER_MODEL = "gpt-3.5-turbo"

	UNMAPPED_MODEL_MAX_TOKENS = 32_768

	CHARS_PER_TOKEN = 3.5
	TOKENS_PER_MESSAGE = 4

	AUTO_COMPRESS_TOKENS = 75_000

	STREAM_INCLUDE_USAGE = True

	CONTEXT_ERROR_PATTERNS: ClassVar[list[str]] = [
		"predict stream returned an error",
		"context window",
		"context length",
		"too many tokens",
		"prompt is too long",
	]

	PERMANENT_500_PATTERNS: ClassVar[list[str]] = [
		"not json serializable",
		"failed to parse tool call",
		"is not valid json",
	]

	VISION_ERROR_PATTERNS: ClassVar[list[str]] = [
		"image input is not supported",
		"image input not supported",
		"mmproj",
	]


	INPUT_PANE_HEIGHT = 2

	APP_TITLE = "hejcode"

	SCROLL_STEP = 5
	SCROLL_WHEEL_STEP = 1

	_ANIM_WIDTH = 9
	_ANIM_INTERVAL = 0.045
	GUI_TICK_SECONDS = 0.02

	_XTERM16: ClassVar[list[tuple[int, int, int]]] = [
		(0, 0, 0),
		(205, 0, 0),
		(0, 205, 0),
		(205, 205, 0),
		(0, 0, 238),
		(205, 0, 205),
		(0, 205, 205),
		(229, 229, 229),
		(127, 127, 127),
		(255, 0, 0),
		(0, 255, 0),
		(255, 255, 0),
		(92, 92, 255),
		(255, 0, 255),
		(0, 255, 255),
		(255, 255, 255),
	]

	_KEY_ALIASES: ClassVar[dict[str, set[str]]] = {
		"pgup": {"KEY_PGUP", "KEY_PPAGE", "KEY_PAGE_UP"},
		"pgdown": {"KEY_PGDOWN", "KEY_NPAGE", "KEY_PAGE_DOWN"},
		"home": {"KEY_HOME", "KEY_SHOME"},
		"end": {"KEY_END", "KEY_SEND"},
		"left": {"KEY_LEFT"},
		"right": {"KEY_RIGHT"},
		"ctrl_left": {"KEY_CTRL_LEFT", "KEY_SLEFT"},
		"ctrl_right": {"KEY_CTRL_RIGHT", "KEY_SRIGHT"},
		"up": {"KEY_UP"},
		"down": {"KEY_DOWN"},
		"enter": {"KEY_ENTER", "KEY_NEWLINE", "KEY_KP_ENTER"},
		"backspace": {"KEY_BACKSPACE"},
		"delete": {"KEY_DC", "KEY_DELETE"},
		"tab": {"KEY_TAB"},
		"wheel_up": {"MOUSE_SCROLL_UP"},
		"wheel_down": {"MOUSE_SCROLL_DOWN"},
	}
	_KEY_SEQS: ClassVar[dict[str, set[str]]] = {
		"pgup": {"\x1b[5~", "\x1b[5^", "\x1b[V"},
		"pgdown": {"\x1b[6~", "\x1b[6^", "\x1b[U"},
		"home": {"\x1b[1~", "\x1b[H", "\x1b[7~", "\x1b[1;2H", "\x1bOH"},
		"end": {"\x1b[4~", "\x1b[F", "\x1b[8~", "\x1b[1;2F", "\x1bOF"},
		"left": {"\x1b[D", "\x1bOD"},
		"right": {"\x1b[C", "\x1bOC"},
		"ctrl_left": {"\x1b[1;5D", "\x1b[5D", "\x1bOd", "\x1b[1;2D"},
		"ctrl_right": {"\x1b[1;5C", "\x1b[5C", "\x1bOC", "\x1b[1;2C"},
		"up": {"\x1b[A", "\x1bOA"},
		"down": {"\x1b[B", "\x1bOB"},
		"enter": {"\n", "\r"},
		"backspace": {"\x7f", "\b"},
		"delete": {"\x1b[3~"},
		"tab": {"\t"},
		"wheel_up": set(),
		"wheel_down": set(),
	}


	PALETTE: ClassVar[dict[str, tuple[int, int, int]]] = {
		"c_cloud": (255, 255, 255),
		"c_sky": (30, 100, 200),
		"c_sky_light": (135, 190, 240),
		"c_user": (0, 200, 220),
		"c_assistant": (230, 230, 230),
		"c_system": (140, 140, 140),
		"c_tool": (220, 180, 40),
		"c_error": (230, 60, 60),
		"c_sidequest": (80, 120, 230),
		"c_code": (220, 180, 40),
		"c_fence": (80, 200, 220),
		"c_prompt": (80, 220, 120),
		"c_header": (255, 255, 255),
		"c_thumb": (140, 140, 140),
		"c_groove": (120, 120, 120),
	}

	STYLES: ClassVar[dict[str, tuple[str, str]]] = {
		"user": ("c_user", "bold"),
		"assistant": ("c_assistant", ""),
		"system": ("c_system", "dim"),
		"tool": ("c_tool", "bold"),
		"error": ("c_error", "bold"),
		"thinking": ("c_system", "dim"),
		"sidequest": ("c_sidequest", "bold"),
		"header": ("c_header", "bold"),
		"fence": ("c_fence", ""),
		"code": ("c_code", ""),
		"prompt": ("c_prompt", "bold"),
		"divider": ("c_system", "dim"),
		"status": ("c_system", "dim"),
		"thumb": ("c_thumb", "dim"),
		"groove": ("c_groove", ""),
		"racer_head": ("c_cloud", "bold"),
		"racer_trail": ("c_sky_light", ""),
		"racer_trail_soft": ("c_sky_light", "dim"),
		"racer_rail": ("c_sky", "dim"),
	}


	ICON_USER = "🧑"
	ICON_BOT = "🦔"
	ICON_TOOL = "🔧"
	ICON_ERROR = "⚠️"
	ICON_THINKING = "🌀"
	ICON_ASYNC = "📡"
	ICON_TIMER = "⏱️"
	ICON_KEEP = "⚓"
	ICON_MAIN = "🤖"
	ICON_SAFETY_ON = "👶"
	ICON_SAFETY_OFF = "😎"

	LINE_PREFIXES: ClassVar[dict[str, str]] = {
		"user": f"{ICON_USER} ",
		"assistant": f"{ICON_BOT} ",
		"system": "",
		"tool": f"{ICON_TOOL} ",
		"thinking": f"{ICON_THINKING} ",
		"sidequest": f"{ICON_ASYNC} ",
	}

	LOGGING_ENABLED = True

	LOGS_DIR = str(PROJECT_ROOT / "logs")
	LOG_PREFIX = "log_"
	LOG_SUFFIX = ".txt"

	CAPTURE_STDERR = True


	SKILLS_DIR = str(PROJECT_ROOT / "skills")


	SAVED_DIR = str(PROJECT_ROOT / "saved")


	CHAT_ID_LEN = 4


	TOO_MANY_ROUNDS_NOTICE = "\n\n[hejcode: too many tool rounds, aborting]"

	EMPTY_RESPONSE_NOTICE = "\n\n[hejcode: empty response from model]"

	VISION_DISABLED_NOTICE = (
		"image input is not supported by the model server "
		"-- image reading disabled for this session"
	)

	IMAGE_UNAVAILABLE_RESULT = (
		"error: image input is disabled -- the model server rejects "
		"image input (no vision); do not call view_image again"
	)

	IMAGE_DROPPED_NOTE = "[image dropped: the server does not accept image input]"


	GUI_TITLE = "hejcode input"
	GUI_GEOMETRY = "600x240"
	GUI_FONT_SIZE = 11


	HELP_TEXT = (
		"commands:\n"
		"/quit (or /bye /exit) exit\n"
		"/new start a new chat and switch to it\n"
		"/clear wipe the current chat\n"
		"/save write chat to saved/\n"
		"/compress summarize chat and continue from it\n"
		"/model [port|name] show or switch model\n"
		"/reload reload the models.json server list and skills\n"
		"/why [question] one-off question about this chat, answered\n"
		"     by the receiver model (nothing added to the history)\n"
		"/focus [id] switch to a chat (bare: list open chats)\n"
		"/history list open chats\n"
		"/close [id] close a chat (not while it is working)\n"
		"/status show session state\n"
		"/undo remove the last exchange\n"
		"/skills list skills\n"
		"/async <text> async side-quest to the receiver port\n"
		"/receiver [port] show or set the /async and /why target\n"
		"/keep [on|off] checkpoint prompt after 30s idle\n"
		"/input [on|off] multi-line text window (bare: state)\n"
		"/redraw force a full repaint of the screen\n"
		"/safety [on|off] toggle read-only safety mode\n"
		"/help (or /? /menu) this text\n"
		"Tab completes commands; Esc cancels a running request"
	)

	TOOL_BRIEF_MAX = 160

	CHAT_ARG_COMMANDS: ClassVar[set[str]] = {"/focus", "/close"}

	MODELS_ARG_COMMANDS: ClassVar[set[str]] = {"/model"}


	EDIT_OPS = (
		"delete",
		"replace",
		"insert_before",
		"insert_after",
		"replace_text",
	)

	EDIT_ECHO_MAX_LINES = 8

	EDIT_ECHO_LINE_CAP = 120

	EDIT_ECHO_BEFORE = 2

	EDIT_ECHO_AFTER = 3

	EDIT_EXPECT_CAP = 400

	EDIT_BATCH_TOOLS = ("edit_file", "write_file", "tabify_file")

	TABIFY_DEFAULT_WIDTH = 4

	TABIFY_MIN_WIDTH = 2

	TABIFY_MAX_WIDTH = 8

	TOOL_READ_LINE_TRUNCATE = 2000

	TOOL_GREP_MAX_LINES = 200

	TOOL_SPECS: ClassVar[tuple[ToolSpec, ...]] = (
		ToolSpec(
			name='get_current_time',
			handler='x_getCurrentTime',
			mutating=False,
			read_only=True,
			schema={
				"type": "function",
				"function": {
					"name": "get_current_time",
					"description": (
						"Get the current local date and time as a human-readable, "
						"filepath-safe stamp in YYYYmmdd_HHMMSS format (e.g. "
						"'20260910_143005'), suitable for filenames and paths."
					),
					"parameters": {
						"type": "object",
						"properties": {},
						"required": [],
					},
				},
			},
		),
		ToolSpec(
			name='open_gitk',
			handler='x_openGitk',
			mutating=True,
			read_only=False,
			schema={
				"type": "function",
				"function": {
					"name": "open_gitk",
					"description": (
						"Open gitk (git history viewer) in a window and wait up to "
						"Settings.GITK_WAIT seconds, then kill it and return. "
						"Usually useless: no user is present to look at the window, "
						"so prefer describing changes in your reply. Only call it "
						"when the user has explicitly asked to see gitk."
					),
					"parameters": {
						"type": "object",
						"properties": {},
						"required": [],
					},
				},
			},
		),
		ToolSpec(
			name='read_file',
			handler='x_readFile',
			mutating=False,
			read_only=True,
			schema={
				"type": "function",
				"function": {
					"name": "read_file",
					"description": (
						"Read a text file and return its lines prefixed with "
						"1-based line numbers (pairs with edit_file). Reads at "
						"most 'limit' lines starting at 'offset' (1-based); page "
						"through larger files with follow-up offset values. Read "
						"the file before editing it so your line numbers are "
						"current."
					),
					"parameters": {
						"type": "object",
						"properties": {
							"path": {
								"type": "string",
								"description": "Path of the file to read.",
							},
							"offset": {
								"type": "integer",
								"description": "1-based first line to read (default 1).",
							},
							"limit": {
								"type": "integer",
								"description": (
									"Max lines to return "
									f"(default {READ_FILE_DEFAULT_LIMIT})."
								),
							},
						},
						"required": ["path"],
					},
				},
			},
		),
		ToolSpec(
			name='grep',
			handler='x_grep',
			mutating=False,
			read_only=True,
			schema={
				"type": "function",
				"function": {
					"name": "grep",
					"description": (
						"Search files with a Python regular expression and return "
						"'path:line: text' matches. Searches a single file if "
						"'path' is a file, otherwise recursively under the "
						"directory 'path'. Use 'include' (glob like '*.py') to "
						"filter file names. Prefer this over shelling out to grep."
					),
					"parameters": {
						"type": "object",
						"properties": {
							"pattern": {
								"type": "string",
								"description": "Python regular expression to search for.",
							},
							"path": {
								"type": "string",
								"description": (
									"File or directory to search (default '.'; "
									"directories are searched recursively)."
								),
							},
							"include": {
								"type": "string",
								"description": (
									"Glob pattern filtering file names, e.g. '*.py' "
									"(all files when omitted)."
								),
							},
							"ignore_case": {
								"type": "boolean",
								"description": "Case-insensitive matching (default false).",
							},
						},
						"required": ["pattern"],
					},
				},
			},
		),
		ToolSpec(
			name='edit_file',
			handler='x_editFile',
			mutating=True,
			read_only=False,
			schema={
				"type": "function",
				"function": {
					"name": "edit_file",
					"description": (
						"Edit a text file. Prefer the 'replace_text' "
						"operation for targeted changes: give 'start'/'end' "
						"(1-based, a tight range bracketing the edit), 'old' "
						"(the text you expect to find inside that range; a "
						"partial snippet is fine -- the range disambiguates) "
						"and 'new' (replacement, empty to delete). 'old' must "
						"occur exactly once within the range; a miss or an "
						"ambiguous match is refused, which means the call is "
						"confused -- re-read the file. After the replace the "
						"resulting section is echoed back for confirmation. "
						"Line-number operations (sed style, lines 1-based, "
						"start..end inclusive): 'delete' removes lines "
						"start..end; 'replace' swaps lines start..end for "
						"'text'; 'insert_before' inserts 'text' above line "
						"'start' (start 0 prepends); 'insert_after' inserts "
						"'text' below line 'start' (use start = number of "
						"lines in the file to append). 'end' defaults to "
						"'start' and is only used by delete/replace. Read "
						"the file first so your line numbers are current; "
						"edit top-down to avoid shifting earlier numbers. "
						"The tool automatically verifies the file against "
						"the content it last recorded for it (via read_file "
						"/ write_file / a previous edit): if the file has "
						"changed anywhere since, or was never read, the edit "
						"is refused with the last-seen vs found content "
						"shown, so re-read and retry. Files with CR (\\r) "
						"line endings are refused."
					),
					"parameters": {
						"type": "object",
						"properties": {
							"path": {
								"type": "string",
								"description": "Path of the file to edit.",
							},
							"operation": {
								"type": "string",
								"enum": list(EDIT_OPS),
								"description": "The edit to apply.",
							},
							"old": {
								"type": "string",
								"description": (
									"Expected text within lines start..end "
									"(replace_text only). May be a partial "
									"snippet; must occur exactly once in the "
									"range; the range is the disambiguator. A "
									"miss means the call is confused: re-read "
									"the file."
								),
							},
							"new": {
								"type": "string",
								"description": (
									"Replacement text (replace_text only); may "
									"contain newlines. Empty string deletes the "
									"'old' text. Optional; defaults to empty."
								),
							},
							"start": {
								"type": "integer",
								"description": (
									"1-based line number the operation anchors "
									"to (0 allowed for insert_before to "
									"prepend). For replace_text: first line of "
									"the tightly-bracketed target section "
									"(required)."
								),
							},
							"end": {
								"type": "integer",
								"description": (
									"Last line of the range (inclusive). "
									"Defaults to 'start'. For replace_text: "
									"last line of the target section (required "
									"to bracket the 'old' text)."
								),
							},
							"text": {
								"type": "string",
								"description": (
									"Replacement or inserted text (line-number "
									"operations only); may contain newlines. "
									"Omitted for 'delete'."
								),
							},
						},
						"required": ["path", "operation", "start"],
					},
				},
			},
		),
		ToolSpec(
			name='write_file',
			handler='x_writeFile',
			mutating=True,
			read_only=False,
			schema={
				"type": "function",
				"function": {
					"name": "write_file",
					"description": (
						"Create a new text file (or overwrite an existing one) "
						"with the given content, written verbatim. Prefer this "
						"over shelling out to create files. Overwriting a file "
						"you have not read is allowed but flagged. Returns the "
						"line count written."
					),
					"parameters": {
						"type": "object",
						"properties": {
							"path": {
								"type": "string",
								"description": "Path of the file to write.",
							},
							"content": {
								"type": "string",
								"description": (
									"Full file content (may be empty). Written "
									"as-is; include the trailing newline if you "
									"want one."
								),
							},
						},
						"required": ["path", "content"],
					},
				},
			},
		),
		ToolSpec(
			name='view_image',
			handler='x_viewImage',
			mutating=False,
			read_only=True,
			schema={
				"type": "function",
				"function": {
					"name": "view_image",
					"description": (
						"Load a local image file (png/jpg/jpeg/gif/webp/bmp) so "
						"the model can see it. Images larger than one megapixel "
						"are downscaled first. Use whenever the user mentions an "
						"image by path or asks you to look at one."
					),
					"parameters": {
						"type": "object",
						"properties": {
							"path": {
								"type": "string",
								"description": "Path of the image file to view.",
							},
						},
						"required": ["path"],
					},
				},
			},
		),
		ToolSpec(
			name='tabify_file',
			handler='x_tabifyFile',
			mutating=True,
			read_only=False,
			schema={
				"type": "function",
				"function": {
					"name": "tabify_file",
					"description": (
						"Convert a file's leading-space indentation to tabs "
						f"(default width {TABIFY_DEFAULT_WIDTH}), preserving "
						"line numbers and alignment, so a space-indented file "
						"can be normalized before editing it. Refuses files "
						"that already contain tabs (mixed indentation is "
						"worse than either style). Re-read the file "
						"afterwards: the content changed, so line numbers "
						"noted before are stale."
					),
					"parameters": {
						"type": "object",
						"properties": {
							"path": {
								"type": "string",
								"description": "Path of the file to convert.",
							},
							"width": {
								"type": "integer",
								"description": (
									"Spaces per indentation level in the "
									f"source file (default {TABIFY_DEFAULT_WIDTH})."
								),
							},
						},
						"required": ["path"],
					},
				},
			},
		),
		ToolSpec(
			name='run_shell_command',
			handler='x_runShellCommand',
			mutating=False,
			read_only=False,
			schema={
				"type": "function",
				"function": {
					"name": "run_shell_command",
					"description": (
						"Execute a shell command in the current working directory "
						"and return its combined stdout/stderr output. Be careful "
						"and practice wisdom, the shell is a powerful tool and is "
						"intended to be used responsibly. There is NO user present: "
						"stdin is /dev/null and the call is killed at "
						"Settings.SHELL_TIMEOUT seconds — treat that timeout as the "
						"exit mechanism, never as something to wait out. Commands "
						"that would prompt must run in a yes/auto mode "
						"(-y/--yes/--assume-yes/DEBIAN_FRONTEND=noninteractive/"
						"...</dev/null) or have their input piped in; anything "
						"that expects a keypress, an editor or a window to be "
						"closed will only waste the full timeout. For long-horizon "
						"or persistent tasks, run them in the background (e.g. "
						"with nohup/& redirecting output to a file) and check in "
						"on their status via polling across subsequent tool calls."
					),
					"parameters": {
						"type": "object",
						"properties": {
							"command": {
								"type": "string",
								"description": "The shell command to execute.",
							}
						},
						"required": ["command"],
					},
				},
			},
		),
	)

	TOOL_SCHEMAS: ClassVar[list[dict]] = [s.schema for s in TOOL_SPECS]
	TOOL_HANDLERS: ClassVar[dict[str, str]] = {s.name: s.handler for s in TOOL_SPECS}
	MUTATING_TOOLS: ClassVar[set[str]] = {s.name for s in TOOL_SPECS if s.mutating}
	READ_ONLY_TOOLS: ClassVar[set[str]] = {s.name for s in TOOL_SPECS if s.read_only}

	SAFETY_PREFILTER_READ_ONLY: ClassVar[list[str]] = [
		r"^\s*git\s+(?:status|log|diff|show|branch|rev-parse|describe|tag|remote(?:\s+-v)?)\b[^><|;&`$]*$",
		r"^\s*(?:ls|dir)\b[^><|;&`$]*$",
		r"^\s*pwd\s*$",
		r"^\s*(?:cat|head|tail|less|more)\b[^><|;&`$]*$",
		r"^\s*(?:grep|rg|ag)\b[^><|;&`$]*$",
		r"^\s*(?:find|locate|which|whereis|type|file)\b[^><|;&`$]*$",
		r"^\s*(?:wc|stat|du|df)\b[^><|;&`$]*$",
		r"^\s*(?:echo|printf)\b[^><|;&`$]*$",
		r"^\s*(?:uname|hostname|whoami|id|uptime|env|printenv)\b[^><|;&`$]*$",
		r"^\s*(?:ps|top\s+-b\s+-n\s+1)\b[^><|;&`$]*$",
	]
