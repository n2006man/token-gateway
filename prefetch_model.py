"""
Pre-fetch the LLMLingua-2 XLM-RoBERTa-Large model.

Run this script once before starting the server so that the model
is cached locally and the first API request doesn't block on a download.

Usage:
    python prefetch_model.py
"""

import time
import sys

MODEL_NAME = "microsoft/llmlingua-2-xlm-roberta-large-meetingbank"


def main():
    print("=" * 64)
    print("  LLMLingua-2 Model Pre-Fetch")
    print("=" * 64)
    print()
    print(f"  Model : {MODEL_NAME}")
    print(f"  This will download ~670 MB on the first run.")
    print()
    print("  [1/2] Downloading & loading model weights …")

    start = time.time()

    try:
        from llmlingua import PromptCompressor

        compressor = PromptCompressor(
            model_name=MODEL_NAME,
            use_llmlingua2=True,
            device_map="cpu",
        )
    except TypeError:
        # Fallback for older llmlingua versions that don't accept device_map
        from llmlingua import PromptCompressor

        compressor = PromptCompressor(
            model_name=MODEL_NAME,
            use_llmlingua2=True,
        )

    elapsed = time.time() - start
    print(f"  [OK] Model loaded in {elapsed:.1f}s")
    print()

    # Quick sanity check
    print("  [2/2] Running a quick compression sanity check …")
    result = compressor.compress_prompt(
        "This is a simple test sentence to verify the model works correctly.",
        rate=0.5,
        force_tokens=["\n", ".", "?", "!"],
    )
    print(f"  [OK] Compressed: \"{result['compressed_prompt']}\"")
    print()

    print("=" * 64)
    print("  All done! The model is now cached locally.")
    print("  You can start the server with:")
    print()
    print("    .\\venv\\Scripts\\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000")
    print("=" * 64)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  Aborted by user.")
        sys.exit(1)
    except Exception as exc:
        print(f"\n  [ERROR] Failed: {exc}", file=sys.stderr)
        sys.exit(1)
