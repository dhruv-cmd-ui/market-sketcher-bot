"""Task 2: Smart FII/DII Data Monitor.

Polls NSE's own provisional FII/DII cash-market JSON endpoint every 15
minutes between 17:00-21:00 IST on weekdays. The first time the report's own
date matches today it posts a still card to Telegram and an animated Reel to
Instagram + Facebook.

NOTE: `https://www.nseindia.com/api/fiidiiTradeReact` is an unofficial-but-
widely-used internal NSE endpoint (the same one the open-source `nsepython`
library relies on) and its shape could change without notice. NSE's bot
protection also requires loading the homepage first to pick up session
cookies -- a cold request straight to the API endpoint will hang or be
blocked. If NSE changes the response shape, parsing below raises and this
module logs + skips until it's fixed.
"""
import datetime
import logging

import requests

import config
import gemini_client
import history_store
import image_render
import reel_render
import stock_media
from tasks import fii_dii_style
from multi_publish import post_card_to_telegram, post_reel_to_meta, post_video_to_youtube

logger = logging.getLogger(__name__)

_DATE_FORMATS = ["%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y"]

# Rotates on every Instagram/Facebook/YouTube post so the same CTA doesn't repeat every day.
_CTAS = ["Comment your view \U0001F447", "Save this for later \U0001F4CC", "Follow for daily updates \U0001F514"]


def _next_cta() -> str:
    idx = (history_store.get_value("fii_cta_index") or 0) % len(_CTAS)
    history_store.set_value("fii_cta_index", (idx + 1) % len(_CTAS))
    return _CTAS[idx]


# Ordered by search value (vidIQ keyword research, Oct 2026: fii dii data analysis, nifty 50 and
# live nifty are growing; "stock market news today" is large). Prediction/"tomorrow" tags are
# deliberately left out -- the reel only shows buy/sell/net figures, and tags for content the
# video doesn't contain breach YouTube's metadata policy. The channel tag is added in
# publishers/youtube.py for every Short.
_YT_TAGS = [
    "FII DII data today", "FII DII data analysis", "FII DII", "FII DII activity",
    "FII buying selling today", "DII buying today", "FII DII kya hai", "Nifty 50", "Nifty 50 live",
    "live Nifty", "Nifty today", "Sensex today", "stock market news today",
    "Indian stock market news today", "stock market India", "Indian stock market",
    "share market news", "stock market news today in india hindi", "NSE India",
    "institutional investors",
]
_YT_TOPICS = [
    "FII DII data today", "FII DII data analysis", "FII DII activity", "FII buying selling today",
    "DII buying today", "FII DII kya hai", "Nifty 50", "live Nifty", "Nifty today", "Sensex today",
    "stock market news today", "Indian stock market news today", "stock market India",
    "share market news", "NSE India", "institutional investors",
]
_YT_HASHTAGS = "#Shorts #FIIDII #Nifty #StockMarket #Sensex"


def _flow(net: float) -> str:
    return "Net Buy" if net >= 0 else "Net Sell"


def _youtube_metadata(content: dict, values: dict, report_date: datetime.date, hook_stat: str,
                      hook_question: str, cta: str, style: dict) -> tuple[str, str, list[str]]:
    """Search-optimised YouTube title/description/tags built from the real NSE figures.
    Deterministic on purpose so title, description Topics line and tags always match each
    other; Gemini's youtube_tags are only appended as extras if there is room."""
    date_str = report_date.strftime("%d %b %Y")
    fii, dii = values["fii"], values["dii"]

    # Title template and takeaway lines rotate daily (see tasks/fii_dii_style.py) so uploads
    # aren't flagged as repetitious; every variant is keyword-first with the real figures.
    title = fii_dii_style.youtube_title(report_date, values, style)
    takeaways = style["insights"]

    def _line(name: str, v: dict) -> str:
        return (f"{name} {_flow(v['net'])} ₹{abs(v['net']):,.0f} Cr "
                f"(Buy ₹{v['buy']:,.0f} Cr, Sell ₹{v['sell']:,.0f} Cr)")

    description = (
        f"FII DII data today ({date_str}): {_line('FII', fii)}; {_line('DII', dii)} "
        f"(provisional NSE data). Dekhiye FII DII data analysis aur Nifty 50 par iska asar.\n\n"
        f"{hook_question}\n\n"
        "Aaj ke key takeaways:\n" + "".join(f"• {t}\n" for t in takeaways) + "\n"
        "FII DII kya hai? FII yaani foreign institutional investors aur DII yaani domestic "
        "institutional investors. Inki buying selling se Indian stock market ka trend samajhne "
        "mein madad milti hai.\n\n"
        f"{cta}\n"
        "Roz ka FII DII data aur stock market news today ke liye channel ko Follow/Subscribe karein 🔔\n\n"
        f"Topics: {', '.join(_YT_TOPICS)}\n\n"
        "Disclaimer: Ye video sirf educational purpose ke liye hai. Ye investment advice nahi hai. "
        "Invest karne se pehle apne financial advisor se salah lein.\n\n"
        f"{_YT_HASHTAGS}"
    )

    tags = list(dict.fromkeys([*_YT_TAGS, *(content.get("youtube_tags") or [])]))
    return title, description, tags


