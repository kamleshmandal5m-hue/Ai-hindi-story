import argparse
import asyncio
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import edge_tts
from moviepy import VideoFileClip, concatenate_videoclips

VOICE = "hi-IN-MadhurNeural"
API_URL = "https://api.wavespeed.ai/api/v3/wavespeed-ai/wan-2.2/t2v-480p"
RESULT_URL = "https://api.wavespeed.ai/api/v3/predictions/{}/result"

BEATS = [
    ("गाँव में एक गरीब किसान रहता था। वह मेहनती था, लेकिन उसके पास बहुत कम साधन थे।",
     "A poor Indian farmer in simple worn cotton clothes works alone in a rural field at sunrise, realistic Indian village, cinematic establishing shot, natural light."),
    ("एक दिन खेत की मिट्टी खोदते समय उसकी कुदाल किसी कठोर चीज़ से टकराई।",
     "The same poor Indian farmer discovers an old mysterious pot partly buried in the soil, kneels and carefully brushes dirt away, cinematic close shot."),
    ("मिट्टी हटाते ही उसे एक चमकता हुआ सोने का जादुई घड़ा दिखाई दिया।",
     "The farmer uncovers an ancient golden pot glowing with magical warm light in a realistic rural Indian field, astonished expression, cinematic camera push-in."),
    ("किसान ने घड़े को उठाया तो उसमें से सुनहरी रोशनी फैलने लगी।",
     "The same farmer carefully lifts the glowing golden pot, golden light spills across his face and the field, realistic cinematic magical realism."),
    ("उसने घड़े को घर ले जाकर अपनी पत्नी को दिखाया। दोनों हैरान रह गए।",
     "Inside a humble Indian village home, the farmer shows the glowing golden pot to his surprised wife, warm lantern light, realistic cinematic scene."),
    ("घड़े से सोने के सिक्के निकलने लगे, लेकिन किसान ने लालच नहीं किया।",
     "A few golden coins appear from the magical pot as the humble farmer watches in wonder, restrained magical glow, realistic film look."),
    ("उसने गाँव के गरीब लोगों की मदद करने का फैसला किया।",
     "The farmer generously shares food and help with poor villagers, emotional hopeful rural Indian village scene, cinematic realism."),
    ("धीरे-धीरे पूरे गाँव में खुशहाली लौट आई और किसान सबका प्रिय बन गया।",
     "A once struggling Indian village becomes lively and prosperous, the humble farmer smiles among grateful villagers, golden evening light, realistic cinematic wide shot.")
]

def request_json(url, api_key, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(url, data=body, headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }, method="GET" if body is None else "POST")
    try:
        with urlopen(req, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"WaveSpeed API HTTP {exc.code}: {detail}") from exc

def generate_clip(api_key, prompt, path):
    # Submit exactly once: an uncertain submit must not be repeated because it may be billed twice.
    submitted = request_json(API_URL, api_key, {
        "prompt": prompt + " Photorealistic live-action film, consistent same farmer, natural human movement, no text, no watermark.",
        "negative_prompt": "cartoon, animation, blurry, distorted face, extra fingers, subtitles, watermark",
        "size": "832*480",
        "duration": 5,
    })
    task = submitted.get("data", submitted)
    task_id = task.get("id")
    if not task_id:
        raise RuntimeError(f"Wan API did not return a task id: {submitted}")
    deadline = time.time() + 900
    while time.time() < deadline:
        result_body = request_json(RESULT_URL.format(task_id), api_key)
        result = result_body.get("data", result_body)
        status = result.get("status")
        if status == "completed":
            outputs = result.get("outputs") or []
            video_url = outputs[0] if outputs else None
            if isinstance(video_url, dict):
                video_url = video_url.get("url")
            if not video_url:
                raise RuntimeError(f"Wan completed without a video URL: {result}")
            with urlopen(video_url, timeout=120) as response:
                path.write_bytes(response.read())
            return
        if status in {"failed", "cancelled", "timeout", "deleted"}:
            raise RuntimeError(f"Wan generation {status}: {result.get('error', result)}")
        time.sleep(3)
    raise TimeoutError(f"Wan task {task_id} did not finish within 15 minutes")

async def make_voice(text, path):
    await edge_tts.Communicate(text=text, voice=VOICE, rate="+0%").save(str(path))

def main():
    parser = argparse.ArgumentParser(description="Hindi story video generator using Wan 2.2")
    parser.add_argument("--topic", required=True, help="कहानी का विषय")
    parser.add_argument("--duration", type=int, default=10, help="वीडियो अवधि सेकंड में (10 से 900)")
    parser.add_argument("--output", default="output/story.mp4")
    args = parser.parse_args()
    if not 10 <= args.duration <= 900:
        parser.error("--duration 10 से 900 सेकंड के बीच होना चाहिए")
    api_key = os.getenv("WAVESPEED_API_KEY")
    if not api_key:
        raise SystemExit("GitHub Secret WAVESPEED_API_KEY सेट नहीं है।")
    if not shutil.which("ffmpeg"):
        raise SystemExit("FFmpeg install नहीं है।")

    workdir = Path("work")
    workdir.mkdir(exist_ok=True)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    count = (args.duration + 4) // 5
    narration = []
    clips = []
    try:
        for i in range(count):
            line, visual = BEATS[i % len(BEATS)]
            prompt = f"Story topic: {args.topic}. Scene {i+1}: {visual}"
            clip_path = workdir / f"scene_{i+1:03}.mp4"
            print(f"Wan 2.2 दृश्य {i+1}/{count} बना रहा है...")
            generate_clip(api_key, prompt, clip_path)
            narration.append(line)
            clips.append(VideoFileClip(str(clip_path)))

        video = concatenate_videoclips(clips, method="compose")
        if video.duration > args.duration:
            video = video.subclipped(0, args.duration)
        silent_path = workdir / "silent.mp4"
        video.write_videofile(str(silent_path), fps=24, codec="libx264", audio=False, preset="medium")
        video_duration = video.duration
        video.close()
        for clip in clips:
            clip.close()

        voice_path = workdir / "narration.mp3"
        asyncio.run(make_voice(" ".join(narration), voice_path))
        subprocess.run([
            "ffmpeg", "-y", "-i", str(silent_path), "-i", str(voice_path),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
            "-af", "apad", "-t", str(video_duration), str(output)
        ], check=True)
        print(f"तैयार MP4: {output}")
    finally:
        for clip in clips:
            try:
                clip.close()
            except Exception:
                pass

if __name__ == "__main__":
    main()
