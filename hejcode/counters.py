from dataclasses import dataclass


@dataclass
class Counters:
	tokens_total: int = 0
	tool_calls: int = 0
	work_seconds: float = 0.0
	compress_count: int = 0
	tool_calls_lifetime: int = 0
	work_seconds_lifetime: float = 0.0
	tokens_lifetime: int = 0

	def copyFrom(self, other: "Counters") -> None:
		self.tokens_total = other.tokens_total
		self.tool_calls = other.tool_calls
		self.work_seconds = other.work_seconds
		self.compress_count = other.compress_count
		self.tool_calls_lifetime = other.tool_calls_lifetime
		self.work_seconds_lifetime = other.work_seconds_lifetime
		self.tokens_lifetime = other.tokens_lifetime

	def foldLifetime(self) -> None:
		self.tool_calls_lifetime += self.tool_calls
		self.work_seconds_lifetime += self.work_seconds
		self.tokens_lifetime += self.tokens_total
		self.tool_calls = 0
		self.work_seconds = 0.0
		self.tokens_total = 0

	def reset(self, keep: bool = False) -> None:
		if keep:
			self.foldLifetime()
			return
		self.tokens_total = 0
		self.tool_calls = 0
		self.work_seconds = 0.0
		self.compress_count = 0
		self.tool_calls_lifetime = 0
		self.work_seconds_lifetime = 0.0
		self.tokens_lifetime = 0


class CounterField:
	def __init__(self, name: str) -> None:
		self.name = name

	def __get__(self, obj, objtype=None):
		if obj is None:
			return self
		return getattr(obj.counters, self.name)

	def __set__(self, obj, value) -> None:
		setattr(obj.counters, self.name, value)
