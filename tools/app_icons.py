"""Makes every size of the app icon from assets/app-icon.svg (or .png): run after changing it.

    python tools/app_icons.py
"""
import base64
import struct
from pathlib import Path

from playwright.sync_api import sync_playwright

ASSETS = Path(__file__).parent.parent / "assets"
OUT = ASSETS / "app-icon"
IOS = [20, 29, 40, 58, 60, 76, 80, 87, 120, 152, 167, 180, 640, 1024, 1280, 1920]
ANDROID = {"round": [48, 72, 96, 144, 192], "square": [48, 72, 96, 144, 192, 320, 480, 640, 960, 1280],
           "adaptive": [108, 162, 216, 324, 432]}
ICNS = {b"ic07": 128, b"ic08": 256, b"ic09": 512, b"ic10": 1024, b"ic11": 32, b"ic12": 64, b"ic13": 256, b"ic14": 512}
ICO = [16, 32, 48, 64, 128, 256]


def main():
    source = next(p for p in (ASSETS / "app-icon.png", ASSETS / "app-icon.svg") if p.exists())
    kind = "png" if source.suffix == ".png" else "svg+xml"
    uri = f"data:image/{kind};base64,{base64.b64encode(source.read_bytes()).decode()}"
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")  # the installed Chrome, as the tests use
        page = browser.new_page()

        def png(size, shape="square"):
            # Android crops adaptive icons hard, so the artwork sits inside the middle of them.
            art = round(size * 0.66) if shape == "adaptive" else size
            radius = "50%" if shape == "round" else "0"
            page.set_viewport_size({"width": size, "height": size})
            page.set_content(f'<body style="margin:0;display:flex;align-items:center;justify-content:center;height:{size}px">'
                             f'<img src="{uri}" style="width:{art}px;height:{art}px;border-radius:{radius}">')
            page.wait_for_function("document.images[0].complete")
            return page.screenshot(omit_background=True)

        for size in IOS:
            (OUT / f"stitcharr-{size}.png").write_bytes(png(size))
        for shape, sizes in ANDROID.items():
            for size in sizes:
                (OUT / f"stitcharr-{shape}-{size}.png").write_bytes(png(size, shape))
        icns = b"".join(tag + struct.pack(">I", len(data) + 8) + data for tag, data in ((t, png(s)) for t, s in ICNS.items()))
        (OUT / "stitcharr.icns").write_bytes(b"icns" + struct.pack(">I", len(icns) + 8) + icns)
        images = [(s, png(s)) for s in ICO]
        offset, entries = 6 + 16 * len(images), b""
        for size, data in images:
            entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
            offset += len(data)
        (OUT / "stitcharr.ico").write_bytes(struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(d for _, d in images))
        browser.close()
    print(f"wrote {len(list(OUT.iterdir()))} files to {OUT}")


if __name__ == "__main__":
    main()
