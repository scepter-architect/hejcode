"""Tests for hejcode.tools (and the tool-call plumbing in ChatClient).

Focus: edit_file fortification -- anchors, staleness guards, batch
rejection, echo-back -- plus read_file/grep/write_file coverage. Run
from the project root:

    .venv/bin/python -m pytest tests -q
"""

import pytest
from conftest import (
	_delta,
	_tc_delta,
	make_client,
)
from conftest import (
	thinking_stream as _thinking_stream,
)

from hejcode.chatlog import ChatLog
from hejcode.client import RoundState, StreamRoundContext, ToolRunContext
from hejcode.settings import Settings
from hejcode.tools import Tools


def edit(path, **kw):
	"""Dispatch an edit_file call; returns the result string."""
	args = {"path": str(path)}
	args.update(kw)
	return Tools.dispatch("edit_file", args)


def read(path, **kw):
	args = {"path": str(path)}
	args.update(kw)
	return Tools.dispatch("read_file", args)


def write(path, content):
	return Tools.dispatch("write_file", {"path": str(path), "content": content})


@pytest.fixture
def file(tmp_path):
	path = tmp_path / "code.py"
	path.write_text("one\ntwo\nthree\nfour\nfive\n")
	return path


# --- edit_file: the four operations ----------------------------------------


class TestEditOps:
	def test_replace_single(self, file):
		read(file)
		result = edit(file, operation="replace", start=2, text="TWO")
		assert result.startswith("ok:")
		assert file.read_text() == "one\nTWO\nthree\nfour\nfive\n"

	def test_replace_range(self, file):
		read(file)
		result = edit(file, operation="replace", start=2, end=3, text="x\ny")
		assert result.startswith("ok:")
		assert file.read_text() == "one\nx\ny\nfour\nfive\n"

	def test_delete_range(self, file):
		read(file)
		result = edit(file, operation="delete", start=1, end=2)
		assert result.startswith("ok:")
		assert file.read_text() == "three\nfour\nfive\n"

	def test_insert_before(self, file):
		read(file)
		edit(file, operation="insert_before", start=3, text="inserted")
		assert file.read_text() == "one\ntwo\ninserted\nthree\nfour\nfive\n"

	def test_insert_after(self, file):
		read(file)
		edit(file, operation="insert_after", start=5, text="six")
		assert file.read_text() == "one\ntwo\nthree\nfour\nfive\nsix\n"

	def test_insert_prepend_start_zero(self, file):
		read(file)
		edit(file, operation="insert_before", start=0, text="zero")
		assert file.read_text().startswith("zero\none\n")

	def test_insert_append_at_eof(self, file):
		read(file)
		edit(file, operation="insert_after", start=5, text="six\nseven")
		assert file.read_text().endswith("five\nsix\nseven\n")




# --- edit_file: replace_text -------------------------------------------------


class TestReplaceText:
	def test_basic_replace(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=2, end=2, old="two", new="TWO")
		assert result.startswith("ok:")
		assert file.read_text() == "one\nTWO\nthree\nfour\nfive\n"

	def test_partial_snippet_within_range(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=3, end=4, old="hre", new="HRE")
		assert result.startswith("ok:")
		assert "tHREe" in file.read_text()

	def test_echo_shows_result(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=2, end=2, old="two", new="TWO")
		assert "2: TWO" in result

	def test_miss_is_refused_with_section(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=2, end=2, old="NOPE")
		assert "not found within lines 2..2" in result
		assert "two" in result  # section shown for orientation
		assert file.read_text() == "one\ntwo\nthree\nfour\nfive\n"

	def test_ambiguous_within_range_is_refused(self, file):
		read(file)
		edit(file, operation="insert_before", start=3, text="two")
		result = edit(file, operation="replace_text", start=2, end=4, old="two")
		assert "matches 2 times" in result
		assert file.read_text().count("two\n") == 2

	def test_same_text_outside_range_not_touched(self, file):
		read(file)
		# 'two' also matches line 2, but the range pins the edit to line 4
		edit(file, operation="replace_text", start=4, end=4, old="four", new="FOUR")
		assert file.read_text() == "one\ntwo\nthree\nFOUR\nfive\n"

	def test_missing_old(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=1, end=1)
		assert "'old' is required" in result

	def test_old_equals_new(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=1, end=1, old="one", new="one")
		assert "identical" in result

	def test_invalid_range(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=99, end=1, old="one")
		assert "invalid" in result

	def test_unread_file_refused(self, file):
		result = edit(file, operation="replace_text", start=1, end=1, old="one", new="ONE")
		assert "has not been read" in result

	def test_stale_lines_refused(self, file):
		read(file)
		file.write_text("one\nTWO\nthree\nfour\nfive\n")  # external change
		result = edit(file, operation="replace_text", start=2, end=2, old="two", new="2")
		assert "changed since" in result

	def test_sequential_replace_text_ok(self, file):
		read(file)
		assert edit(file, operation="replace_text", start=2, end=2, old="two", new="2").startswith("ok:")
		assert edit(file, operation="replace_text", start=4, end=4, old="four", new="4").startswith("ok:")
		assert file.read_text() == "one\n2\nthree\n4\nfive\n"

	def test_multiline_old_and_new(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=2, end=3, old="two\nthree", new="2\n3\nextra")
		assert result.startswith("ok:")
		assert file.read_text() == "one\n2\n3\nextra\nfour\nfive\n"

	def test_new_empty_deletes(self, file):
		read(file)
		edit(file, operation="replace_text", start=2, end=3, old="two\nthree", new="three")
		assert file.read_text() == "one\nthree\nfour\nfive\n"

	def test_stale_line_numbers_rescued_to_closest_match(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=1, end=1, old="four", new="FOUR")
		assert result.startswith("note:")
		assert "lines 4..4" in result
		assert "off by 3" in result
		assert file.read_text() == "one\ntwo\nthree\nFOUR\nfive\n"

	def test_stale_multiline_rescued_to_closest_match(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=1, end=2, old="three\nfour", new="3\n4")
		assert "lines 3..4" in result
		assert "off by 2" in result
		assert file.read_text() == "one\ntwo\n3\n4\nfive\n"

	def test_stale_past_eof_rescued(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=99, end=99, old="five", new="FIVE")
		assert "lines 5..5" in result
		assert file.read_text() == "one\ntwo\nthree\nfour\nFIVE\n"

	def test_closest_occurrence_wins_near_claimed_line(self, file):
		read(file)
		edit(file, operation="insert_after", start=4, text="two")
		result = edit(file, operation="replace_text", start=6, end=6, old="two", new="TWO")
		assert "lines 5..5" in result
		assert "off by -1" in result
		assert file.read_text() == "one\ntwo\nthree\nfour\nTWO\nfive\n"

	def test_closest_occurrence_wins_toward_top(self, file):
		read(file)
		edit(file, operation="insert_after", start=4, text="two")
		result = edit(file, operation="replace_text", start=1, end=1, old="two", new="TWO")
		assert "lines 2..2" in result
		assert file.read_text() == "one\nTWO\nthree\nfour\ntwo\nfive\n"

	def test_miss_anywhere_still_refused(self, file):
		read(file)
		result = edit(file, operation="replace_text", start=1, end=1, old="NOPE", new="x")
		assert "or anywhere in it" in result
		assert file.read_text() == "one\ntwo\nthree\nfour\nfive\n"


	def test_schema_lists_replace_text(self):
		schema = next(
			t for t in Settings.TOOL_SCHEMAS
			if t["function"]["name"] == "edit_file"
		)
		assert "replace_text" in schema["function"]["parameters"]["properties"]["operation"]["enum"]


