# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Choosing and saving files on iOS, where Toga has no file dialog of its own."""

import asyncio
import shutil
from pathlib import Path

from rubicon.objc import NSObject, ObjCClass, objc_method
from rubicon.objc.runtime import load_library

load_library("UniformTypeIdentifiers")
_Picker = ObjCClass("UIDocumentPickerViewController")
_UTType = ObjCClass("UTType")
_NSURL = ObjCClass("NSURL")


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


async def _present(app, picker):
    chosen = asyncio.get_running_loop().create_future()
    delegate = FlossPickerDelegate.alloc().init()
    _waiting[delegate.ptr.value] = (delegate, chosen)
    picker.delegate = delegate
    app.main_window._impl.native.rootViewController.presentViewController(picker, animated=True, completion=None)
    return await chosen


async def pick_file(app, types):
    """Show the Files chooser. Returns the path of a copy inside the app, or None if you back out."""
    wanted = [_UTType.typeWithIdentifier(t) for t in types]
    return await _present(app, _Picker.alloc().initForOpeningContentTypes(wanted, asCopy=True))


async def save_file(app, folder, name, data):
    """Ask where in Files to keep a new file. False if you back out."""
    folder = Path(folder)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    source = folder / (Path(name).name or "stitcharr")
    source.write_bytes(data)
    url = _NSURL.fileURLWithPath(str(source))
    return await _present(app, _Picker.alloc().initForExportingURLs([url], asCopy=True)) is not None
