"""
Framebloom — LangGraph orchestration graph (Phase 2).

Graph topology:
  START
    └─▶ planner_node       (LLM creates scene plan with renderer + transcription)
          └─▶ specialist_node  (audio-first scene rendering + stitching)
                └─▶ composer_node  (persist final results)
                      └─▶ END
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import structlog
from langgraph.graph import END, StateGraph

from app.services.llm import call_llm
from orchestration.state import VideoProject
from orchestration.schemas import VideoPlan

log: structlog.BoundLogger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_async(coro) -> Any:
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, coro).result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


def _pipeline_event(stage: str, message: str) -> str:
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return f"{timestamp} [{stage}] {message}"


def _write_project_report(
    project_id: str,
    prompt: str,
    plan: Dict[str, Any],
    results: Dict[str, Any],
    errors: List[str],
    pipeline_log: List[str],
    final_status: str,
) -> None:
    from app.database import engine
    from app.models.project import RenderIteration, RenderJob
    from sqlmodel import Session, select

    final_mp4 = results.get("final_mp4")
    final_dir = Path(final_mp4).parent if final_mp4 else Path("./render_outputs") / f"project_{project_id}"
    final_dir.mkdir(parents=True, exist_ok=True)

    with Session(engine) as session:
        jobs = list(
            session.exec(
                select(RenderJob)
                .where(RenderJob.project_id == int(project_id))
                .order_by(RenderJob.id)
            )
        )

        job_payload: list[dict[str, Any]] = []
        for job in jobs:
            iterations = list(
                session.exec(
                    select(RenderIteration)
                    .where(RenderIteration.job_id == job.id)
                    .order_by(RenderIteration.iteration)
                )
            )
            job_payload.append(
                {
                    "job_id": job.id,
                    "renderer": job.renderer,
                    "status": job.status,
                    "output_path": job.output_path,
                    "logs": job.logs or "",
                    "iterations": [
                        {
                            "iteration": iteration.iteration,
                            "error": iteration.error,
                            "logs": iteration.logs,
                        }
                        for iteration in iterations
                    ],
                }
            )

    report = {
        "project_id": int(project_id),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": final_status,
        "prompt": prompt,
        "plan": plan,
        "results": results,
        "errors": errors,
        "pipeline_log": pipeline_log,
        "render_jobs": job_payload,
    }
    (final_dir / "run_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    lines = [
        f"# Project {project_id} Run Report",
        "",
        "## Summary",
        f"- Status: `{final_status}`",
        f"- Prompt: {prompt}",
        f"- Final video: `{final_mp4 or 'N/A'}`",
        f"- Errors: {len(errors)}",
        "",
        "## Planner",
        f"- Recommended renderers: `{', '.join(plan.get('recommended_renderers', []))}`",
        f"- Style notes: {plan.get('style_notes') or 'N/A'}",
        f"- Narration text: {plan.get('narration_text') or 'N/A'}",
        "",
        "## Scenes",
    ]

    for scene in plan.get("scenes", []) or []:
        lines.extend(
            [
                f"### Scene {scene.get('scene_number', '?')}",
                f"- Renderer: `{scene.get('renderer', 'unknown')}`",
                f"- Planned duration: `{scene.get('duration_sec', 'N/A')}` seconds",
                f"- Video description: {scene.get('video_description') or 'N/A'}",
                f"- Audio transcription: {scene.get('audio_transcription') or 'N/A'}",
                "",
            ]
        )

    lines.extend(["## Pipeline Log"] + [f"- {entry}" for entry in pipeline_log] + ["", "## Scene Outputs"])

    for scene_output in results.get("scene_outputs", []) or []:
        lines.extend(
            [
                f"### Scene {scene_output.get('scene_number', '?')} `{scene_output.get('renderer', 'unknown')}`",
                f"- Duration: `{float(scene_output.get('duration_sec', 0.0)):.2f}` seconds",
                f"- Audio: `{scene_output.get('audio_path') or 'N/A'}`",
                f"- Video: `{scene_output.get('output_path') or 'N/A'}`",
                "",
            ]
        )

    lines.append("## Render Jobs")
    for job in job_payload:
        lines.extend(
            [
                f"### Job {job['job_id']} `{job['renderer']}`",
                f"- Status: `{job['status']}`",
                f"- Output: `{job['output_path'] or 'N/A'}`",
                f"- Iterations: `{len(job['iterations'])}`",
                "",
                "```text",
                job["logs"].strip() or "<no logs>",
                "```",
                "",
            ]
        )

    (final_dir / "run_report.md").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

PLANNER_SYSTEM_PROMPT = """\
You are an expert video production planner for Framebloom — a programmatic text-to-video system
that creates PROFESSIONAL, broadcast-quality animated videos.