def _in_scrape_window(now_ist: datetime.datetime) -> bool:
    if now_ist.weekday() > 4:  # Mon=0 ... Sun=6
        return False
    start = now_ist.replace(hour=config.FII_WINDOW_START_HOUR, minute=0, second=0, microsecond=0)
    end = now_ist.replace(hour=config.FII_WINDOW_END_HOUR, minute=0, second=0, microsecond=0)
    return start <= now_ist <= end


def _parse_date(raw: str) -> datetime.date:
    raw = raw.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format from NSE: {raw!r}")


def _fetch_fii_dii_records() -> list[dict]:
    session = requests.Session()
    session.headers.update(config.SCRAPE_HEADERS)
    # Priming request: NSE's bot protection issues cookies here that the
    # API call below requires; skipping this makes the API request hang/403.
    session.get(config.NSE_HOME_URL, timeout=15)
    resp = session.get(config.NSE_FII_DII_URL, timeout=15)
    resp.raise_for_status()
    records = resp.json()
    if not isinstance(records, list) or not records:
        raise ValueError(f"Unexpected NSE FII/DII response shape: {records!r}")
    return records


def _extract_values(records: list[dict]) -> tuple[datetime.date, dict]:
    values = {}
    report_date = None
    for record in records:
        category = str(record.get("category", "")).upper()
        buy = float(record["buyValue"])
        sell = float(record["sellValue"])
        net = float(record["netValue"])
        record_date = _parse_date(str(record["date"]))
        report_date = report_date or record_date

        if "FII" in category and "fii" not in values:
            values["fii"] = {"buy": buy, "sell": sell, "net": net}
        elif "DII" in category and "dii" not in values:
            values["dii"] = {"buy": buy, "sell": sell, "net": net}

    if "fii" not in values or "dii" not in values or report_date is None:
        raise ValueError(f"Could not locate both FII and DII records; got: {records!r}")
    return report_date, values


def _build_context(report_date: datetime.date, values: dict) -> str:
    fii, dii = values["fii"], values["dii"]
    return (
        f"Date: {report_date.isoformat()}\n"
        f"FII (Foreign Institutional Investors) - Buy: {fii['buy']} Cr, "
        f"Sell: {fii['sell']} Cr, Net: {fii['net']} Cr\n"
        f"DII (Domestic Institutional Investors) - Buy: {dii['buy']} Cr, "
        f"Sell: {dii['sell']} Cr, Net: {dii['net']} Cr"
    )


