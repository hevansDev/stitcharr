# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Choosing a PDF on iOS, where Toga has no file dialog of its own."""

import asyncio

from rubicon.objc import NSObject, ObjCClass, objc_method
from rubicon.objc.runtime import load_library

load_library("UniformTypeIdentifiers")
_Picker = ObjCClass("UIDocumentPickerViewController")
_UTType = ObjCClass("UTType")


class FlossPickerDelegate(NSObject):
    @objc_method
    def documentPicker_didPickDocumentsAtURLs_(self, picker, urls) -> None:
        _finish(self, str(urls.objectAtIndex(0).path))

    @objc_method
    def documentPickerWasCancelled_(self, picker) -> None:
        _finish(self, None)


_waiting = {}  # also keeps each delegate alive: the picker only holds it weakly


def _finish(delegate, path):
    entry = _waiting.pop(delegate.ptr.value, None)
    if entry and not entry[1].done():
        entry[1].set_result(path)


async def pick_pdf(app):
    """Show the Files chooser. Returns the path of a copy inside the app, or None if you back out."""
    chosen = asyncio.get_running_loop().create_future()
    picker = _Picker.alloc().initForOpeningContentTypes([_UTType.typeWithIdentifier("com.adobe.pdf")], asCopy=True)
    delegate = FlossPickerDelegate.alloc().init()
    _waiting[delegate.ptr.value] = (delegate, chosen)
    picker.delegate = delegate
    app.main_window._impl.native.rootViewController.presentViewController(picker, animated=True, completion=None)
    return await chosen
