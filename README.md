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

A lightweight harness for models you bring yourself. There is no service behind
it, no account, and nothing that phones home: it speaks OpenAI-compatible HTTP
to whatever you point it at through [litellm](https://github.com/BerriAI/litellm),
renders in the terminal with [blessed](https://github.com/chjj/blessed), and hands
the model a small set of tools — file read, regex search, file edit/write, shell,
image viewing — so it can work on your machine instead of only describing how to.
What you use that for is up to you. Most harnesses are a powerhouse through their
interface: the tool mediates every action, and its opinion about safety is the
product. hejcode is a powerhouse through tooling instead — the chat loop is a
thin surface and the model gets your machine.

There is no sandbox, and that is not an oversight: a model that can only act
inside a walled directory cannot manage a computer. It can't install a package,
fix a service, chase a process, edit the config that is actually loaded, or undo
what it just did. To do all of that it needs to be embedded in the environment
with the same reach you have.

What I built it for is the maintenance side of running machines: keeping packages
patched, noticing that a service has been failing since Tuesday, checking a
backup actually ran, untangling the config that drifted. Ordinary, honest work —
and none of it is worth doing if the model can only touch a sandbox. The reach
is the design; what it costs is in
[Safety](#safety-read-this-before-you-let-it-edit-files), which is worth reading
before you let it near a machine you care about.

Bring your own model, and bring more than one. `models.json` lists as many
servers as you like — a local LM Studio instance, a box with the GPU on it, a
hosted API, all three at once — each with its own url, key, name shard,
temperature and headers. The first entry is what hejcode starts on, and `/model`
switches between them whenever the current turn is idle. A second model can work
*beside* the first: `/receiver` picks the server for `/async` and `/why`, so a
cheap fast model handles the side work while a big one answers. Two instances
side by side — same checkout or two of them — is a normal way to work, one per
model or per task.

It is a working tool that happens to be public, not a product. The code is small
and readable on purpose; `AGENTS.md` documents the internals for the model that
will be editing it.

## Who this is for

Advanced users. Software developers, system maintainers, anyone who has been
meaning to automate something and already knows how they would do it by hand.
People who want a model to actually run the commands rather than describe them,
and who can read what it ran.

Concretely, you should be comfortable with most of this:

- a Linux shell, and the difference between what a command means and what it
  matches
- editing a Python file to change a constant instead of waiting for a config
  flag that does not exist
- reading a traceback, a raw HTTP error, or a model's malformed tool call and
  working out which of the three is lying to you
- `git`, process management, and the recovery path when something you run does
  more than you expected
- running your own model server, or at least reading `models.json` and knowing
  which fields matter

If that list is you, this is a lot of leverage for around five thousand lines of
readable Python. If it isn't yet, hejcode will not make you that person — it
will just give a model your credentials while you learn. There are excellent
tools with confirmation steps and sandboxes that teach the same workflow with a
net under it; start there and come back when you find yourself wanting the net
gone.

## Quickstart

You need Python 3.10 or newer, and Linux (see [Platform](#platform)).

```sh
git clone <this repo> && cd hejcode
bash install/install.sh      # creates ./.venv, installs pinned deps, seeds models.json
$EDITOR models.json          # point it at your model server BEFORE the first run
bash install/link.sh         # optional: `hejcode` from any directory
hejcode
```

> **The first port in `models.json` is the model hejcode starts on.** The seeded
> `models.json` is a copy of my working config — those servers are not yours, so
> a first run without editing it fails with "could not reach the model server".
> Edit `models.json` first, then run `hejcode --check` to confirm what it can
> actually reach.

`install/install.sh` rebuilds the venv from scratch on every run, and it will
never overwrite an existing `models.json`. Full details, the schema, and
troubleshooting are in [INSTALL.md](INSTALL.md).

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
while a turn is running; everything else waits (the input line tells you so).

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

Only `/quit` exits. Esc cancels work, it does not close the app.

## Tool calls, visible by default

Nothing the model does is hidden behind a spinner. Every call it makes prints in
the transcript as it happens, one line each, with enough of the arguments to see
what it actually asked for rather than what it meant to ask for.

![screenshot of a tool call example](screen2.png)

The one-line summary is shaped per tool: `run_shell_command` shows the command
verbatim, `edit_file` shows path, operation and line range, everything else shows
its arguments as JSON, truncated at `Settings.TOOL_BRIEF_MAX`. Results are not
printed by default — `Settings.SHOW_TOOL_RESULTS = False` — because a
`read_file` of a 2000-line file would drown the conversation, so the transcript
keeps the actions and drops the payloads. Errors are the exception and always
print, in the pane and in the log, whatever that setting says. The per-call
arguments also go into `logs/` on every run.

This is the part that is meant to be tuned rather than accepted. Everything lives
in `hejcode/settings.py` — no config file, no environment variables, no CLI flags
beyond `--headless`, `-p`, `--timeout` and `--check` — so showing tool results,
renaming the icons, or changing how much of an argument is displayed is an edit to
one file. It is set up for someone who reads the defaults and disagrees with them.

## Run it unattended

It does not wait for permission. With `SAFETY_MODE` off — the default — a
`read_file` is followed by the edit and the shell command in the same turn,
without a prompt in between, and `MAX_TOOL_ROUNDS` lets it keep going for three
hundred rounds. `AUTO_COMPRESS_TOKENS` summarizes the chat mid-run so a long
autonomous task survives its own context. `--headless` takes that out of the
terminal entirely for scripting, and `/keep` resends a continuity prompt after 30
seconds of idleness so a model that stalls out of habit gets nudged back to work.

That is what makes it useful: the same reach you have, used while you do
something else. Transparency is what comes back — every call in the transcript,
everything in `logs/` — so you can see what it did and take it from there rather
than being told it was probably fine. Which is the trade to go into unattended
work with: it runs on a machine you can reinstall, not the one holding the only
copy of anything.

## Skills

A skill is a Markdown file in `skills/` with a `name:` and `description:` in its
frontmatter. Each one becomes a slash command; the body is injected as the
instruction for that turn. Drop a file in, run `/reload`, and it is available —
no code change. `/skills` lists what is loaded.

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

## Scripting it: headless and `--check`

```sh
hejcode --headless -p "prompt one" -p "prompt two" --timeout 900
hejcode --check
```

`--headless` runs without the terminal UI: prompts are submitted in turn, each
waiting for its turn to finish, stream chunks are coalesced into one
`[assistant]` line per turn, other events print as `[kind] text`. Exit codes:
`0` ok, `3` timeout (the run cancels, gives the unwind a moment, then bails).
The full-fidelity record still goes to `logs/`.

`--check` prints each server from `models.json` with `ok` or `down`, the model id
it resolved (or the shard it failed to match), the startup model, the receiver
port, and whether tkinter is available for `/input`. A down server is a note, not
a failure: `--check` always exits 0. Nothing else in hejcode will tell you which
of your servers is unreachable until you try to use it, so this is the one
command worth running after every edit to `models.json`.

## Safety, read this before you let it edit files

**There is no sandbox.** hejcode runs the model's tools as you, with everything
your account can reach, and it does not ask first. `SAFETY_MODE` defaults to
**off**. That is what buys the ability to actually get things done, and it is the
thing to understand before you point it at a machine you care about.

The one protection in the default mode is a small denylist,
`Settings.SHELL_DENY_PATTERNS`, matched against a shell command before it runs.
It catches the careless one-liner. That is the whole of it, and it is worth
knowing why: it is pattern matching on a string, so it can only ever be as good
as the patterns, and the space of ways to accomplish something is much larger
than the space of ways to spell one of them. Read it as a speed bump for an
agent that is being sloppy, not as a boundary. There is no confirmation step, no
container, no per-directory jail, and no control over what leaves the machine.
The edit and write tools do not consult the denylist at all.

Assume prompt injection as well. Text the model reads — in a repo, a web page, a
pasted error — is instructions to it, and it has the reach to act on them. **If
you would not hand a stranger a terminal logged in as you, do not run hejcode as
you.** Run it as a separate user, in a container, or in a VM you can wipe. Back
up what matters first.

`/safety on` is the middle setting, not a guarantee: `read_file`, `grep`,
`view_image` and `get_current_time` run freely, every other tool is refused, and
shell commands that would be needed are classified by a side request to the model
that fails closed when uncertain. It is meant for reading and planning. Note that
"read-only" still means the model reads whatever you point it at, and that
content still goes to whichever model server you are talking to. The status bar
shows 😎 when safety is off and 👶 when it is on.

## Platform

Linux. It is what this runs on and what everything here is tested against. It may
well work elsewhere — the code is plain Python and blessed — but macOS and
anything else are untested, and the shell bits lean on Linux: the launcher and
install scripts call `readlink -f`, and the shell tool kills a runaway command's
whole process group with `os.killpg` and `start_new_session`. Windows is not a
target.

## Where things go

`models.json` is gitignored and holds your servers and keys. `logs/` gets a
per-session transcript per chat (`log_<chatid>_<timestamp>_<id>.txt`); `/save`
writes a clean copy to `saved/chat_<chatid>_<timestamp>.txt`. Both are created
when first needed. `/plan` and `/execute` keep their checklists in `plan/`, which
is also gitignored — make the directory before using those skills.

## Contributing

This project does not take third-party contributions. It is hosted publicly for
transparency, so you can read exactly what runs on your machine and fork it if you
want something different. If you want something merged, open an issue and I will
talk to you first — I interview submitters before granting access, which is slower
than a PR review and deliberate.

## License

MIT. See [LICENSE](LICENSE).
