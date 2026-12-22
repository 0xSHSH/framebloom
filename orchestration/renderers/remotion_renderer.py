"""
Framebloom — Remotion renderer.

Uses the ACTUAL Remotion framework via the Node.js micro-service for
broadcast-quality React-based motion graphics.

Fallback: if the Node service is unreachable, delegates to the
HTML/Playwright renderer for comparable quality.
"""
from __future__ import annotations

import os
from typing import Any, Dict

import structlog

from orchestration.renderers.base import RendererSpecialist
from orchestration.state import VideoProject

log: structlog.BoundLogger = structlog.get_logger(__name__)

NODE_RENDERER_URL = os.getenv("NODE_RENDERER_URL", "http://localhost:3000")

SYSTEM_PROMPT = """\
You are an expert Remotion developer at Framebloom, creating broadcast-quality
motion graphics using React and the Remotion framework.

Your output is rendered by npx remotion render and must be a valid Remotion composition.

━━━ OUTPUT CONTRACT ━━━

1. Return ONLY the JSX code — no markdown fences, no explanation.
2. Must define a React component named FramebloomVideo.
3. Must call registerRoot() at the end with a root component that wraps FramebloomVideo in a <Composition>.
4. Resolution: 3840×2160 (4K), fps: 30.
5. The component receives no props — all content is self-contained.
6. CRITICAL: The file MUST call registerRoot(RemotionRoot) at the bottom!

━━━ REQUIRED FILE STRUCTURE (follow EXACTLY) ━━━

import React from "react";
import {
  AbsoluteFill, Composition, registerRoot, useCurrentFrame, useVideoConfig,
  interpolate, spring, Sequence
} from "remotion";

const FramebloomVideo = () => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames, width, height } = useVideoConfig();

  // Animation logic using interpolate() and spring()
  const opacity = interpolate(frame, [0, 30], [0, 1], {
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{ backgroundColor: "#0a0a14" }}>
      {/* Content */}
    </AbsoluteFill>
  );
};

const RemotionRoot = () => {
  return (
    <Composition
      id="FramebloomVideo"
      component={FramebloomVideo}
      durationInFrames={DURATION_FRAMES_HERE}
      fps={30}
      width={3840}
      height={2160}
    />
  );
};

registerRoot(RemotionRoot);

━━━ REMOTION ANIMATION API ━━━

  // Fade in from frame 15 to 45
  const opacity = interpolate(frame, [15, 45], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Spring physics (bouncy, natural motion)
  const springVal = spring({ frame: frame - 10, fps, config: { damping: 12, mass: 0.5 } });
  const translateY = interpolate(springVal, [0, 1], [40, 0]);
  const scale = spring({ frame: frame - 5, fps, config: { damping: 15 } });

  // Slide up smoothly
  const slideUp = interpolate(frame, [20, 50], [60, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

━━━ PROFESSIONAL DESIGN (inline styles — no external CSS) ━━━

  Dark aurora background:
    <AbsoluteFill style={{ background: "#0a0a14" }}>
      <div style={{
        position: "absolute", inset: 0,
        background: "radial-gradient(ellipse at 30% 50%, rgba(120,80,255,0.15), transparent 55%), " +
                    "radial-gradient(ellipse at 70% 30%, rgba(0,130,255,0.1), transparent 50%)",
      }} />
    </AbsoluteFill>

  Typography (Scaled for 4K):
    fontFamily: "Inter, -apple-system, system-ui, sans-serif"
    Hero titles: fontSize: 216, fontWeight: 800, letterSpacing: "-0.03em"
    Subtitles: fontSize: 84, fontWeight: 400, opacity: 0.6

  Gradient text:
    <span style={{
      background: "linear-gradient(135deg, #667eea, #764ba2)",
      WebkitBackgroundClip: "text",
      WebkitTextFillColor: "transparent",
    }}>Text</span>

  Glassmorphism card:
    {
      background: "rgba(255,255,255,0.06)",
      backdropFilter: "blur(72px)",
      border: "3px solid rgba(255,255,255,0.1)",
      borderRadius: 60,
      boxShadow: "0 24px 96px rgba(0,0,0,0.25)",
      padding: 96,
    }

  Flexbox centering (always use — never pixel-guess):
    { display: "flex", alignItems: "center", justifyContent: "center", flexDirection: "column" }

━━━ SCENE TIMELINE ━━━

  <Sequence from={0} durationInFrames={30}>
    {/* ESTABLISH: Background appears */}
  </Sequence>
  <Sequence from={15} durationInFrames={60}>
    {/* ENTER: Main content reveals */}
  </Sequence>
  <Sequence from={durationInFrames - 30}>
    {/* EXIT: Fade out */}
  </Sequence>

━━━ CRITICAL RULES ━━━
✓ ALWAYS call registerRoot(RemotionRoot) at file bottom — Remotion WILL NOT WORK without it
✓ ALWAYS use interpolate with extrapolateLeft/Right: "clamp"
✓ ALWAYS use inline styles (no CSS imports)
✓ ALWAYS center with flexbox, not hardcoded pixel positions
✗ NEVER use export default — use registerRoot() instead
✗ NEVER use CSS @import or <link> tags — Remotion bundles don't support them
✗ NEVER use Google Fonts <link> — use system font stack instead
"""


