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
    url = f"https://www.amazon.co.jp/dp/{asin}?language=ja_JP"
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": "https://www.amazon.co.jp/",
        "Upgrade-Insecure-Requests": "1",
    }
    # 模擬真實 Chrome 瀏覽器指紋，降低被擋機率
    impersonates = ["chrome124", "chrome120", "safari17_0"]
    for attempt in range(3):
        try:
            resp = requests.get(
                url,
                headers=headers,
                impersonate=random.choice(impersonates),
                timeout=25
            )
            if resp.status_code == 404:
                return "404"
            if resp.status_code == 200 and "api-services-support@amazon.com" not in resp.text and "Type the characters you see in this image" not in resp.text:
                return resp.text
            # 若遇到驗證碼，等待久一點再重試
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

    # 1. 產品名稱
    title_el = soup.select_one("#productTitle")
    if title_el:
        row["產品名稱"] = title_el.get_text(strip=True)
    else:
        row["狀態"] = "頁面結構異常"
        return row

    # 2. 價格 (優先抓核心價格區塊)
    price_el = soup.select_one("#corePriceDisplay_desktop_feature_div .a-price .a-offscreen") or \
               soup.select_one("#corePrice_feature_div .a-price .a-offscreen") or \
               soup.select_one(".a-price .a-offscreen")
    if price_el:
        row["價格"] = price_el.get_text(strip=True)

    # 3. 購物車狀態 (Add to Cart 按鈕是否存在)
    cart_btn = soup.select_one("#add-to-cart-button")
    if cart_btn:
        row["購物車狀態"] = "有購物車"

    # 4. 搶到購物車的賣家 (Sold by / 販売元)
    seller_el = soup.select_one("#sellerProfileTriggerId") or \
                soup.select_one("#merchant-info")
    if seller_el:
        seller_text = seller_el.get_text(" ", strip=True)
        row["購物車賣家"] = seller_text
    else:
        # 針對新版右側 Buy Box 表格結構抓取「販売元」
        for tr in soup.select("#tabular-buybox tr, .tabular-buybox-container tr"):
            label = tr.select_one(".tabular-buybox-label")
            val = tr.select_one(".tabular-buybox-text")
            if label and val and ("販売元" in label.get_text() or "Sold by" in label.get_text()):
                row["購物車賣家"] = val.get_text(strip=True)
                break

    # 5. Bullet Points (五點描述)
    bullets = []
    for li in soup.select("#feature-bullets ul li span.a-list-item"):
        txt = li.get_text(strip=True)
        if txt and not txt.startswith("›"):
            bullets.append(f"• {txt}")
    row["Bullet Points"] = "\n".join(bullets)

    # 6. 前 7 張高解析度圖片 (從網頁內嵌 JSON 解析)
    images = []
    match = re.search(r"'colorImages':\s*\{\s*'initial':\s*(\[.*?\])\s*\},", html, re.DOTALL)
    if match:
        try:
            img_data = json.loads(match.group(1))
            for item in img_data:
                img_url = item.get("hiRes") or item.get("large")
                if img_url and img_url not in images:
                    images.append(img_url)
        except Exception:
            pass

    # 備用抓圖機制：若 JSON 解析不到，抓左側縮圖列並轉成大圖網址
    if not images:
        for img in soup.select("#altImages ul li.item img"):
            src = img.get("src", "")
            if "images-amazon.com/images/I/" in src and "play-icon" not in src:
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
        # 每次抓取隨機暫停 3~7 秒，模擬真人瀏覽速度
        if idx < len(asins):
            time.sleep(random.uniform(3.0, 7.0))

    # 使用 utf-8-sig 編碼，確保台灣/日本電腦用 Excel 直接點開不會變亂碼
    with open(output_file, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    print(f"完成！已儲存至 {output_file}")

if __name__ == "__main__":
    main()
