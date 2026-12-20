"""Download optional Cyrillic-capable OCR models for RapidOCR into data/models/ocr.

RapidOCR's default models misread Cyrillic as Latin look-alikes. This fetches the PP-OCRv5
Eastern Slavic (Russian, Ukrainian, Belarusian) recognition model, its character dictionary and
the PP-OCRv5 text detector from a public ONNX mirror. Check the model licence on the source page.

    python scripts/fetch_ocr_models.py            # download what is missing
    python scripts/fetch_ocr_models.py --force    # download again

Files land in data/models/ocr (git-ignored) and are picked up automatically by the extractor.
Override the folder with AKB_OCR_MODELS_DIR.
"""
import argparse
import os
import sys
import urllib.request
from pathlib import Path

SOURCE = "https://huggingface.co/monkt/paddleocr-onnx/resolve/main/"
FILES = {
    "rec.onnx": "languages/eslav/rec.onnx",
    "dict.txt": "languages/eslav/dict.txt",
    "det.onnx": "detection/v5/det.onnx",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="download even if the file exists")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    folder = Path(os.getenv("AKB_OCR_MODELS_DIR") or root / "data" / "models" / "ocr")
    folder.mkdir(parents=True, exist_ok=True)
    for name, remote in FILES.items():
        target = folder / name
        if target.exists() and target.stat().st_size > 0 and not args.force:
            print(f"have     {target}")
            continue
        url = SOURCE + remote
        print(f"download {url}")
        tmp = target.with_suffix(target.suffix + ".part")
        with urllib.request.urlopen(url, timeout=600) as response, open(tmp, "wb") as handle:
            while True:
                block = response.read(1 << 20)
                if not block:
                    break
                handle.write(block)
        tmp.replace(target)
        print(f"saved    {target} ({target.stat().st_size // 1024} KiB)")
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
