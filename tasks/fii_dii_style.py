"""Daily variation for the FII/DII Reel / YouTube Short.

YouTube treats near-identical, template-only uploads as "reused / repetitious content",
which blocks monetisation. So every day's Short is a different multi-scene video:
  * look  -- colour theme (8, incl. a light one), font pairing (7), heading text style,
             number style, background (stock footage from Pexels when PEXELS_API_KEY is set,
             else one of 7 animated backgrounds), lighting (sweep / light leaks / lens flare /
             moving spotlight), per-scene camera move (push-in, pull-out, pans, 3D tilt,
             orbit, dutch angle, crane) and transition (whip pan, zoom, slide, 3D flip,
             iris, flash cut), hook animation, chart type per side (bars / donut / gauge /
             waffle), face-off chart, scene order, music track, and total length (~13-23s).
             Every dimension avoids yesterday's pick.
  * substance -- 1-3 data takeaways computed from the real NSE numbers and the bot's own
             FII/DII log (streaks, trend vs last session, 5-session totals, DII absorption ...)
  * metadata -- the YouTube title template and description takeaways rotate too.

Everything shown is computed from real figures: no Gemini, no invented numbers.
"""
import datetime
import random
from pathlib import Path

import history_store
import market_calendar

_LOG_KEY = "fii_dii_log"         # [{"date", "fii_net", "dii_net"}], oldest first, last 40 days
_INDEX_KEY = "fii_variant_index"  # bumps once per posted reel
_LAST_KEY = "fii_last_style"      # yesterday's picks, so no dimension repeats two days running

THEMES = {
    "navy":     {"mode": "dark", "bg": "#0a1530", "bg2": "#13306b", "accent": "#4f8bff", "accent2": "#7dd3fc", "ink": "#f5f7fa", "muted": "#93a4c3"},
    "neon":     {"mode": "dark", "bg": "#07090a", "bg2": "#1b2b10", "accent": "#c6ff3d", "accent2": "#39ffb0", "ink": "#f4f7ee", "muted": "#9aa58f"},
    "crimson":  {"mode": "dark", "bg": "#1a0609", "bg2": "#4a0f1b", "accent": "#ffb84d", "accent2": "#ff7a7a", "ink": "#fff4ec", "muted": "#c9a2a2"},
    "paper":    {"mode": "light", "bg": "#f3eee4", "bg2": "#e0d2b8", "accent": "#1f3a93", "accent2": "#c2410c", "ink": "#14161c", "muted": "#5f5a52"},
    "violet":   {"mode": "dark", "bg": "#12072a", "bg2": "#3b0d6b", "accent": "#e879f9", "accent2": "#818cf8", "ink": "#faf5ff", "muted": "#b3a3cc"},
    "ocean":    {"mode": "dark", "bg": "#03181f", "bg2": "#064e5e", "accent": "#22d3ee", "accent2": "#a7f3d0", "ink": "#effcff", "muted": "#8fb3ba"},
    "sunset":   {"mode": "dark", "bg": "#1c0d05", "bg2": "#5a2408", "accent": "#fb923c", "accent2": "#fde047", "ink": "#fff7ed", "muted": "#c7a58c"},
    "graphite": {"mode": "dark", "bg": "#111214", "bg2": "#2a2d33", "accent": "#3b82f6", "accent2": "#e5e7eb", "ink": "#f9fafb", "muted": "#9ca3af"},
}
# (display font, body font, uppercase headings, size scale) -- files live in reels/fii_dii/assets/fonts
FONTS = [
    ("Bebas", "InterLocal", True, 1.0), ("Anton", "InterLocal", True, 0.95), ("Oswald", "SpaceG", True, 0.95),
    ("Archivo", "InterLocal", False, 0.8), ("PoppinsL", "PoppinsL", False, 0.82), ("Playfair", "InterLocal", False, 0.9),
    ("Montserrat", "InterLocal", True, 0.8),
]
TEXT_STYLES = ["solid", "gradient", "outline", "neon", "marker"]
NUM_STYLES = ["plain", "glow", "boxed"]
BACKGROUNDS = ["candles", "particles", "waves", "grid3d", "bokeh", "rays", "glow"]
LIGHTING = ["sweep", "leaks", "flare", "spot"]
CAMERAS = ["pushin", "pullout", "panL", "panR", "tilt", "orbit", "dutch", "crane"]
TRANSITIONS = ["whip", "zoom", "slide", "flip", "iris", "cut"]
HOOKS = ["slam", "type", "split", "glitch"]
SIDE_VIZ = ["bars", "donut", "meter", "waffle"]
FACEOFF_VIZ = ["diverge", "bubbles"]
ICONS = ["bulb", "chart", "flag", "clock"]
TAKEAWAY_LABELS = ["KEY TAKEAWAY", "DATA POINT", "WHAT IT SHOWS", "NOTE THIS"]
# Pexels search terms for the stock background (portrait clips, rotated daily).
STOCK_QUERIES = ["stock market trading screen", "stock chart monitor", "mumbai skyline night", "city night timelapse",
                 "financial district", "trader computer screens", "money counting", "business city aerial",
                 "data numbers screen", "office building glass"]
