#!/usr/bin/env python3
"""
Motorola Razr Fold - All variants stock checker for Motorola India.
Runs via GitHub Actions every 2 hours and sends a WhatsApp message via CallMeBot.

Known variants (as of May 2026):
  - 12GB RAM + 256GB  |  Pantone Blackened Blue / Pantone Lily White     | ₹1,49,999
  - 16GB RAM + 512GB  |  Pantone Blackened Blue / Pantone Lily White     | ₹1,59,999
  - 16GB RAM + 512GB  |  FIFA World Cup 26 Edition                       | ₹1,69,999
"""

import os
import json
import time
import urllib.parse
import urllib.request
import traceback
from datetime import datetime, timezone, timedelta

from playwright.sync_api import sync_playwright

BASE_URL = "https://www.motorola.in/smartphones-motorola-razr-fold/p?idsku=646"

WHATSAPP_PHONE = os.environ.get("WHATSAPP_PHONE", "")
CALLMEBOT_APIKEY = os.environ.get("CALLMEBOT_APIKEY", "")


def dismiss_overlays(page):
    for label in ["Accept All", "Accept", "I Agree", "OK", "Close"]:
        try:
            page.click(f"button:has-text('{label}')", timeout=2000)
            return
        except Exception:
            pass


def get_availability(page):
    """Return availability string based on page buttons."""
    for label in ["Add to Cart", "Buy Now", "Add To Cart"]:
        try:
            btn = page.query_selector(f"button:has-text('{label}')")
            if btn and btn.is_enabled():
                return "IN STOCK ✅"
        except Exception:
            pass
    for label in ["Notify Me", "Out of Stock", "Sold Out", "Currently Unavailable"]:
        try:
            el = page.query_selector(
                f"button:has-text('{label}'), [class*='out-of-stock'], [class*='notify-me']"
            )
            if el:
                return "OUT OF STOCK ❌"
        except Exception:
            pass
    return "UNKNOWN ⚠️"


def get_price(page):
    for sel in [
        ".selling-price", ".final-price",
        "[class*='price'] .amount",
        "[data-testid='price']",
        "[class*='pdp-price']",
        "[class*='product-price']",
    ]:
        try:
            el = page.query_selector(sel)
            if el:
                txt = el.inner_text().strip()
                if txt and ("₹" in txt or any(c.isdigit() for c in txt)):
                    return txt
        except Exception:
            pass
    return "N/A"


def find_variant_buttons(page):
    """
    Return a list of (label, element) for every clickable variant tile
    found on the page (RAM/storage selectors, colour swatches, etc.).
    """
    candidates = [
        # RAM / storage tiles
        "[class*='sku-selector'] button",
        "[class*='sku-option'] button",
        "[class*='variant-selector'] button",
        "[class*='storage-selector'] button",
        "[class*='memory-selector'] button",
        # Colour swatches
        "[class*='color-selector'] button",
        "[class*='swatch'] button",
        "[class*='colour'] button",
        # Generic product-option tiles
        "[class*='product-option'] button",
        "[class*='pdp-option'] button",
        ".product-options button",
    ]

    for sel in candidates:
        buttons = page.query_selector_all(sel)
        if len(buttons) > 1:
            results = []
            for btn in buttons:
                try:
                    label = (
                        btn.inner_text().strip()
                        or btn.get_attribute("aria-label")
                        or btn.get_attribute("data-sku")
                        or btn.get_attribute("title")
                        or "—"
                    ).strip()
                    results.append((label, btn))
                except Exception:
                    results.append(("—", btn))
            return results

    return []


