# AGENTS.md

hejcode — a lightweight harness for models the user brings (local LM Studio, a
remote OpenAI-compatible server, a hosted API, or several at once), rendered with
[blessed](https://github.com/chjj/blessed). Pure Python, keyboard-driven (scroll
wheel supported via click-tracking mouse mode).

## Run

```sh
bash install/install.sh      # creates a venv, installs the pinned deps
                             # (litellm, pydantic, blessed, pillow,
                             # pytest, ruff) from requirements.txt
.venv/bin/python main.py
```

Headless mode (scripted runs, no terminal UI):

```sh
.venv/bin/python main.py --headless -p "prompt one" -p "prompt two"
```

`-p/--prompt` is repeatable (each prompt is submitted in turn, waiting
for the turn to finish); `--timeout` (default 900s) bounds the whole
run. Exit codes: 0 ok, 3 timeout (the run cancels, gives the unwind a
moment, then bails). Stream chunks are coalesced into one
`[assistant]` line per turn on stdout; other events print as
`[kind] text`; ChatLog keeps the full-fidelity record.

`--check` (HeadlessRunner.runCheck) prints the models.json path, then one
line per port (sorted): `ok`/`down`, `:port (nickname)` and the url, plus the
resolved model id or the shard that failed to match, then the startup port,
the receiver port, and a note when `_tkinter` is missing (so /input is
disabled). It resolves through `client.x_resolveModel` without opening the
TUI. A down server is a note, not a failure: it always exits 0.

`runme.sh` is a symlink-safe launcher (resolves its own real path, preserves
the launch cwd). To start hejcode from any directory with the `hejcode`
command:

```sh
bash install/link.sh         # symlinks runme.sh into ~/.local/bin/hejcode
hejcode
```

Skills and saved chats are anchored to the install dir
(Settings.PROJECT_ROOT); the model's file tools and shell commands operate
on whatever directory hejcode was launched from.

## Model server list (models.json)

The model servers come from `models.json` in the install dir
(Settings.MODELS_FILE) — no defaults live in the code. `install/install.sh`
seeds it from `models.example.json` when absent (an existing file is never
overwritten); edit it, or copy by hand:

```json
{
    "1234": {
        "url": "http://localhost:1234/v1",
        "api_key": "1234",
        "model_name_shard": "qwen3.8"
    }
}
```

Each entry: url (OpenAI-compatible base), api_key (empty allowed),
model_name_shard (matched against the server's /models list; first match
in server order wins), optional http_referer / x_title (client
attribution, sent as HTTP-Referer / X-Title headers with every
completion to that server; servers without the fields get no headers),
and an optional nickname (one word of letters, digits or underscores,
unique and never equal to another entry's key; the key it names can
then be typed as the nickname with every port-taking command --
/model skynet, /receiver skynet -- and is what Tab completion offers
for /model; see CommandDispatch.x_modelKey / Settings.NICKNAME_RE), and an optional
temperature (a number within Settings.TEMPERATURE_RANGE, sent with
completions to that server instead of the global Settings.TEMPERATURE;
absent or null = the global default).
The first port in the file is the startup default
(Settings.DEFAULT_MODEL_PORT). `main.main()` loads the file before
building the app; when it is missing, unreadable, invalid JSON or
wrong-shaped, hejcode prints one line and exits 1 (Settings.loadModels /
SettingsError). `models.json` is gitignored.

## Configuration

All settings live in the `Settings` class in `hejcode/settings.py` — no CLI
args, no environment variables. It is the single container for every
setting, tunable or structural (tool schemas, key tables, prompts, ports);
edit the file to change the model, API base, temperature, tool timeout,
input pane height, etc., including the slash command aliases
(Settings.COMMAND_ALIASES, e.g. /? /menu -> /help).

## Class map / pattern

Every module's surface is a class (static where stateless) — module-level
functions are not used. The sole exception is the `main.main` entrypoint:

- `hejcode.settings.Settings` — the settings container (class attributes;
  mutable ones like MODELS are intentional, see Lint)
- `hejcode.tools.Tools` — all tools as staticmethods; `Tools.dispatch()`
  resolves handlers from `Settings.TOOL_HANDLERS` (name -> method name)
- `hejcode.chatlog.ChatLog` — static logging API; handles/lock are class
  state
- `hejcode.skills.Skills` — static loader
- `hejcode.chats.Chat` — conversation instances; static helpers
  (`Chat.newId`, `Chat.renderHistory`, `Chat.viewFromHistory`)
