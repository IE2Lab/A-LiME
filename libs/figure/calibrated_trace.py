"""Digitize visible marks on linear cycling axes using panel and legend evidence."""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from matgd.graph.axis_split import split_axes
from matgd.ocr.axis_ocr import calibrate_axes_with_ocr, calibrate_y_ticks
from .panel_inventory import series_key


def _usable(cal, span):
    if cal is None or np.ptp(cal.tick_pixels) < .25 * span or not np.ptp(cal.tick_values):
        return False
    residual = np.abs(np.array(cal.tick_values) - cal.value_at(np.array(cal.tick_pixels)))
    return max(residual) <= .025 * np.ptp(cal.tick_values)


def _swatch(entry):
    try:
        return ImageColor.getrgb(str(entry.get("color", "")))[:3]
    except ValueError:
        return None


def _pixels(plot, rgb, style, guide=None):
    """Retain separable marker centroids or the center of one colored stroke per x."""
    hsv = cv2.cvtColor(plot, cv2.COLOR_RGB2HSV).astype(int)
    hue, sat, value = cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2HSV)[0, 0].tolist()
    if sat < 40:
        mask = (hsv[:, :, 1] < 45) & (np.abs(hsv[:, :, 2] - value) < 55)
    else:
        distance = np.abs(hsv[:, :, 0] - hue)
        mask = (np.minimum(distance, 180 - distance) <= 9) & (hsv[:, :, 1] > 45)
    binary = mask.astype(np.uint8)
    count, labels, stats, centers = cv2.connectedComponentsWithStats(binary)
    h, w = binary.shape
    dots = []
    strokes = np.zeros_like(binary)
    for i in range(1, count):
        x, y, width, height, area = stats[i]
        if area < 3:
            continue
        if .4 <= width / height <= 2.5 and max(width, height) <= max(12, min(w, h) * .055):
            dots.append(tuple(centers[i]))
        elif width >= max(10, .06 * w):
            roi = np.s_[y:y+height, x:x+width]
            strokes[roi] |= labels[roi] == i
    if guide is not None:
        dots = [(x, y) for x, y in dots if abs(y - guide[int(round(x))]) <= .16 * h]
    if len(dots) >= 3 and (style == "marker" or not strokes.any()):
        return sorted(dots), "marker_center"
    trace = []
    for x in np.flatnonzero(strokes.any(axis=0)):
        ys = np.flatnonzero(strokes[:, x])
        runs = np.split(ys, np.flatnonzero(np.diff(ys) > 2) + 1)
        centers = [float(np.median(run)) for run in runs if np.ptp(run) <= max(8, h * .06)]
        if len(centers) == 1:
            trace.append((float(x), centers[0]))
        elif centers and guide is not None:
            ranked = sorted(centers, key=lambda y: abs(y-guide[x]))
            if abs(ranked[0]-guide[x]) + max(3, h*.02) < abs(ranked[1]-guide[x]):
                trace.append((float(x), ranked[0]))
    return trace, "line_pixel"


def _aligns(points, anchors, x_span, y_span):
    # Check both axes against independent VLM readings before assigning a trace.
    seeds = [(p["x"], p["y"]) for p in anchors if isinstance(p, dict)
             and all(isinstance(p.get(k), (float, int)) and np.isfinite(p[k]) for k in ("x", "y"))]
    if len(points) < 3 or len(seeds) < 2:
        return False
    x, y = np.asarray(points).T
    sx, sy = np.array(sorted(seeds)).T
    end_tolerance = max(.035*x_span, .12*np.ptp(sx))
    if abs(x.min()-sx[0]) > end_tolerance or abs(x.max()-sx[-1]) > end_tolerance:
        return False
    distances = [np.min(np.hypot((x-a)/x_span, (y-b)/y_span)) for a,b in seeds]
    inside = (x >= sx[0]) & (x <= sx[-1])
    if not inside.any():
        return False
    offsets = np.abs(y[inside] - np.interp(x[inside], sx, sy)) / y_span
    return np.median(distances) <= .08 and np.quantile(distances, .8) <= .16 and np.quantile(offsets, .85) <= .16


