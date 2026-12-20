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
thin surface and the model gets your machine. It works because it is embedded in
the environment rather than wrapped in guardrails, which is also the whole risk
(see [Safety](#safety-read-this-before-you-let-it-edit-files)).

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
will be editing it. It is written for someone who wants to read that file and
change it. If you are new to agents with shell access, the honest advice is to
start somewhere with handrails: hejcode assumes you already know what it is
letting the model do, and when it goes wrong it goes wrong on your machine, not
in someone else's sandbox.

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

Transparency is the mitigation here, not control: you can see what it did, after
it did it, in the transcript and in `logs/`. That is a good trade for someone who
knows what they are doing and a bad one for everyone else. If you have never run
an agent with shell access, this is not the one to learn on — the guardrail-free
design is the feature and the hazard at the same time, and there is no
intermediate mode where you get one without the other.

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
you can reach: your files, your SSH keys, your cloud credentials, your browser
profiles, your shell history. It does not ask before acting. `SAFETY_MODE`
defaults to **off**.

The one protection in the default mode is a short denylist (14 patterns today,
`Settings.SHELL_DENY_PATTERNS`): regexes matched against the command string for
recursive `rm`, `dd` to a device, `mkfs`, `wipefs`, partition tools, volume and
dataset destruction, `shred`, account deletion, shutdown, `git reset --hard`,
`git clean -fd`, fork bombs and `kill -9 -1`. Read that as a guard against the
single command a model types when it is being careless, not as a boundary. It
cannot be a boundary, because it only inspects the literal text:

- anything that wipes or moves data without naming `rm` goes through —
  `find -delete`, `shutil.rmtree`, `os.remove`, `truncate`, `: > file`, moving a
  whole tree somewhere else
- anything wrapped goes through — `python -c "..."`, `bash -c "$(...)"`, base64,
  or a script the model wrote first and then ran
- anything merely bad rather than catastrophic goes through — `crontab -r`,
  `chmod -R 777`, `git push --force`, `sed -i` across a tree, `killall`
- **exfiltration is entirely unaddressed** — reading `~/.ssh`, `.env`, or
  credentials and posting them out is not on the list in any form
- the model writes files with the edit/write tools, which never consult the
  denylist at all

There is no allowlist, no confirmation step, no chroot or container, no network
egress control, no per-directory jail. Also assume prompt injection: text the
model reads — in a repo, a README, a web page, a pasted error — is instructions
to it, and it has the shell to act on them. **If you would not hand a stranger a
terminal logged in as you, do not run hejcode as you.** Run it as a separate
user, in a container, or in a VM you can wipe. Back up what matters first.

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
