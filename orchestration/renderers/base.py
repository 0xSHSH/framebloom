"""
Framebloom — Abstract base class for all renderer specialists.

Each specialist implements:
  get_system_prompt()  — renderer-specific LLM instruction
  execute_code()       — subprocess execution of generated code
  (optional) review_output() — override for LLM-based review

run_loop() implements the agentic generate→execute→review cycle (max 5 iters).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import os
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import structlog

from orchestration.state import VideoProject

log: structlog.BoundLogger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RENDER_OUTPUTS_DIR = Path(os.getenv("RENDER_OUTPUTS_DIR", "./render_outputs")).resolve()
MAX_ITERATIONS: int = int(os.getenv("MAX_RENDER_ITERATIONS", "5"))
SUBPROCESS_TIMEOUT: int = int(os.getenv("RENDERER_TIMEOUT_SEC", "180"))

# Ensure the base directory exists at import time
RENDER_OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)


def _run_async(coro) -> Any:
    """Run an async coroutine from a sync context (Celery worker / tests)."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, coro).result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


class RendererSpecialist(ABC):
    """
    Abstract base for all renderer specialist nodes.

    Subclasses must implement:
      - renderer_name: str class attribute
      - get_system_prompt(state, output_path) -> str
      - execute_code(code, output_path, job_id) -> dict
    """

    renderer_name: str = "base"

    # ------------------------------------------------------------------
    # Overridable prompts
    # ------------------------------------------------------------------

    @abstractmethod
    def get_system_prompt(self, state: VideoProject, output_path: str) -> str:
        """Return the renderer-specific system prompt for initial code generation."""
        ...

    def get_fix_system_prompt(self) -> str:
        return f"""\
You are a {self.renderer_name} expert at Framebloom, diagnosing and fixing broken generated code.

━━━ APPROACH ━━━
1. Read the full error traceback carefully — identify the exact failure point.
2. Trace back to the root cause (not just the symptom).
3. Apply the minimal correct fix — don't rewrite working sections unnecessarily.
4. Validate your fix mentally before returning.

━━━ OUTPUT CONTRACT ━━━
- Return ONLY the complete corrected code.
- No markdown fences, no explanation, no preamble.
- The returned code must be ready to execute without modification.
"""

    # ------------------------------------------------------------------
    # Code generation (calls LLM text mode)
    # ------------------------------------------------------------------

    def generate_code(
        self,
        user_prompt: str,
        output_path: str,
        system: str,
        job_id: int,
        iteration: int = 1,
        fix_error: str = "",
        scene: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Call the LLM to generate (or fix) renderer code."""
        from app.services.llm import call_llm_text

        if fix_error:
            # When fixing, scene context is helpful but we focus on the error
            scene_context = f"Scene {scene.get('scene_number', 1)} " if scene else ""
            full_prompt = (
                f"The previous code for {scene_context}failed with this error:\n```\n{fix_error}\n```\n\n"
                f"Fix it. Original task: {user_prompt}"
            )
        else:
            scene_txt = ""
            if scene:
                sn = scene.get("scene_number", 1)
                sd = scene.get("video_description") or scene.get("description", "")
                ds = scene.get("duration_sec", 10)
                se = scene.get("elements", [])
                st = scene.get("audio_transcription", "")
                scene_txt = (
                    f"\n\nCRITICAL: Render ONLY Scene #{sn}.\n"
                    f"Video Scene Description: {sd}\n"
                    f"Audio Transcription for this scene: {st}\n"
                    f"Target Duration (derived from audio): {ds} seconds\n"
                    f"Visual Elements: {se}\n"
                )

            # HTML/Playwright and Motion Canvas renderers generate HTML, not Python.
            # They don't need the output_path instruction — their execute_code handles it.
            is_html_renderer = self.renderer_name in ("html_playwright", "motion_canvas")

            if is_html_renderer:
                duration = scene.get("duration_sec", 10) if scene else 10
                full_prompt = (
                    f"Overall Project Topic: {user_prompt}{scene_txt}\n\n"
                    f"IMPORTANT: Set window.totalDuration = {duration};\n"
                    f"Generate the complete HTML document for this scene."
                )
            else:
                full_prompt = (
                    f"Overall Project Topic: {user_prompt}{scene_txt}\n\n"
                    f"Save your rendered video EXACTLY to this output path: {output_path}"
                )

        return _run_async(
            call_llm_text(
                prompt=full_prompt,
                system=system,
                renderer=self.renderer_name,
                output_path=output_path,
                user=f"job_{job_id}",
                seed=job_id + iteration,
            )
        )


    # ------------------------------------------------------------------
    # Execution — must be implemented by subclass
    # ------------------------------------------------------------------

    @abstractmethod
    def execute_code(self, code: str, output_path: str, job_id: int) -> Dict[str, Any]:
        """
        Execute the generated code.

        Returns
        -------
        dict with keys:
          output_path: str | None
          logs: str
          error: str | None
        """
        ...

    # ------------------------------------------------------------------
    # Review (heuristic by default; override for LLM-based review)
    # ------------------------------------------------------------------

    def review_output(
        self,
        result: Dict[str, Any],
        state: VideoProject,
    ) -> Tuple[bool, str]:
        """
        Check whether the render succeeded.
        Default: file exists and has non-zero size.
        """
        error = result.get("error")
        if error:
            return False, f"Execution error: {error}"

        output_path = result.get("output_path", "") or ""
        p = Path(output_path)
        if p.exists() and p.stat().st_size > 1024:  # at least 1 KB
            return True, f"Output file OK ({p.stat().st_size} bytes)"

        if p.exists():
            return False, f"Output file suspiciously small ({p.stat().st_size} bytes)"

        return False, f"Output file not found: {output_path}"

    # ------------------------------------------------------------------
    # Main agentic loop
    # ------------------------------------------------------------------

    def run_loop(
        self,
        state: VideoProject,
        job_id: int,
        session,  # sqlmodel.Session — passed in from specialist_node
    ) -> Dict[str, Any]:
        """
        Agentic generate→execute→review loop (up to MAX_ITERATIONS).

        Persists RenderIteration records per attempt.
        Updates RenderJob status on completion.
        Returns: {output_path, logs, error, iterations}
        """
        from app.models.project import RenderIteration, RenderJob

        output_dir = RENDER_OUTPUTS_DIR / str(job_id)
        output_dir.mkdir(parents=True, exist_ok=True)
        final_output_path = str(output_dir / "output.mp4")

        user_prompt = state.get("user_prompt", "")
        system_prompt = self.get_system_prompt(state, final_output_path)
        fix_system_prompt = self.get_fix_system_prompt()

        scenes = state.get("scenes", [])
        if not scenes:
            scenes = [{"scene_number": 1, "description": user_prompt, "duration_sec": 10, "elements": []}]
        max_iterations = int(state.get("max_iterations", MAX_ITERATIONS))

        scene_outputs = []
        overall_logs = ""

        # ---------- SCENE-BY-SCENE LOOP ----------
        for scene in scenes:
            scene_num = scene.get("scene_number", 1)
            scene_output_path = str(output_dir / f"scene_{scene_num}.mp4")
            last_error = ""
            scene_success = False

            log.info(f"Starting rendering for scene {scene_num}", renderer=self.renderer_name, job_id=job_id)

            for iteration in range(1, max_iterations + 1):
                log.info(
                    "Specialist iteration",
                    renderer=self.renderer_name,
                    job_id=job_id,
                    scene_num=scene_num,
                    iteration=iteration,
                    max=max_iterations,
                )

                # 1 — Generate code for single scene
                code = self.generate_code(
                    user_prompt=user_prompt,
                    output_path=scene_output_path,
                    system=system_prompt if iteration == 1 else fix_system_prompt,
                    job_id=job_id,
                    iteration=(scene_num * 10) + iteration,  # unique seed progression per scene
                    fix_error=last_error if iteration > 1 else "",
                    scene=scene,
                )

                # 2 — Execute
                result = self.execute_code(code, scene_output_path, job_id)
                logs = result.get("logs", "")
                error = result.get("error")
                last_error = error or logs[-2000:] if logs else ""
                
                overall_logs += f"\n--- Scene {scene_num} Iteration {iteration} ---\n{logs}"

                # 3 — Persist iteration record
                iter_record = RenderIteration(
                    job_id=job_id,
                    iteration=(scene_num * 100) + iteration, # Hack to store scene iterations sequentially
                    code=code,
                    logs=logs[:4000],
                    error=error,
                )
                session.add(iter_record)
                session.commit()

                # 4 — Review output
                success, reason = self.review_output(result, state)
                log.info(
                    "Review scene",
                    renderer=self.renderer_name,
                    scene_num=scene_num,
                    iteration=iteration,
                    success=success,
                    reason=reason,
                )

                if success:
                    scene_outputs.append(scene_output_path)
                    scene_success = True
                    break

                log.warning("Scene iteration failed", renderer=self.renderer_name, scene_num=scene_num, iteration=iteration, reason=reason)

            # If a scene completely fails despite all retries, fail the job
            if not scene_success:
                job = session.get(RenderJob, job_id)
                if job:
                    job.status = "error"
                    job.logs = last_error[:4000]
                    session.add(job)
                    session.commit()
                return {
                    "output_path": None,
                    "logs": overall_logs,
                    "error": f"Failed compiling Scene {scene_num} after {max_iterations} iterations. Error: {last_error[:500]}",
                    "iterations": max_iterations,
                }

        # ---------- STITCH SCENES TOGETHER ----------
        log.info("All scenes rendered successfully. Stitching...", job_id=job_id, scenes=len(scene_outputs))
        
        concat_txt = output_dir / "concat.txt"
        with open(concat_txt, "w") as f:
            for p in scene_outputs:
                if os.path.exists(p):
                    f.write(f"file '{Path(p).resolve()}'\n")
        
        # Standardize codec while concatenating to avoid playback bugs
        ffmpeg_cmd = f"ffmpeg -y -f concat -safe 0 -i '{concat_txt}' -c copy '{final_output_path}'"
        stitch_result = os.system(ffmpeg_cmd)

        if stitch_result == 0 and os.path.exists(final_output_path):
            log.info("Stitching complete", job_id=job_id, output=final_output_path)
            
            # Save success job state
            job = session.get(RenderJob, job_id)
            if job:
                job.status = "done"
                job.output_path = final_output_path
                job.logs = overall_logs[:4000]
                session.add(job)
                session.commit()
                
            return {
                "output_path": final_output_path,
                "logs": overall_logs,
                "error": None,
                "iterations": len(scene_outputs),
            }
        else:
            error_msg = f"FFmpeg stitching failed with exit code {stitch_result}"
            log.error(error_msg, job_id=job_id)
            
            job = session.get(RenderJob, job_id)
            if job:
                job.status = "error"
                job.logs = error_msg
                session.add(job)
                session.commit()
                
            return {
                "output_path": None,
                "logs": overall_logs,
                "error": error_msg,
                "iterations": len(scene_outputs),
            }

        return {
            "output_path": None,
            "logs": last_result.get("logs", ""),
            "error": f"Failed after {max_iterations} iterations. Last error: {last_error[:500]}",
            "iterations": max_iterations,
        }
