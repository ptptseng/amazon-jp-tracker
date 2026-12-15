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
    session = requests.Session(impersonate="chrome124")
    session.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ja-JP,ja;q=0.9",
        "Referer": "https://www.amazon.co.jp/",
        "Upgrade-Insecure-Requests": "1",
    })
    session.cookies.set("i18n-prefs", "JPY", domain=".amazon.co.jp")
    session.cookies.set("lc-acbjp", "ja_JP", domain=".amazon.co.jp")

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
    for bad in container.select('[data-a-strike="true"], .a-text-price, .a-size-mini'):
        bad.decompose()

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
        "商品仕様1": "", "商品仕様2": "", "商品仕様3": "", "商品仕様4": "", "商品仕様5": "", "商品仕様6": "", "商品仕様7": "",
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

    # 2. 価格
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

# 4. 販売元（精準擷取「販売元」後方賣家名稱，過濾出荷元與重複文字）
    buybox = (
        soup.select_one("#desktop_qualifiedBuyBox") or
        soup.select_one("#qualifiedBuybox") or
        soup.select_one("#buybox") or
        soup.select_one("#rightCol")
    )
    if buybox:
        # 方法 A：新版 div 結構 (offer-display-feature-label / offer-display-feature-text)
        for feature in buybox.select(".offer-display-feature-label"):
            lbl_txt = feature.get_text(strip=True)
            if "販売元" in lbl_txt:
                parent = feature.find_parent()
                if parent:
                    val_el = parent.select_one(".offer-display-feature-text")
                    if val_el:
                        row["販売元"] = re.sub(r"\s+", " ", val_el.get_text(strip=True))
                        break

        # 方法 B：新版表格型 Buy Box (tabular-buybox)
        if not row["販売元"]:
            for tr in buybox.select(".tabular-buybox-container tr, #tabular-buybox tr, tr"):
                row_txt = tr.get_text(" ", strip=True)
                if "販売元" in row_txt and "出荷元" not in row_txt:
                    val_el = tr.select_one(".tabular-buybox-text") or (tr.select("td")[-1] if tr.select("td") else None)
                    if val_el:
                        seller_name = re.sub(r"\s+", " ", val_el.get_text(strip=True))
                        if seller_name and "販売元" not in seller_name:
                            row["販売元"] = seller_name
                            break

        # 方法 C：傳統連結或文字
        if not row["販売元"]:
            seller_el = buybox.select_one("#sellerProfileTriggerId") or buybox.select_one("#merchant-info")
            if seller_el:
                seller_txt = re.sub(r"\s+", " ", seller_el.get_text(" ", strip=True))
                m_seller = re.search(r"販売元[:：]?\s*([^\s、。/]+)", seller_txt)
                row["販売元"] = m_seller.group(1) if m_seller else seller_txt

    # 最後防線：清理任何殘留的「出荷元 / 販売元」前綴與重複字樣
    if row["販売元"]:
        if "販売元" in row["販売元"]:
            row["販売元"] = row["販売元"].split("販売元")[-1].strip(" ：:/ ")
        if "Amazon.co.jp" in row["販売元"]:
            row["販売元"] = "Amazon.co.jp"

    # 若確認「カートあり」且沒有抓到任何第三方賣家，判定為 Amazon.co.jp
    if row["カート状態"] == "カートあり" and not row["販売元"]:
        row["販売元"] = "Amazon.co.jp"

    # 5. 商品仕様（拆分成獨立的 1〜7 格）
    bullets = []
    for li in soup.select("#feature-bullets ul li span.a-list-item"):
        txt = re.sub(r"\s+", " ", li.get_text(strip=True))
        if txt and not txt.startswith("›"):
            bullets.append(txt)

    for i in range(min(7, len(bullets))):
        row[f"商品仕様{i+1}"] = bullets[i]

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
        "カート状態", "販売元",
        "商品仕様1", "商品仕様2", "商品仕様3", "商品仕様4", "商品仕様5", "商品仕様6", "商品仕様7",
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