class TestEditErrors:
	def test_empty_path(self):
		assert "error" in Tools.dispatch("edit_file", {"operation": "delete", "start": 1})

	def test_unknown_operation(self, file):
		assert "unknown operation" in edit(file, operation="shred", start=1)

	def test_start_out_of_range(self, file):
		result = edit(file, operation="delete", start=99)
		assert "out of range" in result

	def test_end_before_start(self, file):
		result = edit(file, operation="delete", start=3, end=1)
		assert "before start" in result

	def test_insert_out_of_range(self, file):
		result = edit(file, operation="insert_after", start=99)
		assert "out of range" in result

	def test_non_integer_start(self, file):
		result = edit(file, operation="delete", start="two")
		assert "must be integers" in result

	def test_file_not_found(self, tmp_path):
		result = edit(tmp_path / "missing.py", operation="delete", start=1)
		assert "file not found" in result


# --- edit_file: fortification behaviors --------------------------------------


class TestEditFortification:
	def test_trailing_newline_preserved(self, tmp_path):
		path = tmp_path / "no_nl.py"
		path.write_text("a\nb")  # no trailing newline
		read(path)
		edit(path, operation="replace", start=1, text="A")
		assert path.read_text() == "A\nb"  # still none

	def test_trailing_newline_kept_when_present(self, file):
		read(file)
		edit(file, operation="delete", start=5)
		assert file.read_text() == "one\ntwo\nthree\nfour\n"

	def test_noop_edit_rejected(self, file):
		read(file)
		result = edit(file, operation="replace", start=2, text="two")
		assert "no change" in result
		assert file.read_text() == "one\ntwo\nthree\nfour\nfive\n"

	def test_end_clamped_and_reported(self, file):
		read(file)
		result = edit(file, operation="delete", start=4, end=99)
		assert "clamped" in result
		assert file.read_text() == "one\ntwo\nthree\n"

	def test_anchor_matches_last_seen(self, file):
		read(file)
		result = edit(file, operation="replace", start=2, end=3, text="X")
		assert result.startswith("ok:")
		assert file.read_text() == "one\nX\nfour\nfive\n"

	def test_anchor_mismatch_is_fatal(self, file):
		read(file)
		file.write_text("one\nTWO\nthree\nfour\nfive\n")
		result = edit(file, operation="replace", start=2, end=3, text="X")
		assert result.startswith("error:")
		assert "changed since" in result
		assert "TWO" in result and "three" in result  # actual content shown
		assert file.read_text() == "one\nTWO\nthree\nfour\nfive\n"  # untouched

	def test_anchor_mismatch_after_external_change_reread_fixes(self, file):
		read(file)
		file.write_text("one\nTWO\nthree\nfour\nfive\n")
		assert edit(file, operation="replace", start=2, end=3, text="X").startswith("error:")
		read(file)
		result = edit(file, operation="replace", start=2, end=3, text="X")
		assert result.startswith("ok:")
		assert file.read_text() == "one\nX\nfour\nfive\n"

	def test_anchor_insert_before_checks_anchor_line(self, file):
		read(file)
		result = edit(file, operation="insert_before", start=3, text="new")
		assert result.startswith("ok:")
		assert file.read_text() == "one\ntwo\nnew\nthree\nfour\nfive\n"

	def test_anchor_insert_after_stale_is_fatal(self, file):
		read(file)
		file.write_text("one\ntwo\nCHANGED\nfour\nfive\n")
		result = edit(file, operation="insert_after", start=3, text="new")
		assert result.startswith("error:")
		assert file.read_text() == "one\ntwo\nCHANGED\nfour\nfive\n"

	def test_anchor_start_zero_no_check(self, file):
		read(file)
		result = edit(file, operation="insert_before", start=0, text="new")
		assert result.startswith("ok:")
		assert file.read_text().startswith("new\none\n")

	def test_echo_back_shows_post_edit_context(self, file):
		read(file)
		result = edit(file, operation="replace", start=3, text="THREE\n3.5")
		assert "> 3: THREE" in result
		assert "> 4: 3.5" in result
		assert "2: two" in result
		assert "5: four" in result

	def test_unread_file_is_refused(self, tmp_path):
		path = tmp_path / "fresh.py"
		path.write_text("a\nb\n")
		result = edit(path, operation="replace", start=1, text="A")
		assert result.startswith("error:")
		assert "not been read" in result
		assert path.read_text() == "a\nb\n"

	def test_changed_since_read_is_fatal(self, file):
		read(file)
		file.write_text("totally\ndifferent\n")
		result = edit(file, operation="replace", start=1, text="x")
		assert result.startswith("error:")
		assert "changed since" in result
		assert file.read_text() == "totally\ndifferent\n"

	def test_read_clears_staleness(self, file):
		read(file)
		file.write_text("totally\ndifferent\n")
		read(file)
		result = edit(file, operation="replace", start=1, text="x")
		assert result.startswith("ok:")

	def test_sequential_edits_do_not_refuse(self, file):
		read(file)
		edit(file, operation="replace", start=1, text="ONE")
		result = edit(file, operation="replace", start=2, text="TWO")
		assert result.startswith("ok:")
		assert file.read_text() == "ONE\nTWO\nthree\nfour\nfive\n"


