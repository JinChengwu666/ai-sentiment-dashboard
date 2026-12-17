#!/usr/bin/env python3
"""免費自動更新：抓 Google News RSS（免金鑰），以關鍵字規則評分，寫回 data.json。
不使用任何付費 API，不需要任何帳號或個人資訊。
規則評分品質低於人工/AI 判讀，定位是「有新消息先上看板」，深度判讀再人工修訂。
"""
import hashlib
import html
import json
import math
import re
import sys
import time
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
    # 台股熱門榜來源：台股供應鏈與熱門股新聞（入榜需近3天有提及）
    ("財報與資金流", "台股 AI 伺服器 鴻海 廣達 緯創 台達電 訂單 營收"),
    ("財報與資金流", "台股 半導體 聯發科 日月光 聯電 封測 訂單"),
    ("財報與資金流", "台股 熱門股 成交量 外資買超 漲停"),
    ("財報與資金流", "奇鋐 雙鴻 欣興 台光電 AI 散熱 PCB 營收"),
    ("其他", "AI 人工智慧 科技 產業 新聞"),
    # 重大地緣/宏觀事件：分類只是歸類，影響股市的重要性優先，不能漏
    ("重大政治人物與政策", "(伊朗 OR 以色列) (戰爭 OR 空襲 OR 開戰) (股市 OR 油價 OR 市場)"),
    ("重大政治人物與政策", "(烏克蘭 OR 俄羅斯) (戰爭 OR 停火 OR 制裁) 市場"),
    ("重大政治人物與政策", "(台海 OR 南海 OR 北韓) (開戰 OR 空襲 OR 入侵 OR 封鎖 OR 制裁 OR 衝突升級) (台股 OR 股市 OR 供應鏈 OR 航運)"),  # 例行軍演/試射/繞台不抓，只抓實質衝突
    ("重大政治人物與政策", "(原油 OR 油價) (封鎖 OR 制裁 OR 飆升 OR 暴跌) 市場"),
    ("財報與資金流", "(地震 OR 颱風) (工廠 OR 停工 OR 供應鏈中斷)"),
]
COMPANIES = ["輝達", "Anthropic", "OpenAI", "甲骨文", "博通",
             "微軟", "Meta", "Google", "亞馬遜", "CoreWeave", "Nscale", "美光", "SK海力士", "三星電子"]
# 台股熱門榜：只列台灣上市/上櫃公司（美光等外國公司排除）。
# 代號經證交所/櫃買中心公開資料核對（2026-12-17）；顯示名用新聞常用簡稱。
TW_STOCKS = {
    "台積電": "2330", "鴻海": "2317", "聯發科": "2454", "廣達": "2382", "緯創": "3231",
    "台達電": "2308", "日月光": "3711", "聯電": "2303", "華碩": "2357", "宏碁": "2353",
    "技嘉": "2376", "微星": "2377", "研華": "2395", "智邦": "2345", "奇鋐": "3017",
    "雙鴻": "3324", "健策": "3653", "世芯": "3661", "創意": "3443", "力積電": "6770",
    "南亞科": "2408", "華邦電": "2344", "群聯": "8299", "威剛": "3260", "光寶科": "2301",
    "仁寶": "2324", "英業達": "2356", "緯穎": "6669", "和碩": "4938", "台光電": "2383",
    "欣興": "3037", "南電": "8046", "景碩": "3189", "聯詠": "3034", "瑞昱": "2379",
    "矽力": "6415", "祥碩": "5269", "信驊": "5274", "譜瑞": "4966", "愛普": "6531",
    "力旺": "3529", "M31": "6643", "晶心科": "6533", "長榮": "2603", "陽明": "2609",
    "萬海": "2615", "台塑": "1301", "南亞": "1303", "台化": "1326", "中鋼": "2002",
    "富邦金": "2881", "國泰金": "2882", "中信金": "2891", "玉山金": "2884", "兆豐金": "2886",
    "第一金": "2892", "合庫金": "5880", "華南金": "2880", "元大金": "2885", "凱基金": "2883",
    "台新新光金": "2887", "永豐金": "2890", "統一": "1216", "統一超": "2912",
    "中華電": "2412", "台灣大": "3045", "遠傳": "4904", "台泥": "1101", "亞泥": "1102",
    "國巨": "2327", "華新科": "2492", "信昌電": "6173", "臻鼎": "4958", "台郡": "6269",
    "嘉聯益": "6153", "由田": "3455", "漢唐": "2404", "帆宣": "6196", "家登": "3680",
    "弘塑": "3131", "辛耘": "3583", "均華": "6640", "萬潤": "6187", "鈦昇": "8027",
    "雷虎": "8033", "漢翔": "2634", "中光電": "3718", "群創": "3481", "友達": "2409",
    "彩晶": "6116", "元太": "8069", "TPK": "3673", "GIS": "6456", "玉晶光": "3406",
    "大立光": "3008", "亞光": "3019", "今國光": "6209", "聯亞": "3081", "光環": "3234",
    "華星光": "4979", "波若威": "3163", "眾達": "4977", "啟碁": "6285", "中磊": "5388",
    "智易": "3596", "明泰": "3380", "正文": "4906", "合勤控": "3704", "神準": "3558",
    "訊舟": "3047",
}
# 新聞/官方全名與舊名 → 顯示名（偵測與統計時歸一）
TW_ALIASES = {
    "日月光投控": "日月光", "世芯-KY": "世芯", "矽力*-KY": "矽力", "矽力-KY": "矽力",
    "譜瑞-KY": "譜瑞", "臻鼎-KY": "臻鼎", "眾達-KY": "眾達", "眾達-ky": "眾達",
    "愛普*": "愛普", "國巨*": "國巨", "中光電投控": "中光電", "TPK-KY": "TPK",
    "宸鴻": "TPK", "GIS-KY": "GIS", "業成": "GIS", "台新金": "台新新光金",
    "新光金": "台新新光金",
}
# 與日常詞彙同名的公司：須同時出現股市語境詞才算提及，避免誤標
TW_AMBIGUOUS = {"創意", "光環", "正文", "統一", "南亞", "愛普", "神準", "陽明", "明泰"}
TW_CONTEXT = ["股", "營收", "財報", "訂單", "法說", "漲", "跌", "買超", "賣超",
              "目標價", "除息", "配息", "獲利", "EPS", "上市", "上櫃", "市值"]


