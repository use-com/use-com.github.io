import re, os

URL_PATTERNS = re.compile(r"""wss://[a-zA-Z0-9.\-_:]+(?::\d+)?(?:/[^`"\'\s]*)?/websocket\b""")
NEW = "wss://economic-louis-bus-instant.trycloudflare.com/websocket"

def log(*a): print(*a, flush=True)
JS_FILES = ["BWj-8FBy.js", "RmCTWSHK.js"]
JS_DIR = "_app/immutable/chunks"

for fname in JS_FILES:
    path = os.path.join(JS_DIR, fname)
    if not os.path.exists(path): continue
    try:
        with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
        new_text = URL_PATTERNS.sub(NEW, text)
        if new_text != text:
            with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(new_text)
            log(f"✅ Локальный JS обновлён: {fname}")
    except Exception as e:
        log(f"Ошибка локального патча {fname}: {e}")