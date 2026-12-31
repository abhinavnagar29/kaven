# ADR 022: Voice in and out, offline, access controlled by the password not a voice-print

Status: accepted, 2026-12-24.

## Context

The owner asked for voice support and for TRAVO to "work through my voice only." Asked directly whether that
meant real speaker verification (a voice-print, with enrollment and a real error rate) or relying on the
password already built (ADR 020), he chose the password.

## Decision

- `core/voice.py`: `transcribe()` (faster-whisper, CPU, the "base" model, offline). `synthesize()` tries
  Microsoft's free Edge neural voices first (`edge-tts`, `en-IN-PrabhatNeural`, Indian English, male) --
  this laptop's own Windows SAPI voices are US-English only, no Indian voice is installed -- and falls back
  to the offline SAPI voice (pyttsx3) if that's unreachable (no internet). Transcription never leaves the
  machine; speech synthesis does (text only, to Microsoft, when the Edge voice is used).
- `POST /voice/transcribe` (audio bytes in, text out) and `POST /voice/speak` (text in, WAV out) in
  `api/main.py`, behind the same login as everything else once a password is set (ADR 020).
- Control Centre: a mic button records with the browser's own `MediaRecorder`, posts the clip, and fills the
  message box with the result; a "Read replies aloud" checkbox plays `/voice/speak`'s audio back for ordinary
  chat replies.
- **No voice-print, no enrollment.** Anyone who can log in can use voice, exactly as they can use typing --
  that is the actual access control (ADR 020), not whose voice it is.

## Limits

- Whisper's "base" model trades some accuracy for speed on this laptop's CPU; misheard words happen.
- The Edge voice needs internet; the offline SAPI fallback is functional, not natural-sounding, and US-accented.
- Spoken replies are only wired into plain chat for now, not agent reports or escalated/searched answers.
- The voice is a constant in code (`TTS_VOICE`), not a setting yet; changing it means editing `core/voice.py`.