def trace_figure(image_path, panel_result, output_dir):
    """Return a hybrid extraction and a full-resolution pixel overlay. Failures keep their VLM source."""
    result = deepcopy(panel_result)
    with Image.open(image_path) as image:
        image = image.convert("RGB")
    overlay = image.copy()
    draw = ImageDraw.Draw(overlay)
    legend = []
    inks = ("#ac0089", "#00745a", "#d25400", "#462bb0", "#004b91", "#853500")
    plan = result.get("panel_inventory", {})
    regions = result.get("panel_regions", {})
    result["calibration"] = {}
    for panel, info in result.get("panels", {}).items():
        key = panel.lower().removeprefix("panel ").strip(" ()")
        curves = [s for s in result["series"] if str(s.get("panel") or "main").lower().removeprefix("panel ").strip(" ()") == key
                  and s.get("x_quantity") == "cycle_number"]
        if not curves:
            continue
        for s in curves:
            s["coordinate_source"] = "vlm"
        region = regions.get(key)
        if not region and key == "main" and len(result["panels"]) == 1:
            region = (0, 0, image.width, image.height)
        if not region:
            result["warnings"].append(f"Panel {key}: no isolated crop for calibration")
            continue
        box = plan.get(key, {}).get("region")
        if box and (region[2]-region[0])*(region[3]-region[1]) > 2*(box[2]-box[0])*(box[3]-box[1]):
            region = box
        # Recover tick text clipped by either region locator, using the original pixels.
        pad_x, pad_y = int(.045*image.width), int(.008*image.height)
        region = (max(0, region[0]-pad_x), max(0, region[1]-pad_y),
                  min(image.width, region[2]+pad_x), min(image.height, region[3]+pad_y))
        crop = np.asarray(image.crop(region))
        split = split_axes(crop)
        l, t, r, b = split.data_bbox
        try:
            xc, left, _ = calibrate_axes_with_ocr(crop, split.data_bbox)
            left = calibrate_y_ticks(crop, split.data_bbox, "left") or left
            right = calibrate_y_ticks(crop, split.data_bbox, "right") if any(s.get("y_axis") == "right" for s in curves) else None
        except (OSError, RuntimeError, ValueError, cv2.error) as exc:
            result["warnings"].append(f"Panel {key}: tick OCR failed ({type(exc).__name__})")
            continue
        fits = {"x": xc, "left": left, "right": right}
        result["calibration"][key] = {"crop": list(region), "plot_pixels": list(split.data_bbox),
                                     "axes": {k: asdict(v) for k, v in fits.items() if v}}
        if not _usable(xc, r-l) or "log" in str(info.get("x_label")).lower():
            result["warnings"].append(f"Panel {key}: unverified linear cycle axis")
            continue
        entries = plan.get(key, {}).get("series", [])
        by_key = {series_key(e): e for e in entries}
        colors = Counter(_swatch(e) for e in entries)
        border = 2
        plot = crop[t+border:b-border, l+border:r-border]
        if not plot.size:
            continue
        for s in curves:
            side = s.get("y_axis") or "left"
            yc = fits.get(side)
            spec = by_key.get(series_key(s), {})
            color = _swatch(spec)
            ylabel = info.get("y2_label" if side == "right" else "y_label")
            if not color or colors[color] != 1 or not _usable(yc, b-t) or "log" in str(ylabel).lower():
                continue
            seeds = sorted((p["x"], p["y"]) for p in s["data_points"] if isinstance(p, dict)
                           and all(isinstance(p.get(k), (float, int)) and np.isfinite(p[k]) for k in ("x","y")))
            if len(seeds) < 2:
                continue
            sx, sy = np.array(seeds).T
            columns = xc.value_at(np.arange(plot.shape[1]) + l + border)
            guide = (np.interp(columns, sx, sy) - yc.intercept) / yc.slope - t - border
            pixels, source = _pixels(plot, color, spec.get("style"), guide)
            px = [(x+l+border, y+t+border) for x, y in pixels]
            coords = [(xc.value_at(x), yc.value_at(y)) for x, y in px]
            if not _aligns(coords, s["data_points"], abs(xc.slope)*(r-l), abs(yc.slope)*(b-t)):
                continue
            s["coordinate_source"] = source
            s["data_points"] = []
            ink = inks[len(legend) % len(inks)]
            legend.append((ink, f"{key}   {s.get('label') or '(unlabelled)'}   ({side})"))
            for (x,y), (u,v) in zip(coords, px):
                u, v = float(u + region[0]), float(v + region[1])
                s["data_points"].append({"x": float(x), "y": float(y), "source": source, "pixel": [u,v]})
                draw.ellipse((u-2,v-2,u+2,v+2), outline=ink)
    result["method"] = "calibrated"
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    name = f"{Path(image_path).stem}_trace.png"
    if legend:
        font = ImageFont.load_default(size=max(12, min(24, image.width // 80)))
        line_height = (font.getbbox("Ag")[3] + 9)
        width = max(image.width, max(int(font.getlength(label)) + 48 for _, label in legend))
        canvas = Image.new("RGB", (width, image.height + len(legend)*line_height + 12), "white")
        canvas.paste(overlay)
        key_draw = ImageDraw.Draw(canvas)
        for i, (ink, label) in enumerate(legend):
            y = image.height + 6 + i*line_height
            key_draw.rectangle((8,y+2,24,y+12), fill=ink)
            key_draw.text((32,y), label, font=font, fill="black")
        overlay = canvas
    overlay.save(output_dir / name)
    result["overlay"] = name
    return result