# --- edit_file / write_file: batch rejection ---------------------------------


class TestBatchRejection:
	def tc(self, name, **args):
		return {"id": "t", "name": name, "arguments": ""}, args

	def test_same_path_twice_rejected(self, tmp_path):
		path = str(tmp_path / "f.py")
		calls = [
			self.tc("edit_file", path=path, operation="replace", start=1, text="A"),
			self.tc("edit_file", path=path, operation="replace", start=1, text="B"),
		]
		allowed, rejected = Tools.rejectBatchEdits(calls)
		assert len(allowed) == 1
		assert len(rejected) == 1
		assert "stale" in rejected[0][1]

	def test_same_path_edit_then_write_rejected(self, tmp_path):
		path = str(tmp_path / "f.py")
		calls = [
			self.tc("edit_file", path=path, operation="replace", start=1, text="A"),
			self.tc("write_file", path=path, content="clobber"),
		]
		allowed, rejected = Tools.rejectBatchEdits(calls)
		assert len(allowed) == 1 and len(rejected) == 1

	def test_same_path_twice_no_path_error(self):
        # both calls missing 'path': nothing to collide on, both allowed
		calls = [
			self.tc("edit_file", operation="replace", start=1, text="A"),
			self.tc("edit_file", operation="replace", start=1, text="B"),
		]
		allowed, rejected = Tools.rejectBatchEdits(calls)
		assert len(allowed) == 2 and not rejected

	def test_different_paths_allowed(self, tmp_path):
		a, b = tmp_path / "a.py", tmp_path / "b.py"
		a.write_text("x\n")
		b.write_text("y\n")
		calls = [
			self.tc("edit_file", path=str(a), operation="replace", start=1, text="A"),
			self.tc("edit_file", path=str(b), operation="replace", start=1, text="B"),
		]
		allowed, rejected = Tools.rejectBatchEdits(calls)
		assert len(allowed) == 2 and not rejected

	def test_non_edit_tools_ignored(self):
		calls = [
			self.tc("read_file", path="x"),
			self.tc("read_file", path="x"),
		]
		allowed, rejected = Tools.rejectBatchEdits(calls)
		assert len(allowed) == 2 and not rejected


# --- line splitting: '\n' is the only line boundary ----------------------------


