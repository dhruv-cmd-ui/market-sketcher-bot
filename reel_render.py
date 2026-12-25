"""Animated 9:16 Reels (with music + SFX), rendered locally with HyperFrames."""
import datetime
import json
import re
import logging
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

from PIL import Image

import config

logger = logging.getLogger(__name__)

HYPERFRAMES = "hyperframes@0.8.164"  # pinned so renders stay identical over time
FII_DII_PROJECT = config.BASE_DIR / "reels" / "fii_dii"
NEWS_PROJECT = config.BASE_DIR / "reels" / "news"
RENDER_TIMEOUT_SECONDS = 600


# News and FII/DII jobs run in separate threads; each render launches several
# Chrome processes, so two at once can exhaust RAM on a small VPS.
_render_lock = threading.Lock()


def _render(project_dir, variables: dict, stem: str, prepare=None) -> str:
    """`prepare(work_dir)` (optional) edits a throwaway copy of the project before rendering,
    so per-day files (music, stock clip, timings) never touch the tracked project."""
    with _render_lock:
        if prepare is None:
            return _render_unlocked(project_dir, variables, stem)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / project_dir.name
            shutil.copytree(project_dir, work, ignore=shutil.ignore_patterns(".hyperframes", "renders"))
            prepare(work)
            return _render_unlocked(work, variables, stem)


def _render_unlocked(project_dir, variables: dict, stem: str) -> str:
    npx = shutil.which("npx")
    if not npx:
        raise RuntimeError("npx not found; install Node.js 22+ to render reels")
    out = config.IMAGES_DIR / f"{stem}_{uuid.uuid4().hex[:6]}.mp4"
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(variables, f)
        vars_path = f.name
    cmd = [npx, "--yes", HYPERFRAMES, "render", str(project_dir), "-o", str(out),
           "--quality", "delivery", "--variables-file", vars_path, "--strict-variables", "--quiet"]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=RENDER_TIMEOUT_SECONDS)
    if result.returncode != 0 or not out.exists():
        raise RuntimeError(f"HyperFrames render failed ({result.returncode}): {result.stderr[-2000:]}")
    return str(out)


_SFX_LEN = {"whoosh": 0.75, "pop": 0.18, "impact": 1.2, "riser": 1.4, "tick": 0.05}


def _sfx_events(plan: dict) -> list[tuple[str, float, float]]:
    """(sound, start, volume) placed on the scene plan's beats (transitions, number lands)."""
    ev = [("impact", 0.0, 0.85)]
    scenes = plan["scenes"]
    for i, sc in enumerate(scenes):
        t = sc["start"]
        if i:
            ev.append(("impact", t, 0.45) if sc.get("transition") == "cut" else ("whoosh", max(0.0, t - 0.05), 0.55))
        if sc["type"] == "hook" and sc.get("style") == "slam":
            ev.append(("impact", t + 0.43, 0.7))
        elif sc["type"] == "side":
            ev += [("tick", t + 0.7, 0.5), ("pop", t + 1.75, 0.8)]
        elif sc["type"] == "faceoff":
            ev.append(("impact", t + 1.3, 0.7))
        elif sc["type"] == "takeaway":
            ev.append(("pop", t + 0.3, 0.7))
        elif sc["type"] == "outro" and t > 1.6:
            ev.append(("riser", t - 1.3, 0.45))
    return ev


