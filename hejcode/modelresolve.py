import json
import urllib.request

import litellm

from .settings import Settings


class ModelResolver:
	def __init__(self, client):
		self.client = client
		self._resolved: dict[str, tuple[str, bool]] = {}

	def x_fetchModels(self, port: str) -> list[str]:
		entry = Settings.MODELS[port]
		request = urllib.request.Request(
			entry["url"].rstrip("/") + "/models",
			headers={"Authorization": f"Bearer {entry['api_key']}"},
		)
		with urllib.request.urlopen(
			request, timeout=Settings.MODELS_HTTP_TIMEOUT
		) as response:
			data = json.loads(response.read().decode("utf-8"))
		return [m["id"] for m in data.get("data", []) if m.get("id")]

	def x_resolveModel(self, port: str) -> tuple[str, bool]:
		resolved = self._resolved
		if port in resolved:
			return resolved[port]
		result = self.x_matchModel(port)
		if result[1]:
			resolved[port] = result
			self.x_registerLitellmModel(result[0])
		return result

	def x_registerLitellmModel(self, model_id: str) -> None:
		try:
			litellm.register_model(
				{
					model_id: {
						"max_tokens": Settings.UNMAPPED_MODEL_MAX_TOKENS,
						"input_cost_per_token": 0,
						"output_cost_per_token": 0,
						"mode": "chat",
					}
				}
			)
		except Exception:
			pass

	def x_matchModel(self, port: str) -> tuple[str, bool]:
		shard = Settings.MODELS[port]["model_name_shard"]
		fallback = shard if "/" in shard else f"openai/{shard}"
		try:
			ids = self.x_fetchModels(port)
		except Exception:
			return fallback, False
		for model_id in ids:
			if shard.lower() in model_id.lower():
				return f"openai/{model_id}", True
		return fallback, False

	def x_isResolved(self, port: str) -> bool:
		return port in self._resolved

	def x_resolvedCached(self, port: str) -> str | None:
		entry = self._resolved.get(port)
		return entry[0] if entry else None

	def x_clearResolvedCache(self) -> None:
		self._resolved.clear()

	def displayModel(self, port: str) -> str:
		return (
			self.x_resolvedCached(port)
			or f"~{Settings.MODELS[port]['model_name_shard']}"
		)