class TestLineSplitting:
	"""Regression tests for the splitlines() corruption bug: Python's
	str.splitlines() also breaks on \r, \v, \f (form feed), \x1c-\x1e,
	\x85, \u2028 and \u2029, so a file containing one of those got a line
	numbering no other tool agreed with, and edit_file's rejoin with '\n'
	silently rewrote the boundary bytes (losing unrelated lines). The tool
	layer now splits on '\n' only (Tools.x_splitLines): numbering matches
	grep/wc -l/sed and file content is never rewritten."""

	def test_helper_matches_plain_newline_splitting(self):
		assert Tools.x_splitLines("") == []
		assert Tools.x_splitLines("\n") == [""]
		assert Tools.x_splitLines("a\n") == ["a"]
		assert Tools.x_splitLines("a\n\n") == ["a", ""]
		assert Tools.x_splitLines("one\ntwo") == ["one", "two"]

	def test_helper_keeps_other_control_chars_as_content(self):
		assert Tools.x_splitLines("a\x0cb\nc") == ["a\x0cb", "c"]
		assert Tools.x_splitLines("a\r\nb\r\n") == ["a\r", "b\r"]

	def test_formfeed_does_not_add_lines(self, tmp_path):
		path = tmp_path / "ff.py"
		path.write_bytes(b"x = 1\n\x0c\ny = 2\nz = 3\n")
		result = read(path)
		assert "    4: z = 3" in result and "    5:" not in result

	def test_edit_elsewhere_keeps_formfeed_intact(self, tmp_path):
		path = tmp_path / "ff.py"
		path.write_bytes(b"x = 1\n\x0c\ny = 2\nz = 3\n")
		read(path)
		result = edit(path, operation="replace", start=4, text="z = 9")
		assert result.startswith("ok:")
		assert path.read_bytes() == b"x = 1\n\x0c\ny = 2\nz = 9\n"

	def test_crlf_file_is_refused(self, tmp_path):
		path = tmp_path / "crlf.txt"
		path.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")
		read(path)
		result = edit(path, operation="replace", start=2, text="X")
		assert result.startswith("error:")
		assert "CR line endings" in result
		assert path.read_bytes() == b"alpha\r\nbeta\r\ngamma\r\n"

	def test_cr_only_file_is_refused(self, tmp_path):
		path = tmp_path / "cr.txt"
		path.write_bytes(b"alpha\rbeta\rgamma\r")
		read(path)
		result = edit(path, operation="replace", start=1, text="X")
		assert result.startswith("error:")
		assert path.read_bytes() == b"alpha\rbeta\rgamma\r"

	def test_u2028_is_content_not_a_boundary(self, tmp_path):
		path = tmp_path / "lit.js"
		raw = '{"text": "a\u2028b"}\nc = 1\n'.encode("utf-8")
		path.write_bytes(raw)
		result = read(path)
		assert "    2: c = 1" in result and "    3:" not in result
		edit_result = edit(path, operation="replace", start=2, text="c = 2")
		assert edit_result.startswith("ok:")
		assert path.read_bytes() == b'{"text": "a\xe2\x80\xa8b"}\nc = 2\n'

	def test_grep_numbering_matches_edits(self, tmp_path):
		root = tmp_path / "src"
		root.mkdir()
		(root / "f.py").write_bytes(b"a\x0cb\nc\n")
		result = Tools.dispatch("grep", {"pattern": "b", "path": str(root)})
		assert ":1:" in result and ":2:" not in result

	def test_write_file_line_count_ignores_formfeed(self, tmp_path):
		path = tmp_path / "count.py"
		result = write(path, "a\x0cb\nc\n")
		assert "wrote 2 lines" in result


# --- write_file ---------------------------------------------------------------


class TestWriteFile:
	def test_create_new(self, tmp_path):
		path = tmp_path / "new.py"
		result = write(path, "hello\nworld\n")
		assert result.startswith("ok:")
		assert path.read_text() == "hello\nworld\n"

	def test_overwrite_existing(self, file):
		read(file)
		result = write(file, "clobbered\n")
		assert result.startswith("ok:")
		assert file.read_text() == "clobbered\n"

	def test_overwrite_unread_warns(self, file):
		result = write(file, "clobbered\n")
		assert "not been read" in result

	def test_overwrite_after_read_no_warning(self, file):
		read(file)
		result = write(file, "clobbered\n")
		assert "not been read" not in result

	def test_empty_path(self):
		assert "error" in Tools.dispatch("write_file", {"content": "x"})

	def test_missing_directory(self, tmp_path):
		result = write(tmp_path / "no" / "such" / "dir.py", "x")
		assert "error" in result

	def test_written_file_has_no_staleness_on_edit(self, tmp_path):
		path = tmp_path / "seq.py"
		write(path, "a\nb\n")
		result = edit(path, operation="replace", start=1, text="A")
		assert "not been read" not in result and "changed since" not in result


# --- read_file -----------------------------------------------------------------


class TestReadFile:
	def test_numbered_lines(self, file):
		result = read(file)
		assert "1: one" in result
		assert "5: five" in result

	def test_offset_paging(self, file):
		result = read(file, offset=3, limit=2)
		assert "3: three" in result
		assert "4: four" in result
		assert "five" not in result

	def test_offset_beyond_end(self, file):
		assert "beyond end" in read(file, offset=99)

	def test_not_found(self, tmp_path):
		assert "file not found" in read(tmp_path / "nope.py")

	def test_directory(self, tmp_path):
		assert "not a file" in read(tmp_path)

	def test_empty_file(self, tmp_path):
		path = tmp_path / "empty.py"
		path.write_text("")
		assert "empty" in read(path)

	def test_long_line_truncated(self, tmp_path):
		path = tmp_path / "long.py"
		path.write_text("x" * 3000 + "\n")
		result = read(path)
		assert "(line truncated)" in result


# --- grep -----------------------------------------------------------------------


class TestGrep:
	def test_basic_match(self, tmp_path):
		path = tmp_path / "f.py"
		path.write_text("alpha\nbeta\n")
		result = Tools.dispatch("grep", {"pattern": "bet", "path": str(path)})
		assert "beta" in result

	def test_no_matches(self, tmp_path):
		path = tmp_path / "f.py"
		path.write_text("alpha\n")
		assert "(no matches)" in Tools.dispatch(
			"grep", {"pattern": "zzz", "path": str(path)}
		)

	def test_bad_regex(self, tmp_path):
		assert "bad regex" in Tools.dispatch(
			"grep", {"pattern": "([", "path": str(tmp_path)}
		)

	def test_include_filter(self, tmp_path):
		(tmp_path / "a.py").write_text("mark\n")
		(tmp_path / "b.txt").write_text("mark\n")
		result = Tools.dispatch(
			"grep", {"pattern": "mark", "path": str(tmp_path), "include": "*.txt"}
		)
		assert "b.txt" in result and "a.py" not in result


# --- schema / registry wiring ----------------------------------------------------


