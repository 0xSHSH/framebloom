"""
Framebloom — HTML/CSS/JS + Playwright renderer.

Generates a self-contained HTML page with JavaScript-driven animations,
renders frame-by-frame using headless Chromium (Playwright), and stitches
into an MP4 using FFmpeg.

This produces PROFESSIONAL quality output with:
  - Google Fonts (Inter, Outfit, Space Grotesk, etc.)
  - CSS gradients, glassmorphism, backdrop-filter
  - Smooth sub-pixel anti-aliased typography
  - SVG graphics and canvas particle effects
  - Box shadows, border-radius, and modern design
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict

import structlog

from orchestration.renderers.base import RendererSpecialist, SUBPROCESS_TIMEOUT
from orchestration.state import VideoProject

log: structlog.BoundLogger = structlog.get_logger(__name__)

SYSTEM_PROMPT = """\
You are an elite motion designer at Framebloom, creating broadcast-quality animated
sequences using HTML, CSS, and JavaScript — rendered by headless Chromium at 4K (3840×2160).

Your work must be indistinguishable from professional SaaS launch videos by companies
like Linear, Stripe, Vercel, and Notion. Every frame must look like it was crafted in
After Effects — not like a coding tutorial.

━━━ OUTPUT CONTRACT ━━━

1. Return ONLY a complete HTML document — no markdown fences, no explanation.
2. body must be exactly 3840px × 2160px. overflow: hidden on body.
3. ALL animation is driven by window.seekTo(t) where t = seconds (float).
4. Do NOT use requestAnimationFrame, setTimeout, setInterval, or CSS animation.
5. Define window.totalDuration = <number> (scene duration in seconds).
6. Call seekTo(0) at the end of <script> to initialize.

━━━ REQUIRED HTML SKELETON ━━━

<!DOCTYPE html>
<html>
<head>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&display=swap" rel="stylesheet">
  <style>
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body {
      width: 3840px; height: 2160px; overflow: hidden;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      -webkit-font-smoothing: antialiased;
    }
  </style>
</head>
<body>
  <!-- Content here -->
  <script>
    // ── Easing library (ALWAYS include these) ──
    function easeOutCubic(t) { return 1 - Math.pow(1 - t, 3); }
    function easeOutExpo(t)  { return t >= 1 ? 1 : 1 - Math.pow(2, -10 * t); }
    function easeInOutCubic(t) {
      return t < 0.5 ? 4*t*t*t : 1 - Math.pow(-2*t+2, 3)/2;
    }
    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
    function lerp(a, b, t)    { return a + (b - a) * t; }
    function progress(t, start, dur) { return clamp((t - start) / dur, 0, 1); }

    window.totalDuration = /* SCENE DURATION */;

    window.seekTo = function(t) {
      // Update ALL element styles based on the current time t (seconds)
    };
    seekTo(0);
  </script>
</body>
</html>

━━━ PROFESSIONAL DESIGN TECHNIQUES ━━━

