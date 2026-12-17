#!/usr/bin/env python3
"""免費自動更新：抓 Google News RSS（免金鑰），以關鍵字規則評分，寫回 data.json。
不使用任何付費 API，不需要任何帳號或個人資訊。
規則評分品質低於人工/AI 判讀，定位是「有新消息先上看板」，深度判讀再人工修訂。
"""
import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data.json"
TAIPEI = timezone(timedelta(hours=8))

QUERIES = [
    ("財報與資金流", "輝達 OR 台積電 OR 博通 OR 甲骨文 AI 財報 營收"),
    ("AI 資料中心建設", "AI 資料中心 建設 融資 電力"),
    ("各國金融體系", "Fed 升息 OR 日本央行 OR 信用利差 AI 債券"),
    ("重大政治人物與政策", "AI 晶片 出口管制 OR 川普 AI 政策 OR 半導體 關稅"),
    ("統計數據", "美國 CPI OR PPI OR 失業率 OR 非農就業 OR PCE OR GDP 數據公布"),
    # 指定追蹤來源
    ("財報與資金流", "CNN Markets AI stocks Nvidia"),
    ("財報與資金流", "Bloomberg Markets AI chips earnings"),
    ("財報與資金流", "華爾街日報 AI 半導體 市場"),
    ("重大政治人物與政策", "川普 Truth Social 社群 AI 晶片 關稅"),
    ("重大政治人物與政策", "政府公告 AI 半導體 政策 經濟部 國發會 白宮"),
    ("財報與資金流", "NOWnews 今日新聞 AI 半導體 台股"),
    ("其他", "AI 人工智慧 科技 產業 新聞"),
    # 重大地緣/宏觀事件：分類只是歸類，影響股市的重要性優先，不能漏
    ("重大政治人物與政策", "(伊朗 OR 以色列) (戰爭 OR 空襲 OR 開戰) (股市 OR 油價 OR 市場)"),
    ("重大政治人物與政策", "(烏克蘭 OR 俄羅斯) (戰爭 OR 停火 OR 制裁) 市場"),
    ("重大政治人物與政策", "(台海 OR 南海 OR 北韓) (開戰 OR 空襲 OR 入侵 OR 封鎖 OR 制裁 OR 衝突升級) (台股 OR 股市 OR 供應鏈 OR 航運)"),  # 例行軍演/試射/繞台不抓，只抓實質衝突
    ("重大政治人物與政策", "(原油 OR 油價) (封鎖 OR 制裁 OR 飆升 OR 暴跌) 市場"),
    ("財報與資金流", "(地震 OR 颱風) (工廠 OR 停工 OR 供應鏈中斷)"),
]
COMPANIES = ["輝達", "台積電", "Anthropic", "OpenAI", "甲骨文", "博通", "聯發科",
             "微軟", "Meta", "Google", "亞馬遜", "CoreWeave", "Nscale", "美光", "SK海力士", "三星電子"]
BULL = ["成長", "創高", "超預期", "放量", "擴產", "訂單", "獲利", "上調", "突破", "投資", "合作", "核准", "放寬", "停火", "和平協議"]
BEAR = ["下跌", "重挫", "賣超", "虧損", "延遲", "管制", "禁令", "升息", "利差", "違約", "下調", "缺貨", "調查", "警告", "泡沫", "戰爭", "開戰", "空襲", "入侵", "制裁", "封鎖", "衝突升級"]  # 飛彈試射/軍演/繞台屬例行動作，不計利空



CAT_RULES = [
    ("統計數據", ["CPI", "PPI", "失業", "非農", "PCE", "GDP", "零售銷售", "通膨數據", "物價指數"]),
    ("重大政治人物與政策", ["戰爭", "開戰", "空襲", "停火", "制裁", "封鎖", "飛彈", "核武", "伊朗", "以色列", "烏克蘭", "俄羅斯", "北韓", "台海", "南海", "原油", "油價", "軍演", "衝突升級"]),
    ("AI 資料中心建設", ["資料中心", "算力中心", "機房", "電力", "電網", "天然氣", "核電", "散熱", "伺服器園區"]),
    ("重大政治人物與政策", ["川普", "習近平", "出口管制", "關稅", "禁令", "政策", "政府", "經濟部", "國發會", "白宮", "參議員", "法案", "草案", "監管", "主權"]),
    ("各國金融體系", ["Fed", "聯準會", "央行", "升息", "降息", "殖利率", "公債", "匯率", "美元指數", "英鎊", "歐元", "日圓", "利差", "CDS"]),
    ("財報與資金流", ["財報", "營收", "獲利", "股價", "市值", "融資", "募資", "訂單", "擴產", "外資", "賣超", "買超", "目標價", "投資", "併購", "現金流"]),
]



