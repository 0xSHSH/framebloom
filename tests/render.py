"""Run against an isolated studio with a real worker and local model."""
import json
import subprocess
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

origin = "http://127.0.0.1:8432"
prompt = ("Make a two-scene science explainer about gravity and orbits. "
          "Explain how the Sun's gravity bends Earth's path, then why the Moon orbits Earth. "
          "Use the orbit motif in both scenes.")
with sync_playwright() as api:
    browser = api.chromium.launch(channel="chrome")
    page = browser.new_page()
    page.goto(origin)
    page.fill("#prompt", prompt)
    page.click("#engine")
    page.locator("#choices label").filter(has_text="Local AI").click()
    with page.expect_response(lambda r: r.url.endswith("/projects") and r.request.method == "POST") as req:
        page.click("#generate")
    assert req.value.status == 201, req.value.text()
    project_id = req.value.json()["project_id"]
    url = f"{origin}/projects/{project_id}"
    with httpx.Client() as client:
        for _ in range(160):
            project = client.get(url).raise_for_status().json()
            if project["status"] in ("error", "done", "done_with_errors"):
                break
            time.sleep(2)
        print(project["status"], project["error_message"], project["plan"], flush=True)
        assert project["status"] == "done"
        assert project["plan"]["planner"] == "ollama"
        assert len(project["render_jobs"]) == 2
        assert all(j["status"]=="done" and "silence_fallback" not in j["logs"]
                   for j in project["render_jobs"])
        media = client.get(url+"/final-output").raise_for_status()
        Path("Framebloom.mp4").write_bytes(media.content)
        Path("storyboard.json").write_text(json.dumps(project["plan"], indent=2))
    page.wait_for_selector('video[src$="final-output"]',timeout=20000)
    page.locator('video[src$="final-output"]').first.evaluate(
        "async v => { v.muted = true; await v.play() }")
    page.wait_for_function("document.querySelector('video').currentTime > 0.5")
    browser.close()
probe = json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json","Framebloom.mp4"]))
v = next(x for x in probe["streams"] if x["codec_type"]=="video")
a = next(x for x in probe["streams"] if x["codec_type"]=="audio")
assert (v["width"],v["height"],v["codec_name"],a["codec_name"]) == (1280,720,"h264","aac")
assert float(probe["format"]["duration"]) > 2
subprocess.run(["ffmpeg","-v","error","-xerror","-i","Framebloom.mp4","-f","null","-"],check=True)
pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-i", "Framebloom.mp4",
                               "-ac", "1", "-ar", "8000", "-f", "s16le", "-"])
from array import array
assert max(map(abs, array("h", pcm))) > 500, "No audible narration"
print("Playback and full decode passed",probe["format"]["duration"],"seconds")
