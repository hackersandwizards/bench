# Transcription

`transcribe [-o outdir] file...` writes a `.txt` transcript and `.srt` subtitles for each recording. Both files go next to the input by default.

Download **Cohere Transcribe 2** in T3 Code's speech settings. The command reads the model at `~/.t3/userdata/speech/models/cohere-transcribe-2.0-Q8_0.gguf`. It converts each input to 16 kHz mono with ffmpeg and runs [transcribe.cpp 0.6.0](https://pypi.org/project/transcribe-cpp/0.6.0/) through uv. The model detects the spoken language automatically, and the engine splits audio longer than 35 seconds internally.

Subtitles use the model's word timestamps at 10 ms resolution. Each cue ends at sentence-ending punctuation or splits at a word boundary when the sentence runs past about 10 seconds.

## Why two models

On 2026-12-21, bench switched T3 Code dictation to **Cohere Transcribe 2 Nano** (503 MB) for lower latency. The `transcribe` command uses the full **Cohere Transcribe 2** 2B model (2243 MB), where offline accuracy matters more than dictation latency.

T3 Code's bundled catalog lists these word error rates and processing times:

| Model | German WER | English WER | Time per 30 s of audio |
| --- | ---: | ---: | ---: |
| Cohere Transcribe 2 Nano | 4.4% | 4.05% | 0.96 s |
| Cohere Transcribe 2 (2B) | 3.31% | 3.27% | 3.19 s |
| Parakeet Ultra (previous default) | 4.58% | 4.26% | 1.3 s |

Bench's 2026-10-31 German test measured 7.11% for chunked Parakeet TDT v3 and 6.25% for Whisper. Cohere Transcribe 2 has not yet been measured on the bench test sets.
