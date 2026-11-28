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
SPACE_URL = "https://lightricks-ltx-video-distilled.hf.space"
API_NAME = "text_to_video"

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

def generate_clip(prompt, path):
    # Public Hugging Face ZeroGPU Space: no paid API key or billing setup.
    data = [
        prompt + " Photorealistic live-action film, consistent same farmer, natural human movement, no text, no watermark.",
        "worst quality, blurry, distorted face, extra fingers, cartoon, watermark",
        "",
        "",
        480, 832,
        "text-to-video",
        5.0,
        9,
        42,
        True,
        1.0,
        True,
    ]
    headers = {"Content-Type": "application/json"}
    hf_token = os.getenv("HF_TOKEN")
    if hf_token:
        headers["Authorization"] = f"Bearer {hf_token}"

    submit = Request(
        f"{SPACE_URL}/gradio_api/call/{API_NAME}",
        data=json.dumps({"data": data}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(submit, timeout=60) as response:
            submitted = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Free Hugging Face Space submit failed (HTTP {exc.code}): {detail}") from exc

    event_id = submitted.get("event_id")
    if not event_id:
        raise RuntimeError(f"Free Space did not return an event id: {submitted}")

    result_req = Request(
        f"{SPACE_URL}/gradio_api/call/{API_NAME}/{event_id}",
        headers=headers,
        method="GET",
    )
    try:
        with urlopen(result_req, timeout=360) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Free Hugging Face Space result failed (HTTP {exc.code}): {detail}") from exc

    for block in reversed([b for b in raw.split("\n\n") if b.strip()]):
        event = None
        payload = None
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                payload = line.split(":", 1)[1].strip()
        if event == "error":
            raise RuntimeError(f"Free video generation failed: {payload}")
        if event == "complete" and payload:
            result = json.loads(payload)
            first = result[0] if isinstance(result, list) else result
            video_info = first.get("video") if isinstance(first, dict) else None
            video_url = video_info.get("url") if isinstance(video_info, dict) else None
            if not video_url and isinstance(first, dict):
                video_url = first.get("url")
            if not video_url:
                raise RuntimeError(f"Free Space returned no video URL: {result}")
            with urlopen(video_url, timeout=120) as video_response:
                path.write_bytes(video_response.read())
            return
    raise RuntimeError("Free Hugging Face Space timed out or closed before returning a video. Try again later; its GPU queue is shared.")

async def make_voice(text, path):
    await edge_tts.Communicate(text=text, voice=VOICE, rate="+0%").save(str(path))

def main():
    parser = argparse.ArgumentParser(description="Free Hindi story video generator using a public Hugging Face Space")
    parser.add_argument("--topic", required=True, help="कहानी का विषय")
    parser.add_argument("--duration", type=int, default=10, help="वीडियो अवधि सेकंड में (10 से 40)")
    parser.add_argument("--output", default="output/story.mp4")
    args = parser.parse_args()
    if not 10 <= args.duration <= 40:
        parser.error("--duration 10 से 40 सेकंड के बीच होना चाहिए")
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
            print(f"Free Hugging Face दृश्य {i+1}/{count} बना रहा है...")
            generate_clip(prompt, clip_path)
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
