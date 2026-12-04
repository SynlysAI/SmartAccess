"""合成录制帧 + 几何 OCR 预言机（测试与演示用）。

anchor 提案改的是观测区，评测必须能看出"这个区域盖住了哪块文本"。这里把文本画进 PNG 的已知矩形，
OCR 按区域与文本框的几何重叠返回文本：ROI 覆盖某个文本框 ≥ ``min_cover`` 即读出该框文本，否则读空。

生产评测用的是站端真实 ``VisionProvider``（``run_workflow_replay`` 注入），这里只是可确定性的替身，
让测试与演示脚本在没有 OCR 引擎的机器上也能跑通 anchor 评测链路。
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass

from smartaccess.runtime.adapters.vision_stub import StubVisionProvider
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
from smartaccess.shared.contracts.anchors import AnchorDefinition, PixelRegion

__all__ = ["FrameOracleVision", "TextBox", "render_frame"]

FrameSize = tuple[int, int]
NormalizedRect = tuple[float, float, float, float]  # x, y, w, h ∈ [0, 1]


@dataclass(frozen=True, slots=True)
class TextBox:
    """帧里的一块文本：内容 + 归一化矩形。"""

    text: str
    rect: NormalizedRect


def render_frame(
    boxes: Sequence[TextBox],
    *,
    size: FrameSize = (1850, 1053),
    font_size: int = 28,
) -> bytes:
    """把文本框画成一张 PNG（白底黑字）；文本位置与 ``rect`` 一致。"""

    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    width, height = size
    try:
        font = ImageFont.load_default(size=font_size)
    except TypeError:  # pragma: no cover - 旧版 Pillow 不支持 size
        font = ImageFont.load_default()
    for box in boxes:
        x, y, w, h = box.rect
        draw.rectangle(
            [x * width, y * height, (x + w) * width, (y + h) * height],
            outline=(200, 200, 200),
        )
        draw.text((x * width + 6, y * height + 4), box.text, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FrameOracleVision(StubVisionProvider):
    """按几何重叠返回文本的 OCR 替身：ROI 盖住哪个文本框就读哪段文字。"""

    placeholder_ocr: bool = False

    def __init__(
        self,
        boxes: Sequence[TextBox],
        *,
        min_cover: float = 0.6,
    ) -> None:
        super().__init__(low_confidence_first=False)
        self._boxes = tuple(boxes)
        self._min_cover = min_cover

    def read_roi_text(
        self,
        *,
        screenshot: bytes | None,
        anchor: AnchorDefinition,
        roi: PixelRegion | None = None,
    ) -> OcrReading:
        """裁出 ROI（缺省按锚点观测区解析），返回与之重叠最多的文本框内容。"""

        if not screenshot:
            return OcrReading(roi=anchor.id, text="", confidence=0.0, detail="no frame")
        try:
            from PIL import Image

            with Image.open(io.BytesIO(screenshot)) as image:
                width, height = image.size
        except Exception as exc:  # noqa: BLE001 - 非 PNG 字节读不出文本
            return OcrReading(roi=anchor.id, text="", confidence=0.0, detail=f"undecodable frame: {exc}")
        region = roi or resolve_anchor_roi(
            anchor, None, current_width=width, current_height=height, purpose="observe"
        )
        if region is None:
            return OcrReading(roi=anchor.id, text="", confidence=0.0, detail="no observe region")
        best: tuple[float, TextBox] | None = None
        for box in self._boxes:
            cover = _coverage(box.rect, region, width, height)
            if best is None or cover > best[0]:
                best = (cover, box)
        if best is None or best[0] < self._min_cover:
            return OcrReading(roi=anchor.id, text="", confidence=0.0, detail="no text box under roi")
        return OcrReading(
            roi=anchor.id,
            text=best[1].text,
            confidence=0.95,
            detail=f"frame oracle: {best[0]:.0%} of text box",
        )


def _coverage(rect: NormalizedRect, region: PixelRegion, width: int, height: int) -> float:
    """ROI 对文本框的覆盖比例（交集面积 / 文本框面积）。"""

    bx, by, bw, bh = rect[0] * width, rect[1] * height, rect[2] * width, rect[3] * height
    ix = max(0.0, min(bx + bw, region.x + region.width) - max(bx, region.x))
    iy = max(0.0, min(by + bh, region.y + region.height) - max(by, region.y))
    area = bw * bh
    return (ix * iy) / area if area > 0 else 0.0
