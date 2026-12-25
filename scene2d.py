"""Animasi 2D: latar + layer (teks, lingkaran, kotak, gambar) dengan keyframe."""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf")


def font(size: int):
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def cover(image: Image.Image, width: int, height: int) -> Image.Image:
    scale = max(width / image.width, height / image.height)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    left, top = (image.width - width) // 2, (image.height - height) // 2
    return image.crop((left, top, left + width, top + height))


def sprite(layer: dict, width: int) -> Image.Image:
    kind = layer["type"]
    color = layer.get("color", "#ffffff")
    if kind == "image":
        image = Image.open(layer["path"]).convert("RGBA")
        target = max(1, round(width * layer.get("size", 0.8)))
        return image.resize((target, max(1, round(image.height * target / image.width))), Image.LANCZOS)
    if kind == "text":
        face = font(max(8, round(width * layer.get("size", 0.08))))
        probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        box = probe.multiline_textbbox((0, 0), layer["text"], font=face, align="center")
        image = Image.new("RGBA", (round(box[2] - box[0]) + 8, round(box[3] - box[1]) + 8))
        ImageDraw.Draw(image).multiline_text((4 - box[0], 4 - box[1]), layer["text"],
                                             font=face, fill=color, align="center")
        return image
    if kind == "circle":
        side = max(2, round(width * layer.get("size", 0.2)))
        image = Image.new("RGBA", (side * 3, side * 3))
        line = max(1, round(width * layer.get("line", 0.008))) * 3
        ImageDraw.Draw(image).ellipse((0, 0, side * 3 - 1, side * 3 - 1), outline=color, width=line)
        return image.resize((side, side), Image.LANCZOS)
    if kind == "rect":
        size = (max(1, round(width * layer.get("w", 0.5))), max(1, round(width * layer.get("h", 0.01))))
        return Image.new("RGBA", size, color)
    raise ValueError(f"Jenis layer tidak dikenal: {kind}")


def at(layer: dict, second: float, duration: float) -> dict:
    start = layer.get("start", 0.0)
    end = layer.get("end", duration)
    t = min(1.0, max(0.0, (second - start) / max(end - start, 1e-6)))
    t = t * t * (3 - 2 * t)
    base = {"x": 0.5, "y": 0.5, "scale": 1.0, "opacity": 1.0}
    first = {**base, **layer.get("from", {})}
    last = {**first, **layer.get("to", {})}
    return {key: first[key] + (last[key] - first[key]) * t for key in base}


def main() -> None:
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    scene, width, height, fps = job["scene"], job["width"], job["height"], job["fps"]
    duration = scene["duration"]
    if scene.get("background_image"):
        background = cover(Image.open(scene["background_image"]).convert("RGB"), width, height)
    else:
        background = Image.new("RGB", (width, height), scene.get("background", "#0b1d2e"))
    zoom = scene.get("zoom", [1.0, 1.08 if scene.get("background_image") else 1.0])
    layers = [(layer, sprite(layer, width)) for layer in scene.get("layers", [])]
    frames = max(1, round(duration * fps))

    for index in range(frames):
        second = index / fps
        factor = zoom[0] + (zoom[1] - zoom[0]) * index / max(frames - 1, 1)
        if factor == 1.0:
            canvas = background.convert("RGBA")
        else:
            w, h = width / factor, height / factor
            box = ((width - w) / 2, (height - h) / 2, (width + w) / 2, (height + h) / 2)
            canvas = background.resize((width, height), Image.BICUBIC, box=box).convert("RGBA")
        for layer, image in layers:
            state = at(layer, second, duration)
            if state["opacity"] <= 0 or state["scale"] <= 0:
                continue
            size = (max(1, round(image.width * state["scale"])), max(1, round(image.height * state["scale"])))
            item = image if size == image.size else image.resize(size, Image.BICUBIC)
            if state["opacity"] < 1:
                item = item.copy()
                item.putalpha(item.getchannel("A").point(lambda a: int(a * state["opacity"])))
            overlay = Image.new("RGBA", canvas.size)
            overlay.paste(item, (round(state["x"] * width - size[0] / 2), round(state["y"] * height - size[1] / 2)))
            canvas = Image.alpha_composite(canvas, overlay)
        canvas.convert("RGB").save(Path(job["out"]) / f"f_{index + 1:05d}.png", compress_level=1)


if __name__ == "__main__":
    main()