def run() -> None:
    now_ist = datetime.datetime.now(config.IST)
    if not _in_scrape_window(now_ist):
        return

    today_str = now_ist.date().isoformat()
    if history_store.already_posted_fii_dii_today(today_str):
        return

    try:
        records = _fetch_fii_dii_records()
        report_date, values = _extract_values(records)
    except Exception:
        logger.warning("FII/DII Monitor: NSE fetch/parse failed this cycle; will retry.", exc_info=True)
        return

    if report_date.isoformat() != today_str:
        logger.info("FII/DII Monitor: latest NSE report (%s) isn't today's yet.", report_date)
        return

    try:
        context = _build_context(report_date, values)
        try:
            content = gemini_client.generate_content(context, content_type="fii_dii")
        except Exception:
            logger.warning("Gemini captions unavailable; using template captions.", exc_info=True)
            fii, dii = values["fii"]["net"], values["dii"]["net"]
            summary = (f"FII net {'bought' if fii >= 0 else 'sold'} ₹{abs(fii):,.2f} Cr, "
                       f"DII net {'bought' if dii >= 0 else 'sold'} ₹{abs(dii):,.2f} Cr "
                       f"in the cash market on {report_date.strftime('%d %b %Y')} (provisional, NSE).")
            content = {
                "telegram_caption": f"FII / DII Activity\n\n{summary}",
                "social_caption": f"{summary}\n\n#FII #DII #StockMarket #Nifty #Sensex",
                "keywords": [],
                "hook_question": "",
            }
        local_path = image_render.render_fii_dii_card(report_date, values)

        telegram_ok = post_card_to_telegram(local_path, content["telegram_caption"])

        if telegram_ok:
            history_store.mark_fii_dii_posted(today_str)
            logger.info("FII/DII Monitor: posted and marked for %s.", today_str)
        else:
            logger.warning("FII/DII Monitor: Telegram post failed; will retry next cycle.")
            return
    except Exception:
        logger.exception("FII/DII Monitor: failed to generate/publish content.")
        return

    # Instagram/Facebook Reel + YouTube Short for FII/DII (no Image Post -- Reel
    # only) must never affect the Telegram card post above, which has already gone
    # out. Telegram's own caption (content["telegram_caption"]) is untouched; this
    # hook/CTA structure is only for Instagram, Facebook and YouTube.
    hook_stat, hook_sentiment = reel_render.hook_stat_line(values)
    hook_question = content.get("hook_question") or "Who Is Really Driving The Market Today?"
    cta = _next_cta()
    hashtags = "#FII #DII #StockMarket #Nifty"
    social_caption = gemini_client.with_keywords(
        f"{hook_stat}\n{hook_question}\n\n{cta}\n\n{hashtags}", content.get("keywords", [])
    )
    # Logged plainly so the generated hook/caption can be spot-checked in the GitHub
    # Actions run log without opening Instagram/Facebook/YouTube.
    logger.info("FII/DII Monitor: hook_stat=%r hook_sentiment=%s hook_question=%r cta=%r",
               hook_stat, hook_sentiment, hook_question, cta)
    logger.info("FII/DII Monitor: social_caption:\n%s", social_caption)

    reel_path = None
    style = fii_dii_style.daily_style(report_date, values)
    logger.info("FII/DII Monitor: today's style %s", style)
    stock_video = stock_media.fetch_background(style["stock_query"], style["total"] + 1)
    try:
        reel_path = reel_render.render_fii_dii_reel(report_date, values, hook_question, style, stock_video)
        logger.info("FII/DII Monitor: reel rendered at %s", reel_path)
        post_reel_to_meta(reel_path, social_caption, kind="fii")
    except Exception:
        logger.warning("FII/DII Monitor: reel render/post failed.", exc_info=True)

    # YouTube Shorts: independent of Meta entirely, must never affect anything above.
    if reel_path is None:
        logger.warning("FII/DII Monitor: no reel to upload; skipping YouTube.")
    else:
        try:
            yt_title, yt_description, yt_tags = _youtube_metadata(
                content, values, report_date, hook_stat, hook_question, cta, style)
            logger.info("FII/DII Monitor: YouTube title=%r tags=%s", yt_title, yt_tags)
            post_video_to_youtube(reel_path, yt_title, yt_description, yt_tags, thumbnail_path=local_path)
        except Exception:
            logger.warning("FII/DII Monitor: YouTube post failed.", exc_info=True)

    # Log today's nets (for streak / trend takeaways) and move to the next look, even if a
    # publish failed, so tomorrow never repeats today's design.
    try:
        fii_dii_style.record_day(report_date, values)
        fii_dii_style.advance(style)
    except Exception:
        logger.warning("FII/DII Monitor: could not update style history.", exc_info=True)
