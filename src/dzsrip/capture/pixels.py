from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageChops

@dataclass(frozen=True)
class PixelDifference:
    different_pixels: int
    total_pixels: int
    max_channel_delta: int

def compare_png_pixels(first: bytes, second: bytes) -> PixelDifference:
    with Image.open(BytesIO(first)) as image:
        first_rgb = image.convert("RGB")

    with Image.open(BytesIO(second)) as image:
        second_rgb = image.convert("RGB")

    if first_rgb.size != second_rgb.size:
        raise ValueError(
            f"image sizes differ: {first_rgb.size} != {second_rgb.size}"
        )

    difference = ImageChops.difference(first_rgb, second_rgb)
    raw = difference.tobytes()

    different_pixels = 0

    for offset in range(0, len(raw), 3):
        if raw[offset] or raw[offset + 1] or raw[offset + 2]:
            different_pixels += 1

    return PixelDifference(
        different_pixels=different_pixels,
        total_pixels=first_rgb.width * first_rgb.height,
        max_channel_delta=max(raw, default=0),
    )

def pixel_difference_is_equivalent(difference: PixelDifference) -> bool:
    return (
        difference.different_pixels <= 10
        and difference.max_channel_delta <= 64
    )

def pngs_visually_equivalent(first: bytes, second: bytes) -> bool:
    # Fast path: most comparisons need no image decoding at all.
    if first == second:
        return True

    difference = compare_png_pixels(first, second)
    return pixel_difference_is_equivalent(difference)

