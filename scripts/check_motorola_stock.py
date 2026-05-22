#!/usr/bin/env python3
"""
Motorola Razr Fold - All variants stock checker for Motorola India.
Runs via GitHub Actions every 2 hours and sends a WhatsApp message via CallMeBot.
"""

import os
import json
import sys
import time
import urllib.parse
import urllib.request
import traceback
from datetime import datetime, timezone, timedelta

from playwright.sync_api import sync_playwright

PRODUCT_URL = "https://www.motorola.in/smartphones-motorola-razr-fold/p?idsku=646"

# Set via GitHub Secrets
WHATSAPP_PHONE = os.environ.get("WHATSAPP_PHONE", "")   # e.g. 919876543210 (no + or spaces)
CALLMEBOT_APIKEY = os.environ.get("CALLMEBOT_APIKEY", "")


def scrape_variants(page):
    """Load product page and scrape all SKU variants with availability."""
    page.goto(PRODUCT_URL, wait_until="networkidle", timeout=60000)

    # Dismiss cookie / consent banners if present
    for label in ["Accept", "Accept All", "I Agree", "OK"]:
        try:
            page.click(f"button:has-text('{label}')", timeout=2000)
            break
        except Exception:
            pass

    # Wait for product content
    try:
        page.wait_for_selector(
            ".product-details, .pdp-main, [data-testid='pdp'], .product-name, h1",
            timeout=30000,
        )
    except Exception:
        pass

    def get_availability():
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
                    f"button:has-text('{label}'), "
                    f"[class*='out-of-stock'], [class*='notify-me']"
                )
                if el:
                    return "OUT OF STOCK ❌"
            except Exception:
                pass
        return "UNKNOWN ⚠️"

    def get_price():
        for sel in [
            ".selling-price", ".final-price",
            "[class*='price'] .amount",
            "[data-testid='price']",
            "[class*='price']:not([class*='original'])",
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

    def get_variant_label(btn):
        try:
            label = btn.inner_text().strip()
            if label:
                return label
            return (
                btn.get_attribute("aria-label")
                or btn.get_attribute("data-sku")
                or "Variant"
            ).strip()
        except Exception:
            return "Variant"

    # Find SKU/variant buttons (storage / RAM tiles)
    sku_buttons = []
    for sel in [
        ".sku-selector button", ".variant-selector button",
        ".swatch-container button", "[class*='sku'] button",
        "[class*='variant'] button", "[class*='storage'] button",
        "[class*='memory'] button", ".product-options button",
    ]:
        buttons = page.query_selector_all(sel)
        if buttons:
            sku_buttons = buttons
            break

    variants = []

    if not sku_buttons:
        # Single-variant page fallback
        variants.append({
            "label": page.title().replace(" | Motorola India", "").strip(),
            "price": get_price(),
            "availability": get_availability(),
        })
    else:
        for btn in sku_buttons:
            label = get_variant_label(btn)
            try:
                btn.click()
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            variants.append({
                "label": label,
                "price": get_price(),
                "availability": get_availability(),
            })

    return variants


def build_whatsapp_message(variants, timestamp, error=None):
    """Build a compact plain-text WhatsApp message."""
    lines = [
        "📱 *Motorola Razr Fold – Stock Report*",
        f"🕐 {timestamp}",
        "",
    ]

    any_in_stock = any("IN STOCK" in v["availability"] for v in variants)

    if any_in_stock:
        lines.insert(0, "🚨 *ALERT: STOCK AVAILABLE!*\n")

    for v in variants:
        lines.append(f"• *{v['label']}*")
        lines.append(f"  Price: {v['price']}")
        lines.append(f"  Status: {v['availability']}")
        lines.append("")

    lines.append(f"🔗 {PRODUCT_URL}")

    if error:
        lines.append(f"\n⚠️ Note: Scraper hit an issue — data may be partial.\n{error[:200]}")

    return "\n".join(lines)


def send_whatsapp(message):
    """Send WhatsApp message via CallMeBot API."""
    if not WHATSAPP_PHONE or not CALLMEBOT_APIKEY:
        print("WhatsApp credentials not set — printing message only.")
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
                body = resp.read().decode()
                print(f"CallMeBot response: {body[:200]}")
                return
        except Exception as e:
            print(f"Attempt {attempt + 1} failed: {e}")
            if attempt < 2:
                time.sleep(3)

    print("Failed to send WhatsApp message after 3 attempts.")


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
                viewport={"width": 1280, "height": 800},
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            page = context.new_page()
            variants = scrape_variants(page)
            browser.close()

    except Exception as e:
        error_msg = str(e)
        traceback.print_exc()
        variants = [{"label": "Page load failed", "price": "N/A", "availability": "UNKNOWN ⚠️"}]

    print(json.dumps(variants, indent=2))

    message = build_whatsapp_message(variants, timestamp, error=error_msg)
    send_whatsapp(message)


if __name__ == "__main__":
    main()
