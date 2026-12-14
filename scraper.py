import json
import os
import random
import re
import time
from datetime import datetime, timezone, timedelta
import gspread
from google.oauth2.service_account import Credentials
from bs4 import BeautifulSoup
from curl_cffi import requests

JST = timezone(timedelta(hours=9))

def connect_gsheet():
    creds_json = json.loads(os.environ["GOOGLE_CREDENTIALS"])
    sheet_id = os.environ["SHEET_ID"]
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = Credentials.from_service_account_info(creds_json, scopes=scopes)
    client = gspread.authorize(creds)
    return client.open_by_key(sheet_id)

def clean_text(val):
    if not val:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()

def get_html(asin):
    # 強制指定日文介面與日圓(JPY)貨幣
    url = f"https://www.amazon.co.jp/dp/{asin}?language=ja_JP&currency=JPY"
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ja-JP,ja;q=0.9",
        "Referer": "https://www.amazon.co.jp/",
        "Upgrade-Insecure-Requests": "1",
    }
    # 帶入日圓與日本語系 Cookie，避免美國伺服器 IP 觸發美元換算與隱藏購物車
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
    data = {
        "抓取時間": now_str,
        "ASIN": asin,
        "抓取狀態": "成功",
        "產品名稱": "",
        "價格": "",
        "購物車狀態": "無購物車 / 缺貨",
        "購物車賣家": "",
        "Bullet Points": "",
        "圖片1": "", "圖片2": "", "圖片3": "", "圖片4": "", "圖片5": "", "圖片6": "", "圖片7": ""
    }

    if html == "404":
        data["抓取狀態"] = "商品頁面不存在(404)"
        return data
    if not html:
        data["抓取狀態"] = "抓取失敗(觸發驗證碼)"
        return data

    soup = BeautifulSoup(html, "html.parser")

    # 1. 產品名稱
    title_el = soup.select_one("#productTitle")
    if title_el:
        data["產品名稱"] = title_el.get_text(strip=True)
    else:
        data["抓取狀態"] = "頁面結構異常"
        return data

    # 2. 價格 (精準鎖定主商品價格區塊，避開頁面下方推薦商品的 USD 價格)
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
            # 確保抓到的是日圓或有效數字，排除 USD 字樣
            if "USD" not in raw_price and "$" not in raw_price:
                digits = re.sub(r"[^\d]", "", raw_price)
                if digits:
                    data["價格"] = digits
                    break

    # 3. 購物車狀態 (多重條件判斷：加入購物車按鈕、立即購買按鈕、或右側 BuyBox)
    has_cart = (
        soup.select_one("#add-to-cart-button") is not None or
        soup.select_one("#buy-now-button") is not None or
        soup.select_one("#submit\\.add-to-cart") is not None or
        "カートに入れる" in html
    )
    if has_cart:
        data["購物車狀態"] = "有購物車"

    # 4. 搶到購物車的賣家 (Sold by / 販売元)
    seller_el = soup.select_one("#sellerProfileTriggerId") or soup.select_one("#merchant-info")
    if seller_el:
        seller_txt = seller_el.get_text(" ", strip=True)
        # 清理多餘字眼，只保留賣家名稱
        m_seller = re.search(r"販売元[:：]?\s*([^\s、。]+)", seller_txt)
        data["購物車賣家"] = m_seller.group(1) if m_seller else seller_txt
    else:
        for tr in soup.select("#tabular-buybox tr, .tabular-buybox-container tr, #desktop_qualifiedBuyBox tr"):
            row_txt = tr.get_text(" ", strip=True)
            if "販売元" in row_txt or "Sold by" in row_txt:
                val = tr.select_one(".tabular-buybox-text") or tr.select("td")[-1]
                if val:
                    data["購物車賣家"] = val.get_text(strip=True)
                    break

    # 若有購物車但賣家欄仍空白，檢查是否為 Amazon 官方直營
    if data["購物車狀態"] == "有購物車" and not data["購物車賣家"]:
        if "Amazon.co.jp が販売" in html or "この商品は、Amazon.co.jp が販売" in html:
            data["購物車賣家"] = "Amazon.co.jp"

    # 5. Bullet Points (五點描述)
    bullets = []
    for li in soup.select("#feature-bullets ul li span.a-list-item"):
        txt = li.get_text(strip=True)
        if txt and not txt.startswith("›"):
            bullets.append(txt)
    data["Bullet Points"] = "\n".join(bullets)

    # 6. 前 7 張高解析度圖片 (全面搜尋頁面內嵌 JSON 的 hiRes 與 large 網址)
    images = []
    # 方法 A：從網頁腳本中直接提取所有 hiRes 或 large 高畫質圖片網址
    hi_res_matches = re.findall(r'"hiRes"\s*:\s*"(https://[^"]+)"', html)
    for url in hi_res_matches:
        if url not in images:
            images.append(url)

    if len(images) < 7:
        large_matches = re.findall(r'"large"\s*:\s*"(https://[^"]+)"', html)
        for url in large_matches:
            if url not in images:
                images.append(url)

    # 方法 B：備用抓圖機制，從左側縮圖列表還原大圖網址
    if not images:
        for img in soup.select("#altImages img, #imageBlock img"):
            src = img.get("src", "") or img.get("data-old-hires", "")
            if "images-amazon.com/images/I/" in src and "play-icon" not in src and "transparent-pixel" not in src:
                clean_url = re.sub(r"\._.*?_\.", ".", src)
                if clean_url not in images:
                    images.append(clean_url)

    for i in range(min(7, len(images))):
        data[f"圖片{i+1}"] = images[i]

    return data

