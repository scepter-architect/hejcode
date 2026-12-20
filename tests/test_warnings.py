"""Regression: ChatClient.x_suppressSerializerWarnings must keep matching
the warning litellm's Responses-API bridge provokes.

The bridge (taken automatically for gpt-5.4+ models with tools +
reasoning_effort, e.g. OpenRouter gpt-5.6-terra) stores a
chat-completions-shaped usage dict in a ResponsesAPIResponse field
declared `usage: ResponseAPIUsage`; pydantic then emits a UserWarning on
every later model_dump of that object. That warning lands on stderr --
raw text inside the fullscreen TUI, desyncing the diff renderer -- so
hejcode.client installs an ignore-filter for it. This test rebuilds the
real warning from the pydantic models and asserts the filter's pattern
still matches it and suppresses it (tripwire for pydantic/litellm
renaming the message).
"""

import re
import warnings

from litellm.types.llms.openai import ResponsesAPIResponse
from litellm.types.utils import Usage

from hejcode.client import ChatClient


def serializer_warning_message() -> str:
	"""The exact message pydantic emits for the bridge shape: a
	ResponsesAPIResponse whose `usage` field holds a chat-completions
	Usage dict (litellm stores it through the unvalidated field)."""
	response = ResponsesAPIResponse(id="x", created_at=1, output=[])
	usage = Usage(prompt_tokens=10, completion_tokens=13, total_tokens=23)
	object.__setattr__(response, "usage", usage.model_dump())
	with warnings.catch_warnings(record=True) as caught:
		warnings.simplefilter("always")
		response.model_dump()
	assert len(caught) == 1, "pydantic no longer warns on the bridge shape"
	return str(caught[0].message)


class TestSerializerWarningFilter:
	def test_filter_suppresses_real_warning(self):
		"""Re-install the filter (pytest's warning capture wipes filters
		installed during collection) and emit the bridge warning: the
		installed pattern must match the message, and the warning must
		not get through."""
		message = serializer_warning_message()
		with warnings.catch_warnings(record=True) as caught:
			warnings.simplefilter("always")
			ChatClient.x_suppressSerializerWarnings()
			matching = [
				f
				for f in warnings.filters
				if f[0] == "ignore"
				and isinstance(f[1], re.Pattern)
				and f[1].match(message)
			]
			assert matching, "filter pattern drifted from the warning message"
			warnings.warn(message)
			assert caught == [], "serializer warning not suppressed"
