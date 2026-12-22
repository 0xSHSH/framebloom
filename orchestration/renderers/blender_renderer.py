"""
Framebloom — Blender bpy renderer.

LLM generates a Python script using the Blender Python API (bpy).
Executed via `blender --background --python script.py`.
Install Blender: brew install blender  OR  use the Docker image.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict

import structlog

from orchestration.renderers.base import RendererSpecialist, SUBPROCESS_TIMEOUT
from orchestration.state import VideoProject

log: structlog.BoundLogger = structlog.get_logger(__name__)

SYSTEM_PROMPT = """\
You are a Blender 3D expert at Framebloom, writing production-ready bpy Python scripts
for technical 3D explainers and data visualization sequences.

Your output serves SaaS teams and technical educators who need simple, clean 3D animations:
bar charts in 3D space, product geometry, network sphere diagrams, architectural flows.
Keep it structured — NOT cinematic or photorealistic.

━━━ OUTPUT CONTRACT ━━━

1. Return ONLY the Python code — no markdown fences, no explanation.
2. OUTPUT_PATH variable is pre-injected at the top — use it as-is.
3. Do NOT call bpy.ops.wm.save_mainfile().
4. Last line MUST be: bpy.ops.render.render(animation=True)

━━━ REQUIRED SCRIPT STRUCTURE ━━━

# Step 1: Factory reset
bpy.ops.wm.read_factory_settings(use_empty=True)

# Step 2: Scene setup
scene = bpy.context.scene
scene.render.resolution_x = 1280
scene.render.resolution_y = 720
scene.render.fps = 24
scene.frame_start = 1
scene.frame_end = int(duration_sec * 24)  # duration_sec injected by orchestrator

# Step 3: Output config
scene.render.filepath = OUTPUT_PATH
scene.render.image_settings.file_format = "FFMPEG"
scene.render.ffmpeg.format = "MPEG4"
scene.render.ffmpeg.codec = "H264"

# Step 4: Create objects, materials, lights, camera
# Step 5: Set keyframes for animation
# Step 6: Render
bpy.ops.render.render(animation=True)

━━━ CAMERA SETUP (always include) ━━━

bpy.ops.object.camera_add(location=(0, -8, 4))
camera = bpy.context.active_object
camera.rotation_euler = (1.1, 0, 0)
scene.camera = camera

━━━ LIGHTING SETUP (always include) ━━━

# Key light
bpy.ops.object.light_add(type="AREA", location=(3, -3, 6))
key = bpy.context.active_object
key.data.energy = 500
key.data.size = 3

# Fill light
bpy.ops.object.light_add(type="AREA", location=(-4, -2, 4))
fill = bpy.context.active_object
fill.data.energy = 150

━━━ MATERIAL CREATION ━━━

def make_material(name, r, g, b, roughness=0.4):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (r, g, b, 1)
    bsdf.inputs["Roughness"].default_value = roughness
    return mat

# Apply: obj.data.materials.append(mat)

━━━ KEYFRAME ANIMATION ━━━

# Set property at frame, insert keyframe
scene.frame_set(1)
obj.scale = (1, 1, 0)   # start flat
obj.keyframe_insert(data_path="scale", frame=1)

scene.frame_set(24)     # 1 second later
obj.scale = (1, 1, 1)   # grow to full height
obj.keyframe_insert(data_path="scale", frame=24)

# Smooth interpolation (F-curve easing)
for fcurve in obj.animation_data.action.fcurves:
    for kp in fcurve.keyframe_points:
        kp.interpolation = "BEZIER"
"""

# Common blender binary locations
_BLENDER_CANDIDATES = [
    "blender",
    "/usr/bin/blender",
    "/Applications/Blender.app/Contents/MacOS/Blender",
    "/opt/homebrew/bin/blender",
]


def _find_blender() -> str | None:
    for candidate in _BLENDER_CANDIDATES:
        if shutil.which(candidate):
            return candidate
    return None


class BlenderRenderer(RendererSpecialist):
    renderer_name = "blender"

    def get_system_prompt(self, state: VideoProject, output_path: str) -> str:
        return SYSTEM_PROMPT

    def execute_code(self, code: str, output_path: str, job_id: int) -> Dict[str, Any]:
        """
        1. Inject OUTPUT_PATH into generated script.
        2. Run `blender --background --python script.py`.
        3. Return result dict.
        """
        blender_bin = _find_blender()
        if not blender_bin:
            return {
                "output_path": None,
                "logs": "Blender binary not found",
                "error": (
                    "blender not installed or not in PATH. "
                    "Install: brew install blender  OR  apt-get install blender"
                ),
            }

        output_dir = Path(output_path).parent
        output_dir.mkdir(parents=True, exist_ok=True)

        # Inject OUTPUT_PATH at top of script
        full_code = f'OUTPUT_PATH = r"{output_path}"\n\n' + code

        with tempfile.NamedTemporaryFile(
            suffix=".py",
            mode="w",
            delete=False,
            dir=str(output_dir),
            prefix=f"blender_{job_id}_",
        ) as tmp:
            tmp.write(full_code)
            script_path = tmp.name

        log.info("Running Blender", binary=blender_bin, script=script_path, job_id=job_id)

        try:
            result = subprocess.run(
                [blender_bin, "--background", "--python", script_path],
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
                    "error": f"Blender exited {result.returncode}:\n{result.stderr[-1000:]}",
                }
            return {"output_path": output_path, "logs": logs, "error": None}

        except subprocess.TimeoutExpired:
            return {
                "output_path": None,
                "logs": f"Timed out after {SUBPROCESS_TIMEOUT}s",
                "error": "Blender render timeout (may need to increase RENDERER_TIMEOUT_SEC)",
            }
        except Exception as exc:
            return {"output_path": None, "logs": "", "error": str(exc)}
        finally:
            Path(script_path).unlink(missing_ok=True)
