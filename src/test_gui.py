# -*- coding: utf-8 -*-
"""Смок-тест GUI: строит окно приложения и закрывает его через 2 секунды."""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tkinter as tk  # noqa: E402

_orig_tk = tk.Tk


def auto_close_tk():
    root = _orig_tk()
    root.after(2000, root.destroy)
    return root


tk.Tk = auto_close_tk

import app  # noqa: E402

try:
    app.run_gui()
    print("GUI constructed OK")
except Exception as e:
    import traceback
    traceback.print_exc()
    sys.exit(1)