def _fii_html(html: str, total: float, plan: dict, video_name: str | None) -> str:
    """Sets the day's length and writes the SFX (+ stock clip) as static clips: HyperFrames
    reads <audio>/<video> timing from attributes, so it can't come from the script."""
    html = re.sub(r'(id="(?:root|scene|music)"[^>]*?data-duration=")[\d.]+"', lambda m: f'{m.group(1)}{total:g}"', html)
    html = re.sub(r'\s*<audio id="sfx-\d+"[^>]*></audio>', "", html)
    sfx = "".join(
        f'\n      <audio id="sfx-{i}" class="clip" src="assets/audio/{name}.wav" data-start="{t:.2f}" '
        f'data-duration="{min(_SFX_LEN[name], total - t):.2f}" data-volume="{vol}"></audio>'
        for i, (name, t, vol) in enumerate(_sfx_events(plan)) if t < total - 0.1)
    for marker in ("<!-- SFX_END -->", "<!-- STOCK_VIDEO -->"):
        if marker not in html:
            raise RuntimeError(f"FII/DII composition is missing the {marker} marker")
    html = html.replace("<!-- SFX_END -->", sfx.strip() + "\n      <!-- SFX_END -->", 1)
    if video_name:
        html = html.replace("<!-- STOCK_VIDEO -->",
                            f'<video id="stock" class="clip" src="assets/{video_name}" muted playsinline '
                            f'data-start="0" data-duration="{total:g}"></video>', 1)
    return html


def hook_stat_line(values: dict) -> tuple[str, str]:
    """Picks whichever of FII/DII moved more and returns (headline text, "pos"/"neg").
    Computed from the real numbers (never from Gemini) so the on-screen figure is exact.
    Shared with tasks/fii_dii_monitor.py so the caption's first line matches the video."""
    fii_net, dii_net = values["fii"]["net"], values["dii"]["net"]
    mover, net = ("FII", fii_net) if abs(fii_net) >= abs(dii_net) else ("DII", dii_net)
    verb = "NET BUY" if net >= 0 else "NET SELL"
    return f"{mover} {verb} ₹{abs(net):,.0f} Cr", ("pos" if net >= 0 else "neg")


def render_fii_dii_reel(report_date: datetime.date, values: dict, hook_question: str,
                        style: dict, stock_video: str | None = None) -> str:
    """`style` comes from tasks/fii_dii_style.daily_style(); `stock_video` is an optional local
    portrait MP4 (stock_media.py) used as the moving background instead of the animated one."""
    fii, dii = values["fii"], values["dii"]
    hook_stat, hook_sentiment = hook_stat_line(values)
    plan = json.loads(json.dumps(style["plan"]))
    total = style["total"]
    video_name = None
    if stock_video:
        video_name = "stock_bg" + Path(stock_video).suffix
        plan["bg"] = {"kind": "video"}

    def prepare(work: Path) -> None:
        audio = work / "assets" / "audio"
        track = audio / style["music_track"]
        music_name = "music" + track.suffix.lower()
        shutil.copyfile(track, audio / music_name)
        if stock_video:
            shutil.copyfile(stock_video, work / "assets" / video_name)
        html = work / "index.html"
        text = _fii_html(html.read_text(encoding="utf-8"), total, plan, video_name)
        html.write_text(text.replace('src="assets/audio/music.wav"', f'src="assets/audio/{music_name}"'), encoding="utf-8")

    return _render(FII_DII_PROJECT, {
        "handle": config.REEL_HANDLE,
        "hook_stat": hook_stat, "hook_sentiment": hook_sentiment, "hook_question": hook_question,
        "date_label": report_date.strftime("%A, %d %b %Y"),
        "fii_buy": fii["buy"], "fii_sell": fii["sell"], "fii_net": fii["net"],
        "dii_buy": dii["buy"], "dii_sell": dii["sell"], "dii_net": dii["net"],
        "plan": json.dumps(plan, ensure_ascii=False),
    }, f"fii_dii_reel_{report_date.isoformat()}", prepare=prepare)


def render_news_reel(header: str, headline: str, source: str, date: datetime.date,
                     background: Image.Image) -> str:
    # The composition can only load files inside its project folder.
    bg_name = f"bg_{uuid.uuid4().hex[:8]}.jpg"
    bg_path = NEWS_PROJECT / "assets" / bg_name
    background.convert("RGB").save(bg_path, quality=90)
    try:
        return _render(NEWS_PROJECT, {
            "handle": config.REEL_HANDLE,
            "header": header,
            "headline": " ".join(headline.split()),
            "source": source,
            "date_label": date.strftime("%d %b %Y"),
            "bg_src": f"assets/{bg_name}",
        }, f"news_reel_{date.isoformat()}")
    finally:
        bg_path.unlink(missing_ok=True)
