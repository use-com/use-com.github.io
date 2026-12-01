import asyncio
import re
import os

import websockets

# ════════════════ КОНФИГ ════════════════
ORIGIN = "https://web.max.ru"
TARGET_WS = "wss://api.oneme.ru/websocket"
UA = "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Mobile Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept-Language": "ru,en;q=0.9"}
PING_INTERVAL = 30

WS_PORT = 8765

JS_DIR = "_app/immutable/chunks"
JS_FILES = ["BWj-8FBy.js", "RmCTWSHK.js"]
# ════════════════════════════════════════

URL_PATTERNS = {
    "ws": re.compile(r'wss://[a-zA-Z0-9.\-]+(?::\d+)?/[^`"\'\s]*/websocket')
}

def log(*a):
    print(*a, flush=True)

# ═══════════════ Декодирование кадра в текст (msgpack -> поля, не repr) ═══════════════
def decode_frame(data):
    """Пытается декодировать кадр MAX (msgpack ver=10 / JSON ver=11) в читаемый текст.
    Возвращает строку. Никогда не бросает — при любом сбое fallback на printable-ASCII."""
    raw = data if isinstance(data, (bytes, bytearray)) else str(data).encode("utf-8", "replace")
    out_lines = []

    # 1) msgpack, если библиотека есть (ver=10 — бинарный msgpack-кадр)
    try:
        import msgpack
        unpacked = msgpack.unpackb(raw, raw=False)
        if isinstance(unpacked, dict):
            parts = []
            for k, v in unpacked.items():
                parts.append(f"{k}={v}")
            out_lines.append(" | ".join(parts))
            return "\n".join(out_lines)
        if isinstance(unpacked, (list, tuple)):
            return "msgpack-list: " + " | ".join(str(x) for x in unpacked)
        return f"msgpack: {unpacked!r}"
    except Exception:
        pass  # не msgpack / нет msgpack / бинарный мусор — дальше

    # 2) попробуем JSON (ver=11) — если кадр текстовый JSON
    try:
        import json
        text = raw.decode("utf-8", errors="replace")
        obj = json.loads(text)
        if isinstance(obj, dict):
            return " | ".join(f"{k}={v}" for k, v in obj.items())
    except Exception:
        pass

    # 3) NUL-разделённый JSON+protobuf (calls.md: после \\x00 — protobuf-секция).
    #    Печатаем JSON-часть до первого \\x00, дальше — printable-строки из protobuf, не весь мусор.
    text = raw.decode("utf-8", errors="replace")
    if "\x00" in text:
        head = text.split("\x00", 1)[0]
        if head.strip():
            out_lines.append("JSON-часть: " + head)
        # из бинарной части вытаскиваем читаемые ASCII-подстроки (поля/значения), не весь hex
        printable = re.findall(rb"[\x20-\x7e]{3,}", raw)
        if printable:
            out_lines.append("строки: " + " | ".join(p.decode("ascii", "replace") for p in printable))
        return "\n".join(out_lines) if out_lines else repr(raw)

    # 4) чистый текст — как есть
    if all(ch.isprintable() for ch in text):
        return text if text.strip() else repr(raw)

    # 5) последний fallback — только printable-строки из бинарника, не весь мусор
    printable = re.findall(rb"[\x20-\x7e]{3,}", raw)
    return " | ".join(p.decode("ascii", "replace") for p in printable) if printable else repr(raw)

# ═══════════════ WebSocket Прокси ═══════════════
async def pipe(src, dst, label, tag):
    try:
        async for msg in src:
            decoded = decode_frame(msg)
            log(f"[{label} {tag}] {len(msg)} байт")
            log(f"[{label} {tag}] {decoded}")
            await dst.send(msg)
    except websockets.ConnectionClosed as e:
        log(f"[{label} {tag}] закрыт code={e.code}")
    except Exception as e:
        log(f"[{label} {tag}] {type(e).__name__}: {e}")

async def ws_handler(client_ws):
    log(f">>> WS КЛИЕНТ. origin={client_ws.request.headers.get('Origin')}")
    client_tag = f"{client_ws.remote_address[0]}:{client_ws.remote_address[1]}"
    try:
        async with websockets.connect(
            TARGET_WS, origin=ORIGIN, user_agent_header=UA,
            additional_headers=HEADERS, subprotocols=["graphql-ws"],
            extensions=[], compression=None,
            ping_interval=PING_INTERVAL, ping_timeout=10,
        ) as server_ws:
            log("    OK MAX")
            await asyncio.gather(
                pipe(client_ws, server_ws, "C->S", client_tag),
                pipe(server_ws, client_ws, "S->C", client_tag),
            )
    except Exception as e:
        log(f"    {type(e).__name__}: {e}")
    finally:
        try:
            await client_ws.close()
        except Exception:
            pass

# ═══════════════ Main: plain ws на 0.0.0.0 (TLS снаружи делает fxTunnel) ═══════════════
async def main():
    server = await websockets.serve(
        ws_handler, "0.0.0.0", WS_PORT,
        ping_interval=PING_INTERVAL, compression=None,
        # ssl= УБРАН — plain ws, TLS терминирует fxTunnel-edge (LE, валидный)
    )
    log(f"ws-прокси на ws://0.0.0.0:{WS_PORT}/websocket")
    log(f"цель: {TARGET_WS}")

    await asyncio.Future()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log("Остановлено")
