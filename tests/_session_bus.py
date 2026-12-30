"""A D-Bus session bus for one test (dbus-daemon), with MPRIS media players on it: playerctl and
dbus-send reach them as they reach a real player, never this machine's."""
import asyncio
import shutil
import subprocess
import threading
from urllib.parse import unquote

from dbus_fast import Variant
from dbus_fast.aio import MessageBus
from dbus_fast.service import PropertyAccess, ServiceInterface, dbus_property, method


class _Root(ServiceInterface):
    def __init__(self, player):
        super().__init__("org.mpris.MediaPlayer2")
        self.player = player

    @method()
    def Quit(self):
        self.player.asked.append("Quit")

    @method()
    def Raise(self):
        self.player.asked.append("Raise")

    @dbus_property(access=PropertyAccess.READ)
    def Identity(self) -> "s":
        return self.player.identity

    @dbus_property(access=PropertyAccess.READ)
    def CanQuit(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanRaise(self) -> "b":
        return True


class _Transport(ServiceInterface):
    """org.mpris.MediaPlayer2.Player over a Player's state."""

    def __init__(self, player):
        super().__init__("org.mpris.MediaPlayer2.Player")
        self.player = player

    def _status(self, status):
        self.player.status = status
        self.emit_properties_changed({"PlaybackStatus": status})

    @method()
    def Play(self):
        self.player.asked.append("Play")
        self._status("Playing")

    @method()
    def Pause(self):
        self.player.asked.append("Pause")
        self._status("Paused")

    @method()
    def PlayPause(self):
        self.player.asked.append("PlayPause")
        self._status("Paused" if self.player.status == "Playing" else "Playing")

    @method()
    def Stop(self):
        self.player.asked.append("Stop")
        self._status("Stopped")

    @method()
    def Next(self):
        self.player.asked.append("Next")

    @method()
    def Previous(self):
        self.player.asked.append("Previous")

    @method()
    def Seek(self, offset: "x"):
        self.player.position += offset / 1_000_000

    @dbus_property(access=PropertyAccess.READ)
    def Position(self) -> "x":
        return int(self.player.position * 1_000_000)

    @dbus_property()
    def Volume(self) -> "d":
        return self.player.volume

    @Volume.setter
    def Volume(self, value: "d"):
        self.player.volume = value

    @method()
    def OpenUri(self, uri: "s"):
        """As Spotify answers a search's address: ":" divides its parts, "/" the results' tab, which is only shown."""
        self.player.asked.append(("OpenUri", uri))
        part = uri.split(":")
        if part[:2] == ["spotify", "search"] and (found := self.player.finds.get(unquote(part[2]))):
            self.player.track = dict(found)
            self._status("Playing")

    @dbus_property(access=PropertyAccess.READ)
    def PlaybackStatus(self) -> "s":
        return self.player.status

    @dbus_property(access=PropertyAccess.READ)
    def Metadata(self) -> "a{sv}":
        track = self.player.track
        return {"mpris:trackid": Variant("o", "/org/mpris/MediaPlayer2/Track/1"),
                "xesam:title": Variant("s", track.get("title", "")),
                "xesam:artist": Variant("as", [track.get("artist", "")]),
                "xesam:album": Variant("s", track.get("album", ""))}

    @dbus_property()
    def Shuffle(self) -> "b":
        return self.player.shuffle

    @Shuffle.setter
    def Shuffle(self, value: "b"):
        self.player.asked.append(("Shuffle", value))
        if self.player.takes_shuffle:
            self.player.shuffle = value

    @dbus_property()
    def LoopStatus(self) -> "s":
        return self.player.loop

    @LoopStatus.setter
    def LoopStatus(self, value: "s"):
        self.player.asked.append(("LoopStatus", value))
        self.player.loop = value

    @dbus_property(access=PropertyAccess.READ)
    def CanPlay(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanPause(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanControl(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanGoNext(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanGoPrevious(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def CanSeek(self) -> "b":
        return True


class Player:
    """One MPRIS player: what it is playing, and every request it was sent (`asked`)."""

    def __init__(self, name, identity, status="Stopped", track=None, shuffle=False, loop="None", takes_shuffle=True, finds=None):
        self.name, self.identity = name, identity
        self.status, self.track, self.shuffle, self.loop = status, dict(track or {}), shuffle, loop
        self.takes_shuffle = takes_shuffle
        self.finds = finds or {}   # what a search for these words starts
        self.position, self.volume = 60.0, 0.7
        self.asked = []


class SessionBus:
    def __init__(self):
        self.daemon = subprocess.Popen(
            [shutil.which("dbus-daemon"), "--session", "--nofork", "--nopidfile", "--print-address=1"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.address = self.daemon.stdout.readline().strip()
        if not self.address:
            self.daemon.wait()
            raise RuntimeError("dbus-daemon did not start")
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self._connections = []

    def player(self, name: str, identity: str, **state) -> Player:
        """A player on this bus as org.mpris.MediaPlayer2.<name>."""
        player = Player(name, identity, **state)
        asyncio.run_coroutine_threadsafe(self._serve(player), self.loop).result(10)
        return player

    async def _serve(self, player):
        connection = await MessageBus(bus_address=self.address).connect()
        connection.export("/org/mpris/MediaPlayer2", _Root(player))
        connection.export("/org/mpris/MediaPlayer2", _Transport(player))
        await connection.request_name(f"org.mpris.MediaPlayer2.{player.name}")
        self._connections.append(connection)

    def close(self):
        for connection in self._connections:
            self.loop.call_soon_threadsafe(connection.disconnect)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)
        self.daemon.terminate()
        self.daemon.wait()
