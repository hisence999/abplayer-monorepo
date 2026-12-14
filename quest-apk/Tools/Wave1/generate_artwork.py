"""Repaint the UI from authored geometry. Requires Pillow and resvg-py.

For a fresh emoji import, pass the upstream Twemoji v16.0.1 source tarball and
--scratch to write the matching emoji index.
"""
import argparse
import io
import json
import math
import tarfile
from pathlib import Path

from PIL import Image
from resvg_py import svg_to_bytes

HERE = Path(__file__).resolve().parent
UI = HERE.parents[1] / "Assets/ABPlayer/UI"
WHITE = "#ffffff"
HEART = "M20.4 4.9a5.1 5.1 0 0 0-7.3.1L12 6.2l-1.2-1.3a5.1 5.1 0 0 0-7.3 7.2L12 21l8.5-8.9a5.1 5.1 0 0 0-.1-7.2Z"
HEADSET = "M6.2 5h11.6c1.7 0 2.8.9 3.1 2.5l1 7.9c.2 2.1-1.2 3.6-3.2 3.6h-2.3c-1.1 0-1.7-.7-2.4-1.7l-.7-1a1.6 1.6 0 0 0-2.6 0l-.7 1c-.7 1-1.3 1.7-2.4 1.7H5.3c-2 0-3.4-1.5-3.2-3.6l1-7.9C3.4 5.9 4.5 5 6.2 5Z"


def path(d, fill="none", stroke=WHITE, width=2):
    return f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'


def rect(x, y, w, h, radius, fill, opacity=1):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" opacity="{opacity}"/>'


def circle(x, y, r, color):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>'


def gradient(name, a, b, start=1, end=1):
    return (f'<defs><linearGradient id="{name}" x2="0" y2="1" gradientUnits="objectBoundingBox">'
            f'<stop stop-color="{a}" stop-opacity="{start}"/><stop offset="1" stop-color="{b}" stop-opacity="{end}"/>'
            '</linearGradient></defs>')


def icon(name):
    if name in ("Play", "PanoramaPlay"):
        return path("M6 3.5 20 12 6 20.5Z", WHITE, WHITE, 1.2)
    if name in ("Pause", "PanoramaPause"):
        return rect(5, 3, 5, 18, 1.4, WHITE) + rect(14, 3, 5, 18, 1.4, WHITE)
    if name in ("Heart", "HeartFilled"):
        return path(HEART, "#ff545b", "#ff545b") if name.endswith("Filled") else path(HEART)
    if name in ("Back", "ChevronLeft", "PanoramaBack"):
        return path("m15 4-8 8 8 8", width=2.7)
    if name in ("HeadsetOutline", "HeadsetFilled"):
        return path(HEADSET, WHITE if name.endswith("Filled") else "none")
    if name == "Spinner":
        return path("M12 2.3a9.7 9.7 0 1 1-8.4 4.85", width=2.7)
    shapes = {
        "Search": '<circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="white" stroke-width="2.4"/>' + path("m15.4 15.4 5.4 5.4"),
        "Check": path("m3.8 12.2 5.4 5.4L20.4 6.4", width=2.8),
        "ChevronDown": path("m3.5 8 8.5 8 8.5-8", width=2.8),
        "Lock": path("M7.5 10V7a4.5 4.5 0 0 1 9 0v3") + rect(4, 9, 16, 12, 2.6, WHITE) + rect(11, 13, 2, 4.5, 1, "#333840"),
        "Home": path("m2.5 10.8 9.5-8.3 9.5 8.3h-2.4V21h-5.2v-6.7H10V21H4.9V10.8Z", WHITE, WHITE, .8),
        "Sun": circle(12, 12, 4.6, WHITE) + ''.join(f'<g transform="rotate({45*i} 12 12)">{path("M12 1.4v2.8")}</g>' for i in range(8)),
    }
    return shapes.get(name)


# Panel colors are the untinted Sprite colors. The consuming Images apply
# their own color and opacity in both UI themes.
PANELS = {
    "RoundedPanel": (30, WHITE), "TopBar": (34, "#373637"), "NavigationRail": (34, "#555556"),
    "CreatorBadge": (30, "#807e80"), "Panel": (50, "#383739"), "Button": (8, "#f5f5f5"),
    "ButtonBackground": (8, "#d7d7d7"), "SoftMask": (8, WHITE, .055),
    "BrightnessThumb": (32, WHITE), "ProgressThumb": (32, WHITE),
    "CircleMask": (128, WHITE),
    "ProjectionBadge": (32, WHITE), "ProgressTrack": (3.5, WHITE), "ProfilePanel": (44, WHITE),
    "PanoramaButton": (128, WHITE), "BottomBar": (10, WHITE), "QualityBadge": (20, "#48484b"),
    "CardHover": (30, WHITE), "SearchField": (31.5, WHITE), "FilterTab": (21, WHITE),
    "BrightnessTrack": (44, "#d9d9dc", .85), "DurationBadge": (12, "#312e30"),
    "RailMarker": (22, "#8d8b8d"),
}


