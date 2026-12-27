"""Plan panel reads from the figure and caption, independently of source data."""

import json
import re

import numpy as np
from PIL import Image

from .panels import grow_past_frame


def inventory(image_path, caption, model, wanted, cycling_only, ollama_options=None):
    from .vlm_digitizer import call_vlm, encode_image_b64, _parse_vlm_json
    encoded = encode_image_b64(image_path)
    if not encoded:
        return {}
    scope = ("Include panels with a cycle-number x axis and capacity, retention or Coulombic "
             "efficiency on y." if cycling_only else "Include all quantitative panels.")
    prompt = scope + """
Inventory the figure before digitizing. Return only a compact JSON object with a panels array.
Each panel has: panel (lowercase printed letter, or main), bbox (left,top,right,bottom on
a 0 to 1000 scale relative to the ENTIRE image, enclosing both axes, ticks and legend),
series (array of objects with label copied from legend, axis left or right, color as #RRGGBB,
and style marker or line). Include separate entries for distinct samples, curves and axis sides.
Include visible replicate identifiers (such as #1, #2) in labels even when a legend color is shared.
Describe only what is visible. Do not transcribe data points.
Caption: """ + caption
    if wanted:
        prompt += "\nRequested panels: " + ", ".join(wanted)
    raw = call_vlm(model, prompt, encoded[0], mime_type=encoded[1], label=f"{image_path} inventory",
                   ollama_options=ollama_options)
    parsed = _parse_vlm_json(raw) if raw else None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("panels"), list):
        return {}
    with Image.open(image_path) as img:
        w, h = img.size
        gray = np.asarray(img.convert("L"))
    output = {}
    for item in parsed["panels"]:
        if not isinstance(item, dict):
            continue
        key = str(item.get("panel", "")).lower().strip(" ()")
        if not re.fullmatch(r"[a-z]|main", key) or (wanted and key not in wanted):
            continue
        box = item.get("bbox")
        region = None
        if (isinstance(box, list) and len(box) == 4
                and all(isinstance(v, (int, float)) and 0 <= v <= 1000 for v in box)
                and box[2] - box[0] >= 35 and box[3] - box[1] >= 35):
            region = (max(0, int((box[0]-10)*w/1000)), max(0, int((box[1]-10)*h/1000)),
                      min(w, int((box[2]+10)*w/1000)), min(h, int((box[3]+10)*h/1000)))
            region = grow_past_frame(gray, region)
        entries = item.get("series")
        output[key] = {"region": region, "series": [s for s in entries if isinstance(s, dict)
                       and isinstance(s.get("label"), str)] if isinstance(entries, list) else []}
    return output


def series_key(item):
    label = re.sub(r"[^\w]+", "", str(item.get("label") or "").casefold())
    return label, str(item.get("axis") or item.get("y_axis") or "left").lower()


def inventory_prompt(entries):
    if not entries:
        return ""
    return ("\nRead these visible legend entries, copying their label exactly and using "
            "the indicated y axis. " + json.dumps(entries, ensure_ascii=False))
