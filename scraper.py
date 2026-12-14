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
        "抓取時間": now_str,
        "ASIN": asin,
        "狀態": "成功",
        "產品名稱": "",
        "價格": "",
        "購物車狀態": "無購物車 / 缺貨",
        "購物車賣家": "",
        "Bullet Points": "",
        "圖片1": "", "圖片2": "", "圖片3": "", "圖片4": "", "圖片5": "", "圖片6": "", "圖片7": ""
    }

    if html == "404":
        row["狀態"] = "商品頁面不存在(404)"
        return row
    if not html:
        row["狀態"] = "抓取失敗(可能觸發驗證碼)"
        return row

    soup = BeautifulSoup(html, "html.parser")

    title_el = soup.select_one("#productTitle")
    if title_el:
        row["產品名稱"] = title_el.get_text(strip=True)
    else:
        row["狀態"] = "頁面結構異常"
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
                    row["價格"] = digits
                    break

    has_cart = (
        soup.select_one("#add-to-cart-button") is not None or
        soup.select_one("#buy-now-button") is not None or
        soup.select_one("#submit\\.add-to-cart") is not None or
        "カートに入れる" in html
    )
    if has_cart:
        row["購物車狀態"] = "有購物車"

    seller_el = soup.select_one("#sellerProfileTriggerId") or soup.select_one("#merchant-info")
    if seller_el:
        seller_txt = seller_el.get_text(" ", strip=True)
        m_seller = re.search(r"販売元[:：]?\s*([^\s、。]+)", seller_txt)
        row["購物車賣家"] = m_seller.group(1) if m_seller else seller_txt
    else:
        for tr in soup.select("#tabular-buybox tr, .tabular-buybox-container tr, #desktop_qualifiedBuyBox tr"):
            row_txt = tr.get_text(" ", strip=True)
            if "販売元" in row_txt or "Sold by" in row_txt:
                val = tr.select_one(".tabular-buybox-text") or tr.select("td")[-1]
                if val:
                    row["購物車賣家"] = val.get_text(strip=True)
                    break

    if row["購物車狀態"] == "有購物車" and not row["購物車賣家"]:
        if "Amazon.co.jp が販売" in html or "この商品は、Amazon.co.jp が販売" in html:
            row["購物車賣家"] = "Amazon.co.jp"

    bullets = []
    for li in soup.select("#feature-bullets ul li span.a-list-item"):
        txt = li.get_text(strip=True)
        if txt and not txt.startswith("›"):
            bullets.append(f"• {txt}")
    row["Bullet Points"] = "\n".join(bullets)

    images = []
    hi_res_matches = re.findall(r'"hiRes"\s*:\s*"(https://[^"]+)"', html)
    for url in hi_res_matches:
        if url not in images:
            images.append(url)

    if len(images) < 7:
        large_matches = re.findall(r'"large"\s*:\s*"(https://[^"]+)"', html)
        for url in large_matches:
            if url not in images:
                images.append(url)

    if not images:
        for img in soup.select("#altImages img, #imageBlock img"):
            src = img.get("src", "") or img.get("data-old-hires", "")
            if "images-amazon.com/images/I/" in src and "play-icon" not in src and "transparent-pixel" not in src:
                clean_url = re.sub(r"\._.*?_\.", ".", src)
                if clean_url not in images:
                    images.append(clean_url)

    for i in range(min(7, len(images))):
        row[f"圖片{i+1}"] = images[i]

    return row

def main():
    if not os.path.exists("asins.txt"):
        print("找不到 asins.txt")
        return

    with open("asins.txt", "r", encoding="utf-8") as f:
        asins = [line.strip() for line in f if line.strip() and not line.startswith("#")]

    os.makedirs("data", exist_ok=True)
    today_str = datetime.now(JST).strftime("%Y-%m-%d")
    output_file = f"data/amazon_jp_{today_str}.csv"

    fieldnames = [
        "抓取時間", "ASIN", "狀態", "產品名稱", "價格",
        "購物車狀態", "購物車賣家", "Bullet Points",
        "圖片1", "圖片2", "圖片3", "圖片4", "圖片5", "圖片6", "圖片7"
    ]

    results = []
    for idx, asin in enumerate(asins, 1):
        print(f"[{idx}/{len(asins)}] 正在抓取 {asin} ...")
        html = get_html(asin)
        data = parse_product(asin, html)
        results.append(data)
        if idx < len(asins):
            time.sleep(random.uniform(3.0, 7.0))

    with open(output_file, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    print(f"完成！已儲存至 {output_file}")

if __name__ == "__main__":
    main()
