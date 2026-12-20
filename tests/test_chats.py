"""Chat display-layer tests: x_sanitize (pane content hardening) and
the viewFromHistory synthesis path that consumes it.

x_sanitize strips what the pane renderer cannot lay out correctly (ANSI
escapes, tabs, carriage returns) while leaving ordinary text -- including
unicode and emoji -- untouched. History and logs keep the raw text; this
is display-only.
"""
from hejcode.chats import Chat


class TestSanitize:
	def test_plain_text_untouched(self):
		assert Chat.x_sanitize("hello world") == "hello world"
		assert Chat.x_sanitize("") == ""
        # unicode and emoji pass through
		assert Chat.x_sanitize("🦔 héllo ⚠️") == "🦔 héllo ⚠️"

	def test_strips_csi_sequences(self):
		assert Chat.x_sanitize("a\x1b[31mred\x1b[0mb") == "aredb"
		assert Chat.x_sanitize("\x1b[2J\x1b[1;1Hclear") == "clear"
		assert Chat.x_sanitize("\x1b[38;2;120;120;120mx") == "x"

	def test_strips_osc_sequences(self):
		assert Chat.x_sanitize("\x1b]0;title\x07text") == "text"
		assert Chat.x_sanitize("\x1b]2;title\x1b\\text") == "text"

	def test_strips_two_char_escapes(self):
		assert Chat.x_sanitize("a\x1bMb") == "ab"

	def test_tabs_expand_and_cr_dropped(self):
		assert Chat.x_sanitize("a\tb") == "a" + "    " + "b"
		assert Chat.x_sanitize("a\rb") == "ab"

	def test_lines_split_after_sanitize(self):
        # sanitization happens before splitlines in viewFromHistory, so
        # a CR cannot resurrect a stripped sequence on a later line
		lines = Chat.viewFromHistory(
			[{"role": "tool", "content": "ok\x1b[31m\r\nnext"}]
		)
		assert lines == [("tool", "ok"), ("tool", "next")]