def scrape_all_variants(page):
    """
    Navigate to the product page, discover every variant, click each one,
    and return a list of dicts with label / price / availability.
    """
    page.goto(BASE_URL, wait_until="networkidle", timeout=60000)
    dismiss_overlays(page)

    try:
        page.wait_for_selector("h1, .product-name, [class*='product-title']", timeout=30000)
    except Exception:
        pass

    page_title = page.title().replace("| Motorola India", "").strip()

    # ── Try to find a storage/RAM selector first ──────────────────────────
    storage_btns = find_variant_buttons(page)

    variants = []

    if not storage_btns:
        # No variant selector found — single variant or fully dynamic page
        variants.append({
            "variant": page_title or "Motorola Razr Fold",
            "price": get_price(page),
            "availability": get_availability(page),
        })
        return variants

    for label, btn in storage_btns:
        try:
            btn.scroll_into_view_if_needed()
            btn.click()
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass

        # After clicking a storage/RAM tile, look for colour swatches
        colour_btns = []
        for sel in [
            "[class*='color-selector'] button",
            "[class*='colour'] button",
            "[class*='swatch'] button",
        ]:
            swatches = page.query_selector_all(sel)
            if len(swatches) > 1:
                colour_btns = swatches
                break

        if colour_btns:
            for swatch in colour_btns:
                try:
                    colour_label = (
                        swatch.get_attribute("aria-label")
                        or swatch.get_attribute("title")
                        or swatch.inner_text().strip()
                        or "—"
                    ).strip()
                    swatch.scroll_into_view_if_needed()
                    swatch.click()
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    colour_label = "—"

                variants.append({
                    "variant": f"{label} — {colour_label}",
                    "price": get_price(page),
                    "availability": get_availability(page),
                })
        else:
            variants.append({
                "variant": label,
                "price": get_price(page),
                "availability": get_availability(page),
            })

    return variants


def build_whatsapp_message(variants, timestamp, error=None):
    lines = [
        "📱 *Motorola Razr Fold – Stock Report*",
        f"🕐 {timestamp}",
        "",
    ]

    any_in_stock = any("IN STOCK" in v["availability"] for v in variants)
    if any_in_stock:
        lines.insert(0, "🚨 *ALERT: STOCK AVAILABLE!*\n")

    for v in variants:
        lines.append(f"• *{v['variant']}*")
        lines.append(f"  Price : {v['price']}")
        lines.append(f"  Stock : {v['availability']}")
        lines.append("")

    lines.append(f"🔗 {BASE_URL}")

    if error:
        lines.append(f"\n⚠️ Scraper issue (data may be partial):\n{error[:200]}")

    return "\n".join(lines)


def send_whatsapp(message):
    if not WHATSAPP_PHONE or not CALLMEBOT_APIKEY:
        print("WhatsApp credentials not configured — message below:")
        print(message)
        return

    encoded = urllib.parse.quote(message)
    url = (
        f"https://api.callmebot.com/whatsapp.php"
        f"?phone={WHATSAPP_PHONE}&text={encoded}&apikey={CALLMEBOT_APIKEY}"
    )

    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=15) as resp:
                print(f"CallMeBot: {resp.read().decode()[:200]}")
            return
        except Exception as e:
            print(f"Attempt {attempt + 1} failed: {e}")
            if attempt < 2:
                time.sleep(3)

    print("All 3 attempts failed — WhatsApp message not sent.")


def main():
    ist = timezone(timedelta(hours=5, minutes=30))
    timestamp = datetime.now(ist).strftime("%d %b %Y, %I:%M %p IST")

    variants = []
    error_msg = None

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-blink-features=AutomationControlled",
                ],
            )
            context = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                locale="en-IN",
                timezone_id="Asia/Kolkata",
                viewport={"width": 1280, "height": 900},
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            page = context.new_page()
            variants = scrape_all_variants(page)

            # Save a screenshot for debugging in Actions artifacts
            page.screenshot(path="page_screenshot.png", full_page=True)
            browser.close()

    except Exception as e:
        error_msg = str(e)
        traceback.print_exc()
        variants = [{"variant": "Page load failed", "price": "N/A", "availability": "UNKNOWN ⚠️"}]

    print(json.dumps(variants, indent=2))

    message = build_whatsapp_message(variants, timestamp, error=error_msg)
    send_whatsapp(message)


if __name__ == "__main__":
    main()
