import csv
import json
import os
import random
import re
import time
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup
from curl_cffi import requests

JST = timezone(timedelta(hours=9))

def get_html(asin):
    url = f"https://www.amazon.co.jp/dp/{asin}?language=ja_JP&currency=JPY"
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ja-JP,ja;q=0.9",
        "Referer": "https://www.amazon.co.jp/",
        "Upgrade-Insecure-Requests": "1",
    }
    cookies = {
        "i18n-prefs": "JPY",
        "lc-acbjp": "ja_JP",
    }
    impersonates = ["chrome124", "chrome120", "safari17_0"]
    for _ in range(3):
        try:
            resp = requests.get(
                url,
                headers=headers,
                cookies=cookies,
                impersonate=random.choice(impersonates),
                timeout=25
            )
            if resp.status_code == 404:
                return "404"
            if resp.status_code == 200 and "api-services-support@amazon.com" not in resp.text and "Type the characters you see in this image" not in resp.text:
                return resp.text
            time.sleep(random.uniform(10, 20))
        except Exception:
            time.sleep(random.uniform(5, 10))
    return None

def parse_product(asin, html):
    now_str = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    row = {
        "取得日時": now_str,
        "ASIN": asin,
        "取得ステータス": "成功",
        "商品名": "",
        "価格": "",
        "カート状態": "カートなし / 在庫切れ",
        "販売元": "",
        "商品仕様": "",
        "画像1": "", "画像2": "", "画像3": "", "画像4": "", "画像5": "", "画像6": "", "画像7": ""
    }

    if html == "404":
        row["取得ステータス"] = "ページなし(404)"
        return row
    if not html:
        row["取得ステータス"] = "取得失敗(CAPTCHA発生)"
        return row

    soup = BeautifulSoup(html, "html.parser")

    title_el = soup.select_one("#productTitle")
    if title_el:
        row["商品名"] = title_el.get_text(strip=True)
    else:
        row["取得ステータス"] = "ページ構造異常"
        return row

    price_selectors = [
        "#corePriceDisplay_desktop_feature_div .priceToPay .a-offscreen",
        "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
        "#corePrice_feature_div .priceToPay .a-offscreen",
        "#corePrice_feature_div .a-price .a-offscreen",
        "#apex_desktop .a-price .a-offscreen",
        "#priceblock_ourprice",
        "#priceblock_dealprice",
        ".a-price .a-offscreen"
    ]
    for sel in price_selectors:
        price_el = soup.select_one(sel)
        if price_el:
            raw_price = price_el.get_text(strip=True)
            if "USD" not in raw_price and "$" not in raw_price:
                digits = re.sub(r"[^\d]", "", raw_price)
                if digits:
                    row["価格"] = digits
                    break

    has_cart = (
        soup.select_one("#add-to-cart-button") is not None or
        soup.select_one("#buy-now-button") is not None or
        soup.select_one("#submit\\.add-to-cart") is not None or
        "カートに入れる" in html
    )
    if has_cart:
        row["カート状態"] = "カートあり"

    seller_el = soup.select_one("#sellerProfileTriggerId") or soup.select_one("#merchant-info")
    if seller_el:
        seller_txt = seller_el.get_text(" ", strip=True)
        m_seller = re.search(r"販売元[:：]?\s*([^\s、。]+)", seller_txt)
        row["販売元"] = m_seller.group(1) if m_seller else seller_txt
    else:
        for tr in soup.select("#tabular-buybox tr, .tabular-buybox-container tr, #desktop_qualifiedBuyBox tr"):
            row_txt = tr.get_text(" ", strip=True)
            if "販売元" in row_txt or "Sold by" in row_txt:
                val = tr.select
 
