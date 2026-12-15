import csv
import os
import random
import re
import time
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup
from curl_cffi import requests

JST = timezone(timedelta(hours=9))

def create_jp_session():
    """建立帶有日本東京(100-0001)配送地址與日圓設定的 Session"""
    session = requests.Session(impersonate="chrome124")
    session.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ja-JP,ja;q=0.9",
        "Referer": "https://www.amazon.co.jp/",
        "Upgrade-Insecure-Requests": "1",
    })
    session.cookies.set("i18n-prefs", "JPY", domain=".amazon.co.jp")
    session.cookies.set("lc-acbjp", "ja_JP", domain=".amazon.co.jp")

    # 設定日本東京郵遞區號，避免美國 IP 被迫顯示海外第三方賣家
    try:
        home_resp = session.get("https://www.amazon.co.jp/?language=ja_JP", timeout=20)
        csrf_match = re.search(r'name="anti-csrftoken-a2z"\s+value="([^"]+)"', home_resp.text)
        if not csrf_match:
            csrf_match = re.search(r'"anti-csrftoken-a2z"\s*:\s*"([^"]+)"', home_resp.text)
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if csrf_match:
            headers["anti-csrftoken-a2z"] = csrf_match.group(1)

        session.post(
            "https://www.amazon.co.jp/portal-migration/hz/glow/address-change?actionSource=glow",
            data={
                "locationType": "LOCATION_INPUT",
                "zipCode": "100-0001",
                "storeContext": "generic",
                "deviceType": "web",
                "pageType": "Gateway",
                "actionSource": "glow"
            },
            headers=headers,
            timeout=15
        )
    except Exception:
        pass
    return session

def get_html(session, asin):
    url = f"https://www.amazon.co.jp/dp/{asin}?language=ja_JP&currency=JPY"
    for _ in range(3):
        try:
            resp = session.get(url, timeout=25)
            if resp.status_code == 404:
                return "404"
            if resp.status_code == 200 and "api-services-support@amazon.com" not in resp.text and "Type the characters you see in this image" not in resp.text:
                return resp.text
            time.sleep(random.uniform(10, 20))
        except Exception:
            time.sleep(random.uniform(5, 10))
    return None

