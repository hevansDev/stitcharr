# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Choosing and saving files on Android, where Toga has no file dialog of its own."""

import asyncio
import os
import shutil
from pathlib import Path


async def _ask(app, intent):
    """Shows Android's file chooser. Returns the chosen address, or None if you back out."""
    from android.app import Activity

    chosen = asyncio.get_running_loop().create_future()

    def done(code, data):
        if not chosen.done():
            chosen.set_result(data.getData() if code == Activity.RESULT_OK and data else None)

    app._impl.start_activity(intent, on_complete=done)
    return await chosen


async def pick_photo(app, folder):
    """Android's chooser with the camera beside the gallery. Returns a copy of the picture, or None."""
    from android.app import Activity
    from android.content import Intent
    from android.graphics import Bitmap
    from android.provider import MediaStore
    from java import jarray
    from java.io import FileOutputStream

    gallery = Intent(Intent.ACTION_GET_CONTENT)
    gallery.addCategory(Intent.CATEGORY_OPENABLE)
    gallery.setType("image/*")
    chooser = Intent.createChooser(gallery, None)
    # Without somewhere of ours to write to, the camera hands back a small preview: enough to pick a colour from.
    chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, jarray(Intent)([Intent(MediaStore.ACTION_IMAGE_CAPTURE)]))
    chosen = asyncio.get_running_loop().create_future()

    def done(code, data):
        if not chosen.done():
            chosen.set_result(data if code == Activity.RESULT_OK else None)

    app._impl.start_activity(chooser, on_complete=done)
    result = await chosen
    if result is None:
        return None
    if result.getData() is not None:
        return copy_in(app._impl.native.getContentResolver().openFileDescriptor(result.getData(), "r").detachFd(),
                       folder, "photo.jpg")
    extras = result.getExtras()
    picture = extras.get("data") if extras else None
    if picture is None:
        return None
    Path(folder).mkdir(parents=True, exist_ok=True)
    target = Path(folder) / "photo.jpg"
    out = FileOutputStream(str(target))
    picture.compress(Bitmap.CompressFormat.JPEG, 92, out)
    out.close()
    return target


async def pick_file(app, folder, mimes, fallback):
    """Ask for a file of one of these types and copy it into ``folder``. None if you back out."""
    from android.content import Intent
    from android.provider import OpenableColumns
    from java import jarray, jclass

    intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType(mimes[0] if len(mimes) == 1 else "*/*")
    if len(mimes) > 1:
        intent.putExtra(Intent.EXTRA_MIME_TYPES, jarray(jclass("java.lang.String"))(list(mimes)))
    uri = await _ask(app, intent)
    if uri is None:
        return None

    resolver = app._impl.native.getContentResolver()
    name = fallback
    cursor = resolver.query(uri, None, None, None, None)
    if cursor:
        if cursor.moveToFirst():
            column = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if column >= 0:
                name = cursor.getString(column) or name
        cursor.close()
    return copy_in(resolver.openFileDescriptor(uri, "r").detachFd(), folder, name)


async def save_file(app, name, mime, data):
    """Ask where to keep a new file and write it there. False if you back out."""
    from android.content import Intent

    intent = Intent(Intent.ACTION_CREATE_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType(mime)
    intent.putExtra(Intent.EXTRA_TITLE, name)
    uri = await _ask(app, intent)
    if uri is None:
        return False
    write_out(app._impl.native.getContentResolver().openFileDescriptor(uri, "wt").detachFd(), data)
    return True


def write_out(fd, data):
    with os.fdopen(fd, "wb") as out:
        out.write(data)


def copy_in(fd, folder, name):
    """Copy an open file into ``folder``, keeping only the file part of its name."""
    safe = Path(str(name)).name or "pattern.pdf"
    folder = Path(folder)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    target = folder / safe
    with os.fdopen(fd, "rb") as source, open(target, "wb") as copy:
        shutil.copyfileobj(source, copy)
    return target