class TestRegistry:
	def test_all_handlers_exist(self):
		for name, handler in Settings.TOOL_HANDLERS.items():
			assert hasattr(Tools, handler), f"{name} -> {handler} missing"
			schemas = {
				s["function"]["name"] for s in Settings.TOOL_SCHEMAS
			}
			assert name in schemas, f"{name} has no schema"

	def test_write_file_schema_declared(self):
		schemas = {s["function"]["name"] for s in Settings.TOOL_SCHEMAS}
		assert "write_file" in schemas

	def test_edit_file_schema_has_no_expect(self):
		for s in Settings.TOOL_SCHEMAS:
			if s["function"]["name"] == "edit_file":
				props = s["function"]["parameters"]["properties"]
				assert "expect" not in props
				assert "path" in props and "operation" in props

	def test_tool_specs_match_derived_registries(self):
		names = [s.name for s in Settings.TOOL_SPECS]
		assert names == [s["function"]["name"] for s in Settings.TOOL_SCHEMAS]
		assert set(names) == set(Settings.TOOL_HANDLERS.keys())
		for spec in Settings.TOOL_SPECS:
			assert Settings.TOOL_HANDLERS[spec.name] == spec.handler
			assert (spec.name in Settings.MUTATING_TOOLS) == spec.mutating
			assert (spec.name in Settings.READ_ONLY_TOOLS) == spec.read_only

# --- tabify_file ------------------------------------------------------------


class TestTabifyText:
	def test_levels_convert(self):
		out, changed = Tools.x_tabifyText(
			["def f():", "    if x:", "        return 1", ""], 4
		)
		assert out == ["def f():", "\tif x:", "\t\treturn 1", ""]
		assert changed == 2

	def test_remainder_keeps_alignment(self):
		out, changed = Tools.x_tabifyText(["ab", "  x", "   y", "     z"], 4)
        # under one level of spaces stays spaces; 5 = 1 tab + 1 space
		assert out == ["ab", "  x", "   y", "\t z"]
		assert changed == 1

	def test_content_after_indent_untouched(self):
		out, _ = Tools.x_tabifyText(["    s = \"a\tb\"    # mid-line"], 4)
		assert out == ["\ts = \"a\tb\"    # mid-line"]

	def test_blank_lines_untouched(self):
		out, changed = Tools.x_tabifyText(["    ", "", "   "], 4)
		assert out == ["    ", "", "   "]
		assert changed == 0


class TestTabifyFile:
	def test_converts_preserving_line_numbers(self, tmp_path):
		path = tmp_path / "code.py"
		path.write_text("def f():\n    return 1\n\n    # aligned comment\n")
		read(path)
		result = Tools.dispatch("tabify_file", {"path": str(path)})
		assert result.startswith("ok: tabified")
		assert path.read_bytes() == b"def f():\n\treturn 1\n\n\t# aligned comment\n"

	def test_refuses_file_with_tabs(self, tmp_path):
		path = tmp_path / "b.py"
		path.write_text("def f():\n\treturn 1\n")
		result = Tools.dispatch("tabify_file", {"path": str(path)})
		assert result.startswith("error:")
		assert path.read_text() == "def f():\n\treturn 1\n"

	def test_no_convertible_indentation(self, tmp_path):
		path = tmp_path / "c.py"
		path.write_text("one\ntwo\n")
		result = Tools.dispatch("tabify_file", {"path": str(path)})
		assert "no change" in result

	def test_width_argument(self, tmp_path):
		path = tmp_path / "d.py"
		path.write_text("if a:\n        x = 1\n")
		result = Tools.dispatch("tabify_file", {"path": str(path), "width": 8})
		assert result.startswith("ok: tabified")
		assert path.read_text() == "if a:\n\tx = 1\n"

	def test_width_validation(self, tmp_path):
		path = tmp_path / "e.py"
		path.write_text("a\n")
		for bad in ("x", 1, 9):
			result = Tools.dispatch(
				"tabify_file", {"path": str(path), "width": bad}
			)
			assert result.startswith("error:")

	def test_edit_after_tabify_is_not_stale(self, tmp_path):
		path = tmp_path / "f.py"
		path.write_text("def f():\n    return 1\n")
		Tools.dispatch("tabify_file", {"path": str(path)})
		result = edit(path, operation="replace", start=2, text="\treturn 2")
		assert result.startswith("ok:"), result
		assert "warning" not in result

	def test_missing_file(self):
		result = Tools.dispatch("tabify_file", {"path": "does/not/exist.py"})
		assert result.startswith("error: file not found:")



# --- ChatClient tool-call plumbing ------------------------------------------------


class TestPrepareToolCalls:
	def test_malformed_json_flagged(self, quiet_logging):
		client, chat = make_client()
		tc = {"id": "t1", "name": "edit_file", "arguments": '{"path": "x.py", op'}
		calls = client.x_settleToolCalls(chat, RoundState(tool_calls=[tc]))
		assert calls[0][1] == {}
		assert "arg_error" in tc
		# the history turn never carries the invalid string: servers
		# re-parse tool_calls in every later request, so invalid JSON
		# there rejects the whole conversation before any generation
		stored = chat.messages[-1]["tool_calls"][0]["function"]
		assert stored["arguments"] == "{}"

	def test_good_json_unflagged(self, quiet_logging):
		client, chat = make_client()
		tc = {"id": "t1", "name": "edit_file", "arguments": '{"start": 1}'}
		calls = client.x_settleToolCalls(chat, RoundState(tool_calls=[tc]))
		assert calls[0][1] == {"start": 1}
		assert "arg_error" not in tc
		stored = chat.messages[-1]["tool_calls"][0]["function"]
		assert stored["arguments"] == '{"start": 1}'

	def test_log_snippet_bounded(self, tmp_path, monkeypatch):
		logs = tmp_path / "logs"
		monkeypatch.setattr(Settings, "LOGS_DIR", str(logs))
		monkeypatch.setattr(Settings, "LOGGING_ENABLED", True)
		client, chat = make_client()
		raw = '{"path": "x' + "o" * 4000   # degenerate run, invalid JSON
		client.x_settleToolCalls(
			chat,
			RoundState(
				tool_calls=[{"id": "t1", "name": "read_file", "arguments": raw}]
			),
		)
		with ChatLog._lock:
			ChatLog.x_closeLocked(chat.id)
		text = "\n".join(p.read_text() for p in logs.glob("*.txt"))
		assert "invalid JSON" in text
		# the snippet shows a bounded preview, not the runaway stream
		assert max(len(line) for line in text.splitlines()) < 1000