- `hejcode.client.ChatClient`
- `hejcode.ui.UI`
- `main.App` — entrypoint wiring plus the pinned test seams; static
  helpers (`App.x_toolBrief` — the one-line tool-call summary
  shown before a tool runs, `App.x_logError` — chat-log failure entry:
  friendly one-liner plus full traceback, the pane only ever sees
  describeError's line); owns the extracted units
  (`Compressor`, `KeepMode`, `CommandDispatch`, `TurnWorker`, plus the
  headless entry) as lazy components. Remaining shims are only the
  test-pinned seams (x_compressWorker / x_autoCompress* / x_startWorker /
  x_worker / x_stopForCompress / x_requestCompress / x_takePending /
  x_commandPrompt / x_modelKey / x_portsHint / x_offerText / x_commands);
  command dispatch resolves handlers on `app.commands` directly.
  `x_submitContinuation`
  is the shared submission path for keep mode (Settings.KEEP_PROMPT)
  and the auto-compress resume (Settings.CONTINUATION_PROMPT)
- `hejcode.compress.Compressor` — auto-compress machinery
  (x_compressWorker / x_requestCompress / x_stopForCompress /
  x_autoCompressRun / x_autoCompressIdle / x_autoCompressDue; owns
  compressing/compress_requested/compress_source)
- `hejcode.keepmode.KeepMode` — keep mode state + tick
  (keep_on/keep_held/keep_idle_since)
- `hejcode.headless.HeadlessRunner` — headless mode; static
  `buildParser` / `runHeadless` entry helpers, `run` does the loop
- `hejcode.modelresolve.ModelResolver` — model-id resolution against
  the server /models endpoint (x_fetchModels/x_resolveModel/
  x_matchModel/x_registerLitellmModel/displayModel; owns the
  _resolved cache, queried via x_isResolved/x_resolvedCached/
  x_clearResolvedCache)
- `hejcode.tokens.TokenCounter` — token estimation/counting
  (estimateTokens/contextTokens/x_charEstimateTokens/
  x_countMessageTokens/x_countTextTokens; the token caches and
  _history_version stay on the client)
- `hejcode.counters.Counters` — session/lifetime counter payload shared
  by Chat and StatusBar: one dataclass owns the seven counter fields;
  transitions copy (copyFrom) or fold/zero (foldLifetime, reset) the
  payload instead of hand-shuffling fields across both holders. Chat
  and StatusBar expose the flat names (tokens_total etc.) via the
  shared `CounterField` descriptor onto it; UI transitions move the
  live payload via Chat.x_countersSnapshot()
- `hejcode.sidequest.SideQuestRequest` — parametric side-quest payload
- `hejcode.sidequest.SideQuestRunner` — sync/async one-shot completions
  + the shell-safety evaluator (client.sidequest_runner)
- `hejcode.client.RoundState` — mutable per-round streaming payload
- `hejcode.client.StreamRoundContext` / `ToolRunContext` +
  `hejcode.sidequest.StreamConsumerContext` (re-exported by client) —
  payload objects for x_runRound / x_runToolCalls / x_collectStream
  (single payload signatures; no loose-parameter or dual forms remain)
- `hejcode.commands.CommandDispatch` — the slash-command layer
  (x_cmd* handlers, x_commandPrompt skill fallback, port helpers
  x_portArg/x_modelKey/x_portsHint/x_resolveCommandPort, /receiver
  /async /why /keep, the /input window lifecycle via app.gui).
  App.commands is lazy and dispatch resolves Settings.COMMANDS handler
  names on it directly (`getattr(app.commands, handler)`); App keeps
  only the test-pinned x_commandPrompt / static x_modelKey / x_portsHint
  shims
- `hejcode.worker.TurnWorker` — busy-guard claim, streaming loop, event
  dispatch, error handling, turn unwind (start / x_worker /
  x_dispatchWorkerEvent / x_handleWorkerError / x_finalizeWorkerTurn /
  takePending / dropQueued / submitContinuation / onCancel). App.worker
  is lazy; all turn state (busy, cancel, pending, pending_lock,
  retries, sidequests) stays on App and cross-calls go through the App
  shims so monkeypatched test seams keep intercepting them
- `hejcode.textutil.TextUtil` — static terminal text measurement:
  dispWidth (ZWJ/VS + east_asian_width), cutWidth (ascii fast path),
  x_rgb256 (RGB -> nearest xterm-256 index, used by UI.x_style);
  lineHint(ctx: LineHintContext) classifies fence/header hints for the
  wrap loop (LineHintContext: raw/in_fence/is_md/first payload)
- `hejcode.lazy.LazyComponent` — non-data descriptor (factory +
  __set_name__, caches into the instance __dict__): the one spelling
  of the lazy-component pattern (App.keepmode/compressor/commands/
  worker, ChatClient._tokencounter/_modelresolver). Lazy is real:
  nothing eagerly assigns these in __init__; App.run touches all four
  before ui.run starts any thread. Bare-__new__ construction (the test
  pattern) constructs on first access, and injected instance attrs win
  over the descriptor

Keep new code in this shape: a setting goes into `Settings`, a stateless
operation becomes a staticmethod on its domain class.

## Project layout

NOTE: There are no comments in code! Let's keep it that way. Comments lead to maintenance issues.

```
main.py              entrypoint: builds ChatClient + UI, wires submit and
                     cancel callbacks, spawns a worker thread per user turn
                     (busy-guarded: one request at a time, Esc cancels);
                     owns the extracted Compressor/KeepMode/CommandDispatch/
                     TurnWorker/headless units
install/install.sh   dependency installer (venv + pip)
README.md            human-facing guide (quickstart, commands, keys, skills,
                     headless/--check, the SAFETY_MODE disclosure, no-PRs note)
INSTALL.md           human install guide (prereqs, what install.sh does,
                     models.json schema, launcher, troubleshooting)
pyproject.toml       metadata only (name/version/requires-python/deps mirroring
                     requirements.txt); deliberately no [tool.ruff] — see Lint
LICENSE              MIT
hejcode/
  __init__.py        package marker
  settings.py        Settings class: every declared config constant
                     (MODELS — loaded from models.json via
                     Settings.loadModels, TEMPERATURE, TOOL_SCHEMAS,
                     TOOL_HANDLERS, prompts, icons, key tables, ...)
  chats.py           Chat class: one conversation (random 8-hex-char id,
                     creation time, message history) + Chat.renderHistory()
                     (messages -> plain-text transcript, shared by /save,
                     the /why prompt and debugging; always the full
                     history, no windowing). Each Chat also owns
                     its pane view: lines ((kind, text) pairs the UI renders
                     directly -- the pane always shows the current chat's
                     buffer, rebound by ui.setChat) and the anchored
                     scroll state (view_follow: stick to bottom;
                     view_anchor: top visible wrapped line when frozen,
                     so appends never move a scrolled-up view);
                     viewFromHistory() synthesizes a view for chats that
                     never had a live one (side-quest dispatches).
                     Chat.view_only marks async side-quest chats: they
                     stream output into their pane but refuse typed input
                     and /input delivery (view them with /focus). The
                     seven counter names are CounterField descriptors
                     onto chat.counters (see counters.py).
  cancel.py          ClientCancelled: the exception raised inside streamChat
                      when the cancel event fires; unwinds the turn without
                      appending anything to the history
  client.py          ChatClient: a multi-chat engine — chats dict,
                     current_id (the single current chat: the viewport the
                     pane shows and the working chat input targets; a turn
                     binds to it at x_streamChat entry and stays bound for
                     its whole life, so /focus mid-turn never misroutes
                     output).
                      litellm streaming chat with tool-call
                      accumulation/dispatch and follow-up rounds. Yields
                      ("text"|"thinking"|"tool_start"|"tool_result"|"done"|"retry"
                      |"resolved"|"compress_due", payload) events; thinking deltas are the server's
                      reasoning_content channel, accumulated per round and
                      stored in history as a "thinking" message (before the
                      round's assistant turn; translated to a labeled
                      [reasoning]: assistant turn at API-call time so later
                      rounds and /compress see the past
                      deliberation); with Settings.SHOW_REASONING off the
                      deltas are dropped entirely (no pane lines, no
                      history, no log; the token counter still counts them); tool_start carries (name, args) pairs
                      and is yielded before the tools run so the UI can show
                      what is about to execute; tool_result carries
                      (tool_call_id, name, result) tuples; compress_due carries
                      the token count and stops the turn when the context
                      reached the auto-compress threshold (compressDue():
                      the larger of the server-reported prompt_tokens of
                      the chat's last round -- Chat.last_prompt_tokens,
                      captured per round via stream_options include_usage
                      when Settings.STREAM_INCLUDE_USAGE -- and the local
                      tokenizer estimate; a round that carries no usage
                      chunk -- server omission or litellm's end-of-stream
                      chunk-builder failure -- leaves last_prompt_tokens
                      stale (the estimate takes over) and is noted once
                      per chat in the log); the app then runs the
                      stop-compress-resume sequence. Also
                      isContextError() (the shared
                      CONTEXT_ERROR_PATTERNS check), summarize()/clear()
                      (chat param: default the
                      current chat; auto-compress passes the current chat;
                      a seeded clear -- a compress -- bumps the chat's
                      Chat.compress_count for the C=n status-bar
                      indicator, a bare clear resets it),
                     newChat (creates a chat and makes it current),
                     switchChat(cid) (the validating setter behind
                     current_id; also /focus), closeChat (closing the
                     current chat repoints current_id to the newest
                     remaining one), sideQuestAsync (records
                     each dispatch into its own view-only side-quest chat
                     and streams dispatch/chunks/outcome into that chat's
                     view buffer via the on_sidequest_event callback).
                     streamChat takes take_pending (callable -> list[str])
                     and injects queued user messages at every round
                     boundary (x_injectPending: queued users only) so they
                     reach the model mid-toolchain.
                       Every completion call goes through x_completion
                       (cancel-checked helper: litellm.completion runs on a
                       short-lived daemon thread the caller polls, so Esc
                       unwinds even while litellm is still connecting —
                       the orphan thread closes the late stream; a request
                       error that lands after the caller already gave up
                       (cancel set) is logged as
                       "cancelled completion failed late" before the
                       thread drops it — the abort path otherwise swallows
                       it). Retries (x_runRoundRetrying):
                       a round failing with a transient connection error
                       (isTransient: APIConnectionError, Timeout,
                       ServiceUnavailable/MidStreamFallbackError,
                       InternalServerError (500s — LM Studio reports an
                       unreachable server this way) and RateLimitError,
                       EXCEPT when the message matches CONTEXT_ERROR_PATTERNS
                       (context overflow) or PERMANENT_500_PATTERNS (a
                       deterministic rejection of this exact payload, e.g.
                       "not JSON serializable" / "failed to parse tool
                       call": re-sending only reproduces the failure, so
                       it escapes the loop as a normal round error) is
                       rerun after a wait that doubles from
                       Settings.TRANSIENT_RETRY_BACKOFF per attempt up to
                       TRANSIENT_RETRY_BACKOFF_CAP, capped at
                       TRANSIENT_RETRY_LIMIT consecutive attempts (0 =
                       no cap; past the cap the
                       error escapes the retry loop and the worker reports
                       it like any other failure), cancel-
                       checked, yielding ("retry", (count, description))
                       events; every attempt is logged to the chat log
                       as a system line with describeError(exc) (the
                       loop is invisible by construction, so the log is
                       the trace); failed
                       rounds append nothing to history. describeError()
                       turns litellm failures into one friendly line (the
                       full traceback goes to the chat log); abort()
                       closes the real underlying stream
                       (CustomStreamWrapper.completion_stream — litellm's
                       wrapper itself has no sync close) so blocked chunk
                       reads break immediately, and it kills any running
                       tool subprocess process groups (Tools.abortRunning,
                       SIGKILL to the group) so a blocked shell command
                       stops too.
                     The streaming routines take payload objects only
                     (the rev2 dual signatures and the x_streamRound /
                     x_prepareToolCalls re-pack shims are gone):
                     x_runRound(ctx: StreamRoundContext) (usage capture
                     and token accounting live in x_captureUsage /
                     x_noteUsageGap / x_accountRound),
                     x_runToolCalls(ctx: ToolRunContext) (defaults the
                     safety evaluator to evaluateShellSafety inside the
                     body), x_collectStream(ctx: StreamConsumerContext),
                     x_settleToolCalls(chat, round: RoundState).
                     x_streamChat's round loop delegates to
                     x_runRoundRetrying(ctx) (the transient-retry
                     generator below), x_finishTextRound(chat, round,
                     stalled) (the no-tool-calls finalization: returns
                     stalled — True means empty round, retry once; the
                     second empty round still yields
                     EMPTY_RESPONSE_NOTICE + done) and x_storeThinking.
  sidequest.py       SideQuestRunner: the side-quest subsystem (owns
                      run(req) -> str for the sync path, start(req,
                      on_event=None) -> SideQuestHandle for the async
                      path (creates a view-only side-quest chat, no
                      system seed, registered in client.chats; the built
                      prompt is appended as its first user message),
                      x_settleCancel, buildPrompt ($text
                      substitution, else prompt + blank line + text),
                      evaluateShellSafety). Constructed eagerly on the
                      client as client.sidequest_runner; completion
                      access stays via client.x_completion /
                      x_completionParams / the stream registry.
                      ChatClient.sideQuest(req: SideQuestRequest) and
                      sideQuestAsync(req: SideQuestRequest,
                      on_event=None) are thin parametric delegations —
                      the loose-parameter forms are gone;
                      evaluateShellSafety delegates too.
                      SideQuestHandle: handle for one asynchronous side-quest
                      (sideQuestAsync) — runs on a daemon thread; the
                      handle reports its state from any thread:
                      isDone()/wait() for completion, result() for the
                      text (raising the request error or ClientCancelled
                      on failure), and the cancel Event (abort() closes
                      the registered stream for an immediate break);
                      chat_id is the side-quest chat the exchange is
                      recorded into. SideQuestRequest: parametric payload
                       (text/prompt/port/max_tokens/cancel/on_text/
                       on_done/log_chat_id) shared by sync+async paths.
                       StreamConsumerContext lives here (client re-exports
                       it); the local-import circular workaround is gone.
  commands.py        CommandDispatch: the slash-command layer (x_cmd*
                     handlers, skill fallback, port helpers, /receiver
                     /async /why /keep, /input window lifecycle). App
                     state is reached through the owning App; the
                     Settings.COMMANDS registry strings resolve via
                     getattr(app.commands, handler). App.commands is a
                     LazyComponent.
  worker.py          TurnWorker: the turn machinery (busy claim +
                     daemon spawn, stream loop, event dispatch, error
                     handling, unwind: cancel / auto-compress / queued
                     resume). All state stays on App; cross-calls go
                     through the App shims (test seams). App.worker is
                     a LazyComponent.
  textutil.py        TextUtil (static dispWidth/cutWidth/lineHint/x_rgb256) +
                     LineHintContext payload: terminal text measurement
                     and fence/header hint classification for UI's
                     wrap loop. Settings.LINE_PREFIXES is the kind ->
                     icon table (built once from ICON_*).
  lazy.py            LazyComponent: the lazy-component descriptor
                     (factory + __set_name__, caches into the instance
                     __dict__) used by App and ChatClient.
  counters.py        Counters: the seven-field session/lifetime work-stat
                     payload shared by Chat and StatusBar (copyFrom /
                     foldLifetime / reset); CounterField descriptor maps
                     the flat names on both holders onto obj.counters.
  compress.py        Compressor: the auto-compress machinery behind the
                       App.compressor LazyComponent (worker thread,
                       request bookkeeping, stop-compress-resume; owns
                       compressing/compress_requested/compress_source).
                       App keeps property shims.
  keepmode.py        KeepMode: keep-mode arming/tick state (keep_on,
                       keep_held, keep_idle_since, _keep_key_seen —
                       the last two are KeepMode-private); App keeps
                       keep_on/keep_held property shims.
  headless.py        HeadlessRunner (static buildParser/runHeadless/runCheck):
                       --headless non-interactive mode (submit prompts, print
                       output; exit 0 ok / 3 timeout, stream chunks coalesced
                       into one assistant line per turn — see Run). runCheck
                       backs --check: the reachability readout, always exit 0.
  modelresolve.py    ModelResolver: resolves a port's model id against
                       the server /models endpoint and registers it with
                       litellm; owns the _resolved cache (client asks
                       via x_isResolved, clears via x_clearResolvedCache).
  tokens.py          TokenCounter: token estimation/counting (litellm
                       tokenizer with char-based fallback); caches and
                       the history version stay on the client.
   chatlog.py         ChatLog: per-chat conversation logging: each open chat gets
                      its own logs/log_<chatid>_<timestamp>_<id>.txt file
                      (new file per session: startup, /clear, /compress;
                      side-quest chats open lazily on first logged event).
                      Failures are logged too: request errors and
                      compress failures under
                      `error`, cancelled/failed side quests under their
                      chat's log. note(chat_id,
                      where, exc) writes a one-line trace into a
                      deliberately swallowed exception path (dead
                      callbacks, cancelled-turn errors) so fail-soft
                      boundaries stay visible in the log; StderrSink
                      groups one write's complete lines into a single
                      `warning` entry (multi-line tracebacks stay one
                      block, no longer shredded per line) and strips
                      ANSI escapes. App.__init__ calls
                      ChatLog.captureStderr() before anything can emit:
                      stderr belongs to the terminal the TUI paints on,
                      so library warnings are diverted into the chat
                      log)
  tools.py           Tools: get_current_time (safe), open_gitk (waits
                     Settings.GITK_WAIT seconds for the window to close, then
                     kills it — no user is present to close it),
                     read_file (1-based numbered lines, offset/limit paging),
                     grep (pure-Python regex over files/dirs, include glob,
                     skips settings.GREP_SKIP_DIRS), edit_file (sed-shaped
                     line edits: delete/replace/insert_before/insert_after
                     by 1-based line ranges, fortified against stale
                     snapshots: optional 'expect' anchor (mismatch refuses
                     the edit and echoes the actual content), per-path
                     content digest (Tools._SEEN, fed by read_file and
                     every write) so editing an unread or changed-since-read
                     file warns, no-op detection, end-clamp reporting,
                     trailing-newline preservation, and a post-edit context
                     snippet echoed back so the model verifies without a
                     re-read; line-oriented edits refuse files with CR
                     line endings — a sed-shaped edit there would risk
                     corrupting the file; the replace_text path runs
                     x_replaceVerifyAnchor → x_replaceLocateRange(ctx:
                     ReplaceLocateContext) → x_replaceApply(ctx:
                     ReplaceApplyContext), payload dataclasses at the
                     module top), write_file (create/overwrite a file verbatim;
                     overwriting unread/changed files warns), tabify_file
(converts a file's leading-space indentation to tabs at a
given width, preserving line numbers and alignment; refuses
files that already contain tabs; re-read after tabifying,
line numbers survive but content digests change), view_image
                     (loads a local image, downscales to <=
                     settings.IMAGE_MAX_PIXELS,
                     returns ("image", path, data_url); client.py turns it
                     into a multimodal tool result — needs a vision model
                     loaded server-side), and run_shell_command
                     (executes shell, stdin=/dev/null, killed at
                     Settings.SHELL_TIMEOUT — unattended: commands must run
                     non-interactively, no user is present).
                     Settings.TOOL_SCHEMAS holds the
                     OpenAI JSON schemas; Settings.TOOL_HANDLERS maps
                     names to Tools staticmethods;
                     Tools.dispatch(name, args) is the single entry point.
                     Tools.rejectBatchEdits (used by client.x_runToolCalls)
                     rejects a second edit_file/write_file call to the same
                     path within one tool batch (the model numbered it
                     against a snapshot the earlier edit invalidates --
                     silent lost-update otherwise); client.x_settleToolCalls(chat, round)
                     parses args first and stores "{}" in the history turn
                     for unparseable arguments (never the raw invalid
                     string: a server re-parses tool_calls in every later
                     request and invalid JSON there rejects the whole
                     conversation — observed as a 500 "failed to parse
                     tool call arguments as JSON" plus an endless
                     transient-retry loop; the model still learns of the
                     failure through the "failed to parse" tool result),
                     and bounds the logged "calling name(args)" snippet to
                      Settings.TOOL_ARGS_SNIPPET_CHARS; client.x_runToolCalls
                      turns malformed tool-call JSON into an explicit
                      "failed to parse" result instead of running with
                      empty args; tool failures (results starting with
                      "error:") bypass SHOW_TOOL_RESULTS -- x_runToolCalls
                      always logs them and App.x_worker always posts
                      them as a ⚠️ line, so a dead tool call cannot pass
                      unnoticed (raw successful output stays gated by
                      the setting)
  ui.py              blessed UI (class UI only): chat pane (scrollable,
                       scrollbar, wrapped lines; content-anchored view:
                       scrolling up freezes view_follow/view_anchor on the
                       top visible wrapped line so appends never move the
                       text being read, scrolling back to the bottom edge
                       or submitting a message re-arms follow) over a
                       2-row input pane
                      (divider + prompt; the chat pane gets all remaining
                      rows). Event queue, chat pane, key dispatch, run loop.
                      run() reads keys and hands them to x_dispatchKey
                      (kind -> bound-method table, x_match precedence
                      unchanged; enter/tab are x_keyEnter/x_keyTab, raw
                      Esc and plain-char insert stay explicit fallbacks).
                      Stream/thinking chunks merge onto the last same-kind
                      line via the shared static UI.x_coalesce (x_append
                      gates it on _streaming_open/_thinking_open;
                      appendToChat coalesces unconditionally).
                      The pane renders
                      the current chat's own line buffer (ui.setChat rebinds
                       it on /focus /new /close; appendToChat fills unfocused
                       buffers offscreen from side-quest threads;
                      resetChatBuffer wipes an offscreen chat's stored view
                      in place (background /compress)). Render
                      loop drains a
                      thread-safe event queue; PageUp/PageDown/Home/End and
                      the scroll wheel scroll; Up/Down recall previously
                      submitted slash commands; Left/Right move the input
                      cursor
                     (insert/delete at cursor); Ctrl+Left/Right jump by
                      words (InputPane.x_word_left/x_word_right); Tab completes the
                      leading /command; for the chat-id commands
                      (/focus /close; Settings.CHAT_ARG_COMMANDS) Tab also
                      completes the argument from the open chat ids,
                      and /model completes it from the model servers
                      (nicknames first; Settings.MODELS_ARG_COMMANDS)
                      (completions_getter(buffer) supplies the
                      candidates); Esc cancels the running request (only
                      /quit exits). Simple markdown styling on assistant
                      output. Emoji prefixes per line kind: 🧑 user, 🦔 assistant,
                      🔧 tool, ⚠️ error, 🌀 reasoning
                      (streamed thinking), 📡 side-quest result
                       (Settings.ICON_*; wrapping uses
                        display width since emoji are double-width). Multi-line
                        posted text is split into one chat line per line. The
                        status line above the divider shows the model port
                        and the current chat id (🤖:{port} · 🦔 {chat id}),
                        plus ⚓ keep while keep mode is armed (/keep)
  skills.py          Skills: static skill loader: scans Settings.SKILLS_DIR
                     for *.md at startup, returns
                     {name: {"description", "body"}} with frontmatter
                     stripped; names come from frontmatter "name:" or the
                     filename stem
   statusbar.py       StatusBar: indicator bar (bottom row of the chat pane):
                       ports, busy hint with the knight-rider pulse, work
                       timer + tick()/flushBusySpan/resetCounters, tool-call
                       and cumulative token counters (CounterField
                       descriptors onto StatusBar.counters; Chat.tokens_total,
                       new conversation traffic per round -- generated
                       content plus newly entered messages, never the
                       re-sent context -- via the local tokenizer),
                       rendered as "current (lifetime)": foldLifetime()
                       moves the current window's work stats into the
                       lifetime totals (Chat.tool_calls_lifetime /
                       work_seconds_lifetime / tokens_lifetime) on every
                       compress and restarts the window, so the bar shows
                       e.g. "tools 0 (60)" and "⏱ 0:00 (5:04)" right after
                       a compaction; /clear wipes everything plus the
                       compaction counter
                       (Chat.compress_count, C=n in the bar; bumped by
                       every compress via client clear(seed=...));
                       isWorking() treats a busy turn
                       and side-quests (activity_getter)
                       alike as working; UI mirrors the per-chat counters
                       in/out via setChat/clearChat. The bar also shows
                       the cancelling state (Esc in flight, work not
                       unwound yet — cancel_getter), the running turn's
                       transient-retry count (retry_getter, App.retries,
                       zeroed when the turn settles), the live context
                       size of the current chat as "ctx" (context_getter,
                       the auto-compress threshold's input) and the
                       current chat id (chat_getter, rendered next to the
                       model port as "· 🦔 <id>")
  inputpane.py       InputPane: the 2-row text input (divider + '> '
                     prompt): buffer, cursor, editing, tab completion,
                     slash-command history, parts() rendering; UI facade
                     properties expose busy/tool_calls/work_seconds
  guiinput.py        GuiInput: the /input window (Tkinter Text + Send button)
                     on its own daemon thread -- see the Commands entry. It
                     owns its Tk root and the app never calls into it: one
                     string per Send goes out to App.x_offerText, and the
                     window's state is a visibility Event the app sets and
                     reads (hide/show, never destroy). The thread body is
                     run(ctx: GuiRunContext) (shown/stop/send_cb/notify_cb
                     payload); x_build(root, ctx) builds the window; the
                     visibility pump ticks every Settings.GUI_TICK_SECONDS.
  scrollbar.py       ScrollbarState: dataclass payload grouping the
                     viewport geometry the scrollbar thumb needs
skills/             markdown skill files (*.md). Each becomes a /<name>
                     command: typing it sends the file body (frontmatter
                     stripped) as the user prompt; trailing words are
                     appended as "User request: ...". /skills lists them.
```

## Commands

Dispatch lives in `hejcode.commands.CommandDispatch`. The single registry
is `Settings.COMMANDS`: name -> (CommandDispatch method name, pre_busy).
The handler string resolves via `getattr(app.commands, handler)` — the
component is the dispatch surface; `/quit` maps to None and is
special-cased in `submit()`. `Settings.COMMAND_ALIASES` resolves before
lookup. pre_busy commands run before the busy guard — queue-friendly,
they work while a turn streams (/async, /receiver, /keep,
/input, /why, /redraw, /safety); everything else waits for idle.
`x_commandPrompt` returns the prompt text to send (a skill body,
optionally followed by "User request: ...") or None when the command was
handled inline; unknown commands fall through to the skill lookup and
then to an error line. There is no second handler table — Tab completion
and dispatch both read `Settings.COMMANDS` directly.

`/quit` (or `/bye` `/exit`) exit | `/new` start a fresh chat and make it
current (the pane shows it and its fresh indicators; input targets it
immediately; the previous one stays open) | `/clear`
wipe the current chat |
`/redraw` force a full clear + repaint of the screen (drops the
render-in-place diff cache — `UI.x_forceRedraw` — so the next frame is
drawn from scratch, the same path the first frame and a resize take;
recovers from a screen desynced from the cache, e.g. after stray control
bytes in model output; the "redrawn." notice is posted after the force
so it paints on the fresh screen; queue-friendly, works while a turn runs) |
`/help` (or `/?` `/menu`) command list |
`/save` write the full chat history (all roles, incl. tool calls/results)
of the current chat to `saved/chat_<chatid>_<YYYYMMDD>_<HHMMSS>.txt` |
`/focus [id]` bare: list open chats (current marked, view-only side-quest
chats tagged [view-only]); with an id make that chat current — the single
switch command: the pane shows it and its per-chat indicators, and input
targets it (/save /undo /clear act on it). The pane swaps
to that chat's stored view (side-quest chats with no live view render
from history); the switch is announced with a system line
(`chat <id> (N messages)`). Typing into a view-only side-quest chat is
refused with a hint (/focus another chat or /new to type) |
`/history` list open chats (id, message count, current mark,
[view-only] tags) |
`/close [id]` close a chat (default: current one; refuses the last chat;
refuses the current chat while its turn is running — cancel
first (Esc), then close;
closing the current chat promotes the newest remaining chat) |
`/why [question]` fork the current chat's transcript into an async
side-quest: the rendered history (Chat.renderHistory, optionally followed
by the typed question) goes to the receiver port (/receiver) with
Settings.WHY_PROMPT ($text substitution; WHY_MAX_TOKENS = 8192) via
client.sideQuestAsync. The exchange lives in its own view-only
side-quest chat (view via /focus); nothing is injected into any chat's
history — the settled answer shows as a 📡 sidequest line in the current
pane (skipped when the side-quest chat itself is current). Runs alongside
a busy turn like /async (pre-busy); refuses an empty chat ("nothing to
ask about yet."); Esc cancels it; a context overflow triggers the
stop-compress-resume flow |
`/model [port|name]` with no arg list the servers in Settings.MODELS (marking the
active one), with a port -- or an entry nickname (CommandDispatch.x_modelKey,
also reachable as the App.x_modelKey static shim:
exact key first, else the first case-insensitive nickname match) --
switch to that server (leading ":" in the typed
port is stripped, so /model :1234 works) (session-only; resets to
Settings.DEFAULT_MODEL_PORT on restart; history is kept; global for all
chats) |

Model entries hold url, api_key, and model_name_shard: the litellm model
id is resolved lazily per port (client.x_resolveModel, cached for the
session) by fetching <url>/models and taking the first id that contains
the shard case-insensitively in server order (LM Studio lists the loaded
model first), with an "openai/" prefix added; an unreachable server or no
match falls back to the shard itself and resolution is retried next turn
(streamChat yields a one-off ("resolved", (port, shard, id)) event on the
first successful match) |
`/undo` drop the trailing exchange from the current chat's history (back
to and including the last user message, incl. tool-call/result and
thinking messages) and trim the chat pane to match; tool side effects
are NOT reverted, logging keeps appending |
`/status` session state: active model, current chat id,
message count, ~tokens, tool calls, compresses, queued count |
`/skills` list skills | `/<skillname>` run a skill | `/compress` summarize
a chat into a handoff summary (Settings.COMPRESS_PROMPT, via a
one-off completion that does not touch history), wipe it, and seed the
new chat with a "Summary from previous context:" user message so work
continues from the summary (the command targets the current chat;
auto-compress targets the current chat; a compress folds the per-chat work
stats — tools, timer, tokens — into the lifetime totals and restarts
them, /clear wipes everything including the totals).
On failure nothing is wiped. The compress is deliberately NOT
cancellable (Esc during one is a notice, nothing more; a second
/compress is refused) and it holds the chat shut: plain text -- and
/input deliveries -- are refused while `App.compressing` is set, since
the compress's clear(seed=...) would otherwise swap the history out
from under a turn started mid-compress (dangling tool turns the server
then rejects for good) -- the anti-abuse rule: no cancelling a compress
to stampede past the context limit |
`/async <text>` dispatch an async side-quest (text-only completion, no
tools, detached from history) to the receiver port; the exchange is
recorded into its own view-only side-quest chat (see /focus, /history)
whose view buffer fills offscreen while the quest runs (dispatch notice,
streamed response, cancellations/errors), and the result is copied into
the chat pane as 📡 lines (skipped when the side-quest chat is current).
A quest that settles before the UI thread registers it (a fast failure
beats the append) is discarded from App.sidequests right after the
append -- its on_done erased a name not yet written, and a stale entry
would read as "someone working" forever (keep mode starves, the busy hint
spins) |
`/receiver [port]` show or set the async side-quest target port
(startup: Settings.SIDEQUEST_ASYNC_PORT = "gpu" — a stable models.json
key, so /async and /why work at startup without /receiver even as the
models behind the keys change). If the receiver port is not in
Settings.MODELS, dispatches fall back to the current model port with a
notice ("receiver port ... unavailable; using :<port>.") |
`/reload` re-read models.json (Settings.loadModels) and re-scan the
skills directory (Skills.loadSkills) so added/removed/edited skill
files take effect without a restart. A bad file keeps the old list
(loadModels only swaps MODELS after full validation);
the session model-id cache is cleared so shards re-resolve next turn,
and ports that vanished are re-pointed (active model -> the file's
startup default, with a notice; loadModels resets SIDEQUEST_ASYNC_PORT
to the default model port when the key is gone) |
`/keep [on|off]` keep mode: when on and the app has been idle for
Settings.KEEP_IDLE_SECONDS (30s) -- no turn, compress or
side-quest running, no keystrokes -- KEEP_PROMPT is submitted to the
current chat like a user message (a continuity checkpoint for model
servers that silently stop mid-task; the timer restarts after each
fire, so it repeats until /keep off; arming works mid-turn; a cancel
(Esc) blocks keep along with everything else -- it resumes on the next
user submission). The checkpoint goes out through
`x_submitContinuation` -- the shared resume path for keep mode and the
auto-compress flow (each with its own prompt: KEEP_PROMPT /
CONTINUATION_PROMPT), safe from any thread via the pending lock. The busy
hint/work timer treat side-quests as working too, and
the status bar shows ⚓ keep while armed |
`/safety [on|off]` safety / read-only planning mode (bare: state):
when on (startup default is off, Settings.SAFETY_MODE = False), only
explicit read-only tools in `Settings.READ_ONLY_TOOLS` (`read_file`, `grep`,
`view_image`, `get_current_time`) run unrestricted; any other tool is refused
by default. Shell commands (`run_shell_command`) are intercepted: recognized
read-only commands (`Settings.SAFETY_PREFILTER_READ_ONLY`) pass immediately,
while compound or unclassified commands are evaluated via sideQuest
(`ChatClient.evaluateShellSafety`) using `Settings.SAFETY_EVAL_PROMPT`
(failing closed if not explicitly SAFE). The status bar displays
`👶 safety:on` when active, or `😎 safety:off` when disabled. Queue-friendly
like /keep and runs pre-busy |
`/input [on|off]` the multi-line text-entry window
(`hejcode.guiinput.GuiInput`): a Tkinter Text + Send button on its own
daemon thread, so a long prompt can be composed in a real text box
instead of the one-line terminal input or a scratch file the model gets
asked to read. One-way by design: Send (Ctrl-Enter; plain Enter inserts
a newline) hands the buffer to `App.x_offerText`, and Ctrl-A selects
the whole buffer (typing or Backspace then replaces it);
nothing flows back into the window from the app -- no output, no
completion. The window's one read-out is a local label strip beside the
Send button showing the buffer's character count and a token estimate
(`Settings.CHARS_PER_TOKEN` characters per token, refreshed on every
buffer change via Tk's `<<Modified>>` flag). Bare `/input` reports
whether it is up. `/input on` is idempotent: asking again while the
window is up reports it instead of opening a second one. The state is a
visibility Event on the GuiInput object: `/input off` (and the window's
own WM close button) *hides* it instead of destroying it, keeping the
draft so the next `/input on` returns to what you were typing -- the way
the terminal input remembers its buffer. Hiding is also what keeps Tk
happy: a root that ran mainloop() off its creating thread aborts some
builds at interpreter shutdown (Tcl_AsyncDelete), so the pump loop calls
update() and the root is never destroyed; only /quit ends the thread
(stopWindow). Queue-friendly like /keep: showing it or asking its
state while a turn runs is exactly the useful moment. The text takes
submit()'s plain-text path minus command dispatch: a `/`-prefixed buffer
is refused with a hint (running a slash command off the render thread
would race it), empty text is ignored, delivery is refused when the
current chat is view-only (x_refuseViewOnly) and queues into
`App.pending` when busy; delivery counts as a submission, so it releases
the post-cancel keep block. Tk stays a stdlib-only dependency imported
lazily inside that thread: no DISPLAY or no `_tkinter` reports one error
line and the app goes on unaffected |
```

## Concurrency model

`main.py` runs one worker thread per submitted prompt, owned by
`hejcode.worker.TurnWorker` (App keeps the delegation shims: x_startWorker
→ worker.start, x_worker, x_takePending → worker.takePending,
x_submitContinuation → worker.submitContinuation, x_onCancel →
worker.onCancel). The worker iterates
`ChatClient.streamChat()` and posts UI events through `UI.post()` (a
`queue.Queue`). The blessed render loop (`UI.run`) is the only code that
touches the terminal, and drains the queue each frame. A turn binds to
the current chat at x_streamChat entry and stays bound for its whole
life: appends and logs land there even when the user /focuses another
chat mid-turn. Plain text
typed while a turn is running is displayed immediately and queued
(App.pending, guarded by pending_lock); the worker hands the queue to
streamChat as `take_pending`, which drains it at every **round
boundary** — after a round's tool results are appended to history,
before the next completion — so queued input reaches the model
mid-toolchain (never mid-round and never into a running tool batch).
Whatever is queued during the final round stays queued; when the turn
finishes or fails, the next queued message is served as a fresh turn
automatically. A cancel (Esc) blocks instead: queued messages are
dropped and keep mode holds its fire -- nothing auto-starts until the
user submits a new command (submit() releases the block). The cancel
flag is a FRESH Event per turn (swapped under pending_lock in
x_startWorker, never cleared): the worker binds it for its whole life
and an orphan x_completion thread of a cancelled request keeps holding
the old, set Event, so its late-arriving stream still gets closed and
its late error logged instead of being mistaken for a healthy new
turn. The inline auto-compress swaps in another fresh phase Event
before compressing (the stop-cancel that got the worker here must not
bleed into the compress phase): the compress itself ignores
cancellation (it cannot be stampeded), but an Esc during it suppresses
the auto-resume and applies the cancel block. A running manual
/compress sets App.compressing without the busy guard; plain text and
/input deliveries are refused while it is set (see the /compress
entry).

A manual /compress already owns the chat, so `Compressor.stopFor` refuses
to start a second concurrent compress while `compressing` is set: the two
would race their `clear(seed=...)` and fight over the compressing flag —
the loser's `finally` would clear it and open the plain-text refusal
window early. The threshold/overflow simply re-triggers at the next
boundary. `Compressor.request` is likewise idempotent and never
interrupts a running compress.

Each queued message posts a "queued." system notice at submit time;
delivering it (takePending) or dropping it (cancel) retires one notice per
message via `UI.dropQueuedNotice`, while the user line itself stays.
`TurnWorker.submitContinuation` posts the resume prompt (user + system
lines) to the current pane unconditionally and starts the turn there.

`App.__init__` installs `threading.excepthook` (App.x_threadExcepthook) as
a last-resort safety net: any daemon thread dying with an uncaught
exception (worker, side-quest, Tk pump, litellm orphan) is logged with its
traceback and surfaced as an error line instead of vanishing — and never
fatal to the app. SystemExit is ignored, and the hook itself is fail-soft.

## Tests

pytest (installed by install/install.sh alongside the runtime deps):

```sh
.venv/bin/python -m pytest tests -q
```

tests/test_tools.py covers the tool layer with `Tools.dispatch()` as the
entry point (edit_file fortification: ops, expect anchors, staleness
warnings, batch rejection, echo-back; read_file, grep, write_file; the
tool-call plumbing in ChatClient via a constructed ChatClient/Chat with
Settings.LOGGING_ENABLED temporarily off). tests/test_autocompress.py
covers the auto-compress flow: usage capture from stream chunks, the
compressDue threshold, the mid-turn compress_due boundary event, the
context-overflow wiring, the work-stat lifetime folding
(StatusBar.foldLifetime / ui.clearChat / ui.resetChatBuffer, plus the
"current (total)" status rendering), and the App-level
stop-compress-resume sequence (App built via __new__ with a stubbed
ui). Tests that touch the staleness
registry call Tools.resetEditState() in an autouse fixture.
tests/test_commands.py covers the App command layer via the same
bare-App pattern: /why fork dispatch + settle (incl. the receiver-port
fallback), busy rejection of non-pre_busy commands, nickname resolution
(App.x_modelKey) and the /model Tab-completion candidates. tests/test_models.py pins Settings.loadModels (shapes,
order, nicknames). tests/test_error_handling.py pins the failure-path
diagnostics: permanent-vs-transient classification
(PERMANENT_500_PATTERNS), the doubling backoff to
TRANSIENT_RETRY_BACKOFF_CAP and the TRANSIENT_RETRY_LIMIT cap, tool
"error:" results bypassing SHOW_TOOL_RESULTS in log and pane, the
cancel-path traces (x_completion's late orphan error, the worker's
logged-but-quiet cancel branch), ChatLog.note on the on_text callback
boundary (noted once per stream), StderrSink block grouping with ANSI
stripping, and the once-per-chat missing-usage notice.
tests/test_races.py covers the thread-boundary fixes: side-quest
handles that settle before the UI thread appends them (discarded, not
left listed forever), plain-text and /input refusals and the no-op Esc
around a running manual /compress, the Esc-during-auto-compress resume
suppression, and the per-turn cancel Event (fresh swap in
x_startWorker, worker keeps honoring its bound Event, old flag stays
lit for orphans).

## Lint

After editing Python code, run ruff (installed in the venv):

```sh
.venv/bin/python -m ruff check .
```

There is no ruff config. The current finding set is exactly **39 intentional
findings: 32 BLE001 + 6 S110 + 1 SIM115** — not silenced, do not "fix" them
without intent:

- BLE001 / S110: every blind `except Exception` (and the bare
  try-except-pass pairs) sits on a deliberate fail-soft boundary —
  estimateTokens() fallback, x_matchModel(), side-quest
  error capture, abort()/x_closeStream() stream
  closes, x_completion()'s BaseException capture (re-raised in the
  caller's thread), Tools.dispatch() catch-all, the worker/compress
  error handlers, the /input window's Tk probes + widget teardown (a lost
  window must never take the app down with it), and ChatLog.note()'s own
  guard (the trace writer for a swallowed exception must never raise
  -- the swallowed sites now route through note() instead of silence).
  Catching narrowly would reintroduce
  crash paths; litellm alone raises too many types. (x_countTextTokens'
  and x_countMessageTokens' tokenizer fallbacks follow the same rule.)
- SIM115 (chatlog): long-lived per-chat file handles held open across
  frames and threads by design; a context manager is exactly wrong.

Resolved (no longer fire): RUF012 — the mutable class attributes are now
annotated `ClassVar` (Settings.MODELS, COMMAND_ALIASES, HEADER_KEYS, ...;
ChatLog/Tools registries), which is exactly the intent: shared class
state, not per-instance fields. UP035 (sidequest.py now imports Callable
from collections.abc) and RUF059 (the unused unpacked handler in submit()
is `_handler`). EXE001 — main.py is executable. DTZ005 is not in ruff's
default rule set; if ever enabled, the naive datetime.now() calls are
intentional — local time is correct for log/save filenames and the
get_current_time tool (the user reads those timestamps in their own
timezone).

Keep it this way: new findings should stand out against this fixed,
known set.

## Notes

- Model ids are resolved per port from the server's /models list via the
  model_name_shard (see the /model entry above); nothing else hardcodes
  the full `openai/alibaba/qwen3.8-27b` id.
- Tool calls are capped at Settings.MAX_TOOL_ROUNDS (300) per turn to
  discourage endless loops.
- Chats are in-memory only; /clear resets the current chat's history and
  /close drops a whole Chat object. Nothing persists across restarts.
- A degenerate completion round (no text, no tool calls — server glitch
  or reasoning-only output) is retried once; if the retry is empty too,
  the turn ends with an `[hejcode: empty response from model]` notice
  (EMPTY_RESPONSE_NOTICE) and nothing is appended to history, so /undo
  can drop the exchange cleanly.
- Chat history is in-memory only; `/clear` resets it.
- Auto-compress: when the current chat's context reaches
  Settings.AUTO_COMPRESS_TOKENS (75k; 0 disables) the app runs the
  stop-compress-resume sequence -- running work is cancelled (the same
  machinery as Esc, but without the keep block), the /compress machinery
  runs on the current chat with the busy guard held, and the resume
  prompt (Settings.CONTINUATION_PROMPT, unrelated to keep mode's
  KEEP_PROMPT) is submitted as the continuation
  message so work resumes from the summary; queued input is not dropped,
  the continuation turn drains it at its round boundaries. The compress
  itself is not cancellable (the anti-abuse rule from the /compress
  entry): an Esc during it runs the compress to completion but
  suppresses the auto-resume and applies the cancel block. The count is
  ChatClient.compressDue(): the larger of the server-reported
  prompt_tokens of the chat's last round (Chat.last_prompt_tokens,
  captured per round when Settings.STREAM_INCLUDE_USAGE) and the local
  tokenizer estimate. The check runs mid-turn at every round boundary
  (client streamChat yields ("compress_due", tokens) and stops
  scheduling rounds) as well as at turn end; a failed compress leaves
  history intact (the next boundary re-triggers).
- Auto-compact on context overflow: when any completion watching the
  current chat's content fails with a context-window error
  (ChatClient.isContextError; Settings.CONTEXT_ERROR_PATTERNS matched
  case-insensitively; LM Studio's 500 "predict stream returned an
  error" included) -- a turn round or an async side-quest (/async,
  /why) -- App.x_stopForCompress raises
  the same stop-compress-resume sequence: work is cancelled, the current
  chat compresses, the continuation message goes out. A turn round's
  overflow surfaces through the worker's error path;
  side-quest failures trigger from their settle callbacks (the
  app is idle by then).
