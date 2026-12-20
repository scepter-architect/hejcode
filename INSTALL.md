# Installing hejcode

## What you need

- **Python 3.10 or newer.** The code uses `X | None` type syntax throughout, so
  3.9 fails at import with a `TypeError`. Check with `python3 --version`.
- **Linux.** This is the only tested platform. hejcode is plain Python over
  blessed so it may well run elsewhere, but nothing else has been tried, and two
  pieces lean on Linux specifically: `runme.sh` and `install/link.sh` call
  `readlink -f`, and the shell tool kills a runaway command's whole process group
  with `os.killpg` plus `start_new_session`. Windows is not a target.
- **A model server** hejcode can talk to — LM Studio, llama.cpp's server,
  vLLM, or any OpenAI-compatible endpoint, local or remote. hejcode ships no
  default endpoint of its own.
- Network access to PyPI for the dependency install, or an index mirror.

## Install

```sh
git clone <this repo> && cd hejcode
bash install/install.sh
```

What that script does, in order:

1. Removes any existing `./.venv` and rebuilds it from scratch. Every run is
   therefore identical no matter what state the previous one left behind; the
   cost is that a rerun re-downloads the dependencies.
2. Installs the pinned dependencies from `requirements.txt` into `./.venv`.
3. Deletes stale `__pycache__` directories and regenerates the bytecode. Corrupt
   `.pyc` files have crashed the app before, so this is part of install rather
   than something you do when things go wrong. (`rebuild.sh` does just this step.)
4. Copies `install/models.example.json` to `./models.json` **only if
   `models.json` does not already exist.** Your real servers and keys live in
   that file, which is why it is gitignored and never touched.

## Point it at your model server

`models.json` sits in the project root. `install/install.sh` seeds it from
`models.example.json`, which is a copy of a real working config — those ports
are not yours. Edit it before the first run:

```json
{
    "8080": {
        "url": "http://localhost:8080/v1",
        "api_key": "",
        "model_name_shard": "qwen"
    },
    "gpu": {
        "url": "http://192.168.1.20:1234/v1",
        "api_key": "secret",
        "model_name_shard": "qwen3.8",
        "nickname": "skynet",
        "temperature": 0.7,
        "http_referer": "http://localhost:1234",
        "x_title": "Hejcode"
    }
}
```

The shape is: port key → entry. Keys are arbitrary strings, not necessarily
numbers; they are what `/model` and `/receiver` take as arguments.

| field | required | meaning |
| --- | --- | --- |
| `url` | yes | OpenAI-compatible base URL, usually ending in `/v1` |
| `api_key` | yes | string; **empty is allowed** for a local server with no auth |
| `model_name_shard` | yes | substring matched against the server's `/models` list; the first hit in server order wins |
| `nickname` | no | one word of letters, digits or underscores; unique across the file and never equal to another entry's key. Every port-taking command then accepts it: `/model skynet`, `/receiver skynet`. It is what Tab completion offers. |
| `temperature` | no | number between 0.0 and 2.0, sent instead of the global `Settings.TEMPERATURE` for that server. Omit or `null` for the global default. |
| `http_referer`, `x_title` | no | sent as `HTTP-Referer` / `X-Title` headers with every completion to that server. Some hosted APIs want them; entries without them send no such headers. |

**The first entry in the file is the model hejcode starts on.** Order matters —
put the one you use most at the top.

A missing, unreadable, malformed-JSON or wrong-shaped `models.json` makes hejcode
print one line explaining what is wrong and exit 1. It refuses to start rather
than guessing at a server.

## Run

```sh
hejcode --check          # what can it actually reach?
hejcode                  # the TUI
```

`--check` lists every server in `models.json` as `ok` or `down`, the model id it
resolved (or the shard it could not match), the startup model, the receiver port,
and whether tkinter is available for `/input`. A down server is reported as a
note, so `--check` always exits 0 — it is a readout, not a gate. Run it after
every edit to `models.json`; nothing else in hejcode reports an unreachable
server until you try to use it.

Install the launcher so you can start it from any directory:

```sh
bash install/link.sh
hejcode
```

`link.sh` symlinks `runme.sh` into `~/.local/bin/hejcode`. Re-running it is safe;
it replaces a link pointing at this project and refuses to touch a real file that
happens to be in the way. If `~/.local/bin` is not on your `PATH` it says so and
you add it to your shell rc yourself. The launcher resolves its own real path, so
the symlink works, and it keeps your current directory — the model's file tools
and shell commands operate where you launched it from, while skills and saved
chats stay anchored to the install directory.

Without the launcher: `.venv/bin/python main.py`.

## Optional: tkinter

`/input` opens a real multi-line text window for composing long prompts. It needs
tkinter, which is not a pip dependency: it ships with your distro rather than
PyPI, usually as a package named `python3-tk`. How you install a distro package
is your business and hejcode never does it for you. If tkinter is absent, `/input`
prints one error line and everything else works normally. `hejcode --check` tells
you whether it is available.

## Tests

```sh
.venv/bin/python -m pytest
```

The suite is offline by design: `tests/conftest.py` fakes litellm, so it needs no
model server and no network. It exercises the chat/client logic, not reachability.

## Troubleshooting

**"could not reach the model server"** — the startup model (the first entry in
`models.json`) is not answering. Run `hejcode --check` to see which entries are
down, then reorder or edit `models.json` and `/reload` (no restart needed; a bad
file keeps the previously loaded list).

**"models.json is unreadable"** or a shape error, one line, exit 1 — the file is
missing or invalid. The message names the path and what it expected.
`cp install/models.example.json models.json` to start over.

**Nothing loads / model id looks wrong** — `model_name_shard` did not match
anything in the server's `/models` list. `--check` shows the shard it tried and
what it fell back to. Widen the shard, or fix the `url` (it usually needs `/v1`).

**`hejcode: command not found` after link.sh** — `~/.local/bin` is not on your
`PATH`. Use `.venv/bin/python main.py` or add the directory to your shell rc.

**TUI renders garbage** — run `/redraw` for a full repaint. It expects a
colour terminal; a plain `TERM=dumb` session will not look right.

**A long prompt is painful in the input line** — `/input on` for a text window
(requires tkinter), or write it to a file and ask the model to read it.

## Uninstall

hejcode writes inside its own directory (`logs/`, `saved/`, `plan/`, `.venv/`) and
one symlink in `~/.local/bin`. `rm ~/.local/bin/hejcode` then delete the clone.
Nothing else to clean up.
