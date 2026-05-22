#!/usr/bin/env python3
"""
Motorola Razr Fold - All variants stock checker for Motorola India.
Runs via GitHub Actions every 2 hours and emails a report to the user.
"""

import os
import smtplib
import json
import sys
import traceback
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PRODUCT_URL = "https://www.motorola.in/smartphones-motorola-razr-fold/p?idsku=646"

EMAIL_TO = os.environ.get("EMAIL_TO", "shyam0191@gmail.com")
GMAIL_USER = os.environ.get("GMAIL_USER", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")


def scrape_variants(page):
    """Load product page and scrape all SKU variants with availability."""
    page.goto(PRODUCT_URL, wait_until="networkidle", timeout=60000)

    # Accept cookie banners if present
    try:
        page.click("button:has-text('Accept')", timeout=3000)
    except Exception:
        pass

    # Wait for product content to load
    page.wait_for_selector(".product-details, .pdp-main, [data-testid='pdp']", timeout=30000)

    variants = []

    # --- Collect all SKU option buttons (storage / RAM tiles) ---
    sku_selectors = [
        ".sku-selector button",
        ".variant-selector button",
        ".swatch-container button",
        "[class*='sku'] button",
        "[class*='variant'] button",
        "[class*='storage'] button",
        "[class*='memory'] button",
        ".product-options button",
    ]

    sku_buttons = []
    for sel in sku_selectors:
        buttons = page.query_selector_all(sel)
        if buttons:
            sku_buttons = buttons
            break

    if not sku_buttons:
        # Fallback: treat current page as the only variant
        sku_buttons = []

    def get_availability():
        """Return 'IN STOCK' or 'OUT OF STOCK' for current page state."""
        try:
            # "Add to Cart" or "Buy Now" means in stock
            for label in ["Add to Cart", "Buy Now", "Add To Cart"]:
                btn = page.query_selector(f"button:has-text('{label}')")
                if btn and btn.is_enabled():
                    return "IN STOCK"

            # "Notify Me" or "Out of Stock" means unavailable
            for label in ["Notify Me", "Out of Stock", "Sold Out", "Currently Unavailable"]:
                el = page.query_selector(f"button:has-text('{label}'), [class*='out-of-stock'], [class*='notify']")
                if el:
                    return "OUT OF STOCK"
        except Exception:
            pass
        return "UNKNOWN"

    def get_variant_label(btn):
        """Extract a human-readable label from a button."""
        try:
            label = btn.inner_text().strip()
            if label:
                return label
            aria = btn.get_attribute("aria-label") or ""
            return aria.strip() or btn.get_attribute("data-sku") or "Variant"
        except Exception:
            return "Variant"

    def get_price():
        """Try to get the displayed price."""
        for sel in [
            "[class*='price'] .amount",
            "[class*='price']:not([class*='original'])",
            ".selling-price",
            ".final-price",
            "[data-testid='price']",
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

    if not sku_buttons:
        # Single variant page
        title = page.title()
        variants.append({
            "label": title,
            "price": get_price(),
            "availability": get_availability(),
        })
    else:
        for btn in sku_buttons:
            try:
                label = get_variant_label(btn)
                btn.click()
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            variants.append({
                "label": label,
                "price": get_price(),
                "availability": get_availability(),
            })

    return variants


def build_html_report(variants, timestamp, error=None):
    rows = ""
    any_in_stock = False

    for v in variants:
        status = v["availability"]
        if status == "IN STOCK":
            any_in_stock = True
            color = "#1a7f37"
            bg = "#d4f4dd"
            icon = "✅"
        elif status == "OUT OF STOCK":
            color = "#b91c1c"
            bg = "#fde8e8"
            icon = "❌"
        else:
            color = "#92400e"
            bg = "#fef3c7"
            icon = "⚠️"

        rows += f"""
        <tr style="background:{bg}">
          <td style="padding:10px 14px;font-weight:600">{icon} {v['label']}</td>
          <td style="padding:10px 14px">{v['price']}</td>
          <td style="padding:10px 14px;color:{color};font-weight:700">{status}</td>
        </tr>"""

    headline = (
        "🚨 GOOD NEWS — Some variants are IN STOCK!"
        if any_in_stock
        else "Stock Update — All variants currently OUT OF STOCK"
    )
    headline_color = "#1a7f37" if any_in_stock else "#374151"

    error_block = ""
    if error:
        error_block = f"""
        <div style="margin:16px 0;padding:12px;background:#fef3c7;border-radius:6px;font-size:13px;color:#92400e">
          ⚠️ Partial data — scraping encountered an issue:<br><code>{error}</code>
        </div>"""

    return f"""
    <html><body style="font-family:sans-serif;color:#111;max-width:600px;margin:auto;padding:24px">
      <h2 style="color:{headline_color}">{headline}</h2>
      <p style="color:#6b7280;font-size:13px">Checked: {timestamp} IST &nbsp;|&nbsp;
         <a href="{PRODUCT_URL}">View on Motorola India</a></p>
      {error_block}
      <table style="width:100%;border-collapse:collapse;border-radius:8px;overflow:hidden;border:1px solid #e5e7eb">
        <thead>
          <tr style="background:#1f2937;color:#fff">
            <th style="padding:10px 14px;text-align:left">Variant</th>
            <th style="padding:10px 14px;text-align:left">Price</th>
            <th style="padding:10px 14px;text-align:left">Availability</th>
          </tr>
        </thead>
        <tbody>{rows}</tbody>
      </table>
      <p style="font-size:12px;color:#9ca3af;margin-top:20px">
        This report is sent every 2 hours by your GitHub Actions stock monitor.
        To stop, disable the workflow in your repository's Actions tab.
      </p>
    </body></html>
    """


def send_email(subject, html_body):
    if not GMAIL_USER or not GMAIL_APP_PASSWORD:
        print("Email credentials not set — skipping email.")
        print(f"Subject: {subject}")
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = GMAIL_USER
    msg["To"] = EMAIL_TO
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(GMAIL_USER, GMAIL_APP_PASSWORD)
        server.sendmail(GMAIL_USER, EMAIL_TO, msg.as_string())
    print(f"Email sent to {EMAIL_TO}")


def main():
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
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
            # Hide webdriver flag
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            page = context.new_page()
            variants = scrape_variants(page)
            browser.close()

    except Exception as e:
        error_msg = str(e)
        traceback.print_exc()
        # Still send email with error notice
        variants = [{"label": "Could not load page", "price": "N/A", "availability": "UNKNOWN"}]

    print(json.dumps(variants, indent=2))

    any_in_stock = any(v["availability"] == "IN STOCK" for v in variants)
    subject = (
        "🚨 Motorola Razr Fold IN STOCK on Motorola India!"
        if any_in_stock
        else f"Motorola Razr Fold Stock Report — {timestamp}"
    )

    html = build_html_report(variants, timestamp, error=error_msg)
    send_email(subject, html)

    if any_in_stock:
        sys.exit(0)


if __name__ == "__main__":
    main()
