# JPEG colour fixtures

Use these images with [board_hw_colour.py](../../board_hw_colour.py). Each one
has the same eight colour bars, and the greyscale image has their JPEG luma
values. The near-black and near-white bars exercise the ends of the full JPEG
range. The `bars_` images are 127×24, for an odd width, and the `tall_` ones are
128×29, for an odd height. The engine takes only a JPEG whose width times height
is a multiple of 8, so no image is odd both ways. The 640×480 images are for
timing.

Regenerate the files from this directory with Pillow installed.

```python
from PIL import Image, ImageDraw

bars = [
    (0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0),
    (0, 0, 255), (15, 15, 15), (239, 239, 239), (128, 128, 128),
]

def make_bars(width, height):
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    for i, colour in enumerate(bars):
        draw.rectangle((i * width // 8, 0, (i + 1) * width // 8 - 1, height - 1), fill=colour)
    return image

SAMPLINGS = (("444", 0), ("422", 1), ("420", 2))
small = make_bars(128, 24).crop((0, 0, 127, 24))
for name, subsampling in SAMPLINGS:
    small.save(f"bars_{name}.jpg", quality=100, subsampling=subsampling)
    make_bars(128, 29).save(f"tall_{name}.jpg", quality=100, subsampling=subsampling)
    make_bars(640, 480).save(f"timing_{name}.jpg", quality=100, subsampling=subsampling)
small.convert("L").save("bars_grey.jpg", quality=100)
```
