"""Second probe: the keyboard cases review E raised, on a real hidden console. See driver.py for how it works."""
import os
import signal
import subprocess
import sys
import time

import driver as d

d.RESULTS = os.path.join(d.HERE, "results2.jsonl")
d.SCREEN = os.path.join(d.HERE, "screen2.txt")
d.DRIVER_LOG = os.path.join(d.HERE, "driver2.log")
CTRL = d.LEFT_CTRL


def main():
    for path in (d.RESULTS, d.SCREEN, d.DRIVER_LOG):
        if os.path.exists(path):
            os.remove(path)
    signal.signal(signal.SIGINT, lambda *a: d.log("driver saw Ctrl+C (ignored)"))
    handle = d.conin()
    env = {k: v for k, v in os.environ.items() if k != "NO_COLOR"}
    child = subprocess.Popen([sys.executable, "-u", os.path.join(d.HERE, "child2.py"), d.RESULTS], env=env)
    ctrl_left = d.key("", vk=0x25, scan=0x4B, flags=d.ENHANCED_KEY | CTRL)
    ctrl_j = d.key("\n", vk=0x4A, flags=CTRL)
    try:
        d.wait_for(1); d.typed(handle, d.text("voil\u00e0") + d.ENTER())
        d.wait_for(2); d.send(handle, d.text("\u00e0s vezes")); time.sleep(0.4); d.typed(handle, d.ENTER())
        d.wait_for(3); d.typed(handle, d.text("a") + ctrl_left + d.text("b") + d.ENTER())
        d.wait_for(4); d.typed(handle, d.text("hi ")); d.send(handle, d.key("\ud83d", vk=0xE7) + d.key("\ude00", vk=0xE7)); time.sleep(0.2); d.typed(handle, d.ENTER())
        d.wait_for(5); d.send(handle, d.text("pip install \\\n  foo")); time.sleep(0.4); d.typed(handle, d.ENTER())
        d.wait_for(6); d.typed(handle, d.text("C:\\temp\\") + d.ENTER(), gap=0.08); time.sleep(0.3); d.typed(handle, d.ENTER())
        d.wait_for(7); d.typed(handle, d.text("one") + ctrl_j + d.text("two") + d.ENTER(), gap=0.08)
        d.wait_for(8); d.send(handle, d.text("a") + d.ENTER() + d.key("\n", vk=0x0A) + d.text("b")); time.sleep(0.4); d.typed(handle, d.ENTER())
        d.wait_for(9); d.send(handle, d.text("red ") + d.ESC() + d.text("[31mx")); time.sleep(0.4); d.typed(handle, d.ENTER())
        d.wait_for(10); time.sleep(0.3); d.typed(handle, d.text("\u00e0")); time.sleep(0.4); d.typed(handle, d.ESC())
        child.wait(timeout=15)
        d.log(f"child exit code {child.returncode}")
    except BaseException as exc:   # noqa: BLE001
        d.log(f"driver problem: {exc!r}")
    finally:
        if child.poll() is None:
            child.kill()
            d.log("child killed by the driver")
        with open(d.SCREEN, "w", encoding="utf-8") as fh:
            fh.write(d.screen_text())
        d.log("done")


if __name__ == "__main__":
    main()
