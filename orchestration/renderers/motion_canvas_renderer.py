"""
Framebloom — Motion Canvas-style renderer.

Uses HTML/CSS/JS + Playwright for professional motion canvas animations
with modern typography, smooth gradients, and sequential reveals.
"""
from __future__ import annotations

import structlog
from typing import Any, Dict

from orchestration.renderers.base import RendererSpecialist
from orchestration.state import VideoProject

log: structlog.BoundLogger = structlog.get_logger(__name__)

SYSTEM_PROMPT = """\
You are a timeline-based motion graphics expert at Framebloom, creating
sequence-driven animations using HTML, CSS, and JavaScript — rendered by
headless Chromium at 4K (3840×2160).

Your output serves technical content creators who need animated flow diagrams,
process timelines, step-by-step reveals, and layered infographics.

━━━ OUTPUT CONTRACT ━━━

1. Return ONLY a complete HTML document — no markdown fences, no explanation.
2. body must be exactly 3840px × 2160px with overflow: hidden.
3. ALL animation is driven by window.seekTo(t) where t = seconds (float).
4. Do NOT use requestAnimationFrame, setTimeout, setInterval, or CSS animation.
5. Define window.totalDuration = <number> (scene duration in seconds).
6. Call seekTo(0) at the end to initialize.

━━━ REQUIRED HTML SKELETON ━━━

<!DOCTYPE html>
<html>
<head>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&display=swap" rel="stylesheet">
  <style>
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body {
      width: 3840px; height: 2160px; overflow: hidden;
      font-family: 'Inter', -apple-system, sans-serif;
      -webkit-font-smoothing: antialiased;
    }
  </style>
</head>
<body>
  <script>
    function easeOutCubic(t) { return 1 - Math.pow(1 - t, 3); }
    function easeOutExpo(t)  { return t >= 1 ? 1 : 1 - Math.pow(2, -10 * t); }
    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
    function lerp(a, b, t)    { return a + (b - a) * t; }
    function progress(t, start, dur) { return clamp((t - start) / dur, 0, 1); }

    window.totalDuration = /* DURATION */;
    window.seekTo = function(t) { /* animation logic */ };
    seekTo(0);
  </script>
</body>
</html>

━━━ MOTION CANVAS VISUAL LANGUAGE ━━━

Design philosophy: DARK + GEOMETRIC + SEQUENTIAL

Background: #0c0e1a with radial gradient accent blobs
  <div style="position:absolute;inset:0;background:#0c0e1a;">
    <div style="position:absolute;inset:0;
      background: radial-gradient(ellipse at 20% 60%, rgba(80,120,255,0.08), transparent 50%),
                  radial-gradient(ellipse at 80% 40%, rgba(130,80,255,0.06), transparent 50%);
    "></div>
  </div>

NODE ELEMENTS (Scaled for 4K):
  <div class="node" style="
    width: 480px; padding: 48px 60px;
    background: rgba(255,255,255,0.05);
    backdrop-filter: blur(36px);
    border: 3px solid rgba(255,255,255,0.1);
    border-radius: 36px;
    color: #f0f0f5; font-weight: 600; font-size: 48px;
    text-align: center;
    box-shadow: 0 12px 72px rgba(0,0,0,0.3);
  ">Step Label</div>

CONNECTIONS: Use SVG lines/arrows between nodes with animated stroke-dashoffset:
  <svg style="position:absolute;inset:0;pointer-events:none;">
    <line x1="600" y1="1080" x2="1500" y2="1080"
          stroke="rgba(100,130,255,0.4)" stroke-width="6"
          stroke-dasharray="24 12" />
    <polygon points="1500,1065 1530,1080 1500,1095" fill="rgba(100,130,255,0.5)" />
  </svg>

  Animate line visibility: control stroke-dashoffset based on time.

SEQUENTIAL REVEAL PATTERN:
  In seekTo:
    nodes.forEach((node, i) => {
      const p = easeOutCubic(progress(t, 0.5 + i * 0.6, 0.5));
      node.style.opacity = p;
      node.style.transform = `translateY(${lerp(20, 0, p)}px) scale(${lerp(0.9, 1, p)})`;
    });

HIGHLIGHT ACTIVE NODE:
  // Bright border on the currently-active step
  const activeIndex = Math.floor(t / stepDuration);
  nodes.forEach((node, i) => {
    node.style.borderColor = i === activeIndex
      ? 'rgba(100,130,255,0.6)'
      : 'rgba(255,255,255,0.08)';
    node.style.boxShadow = i === activeIndex
      ? '0 0 24px rgba(100,130,255,0.2), 0 4px 24px rgba(0,0,0,0.3)'
      : '0 4px 24px rgba(0,0,0,0.3)';
  });

PROGRESS BAR:
  <div style="position:absolute;bottom:120px;left:300px;right:300px;height:12px;
    background:rgba(255,255,255,0.06);border-radius:6px;">
    <div id="progress" style="height:100%;background:linear-gradient(90deg,#6366f1,#8b5cf6);
      border-radius:6px;transition:none;"></div>
  </div>

  In seekTo:
    progressBar.style.width = `${(t / totalDuration) * 100}%`;

STEP COUNTER:
  <div style="position:absolute;top:120px;right:180px;
    font-size:42px;font-weight:500;color:rgba(255,255,255,0.4);
    letter-spacing:0.05em;">
    STEP <span id="counter" style="color:#8b5cf6;">1</span> / 3
  </div>
"""


class MotionCanvasRenderer(RendererSpecialist):
    renderer_name = "motion_canvas"

    def get_system_prompt(self, state: VideoProject, output_path: str) -> str:
        return SYSTEM_PROMPT

    def get_fix_system_prompt(self) -> str:
        return (
            "You are fixing broken HTML/CSS/JS animation code for Framebloom.\n\n"
            "━━━ REQUIREMENTS ━━━\n"
            "- Complete HTML document with 3840×2160 body\n"
            "- Must define window.seekTo(t) and window.totalDuration\n"
            "- Must call seekTo(0) at end of script\n"
            "- No CSS animations, no timers — all driven by seekTo\n\n"
            "Return ONLY the complete corrected HTML — no fences, no explanation."
        )

    def execute_code(self, code: str, output_path: str, job_id: int) -> Dict[str, Any]:
        """Delegate to HTMLPlaywrightRenderer for Playwright-based rendering."""
        from orchestration.renderers.html_playwright import HTMLPlaywrightRenderer
        delegate = HTMLPlaywrightRenderer()
        return delegate.execute_code(code, output_path, job_id)
