"""Isolated text-only PDF reader. Input is a capped byte stream, never a URL."""
import json
import os
import sys
from io import BytesIO


def main():
    if os.name == "posix":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2, 384 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (3, 3))

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(sys.stdin.buffer.read(6 * 1024**2 + 1)), strict=True)
    if reader.is_encrypted or len(reader.pages) > 300:
        return
    pages = [reader.pages[i].extract_text()[:15000] for i in range(min(10, len(reader.pages)))]
    sys.stdout.buffer.write(json.dumps(pages, ensure_ascii=False).encode())


if __name__ == "__main__":
    main()
