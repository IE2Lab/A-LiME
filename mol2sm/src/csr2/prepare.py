"""Create an offline, browser-based rectangle editor for molecular regions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .imaging import load_image


def prepare(source, output, *, page=1, dpi=300):
    source, output = Path(source), Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("output directory must be new or empty")
    image = load_image(source, page=page, dpi=dpi)
    output.mkdir(parents=True, exist_ok=True)
    image.save(output / "source.png")
    template = Path(__file__).with_name("cropper.html").read_text()
    config = json.dumps({"page": page, "width": image.width, "height": image.height})
    (output / "cropper.html").write_text(template.replace("/* CONFIG */", config))
    return output / "cropper.html"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args(argv)
    try:
        path = prepare(args.source, args.output, page=args.page, dpi=args.dpi)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"csr2-prepare: {exc}\n")
    print(f"Open in a browser: {path.resolve()}")
    return 0
