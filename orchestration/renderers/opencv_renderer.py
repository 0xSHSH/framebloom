"""
Framebloom — OpenCV frame-by-frame renderer.

LLM generates Python code using cv2 + numpy to paint frames and write an MP4.
Fast renderer — good for simple text animations and transitions.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict

import structlog

from orchestration.renderers.base import RendererSpecialist, SUBPROCESS_TIMEOUT
from orchestration.state import VideoProject

log: structlog.BoundLogger = structlog.get_logger(__name__)

SYSTEM_PROMPT = """\
You are a data visualization and motion graphics expert at Framebloom, using Python OpenCV
and NumPy to create frame-by-frame animated videos.

Your output serves analysts, SaaS teams, and content creators who need animated charts,
metric dashboards, and data-driven visual stories — programmatically generated and
infinitely repeatable.

━━━ OUTPUT CONTRACT ━━━

1. Return ONLY raw Python code — no markdown fences, no explanation.
2. Imports required: import cv2, import numpy as np, import os
3. Resolution: 3840×2160 (4K) — ALWAYS. No exceptions.
4. FPS: 24
5. Codec: fourcc = cv2.VideoWriter_fourcc(*"mp4v")
6. Writer: cv2.VideoWriter(output_path, fourcc, 24, (3840, 2160))
7. output_path is pre-defined — do NOT hardcode any path.
8. Always call writer.release() as the final operation.
9. Duration: driven by scene spec (10–60 sec = 240–1440 frames @ 24fps)

━━━ ANIMATION ARCHITECTURE ━━━

Always drive animations with time, not raw frame counts:

  fps = 24
  t = frame_num / fps              # current time in seconds
  total_duration = duration_sec    # duration_sec injected by orchestrator
  total_frames = int(fps * total_duration)

Easing functions (always use these — never raw linear):
  def ease_out_cubic(t):    return 1 - (1 - t) ** 3
  def ease_in_out_quad(t):  return 2*t*t if t < 0.5 else 1 - (-2*t+2)**2/2
  def ease_out_expo(t):     return 1 - 2**(-10 * t) if t > 0 else 0

Progress clamp:
  p = np.clip((t - phase_start) / phase_duration, 0.0, 1.0)

━━━ VISUALIZATION TOOLKIT ━━━

Animated bar chart:
  # Draw bar growing from bottom, progress 0→1
  bh = int(max_bar_height * value_normalized * progress)
  cv2.rectangle(frame, (bx, bottom - bh), (bx + bar_w, bottom), color, -1)

Animated line chart:
  # Draw only the portion of the path revealed so far
  points = [(x, y), ...]
  n_visible = max(2, int(len(points) * progress))
  for i in range(1, n_visible):
      cv2.line(frame, points[i-1], points[i], (255, 200, 60), 2)

Animated counter:
  value = int(target * ease_out_cubic(progress))
  cv2.putText(frame, f"{value:,}", (x, y), cv2.FONT_HERSHEY_DUPLEX, 6.0, color, 9)

Donut / pie progress ring:
  axes = (80, 80)
  cv2.ellipse(frame, center, axes, -90, 0, int(360 * progress), color, 12)

━━━ TYPOGRAPHY RULES ━━━

Fonts: FONT_HERSHEY_DUPLEX (cleaner) or FONT_HERSHEY_SIMPLEX
Centering: (text_x, text_y) = ((w - tw) // 2, y_position)
Soft shadow: draw once in (20, 20, 20) at (x+6, y+6), then again in white at (x, y)
Size hierarchy (Scaled for 4K):
  Headline:   font_scale=6.0, thickness=9
  Subhead:    font_scale=3.6, thickness=6
  Body/label: font_scale=1.8, thickness=3

━━━ COLOR PALETTE (BGR) ━━━

  Background dark:   (18, 22, 36)
  Card surface:      (28, 34, 52)
  Primary blue:      (255, 120, 40)    →  #2878FF in RGB
  Success green:     (60, 220, 100)    →  #64DC3C in RGB
  Warning orange:    (40, 160, 255)    →  #FFA028 in RGB
  Text white:        (255, 255, 255)
  Text secondary:    (160, 170, 190)
  Grid lines:        (45, 55, 80)

━━━ STRUCTURE EVERY RENDER IN THREE PHASES ━━━

  INTRO   (first 10% of duration):  Title/header fade in
  MAIN    (10%–85%):                Core data animation (charts, counters, reveals)
  OUTRO   (85%–100%):               Hold final frame, optional fade to black
"""


class OpenCVRenderer(RendererSpecialist):
    renderer_name = "opencv"

    def get_system_prompt(self, state: VideoProject, output_path: str) -> str:
        return SYSTEM_PROMPT

    def execute_code(self, code: str, output_path: str, job_id: int) -> Dict[str, Any]:
        """Inject output_path and run as subprocess."""
        output_dir = Path(output_path).parent
        output_dir.mkdir(parents=True, exist_ok=True)

        full_code = f'output_path = r"{output_path}"\n\n' + code

        with tempfile.NamedTemporaryFile(
            suffix=".py",
            mode="w",
            delete=False,
            dir=str(output_dir),
            prefix=f"opencv_{job_id}_",
        ) as tmp:
            tmp.write(full_code)
            script_path = tmp.name

        log.info("Running OpenCV script", script=script_path, job_id=job_id)

        try:
            result = subprocess.run(
                [sys.executable, script_path],
                capture_output=True,
                text=True,
                timeout=SUBPROCESS_TIMEOUT,
                # Run from script's own dir so any relative paths in LLM code are consistent
                cwd=str(Path(script_path).parent),
            )
            logs = (result.stdout + "\n" + result.stderr).strip()
            if result.returncode != 0:
                return {
                    "output_path": None,
                    "logs": logs,
                    "error": f"Script exited {result.returncode}:\n{result.stderr[-1000:]}",
                }
            return {"output_path": output_path, "logs": logs, "error": None}

        except subprocess.TimeoutExpired:
            return {
                "output_path": None,
                "logs": f"Timed out after {SUBPROCESS_TIMEOUT}s",
                "error": "OpenCV render timeout",
            }
        except Exception as exc:
            return {"output_path": None, "logs": "", "error": str(exc)}
        finally:
            Path(script_path).unlink(missing_ok=True)
