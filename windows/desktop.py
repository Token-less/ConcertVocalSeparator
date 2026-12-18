"""Entry point for the packaged Windows application."""

import os
import ctypes
import traceback
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
os.environ["PATH"] = os.pathsep.join(
    [str(ROOT / "ffmpeg"), str(ROOT / "git/cmd"), os.environ.get("PATH", "")]
)
os.environ["PYTHONNOUSERSITE"] = "1"
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ.pop("PYTHONPATH", None)
os.environ.pop("PYTHONHOME", None)

def setup_progress(action):
    import clr
    from threading import Thread
    from queue import SimpleQueue
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    from System.Drawing import Icon, Size
    from System.Windows.Forms import (
        Form, FormStartPosition, ProgressBar, Label, Timer, Application,
        ProgressBarStyle, TextBox, ScrollBars,
    )

    window = Form()
    window.Text = "AI 演唱会歌声分离 · 安装"
    window.Icon = Icon(str(ROOT / "app.ico"))
    window.StartPosition = FormStartPosition.CenterScreen
    window.ClientSize = Size(480, 165)
    window.ControlBox = False
    title, bar, detail = Label(), ProgressBar(), TextBox()
    for control, top, height in [(title, 18, 24), (bar, 48, 16), (detail, 80, 68)]:
        window.Controls.Add(control)
        control.SetBounds(20, top, 440, height)
    detail.Multiline = detail.ReadOnly = True
    detail.ScrollBars = ScrollBars.Vertical
    title.Text = "正在配置 CPU 环境"
    bar.Style = ProgressBarStyle.Marquee
    events = SimpleQueue()
    timer = Timer()
    timer.Interval = 100
    success = False

    def work():
        try:
            action(lambda *event: events.put(event))
            events.put((None, None, None))
        except Exception as exc:
            events.put(("安装失败，请关闭此窗口后重试", str(exc), 0))

    def tick(*_):
        nonlocal success
        while not events.empty():
            label, done, total = events.get()
            if label is None:
                success = True
                timer.Stop()
                window.Close()
                return
            title.Text = label
            if not total:
                timer.Stop()
                window.ControlBox = True
                bar.Style = ProgressBarStyle.Continuous
                detail.Text = done
                return
            if done is not None:
                bar.Style = ProgressBarStyle.Continuous
                bar.Value = done * 100 // total
                detail.Text = f"已下载 {done/1e6:.1f} MB / {total/1e6:.1f} MB  （{bar.Value}%）"

    timer.Tick += tick
    timer.Start()
    Thread(target=work, daemon=True).start()
    Application.Run(window)
    timer.Dispose()
    return 0 if success else 1


def main():
    global kernel, show
    option = sys.argv[1] if len(sys.argv) > 1 else ""
    if option in ("mirror", "official"):
        from prepare_models import fetch_melband
        import storage

        def initialize(notify):
            storage.init(sys.argv[2])
            fetch_melband(option, notify)
        return setup_progress(initialize)
    if option == "serve":
        from launch import main as run
        return run()
    from storage import CONFIG

    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    log = CONFIG.parent / "startup.log"
    with log.open("a", encoding="utf8") as output:
        result = subprocess.call(
            [
                ROOT / "python/python.exe",
                "-E",
                "-s",
                "-B",
                "-X",
                "utf8",
                "desktop.py",
                "serve",
            ],
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=output,
        )
    return result


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        traceback.print_exc()
        if not sys.stderr or sys.argv[1:2] in (["mirror"], ["official"]):
            ctypes.windll.user32.MessageBoxW(None, str(exc), "启动失败", 16)
        result = 1
    sys.exit(result)