def canonical_tw(name: str):
    """公司名歸一為台股顯示名；非台股回 None。"""
    if name in TW_STOCKS:
        return name
    return TW_ALIASES.get(name)


def detect_companies(text: str) -> list:
    """偵測事件涉及公司：外國公司 + 台股（長名優先並遮罩，避免統一超誤標統一）。"""
    found = [c for c in COMPANIES if c in text]
    masked = text
    names = sorted(list(TW_STOCKS) + list(TW_ALIASES), key=len, reverse=True)
    for name in names:
        if name not in masked:
            continue
        canon = canonical_tw(name)
        if canon in TW_AMBIGUOUS and not any(w in text for w in TW_CONTEXT):
            continue
        if canon not in found:
            found.append(canon)
        masked = masked.replace(name, "　" * len(name))
    return found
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


def _roc_date(s: str) -> str:
    """民國日期 1151216 → 2026-12-16；格式異常回原字串。"""
    s = str(s or "").strip()
    if len(s) == 7 and s.isdigit():
        return f"{int(s[:3]) + 1911}-{s[3:5]}-{s[5:]}"
    return s


def _fetch_json(url: str):
    last = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except Exception as exc:
            last = exc
            if attempt == 0:
                time.sleep(2)
    raise last


def fetch_tw_volume():
    """證交所/櫃買中心公開盤後成交量（免費免金鑰）。
    回 ({代號: {shares, value, date}}, {市場: 日期})；單一市場失敗就只用另一邊。"""
    want = set(TW_STOCKS.values())
    volume, dates = {}, {}
    try:  # 上市：證交所 STOCK_DAY_ALL（最新交易日全市場）
        rows = _fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
        for r in rows:
            if r.get("Code") in want:
                volume[r["Code"]] = {"shares": int(float(r.get("TradeVolume") or 0)),
                                     "value": int(float(r.get("TradeValue") or 0)),
                                     "date": _roc_date(r.get("Date"))}
                dates["上市"] = _roc_date(r.get("Date"))
    except Exception as exc:
        print(f"tw volume 上市失敗: {exc}", file=sys.stderr)
    try:  # 上櫃：櫃買中心每日收盤行情
        rows = _fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")
        for r in rows:
            code = r.get("SecuritiesCompanyCode")
            if code in want and code not in volume:
                volume[code] = {"shares": int(float(r.get("TradingShares") or 0)),
                                "value": int(float(r.get("TransactionAmount") or 0)),
                                "date": _roc_date(r.get("Date"))}
                dates["上櫃"] = _roc_date(r.get("Date"))
    except Exception as exc:
        print(f"tw volume 上櫃失敗: {exc}", file=sys.stderr)
    return volume, dates


