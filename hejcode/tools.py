import base64
import datetime
import io
import os
import pathlib
import re
import signal
import subprocess
import threading
from dataclasses import dataclass
from typing import ClassVar

from .settings import Settings


@dataclass
class ReplaceRange:
	start: int
	clamped: int
	section: str
	shift_note: str = ""


@dataclass
class ReplaceApplyContext:
	file: pathlib.Path
	original: str
	lines: list[str]
	range_info: ReplaceRange
	old: str
	new: str
	path: str


@dataclass
class ReplaceLocateContext:
	lines: list[str]
	old: str
	start_end: tuple[int, int]
	path: str

class Tools:

	_SEEN: ClassVar[dict[str, str]] = {}

	SEEN_CONTENT_CAP = 1_000_000

	vision_supported: bool = True

	_RUNNING: ClassVar[dict[int, subprocess.Popen]] = {}
	_RUNNING_LOCK = threading.Lock()

	@staticmethod
	def x_registerProcess(proc: subprocess.Popen) -> None:
		with Tools._RUNNING_LOCK:
			Tools._RUNNING[proc.pid] = proc

	@staticmethod
	def x_unregisterProcess(pid: int) -> None:
		with Tools._RUNNING_LOCK:
			Tools._RUNNING.pop(pid, None)

	@staticmethod
	def x_seenDigest(path: pathlib.Path) -> str | None:
		return Tools._SEEN.get(os.path.abspath(str(path)))

	@staticmethod
	def x_recordSeen(path: pathlib.Path, data: bytes) -> None:
		key = os.path.abspath(str(path))
		if len(data) > Tools.SEEN_CONTENT_CAP:
			Tools._SEEN.pop(key, None)
			return
		Tools._SEEN[key] = data.decode("utf-8", errors="replace")

	@staticmethod
	def x_readText(path: str) -> tuple[pathlib.Path | None, str]:
		try:
			file = pathlib.Path(path)
			data = file.read_bytes()
		except FileNotFoundError:
			return None, f"error: file not found: {path}"
		except IsADirectoryError:
			return None, f"error: not a file: {path}"
		except OSError as exc:
			return None, f"error: cannot read {path}: {exc}"
		return file, data.decode("utf-8", errors="replace")

	@staticmethod
	def x_writeSeen(file: pathlib.Path, content: str) -> str | None:
		try:
			file.write_text(content, encoding="utf-8")
		except OSError as exc:
			return f"error: cannot write {file}: {exc}"
		Tools.x_recordSeen(file, content.encode("utf-8"))
		return None

	@staticmethod
	def x_crRefusal(path: str, text: str) -> str:
		if "\r" not in text:
			return ""
		return (
			f"error: {path} contains CR line endings; the line tools "
			f"edit \\n-terminated lines, so an edit here would risk "
			f"silently rewriting the file's line endings. Convert the "
			f"file's endings first (or use write_file for a full "
			f"rewrite), then edit normally."
		)

	@staticmethod
	def resetEditState() -> None:
		Tools._SEEN.clear()

	@staticmethod
	def x_splitLines(text: str) -> list[str]:
		if not text:
			return []
		lines = text.split("\n")
		if lines and lines[-1] == "":
			lines.pop()
		return lines

	@staticmethod
	def rejectBatchEdits(calls: list) -> tuple[list, list]:
		allowed, rejected = [], []
		touched: set[str] = set()
		for tc, args in calls:
			if tc.get("name") in Settings.EDIT_BATCH_TOOLS:
				raw = str(args.get("path", "")).strip()
				key = os.path.abspath(raw) if raw else ""
				if key and key in touched:
					rejected.append(
						(
							tc,
							(
								f"error: {raw} was already edited earlier in this "
								f"batch; your line numbers are stale now and "
								f"applying this would clobber that edit. "
								f"Re-read the file and apply the remaining "
								f"change in a new call."
							),
						)
					)
					continue
				if key:
					touched.add(key)
			allowed.append((tc, args))
		return allowed, rejected

	@staticmethod
	def x_anchorMismatch(
		file: pathlib.Path, actual_lines: list[str]
	) -> str:
		seen = Tools.x_seenDigest(file)
		if seen is None:
			return (
				f"error: {file} has not been read this session; read it "
				f"first (the edit is refused because there is nothing to "
				f"anchor it against)"
			)
		seen_lines = Tools.x_splitLines(seen)
		if seen_lines != actual_lines:
			seen_text = "\n".join(seen_lines)[: Settings.EDIT_EXPECT_CAP]
			actual_text = "\n".join(actual_lines)[: Settings.EDIT_EXPECT_CAP]
			return (
				f"error: {file} changed since it was last read (or your "
				f"line numbers are stale); the lines you are targeting "
				f"do not match what was last seen. last seen:\n"
				f"{seen_text}\nbut found:\n{actual_text}\n"
				f"re-read the file and retry with correct line numbers."
			)
		return ""

	@staticmethod
	def x_editEcho(lines: list[str], anchor: int, region: tuple[int, int]) -> str:
		if not lines:
			return ""
		first = max(0, anchor - Settings.EDIT_ECHO_BEFORE)
		last = min(len(lines), region[1] + Settings.EDIT_ECHO_AFTER)
		out = []
		for i in range(first, last):
			text = lines[i][: Settings.EDIT_ECHO_LINE_CAP]
			mark = "> " if region[0] <= i <= region[1] else "  "
			out.append(f"{mark}{i + 1}: {text}")
		while len(out) > Settings.EDIT_ECHO_MAX_LINES:
			if first < anchor - Settings.EDIT_ECHO_BEFORE:
				out.pop(0)
			else:
				out.pop()
		return "\n" + "\n".join(out)

	@staticmethod
	def abortRunning() -> int:
		with Tools._RUNNING_LOCK:
			procs = list(Tools._RUNNING.values())
			Tools._RUNNING.clear()
		killed = 0
		for proc in procs:
			try:
				os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
				killed += 1
			except (ProcessLookupError, PermissionError, OSError):
				pass
		return killed

	@staticmethod
	def x_getCurrentTime(_args: dict) -> str:
		return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

	@staticmethod
	def x_sanitize(command: str) -> str:
		for pattern in Settings.SHELL_DENY_PATTERNS:
			if re.search(pattern, command, flags=re.IGNORECASE):
				return (
					f"error: command refused by policy (matched pattern "
					f"{pattern!r}). Destructive or system-level operations are "
					f"not executed; do not retry. If the task truly requires "
					f"it, tell the user to run it themselves."
				)
		return ""

	@staticmethod
	def x_runShellCommand(args: dict) -> str:
		command = args.get("command", "")
		if not command.strip():
			return "error: empty command"
		refusal = Tools.x_sanitize(command)
		if refusal:
			return refusal
		try:
			proc = subprocess.Popen(
				command,
				shell=True,
				stdin=subprocess.DEVNULL,
				stdout=subprocess.PIPE,
				stderr=subprocess.PIPE,
				text=True,
				start_new_session=True,
			)
		except OSError as exc:
			return f"error: command failed to start: {exc}"
		Tools.x_registerProcess(proc)
		try:
			stdout, stderr = proc.communicate(timeout=Settings.SHELL_TIMEOUT)
		except subprocess.TimeoutExpired:
			Tools.abortRunning()
			try:
				proc.communicate(timeout=5)
			except subprocess.TimeoutExpired:
				pass
			return (
				f"error: command timed out after {Settings.SHELL_TIMEOUT}s "
				"(killed). It was probably waiting on input that will never "
				"arrive (stdin is /dev/null and no user is present) or ran a "
				"long-horizon task foreground. Rerun non-interactively — "
				"pass a yes/auto flag, pipe input in, or spawn long tasks "
				"in the background and poll their output."
			)
		finally:
			Tools.x_unregisterProcess(proc.pid)
		output = (stdout or "") + (stderr or "")
		if not output.strip():
			output = "(no output)"
		if len(output) > Settings.TOOL_OUTPUT_MAX_CHARS:
			output = output[: Settings.TOOL_OUTPUT_MAX_CHARS] + "\n... (truncated)"
		return f"exit code: {proc.returncode}\n{output}"

	@staticmethod
	def x_openGitk(_args: dict) -> str:
		try:
			proc = subprocess.Popen(
				["gitk"],
				stdin=subprocess.DEVNULL,
				stdout=subprocess.DEVNULL,
				stderr=subprocess.PIPE,
				text=True,
				start_new_session=True,
			)
		except FileNotFoundError:
			return "error: gitk not found on PATH"
		Tools.x_registerProcess(proc)
		try:
			_, stderr = proc.communicate(timeout=Settings.GITK_WAIT)
		except subprocess.TimeoutExpired:
			killed = Tools.abortRunning()
			return (
				f"gitk window not closed within {Settings.GITK_WAIT}s "
				f"(killed {killed} process(es)): no user is present to "
				"close it. Do not call open_gitk again; describe the "
				"changes in your reply instead."
			)
		finally:
			Tools.x_unregisterProcess(proc.pid)
		stderr = (stderr or "").strip()
		if proc.returncode != 0:
			return f"error: gitk exited with code {proc.returncode}\n{stderr}"
		return "gitk window closed by user." + (f"\n{stderr}" if stderr else "")

	@staticmethod
	def x_readFile(args: dict) -> str:
		path = str(args.get("path", "")).strip()
		if not path:
			return "error: empty path"
		try:
			offset = int(args.get("offset", 1))
			limit = int(args.get("limit", Settings.READ_FILE_DEFAULT_LIMIT))
		except (TypeError, ValueError):
			return "error: offset/limit must be integers"
		offset = max(offset, 1)
		limit = max(limit, 1)

		file, text = Tools.x_readText(path)
		if file is None:
			return text
		lines = Tools.x_splitLines(text)
		Tools.x_recordSeen(file, text.encode("utf-8"))

		total = len(lines)
		if total == 0:
			return f"ok: {path} is empty"
		if offset > total:
			return f"error: offset {offset} beyond end of file ({total} lines)"
		chunk = lines[offset - 1 : offset - 1 + limit]

		out = []
		for i, ln in enumerate(chunk, start=offset):
			if len(ln) > Settings.TOOL_READ_LINE_TRUNCATE:
				ln = ln[: Settings.TOOL_READ_LINE_TRUNCATE] + " ... (line truncated)"
			out.append(f"{i:5d}: {ln}")
		result = "\n".join(out)
		end = offset - 1 + len(chunk)
		if len(result) > Settings.TOOL_OUTPUT_MAX_CHARS:
			result = result[: Settings.TOOL_OUTPUT_MAX_CHARS] + "\n... (truncated)"
		if end < total:
			result += f"\n(lines {offset}-{end} of {total}; call again with offset={end + 1} for more)"
		return result

	@staticmethod
	def x_grep(args: dict) -> str:
		pattern = str(args.get("pattern", ""))
		if not pattern:
			return "error: empty pattern"
		flags = re.IGNORECASE if args.get("ignore_case") else 0
		try:
			rx = re.compile(pattern, flags)
		except re.error as exc:
			return f"error: bad regex: {exc}"
		root = pathlib.Path(str(args.get("path", ".")).strip() or ".")
		if not root.exists():
			return f"error: no such file or directory: {root}"
		include = str(args.get("include", "") or "")
		if root.is_file():
			files = [root]
		else:
			files = sorted(
				p
				for p in root.rglob(include or "*")
				if p.is_file()
				and not any(part in Settings.GREP_SKIP_DIRS for part in p.parts)
			)

		matches = []
		capped = False
		for p in files:
			try:
				text = p.read_bytes().decode("utf-8", errors="replace")
			except OSError:
				continue
			for lineno, line in enumerate(Tools.x_splitLines(text), 1):
				if rx.search(line):
					matches.append(f"{p}:{lineno}: {line.strip()[: Settings.TOOL_GREP_MAX_LINES]}")
					if len(matches) >= Settings.GREP_MAX_MATCHES:
						capped = True
						break
			if capped:
				break
		if not matches:
			return "(no matches)"
		result = "\n".join(matches)
		if capped:
			result += (
				f"\n(match cap of {Settings.GREP_MAX_MATCHES} reached; "
				f"narrow the pattern or use include)"
			)
		return result

	@staticmethod
	def x_editFile(args: dict) -> str:
		if args.get("operation") == "replace_text":
			return Tools.x_replaceText(args)
		path = str(args.get("path", "")).strip()
		op = args.get("operation", "")
		try:
			start = int(args.get("start"))
			end_arg = args.get("end")
			end = int(end_arg) if end_arg is not None else start
		except (TypeError, ValueError):
			return "error: start/end must be integers (1-based line numbers)"
		text = args.get("text")
		if text is None:
			text = ""
		if not path:
			return "error: empty path"
		if op not in Settings.EDIT_OPS:
			return f"error: unknown operation {op!r}"

		file, original = Tools.x_readText(path)
		if file is None:
			return original
		lines = Tools.x_splitLines(original)
		total = len(lines)

		refusal = Tools.x_crRefusal(path, original)
		if refusal:
			return refusal

		clamp_note = ""
		if op in ("delete", "replace"):
			if start < 1 or start > total:
				return (
					f"error: start line {start} out of range (file has {total} lines)"
				)
			if end < start:
				return f"error: end line {end} is before start line {start}"
			clamped = end > total
			if clamped:
				clamp_note = f"note: end line clamped from {end} to {total}"
				end = total
			mismatch = Tools.x_anchorMismatch(file, lines)
			if mismatch:
				return mismatch
			if op == "delete":
				del lines[start - 1 : end]
				echo_anchor, region = start - 1, (start, start - 1)
			else:
				replacement = Tools.x_splitLines(text)
				lines[start - 1 : end] = replacement
				echo_anchor = start - 1
				region = (start - 1, start - 2 + max(len(replacement), 1))
			touched = (start, end)
		else:
			if start < 0 or start > total:
				return f"error: start line {start} out of range (0..{total} for insert)"
			if start >= 1:
				mismatch = Tools.x_anchorMismatch(file, lines)
				if mismatch:
					return mismatch
			inserted = Tools.x_splitLines(text)
			anchor = max(start - 1, 0) if op == "insert_before" else start
			lines[anchor:anchor] = inserted
			echo_anchor = anchor
			region = (anchor, anchor + max(len(inserted), 1) - 1)
			touched = (start, start)

		had_newline = original.endswith("\n")
		trailing = had_newline or not original
		content = "\n".join(lines) + ("\n" if lines and trailing else "")
		if content == original:
			msg = "error: edit produced no change (nothing written)"
			return msg
		err = Tools.x_writeSeen(file, content)
		if err:
			return err
		parts = [clamp_note] if clamp_note else []
		parts.append(
			f"ok: {op} applied to lines {touched[0]}-{touched[1]}; "
			f"file now has {len(lines)} lines"
		)
		parts.append(Tools.x_editEcho(lines, echo_anchor, region))
		return "\n".join(parts)

	@staticmethod
	def x_replaceVerifyAnchor(path: str) -> tuple[pathlib.Path | None, list[str] | None, str, str | None]:
		file, original = Tools.x_readText(path)
		if file is None:
			return None, None, "", original
		refusal = Tools.x_crRefusal(path, original)
		if refusal:
			return None, None, "", refusal
		lines = Tools.x_splitLines(original)
		mismatch = Tools.x_anchorMismatch(file, lines)
		if mismatch:
			return None, None, "", mismatch
		return file, lines, original, None

	@staticmethod
	def x_replaceLocateRange(
		ctx: ReplaceLocateContext,
	) -> tuple[ReplaceRange | None, str | None]:
		lines, old, path = ctx.lines, ctx.old, ctx.path
		start, end = ctx.start_end
		total = len(lines)
		if start < 1 or end < start:
			return (
				None,
				(
					f"error: range {start}..{end} invalid (file has {total} "
					f"lines); re-read the file and retry"
				),
			)
		clamped = min(end, total)
		section = "\n".join(lines[start - 1 : clamped])
		count = section.count(old)
		shift_note = ""
		if count == 0:
			body = "\n".join(lines)
			base = start - 1
			where = -1
			near = 0
			idx = body.find(old)
			while idx >= 0:
				distance = abs(body.count("\n", 0, idx) - base)
				if where < 0 or distance < near:
					where = idx
					near = distance
				idx = body.find(old, idx + 1)
			if where < 0:
				return (
					None,
					(
						f"error: 'old' text not found within lines {start}..{clamped} "
						f"of {path}, or anywhere in it; your snippet is wrong "
						f"-- re-read the file. Lines {start}..{clamped}:\n"
						f"{section[: Settings.EDIT_EXPECT_CAP]}"
					),
				)
			breaks = old.count("\n")
			found = body.count("\n", 0, where) + 1
			shift_note = (
				f"note: 'old' was not in lines {start}..{clamped} of {path}; "
				f"applied at the closest match, lines {found}..{found + breaks} "
				f"(off by {found - start}) -- your line numbers were stale, "
				f"re-read before the next edit"
			)
			start = found
			clamped = min(found + breaks, total)
			section = "\n".join(lines[start - 1 : clamped])
			count = section.count(old)
		if count > 1:
			return (
				None,
				(
					f"error: 'old' matches {count} times within lines "
					f"{start}..{clamped}; include a longer snippet to make it "
					f"unique within the range"
				),
			)
		return ReplaceRange(start, clamped, section, shift_note), None

	@staticmethod
	def x_replaceApply(ctx: ReplaceApplyContext) -> str:
		replaced = ctx.range_info.section.replace(ctx.old, ctx.new, 1)
		new_lines = Tools.x_splitLines(replaced)
		ctx.lines[ctx.range_info.start - 1 : ctx.range_info.clamped] = new_lines
		content = "\n".join(ctx.lines) + ("\n" if ctx.original.endswith("\n") else "")
		err = Tools.x_writeSeen(ctx.file, content)
		if err:
			return err
		region_end = ctx.range_info.start - 1 + len(new_lines)
		parts = []
		if ctx.range_info.shift_note:
			parts.append(ctx.range_info.shift_note)
		parts.append(
			f"ok: replace_text applied to lines {ctx.range_info.start}..{ctx.range_info.clamped} "
			f"of {ctx.path}; file now has {len(ctx.lines)} lines"
		)
		parts.append(Tools.x_editEcho(ctx.lines, ctx.range_info.start - 1, (ctx.range_info.start, region_end)))
		return "\n".join(parts)

	@staticmethod
	def x_replaceText(args: dict) -> str:
		path = str(args.get("path", "")).strip()
		if not path:
			return "error: empty path"
		old = args.get("old")
		if old is None or str(old) == "":
			return (
				"error: 'old' is required for replace_text; give the text "
				"you expect to find within lines start..end"
			)
		old = str(old)
		new = args.get("new")
		if new is None:
			new = ""
		new = str(new)
		if old == new:
			return "error: 'old' and 'new' are identical (nothing to change)"
		try:
			start = int(args.get("start"))
			end_arg = args.get("end")
			end = int(end_arg) if end_arg is not None else start
		except (TypeError, ValueError):
			return "error: start/end must be integers (1-based line numbers)"

		file, lines, original, err = Tools.x_replaceVerifyAnchor(path)
		if err:
			return err

		range_info, range_err = Tools.x_replaceLocateRange(
			ReplaceLocateContext(lines=lines, old=old, start_end=(start, end), path=path)
		)
		if range_err:
			return range_err

		return Tools.x_replaceApply(
			ReplaceApplyContext(
				file=file,
				original=original,
				lines=lines,
				range_info=range_info,
				old=old,
				new=new,
				path=path,
			)
		)

	@staticmethod
	def x_writeFile(args: dict) -> str:
		path = str(args.get("path", "")).strip()
		if not path:
			return "error: empty path"
		content = args.get("content")
		if content is None:
			content = ""
		content = str(content)
		file = pathlib.Path(path)
		if not file.parent.exists():
			return f"error: directory does not exist: {file.parent}"
		warning = ""
		if file.exists():
			file2, existing = Tools.x_readText(path)
			if file2 is None:
				return existing
			if existing != content:
				seen = Tools.x_seenDigest(file)
				if seen is None:
					warning = (
						f"warning: {path} existed and has not been read this "
						f"session; overwriting it blind"
					)
				elif seen != existing:
					warning = (
						f"warning: {path} changed since it was last read; "
						f"the overwrite replaces that newer content"
					)
		err = Tools.x_writeSeen(file, content)
		if err:
			return err
		count = len(Tools.x_splitLines(content))
		head = f"{warning}\n" if warning else ""
		return f"{head}ok: wrote {count} lines to {path}"

	@staticmethod
	def x_viewImage(args: dict):
		if not Tools.vision_supported:
			return Settings.IMAGE_UNAVAILABLE_RESULT
		try:
			from PIL import Image
		except ImportError:
			return "error: Pillow is not installed (run install/install.sh)"
		path = str(args.get("path", "")).strip()
		if not path:
			return "error: empty path"
		file = pathlib.Path(path)
		if not file.is_file():
			return f"error: file not found: {path}"
		if file.suffix.lower() not in Settings.IMAGE_EXTENSIONS:
			exts = ", ".join(sorted(Settings.IMAGE_EXTENSIONS))
			return f"error: not a supported image (want one of {exts}): {path}"
		try:
			img = Image.open(file)
			img.convert("RGB")
		except OSError as exc:
			return f"error: cannot open image {path}: {exc}"
		width, height = img.size
		if width * height > Settings.IMAGE_MAX_PIXELS:
			scale = (Settings.IMAGE_MAX_PIXELS / (width * height)) ** 0.5
			img = img.convert("RGB").resize(
				(max(1, round(width * scale)), max(1, round(height * scale))),
				Image.LANCZOS,
			)
		else:
			img = img.convert("RGB")
		buffer = io.BytesIO()
		img.save(buffer, format="JPEG", quality=Settings.IMAGE_JPEG_QUALITY)
		encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
		return (
			"image",
			str(file),
			f"data:image/jpeg;base64,{encoded}",
		)

	@staticmethod
	def x_tabifyText(lines: list[str], width: int) -> tuple[list[str], int]:
		out = []
		changed = 0
		for line in lines:
			stripped = line.lstrip(" ")
			n_spaces = len(line) - len(stripped)
			if stripped and n_spaces:
				tabs, rem = divmod(n_spaces, width)
				indent = "\t" * tabs + " " * rem
				if indent != line[:n_spaces]:
					out.append(indent + stripped)
					changed += 1
					continue
			out.append(line)
		return out, changed

	@staticmethod
	def x_tabifyFile(args: dict) -> str:
		path = str(args.get("path", "")).strip()
		if not path:
			return "error: empty path"
		try:
			width = int(args.get("width", Settings.TABIFY_DEFAULT_WIDTH))
		except (TypeError, ValueError):
			return "error: width must be an integer"
		if width < Settings.TABIFY_MIN_WIDTH or width > Settings.TABIFY_MAX_WIDTH:
			return (
				f"error: width must be "
				f"{Settings.TABIFY_MIN_WIDTH}..{Settings.TABIFY_MAX_WIDTH}"
			)

		file, original = Tools.x_readText(path)
		if file is None:
			return original
		lines = Tools.x_splitLines(original)

		if "\t" in original:
			return (
				f"error: {path} already contains tab characters; "
				f"refusing to convert (mixed indentation is worse than "
				f"either style). Convert by hand if you really mean it."
			)
		new_lines, changed = Tools.x_tabifyText(lines, width)
		if not changed:
			return f"ok: {path} has no convertible indentation (no change)"

		had_newline = original.endswith("\n")
		content = "\n".join(new_lines) + ("\n" if lines and had_newline else "")
		err = Tools.x_writeSeen(file, content)
		if err:
			return err
		return (
			f"ok: tabified {path} at width {width}: {changed} of "
			f"{len(lines)} lines reindented; line numbers unchanged. "
			f"Re-read before editing."
		)

	@staticmethod
	def isImageResult(result) -> bool:
		return isinstance(result, tuple) and len(result) == 3 and result[0] == "image"

	@staticmethod
	def x_checkSafety(name: str, args: dict, safety_evaluator=None) -> str | None:
		if not Settings.SAFETY_MODE:
			return None
		if name in Settings.READ_ONLY_TOOLS:
			return None
		if name != "run_shell_command":
			return f"error: tool {name!r} refused: safety mode is enabled (read-only planning mode)"
		cmd = str(args.get("command", "") if isinstance(args, dict) else "")
		if safety_evaluator is not None:
			try:
				is_safe, explanation = safety_evaluator(cmd)
			except Exception as exc:
				is_safe, explanation = False, f"evaluator exception: {exc}"
		else:
			is_safe, explanation = False, "no safety evaluator available"
		if not is_safe:
			return f"error: shell command refused by safety evaluator: {explanation}"
		return None

	@staticmethod
	def dispatch(name: str, args: dict, safety_evaluator=None):
		safety_err = Tools.x_checkSafety(name, args, safety_evaluator)
		if safety_err:
			return safety_err
		handler_name = Settings.TOOL_HANDLERS.get(name)
		if handler_name is None:
			return f"error: unknown tool {name!r}"
		try:
			return getattr(Tools, handler_name)(args)
		except Exception as exc:
			return f"error: {exc}"
