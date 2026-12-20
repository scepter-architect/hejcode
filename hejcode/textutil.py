import re
import unicodedata
from dataclasses import dataclass


@dataclass
class LineHintContext:
	raw: str
	in_fence: bool
	is_md: bool
	first: bool


class TextUtil:

	@staticmethod
	def dispWidth(s: str) -> int:
		width = 0
		for ch in s:
			if ch in ("\u200d", "\ufe0e"):
				continue
			if ch == "\ufe0f":
				width += 1
				continue
			width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
		return width

	@staticmethod
	def cutWidth(text: str, avail: int) -> tuple[str, str]:
		if text.isascii():
			if len(text) <= avail:
				return text, ""
			return text[:avail], text[avail:]
		col = 0
		for i, ch in enumerate(text):
			cw = TextUtil.dispWidth(ch)
			if i > 0 and col + cw > avail:
				return text[:i], text[i:]
			col += cw
		return text, ""

	@staticmethod
	def lineHint(ctx: LineHintContext) -> tuple[str, bool]:
		in_fence = ctx.in_fence
		if ctx.is_md and ctx.raw.lstrip().startswith("```"):
			return "fence", not in_fence
		if ctx.is_md and in_fence:
			return "fence", in_fence
		if ctx.is_md and ctx.first and re.match(r"\s*#{1,6}\s", ctx.raw):
			return "header", in_fence
		return "", in_fence

	@staticmethod
	def x_rgb256(r: int, g: int, b: int) -> int:
		q = (0, 95, 135, 175, 215, 255)
		ci = min(range(6), key=lambda i: (r - q[i]) ** 2)
		gi = min(range(6), key=lambda i: (g - q[i]) ** 2)
		bi = min(range(6), key=lambda i: (b - q[i]) ** 2)
		cube = 16 + 36 * ci + 6 * gi + bi
		dc = (r - q[ci]) ** 2 + (g - q[gi]) ** 2 + (b - q[bi]) ** 2
		ri = min(
			range(24),
			key=lambda i: (r - (8 + 10 * i)) ** 2
			+ (g - (8 + 10 * i)) ** 2
			+ (b - (8 + 10 * i)) ** 2,
		)
		gray = 232 + ri
		dg = (
			(r - (8 + 10 * ri)) ** 2
			+ (g - (8 + 10 * ri)) ** 2
			+ (b - (8 + 10 * ri)) ** 2
		)
		return cube if dc <= dg else gray