def compute_tw_hot(events, today, volume):
    """台股熱門榜：近 3 天有新聞提及的台股公司才入榜。
    熱門分 = 100 × (0.45 新聞提及 + 0.25 多空強度 + 0.30 成交值)，
    各分項以入榜公司最大值正規化（成交值取 log 後 min-max，避免權值股碾壓）；
    無成交量資料時權重改為新聞 0.6 / 強度 0.4。
    提及件數含未判讀，平均分與強度只算已判讀（與看板統計口徑一致）。"""
    start = (today - timedelta(days=2)).isoformat()
    stats = {}
    for e in events:
        if e.get("date", "") < start:
            continue
        pending = "規則初評" in (e.get("rationale") or "")
        for raw in e.get("companies") or []:
            name = canonical_tw(raw)
            if not name:
                continue
            s = stats.setdefault(name, {"name": name, "code": TW_STOCKS[name],
                                        "n": 0, "judged_n": 0, "score_sum": 0.0, "abs_sum": 0.0})
            s["n"] += 1
            if not pending:
                s["judged_n"] += 1
                s["score_sum"] += e.get("score", 0)
                s["abs_sum"] += abs(e.get("score", 0))
    rows = list(stats.values())
    if not rows:
        return []
    max_n = max(r["n"] for r in rows)
    max_abs = max(r["abs_sum"] for r in rows) or 1.0
    logs = {}
    for r in rows:
        v = volume.get(r["code"])
        if v and v["value"] > 0:
            logs[r["name"]] = math.log10(v["value"])
    has_volume = bool(logs)
    lo = min(logs.values()) if logs else 0.0
    hi = max(logs.values()) if logs else 1.0
    for r in rows:
        news = r["n"] / max_n
        strength = r["abs_sum"] / max_abs
        if has_volume:
            vol = (logs[r["name"]] - lo) / (hi - lo) if r["name"] in logs and hi > lo else 0.0
            hot = 100 * (0.45 * news + 0.25 * strength + 0.30 * vol)
        else:
            vol = None
            hot = 100 * (0.6 * news + 0.4 * strength)
        avg_score = round(r["score_sum"] / r["judged_n"], 2) if r["judged_n"] else None
        label = "中性" if avg_score is None else (
            "利多" if avg_score > 0.3 else "利空" if avg_score < -0.3 else "中性")
        v = volume.get(r["code"]) or {}
        r.update({"avg_score": avg_score, "label": label, "hot": round(hot, 1),
                  "parts": {"news": round(news, 3), "strength": round(strength, 3),
                            "volume": None if vol is None else round(vol, 3)},
                  "volume_shares": v.get("shares"), "value_yi": (
                      round(v["value"] / 1e8, 1) if v.get("value") else None),
                  "abs_score": round(r.pop("abs_sum"), 2)})
        r.pop("score_sum"); r.pop("judged_n")
    rows.sort(key=lambda r: (-r["hot"], -r["n"], -r["abs_score"], r["name"]))
    return rows[:10]


def update_tw_hot(data: dict, now) -> None:
    """台股熱門榜約每小時更新一次（成交量為盤後資料，不需每 10 分鐘抓）。
    量抓不到：有舊榜就保留舊榜；沒有舊榜才先以新聞分數出榜並標示，下輪重試。"""
    last = data.get("tw_hot_updated_at", "")
    try:
        if (now - datetime.strptime(last, "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
                < timedelta(minutes=55)) and data.get("tw_hot", {}).get("items"):
            return
    except ValueError:
        pass
    volume, dates = fetch_tw_volume()
    if not volume and data.get("tw_hot", {}).get("items"):
        return  # 保留舊榜，不寫節流時間，下一輪重試
    today = now.date()
    items = compute_tw_hot(data.get("events", []), today, volume)
    if volume:
        date_txt = "、".join(f"{m} {d[5:].replace('-', '/')}" for m, d in sorted(dates.items()))
        source = f"近3天新聞提及、多空強度與成交值綜合排名；成交量為證交所/櫃買中心盤後資料（{date_txt}）。"
        data["tw_hot_updated_at"] = now.strftime("%Y-%m-%d %H:%M")
    else:
        source = "近3天新聞提及與多空強度排名；成交量資料暫缺，稍後自動補上。"
    data["tw_hot"] = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M"),
        "window_start": (today - timedelta(days=2)).isoformat(),
        "window_end": today.isoformat(),
        "volume_dates": dates,
        "source_label": source,
        "items": items,
    }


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
                "companies": detect_companies(text),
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
    # 既有事件補標台股公司（舊事件只標了少數公司，熱門榜需要完整提及）
    for e in data["events"]:
        detected = detect_companies(e.get("title", "") + " " + e.get("summary", ""))
        merged = list(e.get("companies") or [])
        for c in detected:
            if c not in merged:
                merged.append(c)
        e["companies"] = merged
    now = datetime.now(TAIPEI)
    update_market(data, now)
    update_tw_hot(data, now)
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
