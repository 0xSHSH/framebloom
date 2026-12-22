"""
Framebloom — Pydantic schemas for structured LLM outputs.
"""
from typing import List, Optional
from pydantic import BaseModel, Field

class Scene(BaseModel):
    scene_number: int = Field(..., description="Unique index of the scene")
    renderer: str = Field(..., description="Renderer to use for this scene (e.g., opencv, manim, remotion)")
    video_description: str = Field(..., description="Visual description of the scene for video generation")
    audio_transcription: str = Field(..., description="Narration script for this scene")
    duration_sec: int = Field(
        default=8,
        ge=1,
        le=60,
        description="Initial duration estimate in seconds (will be replaced by actual generated audio duration)",
    )
    elements: List[str] = Field(default_factory=list, description="List of visual elements appearing in the scene")

class VideoPlan(BaseModel):
    recommended_renderers: List[str] = Field(..., description="List of suggested renderers (e.g., manim, remotion, opencv)")
    scenes: List[Scene] = Field(..., description="Sequence of visual scenes")
    narration_text: str = Field(..., description="Full narration text for all scenes combined")
    style_notes: Optional[str] = Field(None, description="Hints about font, palette, or mood")