BACKGROUNDS (choose one):

  Dark aurora (Linear/Vercel style — BEST for intros):
    <div id="bg" style="position:absolute;inset:0;background:#0a0a14;">
      <div style="position:absolute;inset:0;
        background: radial-gradient(ellipse at 25% 50%, rgba(120,80,255,0.18), transparent 55%),
                    radial-gradient(ellipse at 75% 30%, rgba(0,130,255,0.12), transparent 50%),
                    radial-gradient(ellipse at 50% 80%, rgba(200,50,200,0.08), transparent 50%);">
      </div>
    </div>
    In seekTo: shift gradient positions subtly using background-position

  Light clean (Apple/Notion style — BEST for dashboards):
    background: linear-gradient(160deg, #f8f9fc 0%, #eef1f8 50%, #f0eef8 100%);

  Warm gradient (Teamble AI style):
    background: linear-gradient(135deg, #1a0a2e, #2d1b69, #16213e);
    + radial-gradient blobs in pink/purple that shift over time

GLASSMORPHISM CARDS:
  .card {
    background: rgba(255, 255, 255, 0.06);
    backdrop-filter: blur(72px) saturate(1.2);
    -webkit-backdrop-filter: blur(72px) saturate(1.2);
    border: 3px solid rgba(255, 255, 255, 0.1);
    border-radius: 60px;
    box-shadow: 0 24px 96px rgba(0,0,0,0.25),
                inset 0 3px 0 rgba(255,255,255,0.1);
    padding: 96px;
  }

  Light theme card:
  .card-light {
    background: #ffffff;
    border: 1px solid rgba(0,0,0,0.06);
    border-radius: 16px;
    box-shadow: 0 4px 24px rgba(0,0,0,0.06), 0 1px 2px rgba(0,0,0,0.04);
    padding: 24px;
  }

TYPOGRAPHY (Scaled for 4K):
  Hero title:  font-weight: 800; font-size: 216px; letter-spacing: -0.03em; line-height: 1.05;
  Heading:     font-weight: 700; font-size: 144px; letter-spacing: -0.02em;
  Subtitle:    font-weight: 400; font-size: 84px; opacity: 0.6; letter-spacing: -0.01em;
  Body:        font-weight: 400; font-size: 54px; line-height: 1.6;

  Gradient text (eye-catching):
    .gradient-text {
      background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
    }

  Glow text (cinematic):
    text-shadow: 0 0 40px rgba(100,130,255,0.4), 0 0 80px rgba(100,130,255,0.15);

COLOR PALETTES:

  Tech Dark (Linear/Vercel — use for intros, branded reveals):
    --bg: #0a0a0f;  --surface: rgba(255,255,255,0.05);  --border: rgba(255,255,255,0.08);
    --accent: #6366f1;  --accent-glow: rgba(99,102,241,0.25);
    --text: #f0f0f5;  --text-muted: rgba(240,240,245,0.45);

  Light Pro (Notion/Zelios — use for dashboards, UI demos):
    --bg: #fafbfe;  --surface: #ffffff;  --border: rgba(0,0,0,0.06);
    --accent: #3b82f6;  --accent-2: #8b5cf6;
    --text: #0f172a;  --text-muted: #64748b;

━━━ ANIMATION PATTERNS (in seekTo) ━━━

  Fade + slide-up (staggered — use for revealing multiple items):
    const p = easeOutCubic(progress(t, 0.5 + i * 0.12, 0.6));
    el.style.opacity = p;
    el.style.transform = `translateY(${lerp(90, 0, p)}px)`;

  Scale-fade reveal (use for centered hero elements):
    const p = easeOutExpo(progress(t, 0.3, 0.8));
    el.style.transform = `scale(${lerp(0.9, 1, p)})`;
    el.style.opacity = p;
    el.style.filter = `blur(${lerp(8, 0, p)}px)`;

  Counter animation (use for metrics/KPIs):
    const p = easeOutExpo(progress(t, startTime, 1.5));
    el.textContent = Math.floor(lerp(0, targetValue, p)).toLocaleString() + '%';

  Typing effect:
    const p = progress(t, startTime, text.length * 0.04);
    el.textContent = text.substring(0, Math.floor(p * text.length));
    // add blinking cursor:
    cursor.style.opacity = Math.sin(t * 6) > 0 ? 1 : 0;

  Float / breathe (ambient — use during HOLD phase):
    el.style.transform = `translateY(${Math.sin(t * 1.5) * 4}px)`;

  Progress bar fill:
    const p = easeOutCubic(progress(t, startTime, 1.2));
    bar.style.width = `${p * 100}%`;

  Gradient background shift (ambient):
    const shift = Math.sin(t * 0.5) * 5;
    bg.style.backgroundPosition = `${50 + shift}% ${50 - shift}%`;

━━━ SCENE TIMELINE (4 phases) ━━━

  ESTABLISH (0–15%):   Background + ambient elements fade in
  ENTER    (15–45%):   Main content reveals (staggered slide-up, scale, blur)
  HOLD     (45–80%):   Full composition visible + subtle ambient motion
  EXIT     (80–100%):  Graceful opacity fade to 0

━━━ ABSOLUTE QUALITY RULES ━━━

✓ ALWAYS use flexbox/grid for centering — display:flex; align-items:center; justify-content:center;
✓ ALWAYS use Inter font with proper weights (don't fall back to serif)
✓ ALWAYS add letter-spacing: -0.02em to titles ≥ 36px
✓ ALWAYS add box-shadow to cards and floating elements
✓ ALWAYS add border-radius ≥ 12px on cards
✓ ALWAYS have ambient motion during HOLD phase (floating, gradient shift, pulse)
✗ NEVER use browser default fonts — always set font-family explicitly
✗ NEVER use flat solid color backgrounds without any gradient or depth
✗ NEVER skip exit animation — always fade out at the end
✗ NEVER make text smaller than 16px at 720p
✗ NEVER use harsh primary colors — always slightly desaturated or with transparency
"""


class HTMLPlaywrightRenderer(RendererSpecialist):
    renderer_name = "html_playwright"

    def get_system_prompt(self, state: VideoProject, output_path: str) -> str:
        return SYSTEM_PROMPT

    def get_fix_system_prompt(self) -> str:
        return (
            "You are fixing broken HTML/CSS/JS animation code for Framebloom.\n\n"
            "━━━ REQUIREMENTS — ALL MUST PASS ━━━\n"
            "- Must be a complete, valid HTML document\n"
            "- body must be exactly 1280px × 720px with overflow:hidden\n"
            "- Must define window.seekTo(t) — a function that takes time in seconds\n"
            "- Must define window.totalDuration as a number (scene duration)\n"
            "- Must call seekTo(0) at the end of the <script> block\n"
            "- All animation driven ONLY by seekTo — NO CSS animations, NO timers\n"
            "- Must import Google Fonts via <link> in <head>\n\n"
            "━━━ COMMON ISSUES ━━━\n"
            "- Missing seekTo function → define window.seekTo = function(t) {...}\n"
            "- Missing totalDuration → add window.totalDuration = <seconds>\n"
            "- CSS overflow → add overflow: hidden to body\n"
            "- Font not loading → check Google Fonts <link> URL\n"
            "- Elements not visible → check z-index, opacity, and display\n"
            "- seekTo not called → add seekTo(0) at end of script\n\n"
            "Return ONLY the complete corrected HTML — no fences, no explanation."
        )

    def execute_code(self, code: str, output_path: str, job_id: int) -> Dict[str, Any]:
        """
        Render HTML animation frame-by-frame using Playwright + FFmpeg.

        Pipeline:
          1. Write HTML to temp file
          2. Launch headless Chromium via Playwright
          3. Start FFmpeg subprocess listening on stdin via image2pipe
          4. For each frame: call seekTo(t) → capture JPEG into memory
          5. Pipe JPEG bytes directly to FFmpeg
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            log.error("playwright not installed — falling back to OpenCV")
            from orchestration.renderers.opencv_renderer import OpenCVRenderer
            delegate = OpenCVRenderer()
            return delegate.execute_code(code, output_path, job_id)

        output_dir = Path(output_path).parent
        output_dir.mkdir(parents=True, exist_ok=True)
        frames_dir = output_dir / f"frames_{job_id}"
        frames_dir.mkdir(parents=True, exist_ok=True)

        # Write HTML to file
        html_path = output_dir / f"scene_{job_id}.html"
        html_path.write_text(code, encoding="utf-8")

        log.info("HTML Playwright render starting", html=str(html_path), job_id=job_id)

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(
                    viewport={"width": 3840, "height": 2160},
                    device_scale_factor=1,
                )
                page = context.new_page()

                # Load page and wait for network (fonts)
                page.goto(
                    f"file://{html_path.resolve()}",
                    wait_until="networkidle",
                    timeout=30000,
                )

                # Wait for web fonts to finish loading
                try:
                    page.wait_for_function(
                        "document.fonts.ready.then(() => true)",
                        timeout=10000,
                    )
                except Exception:
                    log.warning("Font loading timed out, proceeding anyway", job_id=job_id)

                # Get duration from the page
                duration = page.evaluate("window.totalDuration || 10")
                fps = 24
                total_frames = int(fps * float(duration))

                log.info(
                    "Capturing frames to disk",
                    duration=duration,
                    total_frames=total_frames,
                    job_id=job_id,
                )

                for frame_num in range(total_frames):
                    t = frame_num / fps
                    page.evaluate(f"window.seekTo({t})")
                    # Save as JPEG directly to disk to minimize IO overhead and memory bloat
                    page.screenshot(
                        path=str(frames_dir / f"frame_{frame_num:06d}.jpg"),
                        type="jpeg",
                        quality=85  # Balance between size and 4K quality
                    )

                browser.close()

            log.info("Frame capture complete, stitching with FFmpeg", job_id=job_id)

            ffmpeg_cmd = [
                "ffmpeg", "-y",
                "-framerate", str(fps),
                "-i", str(frames_dir / "frame_%06d.jpg"),
                "-c:v", "libx264",
                "-preset", "fast",         # fast encoding
                "-crf", "18",              # high quality
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                output_path,
            ]

            result = subprocess.run(
                ffmpeg_cmd,
                capture_output=True,
                text=True,
                timeout=SUBPROCESS_TIMEOUT,
            )

            if result.returncode != 0:
                return {
                    "output_path": None,
                    "logs": f"FFmpeg failed:\n{result.stderr[-2000:]}",
                    "error": f"FFmpeg exit code {result.returncode}",
                }

            log.info(
                "HTML Playwright render complete",
                output=output_path,
                frames=total_frames,
                job_id=job_id,
            )
            return {
                "output_path": output_path,
                "logs": f"Rendered {total_frames} frames via Playwright+FFmpeg",
                "error": None,
            }

        except Exception as exc:
            log.error("HTML Playwright render failed", error=str(exc), job_id=job_id)
            return {"output_path": None, "logs": str(exc), "error": str(exc)}
        finally:
            # Clean up frames directory to save disk space
            shutil.rmtree(frames_dir, ignore_errors=True)
