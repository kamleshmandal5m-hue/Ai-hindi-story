# AI Hindi Story Video Generator

A small Python project that turns a Hindi story idea into a narrated MP4 with AI-generated scene images.

## What it does
- Generates a scene-by-scene Hindi story using the OpenAI API.
- Generates one illustration per scene.
- Creates Hindi narration with Edge TTS.
- Adds gentle background music if you provide an MP3.
- Combines everything into an MP4.

## Requirements
- Python 3.10+
- FFmpeg installed and available on PATH
- An OpenAI API key with access to text and image generation
- Internet access for Edge TTS

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

Set your API key (do not commit it to GitHub):

**Windows PowerShell**
```powershell
$env:OPENAI_API_KEY="your-key"
```

**Linux/macOS**
```bash
export OPENAI_API_KEY="your-key"
```

## Make a 10-second sample

```bash
python main.py --topic "एक गरीब किसान को खेत में जादुई सोने का घड़ा मिलता है" --duration 10 --output sample.mp4
```

## Make a 10–15 minute story

```bash
python main.py --topic "एक गरीब किसान को खेत में जादुई सोने का घड़ा मिलता है" --duration 720 --output kahani.mp4
```

Use `--duration 600` for 10 minutes or `--duration 900` for 15 minutes. The first run can take time because it generates multiple images and voice clips.

Optional background music: put a royalty-free MP3 at `assets/music.mp3`. Keep music low under narration.

## Important
- This repository contains the generator code, not a pre-rendered video.
- Video generation uses paid API access where applicable. API usage may incur charges.
- Edge TTS is an online service and needs internet access.
- Never paste API keys into source files or commit them.