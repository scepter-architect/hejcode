
import pathlib

from .settings import Settings


class Skills:

	@staticmethod
	def x_splitFrontmatter(text: str) -> tuple[dict, str]:
		if not text.startswith("---"):
			return {}, text
		parts = text.split("---", 2)
		if len(parts) != 3:
			return {}, text
		meta = {}
		for line in parts[1].splitlines():
			key, _, value = line.partition(":")
			if key.strip() and value.strip():
				meta[key.strip().lower()] = value.strip()
		return meta, parts[2].lstrip("\n")

	@staticmethod
	def loadSkills() -> dict[str, dict]:
		skills: dict[str, dict] = {}
		try:
			paths = sorted(pathlib.Path(Settings.SKILLS_DIR).glob("*.md"))
		except OSError:
			return skills
		for path in paths:
			try:
				meta, body = Skills.x_splitFrontmatter(
					path.read_text(encoding="utf-8", errors="replace")
				)
			except OSError:
				continue
			if not body.strip():
				continue
			name = meta.get("name") or path.stem
			skills[name] = {
				"description": meta.get("description", ""),
				"body": body,
			}
		return skills
