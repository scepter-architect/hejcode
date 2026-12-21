# hejcode

```
██▒▒▒██▒███████▒▒▒▒▒▒██▒▒█████▒▒▒█████▒▒██████▒▒███████
██▒▒▒██▒██▒▒▒▒▒▒▒▒▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒██▒▒▒▒▒
███████▒██▒▒▒▒▒▒▒▒▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒██▒▒▒▒▒
██▒▒▒██▒█████▒▒▒██▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒█████▒▒
██▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒██▒▒▒▒▒
██▒▒▒██▒███████▒▒█████▒▒▒█████▒▒▒█████▒▒██████▒▒███████
```

![screenshot of hejcode](screen1.png)

A lightweight harness for models you bring yourself. Written by a software engineer
who wanted a low level utility for coding and task automation with minimal safety
structures, and a clean procedurally oriented toolset. It speaks OpenAI-compatible
HTTP to whatever you point it at through
[litellm](https://github.com/BerriAI/litellm), renders in the terminal with
[blessed](https://github.com/chjj/blessed), and hands the model a small set of
tools — file read, regex search, file edit/write, shell, image viewing — so it can
work on your machine instead of only describing how to. No service behind it, no
account, nothing that phones home ([Telemetry](#telemetry-and-logs)).

The chat loop is thin and the tooling does the work. Its tools run as the user who
launched hejcode — nothing setuid, no escalation beyond that account — so start it
from a root shell and the model has root.
[Safety](#safety-read-this-before-you-let-it-edit-files) is worth reading before
the first run.

What I built it for is code and system maintenance on my daily driver: the refactor
that touches forty files, the service that has been failing since Tuesday, the
config that drifted, the backup that did not run.

`models.json` lists as many model servers as you like — a local LM Studio
instance, a box with the GPU on it, a hosted API, all three at once — each with
its own url, key, name shard, temperature and headers. The first entry is what
hejcode starts on, `/model` switches between them when the current turn is idle,
and one can be named as the worker for side tasks that run *beside* a turn
([Async and parallel work](#async-and-parallel-work)). Local and hosted are the
same call with different credentials ([Intended usage](#intended-usage)).

It is a working tool that happens to be public, not a product. `AGENTS.md`
documents the internals for the model that will be editing it.

## Who this is for

Advanced users: software developers and system maintainers who have been meaning
to automate something, already know how they would do it by hand, and can read
what a model ran. Concretely, you should be comfortable with most of this:

- a Linux shell, and the difference between what a command means and what it
  matches
- editing a Python file to change a constant instead of waiting for a config flag
  that does not exist
- reading a traceback, a raw HTTP error, or a malformed tool call and working out
  which of the three is lying to you
- `git`, process management, and the recovery path when something you run does
  more than you expected
- running your own model server, or at least reading `models.json` and knowing
  which fields matter

If that list is you, this is a lot of leverage for around five thousand lines of
readable Python. If it is not yet, hejcode will not make you that person; it will
just give a model your credentials while you learn. Tools that confirm each step
and sandbox the work teach the same workflow with a net under them — start there,
and come back when you find yourself wanting the net gone.

## Intended usage

Local or hosted, and not as a compromise: both are OpenAI-compatible chat
completions, and a frontier hosted API gets the same tools, the same long-horizon
loop and the same async side-quests as a model on your own GPU. Which to use is a
question about your data and your budget, not about what this harness supports;
the design assumes that decision is yours to make. Plenty of people run a big
hosted model for the hard turns and a local one for the boring ones, in the same
session.

What local buys is that the model, the harness and the files all stay inside a
network you control, audit trail included
([Telemetry and logs](#telemetry-and-logs)) — on-prem boxes, air-gapped work,
corporate laptops with policy on them.

## Quickstart

You need Python 3.10 or newer, and Linux ([Platform](#platform)).

```sh
git clone <this repo> && cd hejcode
bash install/install.sh      # creates ./.venv, installs pinned deps, seeds models.json
$EDITOR models.json          # point it at your model server BEFORE the first run
bash install/link.sh         # optional: `hejcode` from any directory
hejcode
```

> **The first port in `models.json` is the model hejcode starts on.** The seeded
> `models.json` is a copy of my working config — those servers are not yours, so a
> first run without editing it fails with "could not reach the model server". Edit
> it first, then run `hejcode --check` to see what it can reach.

`install/install.sh` rebuilds the venv from scratch on every run and never
overwrites an existing `models.json`. Schema and troubleshooting are in
[INSTALL.md](INSTALL.md).

## Commands

Type a slash command in the input line. Tab completes commands, chat ids for
`/focus` and `/close`, and model nicknames for `/model`.

| command | what it does |
| --- | --- |
| `/quit` (`/bye`, `/exit`) | exit |
| `/new` | start a new chat and switch to it |
| `/clear` | wipe the current chat |
| `/save` | write the chat to `saved/` |
| `/compress` | summarize the chat and continue from the summary |
| `/model [port\|name]` | show or switch model |
| `/reload` | re-read `models.json` and the skills directory |
| `/why [question]` | one-off question about this chat, answered out-of-band by the receiver model |
| `/focus [id]` | switch to a chat (bare: list open chats) |
| `/history` | list open chats |
| `/close [id]` | close a chat (not while it is working) |
| `/status` | show session state |
| `/undo` | remove the last exchange |
| `/skills` | list skills |
| `/async <text>` | async side-quest to the receiver port |
| `/receiver [port]` | show or set the target for `/async` and `/why` |
| `/keep [on\|off]` | resend a continuity prompt after 30s idle |
| `/input [on\|off]` | multi-line text window for composing long prompts |
| `/redraw` | force a full repaint |
| `/safety [on\|off]` | toggle read-only safety mode |
| `/help` (`/?`, `/menu`) | the same list, in-app |

`/why`, `/input`, `/async`, `/receiver`, `/keep`, `/redraw` and `/safety` work
while a turn is running; the rest wait, and the input line tells you so.

## Keys

| key | what it does |
| --- | --- |
| PgUp / PgDn / Home / End, scroll wheel | scroll the transcript |
| Up / Down | recall previously submitted commands |
| Left / Right | move the input cursor (insert/delete at cursor) |
| Ctrl+Left / Ctrl+Right | jump by words |
| Tab | complete commands, chat ids, model nicknames |
| Esc | cancel the running request |
| Enter | send |

Only `/quit` exits. Esc cancels work; it does not close the app.

## Settings

Everything tunable is a constant in `hejcode/settings.py` — no config file, no
environment variables. The file is short enough to read in one pass, but the ones
people actually want to change are:

| setting | default | what it does |
| --- | --- | --- |
| `TEMPERATURE` | `0.8` | fallback sampling temperature; per-model values in `models.json` win |
| `MAX_TOKENS` | `32768` | completion cap per response |
| `SHOW_REASONING` | `False` | print the model's reasoning trace in the transcript |
| `SHOW_TOOL_RESULTS` | `False` | print tool output, not just the call lines |
| `SHELL_TIMEOUT` | `30` | seconds before a shell command is killed |
| `MAX_TOOL_ROUNDS` | `300` | tool calls allowed in one turn before it aborts |
| `AUTO_COMPRESS_TOKENS` | `75000` | chat size that triggers a mid-run `/compress` |
| `KEEP_IDLE_SECONDS` | `30` | idle time before the `/keep` continuity prompt |
| `SAFETY_MODE` | `False` | start in read-only mode (see [Safety](#safety-read-this-before-you-let-it-edit-files)) |
| `LOGGING_ENABLED` | `True` | write the full-fidelity transcript to `logs/` |

Edit the file and restart; there is nothing to reload and nothing to validate.
## Tool calls, visible by default

Nothing the model does is hidden behind a spinner. Every call prints in the
transcript as it happens, one line each, with enough of the arguments to see what
it asked for rather than what it meant to ask for.

![screenshot of a tool call example](screen2.png)

The summary line is shaped per tool: `run_shell_command` shows the command
verbatim, `edit_file` shows path, operation and line range, everything else shows
its arguments as JSON, truncated at `Settings.TOOL_BRIEF_MAX`. Results are not
printed by default (`Settings.SHOW_TOOL_RESULTS = False`) — a `read_file` of a
2000-line file would drown the conversation — so the transcript keeps the actions
and drops the payloads. Errors always print, in the pane and in the log. All of it
is constants in `hejcode/settings.py`, with no config file and no environment
variables, for someone who reads the defaults and disagrees with them.

## Writing code with it

The editing tools are the most deliberate part of the harness. `read_file` returns
lines with 1-based numbers, which is the addressing the edit tools use; `edit_file`
then does line operations — delete, replace, insert — or `replace_text`, where the
model quotes the text it expects to find inside a line range; `write_file` is the
full-rewrite case. `grep` is Python regex over a file or a tree, with the noisy
directories skipped, so the model finds its own way back into a codebase it has not
seen. `run_shell_command` covers the rest: build, test, `git`, `pip`, the repl that
checks whether the assumption holds.

The discipline is enforced in code rather than asked for politely:

- an edit against a file the model has not read this session is refused — there is
  nothing to anchor it against
- an edit whose line numbers no longer match what the model last read is refused,
  and the refusal shows both sides — what it last saw, what is there now — so it
  re-reads instead of writing over a file somebody else changed
- `old` text must match exactly once inside the range, or `replace_text` refuses
  rather than guessing
- a successful edit echoes the touched region back in the tool result, so the
  change is confirmed in the round that made it
- CR line endings are refused outright, since an edit there risks silently
  rewriting every line

The loop that falls out is the one you would run by hand: read, search, edit, run
the tests, read the failure, edit again. `/compress` summarizes and continues when
a refactor outgrows the context window, and `/status` reports token counts and
tool-call totals.

## Skills

A skill is a Markdown file in `skills/` with `name:` and `description:` in its
frontmatter. Each one becomes a slash command whose body is injected as the
instruction for that turn: drop a file in, run `/reload`, and it is available
without a code change. `/skills` lists what is loaded.

| skill | use it for |
| --- | --- |
| `/archival` | summarize a directory and archive the contents |
| `/birdseye` | high-level read of a codebase's structure |
| `/context` | gather project context on a blank slate |
| `/execute` | work through a checklist in `plan/` |
| `/listing` | build a per-file listing of a directory as you go |
| `/plan` | write a plan checklist into `plan/` |
| `/refactory` | structured refactoring pass plus a plan file |
| `/vision` | note pointing at the local vision script (`scripts/vl.sh`) |

## Scope

Where the work lands is a conversation, not a config: there is no project-root
whitelist and no `--output-dir` flag. Say "everything you write goes in
`~/work/foo`" and that is what happens. Say it once at the start of a long task and
it carries, and `/plan` puts it in the plan file so an `/execute` run days later
inherits it. Scratch work has a convention rather than a rule — throwaway scripts,
test fixtures and one-off probes belong in `/tmp/`, which `/execute` states
outright — and pointing it somewhere else is the same instruction.

## Run it unattended

It does not wait for user input: a `read_file` is followed by the edit and the
shell command in the same turn, and `MAX_TOOL_ROUNDS` lets that go on for three
hundred rounds. `AUTO_COMPRESS_TOKENS` summarizes the chat mid-run so a long task
survives its own context, and `/keep` resends a continuity prompt after 30 seconds
of idleness so a model that stalls out of habit gets nudged back to work.

Give that loop something to loop over and it outlasts your attention. `/plan`
writes a checklist into `plan/` and `/execute` works through it, marking items as it
goes, so the work has an external spine instead of only a context window — which is
also what makes a long run reviewable, since you can read where it got to. That is
the shape of a task you can leave overnight; for a single difficult problem, `/keep`
alone keeps it circling while you check in.

## Async and parallel work

Two models at once is an optional way to work here: two instances side by side — same
checkout or two of them — one per model or per task. Within one instance,
`/receiver` names a second server and `/async` gives it work on its own thread
while the main model keeps going, so a cheap fast model does the side task while
the big one answers. Task coordination is managed by human input.

`/why [question]` is the tangential one: it forks the current transcript to the
receiver port and answers a question *about* the chat — what is going on, where it
is drifting — without anything landing in the conversation, in its own view-only
chat (`/focus` to read it). Both work while a turn is running. The agent can reach
other models itself as well: `scripts/vl.sh` queries a vision endpoint from inside
a turn, so a text-only model gets eyes rather than guesses, and any other entry in
`models.json` is one `curl` away from the same trick.

## Scripting it: headless and `--check`

```sh
hejcode --headless -p "prompt one" -p "prompt two" --timeout 900
hejcode --check
```

`--headless` runs without the terminal UI: prompts are submitted in turn, each
waiting for its turn to finish, stream chunks are coalesced into one `[assistant]`
line per turn, other events print as `[kind] text`, and the full-fidelity record
still goes to `logs/`. Exit codes: `0` ok, `3` timeout.

`--check` prints each server from `models.json` with `ok` or `down`, the model id
it resolved (or the shard it failed to match), the startup model, the receiver
port, and whether tkinter is available for `/input`. A down server is a note, not a
failure: it always exits 0. Nothing else tells you which of your servers is
unreachable until you try to use it, so this is worth running after every edit to
`models.json`.

## Telemetry and logs

Nothing phones home, and that is a setting rather than an assumption: litellm ships
`telemetry = True`, so hejcode sets it to `False` at import (`hejcode/client.py`)
with a regression test behind the line (`tests/test_telemetry.py`). The only
endpoint hejcode talks to is the one in your `models.json`.

`logs/` holds a full-fidelity record per chat: every message, every tool call with
its arguments, every error. `Settings.LOGGING_ENABLED = False` turns it off.
`/save` is the deliberate version of the same idea — a clean copy of the chat into
`saved/`, for keeping a record of how something got decided, or for pasting back
into a fresh chat to pick the work up later.

## Safety, read this before you let it edit files

**There is no sandbox.** The model's tools run with your reach and nothing stops it
between one call and the next; `SAFETY_MODE` defaults to **off**.

What stands in front of that is the model's own judgment plus the editing discipline
in [Writing code with it](#writing-code-with-it). That judgment is load-bearing: a
competent, normally-aligned model does not want to delete your home folder and does
not run `rm -rf` when a `git checkout` fixes it. The one hardcoded exception in the
toolset is a short list of unrecoverable shell patterns, which the model is told to
hand back to you rather than retry — a guard rail, not a boundary.

So the honest risk is not that the model turns destructive. It is the subtle
mistake: the edit that is 90% right, the migration run against the wrong database,
the file overwritten that had no copy. **The thing at real risk is unbacked data,
not machines** — a box you can rebuild is a fine place to learn the edges, a
working tree with no backup is not. Version control what you care about, back up
what you cannot redownload, and read the transcript after a long run. There is no
guarantee in this arrangement, and anyone advertising one is selling you a sandbox.

Two things do change the calculus, and neither is solved by pausing to ask. The
first is prompt injection: text the model reads — in a repo, a web page, a pasted
error — is instructions to it, and it can act on them. The second is the model
itself: strip a model of its judgment and the assumption above no longer holds, so
weigh an abliterated model accordingly. For either, containment is the answer — a
separate user, a container, a VM.

`/safety on` is the middle setting if you want one, for reading and planning:
`read_file`, `grep`, `view_image` and `get_current_time` run freely, every other
tool is refused, and shell commands that would be needed are classified by a side
request to the model, failing closed when uncertain. "Read-only" still means the
model reads whatever you point it at, and that content still goes to whichever
server you are talking to. The status bar shows 😎 when safety is off, 👶 on.

## Platform

Linux — what this runs on and what everything here is tested against. It may well
work elsewhere, since the code is plain Python and blessed, but macOS and anything
else is untested, and the shell bits lean on Linux: the launcher and install
scripts call `readlink -f`, and the shell tool kills a runaway command's whole
process group with `os.killpg`. Windows is not a target.

## Where things go

`models.json` is gitignored and holds your servers and keys. `logs/` gets a
per-session transcript per chat (`log_<chatid>_<timestamp>_<id>.txt`); `/save`
writes a clean copy to `saved/chat_<chatid>_<timestamp>.txt`. Both are created when
first needed. `/plan` and `/execute` keep their checklists in `plan/`, which is
also gitignored — make the directory before using those skills.

## Contributing

This project does not take third-party contributions. It is hosted publicly for
transparency, so you can read exactly what runs on your machine and fork it if you
want something different. If you want something merged, open an issue and I will
talk to you first — I interview submitters before granting access, which is slower
than a PR review and deliberate.

## License

MIT. See [LICENSE](LICENSE).
