"""
test_10_tools.py
================
Tests for eli.tools — image engine, news, and capability registry.
"""
import importlib


def test_platform_compat_os_aliases():
    mod = importlib.import_module("eli.utils.platform_compat")
    assert mod.normalize_platform("win32") == "windows"
    assert mod.normalize_platform("osx") == "macos"
    assert mod.normalize_platform("termux") == "android"
    assert mod.normalize_platform("freebsd") == "bsd"
