import hashlib
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

RSS_URL = "https://feed.smzdm.com/"
MODEL = "gemini-3.5-flash-lite"
RULE = "只保留明显的漏洞价、神价格、1折以下或极具性价比的数码/日用品羊毛，需要复杂凑单或常规小优惠一律回复IGNORE"
SEEN_FILE = "seen.json"

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
TG_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TG_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
TG_THREAD_ID = os.environ.get("TELEGRAM_THREAD_ID", "")


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_seen(seen_list):
    # 只保留最近 500 条已读记录，防止文件无限变大
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(seen_list[-500:], f, ensure_ascii=False, indent=2)


def fetch_rss():
    req = urllib.request.Request(
        RSS_URL,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.8",
            "Referer": "https://www.smzdm.com/",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def clean_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def call_gemini(prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as e:
        print(f"[Gemini Error] {e}")
        return ""


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    payload = {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "disable_web_page_preview": True,
    }
    if TG_THREAD_ID:
        payload["message_thread_id"] = int(TG_THREAD_ID)

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            print(f"[TG Error] {res}")


def main():
    seen = load_seen()
    seen_set = set(seen)

    xml_text = fetch_rss()
    root = ET.fromstring(xml_text)
    items = root.findall(".//item")[:10]
    print(f"[RSS] 解析到 {len(items)} 条")

    for item in items:
        title = clean_html(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        desc = clean_html(item.findtext("description"))[:300]

        item_id = hashlib.sha256((link or title).encode("utf-8")).hexdigest()[:16]
        if item_id in seen_set:
            continue

        prompt = (
            f"你是一个全网神价与羊毛筛选助手。请根据用户的筛选条件评估下面这条信息：\n"
            f"【筛选条件】：{RULE}\n"
            f"【信息标题】：{title}\n"
            f"【信息摘要】：{desc}\n\n"
            f"如果该信息不符合筛选条件、属于普通推广/水贴/无关内容，请只回复一个单词：IGNORE\n"
            f"如果符合条件，请用简短清晰的中文总结（包含：是什么福利/价格多少/核心亮点），不超过 100 字，不要废话。"
        )

        result = call_gemini(prompt)
        if not result:
            print(f"[Skip] AI 调用失败，下次重试: {title}")
            continue

        seen.append(item_id)
        seen_set.add(item_id)

        if result.upper().startswith("IGNORE"):
            print(f"[IGNORE] {title}")
            continue

        print(f"[HIT] {title}")
        msg = f"🔥 什么值得买高价值羊毛\n\n{title}\n{result}\n\n🔗 {link}"
        send_telegram(msg)

    save_seen(seen)


if __name__ == "__main__":
    main()
