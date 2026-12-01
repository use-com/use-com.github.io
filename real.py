import asyncio
import re
import ssl
import os
import atexit
import subprocess

import websockets
from aiohttp import web

# ════════════════ КОНФИГ ════════════════
ORIGIN = "https://web.max.ru"
TARGET_WS = "wss://api.oneme.ru/websocket"
UA = "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Mobile Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept-Language": "ru,en;q=0.9"}
PING_INTERVAL = 30

WS_PORT = 8765

JS_DIR = "_app/immutable/chunks"
JS_FILES = ["BWj-8FBy.js", "RmCTWSHK.js"]

PLAYIT_BIN = os.path.expanduser("~/playit-linux-aarch64")
RESOLV_CONF = os.path.expanduser("$PREFIX/etc/resolv.conf")
PLAYIT_LOCAL_PORT = 8765   # порт, который playit будет маппить (local port)
# ════════════════════════════════════════

URL_PATTERNS = {
    "ws": re.compile(r'wss://[a-zA-Z0-9.\-]+(?::\d+)?/[^`"\'\s]*/websocket')
}

def log(*a):
    print(*a, flush=True)

# ═══════════════ WebSocket Прокси ═══════════════
async def pipe(src, dst, label):
    try:
        async for msg in src:
            log(f"[{label}] {len(msg)} байт")
            await dst.send(msg)
    except websockets.ConnectionClosed as e:
        log(f"[{label}] закрыт code={e.code}")
    except Exception as e:
        log(f"[{label}] {type(e).__name__}: {e}")

async def ws_handler(client_ws):
    log(f">>> WS КЛИЕНТ. origin={client_ws.request.headers.get('Origin')}")
    try:
        async with websockets.connect(
            TARGET_WS, origin=ORIGIN, user_agent_header=UA,
            additional_headers=HEADERS, subprotocols=["graphql-ws"],
            extensions=[], compression=None,
            ping_interval=PING_INTERVAL, ping_timeout=10,
        ) as server_ws:
            log("    OK MAX")
            await asyncio.gather(
                pipe(client_ws, server_ws, "C->S"),
                pipe(server_ws, client_ws, "S->C"),
            )
    except Exception as e:
        log(f"    {type(e).__name__}: {e}")
    finally:
        try:
            await client_ws.close()
        except Exception:
            pass

# ═══════════════ SSL: файлы cert.crt / cert.key рядом со скриптом ═══════════════
def make_ssl_context():
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain("cert.crt", "cert.key")
    return ctx

# ═══════════════ Патч локальных JS ═══════════════
def patch_local(ws_url):
    if not ws_url:
        return
    for fname in JS_FILES:
        path = os.path.join(JS_DIR, fname)
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
                text = f.read()
            new_text = URL_PATTERNS["ws"].sub(ws_url, text)
            if new_text != text:
                with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
                    f.write(new_text)
                log(f"OK Локальный JS обновлён: {fname}")
        except Exception as e:
            log(f"Ошибка локального патча {fname}: {e}")

# ═══════════════ playit: запуск с явным local port + завершение при выходе ═══════════════
PLAYIT_PROC = None

def start_playit():
    """Запускает playit отдельным процессом через proot.

    resolv.conf монтируется только если файл реально существует (иначе
    proot warning и DNS не работает). Флаг --port НЕ передаётся — эта
    сборка playit его не принимает (unexpected argument). Порт задаётся
    в самом playit при создании туннеля (local port в дашборде/интерактиве).
    Лог пишется в playit.log — без него не видно, какой local port и адрес
    туннель реально получил.
    """
    global PLAYIT_PROC
    if not os.path.exists(PLAYIT_BIN):
        log(f"playit не найден: {PLAYIT_BIN}")
        return None

    # Явный путь к resolv.conf — $PREFIX в Python не раскрывается, не expanduser.
    RESOLV = "/data/data/com.termux/files/usr/etc/resolv.conf"
    bind_arg = []
    if os.path.exists(RESOLV):
        bind_arg = ["-b", f"{RESOLV}:/etc/resolv.conf"]
    else:
        # файла нет — без bind резолв api.playit.gg упадёт в dns error: Try again
        log(f"resolv.conf не найден: {RESOLV} — создаю (8.8.8.8 / 1.1.1.1)")
        try:
            os.makedirs(os.path.dirname(RESOLV), exist_ok=True)
            with open(RESOLV, "w", encoding="utf-8") as f:
                f.write("nameserver 8.8.8.8\nnameserver 1.1.1.1\n")
            bind_arg = ["-b", f"{RESOLV}:/etc/resolv.conf"]
        except OSError as e:
            log(f"не удалось создать {RESOLV}: {e} — запуск без bind")

    # --port НЕ добавляем: бинарник этой версии его не принимает.
    args = ["proot"] + bind_arg + [PLAYIT_BIN]

    try:
        log_file = open("playit.log", "w", encoding="utf-8")
    except OSError as e:
        log(f"Не открыть playit.log: {e}")
        log_file = subprocess.DEVNULL

    try:
        PLAYIT_PROC = subprocess.Popen(args, stdout=log_file, stderr=subprocess.STDOUT)
        log(f"playit запущен, PID={PLAYIT_PROC.pid}")
        return PLAYIT_PROC
    except Exception as e:
        log(f"Не удалось запустить playit: {type(e).__name__}: {e}")
        if log_file is not subprocess.DEVNULL:
            try:
                log_file.close()
            except Exception:
                pass
        return None

def stop_playit():
    """Завершает playit при выходе из скрипта."""
    global PLAYIT_PROC
    if PLAYIT_PROC is not None and PLAYIT_PROC.poll() is None:
        log(f"Останавливаю playit (PID={PLAYIT_PROC.pid})...")
        try:
            PLAYIT_PROC.terminate()
            PLAYIT_PROC.wait(timeout=5)
        except subprocess.TimeoutExpired:
            PLAYIT_PROC.kill()
            PLAYIT_PROC.wait()
        except Exception as e:
            log(f"Ошибка остановки playit: {e}")
        PLAYIT_PROC = None

atexit.register(stop_playit)

# ═══════════════ Main ═══════════════
async def main():
    ssl_ctx = make_ssl_context()

    # 0.0.0.0 — playit приходит на локальный IP, не на 127.0.0.1
    server = await websockets.serve(
        ws_handler, "0.0.0.0", WS_PORT,
        ping_interval=PING_INTERVAL, compression=None,
        # ssl=ssl_ctx,
    )
    log(f"ws/wss-прокси на ws:// и wss://0.0.0.0:{WS_PORT}/websocket")
    log(f"цель: {TARGET_WS}")

    # playit поднимаем ПОСЛЕ того, как слушает порт — иначе туннель стучится в закрытый сокет
    # start_playit()

    await asyncio.Future()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log("Остановлено")