class TestRunToolCalls:
	def test_arg_error_becomes_clear_result(self, quiet_logging, tmp_path):
		client, chat = make_client()
		tc = {"id": "t1", "name": "edit_file",
			  "arguments": '{"path": ' + f'"{tmp_path}"' + ', "start"'}
		calls = client.x_settleToolCalls(chat, RoundState(tool_calls=[tc]))
		results = client.x_runToolCalls(ToolRunContext(chat=chat, calls=calls))
		_tcid, _name, display = results[0]
		assert "failed to parse" in display

	def test_batch_same_path_second_call_rejected(self, quiet_logging, tmp_path):
		client, chat = make_client()
		path = tmp_path / "f.py"
		path.write_text("one\ntwo\nthree\n")
		read(path)
		args1 = {"path": str(path), "operation": "replace", "start": 1, "text": "A"}
		args2 = {"path": str(path), "operation": "replace", "start": 1, "text": "B"}
		calls = client.x_settleToolCalls(
			chat,
			RoundState(
				tool_calls=[
					{"id": "t1", "name": "edit_file", "arguments": ""},
					{"id": "t2", "name": "edit_file", "arguments": ""},
				]
			),
		)
		calls = [(tc, a) for (tc, _), a in zip(calls, (args1, args2))]
		results = client.x_runToolCalls(ToolRunContext(chat=chat, calls=calls))
		assert "ok:" in results[0][2]
		assert "stale" in results[1][2]
		assert path.read_text() == "A\ntwo\nthree\n"

	def test_batch_tabify_same_path_second_rejected(
		self, quiet_logging, tmp_path
	):
		client, chat = make_client()
		path = tmp_path / "g.py"
		path.write_text("def f():\n    return 1\n")
		read(path)
		args = {"path": str(path)}
		calls = client.x_settleToolCalls(
			chat,
			RoundState(
				tool_calls=[
					{"id": "t1", "name": "tabify_file", "arguments": ""},
					{"id": "t2", "name": "tabify_file", "arguments": ""},
				]
			),
		)
		calls = [(tc, a) for (tc, _), a in zip(calls, (args, args))]
		results = client.x_runToolCalls(ToolRunContext(chat=chat, calls=calls))
		assert "ok:" in results[0][2]
		assert "already edited earlier in this batch" in results[1][2]



# --- ChatClient thinking capture (reasoning_content) -------------------------------


