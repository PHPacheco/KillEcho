from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageGrab

from .config import ScreenRegion


MATCH_RESULT_PIXEL_BUDGET = 750_000
OPAQUE_ALPHA_THRESHOLD = 224
MATCH_METHOD = cv2.TM_CCOEFF_NORMED
cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)


@dataclass(frozen=True)
class MatchResult:
    detected: bool
    score: float
    x: int | None = None
    y: int | None = None
    width: int | None = None
    height: int | None = None
    scale: float | None = None


@dataclass(frozen=True)
class PreparedTemplate:
    rgba: np.ndarray
    base_height: int


@dataclass(frozen=True)
class ScaledTemplate:
    color: np.ndarray
    mask: np.ndarray
    scale: float


def prepare_template(image_path: Path, height: int) -> PreparedTemplate:
    with Image.open(image_path) as source:
        image = source.convert("RGBA")
        alpha = image.getchannel("A")
        opaque = alpha.point(lambda value: 255 if value >= OPAQUE_ALPHA_THRESHOLD else 0)
        alpha_box = opaque.getbbox()
        if not alpha_box:
            raise ValueError(f"Template has no opaque pixels: {image_path}")
        image = image.crop(alpha_box)
        rgba = np.asarray(image).copy()

    return PreparedTemplate(rgba=rgba, base_height=height)


def build_scales(minimum: float, maximum: float, step: float) -> tuple[float, ...]:
    count = round((maximum - minimum) / step)
    values = [minimum + index * step for index in range(count + 1)]
    if not values or values[-1] < maximum - 1e-6:
        values.append(maximum)
    return tuple(round(value, 4) for value in values)


def iter_match_strips(
    haystack: np.ndarray,
    template_width: int,
    template_height: int,
    result_pixel_budget: int = MATCH_RESULT_PIXEL_BUDGET,
):
    """Yield overlapping image strips while bounding match-result allocations."""
    result_width = haystack.shape[1] - template_width + 1
    result_height = haystack.shape[0] - template_height + 1
    if result_width <= 0 or result_height <= 0:
        return

    result_rows_per_strip = max(1, result_pixel_budget // result_width)
    for result_y in range(0, result_height, result_rows_per_strip):
        rows = min(result_rows_per_strip, result_height - result_y)
        image_bottom = result_y + rows + template_height - 1
        yield result_y, haystack[result_y:image_bottom]


class ScreenMatcher:
    def __init__(
        self,
        image_path: Path,
        template_height: int,
        confidence: float,
        scale_min: float,
        scale_max: float,
        scale_step: float,
        region: ScreenRegion | None,
    ) -> None:
        self.template = prepare_template(image_path, template_height)
        self.confidence = confidence
        self.scales = build_scales(scale_min, scale_max, scale_step)
        self.scaled_templates = tuple(self._scale_template(scale) for scale in self.scales)
        self.region = region

    def _scale_template(self, scale: float) -> ScaledTemplate:
        source_height, source_width = self.template.rgba.shape[:2]
        height = max(1, round(self.template.base_height * scale))
        width = max(1, round(source_width * height / source_height))
        interpolation = cv2.INTER_AREA if height < source_height else cv2.INTER_CUBIC
        rgba = cv2.resize(self.template.rgba, (width, height), interpolation=interpolation)
        color = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2BGR)
        mask = np.where(rgba[:, :, 3] >= OPAQUE_ALPHA_THRESHOLD, 255, 0).astype(np.uint8)
        if cv2.countNonZero(mask) == 0:
            raise ValueError("Scaled template alpha mask is empty.")
        return ScaledTemplate(color=color, mask=mask, scale=scale)

    def _screenshot(self) -> np.ndarray:
        bbox = None
        if self.region:
            bbox = (
                self.region.x,
                self.region.y,
                self.region.x + self.region.width,
                self.region.y + self.region.height,
            )
        with ImageGrab.grab(bbox=bbox, all_screens=False) as screenshot:
            with screenshot.convert("RGB") as rgb:
                return cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)

    def scan(self) -> MatchResult:
        haystack = self._screenshot()
        best = MatchResult(False, 0.0)
        origin_x = self.region.x if self.region else 0
        origin_y = self.region.y if self.region else 0

        for scaled in self.scaled_templates:
            height, width = scaled.color.shape[:2]
            if width > haystack.shape[1] or height > haystack.shape[0]:
                continue

            for strip_y, strip in iter_match_strips(haystack, width, height):
                result = cv2.matchTemplate(strip, scaled.color, MATCH_METHOD, mask=scaled.mask)
                np.nan_to_num(result, copy=False, nan=-1.0, posinf=-1.0, neginf=-1.0)
                _, score, _, location = cv2.minMaxLoc(result)
                if score > best.score:
                    best = MatchResult(
                        detected=score >= self.confidence,
                        score=float(score),
                        x=origin_x + location[0],
                        y=origin_y + strip_y + location[1],
                        width=width,
                        height=height,
                        scale=scaled.scale,
                    )
        return best
