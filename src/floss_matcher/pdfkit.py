# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Drawing chart pages with Apple's PDFKit, for iOS where pypdfium2 has no build."""

from ctypes import cast, c_double, c_size_t, c_uint32, c_void_p, create_string_buffer

from pypdf import PdfReader
from rubicon.objc import ObjCClass
from rubicon.objc.runtime import load_library
from rubicon.objc.types import ctype_for_encoding

from floss_matcher.glyphs import page_glyphs

load_library("PDFKit")
_graphics = load_library("CoreGraphics")
_PDFDocument = ObjCClass("PDFDocument")
_NSURL = ObjCClass("NSURL")

_CROP_BOX = 1
_NO_ALPHA_LAST = 5  # kCGImageAlphaNoneSkipLast: rows of RGBX

_graphics.CGColorSpaceCreateDeviceRGB.restype = c_void_p
_graphics.CGBitmapContextCreate.restype = c_void_p
_graphics.CGBitmapContextCreate.argtypes = [c_void_p, c_size_t, c_size_t, c_size_t, c_size_t, c_void_p, c_uint32]
_graphics.CGContextSetRGBFillColor.argtypes = [c_void_p, c_double, c_double, c_double, c_double]
_graphics.CGContextScaleCTM.argtypes = [c_void_p, c_double, c_double]
_graphics.CGContextRelease.argtypes = [c_void_p]
_graphics.CGColorSpaceRelease.argtypes = [c_void_p]


class Document:
    def __init__(self, path):
        self._document = _PDFDocument.alloc().initWithURL(_NSURL.fileURLWithPath(str(path)))
        if self._document is None:
            raise ValueError("that file couldn't be read as a PDF")
        self._reader = PdfReader(str(path))
        if self._reader.is_encrypted:
            self._reader.decrypt("")

    def __len__(self):
        return int(self._document.pageCount)

    def _page(self, index):
        return self._document.pageAtIndex(index)

    def size(self, index):
        box = self._page(index).boundsForBox(_CROP_BOX)
        width, height = box.size.width, box.size.height
        return (height, width) if int(self._page(index).rotation) % 180 else (width, height)

    def chars(self, index):
        """Like chart.page_chars. Read with pypdf, because PDFKit's page text drops symbol characters."""
        return page_glyphs(self._reader, self._reader.pages[index])

    def render(self, index, scale):
        """(width, height, channels, stride, buffer) of the page on white."""
        width, height = (max(int(round(v * scale)), 1) for v in self.size(index))
        buffer = create_string_buffer(width * height * 4)
        space = _graphics.CGColorSpaceCreateDeviceRGB()
        context = _graphics.CGBitmapContextCreate(buffer, width, height, 8, width * 4, space, _NO_ALPHA_LAST)
        try:
            buffer.raw = b"\xff" * len(buffer)
            _graphics.CGContextScaleCTM(context, scale, scale)
            # rubicon wants the context as the pointer type it reads from the method's signature
            self._page(index).drawWithBox(_CROP_BOX, toContext=cast(c_void_p(context), ctype_for_encoding(b"^{CGContext=}")))
            return width, height, 4, width * 4, buffer.raw
        finally:
            _graphics.CGContextRelease(context)
            _graphics.CGColorSpaceRelease(space)

    def close(self):
        self._document = None
