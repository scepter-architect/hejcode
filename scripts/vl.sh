#!/usr/bin/env bash
# vl.sh <image...> -- <prompt>   ask the local vision model about image(s)
# Endpoint: OpenAI-compatible chat at 127.0.0.1:1236 (LM Studio)
set -euo pipefail
URL="${VLM_URL:-http://127.0.0.1:1236/v1/chat/completions}"
MODEL="${VLM_MODEL:-$(curl -sS -m 5 http://127.0.0.1:1236/v1/models \
        | python3 -c 'import sys,json;print(json.load(sys.stdin)["data"][0]["id"])')}"

IMGS=(); PROMPT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --) shift; PROMPT="$*"; break ;;
    *)  IMGS+=("$1"); shift ;;
  esac
done
[ ${#IMGS[@]} -gt 0 ] && [ -n "$PROMPT" ] || { echo "usage: vl.sh <img...> -- <prompt>"; exit 1; }

VLM_URL="$URL" VLM_MODEL="$MODEL" PROMPT="$PROMPT" python3 - "${IMGS[@]}" <<'PY'
import base64, io, json, os, sys, urllib.request
from PIL import Image

MAXPX = int(os.environ.get("VLM_MAX_PX", "1_000_000"))  # ~1 megapixel
QUALITY = int(os.environ.get("VLM_JPEG_QUALITY", "80"))

imgs = sys.argv[1:]
content = []
for p in imgs:
    with Image.open(p) as im:
        w, h = im.size
        n = w * h
        if n > MAXPX:
            s = (MAXPX / n) ** 0.5
            nw, nh = max(1, int(w * s)), max(1, int(h * s))
            im = im.resize((nw, nh), Image.LANCZOS)
            print(f"note: {p} {w}x{h} -> {nw}x{nh}", file=sys.stderr)
        # models want RGB; drop alpha / convert palettes
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=QUALITY, optimize=True)
    b = buf.getvalue()
    print(f"note: {p} -> {len(b)//1024}KB jpeg", file=sys.stderr)
    content.append({"type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64,"
                                         + base64.b64encode(b).decode()}})
content.append({"type": "text", "text": os.environ["PROMPT"]})
body = json.dumps({
    "model": os.environ["VLM_MODEL"],
    "messages": [{"role": "user", "content": content}],
    # Qwen3 defaults to a long hidden "thinking" pass that can exhaust max_tokens
    # and return HTTP 200 with EMPTY content (finish_reason=length). Disable it.
    "chat_template_kwargs": {"enable_thinking": False, "thinking": False},
    "max_tokens": int(os.environ.get("VLM_MAX_TOKENS", "4000")),
    "temperature": 0.2,
}).encode()
req = urllib.request.Request(os.environ["VLM_URL"], data=body,
                            headers={"Content-Type": "application/json"})
r = json.load(urllib.request.urlopen(req, timeout=300))
ch = r["choices"][0]
text = ch["message"]["content"]
if not text.strip():
    print(f"WARNING: empty content (finish_reason={ch.get('finish_reason')}, "
          f"usage={r.get('usage')}). Raise VLM_MAX_TOKENS or shrink the image.",
          file=sys.stderr)
    sys.exit(2)
print(text)
PY
