"""
Framebloom — LangGraph shared state definition.

Phase 2: adds `current_renderer` for fan-out, and proper reducers for
`results` and `errors` so parallel specialist branches merge cleanly.
"""
from __future__ import annotations

from typing import Annotated, Any, Dict, List, Optional

from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


# ---------------------------------------------------------------------------
# Reducers for parallel fan-out merging
# ---------------------------------------------------------------------------


def _merge_dicts(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """Merge two dicts; newer values (b) win on key conflicts."""
    return {**a, **b}


def _extend_list(a: List[Any], b: List[Any]) -> List[Any]:
    """Concatenate two lists without de-duplication."""
    return list(a) + list(b)


# ---------------------------------------------------------------------------
# Shared graph state
# ---------------------------------------------------------------------------


class VideoProject(TypedDict, total=False):
    """Mutable state shared across all LangGraph nodes."""

    # Identity
    project_id: str          # PK of Project row (as str)
    user_prompt: str         # raw text from the user

    # Planning outputs
    plan: Dict[str, Any]                  # full JSON plan from planner node
    chosen_renderers: List[str]           # e.g. ["moviepy", "opencv"]
    scenes: List[Dict[str, Any]]          # [{renderer, video_description, audio_transcription, duration_sec, ...}]
    narration_text: str                   # voice-over / subtitle text

    # Fan-out: set by Send() when routing to a specialist node
    current_renderer: str

    # Parallel-safe execution tracking (reducers merge across branches)
    status: Annotated[str, lambda a, b: b]                            # last-write-wins
    results: Annotated[Dict[str, Any], _merge_dicts]                  # final output + per-scene artifacts
    errors: Annotated[List[str], _extend_list]                        # accumulated error messages
    pipeline_log: Annotated[List[str], _extend_list]                  # high-level planner/render/composer events

    # Final output
    final_mp4: Optional[str]    # merged video path (Phase 5+)

    # LangGraph message accumulation
    messages: Annotated[list, add_messages]
