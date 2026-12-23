"""A real X server for one test (Xvfb): input tools act on it, never on this machine's desktop."""
import os
import shutil
import subprocess
import sys

# pyautogui binds the display it is first imported under; one imported during a test is let go after it
_PYAUTOGUI = {"pyautogui", "pymsgbox", "pytweening", "pyscreeze", "mouseinfo"}


def _keysym_name(keysym: int) -> str:
    from Xlib import XK
    return next((name[3:] for name in dir(XK) if name.startswith("XK_") and getattr(XK, name) == keysym), str(keysym))


class XDisplay:
    def __init__(self):
        read, write = os.pipe()
        # -displayfd: the server picks a free display and writes its number; -noreset: the pointer stays
        # where a tool put it when that tool disconnects
        self.server = subprocess.Popen(
            [shutil.which("Xvfb"), "-displayfd", str(write), "-screen", "0", "1024x768x24", "-nolisten", "tcp",
             "-noreset"], pass_fds=(write,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(write)
        with os.fdopen(read) as out:
            number = out.readline().strip()
        if not number:
            self.server.wait()
            raise RuntimeError("Xvfb did not start")
        self.name = f":{number}"
        from Xlib import display
        self.x = display.Display(self.name)
        self._modules = set(sys.modules)

    def pointer(self) -> tuple:
        at = self.x.screen().root.query_pointer()
        return at.root_x, at.root_y

    def window(self):
        """A window over the whole screen with the keyboard focus, keeping the presses it is sent."""
        from Xlib import X
        screen = self.x.screen()
        win = screen.root.create_window(0, 0, screen.width_in_pixels, screen.height_in_pixels, 0, screen.root_depth,
                                        event_mask=X.KeyPressMask | X.ButtonPressMask)
        win.map()
        self.x.sync()
        win.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.x.sync()
        return win

    def presses(self) -> list:
        """The key and button presses the window got since last asked: ("key", keysym) or ("button", n)."""
        from Xlib import X
        self.x.sync()          # a round trip: every event sent before it has arrived
        got = []
        while self.x.pending_events():
            event = self.x.next_event()
            if event.type == X.KeyPress:
                got.append(("key", _keysym_name(self.x.keycode_to_keysym(event.detail, 0))))
            elif event.type == X.ButtonPress:
                got.append(("button", event.detail))
        return got

    def close(self):
        self.x.close()
        self.server.terminate()
        self.server.wait()
        for name in set(sys.modules) - self._modules:
            if name.split(".")[0].lower() in _PYAUTOGUI:
                del sys.modules[name]
