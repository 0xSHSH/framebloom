# Framebloom

Write a prompt, choose how to render it, and follow each scene from planning to MP4.

![Framebloom video studio in the light theme](docs/studio.png)

## Watch a sample

[![Earth in orbit, a Framebloom motion card](docs/render.png)](https://github.com/0xSHSH/framebloom/raw/main/docs/Framebloom.mp4)

[Download the narrated MP4](https://github.com/0xSHSH/framebloom/raw/main/docs/Framebloom.mp4) · 8.33 seconds · 1280 × 720

This example uses the local model’s two orbit scenes with edited headlines and narration for accuracy. The [end-to-end test](https://github.com/0xSHSH/framebloom/actions/runs/51087102780) includes the unedited model output and storyboard in its **Framebloom-video** artifact. The test submits a prompt in Chrome, runs Ollama and Celery, plays the result, checks for audible audio and decodes the full file with FFmpeg.

## Using the studio

- Open `app/templates/index.html` directly to try the interface offline. Generating and saving videos requires the running application.
- Pick an illustrated idea to fill the editor, then change the prompt. Drafts and theme preference stay in the current browser.
- Leave **Auto renderer** selected or choose one or more engines. Use **Ctrl + Enter** or **⌘ + Enter** to submit.
- Open **Projects** to search the latest 50 projects, filter by status, inspect scene plans, reuse prompts or download completed videos.
- Use the moon or sun button to switch themes.

<details><summary>Dark theme and mobile preview</summary>

<img src="docs/dark.png" width="72%" alt="Dark studio with engine choices"> <img src="docs/mobile.png" width="24%" alt="Mobile studio">

</details>

**Local development only.** The rendering workers execute generated code. Use trusted input and an isolated environment. Do not expose the API or workers to untrusted users.

## Architecture at a Glance

```
Browser (HTML + CSS + JavaScript)
        │
        ▼
┌─────────────────────────────────────────────┐
│  FastAPI  (Python 3.11)                    │
│  • LangGraph planner / router               │
│  • SSE progress stream                      │
│  • Jinja2 templates                         │
└────────────┬────────────────────────────────┘
             │ Celery tasks (Redis broker)
    ┌────────▼────────┐      ┌──────────────────────┐
    │  Celery Workers │      │  Node Renderer       │
    │  • MoviePy      │─────▶│  (Express, port 3000)│
    │  • Manim        │ HTTP │  • Remotion          │
    │  • Blender bpy  │      │  • Rendervid         │
    │  • OpenCV       │      │  • Motion Canvas     │
    │  • HTML/Playwright      └──────────────────────┘
    └─────────────────┘
             │
        SQLite (SQLModel)
```

## Renderer choices

**Local AI · Motion cards** uses Ollama to write two short English scenes. The model picks an illustration for each scene from orbits, sunrise and waves. Pillow draws the animation and FFmpeg combines it with synthesized narration into a 720p MP4. These are animated explainers, with a fixed library of illustrations. Review generated facts before sharing.

With cloud keys, the editor also offers Manim, OpenCV, HTML + Playwright, Remotion and Motion Canvas. Availability depends on installed runtime libraries and the Node service. The planner can distribute scenes across selected engines.

## Quick Start (Docker — recommended)

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) ≥ 24
- `docker compose` CLI plugin

### 1. Clone and configure
```bash
git clone https://github.com/0xSHSH/framebloom.git
cd framebloom
cp .env.example .env          # no API key needed for local motion cards
```

### 2. Build & launch
```bash
./start.sh
```

The first launch downloads the Qwen 2.5 1.5B model and builds the containers. Open [the studio](http://localhost:8000), select **Local AI · Motion cards** and try “Explain how gravity keeps Earth in orbit around the Sun.” Click **Generate video** and use **Download final MP4** when the project finishes. Auto also uses motion cards when no cloud keys are set.

Stop with Ctrl+C. To remove the containers while retaining your projects and model, run `docker compose --profile local-ai down`. For cloud-only use, set a provider key in `.env` and run `docker compose up --build`.

This starts the following services
| Service | URL |
|---------|-----|
| Ollama (local-ai profile) | Internal Compose network |
| FastAPI app | http://localhost:8000 |
| Node renderer | Internal Compose network |
| Redis | localhost:6379 |
| Celery worker | (background) |

### 3. Verify
```bash
# FastAPI health
curl http://localhost:8000/health
# → {"status":"healthy"}

# Studio UI
curl http://localhost:8000/
# → Framebloom HTML page


```

---

## Local Dev (no Docker)

### Python (FastAPI + Celery)

```bash
# Create virtual env
python3.11 -m venv .venv && source .venv/bin/activate

# Install deps
pip install -r requirements.txt

# Start Redis (if not using Docker)
redis-server &

# Start FastAPI
uvicorn app.main:app --reload --port 8000

# Start Celery worker (new terminal)
celery -A celery_tasks.celery_app worker --loglevel=info
```

### Node renderer

```bash
cd node-renderer
npm install
npm run dev     # uses nodemon for hot-reload
```

---

## Project Structure

```
Framebloom/
├── app/                    # FastAPI application
│   ├── __init__.py
│   ├── main.py             # entry point, lifespan, health routes
│   ├── routers/            # per-feature APIRouter modules (Phase 1+)
│   ├── models/             # SQLModel ORM + Pydantic schemas
│   ├── services/           # business logic (LLM calls, renderer proxy)
│   └── templates/          # Jinja2 HTML templates
├── node-renderer/          # Express micro-service
│   ├── package.json
│   └── src/
│       └── index.js
├── orchestration/          # LangGraph graphs & nodes (Phase 1+)
├── celery_tasks.py         # Celery app factory + task definitions
├── requirements.txt
├── Dockerfile              # Python app image
├── Dockerfile.node         # Node renderer image
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `NVIDIA_API_KEY` | — | NVIDIA NIM key |
| `GROQ_API_KEY` | — | Groq fallback key |
| `REDIS_URL` | `redis://redis:6379/0` | Redis broker URL |
| `NODE_RENDERER_URL` | `http://node_renderer:3000` | Node service URL |
| `ENVIRONMENT` | `development` | `development` / `production` |
| `LOG_LEVEL` | `info` | Logging verbosity |
| `SECRET_KEY` | — | FastAPI session key (required in prod) |

---

## Browser checks

Run these commands from the repository root with Node.js 20 or later. The test uses simulated API and progress events. It checks both themes, narrow screens, draft persistence, renderer selection, project search and submission errors. It does not call an AI service or encode a video.

```bash
npm install --no-save --no-package-lock playwright
npx playwright install chromium
node tests/studio.cjs
```

## License

[MIT](LICENSE)


---

If you found this repository useful, you can support [Shanmukh Sharma’s open-source work](https://buymeacoffee.com/shanmukhsharma).

[![Buy me a coffee](https://img.shields.io/badge/Buy_me_a_coffee-FFDD00?style=flat-square&logo=buymeacoffee&logoColor=000000)](https://buymeacoffee.com/shanmukhsharma)