MEDIA_SUFFIXES = ["CMoney投資網誌", "鉅亨網", "民視財經網", "中央社", "經濟日報", "工商時報",
                  "自由財經", "聯合新聞網", "中時新聞網", "ETtoday財經雲", "三立新聞網",
                  "TVBS新聞網", "東森財經新聞", "非凡新聞", "財訊", "今周刊", "商業周刊",
                  "天下雜誌", "數位時代", "科技新報", "INSIDE", "鉅亨", "Anue鉅亨"]

def clean_summary(text, source=""):
    text = re.sub(r"\s+", " ", html.unescape(text or "")).strip()
    for name in MEDIA_SUFFIXES + ([source] if source else []):
        if name and text.endswith(name):
            text = text[: -len(name)].rstrip(" -|｜·")
    return text

def classify(text: str, fallback: str) -> str:
    """依關鍵字歸類；「其他」只留真正不屬於前五類者。"""
    for cat, words in CAT_RULES:
        if any(w in text for w in words):
            return cat
    return fallback


def fetch_rss(query: str):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query + " when:5d", "hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return ET.fromstring(resp.read())


def score_text(text: str) -> float:
    score = 0.0
    for word in BULL:
        if word in text:
            score += 0.7
    for word in BEAR:
        if word in text:
            score -= 0.7
    return max(-4.0, min(4.0, round(score, 1)))


def clean_title(title: str) -> tuple[str, str]:
    # Google News 標題格式通常是「標題 - 媒體名」
    if " - " in title:
        head, _, source = title.rpartition(" - ")
        return head.strip(), source.strip()
    return title.strip(), "Google News"


AUTHORITY = {"CNN": 3, "Bloomberg": 3, "彭博": 3, "華爾街日報": 3, "WSJ": 3,
             "Reuters": 3, "路透": 3, "中央社": 2.5, "鉅亨": 2, "NOWnews": 1.5, "今日新聞": 1.5, "BBC": 2.5,
             "CNBC": 2.5, "FT": 2.5, "Nikkei": 2, "日經": 2}
KEY_EVENTS = ["財報", "營收", "管制", "禁令", "升息", "降息", "CPI", "PPI", "失業",
              "關稅", "融資", "違約", "訂單", "擴產", "停工", "政策", "公告", "Fed",
              "戰爭", "開戰", "空襲", "入侵", "停火", "制裁", "封鎖", "原油", "油價",
              "核武", "衝突升級", "伊朗", "航運中斷", "供應鏈中斷"]
# 地緣門檻：例行動作（多年反覆的飛彈試射、繞台軍演）不算重大衝擊，降權不靠前；
# 只有確實打起來或造成實質市場/供應鏈影響才高排名。
ROUTINE_GEO = ["飛彈試射", "試射", "繞台", "軍演", "飛彈"]
SUBSTANTIVE_GEO = ["開戰", "空襲", "入侵", "封鎖", "制裁", "衝突升級", "戰爭",
                   "油價飆", "航運中斷", "供應鏈中斷", "停工"]


def importance(e: dict, today) -> float:
    """重要性：影響分強度 + 涉及公司數 + 來源權威 + 關鍵事件詞 + 新近程度。"""
    v = abs(e.get("score", 0)) * 2 + len(e.get("companies", [])) * 1.5
    v += max([w for k, w in AUTHORITY.items() if k in e.get("source", "")], default=0.5)
    v += sum(1.2 for k in KEY_EVENTS if k in e.get("title", ""))
    title = e.get("title", "")
    if any(k in title for k in ROUTINE_GEO) and not any(k in title for k in SUBSTANTIVE_GEO):
        v -= 4.0  # 例行地緣動作降權，不擠掉真正影響股市的新聞
    try:
        age = (today - datetime.fromisoformat(e["date"]).date()).days
    except Exception:
        age = 7
    return v + max(0, 3 - age)  # 越新越重要


def similar(a: dict, b: dict) -> bool:
    """相似性高視為同一則新聞：標題字元 bigram 重疊高，或同公司+同關鍵事件詞。"""
    def grams(t):
        t = re.sub(r"\W+", "", t or "")
        return {t[i:i+2] for i in range(len(t) - 1)}
    ga, gb = grams(a.get("title")), grams(b.get("title"))
    if ga and gb and len(ga & gb) / min(len(ga), len(gb)) >= 0.45:
        return True
    shared_co = set(a.get("companies", [])) & set(b.get("companies", []))
    shared_kw = [k for k in KEY_EVENTS if k in a.get("title", "") and k in b.get("title", "")]
    return bool(shared_co and shared_kw and a.get("date") == b.get("date"))



def fetch_market(symbol: str):
    """Yahoo Finance 公開圖表資料（免金鑰）：近 5 日收盤序列 + 最新價。"""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?range=7d&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        result = json.load(resp)["chart"]["result"][0]
    closes = [c for c in result["indicators"]["quote"][0]["close"] if c]
    price = result["meta"]["regularMarketPrice"]
    series = closes[-5:]
    series[-1] = price
    return price, series


