"""Animate a validated text storyboard with fixed drawing primitives and FFmpeg."""
from functools import lru_cache
import math
import os
import subprocess
import textwrap
from PIL import Image, ImageDraw, ImageFont
from orchestration.renderers.base import RENDER_OUTPUTS_DIR

FPS = 24
W, H = 1280, 720


@lru_cache(maxsize=40)
def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(name, size)


def lines(draw, text, size, width, count, bold=False):
    text = " ".join(text.split())
    while size >= 16:
        face = font(size, bold)
        limit = max(1, int(width / face.getlength("n")))
        for length in range(limit + 5, 0, -1):
            rows = textwrap.wrap(text, length)
            if len(rows) > count:
                break
            if all(draw.textlength(row, font=face) <= width for row in rows):
                return "\n".join(rows), face
        size -= 2
    return textwrap.shorten(text, width=48, placeholder="…"), font(16, bold)


def illustration(kind, t, index):
    panel = Image.new("RGB", (510, 566), "#23234e" if kind == "orbit" else "#f8af79")
    d = ImageDraw.Draw(panel)
    if kind == "orbit":
        for i in range(95):
            x, y = (i * 131 + 17) % 510, (i*i*43 + 47) % 566
            d.ellipse((x, y, x+2, y+2), fill="#b6b1ec")
        for r in [110, 172, 234]:
            d.ellipse((255-r, 283-r, 255+r, 283+r), outline="#686698", width=2)
        for r in range(79, 0, -1):
            d.ellipse((255-r, 283-r, 255+r, 283+r), fill=(255, 210-r, 123-r))
        for j, r in enumerate([110, 172, 234]):
            angle = index + 2.65*j + 5*t*(110/r)**1.5
            x, y = 255 + r*math.cos(angle), 283 + r*math.sin(angle)
            s = [9, 21, 15][j]
            d.ellipse((x-s,y-s,x+s,y+s),fill=["#fff5dc","#95ecde","#ffb1ce"][j])
            if j == 1:
                x += 36*math.cos(9*t)
                y += 36*math.sin(9*t)
                d.ellipse((x-5,y-5,x+5,y+5), fill="white")
    else:
        y = 275 - 134*t
        d.ellipse((135,y-110,355,y+110),fill="#ffefbb")
        for j,c in enumerate(["#ed7d50","#b64a42","#683047","#30243e"]):
            pts = [(x,260+j*72+int(56*math.sin(x/95+t*(j+1)+j*1.85))) for x in range(511)]
            d.polygon(pts+[(510,566),(0,566)],fill=c)
        if kind == "waves":
            panel = Image.new("RGB", panel.size, "#093e46")
            d = ImageDraw.Draw(panel)
            for i in range(48):
                d.line([(x, 153+6*i+85*math.sin(x/68+5*t+i*.1)) for x in range(510)],
                       fill=(75+i*3,202+i,178-i*2),width=3)
    return panel


def render(scene, output):
    n = scene["scene_number"]
    frames = math.ceil(FPS * scene["duration_sec"])
    base = Image.new("RGB", (W,H), "#faf6eb")
    d = ImageDraw.Draw(base)
    d.text((72,82), "FRAMEBLOOM    /    %02d" % n, fill="#b33d1e", font=font(21,True))
    title, face = lines(d,scene["video_description"],66,565,3,True)
    copy, body = lines(d,scene["audio_transcription"],29,565,5)
    mask = Image.new("L",(510,566))
    ImageDraw.Draw(mask).rounded_rectangle((0,0,509,565),radius=34,fill=255)
    cmd = [os.getenv("FFMPEG_BIN","ffmpeg"),"-loglevel","error","-y","-f","rawvideo",
           "-pix_fmt","rgb24","-s","1280x720","-r",str(FPS),"-i","pipe:0",
           "-an","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p",str(output)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as encoder:
        for i in range(frames):
            t = i / max(1,frames-1)
            frame = base.copy()
            frame.paste(illustration(scene["elements"][0], t, n), (696,77), mask)
            draw = ImageDraw.Draw(frame)
            offset = int(36*(1-min(1,t*5))**3)
            draw.multiline_text((70,165+offset),title,font=face,fill="#232422",spacing=5)
            draw.multiline_text((72,410+offset),copy,font=body,fill="#494945",spacing=9)
            draw.line((72,635,626,635),fill="#e5dece",width=6)
            draw.line((72,635,72+int(554*t),635),fill="#d54821",width=6)
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait(timeout=60):
            raise RuntimeError("Video encoding failed")


class CardRenderer:
    def run_loop(self, state, job_id, session):
        from app.models.project import RenderJob
        output = RENDER_OUTPUTS_DIR / str(job_id) / "cards.mp4"
        try:
            render(state["scenes"][0], output)
            return {"output_path": str(output)}
        except Exception as exc:
            job = session.get(RenderJob, job_id)
            job.status = "error"
            job.logs = str(exc)
            session.commit()
            return {"error": str(exc)}
