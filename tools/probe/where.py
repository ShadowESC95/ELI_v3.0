"""Vulkan's own first calls on the engine's MoltenVK, one process each, so the one that ends the program is seen."""
import ctypes
import os
import subprocess
import sys

CHILD = r"""
import ctypes, glob, importlib.util, os, pathlib, sys
lib = pathlib.Path(importlib.util.find_spec("llama_cpp").origin).parent / "lib"
vk = ctypes.CDLL(str(lib / "libMoltenVK.dylib"))
def say(*a): print("###", *a, flush=True)
say("opened")
v = ctypes.c_uint32(); say("version", vk.vkEnumerateInstanceVersion(ctypes.byref(v)), hex(v.value))
class App(ctypes.Structure):
    _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("name", ctypes.c_char_p), ("v", ctypes.c_uint32),
                ("engine", ctypes.c_char_p), ("ev", ctypes.c_uint32), ("api", ctypes.c_uint32)]
class Info(ctypes.Structure):
    _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("flags", ctypes.c_uint32), ("app", ctypes.POINTER(App)),
                ("layers", ctypes.c_uint32), ("ln", ctypes.c_void_p), ("exts", ctypes.c_uint32), ("en", ctypes.c_void_p)]
app = App(0, None, b"eli", 1, None, 0, v.value)
inst = ctypes.c_void_p()
say("create", vk.vkCreateInstance(ctypes.byref(Info(1, None, 0, ctypes.pointer(app), 0, None, 0, None)), None, ctypes.byref(inst)), bool(inst))
n = ctypes.c_uint32()
say("count", vk.vkEnumeratePhysicalDevices(inst, ctypes.byref(n), None), n.value)
devs = (ctypes.c_void_p * n.value)()
vk.vkEnumeratePhysicalDevices(inst, ctypes.byref(n), devs)
for d in devs:
    props = (ctypes.c_uint8 * 4096)()
    vk.vkGetPhysicalDeviceProperties(ctypes.c_void_p(d), props)
    say("card", bytes(props[20:276]).split(b"\0")[0], "type", int.from_bytes(bytes(props[16:20]), "little"))
"""
for name, env in [("as it is", {}), ("logging all", {"MVK_CONFIG_LOG_LEVEL": "4", "MVK_CONFIG_DEBUG": "1"}),
                  ("no argument buffers", {"MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS": "0"}),
                  ("no private api", {"MVK_CONFIG_USE_METAL_PRIVATE_API": "0"})]:
    got = subprocess.run([sys.executable, "-c", CHILD], env=dict(os.environ, **env), capture_output=True, text=True)
    lines = [ln for ln in (got.stdout + got.stderr).splitlines() if "VK_" not in ln]
    print("=====", name, got.returncode, *lines, sep="\n")