class TestThinkingRound:
	def test_round_yields_and_accumulates(self, quiet_logging, show_reasoning):
		client, chat = make_client()
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
		client.x_completion = _thinking_stream(
			[
				[
					_delta(reasoning="look at the file"),
					_delta(content="reading it"),
				]
			]
		)
		tool_calls: list = []
		text_parts: list = []
		thinking_parts: list = []
		events = list(
			client.x_runRound(
				StreamRoundContext(
					chat=chat,
					round=RoundState(tool_calls, text_parts, thinking_parts),
				)
			)
		)
		assert events == [
			("thinking", "look at the file"),
			("text", "reading it"),
		]
		assert thinking_parts == ["look at the file"]
		assert text_parts == ["reading it"]

	def test_round_suppressed_drops_events_but_keeps_count(
		self, quiet_logging
	):
		old = Settings.SHOW_REASONING
		Settings.SHOW_REASONING = False
		try:
			client, chat = make_client()
			client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
			client.x_completion = _thinking_stream(
				[[_delta(reasoning="secret"), _delta(content="reply")]]
			)
			tool_calls: list = []
			text_parts: list = []
			thinking_parts: list = []
			events = list(
				client.x_runRound(
					StreamRoundContext(
						chat=chat,
						round=RoundState(tool_calls, text_parts, thinking_parts),
					)
				)
			)
			assert events == [("text", "reply")]
            # still accumulated: the token counter counts reasoning traffic
			assert thinking_parts == ["secret"]
			assert text_parts == ["reply"]
            # suppressed store: no history message
			client.x_storeThinking(chat, thinking_parts)
			assert chat.messages == []
		finally:
			Settings.SHOW_REASONING = old

	def test_suppressed_turn_stores_no_thinking(self, quiet_logging):
		old = Settings.SHOW_REASONING
		Settings.SHOW_REASONING = False
		try:
			client, _chat = make_client()
			client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
			client.x_completion = _thinking_stream(
				[[_delta(reasoning="first think"), _delta(content="done")]]
			)
			events = list(client.x_streamChat("go"))
			assert ("text", "done") in events
			assert all(kind != "thinking" for kind, _ in events)
			roles = [m["role"] for m in client.chat.messages]
			assert "thinking" not in roles
			assert roles[-1] == "assistant"
            # reasoning still counted as generated traffic
			assert client.chat.tokens_total > 0
		finally:
			Settings.SHOW_REASONING = old

	def test_store_thinking_appends_and_logs(self, quiet_logging, show_reasoning):
		client, chat = make_client()
		client.x_storeThinking(chat, ["one ", "two "])
		assert len(chat.messages) == 1
		assert chat.messages[0]["role"] == "thinking"
		assert chat.messages[0]["content"] == "one two"
        # no thinking produced: no message appended
		client.x_storeThinking(chat, [])
		assert len(chat.messages) == 1

	def test_api_messages_translate_thinking(self, quiet_logging):
		client, chat = make_client()
		chat.messages.append({"role": "thinking", "content": "deep plan"})
		chat.messages.append({"role": "assistant", "content": "done"})
		api = client.x_apiMessages(chat.messages)
		assert api[0]["role"] == "assistant"
		assert api[0]["content"] == "[reasoning]: deep plan"
		assert api[1] == {"role": "assistant", "content": "done"}

	def test_turn_stores_thinking_before_each_assistant_turn(
		self, quiet_logging, tmp_path, show_reasoning
	):
		client, _chat = make_client()
		client._modelresolver._resolved[client.model_port] = ("openai/fake", True)
		f = tmp_path / "f.txt"
		f.write_text("x")
		args = f'{{"path": "{f}"}}'
		client.x_completion = _thinking_stream(
			[
				[
					_delta(reasoning="first think"),
					_tc_delta(0, "t1", "read_file", args),
				],
				[
					_delta(reasoning="second think"),
					_delta(content="done"),
				],
			]
		)
		events = list(client.x_streamChat("go"))
		kinds = [k for k, _ in events]
		assert "thinking" in kinds
		assert ("text", "done") in events
        # the turn binds to the client's main chat (system-seeded), not
        # the standalone one; roles: system, user, thinking,
        # assistant(tool_calls), tool, thinking, assistant(final)
		roles = [m["role"] for m in client.chat.messages]
		assert roles == [
			"system",
			"user",
			"thinking",
			"assistant",
			"tool",
			"thinking",
			"assistant",
		]
		assert client.chat.messages[2]["content"] == "first think"
		assert client.chat.messages[5]["content"] == "second think"
		assert client.chat.messages[6]["content"] == "done"
		api = client.x_apiMessages(client.chat.messages)
		assert api[2]["content"] == "[reasoning]: first think"
		assert api[5]["content"] == "[reasoning]: second think"


# --- run_shell_command deny policy -------------------------------------------------


class TestShellDeny:
	"""Settings.SHELL_DENY_PATTERNS via Tools.x_sanitize.

	SAFETY: these tests never execute shell commands. The refused
	cases below are destructive (rm -rf, mkfs, shred, account
	deletion, ...) and exist here only as regex match targets.
	Everything goes through x_sanitize, which is pure pattern
	matching over the command string and returns a refusal message
	or empty string; run_shell_command's subprocess machinery is
	never invoked, so nothing is ever run against the host."""

	@pytest.mark.parametrize("command", [
		"userdel bob",
		"sudo USERDEL bob",
		"groupdel devs; ls",
		"deluser --remove-home bob",
		"delgroup staff",
		"shutdown -h now",
		"rm -rf /tmp/x",
		"mkfs.ext4 /dev/sdb1",
		"sudo mkfs -t xfs /dev/sdb",
		"wipefs /dev/sdb",
		"fdisk /dev/sda",
		"sudo gdisk --zap-all /dev/sdb",
		"sgdisk -z /dev/sdb",
		"parted /dev/sda rm 3",
		"pvremove /dev/sdb1",
		"vgremove main",
		"lvremove /dev/vg0/data",
		"zpool destroy tank",
		"zfs destroy tank/ds",
		"btrfs subvolume delete /mnt/sub",
		"shred secret.txt",
		"shred -u -n 3 notes.txt",
		"git reset --hard HEAD~1",
		"git clean -fd",
		"git clean -xdf ./build",
		"kill -9 -1",
		"kill -KILL -1",
	])
	def test_refused(self, command):
		assert Tools.x_sanitize(command).startswith("error:")

	@pytest.mark.parametrize("command", [
		"useradd bob",
		"sudo usermod -aG sudo bob",
		"passwd bob",
		"ls -l /home",
		"lsblk",
		"df -h /home",
		"fdisk -l",
		"git reset --soft HEAD~1",
		"git reset HEAD file.txt",
		"git clean -n",
		"git status",
		"kill -9 1234",
		"kill -TERM 1234",
		"truncate -s 0 log.txt",
	])
	def test_allowed(self, command):
		assert Tools.x_sanitize(command) == ""


# --- run_shell_command output fidelity --------------------------------------------


