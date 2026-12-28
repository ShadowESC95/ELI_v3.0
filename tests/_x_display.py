"""A real X server for one test (Xvfb): input tools act on it, never on this machine's desktop."""
import os
import shutil
import subprocess
import sys

_PYAUTOGUI = {"pyautogui", "pymsgbox", "pytweening", "pyscreeze", "mouseinfo"}


def _keysym_name(keysym: int) -> str:
    from Xlib import XK
    return next((name[3:] for name in dir(XK) if name.startswith("XK_") and getattr(XK, name) == keysym), str(keysym))


class XDisplay:
    def __init__(self):
        read, write = os.pipe()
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

    def received(self) -> list:
        """What the windows got since last asked, as (window id, kind, detail): ("key", keysym name),
        ("button", n), or ("close", None) for a window manager asking the window to close."""
        from Xlib import X
        self.x.sync()
        delete = self.x.intern_atom("WM_DELETE_WINDOW")
        got = []
        while self.x.pending_events():
            event = self.x.next_event()
            if event.type == X.KeyPress:
                got.append((event.window.id, "key", _keysym_name(self.x.keycode_to_keysym(event.detail, 0))))
            elif event.type == X.ButtonPress:
                got.append((event.window.id, "button", event.detail))
            elif event.type == X.ClientMessage and event.data[1][0] == delete:
                got.append((event.window.id, "close", None))
        return got

    def presses(self) -> list:
        """received() without the window: ("key", keysym), ("button", n), ("close", window id)."""
        return [(kind, wid if kind == "close" else detail) for wid, kind, detail in self.received()]

    def start_window_manager(self):
        """openbox on this display, once it has started: it runs its --startup command then. A window
        mapped before that is lost (openbox has taken the screen but drops the request). metacity where there is no
        openbox: it has started once it says so on the root window."""
        env = {**os.environ, "DISPLAY": self.name}
        if not shutil.which("openbox"):
            self.wm = subprocess.Popen([shutil.which("metacity"), "--sm-disable", "--no-composite"], env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            said = self.x.intern_atom("_NET_SUPPORTING_WM_CHECK")
            if self.until(lambda: self.x.screen().root.get_full_property(said, 0)):
                return
            raise RuntimeError("metacity did not start")
        ready = "x-display-wm-ready"
        self.wm = subprocess.Popen([shutil.which("openbox"), "--startup", f"echo {ready}"], env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for line in self.wm.stdout:
            if line.strip() == ready:
                return
        raise RuntimeError("openbox did not start")

    def app_window(self, title: str, wm_class: str):
        """A top-level window as an app opens one (name, class, machine), once the window manager (if one
        runs) lists it."""
        import socket
        from Xlib import Xatom
        screen = self.x.screen()
        from Xlib import X
        win = screen.root.create_window(20, 20, 300, 200, 0, screen.root_depth, event_mask=X.KeyPressMask)
        win.set_wm_name(title)
        win.change_property(self.x.intern_atom("_NET_WM_NAME"), self.x.intern_atom("UTF8_STRING"), 8, title.encode())
        win.set_wm_class(wm_class.lower(), wm_class)
        win.set_wm_client_machine(socket.gethostname())
        win.set_wm_protocols([self.x.intern_atom("WM_DELETE_WINDOW")])
        win.map()
        self.x.sync()
        listed = self.x.intern_atom("_NET_CLIENT_LIST")
        if getattr(self, "wm", None) and not self.until(lambda: win.id in (getattr(screen.root.get_full_property(listed, Xatom.WINDOW), "value",
                                                     None) or ())):
            raise RuntimeError(f"the window manager did not take {title!r}")
        return win

    def state(self, win) -> set:
        """The window manager's _NET_WM_STATE of a window, as atom names."""
        from Xlib import Xatom
        self.x.sync()
        prop = win.get_full_property(self.x.intern_atom("_NET_WM_STATE"), Xatom.ATOM)
        return {self.x.get_atom_name(a) for a in (prop.value if prop else ())}

    def active(self) -> int:
        """The window the window manager says has the focus (_NET_ACTIVE_WINDOW)."""
        from Xlib import Xatom
        self.x.sync()
        prop = self.x.screen().root.get_full_property(self.x.intern_atom("_NET_ACTIVE_WINDOW"), Xatom.WINDOW)
        return prop.value[0] if prop else 0

    def position(self, win) -> tuple:
        """Where a window's top-left corner is on the screen."""
        at = win.translate_coords(self.x.screen().root, 0, 0)
        return -at.x, -at.y

    def until(self, check, seconds: float = 5.0) -> bool:
        """Whether `check()` comes true within `seconds`: the window manager acts on a request after the
        tool that sent it has exited."""
        import time
        end = time.monotonic() + seconds
        while not check():
            if time.monotonic() > end:
                return False
            time.sleep(0.02)
        return True

    def close(self):
        if getattr(self, "wm", None):
            self.wm.terminate()
            self.wm.communicate()
        self.x.close()
        self.server.terminate()
        self.server.wait()
        for name in set(sys.modules) - self._modules:
            if name.split(".")[0].lower() in _PYAUTOGUI:
                del sys.modules[name]