MAX_SECONDS = 22.0
# Generated tracks (scripts/make_music.py): assets/audio/music_<i>.wav, one genre each.
# 0 corporate, 1 edm, 2 synthwave, 3 indian fusion | 4 cinematic, 5 trap, 6 lofi, 7 piano
MUSIC_UP, MUSIC_DOWN = [0, 1, 2, 3], [4, 5, 6, 7]
# Your own tracks (e.g. from YouTube Studio's Audio Library) dropped in here join the rotation.
MUSIC_LIBRARY = Path(__file__).resolve().parent.parent / "reels" / "fii_dii" / "assets" / "audio" / "library"


def _library_tracks() -> list[str]:
    if not MUSIC_LIBRARY.is_dir():
        return []
    return sorted(f"library/{p.name}" for p in MUSIC_LIBRARY.iterdir() if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg"))


def _side(net: float) -> str:
    return "buyers" if net >= 0 else "sellers"


def _cr(x: float) -> str:
    return f"₹{abs(x):,.0f} Cr"


def _signed_cr(x: float) -> str:
    return ("+" if x >= 0 else "−") + _cr(x)


def _prev_trading_day(day: datetime.date) -> datetime.date:
    day -= datetime.timedelta(days=1)
    while day.weekday() > 4 or not market_calendar.is_trading_day(day):
        day -= datetime.timedelta(days=1)
    return day


def _consecutive_history(report_date: datetime.date) -> list[dict]:
    """Logged sessions immediately before report_date with no trading day missing in between,
    newest first. Streak/trend takeaways only use this, so a day the bot missed can't make
    them wrong -- the chain simply stops there."""
    by_date = {e["date"]: e for e in (history_store.get_value(_LOG_KEY) or [])}
    chain, day = [], report_date
    for _ in range(30):
        day = _prev_trading_day(day)
        entry = by_date.get(day.isoformat())
        if entry is None:
            break
        chain.append(entry)
    return chain


def record_day(report_date: datetime.date, values: dict) -> None:
    log = [e for e in (history_store.get_value(_LOG_KEY) or []) if e["date"] != report_date.isoformat()]
    log.append({"date": report_date.isoformat(),
                "fii_net": round(values["fii"]["net"], 2), "dii_net": round(values["dii"]["net"], 2)})
    history_store.set_value(_LOG_KEY, sorted(log, key=lambda e: e["date"])[-40:])


def _streak(today_net: float, chain: list[dict], key: str) -> int:
    n = 1
    for e in chain:
        if (e[key] >= 0) != (today_net >= 0):
            break
        n += 1
    return n


def insights(report_date: datetime.date, values: dict) -> list[str]:
    """All true takeaways for today, most interesting first (each <= ~45 chars)."""
    fii, dii = values["fii"], values["dii"]
    f, d = fii["net"], dii["net"]
    chain = _consecutive_history(report_date)
    lead, extra = [], []

    for name, net, key in (("FII", f, "fii_net"), ("DII", d, "dii_net")):
        s = _streak(net, chain, key)
        if s >= 3:
            lead.append(f"{name} net {_side(net)} for {s} sessions in a row")

    if chain:
        prev = chain[0]
        pf = prev["fii_net"]
        if (pf >= 0) != (f >= 0):
            lead.append(f"FII flipped to net {'buying' if f >= 0 else 'selling'} vs last session")
        elif abs(pf) > 1 and abs(f) / abs(pf) >= 1.5:
            extra.append(f"FII {'buying' if f >= 0 else 'selling'} {abs(f) / abs(pf):.1f}x last session's")
        elif abs(pf) > 1 and abs(f) / abs(pf) <= 0.67:
            extra.append(f"FII {'buying' if f >= 0 else 'selling'} cooled vs last session")
    if len(chain) >= 4:
        week = f + sum(e["fii_net"] for e in chain[:4])
        extra.append(f"FII 5-session net: {_signed_cr(week)}")
        dweek = d + sum(e["dii_net"] for e in chain[:4])
        extra.append(f"DII 5-session net: {_signed_cr(dweek)}")

    if f < 0 < d:
        pct = d / abs(f) * 100
        lead.append(f"DII bought back {pct:.0f}% of FII selling" if pct < 100
                    else f"DII buying beat FII selling by {_cr(d + f)}")
    elif d < 0 < f:
        pct = f / abs(d) * 100
        lead.append(f"FII bought {pct:.0f}% of what DII sold" if pct < 100
                    else f"FII buying beat DII selling by {_cr(f + d)}")
    elif f != 0 and d != 0:
        lead.append(f"Both FII & DII were net {_side(f)} today")

    if min(abs(f), abs(d)) > 1:
        big, small = (("FII", f), ("DII", d)) if abs(f) >= abs(d) else (("DII", d), ("FII", f))
        ratio = abs(big[1]) / abs(small[1])
        if ratio >= 1.5:
            extra.append(f"{big[0]} flow was {ratio:.1f}x {small[0]}'s")
    if fii["sell"] > 0:
        extra.append(f"FII bought ₹{fii['buy'] / fii['sell']:.2f} per ₹1 sold")
    gross = fii["buy"] + fii["sell"] + dii["buy"] + dii["sell"]
    extra.append(f"Total institutional turnover {_cr(gross)}")
    return lead + extra


def daily_style(report_date: datetime.date, values: dict) -> dict:
    """Today's scene plan for reels/fii_dii/index.html plus render settings.

    Returns {"plan": dict (passed to the composition as JSON), "music_track": str,
    "total": float, "insights": [str], "stock_query": str, "choices": dict}."""
    n = history_store.get_value(_INDEX_KEY) or 0
    last = history_store.get_value(_LAST_KEY) or {}
    rng = random.Random(f"{report_date.isoformat()}#{n}")
    choices = {}

    # Big, very visible dimensions avoid the last 3 days; the rest just avoid yesterday.
    memory = {"theme": 3, "font": 3, "bg": 3, "lighting": 2, "text_style": 2, "music": 2}

    def pick(key, options):
        recent = last.get(key)
        recent = recent if isinstance(recent, list) else [recent]
        fresh = [o for o in options if o not in recent] or list(options)
        val = rng.choice(fresh)
        choices[key] = ([val] + recent)[:memory.get(key, 1)]
        return val

    theme_name = pick("theme", list(THEMES))
    display, body, upper, scale = FONTS[pick("font", list(range(len(FONTS))))]
    found = insights(report_date, values)
    n_tk = min(pick("n_takeaways", [1, 2, 3]), len(found))
    k = n % max(1, len(found) - 1)
    rest = found[1:][k:] + found[1:][:k]
    chosen = (found[:1] + rest)[:n_tk]

    order = pick("order", ["fii", "dii"])
    sides = [order, "dii" if order == "fii" else "fii"]
    viz = rng.sample([v for v in SIDE_VIZ if v not in (last.get("viz_a") or [])] or SIDE_VIZ, 2)
    choices["viz_a"] = [viz[0]]
    faceoff_pos = pick("faceoff_pos", ["after_sides", "before_outro", "skip"] if n_tk >= 2 else ["after_sides", "before_outro"])

    def r(a, b):
        return round(rng.uniform(a, b), 1)

    scenes = [{"type": "hook", "dur": r(2.4, 3.0), "style": pick("hook", HOOKS)}]
    for who, vz in zip(sides, viz):
        scenes.append({"type": "side", "who": who, "viz": vz, "dur": r(3.1, 3.8)})
    faceoff = {"type": "faceoff", "viz": pick("faceoff_viz", FACEOFF_VIZ), "dur": r(2.8, 3.4)}
    if faceoff_pos == "after_sides":
        scenes.append(faceoff)
    icons = rng.sample(ICONS, len(ICONS))
    for i, text in enumerate(chosen):
        scenes.append({"type": "takeaway", "idx": i + 1, "of": len(chosen), "text": text, "icon": icons[i],
                       "dur": round(r(2.2, 2.6) + 0.02 * len(text), 1)})
    if faceoff_pos == "before_outro":
        scenes.append(faceoff)
    scenes.append({"type": "outro", "dur": r(1.8, 2.3)})
    if sum(sc["dur"] for sc in scenes) > MAX_SECONDS and faceoff in scenes:
        scenes.remove(faceoff)  # keep Shorts tight (and inside the 24s music tracks)

    t, prev_cam, prev_tr = 0.0, (last.get("camera0") or [None])[0], None
    for i, sc in enumerate(scenes):
        sc["start"] = round(t, 2)
        cams = [c for c in CAMERAS if c != prev_cam]
        sc["camera"] = prev_cam = rng.choice(cams)
        if i:
            trs = [x for x in TRANSITIONS if x != prev_tr]
            sc["transition"] = prev_tr = rng.choice(trs)
        t += sc["dur"]
    choices["camera0"] = [scenes[0]["camera"]]
    total = round(t, 2)

    combined = values["fii"]["net"] + values["dii"]["net"]
    # Mood follows the day (uplifting on net-buy days, tenser on net-sell days); your library
    # tracks can play any day. The last 2 days' tracks are skipped.
    mood = [f"music_{i}.wav" for i in (MUSIC_UP if combined >= 0 else MUSIC_DOWN)]
    music = pick("music", mood + _library_tracks())
    plan = {
        "theme": {"name": theme_name, **THEMES[theme_name]},
        "fonts": {"display": display, "body": body, "upper": upper, "scale": scale},
        "text_style": pick("text_style", TEXT_STYLES),
        "num_style": pick("num_style", NUM_STYLES),
        "bg": {"kind": pick("bg", BACKGROUNDS)},
        "lighting": pick("lighting", LIGHTING),
        "takeaway_label": pick("takeaway_label", TAKEAWAY_LABELS),
        "scenes": scenes,
        "total": total,
    }
    return {"plan": plan, "music_track": music, "total": total, "insights": chosen,
            "stock_query": pick("stock_query", STOCK_QUERIES), "choices": choices}


def advance(style: dict) -> None:
    history_store.set_value(_INDEX_KEY, (history_store.get_value(_INDEX_KEY) or 0) + 1)
    history_store.set_value(_LAST_KEY, style["choices"])


def youtube_title(report_date: datetime.date, values: dict, style: dict) -> str:
    """Keyword-first, real figures, rotates daily; always <= 100 chars (YouTube's limit)."""
    date_str = report_date.strftime("%d %b %Y")
    fii, dii = values["fii"]["net"], values["dii"]["net"]
    fl = f"FII Net {'Buy' if fii >= 0 else 'Sell'} {_cr(fii)}"
    dl = f"DII Net {'Buy' if dii >= 0 else 'Sell'} {_cr(dii)}"
    n = history_store.get_value(_INDEX_KEY) or 0
    options = [
        f"FII DII Data Today: {fl}, {dl} | {date_str}",
        f"FII DII Data Today {date_str} | {style['insights'][0]}",
        f"FII DII Activity Today | {fl} | {dl} | {date_str}",
        f"FII DII Data Analysis {date_str}: {fl}, {dl}",
    ]
    title = options[n % len(options)]
    return title if len(title) <= 100 else options[0]
