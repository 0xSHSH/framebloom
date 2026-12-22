# Framebloom — renderer plugin package

from orchestration.renderers.cards import CardRenderer
from orchestration.renderers.base import RendererSpecialist
from orchestration.renderers.html_playwright import HTMLPlaywrightRenderer
from orchestration.renderers.manim_renderer import ManimRenderer
from orchestration.renderers.opencv_renderer import OpenCVRenderer

from orchestration.renderers.remotion_renderer import RemotionRenderer
from orchestration.renderers.motion_canvas_renderer import MotionCanvasRenderer

# Registry: renderer name → specialist instance
RENDERER_REGISTRY: dict[str, RendererSpecialist] = {
    "cards": CardRenderer(),
    "html_playwright": HTMLPlaywrightRenderer(),
    "manim": ManimRenderer(),
    "opencv": OpenCVRenderer(),
    # JS renderers
    "remotion": RemotionRenderer(),
    "motion_canvas": MotionCanvasRenderer(),
}

__all__ = ["RendererSpecialist", "RENDERER_REGISTRY"]
