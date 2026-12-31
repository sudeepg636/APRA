"""APRA entry point.

    python main.py rag      PDF research menu (ingest / search / summarize / compare)
    python main.py chat     chat assistant with tools and memory
    python main.py ui       the same assistant in the browser (http://127.0.0.1:8765)
    python main.py smoke    end-to-end check of the main features (--full adds a document)
    python main.py backup   zip your data, library, outputs and profile (restore <zip> puts one back)
    python main.py doctor   what APRA needs (Ollama, models, index, OCR, LibreOffice, diagram tools, internet) and how to fix it
"""
from __future__ import annotations

import sys

COMMANDS = {
    "rag": "apra.cli.rag",
    "chat": "apra.cli.chat",
    "ui": "apra.web.server",
    "smoke": "apra.cli.smoke",
    "doctor": "apra.cli.doctor",
    "backup": "apra.cli.backup",
    "restore": "apra.cli.backup",
}


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in COMMANDS:
        print(__doc__)
        return 1
    import importlib
    importlib.import_module(COMMANDS[argv[1]]).main()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
