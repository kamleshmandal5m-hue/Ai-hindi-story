import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import edge_tts
from openai import OpenAI
from PIL import Image, ImageDraw
from moviepy import AudioFileClip, ImageClip, CompositeAudioClip, concatenate_videoclips

VOICE = "hi-IN-MadhurNeural"
SIZE = (1280, 720)


def run_ffmpeg_check():
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg नहीं मिला। पहले FFmpeg install करके PATH में जोड़ें।")


def clean_json(text: str):
    text = text.strip()
    text = re.sub(r"^\`\`\`(?:json)?", "", text)
    text = re.sub(r"\`\`\`$", "", text).strip()
    return json.loads(text)


def make_story(client: OpenAI, topic: str, duration: int):
    # Roughly one scene per 12 seconds, capped to keep API usage manageable.
    count = max(1, min(45, round(duration / 12)))
    prompt = f"""
तुम हिंदी कहानीकार और फिल्म निर्देशक हो। इस विषय पर लगभग {duration} सेकंड की पूरी,
भावनात्मक और परिवार के साथ देखी जा सकने वाली कहानी बनाओ: {topic}
कहानी को {count} दृश्यों में बाँटो। हर दृश्य में narration ऐसा हो जिसे हिंदी TTS साफ पढ़ सके।
हर दृश्य का narration लगभग {max(8, int(duration / count) - 1)} सेकंड का हो।
केवल वैध JSON लौटाओ, इस schema के अनुसार:
{{"title":"हिंदी शीर्षक","scenes":[{{"narration":"हिंदी वॉइसओवर","visual_prompt":"English cinematic image prompt; Indian rural setting; consistent character appearance"}}]}}
एक ही किसान का चेहरा, कपड़े और उम्र सभी दृश्यों में एक जैसे रखने का निर्देश हर visual_prompt में शामिल करो।
"""
    response = client.chat.completions.create(
        model=os.getenv("OPENAI_TEXT_MODEL", "gpt-4o-mini"),
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    data = clean_json(response.choices[0].message.content)
    if not data.get("scenes"):
        raise RuntimeError("AI ने कोई दृश्य नहीं लौटाया।")
    return data


def placeholder_image(path: Path, label: str):
    image = Image.new("RGB", SIZE, (35, 48, 42))
    draw = ImageDraw.Draw(image)
    draw.text((60, 320), label[:90], fill="white")
    image.save(path)


def generate_image(client: OpenAI, prompt: str, path: Path):
    try:
        result = client.images.generate(
            model=os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1"),
            prompt=prompt + ", cinematic realistic Indian village film still, 16:9 landscape, no text, no watermark",
            size="1536x1024",
        )
        import base64
        raw = base64.b64decode(result.data[0].b64_json)
        path.write_bytes(raw)
        img = Image.open(path).convert("RGB")
        # Center crop to 16:9 for video.
        w, h = img.size
        target_ratio = 16 / 9
        if w / h > target_ratio:
            nw = int(h * target_ratio)
            left = (w - nw) // 2
            img = img.crop((left, 0, left + nw, h))
        else:
            nh = int(w / target_ratio)
            top = (h - nh) // 2
            img = img.crop((0, top, w, top + nh))
        img.resize(SIZE).save(path, quality=92)
    except Exception as exc:
        raise RuntimeError(f"Image generation failed: {exc}") from exc


async def make_voice(text: str, path: Path):
    communicate = edge_tts.Communicate(text=text, voice=VOICE, rate="+0%")
    await communicate.save(str(path))


def build_video(data, workdir: Path, output: Path, duration: int):
    clips = []
    audio_files = []
    for i, scene in enumerate(data["scenes"], start=1):
        image_path = workdir / f"scene_{i:03}.png"
        voice_path = workdir / f"voice_{i:03}.mp3"
        audio = AudioFileClip(str(voice_path))
        audio_files.append(audio)
        # A little visual hold after each spoken scene, then normalize to target length.
        clip_duration = max(2.0, audio.duration + 0.4)
        clip = ImageClip(str(image_path)).with_duration(clip_duration).with_audio(audio)
        clips.append(clip)

    video = concatenate_videoclips(clips, method="compose")
    # Fit requested duration by changing playback speed slightly, avoiding extreme changes.
    if video.duration > duration:
        video = video.with_speed_scaled(factor=video.duration / duration)
    video.write_videofile(
        str(output), fps=24, codec="libx264", audio_codec="aac",
        preset="medium", threads=4
    )
    video.close()
    for audio in audio_files:
        audio.close()


def main():
    parser = argparse.ArgumentParser(description="Hindi AI story video maker")
    parser.add_argument("--topic", required=True, help="कहानी का विषय")
    parser.add_argument("--duration", type=int, default=10, help="वीडियो अवधि सेकंड में (10 से 900)")
    parser.add_argument("--output", default="output/story.mp4", help="आउटपुट MP4 फाइल")
    args = parser.parse_args()

    if not 10 <= args.duration <= 900:
        parser.error("--duration 10 से 900 सेकंड के बीच होना चाहिए")
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY सेट नहीं है। README में दिए निर्देश देखें।")

    run_ffmpeg_check()
    client = OpenAI()
    workdir = Path("work")
    workdir.mkdir(exist_ok=True)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    print("कहानी और दृश्यों की तैयारी हो रही है...")
    story = make_story(client, args.topic, args.duration)
    (workdir / "story.json").write_text(
        json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    async def prepare():
        for i, scene in enumerate(story["scenes"], start=1):
            print(f"दृश्य {i}/{len(story['scenes'])}: तस्वीर और आवाज़...")
            generate_image(client, scene["visual_prompt"], workdir / f"scene_{i:03}.png")
            await make_voice(scene["narration"], workdir / f"voice_{i:03}.mp3")

    asyncio.run(prepare())
    print("MP4 वीडियो तैयार की जा रही है...")
    build_video(story, workdir, output, args.duration)
    print(f"तैयार: {output.resolve()}")


if __name__ == "__main__":
    main()
