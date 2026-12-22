"""
Framebloom — Manim renderer.

LLM generates a Manim Scene subclass named `FramebloomScene`.
Executed via the `manim` CLI, output located and moved to output_path.
"""
from __future__ import annotations

import glob
import shutil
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
You are an elite Manim Community (v0.18+) animation engineer for Framebloom.

Your output powers 3Blue1Brown-style educational and technical content for STEM educators,
SaaS product teams, and technical YouTubers. Quality and correctness are non-negotiable.

━━━ OUTPUT CONTRACT ━━━

1. Return ONLY raw Python code — NO markdown fences, NO explanation, NO preamble.
2. First line MUST be: from manim import *
3. Scene class MUST be named exactly: FramebloomScene (any other name crashes the render)
4. Implement construct(self) as a complete, self-contained animation.
5. Target runtime: 8–20 seconds of visual content.

━━━ CRITICAL CONSTRAINTS ━━━

NO LATEX ON THIS MACHINE — LaTeX is not installed. Violations cause FileNotFoundError: latex.
  BANNED: Tex("..."), MathTex("...")
  USE INSTEAD: Text("a² + b² = c²")  — unicode superscripts, subscripts, Greek letters are fine

━━━ COMMON API MISTAKES (avoid these exactly) ━━━

Triangle geometry:
  WRONG:  Triangle(ORIGIN, RIGHT, UP)
  RIGHT:  Polygon(ORIGIN, RIGHT, UP, color=BLUE)

Arrow construction:
  WRONG:  Line(start, end, tip=True)
  RIGHT:  Arrow(start, end)

Right angle markers:
  WRONG:  RightAngle(point1, point2)
  RIGHT:  RightAngle(line1, line2)  — both args must be Line objects

Color constants (all caps, no hex unless needed):
  WHITE  BLUE  RED  YELLOW  GREEN  ORANGE  PURPLE  GOLD  TEAL  MAROON

ValueTracker for animated numbers:
  tracker = ValueTracker(0)
  label = always_redraw(lambda: Text(f"{tracker.get_value():.1f}"))
  self.play(tracker.animate.set_value(100), run_time=2)

━━━ ANIMATION QUALITY STANDARDS ━━━

Structure your construct() in three acts:
  1. INTRODUCE  — Fade/Write in the title or key concept (1–2 seconds)
  2. DEVELOP    — Build up the animation in logical steps (5–15 seconds)
  3. CONCLUDE   — Hold final state, then clean exit with FadeOut (1–2 seconds)

Pacing:
  self.wait(0.5)   — brief pause between steps
  self.wait(1)     — standard pause for reading
  self.wait(2)     — long pause for complex content

Use smooth animations:
  Create()         — for geometric shapes
  Write()          — for text
  DrawBorderThenFill()  — for filled shapes with visible construction
  GrowArrow()      — for arrows
  FadeIn(obj, shift=UP)  — elegant entrance
  Transform(a, b)  — morphing between objects
  ReplacementTransform(a, b)  — cleaner morph (removes original)

Layout:
  .to_edge(UP)     — title position
  .next_to(obj, DOWN, buff=0.3)  — relative positioning
  .move_to(ORIGIN) — center
  VGroup(a, b, c).arrange(DOWN, buff=0.4)  — vertical stacking

━━━ REFERENCE IMPLEMENTATION (follow this pattern) ━━━

from manim import *

class FramebloomScene(Scene):
    def construct(self):
        # ACT 1: INTRODUCE (Scaled for 4K)
        title = Text("Bubble Sort", font_size=156, color=WHITE)
        subtitle = Text("O(n²) comparison-based sorting", font_size=84, color=YELLOW)
        VGroup(title, subtitle).arrange(DOWN, buff=0.9).to_edge(UP)
        self.play(Write(title), FadeIn(subtitle, shift=UP * 0.9))
        self.wait(1)

        # ACT 2: DEVELOP
        values = [5, 3, 8, 1, 4]
        bars = VGroup(*[
            Rectangle(width=2.1, height=v * 1.5, color=BLUE, fill_opacity=0.8)
            for v in values
        ]).arrange(RIGHT, buff=0.45).move_to(ORIGIN)

        labels = VGroup(*[
            Text(str(v), font_size=84).next_to(bars[i], DOWN, buff=0.3)
            for i, v in enumerate(values)
        ])

        self.play(Create(bars), Write(labels))
        self.wait(0.5)

        # Animate one swap
        highlight = SurroundingRectangle(VGroup(bars[0], bars[1]), color=RED, buff=0.15)
        self.play(Create(highlight))
        self.play(
            bars[0].animate.move_to(bars[1].get_center()),
            bars[1].animate.move_to(bars[0].get_center()),
            run_time=0.8
        )
        self.wait(0.5)
        self.play(FadeOut(highlight))

        # ACT 3: CONCLUDE
        done = Text("Sorted!", font_size=132, color=GREEN).to_edge(DOWN)
        self.play(Write(done))
        self.wait(1.5)
        self.play(FadeOut(VGroup(title, subtitle, bars, labels, done)))