Your job: analyze the user's prompt and decompose it into a tight, coherent scene plan.

━━━ RENDERER SELECTION GUIDE ━━━

Pick the BEST renderer per scene. html_playwright is the PRIMARY renderer for most content
because it produces the highest visual quality (modern fonts, CSS gradients, glassmorphism).

  html_playwright → ⭐ PRIMARY CHOICE for most scenes. Produces professional-quality output.
                    Branded intros/outros, kinetic typography, title reveals, product launches,
                    dashboard UIs, SaaS walkthroughs, card layouts, data displays, metric
                    counters, call-to-action screens, feature showcases, step-by-step flows.
                    Uses real Google Fonts, CSS gradients, glassmorphism, and modern design.
                    Use this unless another renderer is specifically better.

  manim           → Math/science animations ONLY: graph plots, algorithm visualizations,
                    equation derivations, geometric proofs, coordinate systems.
                    Only use when mathematical notation or LaTeX-style rendering is needed.

  remotion        → ⭐ Professional React-based motion graphics via the Remotion framework.
                    Excellent for kinetic typography, branded title reveals, spring-physics
                    animations, logo sequences, and scenes that benefit from React composition.
                    Uses interpolate(), spring(), and <Sequence> for frame-perfect control.
                    Great alternative to html_playwright for motion-heavy scenes.

  opencv          → Simple frame-by-frame data viz: bar/line/pie charts with number counters.
                    ONLY use for pure data visualization where html_playwright is overkill.
                    Note: opencv uses ugly system fonts — avoid for any text-heavy scenes.

━━━ OUTPUT CONTRACT ━━━

Return a production plan with these fields:

  narration_text      — Full combined narration across ALL scenes (spoken aloud by TTS)
  scenes[]            — Array of scene objects, each containing:
    renderer          — One of: html_playwright | manim | remotion | opencv
    video_description — Precise visual description: what appears, how it moves, in what order
    audio_transcription — The narration text FOR THIS SCENE ONLY (subset of narration_text)
    duration_sec      — Rough estimate (actual is set by generated audio length)

━━━ PLANNING RULES ━━━

1. Total duration: 15–60 seconds. Stay tight — cut fluff.
2. 2–5 scenes per video. Each scene should have ONE clear visual focus.
3. DEFAULT TO html_playwright unless another renderer is clearly better for the content.
4. video_description must be SPECIFIC: name exact objects, colors, data values, transitions.
   BAD:  "show some charts about revenue"
   GOOD: "Dark aurora background (#0a0a14) with soft purple/blue radial gradient blobs.
          Hero text 'Revenue Growth' fades in with scale-up from 0.9 to 1.0 in Inter 800 weight
          72px white, letter-spacing -0.03em. Below it, three metric cards with glassmorphism
          effect slide up staggered 0.12s apart, each showing a KPI with animated counter."
5. audio_transcription should match what a professional narrator would say during that scene.
6. Think like a PROFESSIONAL motion designer — describe motion, timing, easing, and style.
7. For html_playwright scenes, specify the color palette (dark aurora / light clean / gradient).

━━━ CONTENT CONTEXT ━━━

Framebloom excels at:
  ✓ SaaS product launches (branded intros, feature showcases)
  ✓ Technical explainers (OAuth flows, API diagrams, architecture)
  ✓ Data visualizations (animated charts, KPIs, dashboards)
  ✓ STEM education (math proofs, algorithm walkthroughs)
  ✓ SaaS onboarding (step-by-step UI flows)
  ✓ Branded short-form (kinetic type, product intros)

Framebloom is NOT designed for:
  ✗ Photorealistic footage or organic motion
  ✗ Talking-head videos
  ✗ Complex 3D character animation