def extract_clean_price(container):
    if not container:
        return ""
    # 排除刪除線價格（参考価格）與每單位換算價
    for bad in container.select('[data-a-strike="true"], .a-text-price, .a-size-mini'):
        bad.decompose()

    # 優先抓取實際支付價格 (.priceToPay)
    pay_el = container.select_one(".priceToPay .a-offscreen") or container.select_one(".priceToPay")
    if pay_el:
        txt = pay_el.get_text(strip=True)
        if "USD" not in txt and "$" not in txt:
            digits = re.sub(r"[^\d]", "", txt)
            if digits:
                return digits

    offscreen = container.select_one(".a-price .a-offscreen")
    if offscreen:
        txt = offscreen.get_text(strip=True)
        if "USD" not in txt and "$" not in txt:
            digits = re.sub(r"[^\d]", "", txt)
            if digits:
                return digits
    return ""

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

    # 1. 商品名
    title_el = soup.select_one("#productTitle") or soup.select_one("#title")
    if title_el:
        row["商品名"] = re.sub(r"\s+", " ", title_el.get_text(strip=True))
    else:
        row["取得ステータス"] = "ページ構造異常"
        return row

    # 2. 価格（嚴格限制在主購買框 Buy Box 內）
    for sel in [
        "#corePriceDisplay_desktop_feature_div",
        "#corePrice_feature_div",
        "#apex_desktop",
        "#desktop_qualifiedBuyBox",
        "#buybox"
    ]:
        container = soup.select_one(sel)
        price_val = extract_clean_price(container)
        if price_val:
            row["価格"] = price_val
            break

    # 3. カート状態
    has_cart = (
        soup.select_one("#add-to-cart-button") is not None or
        soup.select_one("#buy-now-button") is not None or
        soup.select_one("#submit\\.add-to-cart") is not None
    )
    if has_cart:
        row["カート状態"] = "カートあり"

    # 4. 販売元（嚴格限定在主購買框 Buy Box 內查找，絕不抓下方其他賣家列表）
    buybox = (
        soup.select_one("#desktop_qualifiedBuyBox") or
        soup.select_one("#qualifiedBuybox") or
        soup.select_one("#buybox") or
        soup.select_one("#rightCol")
    )
    if buybox:
        # 方法 A：新版表格型 Buy Box (出荷元 / 販売元)
        for tr in buybox.select(".tabular-buybox-container tr, #tabular-buybox tr, tr"):
            row_txt = tr.get_text(" ", strip=True)
            if "販売元" in row_txt or "Sold by" in row_txt:
                val_el = tr.select_one(".tabular-buybox-text") or (tr.select("td")[-1] if tr.select("td") else None)
                if val_el:
                    seller_name = re.sub(r"\s+", " ", val_el.get_text(strip=True))
                    if seller_name and "販売元" not in seller_name:
                        row["販売元"] = seller_name
                        break

        # 方法 B：主購買框內的連結或文字
        if not row["販売元"]:
            seller_el = buybox.select_one("#sellerProfileTriggerId") or buybox.select_one("#merchant-info")
            if seller_el:
                seller_txt = re.sub(r"\s+", " ", seller_el.get_text(" ", strip=True))
                m_seller = re.search(r"販売元[:：]?\s*([^\s、。]+)", seller_txt)
                row["販売元"] = m_seller.group(1) if m_seller else seller_txt

        # 方法 C：若主購買框文字明確寫著 Amazon.co.jp が販売
        if not row["販売元"]:
            bb_text = buybox.get_text(" ", strip=True)
            if "Amazon.co.jp が販売" in bb_text or "この商品は、Amazon.co.jp が販売" in bb_text:
                row["販売元"] = "Amazon.co.jp"

    # 統一 Amazon.co.jp 名稱格式
    if row["販売元"] in ["Amazon", "Amazon.co.jp.", "アマゾンジャパン合同会社"]:
        row["販売元"] = "Amazon.co.jp"

    # 5. 商品仕様 (Bullet Points)
    bullets = []
    for li in soup.select("#feature-bullets ul li span.a-list-item"):
        txt = li.get_text(strip=True)
        if txt and not txt.startswith("›"):
            bullets.append(f"• {txt}")
    row["商品仕様"] = "\n".join(bullets)

    # 6. 画像1〜7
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
        row[f"画像{i+1}"] = images[i]

    return row

def main():
    if not os.path.exists("asins.txt"):
        print("asins.txt が見つかりません")
        return

    with open("asins.txt", "r", encoding="utf-8") as f:
        asins = [line.strip() for line in f if line.strip() and not line.startswith("#")]

    print(f"読み込んだASIN数: {len(asins)} 件")
    os.makedirs("data", exist_ok=True)
    today_str = datetime.now(JST).strftime("%Y-%m-%d")
    output_file = f"data/amazon_jp_{today_str}.csv"

    fieldnames = [
        "取得日時", "ASIN", "取得ステータス", "商品名", "価格",
        "カート状態", "販売元", "商品仕様",
        "画像1", "画像2", "画像3", "画像4", "画像5", "画像6", "画像7"
    ]

    session = create_jp_session()
    results = []
    for idx, asin in enumerate(asins, 1):
        print(f"[{idx}/{len(asins)}] {asin} を取得中 ...")
        html = get_html(session, asin)
        data = parse_product(asin, html)
        results.append(data)
        if idx < len(asins):
            time.sleep(random.uniform(3.0, 7.0))

    with open(output_file, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    print(f"完了！ {output_file} に保存しました")

if __name__ == "__main__":
    main()