def compare_with_master(master_row, scraped):
    diffs = []
    if scraped["抓取狀態"] != "成功":
        diffs.append(f"系統狀態異常: {scraped['抓取狀態']}")
        return diffs

    m_title = clean_text(master_row.get("產品名稱"))
    if m_title and m_title != clean_text(scraped["產品名稱"]):
        diffs.append("產品名稱不符")

    m_price = re.sub(r"[^\d]", "", str(master_row.get("價格", "")))
    if m_price and m_price != scraped["價格"]:
        diffs.append(f"價格變動 (Master: {m_price} -> 目前: {scraped['價格']})")

    m_cart = clean_text(master_row.get("購物車狀態"))
    if m_cart and m_cart != clean_text(scraped["購物車狀態"]):
        diffs.append(f"購物車狀態異常 (Master: {m_cart} -> 目前: {scraped['購物車狀態']})")

    m_seller = clean_text(master_row.get("購物車賣家"))
    if m_seller and m_seller != clean_text(scraped["購物車賣家"]):
        diffs.append(f"購物車賣家變更 (Master: {m_seller} -> 目前: {scraped['購物車賣家']})")

    m_bp = clean_text(master_row.get("Bullet Points"))
    if m_bp and m_bp != clean_text(scraped["Bullet Points"]):
        diffs.append("Bullet Points 內容不符")

    def get_img_id(url):
        m = re.search(r"/images/I/([^.]+)", str(url))
        return m.group(1) if m else str(url).strip()

    for i in range(1, 8):
        col = f"圖片{i}"
        m_img = str(master_row.get(col, "")).strip()
        if m_img:
            if get_img_id(m_img) != get_img_id(scraped[col]):
                diffs.append(f"{col} 圖片不符")

    return diffs

def main():
    wb = connect_gsheet()
    master_ws = wb.worksheet("Master")
    log_ws = wb.worksheet("Daily_Log")
    alert_ws = wb.worksheet("Alert_Report")

    master_records = master_ws.get_all_records()
    if not master_records:
        print("Master 分頁沒有資料！")
        return

    headers = [
        "抓取時間", "ASIN", "比對結果", "異常明細", "抓取狀態",
        "產品名稱", "價格", "購物車狀態", "購物車賣家", "Bullet Points",
        "圖片1", "圖片2", "圖片3", "圖片4", "圖片5", "圖片6", "圖片7"
    ]

    if not log_ws.get_all_values():
        log_ws.append_row(headers)

    all_rows_to_log = []
    alert_rows = [["抓取時間", "ASIN", "異常項目總覽", "目前產品名稱", "目前價格", "目前購物車賣家"]]

    total = len(master_records)
    for idx, m_row in enumerate(master_records, 1):
        asin = str(m_row.get("ASIN", "")).strip()
        if not asin:
            continue

        print(f"[{idx}/{total}] 正在抓取並比對 {asin} ...")
        html = get_html(asin)
        scraped = parse_product(asin, html)
        diffs = compare_with_master(m_row, scraped)

        status_flag = "正常" if not diffs else "異常"
        diff_summary = "；".join(diffs) if diffs else "完全符合 Master"

        row_values = [
            scraped["抓取時間"], asin, status_flag, diff_summary, scraped["抓取狀態"],
            scraped["產品名稱"], scraped["價格"], scraped["購物車狀態"], scraped["購物車賣家"],
            scraped["Bullet Points"],
            scraped["圖片1"], scraped["圖片2"], scraped["圖片3"], scraped["圖片4"],
            scraped["圖片5"], scraped["圖片6"], scraped["圖片7"]
        ]
        all_rows_to_log.append(row_values)

        if diffs:
            alert_rows.append([
                scraped["抓取時間"], asin, diff_summary,
                scraped["產品名稱"], scraped["價格"], scraped["購物車賣家"]
            ])

        if idx < total:
            time.sleep(random.uniform(3.0, 7.0))

    if all_rows_to_log:
        log_ws.append_rows(all_rows_to_log, value_input_option="USER_ENTERED")

    alert_ws.clear()
    if len(alert_rows) == 1:
        alert_rows.append([datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S"), "-", "太棒了！今日所有商品皆完全符合 Master", "", "", ""])
    alert_ws.update(range_name="A1", values=alert_rows)

    print("全數抓取與比對完成！")

if __name__ == "__main__":
    main()

    print(f"完成！已儲存至 {output_file}")

if __name__ == "__main__":
    main()