class RemotionRenderer(RendererSpecialist):
    renderer_name = "remotion"

    def get_system_prompt(self, state: VideoProject, output_path: str) -> str:
        return SYSTEM_PROMPT

    def get_fix_system_prompt(self) -> str:
        return (
            "You are fixing broken Remotion (React) JSX code for Framebloom.\n\n"
            "━━━ REQUIREMENTS (ALL MUST PASS) ━━━\n"
            "- Valid JSX that can be rendered by `npx remotion render`\n"
            "- MUST import registerRoot from 'remotion'\n"
            "- MUST call registerRoot(RemotionRoot) at the BOTTOM of the file\n"
            "- RemotionRoot must wrap FramebloomVideo in a <Composition> with id='FramebloomVideo'\n"
            "- Resolution: 3840×2160 (4K), fps: 30\n"
            "- Import from 'remotion': AbsoluteFill, Composition, registerRoot, useCurrentFrame, "
            "useVideoConfig, interpolate, spring, Sequence\n"
            "- Import React from 'react'\n"
            "- Use ONLY inline styles — no CSS imports, no <link> tags\n\n"
            "━━━ COMMON ISSUES ━━━\n"
            "- 'does not contain registerRoot' → add registerRoot(RemotionRoot) at bottom\n"
            "- 'export default' used → replace with registerRoot(RemotionRoot)\n"
            "- Missing registerRoot import → add to remotion import statement\n"
            "- Wrong Composition id → must be 'FramebloomVideo'\n"
            "- Invalid JSX syntax → check all tags are closed\n"
            "- CSS @import or <link> → remove, use inline styles only\n\n"
            "Return ONLY the complete corrected JSX — no fences, no explanation."
        )

    def execute_code(self, code: str, output_path: str, job_id: int) -> Dict[str, Any]:
        """
        Send JSX code to the Node.js Remotion renderer micro-service.
        Falls back to HTML/Playwright if node service is unavailable.
        """
        import requests
        from pathlib import Path

        output_dir = Path(output_path).parent
        output_dir.mkdir(parents=True, exist_ok=True)

        try:
            response = requests.post(
                f"{NODE_RENDERER_URL}/render",
                json={
                    "renderer": "remotion",
                    "code": code,
                    "output_path": output_path,
                    "job_id": str(job_id),
                },
                timeout=180,
            )

            data = response.json()
            error = data.get("error")

            if error:
                log.warning(
                    "Remotion Node service returned error",
                    job_id=job_id,
                    error=error[:500],
                )
                return {
                    "output_path": None,
                    "logs": data.get("logs", ""),
                    "error": f"Remotion render failed: {error[:1000]}",
                }

            log.info("Remotion render complete via Node service", job_id=job_id)
            return {
                "output_path": data.get("output_path", output_path),
                "logs": data.get("logs", ""),
                "error": None,
            }

        except requests.exceptions.ConnectionError:
            log.warning(
                "Node renderer service unreachable — falling back to HTML/Playwright",
                job_id=job_id,
            )
            # Fallback: use HTML/Playwright renderer instead
            from orchestration.renderers.html_playwright import HTMLPlaywrightRenderer
            delegate = HTMLPlaywrightRenderer()
            # The code is JSX, not HTML, so we need to re-generate via the
            # HTML/Playwright system prompt. Return error so the retry loop
            # triggers a re-generation with html_playwright's prompt.
            return {
                "output_path": None,
                "logs": "Node service unreachable",
                "error": (
                    "Remotion Node service at "
                    f"{NODE_RENDERER_URL} is unreachable. "
                    "The code was JSX but needs to be regenerated as HTML."
                ),
            }

        except Exception as exc:
            log.error("Remotion render failed", error=str(exc), job_id=job_id)
            return {"output_path": None, "logs": "", "error": str(exc)}