"""

# Renderers this service can execute.
_SUPPORTED_RENDERERS = {"cards", "remotion", "motion_canvas", "manim", "opencv", "html_playwright"}
_RENDERER_ALIASES = {
    "motion-canvas": "motion_canvas",
    "html": "html_playwright",
    "playwright": "html_playwright",
    "rendervid": "html_playwright",
    "blender": "html_playwright",
}


def _normalise_renderer(renderer: str | None) -> str:
    value = (renderer or "").strip().lower()
    value = _RENDERER_ALIASES.get(value, value)
    if value not in _SUPPORTED_RENDERERS:
        return "html_playwright"  # Default to highest-quality renderer
    return value



# ---------------------------------------------------------------------------
# Node: planner
# ---------------------------------------------------------------------------


def planner_node(state: VideoProject) -> Dict[str, Any]:
    prompt = state.get("user_prompt", "")
    project_id = state.get("project_id", "?")
    log.info("planner_node executing", project_id=project_id)
    pipeline_log = [_pipeline_event("planner", f"planner_node started for project {project_id}")]

    # Use a stable seed based on numeric project_id if possible
    try:
        numeric_seed = int(project_id)
    except (ValueError, TypeError):
        numeric_seed = 42

    try:
        requested = state.get("chosen_renderers", [])
        use_local = os.getenv("LLM_PROVIDER") == "ollama" or not (
            os.getenv("NVIDIA_API_KEY") or os.getenv("GROQ_API_KEY")
        )
        if "cards" in requested or (not requested and use_local):
            from app.services.storyboard import plan_cards
            plan = plan_cards(prompt)
            state = {**state, "chosen_renderers": ["cards"]}
        else:
            plan: Dict[str, Any] = _run_async(
                call_llm(
                    prompt=prompt,
                    system=PLANNER_SYSTEM_PROMPT,
                    user=f"project_{project_id}",
                    seed=numeric_seed,
                    response_model=VideoPlan
                )
            )
    except Exception as exc:
        log.error("Planner LLM failed", error=str(exc))
        return {
            "status": "error",
            "errors": [f"Planner failed: {exc}"],
            "pipeline_log": pipeline_log + [_pipeline_event("planner", f"planner_node failed: {exc}")],
            "plan": {},
            "chosen_renderers": [],
            "scenes": [],
            "narration_text": "",
        }

    override_renderers = [r for r in state.get("chosen_renderers", []) if isinstance(r, str)]
    raw_scenes = plan.get("scenes", []) or []
    sanitized_scenes: list[dict[str, Any]] = []

    for idx, scene in enumerate(raw_scenes, start=1):
        chosen_renderer = _normalise_renderer(scene.get("renderer"))
        if override_renderers:
            chosen_renderer = _normalise_renderer(override_renderers[(idx - 1) % len(override_renderers)])

        video_description = (
            scene.get("video_description")
            or scene.get("description")
            or f"Scene {idx} for: {prompt[:100]}"
        )
        audio_transcription = (
            scene.get("audio_transcription")
            or scene.get("narration")
            or video_description
        )

        sanitized_scenes.append(
            {
                "scene_number": int(scene.get("scene_number", idx)),
                "renderer": chosen_renderer,
                "video_description": str(video_description),
                "audio_transcription": str(audio_transcription),
                "duration_sec": int(max(1, min(60, int(scene.get("duration_sec", 8))))),
                "elements": scene.get("elements", []),
            }
        )

    if not sanitized_scenes:
        sanitized_scenes = [
            {
                "scene_number": 1,
                "renderer": "opencv",
                "video_description": prompt[:200],
                "audio_transcription": prompt[:200],
                "duration_sec": 8,
                "elements": [],
            }
        ]

    chosen = list(dict.fromkeys(scene["renderer"] for scene in sanitized_scenes))
    plan["scenes"] = sanitized_scenes
    plan["recommended_renderers"] = chosen

    narration_text = plan.get("narration_text") or " ".join(
        scene.get("audio_transcription", "") for scene in sanitized_scenes
    )

    log.info(
        "Planning complete",
        project_id=project_id,
        renderers=chosen,
        scenes=len(sanitized_scenes),
    )
    pipeline_log.append(
        _pipeline_event(
            "planner",
            f"planned {len(sanitized_scenes)} scenes using renderers: {', '.join(chosen)}",
        )
    )

    return {
        "plan": plan,
        "chosen_renderers": chosen,
        "scenes": sanitized_scenes,
        "narration_text": narration_text,
        "status": "planned",
        "errors": [],
        "pipeline_log": pipeline_log,
    }


# ---------------------------------------------------------------------------
# Node: specialist (scene-by-scene, audio-first rendering)
# ---------------------------------------------------------------------------


def specialist_node(state: VideoProject) -> Dict[str, Any]:
    """
    Scene-driven execution:
      1) generate scene audio from transcription
      2) set scene duration from actual audio length
      3) render scene video with selected renderer
      4) mux scene video + scene audio
      5) normalize and stitch all scenes
    """
    from app.database import engine
    from app.models.project import RenderJob
    from app.services.audio import (
        concat_clips,
        generate_scene_audio,
        mux_video_with_audio,
        normalize_clip_for_concat,
    )
    from orchestration.renderers import RENDERER_REGISTRY
    from orchestration.renderers.base import RENDER_OUTPUTS_DIR
    from sqlmodel import Session

    project_id: str = state.get("project_id", "0")
    scenes = state.get("scenes", []) or []

    if not scenes:
        return {
            "errors": ["No scenes available for rendering"],
            "results": {},
            "pipeline_log": [_pipeline_event("specialist", "specialist_node found no scenes to render")],
        }

    scene_results: list[dict[str, Any]] = []
    normalized_scene_clips: list[str] = []
    errors: list[str] = []
    pipeline_log: list[str] = [_pipeline_event("specialist", f"specialist_node started with {len(scenes)} scenes")]

    log.info("specialist_node", project_id=project_id, scenes=len(scenes))
    from app.models.project import Project
    with Session(engine) as session:
        project = session.get(Project, int(project_id))
        if project:
            project.status = "rendering"
            project.json_plan = json.dumps(state["plan"])
            session.commit()
        for idx, raw_scene in enumerate(scenes, start=1):
            scene_number = int(raw_scene.get("scene_number", idx))
            renderer_name = _normalise_renderer(raw_scene.get("renderer"))
            specialist = RENDERER_REGISTRY.get(renderer_name)
            if specialist is None:
                msg = f"Scene {scene_number}: unknown renderer '{renderer_name}'"
                errors.append(msg)
                log.error(msg)
                pipeline_log.append(_pipeline_event("specialist", msg))
                continue

            job = RenderJob(
                project_id=int(project_id),
                renderer=renderer_name,
                status="running",
            )
            session.add(job)
            session.commit()
            session.refresh(job)
            job_id: int = job.id  # type: ignore[assignment]

            scene_dir = Path(RENDER_OUTPUTS_DIR) / str(job_id)
            scene_dir.mkdir(parents=True, exist_ok=True)
            audio_path = str(scene_dir / f"scene_{scene_number}_audio.m4a")
            video_description = raw_scene.get("video_description") or raw_scene.get("description") or ""
            transcription = raw_scene.get("audio_transcription") or video_description or state.get("user_prompt", "")

            try:
                audio_info = generate_scene_audio(str(transcription), audio_path)
                measured_duration = float(audio_info["duration_sec"])
                pipeline_log.append(
                    _pipeline_event(
                        "audio",
                        f"scene {scene_number} audio generated via {audio_info['backend']} ({measured_duration:.2f}s)",
                    )
                )
            except Exception as exc:
                msg = f"Scene {scene_number}: audio generation failed: {exc}"
                errors.append(msg)
                log.error(msg)
                pipeline_log.append(_pipeline_event("audio", msg))
                job.status = "error"
                job.logs = str(exc)[:4000]
                session.add(job)
                session.commit()
                continue

            scene_payload = {
                **raw_scene,
                "scene_number": scene_number,
                "renderer": renderer_name,
                "video_description": str(video_description),
                "audio_transcription": str(transcription),
                "duration_sec": round(max(1.0, measured_duration), 2),
                "audio_path": audio_info["audio_path"],
                "audio_backend": audio_info["backend"],
            }

            scene_state: VideoProject = {
                **state,
                "current_renderer": renderer_name,
                "scenes": [scene_payload],
            }
            raw_scene["duration_sec"] = scene_payload["duration_sec"]
            result = specialist.run_loop(scene_state, job_id, session)

            if result.get("error") or not result.get("output_path"):
                msg = f"Scene {scene_number}: render failed ({renderer_name}): {result.get('error')}"
                errors.append(msg)
                log.error(msg)
                pipeline_log.append(_pipeline_event("render", msg))
                continue

            rendered_video_path = str(result["output_path"])
            muxed_path = str(scene_dir / f"scene_{scene_number}_muxed.mp4")
            normalized_path = str(scene_dir / f"scene_{scene_number}_normalized.mp4")
            try:
                mux_video_with_audio(rendered_video_path, str(audio_info["audio_path"]), muxed_path)
                normalize_clip_for_concat(muxed_path, normalized_path)
                pipeline_log.append(
                    _pipeline_event(
                        "render",
                        f"scene {scene_number} rendered with {renderer_name} and muxed to {muxed_path}",
                    )
                )
            except Exception as exc:
                msg = f"Scene {scene_number}: post-process failed: {exc}"
                errors.append(msg)
                log.error(msg)
                pipeline_log.append(_pipeline_event("render", msg))
                job.status = "error"
                job.logs = f"{result.get('logs', '')}\n{exc}"[-4000:]
                session.add(job)
                session.commit()
                continue

            job.status = "done"
            job.output_path = muxed_path
            job.logs = (
                f"{result.get('logs', '')}\n"
                f"[audio backend={audio_info['backend']}] duration_sec={measured_duration:.2f}"
            )[-4000:]
            session.add(job)
            session.commit()

            normalized_scene_clips.append(normalized_path)
            scene_results.append(
                {
                    "scene_number": scene_number,
                    "renderer": renderer_name,
                    "video_description": video_description,
                    "audio_transcription": transcription,
                    "audio_path": str(audio_info["audio_path"]),
                    "duration_sec": measured_duration,
                    "output_path": muxed_path,
                }
            )

    final_mp4: str | None = None
    if normalized_scene_clips:
        final_dir = Path(RENDER_OUTPUTS_DIR) / f"project_{project_id}"
        final_dir.mkdir(parents=True, exist_ok=True)
        stitched_path = str(final_dir / "final_with_audio.mp4")
        try:
            final_mp4 = concat_clips(normalized_scene_clips, stitched_path)
            pipeline_log.append(
                _pipeline_event(
                    "compose",
                    f"stitched {len(normalized_scene_clips)} scenes into {final_mp4}",
                )
            )
        except Exception as exc:
            errors.append(f"Final stitch failed: {exc}")
            log.error("Final stitching failed", project_id=project_id, error=str(exc))
            pipeline_log.append(_pipeline_event("compose", f"final stitching failed: {exc}"))

    return {
        "results": {
            "final_mp4": final_mp4,
            "scene_outputs": scene_results,
        },
        "errors": errors,
        "status": "rendering",
        "final_mp4": final_mp4,
        "pipeline_log": pipeline_log,
    }


# ---------------------------------------------------------------------------
# Node: composer  (aggregate results → DB)
# ---------------------------------------------------------------------------


def composer_node(state: VideoProject) -> Dict[str, Any]:
    """Collect results from all specialists and update the Project row."""
    from app.database import engine
    from app.models.project import Project
    from sqlmodel import Session

    project_id = state.get("project_id", "0")
    results = state.get("results", {})
    errors = state.get("errors", [])
    pipeline_log = list(state.get("pipeline_log", []))
    final_mp4 = results.get("final_mp4") if isinstance(results, dict) else None

    final_status = (
        "done" if final_mp4 and not errors
        else "error" if not final_mp4
        else "done_with_errors"
    )
    log.info(
        "composer_node",
        project_id=project_id,
        results=results,
        errors=errors,
        final_status=final_status,
    )
    pipeline_log.append(_pipeline_event("composer", f"composer_node finalized project with status {final_status}"))

    with Session(engine) as session:
        project = session.get(Project, int(project_id))
        if project:
            project.json_plan = json.dumps(state.get("plan", {}))
            project.status = final_status
            project.results = json.dumps(results)
            if errors:
                project.error_message = "; ".join(errors[:5])
            session.add(project)
            session.commit()
            _write_project_report(
                project_id=str(project_id),
                prompt=project.prompt,
                plan=state.get("plan", {}),
                results=results if isinstance(results, dict) else {},
                errors=errors,
                pipeline_log=pipeline_log,
                final_status=final_status,
            )

    return {"status": final_status, "final_mp4": final_mp4, "pipeline_log": pipeline_log}


# ---------------------------------------------------------------------------
# Graph compilation
# ---------------------------------------------------------------------------


def build_graph() -> Any:
    graph = StateGraph(VideoProject)

    # Nodes
    graph.add_node("planner_node", planner_node)
    graph.add_node("specialist_node", specialist_node)
    graph.add_node("composer_node", composer_node)

    # Entry
    graph.set_entry_point("planner_node")

    # Scene-driven execution flow
    graph.add_edge("planner_node", "specialist_node")
    graph.add_edge("specialist_node", "composer_node")
    graph.add_edge("composer_node", END)

    compiled = graph.compile()
    log.info(
        "LangGraph scene/audio graph compiled",
        nodes=["planner_node", "specialist_node", "composer_node"],
    )
    return compiled


compiled_graph = build_graph()