def update_market(data: dict, now) -> None:
    """金價與 USD/TWD 每小時更新一次（免費來源，失敗保留舊值）。"""
    last = data.get("market_updated_at", "")
    try:
        if (now - datetime.strptime(last, "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
                < timedelta(minutes=55)):
            return
    except ValueError:
        pass
    stamp = now.strftime("%Y-%m-%d %H:%M")
    for key, symbol, label, digits in (
            ("gold", "GC=F", "COMEX 黃金期貨", 1),
            ("fx", "TWD=X", "USD/TWD", 3)):
        try:
            price, series = fetch_market(symbol)
        except Exception:
            continue
        m = data["market"][key]
        m["value"] = round(price, digits)
        m["series"] = [round(v, digits) for v in series]
        m["change7d"] = round((series[-1] / series[0] - 1) * 100, 2)
        m["source_label"] = f"{label}；近五日走勢，每小時更新，資料截至 {stamp}（台北時間）。"
    data["market_updated_at"] = stamp


def main() -> int:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    existing = {e["id"] for e in data.get("events", [])}
    today = datetime.now(TAIPEI).date()
    cutoff = today - timedelta(days=4)
    added = 0
    candidates = []
    titles = {re.sub(r"\W+", "", e["title"])[:24] for e in data.get("events", [])}
    for category, query in QUERIES:
        try:
            root = fetch_rss(query)
        except Exception as exc:  # 抓不到就保留舊資料，不覆蓋
            print(f"skip {category}: {exc}", file=sys.stderr)
            continue
        for item in root.iter("item"):
            title_raw = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = item.findtext("pubDate")
            if not title_raw or not link or not pub:
                continue
            try:
                pub_dt = parsedate_to_datetime(pub).astimezone(TAIPEI)
                day = pub_dt.date()
            except Exception:
                continue
            if day < today - timedelta(days=1) or day > today:
                continue  # 只收最近兩天的新聞，避免舊聞灌爆看板
            title, source = clean_title(title_raw)
            eid = "rss-" + hashlib.sha1(link.encode()).hexdigest()[:12]
            if eid in existing or re.sub(r"\W+", "", title)[:24] in titles:
                continue
            text = title + " " + re.sub("<[^>]+>", "", item.findtext("description") or "")
            candidates.append({
                "id": eid,
                "date": day.isoformat(),
                "time": pub_dt.strftime("%H:%M"),
                "added_at": datetime.now(TAIPEI).strftime("%Y-%m-%d %H:%M"),
                "title": title,
                "summary": (re.sub(r"\s+", " ", html.unescape(re.sub("<[^>]+>", " ", item.findtext("description") or ""))).strip()[:140] or title),
                "rationale": "依標題關鍵字規則初評（影響分僅供參考），深度判讀請看來源原文。",
                "category": classify(text, category),
                "score": score_text(text),
                "companies": [c for c in COMPANIES if c in text],
                "source": source,
                "url": link,
            })
            existing.add(eid)
            titles.add(re.sub(r"\W+", "", title)[:24])
    # 依重要性挑選：每輪最多 12 件、每分類最多 3 件，重要的先留
    candidates.sort(key=lambda e: importance(e, today), reverse=True)
    per_cat = {}
    for e in candidates:
        if added >= 12 or per_cat.get(e["category"], 0) >= (1 if e["category"] == "其他" else 3):
            continue
        if any(similar(e, x) for x in data["events"]):
            continue  # 與既有新聞相似性高，剔除，留重要性高者
        data["events"].append(e)
        per_cat[e["category"]] = per_cat.get(e["category"], 0) + 1
        added += 1
    for e in data["events"]:
        if e["category"] == "其他":
            e["category"] = classify(e["title"] + " " + e.get("summary", ""), "其他")
    # 只保留近 5 天；總數上限 200 件，人工判讀全留，自動抓取依重要性補滿額度
    evts = [e for e in data["events"] if e["date"] >= cutoff.isoformat()]
    curated = [e for e in evts if not e["id"].startswith("rss-")]
    auto = []
    for e in sorted((e for e in evts if e["id"].startswith("rss-")),
                    key=lambda e: importance(e, today), reverse=True):
        if any(similar(e, x) for x in curated + auto):
            continue  # 相似性高只留重要性最高的一則
        auto.append(e)
    auto = auto[:max(0, 200 - len(curated))]
    data["events"] = sorted(curated + auto,
                            key=lambda e: (e["date"], e.get("added_at", "")), reverse=True)
    now = datetime.now(TAIPEI)
    update_market(data, now)
    data["updated_at"] = now.strftime("%Y-%m-%d %H:%M")
    data["range"] = {"start": cutoff.strftime("%Y/%m/%d"), "end": today.strftime("%Y/%m/%d")}
    for e in data["events"]:
        if e.get("summary"):
            e["summary"] = clean_summary(e["summary"], e.get("source", ""))
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"added {added}, total {len(data['events'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