class TestShellOutputVerbatim:
	"""Tool output reaches the model verbatim: leading indentation and
	column alignment survive (the removed whitespace-squash once
	destroyed both, which sent the model chasing phantom indentation
	bugs)."""

	def test_leading_whitespace_preserved(self):
		result = Tools.dispatch("run_shell_command", {
			"command": "printf '  col1\\tcol2\\n    indented line\\n'"
		})
		assert result == (
			"exit code: 0\n"
			"  col1\tcol2\n"
			"    indented line\n"
		)

	def test_column_alignment_preserved(self):
		result = Tools.dispatch("run_shell_command", {
			"command": "printf 'a     b\\nccccc  d\\n'"
		})
		assert result == "exit code: 0\na     b\nccccc  d\n"

	def test_blank_line_run_preserved(self):
		result = Tools.dispatch("run_shell_command", {
			"command": "printf 'one\\n\\n\\n\\ntwo\\n'"
		})
		assert result == "exit code: 0\none\n\n\n\ntwo\n"

	def test_whitespace_only_output_placeholder(self):
		result = Tools.dispatch("run_shell_command", {
			"command": "printf ' \\n\\t '"
		})
		assert result == "exit code: 0\n(no output)"

	def test_long_output_truncated(self, monkeypatch):
		monkeypatch.setattr(Settings, "TOOL_OUTPUT_MAX_CHARS", 50)
		result = Tools.dispatch("run_shell_command", {
			"command": "seq 1 100"
		})
		assert result.endswith("\n... (truncated)")
		assert len(result) <= 50 + len("\n... (truncated)") + len("exit code: 0\n")

	def test_stdin_is_devnull_prompting_command_hits_eof(self):
		"""No user is present: a command that reads stdin must get EOF
		immediately instead of hanging until the timeout."""
		result = Tools.dispatch("run_shell_command", {
			"command": "read x; echo exit-$?"
		})
		assert result == "exit code: 0\nexit-1\n"

	def test_timeout_message_advises_noninteractive_rerun(self, monkeypatch):
		monkeypatch.setattr(Settings, "SHELL_TIMEOUT", 1)
		result = Tools.dispatch("run_shell_command", {
			"command": "sleep 30"
		})
		assert "timed out" in result
		assert "non-interactively" in result

	def test_gitk_wait_is_finite(self):
		"""open_gitk must never block forever waiting for a window
		nobody is there to close."""
		assert isinstance(Settings.GITK_WAIT, (int, float))
		assert Settings.GITK_WAIT > 0


class TestSafetyModeGating:
	def test_mutating_tools_blocked_when_safety_on(self, tmp_path):
		Settings.SAFETY_MODE = True
		for tool in Settings.MUTATING_TOOLS:
			res = Tools.dispatch(tool, {"path": str(tmp_path / "f.txt"), "content": "x", "operation": "delete", "start": 1})
			assert res.startswith(f"error: tool '{tool}' refused: safety mode is enabled")

	def test_read_tools_allowed_when_safety_on(self, tmp_path):
		Settings.SAFETY_MODE = True
		f = tmp_path / "hello.txt"
		f.write_text("line1\nline2\n")
		res = Tools.dispatch("read_file", {"path": str(f)})
		assert "1: line1" in res
		res_time = Tools.dispatch("get_current_time", {})
		assert isinstance(res_time, str) and len(res_time) == 15

	def test_shell_command_safe_evaluation_executes(self):
		Settings.SAFETY_MODE = True
		evaluator = lambda cmd: (True, "read-only command")
		res = Tools.dispatch("run_shell_command", {"command": "echo safe"}, safety_evaluator=evaluator)
		assert res.startswith("exit code: 0\nsafe")

	def test_shell_command_mutating_evaluation_refused(self):
		Settings.SAFETY_MODE = True
		evaluator = lambda cmd: (False, "file deletion attempted")
		res = Tools.dispatch("run_shell_command", {"command": "rm -rf /tmp/foo"}, safety_evaluator=evaluator)
		assert res == "error: shell command refused by safety evaluator: file deletion attempted"

	def test_shell_command_missing_evaluator_refused(self):
		Settings.SAFETY_MODE = True
		res = Tools.dispatch("run_shell_command", {"command": "echo safe"})
		assert "error: shell command refused by safety evaluator: no safety evaluator available" in res

	def test_shell_command_evaluator_exception_fails_closed(self):
		Settings.SAFETY_MODE = True
		def broken_eval(cmd):
			raise RuntimeError("llm crashed")
		res = Tools.dispatch("run_shell_command", {"command": "echo safe"}, safety_evaluator=broken_eval)
		assert "evaluator exception: llm crashed" in res

	def test_evaluate_shell_safety_prefilter(self):
		client, _chat = make_client()
		client.sideQuest = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("should not be called"))
		safe, reason = client.evaluateShellSafety("git status")
		assert safe is True
		assert "prefilter" in reason
		safe, reason = client.evaluateShellSafety("ls -la /tmp")
		assert safe is True
		assert "prefilter" in reason
		safe, reason = client.evaluateShellSafety("pwd")
		assert safe is True
		assert "prefilter" in reason

	def test_unknown_tools_blocked_by_default_in_safety_mode(self):
		Settings.SAFETY_MODE = True
		res = Tools.dispatch("new_experimental_tool", {})
		assert "error: tool 'new_experimental_tool' refused: safety mode is enabled" in res

	def test_evaluate_shell_safety_client_parsing(self):
		client, _chat = make_client()
		client.sideQuest = lambda req: "SAFE: custom command allowed"
		safe, reason = client.evaluateShellSafety("python analyze.py")
		assert safe is True
		assert "custom command allowed" in reason

		client.sideQuest = lambda req: "MUTATING: deletes files"
		safe, reason = client.evaluateShellSafety("rm -rf foo")
		assert safe is False
		assert "deletes files" in reason

		client.sideQuest = lambda req: "MAYBE: not sure"
		safe, reason = client.evaluateShellSafety("something")
		assert safe is False
		assert "ambiguous verdict" in reason

		def crashing_sq(req):
			raise ConnectionError("network down")
		client.sideQuest = crashing_sq
		safe, reason = client.evaluateShellSafety("sh script.sh")
		assert safe is False
		assert "safety evaluation error: network down" in reason
