import re
import secrets
import time

from .counters import CounterField, Counters
from .settings import Settings


class Chat:

	@staticmethod
	def newId(existing) -> str:
		while True:
			cid = secrets.token_hex(Settings.CHAT_ID_LEN)
			if cid not in existing:
				return cid

	@staticmethod
	def x_sanitize(text: str) -> str:
		if not text:
			return text
		if text.isascii() and not (
			"\x1b" in text or "\r" in text or "\t" in text
		):
			return text
		text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
		text = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)?", "", text)
		text = re.sub(r"\x1b[@-Z\\-_]", "", text)
		return text.replace("\t", "    ").replace("\r", "")

	@staticmethod
	def x_flattenContent(content, image_label: str | None = None):
		if not isinstance(content, list):
			return content
		parts = []
		for part in content:
			if not isinstance(part, dict):
				continue
			if part.get("type") == "text":
				parts.append(str(part.get("text") or ""))
			elif part.get("type") == "image_url" and image_label:
				parts.append(image_label)
		return "\n".join(p for p in parts if p)

	@staticmethod
	def viewFromHistory(messages: list) -> list[tuple[str, str]]:
		kinds = {
			"user": "user",
			"assistant": "assistant",
			"tool": "tool",
			"thinking": "thinking",
		}
		lines: list[tuple[str, str]] = []
		for msg in messages:
			kind = kinds.get(msg.get("role"))
			if kind is None:
				continue
			content = Chat.x_flattenContent(msg.get("content"))
			if not content:
				continue
			for ln in Chat.x_sanitize(str(content)).splitlines() or [""]:
				lines.append((kind, ln))
		return lines

	@staticmethod
	def x_renderMessage(msg: dict, tool_names: dict) -> str:
		role = msg.get("role", "?")
		if role == "tool":
			name = tool_names.get(msg.get("tool_call_id"))
			lines = [f"=== tool: {name} ===" if name else "=== tool ==="]
		else:
			lines = [f"=== {role} ==="]
		content = Chat.x_flattenContent(msg.get("content"), "[image]")
		if content:
			lines.append(str(content))
		for tc in msg.get("tool_calls") or []:
			fn = tc.get("function") or {}
			lines.append(f"calling {fn.get('name', '?')}({fn.get('arguments', '')})")
		lines.append("")
		return "\n".join(lines)

	@staticmethod
	def renderHistory(messages: list) -> str:
		tool_names = {
			tc.get("id"): (tc.get("function") or {}).get("name", "?")
			for msg in messages
			for tc in msg.get("tool_calls") or []
		}
		chunks = [Chat.x_renderMessage(msg, tool_names) for msg in messages]
		return "\n".join(chunks).rstrip("\n") + "\n"


	def __init__(self, seed_system: bool = True):
		self.id: str = ""
		self.created: float = time.time()
		self.messages: list[dict] = (
			[{"role": "system", "content": Settings.SYSTEM_PROMPT}]
			if seed_system
			else []
		)
		self.lines: list[tuple[str, str]] = []
		self.view_follow: bool = True
		self.view_anchor: int = 0
		self.view_only: bool = False
		self.last_prompt_tokens = 0
		self.counters = Counters(
			work_seconds=0.0,
			tool_calls=0,
			tokens_total=0,
			tool_calls_lifetime=0,
			work_seconds_lifetime=0.0,
			tokens_lifetime=0,
			compress_count=0,
		)
		self.tokens_counted: int = 1 if seed_system else 0

	tokens_total = CounterField("tokens_total")
	tool_calls = CounterField("tool_calls")
	work_seconds = CounterField("work_seconds")
	compress_count = CounterField("compress_count")
	tool_calls_lifetime = CounterField("tool_calls_lifetime")
	work_seconds_lifetime = CounterField("work_seconds_lifetime")
	tokens_lifetime = CounterField("tokens_lifetime")

	def x_countersSnapshot(self) -> Counters:
		return self.counters
