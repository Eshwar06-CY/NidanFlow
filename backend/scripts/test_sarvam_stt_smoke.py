"""Minimal smoke test for Sarvam Saaras v4 Speech-to-Text using the official sarvamai SDK."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError


def main() -> int:
    # Load root .env if present without overwriting existing environment variables
    root_env = Path(__file__).resolve().parents[2] / ".env"
    if root_env.exists():
        load_dotenv(root_env, override=False)

    api_key = os.getenv("SARVAM_API_KEY", "").strip()
    if not api_key:
        print("ERROR: SARVAM_API_KEY is not set in environment or .env.", file=sys.stderr)
        return 1

    if len(sys.argv) < 2:
        print("Usage: python scripts/test_sarvam_stt_smoke.py <path_to_wav_file>", file=sys.stderr)
        return 1

    audio_path = Path(sys.argv[1])
    if not audio_path.exists():
        print(f"ERROR: Audio file not found: {audio_path}", file=sys.stderr)
        return 1

    client = SarvamAI(api_subscription_key=api_key)

    try:
        with open(audio_path, "rb") as audio_file:
            response = client.speech_to_text.transcribe(
                file=(audio_path.name, audio_file, "audio/wav"),
                model="saaras:v4",
                mode="codemix",
                language_code="en-IN",
            )
        print("Sarvam STT Response:")
        print(f"  request_id: {getattr(response, 'request_id', None)}")
        print(f"  language_code: {getattr(response, 'language_code', None)}")
        print(f"  transcript: {getattr(response, 'transcript', None)}")
        return 0
    except ApiError as exc:
        status = getattr(exc, "status_code", None)
        if status in (401, 403):
            print(f"AUTH ERROR (HTTP {status}): Invalid or unauthorized SARVAM_API_KEY.", file=sys.stderr)
        elif status == 429:
            print("QUOTA / RATE LIMIT ERROR (HTTP 429): Sarvam API rate limit exceeded.", file=sys.stderr)
        elif status == 400:
            print(f"INVALID AUDIO / REQUEST (HTTP 400): {getattr(exc, 'body', exc)}", file=sys.stderr)
        else:
            print(f"SARVAM API ERROR (HTTP {status}): {getattr(exc, 'body', exc)}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"NETWORK / CLIENT ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
