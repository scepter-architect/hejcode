
import itertools
import json
import socket
import threading
import time
import warnings
from dataclasses import dataclass, field

import litellm
from litellm.exceptions import MidStreamFallbackError

from .cancel import ClientCancelled
from .chatlog import ChatLog
from .chats import Chat
from .lazy import LazyComponent
from .modelresolve import ModelResolver
from .settings import Settings
from .sidequest import (
	SideQuestHandle,
	SideQuestRequest,
	SideQuestRunner,
	StreamConsumerContext,
)
from .tokens import TokenCounter
from .tools import Tools


@dataclass
class RoundState:
	tool_calls: list = field(default_factory=list)
	text_parts: list = field(default_factory=list)
	thinking_parts: list = field(default_factory=list)

	def clear(self) -> None:
		self.tool_calls.clear()
		self.text_parts.clear()
		self.thinking_parts.clear()


@dataclass
class StreamRoundContext:
	chat: Chat
	round: RoundState
	cancel: threading.Event | None = None


@dataclass
class ToolRunContext:
	chat: Chat
	calls: list[tuple[dict, dict]]
	cancel: threading.Event | None = None
	safety_evaluator: object | None = None


litellm.suppress_debug_info = True
litellm.telemetry = False


class ChatClient:

	def __init__(self):
		self.chats: dict[str, Chat] = {}
		first = Chat()
		first.id = Chat.newId(self.chats)
		self.chats[first.id] = first
		self.current_id: str = first.id
		self.model_port: str = Settings.DEFAULT_MODEL_PORT
		self.sidequest_runner = SideQuestRunner(self)
		self.on_sidequest_event = None
		self._history_version = 0
		self._token_cache: int | None = None
		self._ctx_cache: dict[str, tuple[int, int]] = {}
		self._token_cache_version = -1
		self._inflight: dict[int, object] = {}
		self._inflight_lock = threading.Lock()
		self._inflight_ids = itertools.count(1)
		self._turn_active = False
		self._usage_gap_logged: set[str] = set()
		self.vision_supported: bool = True


	@property
	def chat(self) -> Chat:
		return self.chats[self.current_id]

	@property
	def messages(self) -> list[dict]:
		return self.chat.messages

	@property
	def turnActive(self) -> bool:
		return self._turn_active

	def newChat(self) -> Chat:
		chat = Chat()
		chat.id = Chat.newId(self.chats)
		self.chats[chat.id] = chat
		self.current_id = chat.id
		return chat

	def switchChat(self, cid: str) -> Chat:
		if cid not in self.chats:
			raise KeyError(cid)
		self.current_id = cid
		return self.chats[cid]

	def closeChat(self, cid: str) -> None:
		if cid not in self.chats:
			raise KeyError(cid)
		if len(self.chats) == 1:
			raise ValueError("the last chat cannot be closed")
		del self.chats[cid]
		if self.current_id == cid:
			self.current_id = max(self.chats, key=lambda k: self.chats[k].created)

	def currentModel(self) -> dict:
		return Settings.MODELS[self.model_port]

	def setModel(self, port: str) -> dict:
		if port not in Settings.MODELS:
			raise KeyError(port)
		self.model_port = port
		return self.currentModel()

	@staticmethod
	def isContextError(exc: BaseException) -> bool:
		text = str(exc).lower()
		return any(p in text for p in Settings.CONTEXT_ERROR_PATTERNS)

	@staticmethod
	def isPermanentError(exc: BaseException) -> bool:
		text = str(exc).lower()
		return any(p in text for p in Settings.PERMANENT_500_PATTERNS)

	@staticmethod
	def isVisionError(exc: BaseException) -> bool:
		text = str(exc).lower()
		return any(p in text for p in Settings.VISION_ERROR_PATTERNS)

	def x_visionUnsupported(self, chat_id: str, exc: BaseException) -> bool:
		if not self.vision_supported:
			return False
		self.vision_supported = False
		Tools.vision_supported = False
		ChatLog.log(chat_id, "system", Settings.VISION_DISABLED_NOTICE)
		return True

	def compressDue(self, chat: Chat) -> bool:
		if Settings.AUTO_COMPRESS_TOKENS <= 0:
			return False
		if len(chat.messages) <= 1:
			return False
		real = chat.last_prompt_tokens or 0
		return max(real, self.estimateTokens(chat)) >= (Settings.AUTO_COMPRESS_TOKENS)

	_tokencounter = LazyComponent(TokenCounter)

	def estimateTokens(self, chat: Chat | None = None) -> int:
		return self._tokencounter.estimateTokens(chat)

	def contextTokens(self, chat: Chat | None = None) -> int:
		return self._tokencounter.contextTokens(chat)

	def x_countMessageTokens(self, msg: dict) -> int:
		return self._tokencounter.x_countMessageTokens(msg)

	def x_countTextTokens(self, text: str) -> int:
		return self._tokencounter.x_countTextTokens(text)

	_modelresolver = LazyComponent(ModelResolver)

	def x_resolveModel(self, port: str) -> tuple[str, bool]:
		return self._modelresolver.x_resolveModel(port)

	def x_clearResolvedCache(self) -> None:
		self._modelresolver.x_clearResolvedCache()

	def displayModel(self, port: str) -> str:
		return self._modelresolver.displayModel(port)

	def x_completionParams(
		self, stream: bool, port: str | None = None, max_tokens: int | None = None
	) -> dict:
		entry = Settings.MODELS[port] if port else self.currentModel()
		params = {
			"model": self.x_resolveModel(port or self.model_port)[0],
			"api_base": entry["url"],
			"api_key": entry["api_key"],
			"temperature": Settings.TEMPERATURE
			if (temp := entry.get("temperature")) is None
			else temp,
			"max_tokens": max_tokens or Settings.MAX_TOKENS,
			"timeout": Settings.COMPLETION_TIMEOUT,
			"stream": stream,
		}
		headers = {
			header: entry[key]
			for key, header in Settings.HEADER_KEYS.items()
			if entry.get(key)
		}
		if headers:
			params["extra_headers"] = headers
		if Settings.STREAM_INCLUDE_USAGE:
			params["stream_options"] = {"include_usage": True}
		if Settings.REASONING_EFFORT:
			params["reasoning_effort"] = Settings.REASONING_EFFORT
			params["allowed_openai_params"] = ["reasoning_effort"]
		return params

	def x_completion(self, cancel: threading.Event | None, log_chat_id: str | None = None, **params):
		outcome: dict = {}

		def run() -> None:
			try:
				outcome["response"] = litellm.completion(**params)
			except BaseException as exc:
				outcome["error"] = exc
			finally:
				if cancel is not None and cancel.is_set():
					response = outcome.pop("response", None)
					if response is not None:
						self.x_closeStream(response)
					error = outcome.pop("error", None)
					if error is not None:
						ChatLog.log(
							log_chat_id or self.current_id,
							"error",
							f"cancelled completion failed late: "
							f"{ChatClient.describeError(error)}\n"
							f"{ChatLog.safeTraceback(error)}",
						)

		thread = threading.Thread(target=run, daemon=True)
		thread.start()
		while thread.is_alive():
			if cancel is not None and cancel.is_set():
				raise ClientCancelled
			thread.join(0.1)
		if "error" in outcome:
			if ChatClient.isVisionError(outcome["error"]):
				self.x_visionUnsupported(
					log_chat_id or self.current_id, outcome["error"]
				)
			raise outcome["error"]
		response = outcome.get("response")
		if response is None:
			raise ClientCancelled
		return response

	@staticmethod
	def isTransient(exc: BaseException) -> bool:
		if (
			ChatClient.isContextError(exc)
			or ChatClient.isPermanentError(exc)
			or ChatClient.isVisionError(exc)
		):
			return False
		return isinstance(
			exc,
			(
				litellm.APIConnectionError,
				litellm.Timeout,
				litellm.ServiceUnavailableError,
				litellm.InternalServerError,
				litellm.RateLimitError,
			),
		)

	@staticmethod
	def describeError(exc: BaseException) -> str:
		if isinstance(exc, MidStreamFallbackError):
			lost = getattr(exc, "generated_content", "") or ""
			note = (
				f" ({len(lost)} characters generated before the drop)" if lost else ""
			)
			return (
				"the connection to the model server dropped mid-stream"
				+ note
				+ " -- it may have restarted or unloaded the model; "
				"resubmit to retry"
			)
		if isinstance(exc, litellm.Timeout):
			return "the model server timed out"
		if (
			isinstance(exc, litellm.InternalServerError)
			and "connection" in str(exc).lower()
		):
			return "could not reach the model server -- is it running?"
		if isinstance(exc, litellm.APIConnectionError):
			return "could not reach the model server -- is it running?"
		if ChatClient.isVisionError(exc):
			return (
				"the model server rejects image input (no vision "
				"projector loaded); image parts are dropped from what "
				"we send"
			)
		status = getattr(exc, "status_code", None)
		if isinstance(status, int) and 400 <= status < 500:
			return f"the model server rejected the request ({status}): {exc}"
		if isinstance(status, int) and status >= 500:
			return f"the model server failed ({status}): {exc}"
		return f"{type(exc).__name__}: {exc}"

	def x_collectStream(self, ctx: StreamConsumerContext) -> str:
		parts: list[str] = []
		callback_failed = False
		for chunk in ctx.response:
			if ctx.cancel is not None and ctx.cancel.is_set():
				raise ClientCancelled
			if not chunk.choices:
				continue
			delta = chunk.choices[0].delta
			if delta.content:
				parts.append(delta.content)
				if ctx.on_text is not None:
					try:
						ctx.on_text(delta.content)
					except Exception as exc:
						if not callback_failed:
							callback_failed = True
							ChatLog.note(
								ctx.log_chat_id or self.current_id,
								"stream on_text callback failed",
								exc,
							)
		return "".join(parts)


	def x_dropImages(self, msg: dict) -> dict:
		if self.vision_supported:
			return msg
		content = msg.get("content")
		if not isinstance(content, list) or not any(
			isinstance(part, dict) and part.get("type") == "image_url"
			for part in content
		):
			return msg
		stripped = []
		for part in content:
			if isinstance(part, dict) and part.get("type") == "image_url":
				stripped.append(
					{"type": "text", "text": Settings.IMAGE_DROPPED_NOTE}
				)
			else:
				stripped.append(part)
		return {**msg, "content": stripped}

	def x_apiMessages(self, messages: list[dict]) -> list[dict]:
		api = []
		for msg in messages:
			role = msg.get("role")
			if role == "thinking":
				api.append(
					{
						"role": "assistant",
						"content": f"[{Settings.THINKING_LABEL}]: {msg.get('content', '')}",
					}
				)
			elif role == "system":
				content = msg.get("content", "")
				if Settings.SAFETY_MODE:
					content = f"{content} (Plan mode is active.)"
				api.append({**msg, "content": content})
			else:
				api.append(self.x_dropImages(msg))
		return api

	def clear(self, seed: str | None = None, chat: Chat | None = None) -> None:
		chat = chat if chat is not None else self.chat
		chat.messages = [{"role": "system", "content": Settings.SYSTEM_PROMPT}]
		chat.tokens_counted = 1
		chat.tokens_total = 0
		chat.last_prompt_tokens = 0
		if seed:
			chat.compress_count += 1
			chat.messages.append(
				{"role": "user", "content": f"Summary from previous context:\n\n{seed}"}
			)
			ChatLog.log(chat.id, "user", chat.messages[-1]["content"])
		else:
			chat.compress_count = 0
		self._history_version += 1

	def undoLastExchange(self) -> bool:
		while len(self.messages) > 1:
			role = self.messages[-1].get("role")
			if role == "user":
				self.messages.pop()
				self._history_version += 1
				return True
			self.messages.pop()
		self._history_version += 1
		return False

	def summarize(
		self,
		cancel: threading.Event | None = None,
		chat: Chat | None = None,
	) -> str:
		messages = (chat or self.chat).messages
		if len(messages) <= 1:
			return ""
		if cancel is not None and cancel.is_set():
			raise ClientCancelled
		response = self.x_completion(
			cancel,
			log_chat_id=(chat or self.chat).id,
			messages=self.x_apiMessages(messages)
			+ [{"role": "user", "content": Settings.COMPRESS_PROMPT}],
			**self.x_completionParams(stream=True),
		)
		rid = self.x_registerStream(response)
		try:
			text = self.x_collectStream(
				StreamConsumerContext(response=response, cancel=cancel)
			)
		finally:
			self.x_unregisterStream(rid)
		return text

	def sideQuest(self, req: SideQuestRequest) -> str:
		return self.sidequest_runner.run(req)

	def evaluateShellSafety(self, command: str) -> tuple[bool, str]:
		return self.sidequest_runner.evaluateShellSafety(command)

	def sideQuestAsync(
		self, req: SideQuestRequest, on_event=None
	) -> SideQuestHandle:
		return self.sidequest_runner.start(req, on_event=on_event)

	def x_captureUsage(self, chat: Chat, chunk) -> bool:
		usage = getattr(chunk, "usage", None)
		prompt_tokens = getattr(usage, "prompt_tokens", None)
		if isinstance(prompt_tokens, int) and prompt_tokens > 0:
			chat.last_prompt_tokens = prompt_tokens
			return True
		return False

	def x_noteUsageGap(self, chat: Chat) -> None:
		if (
			Settings.STREAM_INCLUDE_USAGE
			and chat.id not in self._usage_gap_logged
		):
			self._usage_gap_logged.add(chat.id)
			ChatLog.log(chat.id, "system",
				"no server usage this round: last_prompt_tokens "
				"stale, auto-compress relies on the local estimate")

	def x_accountRound(self, chat: Chat, round: RoundState) -> None:
		start = min(chat.tokens_counted, len(chat.messages))
		chat.tokens_counted = len(chat.messages)
		for msg in chat.messages[start:]:
			if msg.get("role") in ("assistant", "thinking"):
				continue
			chat.tokens_total += self.x_countMessageTokens(msg)
		generated = ("".join(round.thinking_parts)
					 + "".join(round.text_parts))
		for tc in round.tool_calls:
			generated += tc["name"] + tc["arguments"]
		if generated:
			chat.tokens_total += self.x_countTextTokens(generated)

	def x_runRound(self, ctx: StreamRoundContext):
		chat = ctx.chat
		round = ctx.round
		cancel = ctx.cancel
		response = self.x_completion(
			cancel,
			log_chat_id=chat.id,
			messages=self.x_apiMessages(chat.messages),
			tools=Settings.TOOL_SCHEMAS,
			**self.x_completionParams(stream=True),
		)
		rid = self.x_registerStream(response)
		saw_usage = False
		try:
			for chunk in response:
				if cancel is not None and cancel.is_set():
					raise ClientCancelled
				if self.x_captureUsage(chat, chunk):
					saw_usage = True
				if not chunk.choices:
					continue
				delta = chunk.choices[0].delta
				thinking = getattr(delta, "reasoning_content", None) or getattr(
					delta, "reasoning", None
				)
				if thinking:
					round.thinking_parts.append(thinking)
					if Settings.SHOW_REASONING:
						yield ("thinking", thinking)
				if delta.content:
					round.text_parts.append(delta.content)
					yield ("text", delta.content)
				if delta.tool_calls:
					for tc in delta.tool_calls:
						idx = tc.index
						while len(round.tool_calls) <= idx:
							round.tool_calls.append({"id": "", "name": "", "arguments": ""})
						slot = round.tool_calls[idx]
						if tc.id:
							slot["id"] = tc.id
						if tc.function:
							if tc.function.name:
								slot["name"] = tc.function.name
							if tc.function.arguments:
								slot["arguments"] += tc.function.arguments
			if not saw_usage:
				self.x_noteUsageGap(chat)
			self.x_accountRound(chat, round)
		finally:
			self.x_unregisterStream(rid)

	def x_settleToolCalls(
		self,
		chat: Chat,
		round: RoundState,
	) -> list[tuple[dict, dict]]:
		tool_calls = round.tool_calls
		text_parts = round.text_parts
		calls = []
		for tc in tool_calls:
			try:
				args = json.loads(tc["arguments"] or "{}")
			except json.JSONDecodeError as exc:
				tc["arg_error"] = str(exc)
				args = {}
			calls.append((tc, args))
		tool_call_msgs = [
			{
				"id": tc["id"],
				"type": "function",
				"function": {
					"name": tc["name"],
					"arguments": ("{}" if tc.get("arg_error")
								  else (tc["arguments"] or "{}")),
				},
			}
			for tc in tool_calls
		]
		chat.messages.append(
			{
				"role": "assistant",
				"content": "".join(text_parts) or None,
				"tool_calls": tool_call_msgs,
			}
		)
		self._history_version += 1
		assistant_snippet = "".join(text_parts)
		for tc, msg in zip(tool_calls, tool_call_msgs):
			fn = msg["function"]
			raw = fn["arguments"]
			if len(raw) > Settings.TOOL_ARGS_SNIPPET_CHARS:
				shown = (raw[: Settings.TOOL_ARGS_SNIPPET_CHARS]
						 + f"... ({len(raw)} chars)")
			else:
				shown = raw
			if tc.get("arg_error"):
				shown += " [invalid JSON]"
			assistant_snippet += f"\n\ncalling {fn['name']}({shown})"
		ChatLog.log(chat.id, "assistant", assistant_snippet)
		return calls

	def x_runToolCalls(self, ctx: ToolRunContext) -> list[tuple[str, str, str]]:
		_allowed, batch_rejected = Tools.rejectBatchEdits(ctx.calls)
		rejection = {id(tc): error for tc, error in batch_rejected}
		results = []
		for tc, args in ctx.calls:
			if ctx.cancel is not None and ctx.cancel.is_set():
				raise ClientCancelled
			arg_error = tc.get("arg_error")
			if arg_error:
				result = (
					"error: tool arguments failed to parse as JSON "
					f"({arg_error}); the argument stream was likely "
					"truncated. Retry the call."
				)
			elif id(tc) in rejection:
				result = rejection[id(tc)]
			else:
				evaluator = ctx.safety_evaluator or self.evaluateShellSafety
				result = Tools.dispatch(
					tc["name"],
					args,
					safety_evaluator=evaluator,
				)
			if Tools.isImageResult(result):
				_kind, path, data_url = result
				content: str | list = [
					{"type": "text", "text": f"loading image: {path}"},
					{"type": "image_url", "image_url": {"url": data_url}},
				]
				display = f"loading image: {path}"
			else:
				content = result
				display = result
			if Settings.SHOW_TOOL_RESULTS or display.startswith("error:"):
				ChatLog.log(ctx.chat.id, "tool", f"{tc['name']} ->\n{display}")
			ctx.chat.messages.append(
				{
					"role": "tool",
					"tool_call_id": tc["id"],
					"content": content,
				}
			)
			results.append((tc["id"], tc["name"], display))
			self._history_version += 1
		return results

	def streamChat(
		self,
		user_text: str,
		cancel: threading.Event | None = None,
		take_pending=None,
	):
		self._turn_active = True
		try:
			yield from self.x_streamChat(user_text, cancel, take_pending)
		finally:
			self._turn_active = False

	def x_injectPending(
		self,
		chat: Chat,
		take_pending=None,
		cancel: threading.Event | None = None,
	) -> None:
		if cancel is not None and cancel.is_set():
			return
		if take_pending is None:
			return
		for text in take_pending():
			chat.messages.append({"role": "user", "content": text})
			self._history_version += 1
			ChatLog.log(chat.id, "user", text)

	def x_streamChat(
		self,
		user_text: str,
		cancel: threading.Event | None = None,
		take_pending=None,
	):
		chat = self.chat
		chat.messages.append({"role": "user", "content": user_text})
		self._history_version += 1
		ChatLog.log(chat.id, "user", user_text)

		if not self._modelresolver.x_isResolved(self.model_port):
			resolved, matched = self.x_resolveModel(self.model_port)
			if matched:
				yield (
					"resolved",
					(
						self.model_port,
						Settings.MODELS[self.model_port]["model_name_shard"],
						resolved,
					),
				)

		stalled = False
		for _round in range(Settings.MAX_TOOL_ROUNDS):
			if cancel is not None and cancel.is_set():
				raise ClientCancelled
			if self.compressDue(chat):
				yield (
					"compress_due",
					max(
						chat.last_prompt_tokens,
						self.estimateTokens(chat),
					),
				)
				return
			self.x_injectPending(chat, take_pending, cancel)
			round = RoundState()
			yield from self.x_runRoundRetrying(
				StreamRoundContext(chat=chat, round=round, cancel=cancel)
			)

			if not round.tool_calls:
				stalled = self.x_finishTextRound(chat, round, stalled)
				if stalled:
					continue
				content = "".join(round.text_parts)
				if not content:
					yield ("text", Settings.EMPTY_RESPONSE_NOTICE)
					yield ("done", None)
					return
				if cancel is not None and cancel.is_set():
					raise ClientCancelled
				yield ("done", None)
				return

			stalled = False
			self.x_storeThinking(chat, round.thinking_parts)
			calls = self.x_settleToolCalls(chat, round)
			yield ("tool_start", [(tc["name"], args) for tc, args in calls])

			if cancel is not None and cancel.is_set():
				raise ClientCancelled
			results = self.x_runToolCalls(
				ToolRunContext(chat=chat, calls=calls, cancel=cancel)
			)
			yield ("tool_result", results)

		yield ("text", Settings.TOO_MANY_ROUNDS_NOTICE)
		yield ("done", None)

	def x_runRoundRetrying(self, ctx: StreamRoundContext):
		chat = ctx.chat
		round = ctx.round
		cancel = ctx.cancel
		retries = 0
		while True:
			try:
				yield from self.x_runRound(ctx)
				return
			except ClientCancelled:
				raise
			except BaseException as exc:
				if cancel is not None and cancel.is_set():
					raise ClientCancelled from exc
				if not self.isTransient(exc):
					raise
				retries += 1
				desc = self.describeError(exc)
				limit = Settings.TRANSIENT_RETRY_LIMIT
				if limit and retries >= limit:
					ChatLog.log(chat.id, "system",
						f"round failed ({desc}); giving up after "
						f"{retries} retries")
					raise
				wait = min(
					Settings.TRANSIENT_RETRY_BACKOFF * 2 ** (retries - 1),
					Settings.TRANSIENT_RETRY_BACKOFF_CAP,
				)
				ChatLog.log(chat.id, "system",
					f"round failed ({desc}); retrying in "
					f"{wait}s (retry {retries})")
				yield ("retry", (retries, desc))
				if cancel is not None:
					if cancel.wait(wait):
						raise ClientCancelled
				else:
					time.sleep(wait)
				round.clear()

	def x_finishTextRound(
		self, chat: Chat, round: RoundState, stalled: bool
	) -> bool:
		content = "".join(round.text_parts)
		if not content and not stalled:
			ChatLog.log(chat.id, "system", "empty response round; retrying")
			return True
		if not content:
			return False
		self.x_storeThinking(chat, round.thinking_parts)
		chat.messages.append({"role": "assistant", "content": content})
		self._history_version += 1
		ChatLog.log(chat.id, "assistant", content)
		return False

	def x_storeThinking(self, chat: Chat, thinking_parts: list[str]) -> None:
		if not Settings.SHOW_REASONING:
			return
		thinking = "".join(thinking_parts).strip()
		if not thinking:
			return
		chat.messages.append({"role": "thinking", "content": thinking})
		self._history_version += 1
		ChatLog.log(chat.id, "thinking", thinking)

	def x_registerStream(self, stream) -> int:
		rid = next(self._inflight_ids)
		with self._inflight_lock:
			self._inflight[rid] = stream
		return rid

	def x_unregisterStream(self, rid: int) -> None:
		with self._inflight_lock:
			self._inflight.pop(rid, None)

	def abort(self) -> None:
		with self._inflight_lock:
			streams = list(self._inflight.values())
			self._inflight.clear()
		for stream in streams:
			self.x_closeStream(stream)
		Tools.abortRunning()

	def x_closeStream(self, stream) -> None:
		sock = self.x_findSocket(stream, 0, set())
		if sock is not None:
			try:
				sock.shutdown(socket.SHUT_RDWR)
			except OSError:
				pass
		try:
			target = getattr(stream, "completion_stream", stream) or stream
			close = getattr(target, "close", None)
			if callable(close):
				close()
			else:
				response = getattr(target, "response", None)
				if response is not None and callable(getattr(response, "close", None)):
					response.close()
		except Exception as exc:
			ChatLog.log(self.current_id, "error", f"abort: closing a stream failed: {exc}")

	@staticmethod
	def x_findSocket(obj, depth: int, seen: set) -> "socket.socket | None":
		if depth > 10 or isinstance(obj, (str, bytes, bytearray)):
			return None
		if isinstance(obj, socket.socket):
			return obj
		seen = seen | {id(obj)}
		for name in (
			"completion_stream",
			"response",
			"_response",
			"stream",
			"_stream",
			"_httpcore_stream",
			"raw",
			"connection",
			"_connection",
			"_network_stream",
			"_sock",
			"socket",
		):
			child = getattr(obj, name, None)
			if child is not None and id(child) not in seen:
				found = ChatClient.x_findSocket(child, depth + 1, seen)
				if found is not None:
					return found
		return None

	@staticmethod
	def x_suppressSerializerWarnings() -> None:
		warnings.filterwarnings("ignore", message=r"Pydantic serializer warnings")


ChatClient.x_suppressSerializerWarnings()