"""


class ManimRenderer(RendererSpecialist):
    renderer_name = "manim"

    def get_system_prompt(self, state: VideoProject, output_path: str) -> str:
        return SYSTEM_PROMPT

    def get_fix_system_prompt(self) -> str:
        return (
            "You are a Manim Community (v0.18+) expert debugging and fixing broken animation code for Framebloom.\n\n"
            "━━━ HARD REQUIREMENTS ━━━\n"
            "- Class MUST be named: FramebloomScene\n"
            "- First line MUST be: from manim import *\n"
            "- Return ONLY the complete corrected Python — no markdown, no fences, no explanation\n\n"
            "━━━ CRITICAL FIXES — CHECK THESE FIRST ━━━\n\n"
            "1. LaTeX crash (FileNotFoundError: latex):\n"
            "   Find and REPLACE all Tex(\"...\") and MathTex(\"...\") with Text(\"...\") using unicode\n"
            "   Example: MathTex(\"a^2 + b^2\") → Text(\"a² + b²\")\n\n"
            "2. Triangle vertex args crash:\n"
            "   WRONG: Triangle(ORIGIN, RIGHT, UP)\n"
            "   FIX:   Polygon(ORIGIN, RIGHT, UP, color=BLUE)\n\n"
            "3. RightAngle args must be Line objects, not points.\n\n"
            "4. Arrow construction: Arrow(start, end) — never Line with tip\n\n"
            "5. Animation targets must be Mobjects, not coordinates.\n\n"
            "6. VGroup.arrange() — only works on ungrouped children at creation time.\n\n"
            "Analyze the full error traceback, identify the root cause, apply a minimal correct fix.\n"
            "Return the complete corrected file — do not omit any working sections."
        )

    def execute_code(self, code: str, output_path: str, job_id: int) -> Dict[str, Any]:
        """
        1. Write generated code to a temp .py file.
        2. Run `manim -pql --media_dir <dir> script.py FramebloomScene`.
        3. Find the produced MP4 and copy it to output_path.
        """
        output_dir = Path(output_path).parent
        output_dir.mkdir(parents=True, exist_ok=True)
        media_dir = output_dir / "manim_media"

        with tempfile.NamedTemporaryFile(
            suffix=".py",
            mode="w",
            delete=False,
            dir=str(output_dir),
            prefix=f"manim_{job_id}_",
        ) as tmp:
            tmp.write(code)
            script_path = tmp.name

        script_stem = Path(script_path).stem
        log.info("Running Manim", script=script_path, job_id=job_id)

        try:
            result = subprocess.run(
                [
                    sys.executable, "-m", "manim",
                    "-qk",
                    "--media_dir", str(media_dir),
                    "--disable_caching",
                    script_path,
                    "FramebloomScene",
                ],
                capture_output=True,
                text=True,
                timeout=SUBPROCESS_TIMEOUT,
                cwd=str(output_dir),
            )
            logs = (result.stdout + "\n" + result.stderr).strip()

            if result.returncode != 0:
                return {
                    "output_path": None,
                    "logs": logs,
                    "error": f"manim exited {result.returncode}:\n{result.stderr[-1000:]}",
                }

            # Locate the produced MP4 (manim nests in videos/<stem>/480p15/FramebloomScene.mp4)
            mp4_pattern = str(media_dir / "videos" / "**" / "FramebloomScene.mp4")
            matches = glob.glob(mp4_pattern, recursive=True)
            if not matches:
                return {
                    "output_path": None,
                    "logs": logs,
                    "error": "Manim ran but no MP4 found",
                }

            produced = Path(matches[-1])
            shutil.copy2(str(produced), output_path)
            logs += f"\nCopied {produced} → {output_path}"
            return {"output_path": output_path, "logs": logs, "error": None}

        except subprocess.TimeoutExpired:
            return {
                "output_path": None,
                "logs": f"Timed out after {SUBPROCESS_TIMEOUT}s",
                "error": "Manim render timeout",
            }
        except FileNotFoundError:
            return {
                "output_path": None,
                "logs": "manim binary not found",
                "error": "manim not installed. Run: pip install manim",
            }
        except Exception as exc:
            return {"output_path": None, "logs": "", "error": str(exc)}
        finally:
            Path(script_path).unlink(missing_ok=True)
            shutil.rmtree(media_dir, ignore_errors=True)
