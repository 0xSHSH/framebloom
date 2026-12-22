"""Local structured planning. Model output is limited to strings and illustration choices."""
import os
import httpx
from typing import Literal
from pydantic import BaseModel, Field


class Card(BaseModel):
    title: str = Field(min_length=1, max_length=90)
    narration: str = Field(min_length=1, max_length=320)
    motif: Literal["orbit", "sunrise", "waves"]


class Storyboard(BaseModel):
    # Explicit fields keep the two-shot contract even on small models.
    opening: Card
    ending: Card


def plan_cards(prompt: str) -> dict:
    model = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")
    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    response = httpx.post(
        url + "/api/chat",
        json={
            "model": model,
            "stream": False,
            "format": Storyboard.model_json_schema(),
            "options": {"temperature": 0, "num_predict": 420},
            "messages": [
                {"role": "system", "content": (
                    "Write two different scenes for a short English explainer. "
                    "Each title must be a specific 2 to 4 word headline. "
                    "Narrate each scene with one concrete sentence of 10 to 16 words. "
                    "Use the orbit motif for space, sunrise for landscape, waves for abstract ideas. "
                    "Return only the requested JSON."
                )},
                {"role": "user", "content": prompt},
            ],
        },
        timeout=180,
    )
    response.raise_for_status()
    story = Storyboard.model_validate_json(response.json()["message"]["content"])
    return {
        "planner": "ollama",
        "model": model,
        "scenes": [
            {"video_description": card.title, "audio_transcription": card.narration,
             "renderer": "cards", "elements": [card.motif]}
            for card in (story.opening, story.ending)
        ],
    }
