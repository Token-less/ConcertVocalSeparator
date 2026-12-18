import ctypes
from pathlib import Path
import json
import os
import secrets
import socket
import threading
import time

import uvicorn
import webview
from fastapi.responses import RedirectResponse, Response

TITLE = "AI 演唱会歌声分离 V1.0"


def main():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.SetEvent.argtypes = [ctypes.c_void_p]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    show = kernel.CreateEventW(None, False, False, "Local\\ConcertVocalSeparatorShow")
    if not show:
        raise ctypes.WinError()
    if ctypes.get_last_error() == 183:
        try:
            if not kernel.SetEvent(show):
                raise ctypes.WinError()
            return 0
        finally:
            kernel.CloseHandle(show)
    stopping = threading.Event()
    handle_lock = threading.Lock()

    def release():
        with handle_lock:
            if not stopping.is_set():
                stopping.set()
                kernel.CloseHandle(show)

    try:
        return run(kernel, show, handle_lock, stopping, release)
    finally:
        release()


def run(kernel, show, handle_lock, stopping, release):
    import server
    server.cleanup()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
    secret = secrets.token_urlsafe(32)
    entry = "/" + secrets.token_urlsafe(32)

    @server.app.middleware("http")
    async def desktop(request, call_next):
        if request.headers.get("host") != origin[7:] or request.headers.get("origin", origin) != origin:
            return Response(status_code=403)
        if request.url.path == entry:
            response = RedirectResponse("/")
            response.set_cookie("desktop", secret, httponly=True, samesite="strict")
            return response
        if request.cookies.get("desktop") != secret:
            return Response(status_code=403)
        return await call_next(request)

    service = uvicorn.Server(uvicorn.Config(server.app, access_log=False, log_config=None))
    thread = threading.Thread(target=service.run, kwargs={"sockets":[sock]}, daemon=True)
    thread.start()
    while not service.started:
        if not thread.is_alive():
            raise RuntimeError("启动失败")
        time.sleep(.03)

    working = threading.Event()

    class Bridge:
        def processing(self, active):
            (working.set if active else working.clear)()

        def wheels(self):
            files = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                file_types=("PyTorch (*.whl)",))
            return server.runtime.select_wheels(files or [])

        def choose(self, multiple):
            files = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=bool(multiple),
                file_types=("音视频 (*.mp4;*.mov;*.mkv;*.webm;*.avi;*.wav;*.mp3;*.flac;*.m4a;*.aac;*.ogg)",))
            return server.offer(files or [])

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(TITLE, origin+entry, js_api=Bridge(), width=1200, height=830,
                                   min_size=(650,480), background_color="#f5f6fc")

    def dropped(e):
        files = e["dataTransfer"]["files"]
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        window.evaluate_js("window.desktopDrop("+json.dumps(server.offer(paths))+")")

    def loaded():
        window.dom.body.events.drop += dropped

    def closing():
        message = ctypes.windll.user32.MessageBoxW
        if server.storage.state["busy"]:
            message(None, "请等待数据迁移完成", TITLE, 0x40030)
            return False
        if server.gpu.locked() or working.is_set() or (server.phone.session and server.phone.session.gate.locked()):
            if message(None, "任务还在进行，确认停止并退出？", TITLE, 0x40134) != 6:
                return False
        server.runtime.cancel_install()
        for key, job in list(server.jobs.items()):
            if job["busy"]:
                server.cancel(key)
        release()
        return True

    def listen():
        while not stopping.wait(.12):
            with handle_lock:
                if stopping.is_set():
                    return
                wake = kernel.WaitForSingleObject(show, 0) == 0
            if wake and not stopping.is_set():
                window.restore()
                window.show()
                window.on_top = True
                window.on_top = False

    def closed():
        release()
        # WebView or a background thread can block interpreter shutdown.
        fallback = threading.Timer(8, os._exit, args=(0,))
        fallback.daemon = True
        fallback.start()

    window.events.closed += closed

    window.events.loaded += loaded
    window.events.closing += closing
    try:
        webview.start(listen, gui="edgechromium", icon=str(Path(__file__).with_name("app.ico")), localization={"global.quitConfirmation":"确定退出？"})
    finally:
        release()
        server.phone.close()
        service.should_exit = True
        thread.join(3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