def illustration(name):
    if name == "DefaultAvatar":
        return (gradient("sky", "#bacad0", "#627d88") + rect(0, 0, 56, 56, 28, "url(#sky)") +
                circle(28, 21, 9, "#f0f4f4") + path("M8 50c1-10 9-16 20-16s19 6 20 16c-12 8-27 8-40 0Z", "#e4ebec", "none"))
    if name == "DefaultCover":
        return (gradient("sky", "#253e52", "#a9c0bd") + rect(0, 0, 577, 325, 18, "url(#sky)") +
                circle(439, 75, 29, "#d9d5b5") +
                path("M0 239 101 153l52 31L260 96l141 97 61-40 115 62v110H0Z", "#617e85", "none") +
                path("m0 276 145-58 68 22 113-75 142 85 109-41v116H0Z", "#3d5b65", "none") +
                path("M0 291c104-33 147-6 224-13s201-62 353-21v68H0Z", "#294951", "none"))
    raise ValueError(name)


def draw(entry):
    w, h = entry["size"]
    name = entry["name"]
    body = icon(name)
    view = f"0 0 {w} {h}"
    if body is not None:
        view = "0 5 24 14" if name == "ChevronDown" else "0 0 24 24"
    elif name in PANELS:
        radius, color, *opacity = PANELS[name]
        body = rect(0, 0, w, h, radius, color, *opacity)
    elif name == "CardShade":
        body = gradient("shade", "#12171a", "#080a0b", 0, .98) + rect(0, 0, w, h, 6, "url(#shade)")
    elif name == "PanoramaMenu":
        body = gradient("shade", "#393b40", "#24262a") + rect(0, 0, w, h, 38, "url(#shade)")
    elif name in ("BottomLeftArc", "BottomRightArc"):
        arc = path("M5 4q3 106 115 115", width=4)
        body = arc if name == "BottomLeftArc" else f'<g transform="translate({w},0) scale(-1,1)">{arc}</g>'
    else:
        body = illustration(name)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{view}">{body}</svg>'
    scale = 4 if max(w, h) < 700 else 2
    raster = svg_to_bytes(svg_string=svg, width=w*scale, height=h*scale, skip_system_fonts=True)
    image = Image.open(io.BytesIO(raster)).convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
    folder = UI / ("Sprites" if entry["ppu"] else "Textures")
    folder.mkdir(parents=True, exist_ok=True)
    image.save(folder / (name + ".png"), compress_level=9)


def emoji(archive, scratch):
    folder = UI / "Emoji"
    folder.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as source:
        files = sorted((m for m in source if m.name.startswith("twemoji-16.0.1/assets/72x72/") and
                        m.name.endswith(".png")), key=lambda m: Path(m.name).stem)
        if len(files) != 3846:
            raise ValueError("Expected the 3846 graphics from Twemoji 16.0.1")
        # Four pixels of gutter prevent neighbouring glyphs bleeding under bilinear sampling.
        atlas = Image.new("RGBA", (4096, math.ceil(len(files)/64)*64))
        for index, member in enumerate(files):
            picture = Image.open(io.BytesIO(source.extractfile(member).read())).convert("RGBA")
            atlas.paste(picture.resize((60, 60), Image.Resampling.LANCZOS), ((index%64)*64+2, (index//64)*64+2))
        atlas.save(folder / "Twemoji.png", compress_level=9)
        (folder / "LICENSE-GRAPHICS.txt").write_bytes(source.extractfile("twemoji-16.0.1/LICENSE-GRAPHICS").read())
        (scratch / "twemoji-index.txt").write_text("\n".join(Path(m.name).stem for m in files), encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twemoji-archive", type=Path)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    for item in json.loads((HERE / "artwork.json").read_text()):
        draw(item)
    if args.twemoji_archive:
        if not args.scratch or not args.scratch.is_dir():
            parser.error("--scratch must name the migration scratch directory")
        emoji(args.twemoji_archive, args.scratch)
