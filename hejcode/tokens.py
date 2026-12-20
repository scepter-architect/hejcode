import litellm

from .chats import Chat
from .settings import Settings


class TokenCounter:
	def __init__(self, client):
		self.client = client

	def estimateTokens(self, chat: Chat | None = None) -> int:
		client = self.client
		messages = (chat or client.chat).messages
		if (
			chat is None
			and client._token_cache_version == client._history_version
		):
			return client._token_cache or 0
		try:
			count = litellm.token_counter(
				model=Settings.TOKENIZER_MODEL,
				messages=client.x_apiMessages(messages),
				tools=Settings.TOOL_SCHEMAS,
				use_default_image_token_count=True,
			)
		except Exception:
			count = self.x_charEstimateTokens(messages)
		if chat is None:
			client._token_cache = count
			client._token_cache_version = client._history_version
		return count

	def contextTokens(self, chat: Chat | None = None) -> int:
		client = self.client
		chat = chat or client.chat
		if not any(
			m.get("role") != "system" for m in chat.messages
		):
			return 0
		cached = client._ctx_cache.get(chat.id)
		if cached and cached[0] == client._history_version:
			return cached[1]
		count = max(chat.last_prompt_tokens or 0, self.estimateTokens(chat))
		client._ctx_cache[chat.id] = (client._history_version, count)
		return count

	def x_charEstimateTokens(self, messages: list[dict]) -> int:
		chars = 0
		for msg in messages:
			content = msg.get("content")
			if isinstance(content, str):
				chars += len(content)
			elif isinstance(content, list):
				for part in content:
					if not isinstance(part, dict):
						continue
					if isinstance(part.get("text"), str):
						chars += len(part["text"])
					url = (part.get("image_url") or {}).get("url")
					if isinstance(url, str):
						chars += len(url)
			for tc in msg.get("tool_calls") or []:
				fn = tc.get("function") or {}
				chars += len(fn.get("name") or "") + len(fn.get("arguments") or "")
		overhead = Settings.TOKENS_PER_MESSAGE * len(messages)
		return int(chars / Settings.CHARS_PER_TOKEN) + overhead

	def x_countMessageTokens(self, msg: dict) -> int:
		try:
			return litellm.token_counter(
				model=Settings.TOKENIZER_MODEL,
				messages=[msg],
			)
		except Exception:
			return self.x_charEstimateTokens([msg])

	def x_countTextTokens(self, text: str) -> int:
		try:
			return litellm.token_counter(
				model=Settings.TOKENIZER_MODEL,
				messages=[{"role": "user", "content": text}],
			)
		except Exception:
			return int(len(text) / Settings.CHARS_PER_TOKEN)
