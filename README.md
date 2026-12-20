# hejcode

```
██▒▒▒██▒███████▒▒▒▒▒▒██▒▒█████▒▒▒█████▒▒██████▒▒███████
██▒▒▒██▒██▒▒▒▒▒▒▒▒▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒██▒▒▒▒▒
███████▒██▒▒▒▒▒▒▒▒▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒██▒▒▒▒▒
██▒▒▒██▒█████▒▒▒██▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒█████▒▒
██▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒▒▒▒██▒▒▒██▒██▒▒▒██▒██▒▒▒▒▒
██▒▒▒██▒███████▒▒█████▒▒▒█████▒▒▒█████▒▒██████▒▒███████
```

A barebones streaming LLM chat client for a model you run yourself. It talks to
LM Studio or any OpenAI-compatible server through [litellm](https://github.com/BerriAI/litellm),
renders in the terminal with [blessed](https://github.com/chjj/blessed), and gives
the model a small set of tools — file read, regex search, file edit/write, shell,
image viewing — so it can work on your machine instead of only describing how to.
No cloud account, no telemetry, no config service: one JSON file lists the servers,
one Python class (`hejcode/settings.py`) holds every other setting.

It is a working tool that happens to be public, not a product. The code is small
and readable on purpose; `AGENTS.md` documents the internals for the model that
will be editing it.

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

`SAFETY_MODE` defaults to **off**. In the default mode the model has an
unrestricted shell: it can write, move and delete anything your user can, and it
acts without asking. There is a small denylist of catastrophic commands
(`Settings.SHELL_DENY_PATTERNS` — recursive `rm`, `dd` to a disk, `mkfs`,
`git reset --hard`, fork bombs, and similar) but a denylist is not a sandbox.

`/safety on` switches to read-only planning mode: `read_file`, `grep`,
`view_image` and `get_current_time` run freely, every other tool is refused, and
shell commands are classified by a side request that fails closed. The status bar
shows 😎 when it is off and 👶 when it is on. Turn it on when you want the model
to look around and propose, before you trust it to touch anything.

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
