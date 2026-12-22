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
from concurrent.futures import ThreadPoolExecutor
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
    ("財報與資金流", "PTT 股票板 熱議 爆文 台股 新聞"),
    ("財報與資金流", "site:ptt.cc Stock 新聞 台股"),
    # 台股熱門榜來源：台股供應鏈與熱門股新聞（入榜需近3天有提及）
    ("財報與資金流", "台股 AI 伺服器 鴻海 廣達 緯創 台達電 訂單 營收"),
    ("財報與資金流", "台股 半導體 聯發科 日月光 聯電 封測 訂單"),
    ("財報與資金流", "台股 熱門股 成交量 外資買超 漲停"),
    ("財報與資金流", "台股 ETF 高股息 0050 00878 00919 配息 申購"),
    ("財報與資金流", "奇鋐 雙鴻 欣興 台光電 AI 散熱 PCB 營收"),
    ("其他", "AI 人工智慧 科技 產業 新聞"),
    # 重大地緣/宏觀事件：分類只是歸類，影響股市的重要性優先，不能漏
    ("重大政治人物與政策", "(伊朗 OR 以色列) (戰爭 OR 空襲 OR 開戰) (股市 OR 油價 OR 市場)"),
    ("重大政治人物與政策", "(烏克蘭 OR 俄羅斯) (戰爭 OR 停火 OR 制裁) 市場"),
    ("重大政治人物與政策", "(台海 OR 南海 OR 北韓) (開戰 OR 空襲 OR 入侵 OR 封鎖 OR 制裁 OR 衝突升級) (台股 OR 股市 OR 供應鏈 OR 航運)"),  # 例行軍演/試射/繞台不抓，只抓實質衝突
    ("重大政治人物與政策", "(原油 OR 油價) (封鎖 OR 制裁 OR 飆升 OR 暴跌) 市場"),
    ("財報與資金流", "(地震 OR 颱風) (工廠 OR 停工 OR 供應鏈中斷)"),
    # 台灣國內政策/金融決策：央行、國安基金、立院財委會、財金部會，影響台股不能漏
    ("各國金融體系", "台灣 央行 理監事 利率 決策 升息 降息 重貼現率"),
    ("各國金融體系", "國安基金 護盤 規模 台股"),
    ("重大政治人物與政策", "立法院 財委會 公聽會 財政 金融 政策"),
    ("重大政治人物與政策", "財政部長 OR 金管會 政策 台股 金融"),
    ("重大政治人物與政策", "美國 財長 晶片 出口 中國 低階晶片"),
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

# 熱門 ETF（顯示名用新聞常用名；代號與別名供提及偵測）
TW_ETFS = {
    "元大台灣50": "0050", "元大高股息": "0056", "國泰永續高股息": "00878",
    "群益台灣精選高息": "00919", "復華台灣科技優息": "00929", "元大台灣價值高息": "00940",
    "富邦台50": "006208", "元大台灣高息低波": "00713", "凱基優選高股息30": "00915",
    "大華優利高填息30": "00918", "國泰台灣5G+": "00881", "野村臺灣新科技50": "00935",
    "中信上游半導體": "00941", "台新臺灣IC設計": "00947", "凱基台灣AI50": "00952",
    "主動野村臺灣優選": "00980A",
}
TW_ALL = {**TW_STOCKS, **TW_ETFS}

# 新聞/官方全名與舊名 → 顯示名（偵測與統計時歸一）
TW_ALIASES = {
    "日月光投控": "日月光", "世芯-KY": "世芯", "矽力*-KY": "矽力", "矽力-KY": "矽力",
    "譜瑞-KY": "譜瑞", "臻鼎-KY": "臻鼎", "眾達-KY": "眾達", "眾達-ky": "眾達",
    "愛普*": "愛普", "國巨*": "國巨", "中光電投控": "中光電", "TPK-KY": "TPK",
    "宸鴻": "TPK", "GIS-KY": "GIS", "業成": "GIS", "台新金": "台新新光金",
    "新光金": "台新新光金",
    "0050": "元大台灣50", "0056": "元大高股息", "00878": "國泰永續高股息",
    "00919": "群益台灣精選高息", "00929": "復華台灣科技優息", "00940": "元大台灣價值高息",
    "006208": "富邦台50", "00713": "元大台灣高息低波", "00915": "凱基優選高股息30",
    "00918": "大華優利高填息30", "00881": "國泰台灣5G+", "00935": "野村臺灣新科技50",
    "00941": "中信上游半導體", "00947": "台新臺灣IC設計", "00952": "凱基台灣AI50",
    "00980A": "主動野村臺灣優選", "台灣50": "元大台灣50", "高股息ETF": "元大高股息",
}
# 與日常詞彙同名的公司：須同時出現股市語境詞才算提及，避免誤標
TW_AMBIGUOUS = {"創意", "光環", "正文", "統一", "南亞", "愛普", "神準", "陽明", "明泰"}
TW_CONTEXT = ["股", "營收", "財報", "訂單", "法說", "漲", "跌", "買超", "賣超",
              "目標價", "除息", "配息", "獲利", "EPS", "上市", "上櫃", "市值"]


def canonical_tw(name: str):
    """公司名歸一為台股顯示名；非台股回 None。"""
    if name in TW_ALL:
        return name
    return TW_ALIASES.get(name)


def detect_companies(text: str) -> list:
    """偵測事件涉及公司：外國公司 + 台股（長名優先並遮罩，避免統一超誤標統一）。"""
    found = [c for c in COMPANIES if c in text]
    masked = text
    names = sorted(list(TW_ALL) + list(TW_ALIASES), key=len, reverse=True)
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
BULL = ["成長", "創高", "超預期", "放量", "擴產", "訂單", "獲利", "上調", "突破", "投資", "合作", "核准", "放寬", "停火", "和平協議", "護盤"]
BEAR = ["下跌", "重挫", "賣超", "虧損", "延遲", "管制", "禁令", "升息", "利差", "違約", "下調", "缺貨", "調查", "警告", "泡沫", "戰爭", "開戰", "空襲", "入侵", "制裁", "封鎖", "衝突升級"]  # 飛彈試射/軍演/繞台屬例行動作，不計利空



CAT_RULES = [
    ("統計數據", ["CPI", "PPI", "失業", "非農", "PCE", "GDP", "零售銷售", "通膨數據", "物價指數"]),
    ("重大政治人物與政策", ["戰爭", "開戰", "空襲", "停火", "制裁", "封鎖", "飛彈", "核武", "伊朗", "以色列", "烏克蘭", "俄羅斯", "北韓", "台海", "南海", "原油", "油價", "軍演", "衝突升級"]),
    ("AI 資料中心建設", ["資料中心", "算力中心", "機房", "電力", "電網", "天然氣", "核電", "散熱", "伺服器園區"]),
    # 台灣金融決策歸金融體系（須在泛用「政策」規則前，否則央行政策會被攔去政治政策）
    ("各國金融體系", ["央行", "理監事", "國安基金", "護盤", "金管會"]),
    ("重大政治人物與政策", ["川普", "習近平", "出口管制", "關稅", "禁令", "政策", "政府", "經濟部", "國發會", "白宮", "參議員", "法案", "草案", "監管", "主權", "財委會", "公聽會", "財政部長", "財長", "晶片出口"]),
    ("各國金融體系", ["Fed", "聯準會", "升息", "降息", "殖利率", "公債", "匯率", "美元指數", "英鎊", "歐元", "日圓", "利差", "CDS"]),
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
              "核武", "衝突升級", "伊朗", "航運中斷", "供應鏈中斷",
              "國安基金", "護盤", "理監事", "財委會", "公聽會", "財政部長",
              "財長", "金管會", "晶片出口"]
# 地緣門檻：例行動作（多年反覆的飛彈試射、繞台軍演）不算重大衝擊，降權不靠前；
# 只有確實打起來或造成實質市場/供應鏈影響才高排名。
ROUTINE_GEO = ["飛彈試射", "試射", "繞台", "軍演", "飛彈"]
SUBSTANTIVE_GEO = ["開戰", "空襲", "入侵", "封鎖", "制裁", "衝突升級", "戰爭",
                   "油價飆", "航運中斷", "供應鏈中斷", "停工"]


def importance(e: dict, today) -> float:
    """重要性：影響分強度 + 涉及公司數 + 來源權威 + 關鍵事件詞 + 新近程度。"""
    v = abs(e.get("score", 0)) * 2 + len(e.get("companies", [])) * 1.5
    # 與股市/科技無關（無公司、無市場關鍵詞）大幅降權，不進榜
    _t = e.get("title", "") + e.get("summary", "")
    _mkt = ["股","台積電","輝達","AI","晶片","半導體","市場","央行","利率","關稅","制裁","油價","原油","供應鏈","財報","營收","Fed","通膨","就業","GDP","出口","訂單","投資","融資","ETF","指數","匯率","金價","科技"]
    if not e.get("companies") and not any(k in _t for k in _mkt):
        v -= 6.0
    # 投資策略/教學/選股文不是新聞事件，降權不進榜
    # 必須對台股有影響：台股/台灣/台積電/供應鏈/美股科技權值/Fed/關稅晶片等才保留
    _tw = ["台股","台灣","台積電","聯發科","鴻海","台達電","供應鏈","輝達","NVIDIA","博通","美光","AMD","英特爾","蘋果","微軟","谷歌","亞馬遜","Meta","OpenAI","Anthropic","聯準會","Fed升息","Fed降息","Fed利率","關稅","晶片","半導體","AI","資料中心","央行","國安基金","外資","加權指數","費半","那斯達克","標普"]
    if not any(k in _t for k in _tw):
        v -= 5.0
    # 地方AI應用/獲獎、單純油價漲跌（無封鎖斷供）降權
    if any(k in _t for k in ["警政","獲創新獎","地方新聞","智慧城市獎","布蘭特原油站上","原油站上","油價上漲","油價下跌"]):
        v -= 6.0
    # 外匯/物流等與台股無關主題降權
    if any(k in _t for k in ["加元","澳元","紐元","英鎊","歐元走勢","日圓走勢","FedEx","聯邦快遞","物流基建","航空簽署"]):
        v -= 6.0
    # 懸疑式「恐」字標題（恐有/恐將/恐破）降權，事實型新聞保留
    if any(k in e.get("title","") for k in ["恐有","恐將","恐破","恐引發","恐衝擊","恐重演"]):
        v -= 4.0
    # 無名專家/分析師預測文降權；具名大咖（川普、華許、黃仁勳等）保留
    if any(k in _t for k in ["專家：","專家指出","分析師認為","分析師指出","專家警告","專家預測"]) and not any(k in _t for k in ["川普","華許","黃仁勳","鮑爾","貝森特","馬斯克","蘇姿丰","魏哲家","劉德音","張忠謀"]):
        v -= 6.0
    if any(k in _t for k in ["選股","存股","持股篩選","投資策略","理財","ETF怎麼選","該買嗎","值得買","懶人包","教學","換股","配息","除息","成分股調整"]):
        v -= 6.0
    v += max([w for k, w in AUTHORITY.items() if k in e.get("source", "")], default=0.5)
    v += sum(1.2 for k in KEY_EVENTS if k in e.get("title", ""))
    title = e.get("title", "")
    if any(k in title for k in ROUTINE_GEO) and not any(k in title for k in SUBSTANTIVE_GEO):
        v -= 4.0  # 例行地緣動作降權，不擠掉真正影響股市的新聞
    push = str(e.get("ptt_push", ""))
    if push == "爆":
        v += 20.0  # PTT 爆文必抓：推文破百，熱度最高優先進榜
    elif push.isdigit():
        v += min(int(push), 99) / 20.0  # 推文數加分，上限約 +5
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
    na, nb = norm_title(a.get("title")), norm_title(b.get("title"))
    if len(na) >= 8 and len(nb) >= 8 and (na in nb or nb in na):
        return True  # 簡化標題被原始標題包含，視為同一則
    if ga and gb and len(ga & gb) / min(len(ga), len(gb)) >= 0.45:
        return True
    shared_co = set(a.get("companies", [])) & set(b.get("companies", []))
    shared_kw = [k for k in KEY_EVENTS if k in a.get("title", "") and k in b.get("title", "")]
    return bool(shared_co and shared_kw and a.get("date") == b.get("date"))



def norm_title(t: str) -> str:
    return re.sub(r"\W+", "", t or "")


def title_key(t: str) -> str:
    return norm_title(t)[:24]


def similar_removed(e: dict, removed_titles: list) -> bool:
    """與已被清理移除的標題高度相似（門檻較高，避免擋掉新角度）視為同批重複。"""
    def grams(t):
        t = norm_title(t)
        return {t[i:i+2] for i in range(len(t) - 1)}
    ge = grams(e.get("title"))
    if not ge:
        return False
    for t in removed_titles:
        gt = grams(t)
        if gt and len(ge & gt) / min(len(ge), len(gt)) >= 0.6:
            return True
    return False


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


def _num(v):
    """盤後欄位轉 float；'--'/空值回 None。"""
    try:
        return float(str(v).replace(",", "").replace("+", "").strip())
    except (TypeError, ValueError):
        return None


# 證交所產業別代碼 → 名稱（上市公司產業分類公開資料 t187ap03_L / 上櫃 mopsfin_t187ap03_O）
TW_INDUSTRY = {
    "01": "水泥", "02": "食品", "03": "塑膠", "04": "紡織纖維", "05": "電機機械",
    "06": "電器電纜", "07": "化學生技醫療", "08": "玻璃陶瓷", "09": "造紙",
    "10": "鋼鐵", "11": "橡膠", "12": "汽車", "13": "電子", "14": "建材營造",
    "15": "航運", "16": "觀光餐旅", "17": "金融保險", "18": "貿易百貨",
    "19": "綜合", "20": "其他", "21": "化學", "22": "生技醫療", "23": "油電燃氣",
    "24": "半導體", "25": "電腦及週邊設備", "26": "光電", "27": "通信網路",
    "28": "電子零組件", "29": "電子通路", "30": "資訊服務", "31": "其他電子",
    "32": "文化創意", "33": "農業科技", "34": "電子商務", "35": "綠能環保",
    "36": "數位雲端", "37": "運動休閒", "38": "居家生活", "91": "存託憑證",
}


def fetch_tw_industry(markets=("上市", "上櫃")):
    """上市/上櫃公司產業別對照 {代號: 產業名}（公開資料，只取產業欄位）。
    任一市場失敗就少那邊，不影響成交金額榜本身。"""
    def listed():
        out = {}
        for r in _fetch_json("https://openapi.twse.com.tw/v1/opendata/t187ap03_L"):
            name = TW_INDUSTRY.get(str(r.get("產業別", "")).strip())
            if r.get("公司代號") and name:
                out[r["公司代號"]] = name
        return out

    def otc():
        out = {}
        for r in _fetch_json("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"):
            name = TW_INDUSTRY.get(str(r.get("SecuritiesIndustryCode", "")).strip())
            code = r.get("SecuritiesCompanyCode")
            if code and name:
                out[code] = name
        return out

    jobs = {"上市": listed, "上櫃": otc}
    industry = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {m: pool.submit(jobs[m]) for m in markets if m in jobs}
        for m, fut in futures.items():
            try:
                for code, name in fut.result().items():
                    industry.setdefault(code, name)
            except Exception as exc:
                print(f"tw industry {m}失敗: {exc}", file=sys.stderr)
    return industry


def _turnover_item(code, name, value, close, change, market, shares=None):
    chg_pct = None
    if close is not None and change is not None and close - change > 0:
        chg_pct = round(change / (close - change) * 100, 2)
    return {"code": code, "name": name, "market": market,
            # 台股 ETF 代號以 00 開頭（0050、00631L、00400A 等），照實列並標示
            "is_etf": code.startswith("00"),
            "value_yi": round(value / 1e8, 1), "close": close,
            "change": change, "chg_pct": chg_pct,
            "volume_lots": round(shares / 1000) if shares else None,
            "industry": "ETF" if code.startswith("00") else None}


def fetch_tw_turnover():
    """台股成交金額前10大：證交所/櫃買中心公開盤後資料（免費免金鑰）。
    上市優先 MI_INDEX 當日盤後（公開資料 STOCK_DAY_ALL 常晚一天，僅作備援），
    上櫃用櫃買中心公開資料；同交易日才合併排序，日期不一致時只用上市，
    避免不同日期混排失真。
    回 (items, source_label)；兩邊都抓不到回 ([], "")。"""
    listed, otc, dates = [], [], {}

    def fetch_listed():
        # STOCK_DAY_ALL 公開資料常晚一個交易日（2026-12-17 晚仍是 12/16），
        # 改優先用 MI_INDEX 每日收盤行情（與資金輪動同源，當日盤後即有）：
        # 由今天往回探 7 天，第一個有資料的交易日即最新盤後；抓不到再退回公開資料。
        today = datetime.now(TAIPEI).date()
        for back in range(7):
            day = today - timedelta(days=back)
            try:
                resp = _fetch_json(
                    "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
                    f"?date={day:%Y%m%d}&type=ALLBUT0999&response=json")
            except Exception:
                continue
            for table in resp.get("tables", []) if isinstance(resp, dict) else []:
                if "每日收盤行情" not in (table.get("title") or ""):
                    continue
                items = []
                for r in table.get("data", []):
                    # 欄位：代號,名稱,成交股數,成交筆數,成交金額,開,高,低,收盤,漲跌(+/-),漲跌價差,...
                    value = _num(r[4]) if len(r) > 10 else None
                    if not r or not r[0] or not value:
                        continue
                    diff = _num(r[10])
                    if diff is not None and "-" in str(r[9]):
                        diff = -diff
                    items.append(_turnover_item(
                        r[0].strip(), r[1].strip(), value, _num(r[8]), diff,
                        "上市", _num(r[2])))
                if items:
                    return items, day.isoformat()
        rows = _fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
        items, date = [], ""
        for r in rows:
            value = _num(r.get("TradeValue"))
            if not r.get("Code") or not value:
                continue
            date = _roc_date(r.get("Date"))
            items.append(_turnover_item(r["Code"], r.get("Name", ""), value,
                                        _num(r.get("ClosingPrice")),
                                        _num(r.get("Change")), "上市",
                                        _num(r.get("TradeVolume"))))
        return items, date

    def fetch_otc():
        rows = _fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")
        items, date = [], ""
        for r in rows:
            value = _num(r.get("TransactionAmount"))
            code = r.get("SecuritiesCompanyCode")
            if not code or not value:
                continue
            date = _roc_date(r.get("Date"))
            items.append(_turnover_item(code, r.get("CompanyName", ""), value,
                                        _num(r.get("Close")), _num(r.get("Change")), "上櫃",
                                        _num(r.get("TradingShares"))))
        return items, date

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {"上市": pool.submit(fetch_listed), "上櫃": pool.submit(fetch_otc)}
        for market, fut in futures.items():
            try:
                items, date = fut.result()
                if market == "上市":
                    listed = items
                else:
                    otc = items
                if date:
                    dates[market] = date
            except Exception as exc:
                print(f"tw turnover {market}失敗: {exc}", file=sys.stderr)
    if listed and otc and dates.get("上市") == dates.get("上櫃"):
        pool, scope = listed + otc, "上市＋上櫃"
        date_txt = dates["上市"][5:].replace("-", "/")
    elif listed:
        pool, scope = listed, "上市"
        date_txt = dates["上市"][5:].replace("-", "/")
    elif otc:
        pool, scope = otc, "上櫃"
        date_txt = dates["上櫃"][5:].replace("-", "/")
    else:
        return [], ""
    items = sorted(pool, key=lambda x: -x["value_yi"])[:10]
    industry = fetch_tw_industry(tuple({x["market"] for x in items}))
    for x in items:
        if not x["is_etf"]:
            x["industry"] = industry.get(x["code"])
    source = (f"{date_txt} 盤後成交金額排名（{scope}，含ETF）；"
              "資料來源：證交所/櫃買中心公開盤後資料。")
    return items, source


def update_tw_turnover(data: dict, now) -> None:
    """台股成交金額前10約每小時更新一次（盤後資料，不需每 10 分鐘抓）。
    抓不到保留舊榜、不寫節流時間，下一輪重試。"""
    last = data.get("tw_turnover_updated_at", "")
    try:
        if (now - datetime.strptime(last, "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
                < timedelta(minutes=55)) and data.get("tw_turnover_top10", {}).get("items"):
            return
    except ValueError:
        pass
    items, source = fetch_tw_turnover()
    if not items:
        return  # 保留舊榜，下一輪重試
    data["tw_turnover_top10"] = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M"),
        "source_label": source,
        "items": items,
    }
    data["tw_turnover_updated_at"] = now.strftime("%Y-%m-%d %H:%M")
    data.pop("tw_hot", None)  # 舊熱門榜欄位退場，避免前端/晨報誤讀舊資料
    data.pop("tw_hot_updated_at", None)


# --- 台股資金輪動（證交所類股成交量值，免費免金鑰）---
# BFIAMU 各類指數日成交量值：分類指數名稱/成交股數/成交金額/成交筆數/漲跌指數(點)
# MI_INDEX type=IND：各類指數收盤漲跌百分比。排除彙總類（電子類含電子次類股、
# 化學生技醫療含化學+生技醫療），避免占比重複計算；其餘 32 類股占比合計約 100%。
SECTOR_SKIP = {"電子類指數", "化學生技醫療類指數"}
SECTOR_SHORT = {"電腦及週邊設備": "電腦週邊", "航運業": "航運", "紡織纖維": "紡織",
                "電機機械": "電機"}


def _sector_name(raw: str) -> str:
    name = raw.strip().removesuffix("類指數")
    return SECTOR_SHORT.get(name, name)


def fetch_sector_day(day) -> dict:
    """抓單一交易日類股成交金額與指數漲跌%；非交易日/抓不到回 {}。"""
    stamp = day.strftime("%Y%m%d")
    vol = _fetch_json("https://www.twse.com.tw/rwd/zh/afterTrading/BFIAMU"
                      f"?date={stamp}&response=json")
    if vol.get("stat") != "OK" or not vol.get("data"):
        return {}
    values = {}
    for row in vol["data"]:
        raw = row[0].strip()
        if raw in SECTOR_SKIP:
            continue
        try:
            values[_sector_name(raw)] = int(row[2].replace(",", ""))
        except (ValueError, IndexError):
            continue
    if not values:
        return {}
    chg = {}
    try:
        idx = _fetch_json("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
                          f"?date={stamp}&type=IND&response=json")
        for table in idx.get("tables", []):
            if "價格指數(臺灣證券交易所)" not in (table.get("title") or ""):
                continue
            for row in table.get("data", []):
                raw = row[0].strip()
                if raw in SECTOR_SKIP:
                    continue
                try:
                    chg[_sector_name(raw)] = float(row[4].replace(",", ""))
                except (ValueError, IndexError):
                    continue
    except Exception as exc:
        print(f"sector chg {stamp} 失敗: {exc}", file=sys.stderr)
    total = sum(values.values())
    return {"date": day.isoformat(),
            "shares": {k: round(v / total * 100, 3) for k, v in values.items()},
            "values_yi": {k: round(v / 1e8, 1) for k, v in values.items()},
            "chg": chg}


def update_sector_rotation(data: dict, now) -> None:
    """台股資金輪動約每小時更新：保留近 6 個交易日類股成交占比，
    今日占比 vs 前 5 日平均占比，差值（百分點）正=資金流入、負=流出。
    歷史存 data.json 累積（只存占比，欄位精簡）；缺的日期往回補抓，
    抓不到保留舊資料不覆蓋。"""
    last = data.get("sector_rotation_updated_at", "")
    try:
        if (now - datetime.strptime(last, "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
                < timedelta(minutes=55)) and data.get("sector_rotation", {}).get("items"):
            return
    except ValueError:
        pass
    old = data.get("sector_rotation") or {}
    history = {h["date"]: h for h in old.get("history", []) if h.get("shares")}
    # 往回探 14 天補新交易日（今日盤後未出就用最近交易日）。
    # 注意：history 已滿 6 天也要探，否則日期永遠停在舊的最新日；
    # 由新往舊探，碰到已在 history 的日期代表更新的日期都查過了，可停。
    latest = {}
    for offset in range(14):
        day = now.date() - timedelta(days=offset)
        if day.isoformat() in history:
            if len(history) >= 6:
                break
            continue
        try:
            got = fetch_sector_day(day)
        except Exception as exc:
            print(f"sector {day} 失敗: {exc}", file=sys.stderr)
            got = {}
        if got:
            history[got["date"]] = {"date": got["date"], "shares": got["shares"]}
            if not latest or got["date"] > latest["date"]:
                latest = got
    if not history:
        return  # 完全抓不到，保留舊資料（或維持無此區塊）
    dates = sorted(history)[-6:]
    history = {d: history[d] for d in dates}
    today_date = dates[-1]
    # 最新日完整資料（成交金額/漲跌%）：本次有抓到就用，否則沿用舊 items 對應值
    if latest.get("date") != today_date:
        try:
            latest = fetch_sector_day(datetime.fromisoformat(today_date).date())
        except Exception:
            latest = {}
    prev_dates = dates[:-1]
    items = []
    for name, share in history[today_date]["shares"].items():
        prev = [history[d]["shares"][name] for d in prev_dates
                if name in history[d]["shares"]]
        avg_share = round(sum(prev) / len(prev), 3) if prev else share
        items.append({
            "name": name, "share": round(share, 2), "avg_share": round(avg_share, 2),
            "delta_pp": round(share - avg_share, 2),
            "value_yi": (latest.get("values_yi") or {}).get(name),
            "chg_pct": (latest.get("chg") or {}).get(name),
        })
    items.sort(key=lambda x: -x["delta_pp"])
    inflow = [x["name"] for x in items if x["delta_pp"] > 0.05][:3]
    outflow = [x["name"] for x in reversed(items) if x["delta_pp"] < -0.05][:3]
    if inflow and outflow:
        verdict = (f"資金由{'、'.join(outflow)}流出，轉向{'、'.join(inflow)}；"
                   f"{inflow[0]}成交占比升至 {items[0]['share']}%，"
                   f"較前{len(prev_dates)}日平均增加 {items[0]['delta_pp']} 個百分點。")
    elif inflow:
        verdict = f"資金集中流入{'、'.join(inflow)}，其餘類股占比變化不大。"
    else:
        verdict = "各類股成交占比變化不大，資金輪動不明顯。"
    data["sector_rotation"] = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M"),
        "date": today_date,
        "prev_days": len(prev_dates),
        "history": [history[d] for d in dates],
        "items": items,
        "verdict": verdict,
        "source_label": (f"證交所類股成交量值（{today_date[5:].replace('-', '/')} 盤後）；"
                         f"占比變化＝今日成交占比減前{len(prev_dates)}個交易日平均占比，"
                         "正值為資金流入、負值為流出。"),
    }
    data["sector_rotation_updated_at"] = now.strftime("%Y-%m-%d %H:%M")


# --- PTT 股票板 [新聞] 來源（公開頁、免登入；抓不到就跳過，不影響其他來源）---
PTT_MEDIA = {"cna.com.tw": "中央社", "udn.com": "聯合新聞網", "ltn.com.tw": "自由財經",
             "chinatimes.com": "中時新聞網", "ettoday.net": "ETtoday財經雲",
             "nownews.com": "NOWnews", "cnyes.com": "鉅亨網", "moneydj.com": "MoneyDJ",
             "ctee.com.tw": "工商時報", "money.udn.com": "經濟日報", "tvbs.com.tw": "TVBS新聞網",
             "setn.com": "三立新聞網", "ftvnews.com.tw": "民視財經網", "ebc.net.tw": "東森財經新聞",
             "yahoo.com": "Yahoo股市", "businesstoday.com.tw": "今周刊", "wealth.com.tw": "財訊",
             "cw.com.tw": "天下雜誌", "bnext.com.tw": "數位時代", "technews.tw": "科技新報",
             "reuters.com": "Reuters", "bloomberg.com": "Bloomberg", "wsj.com": "華爾街日報",
             "cnbc.com": "CNBC", "cnn.com": "CNN", "nikkei.com": "Nikkei"}


def _ptt_get(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
        "Accept-Language": "zh-TW,zh;q=0.9", "Cookie": "over18=1"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", "ignore")


def parse_ptt_index(page_html: str) -> tuple:
    """解析 PTT 看板列表頁：回 ([{title,url,date}], 上一頁URL或None)。只取 [新聞] 開頭。"""
    posts = []
    for block in re.split(r'<div class="r-ent">', page_html)[1:]:
        m = re.search(r'<div class="title">\s*<a href="([^"]+)">([^<]+)</a>', block)
        if not m:
            continue
        title = html.unescape(m.group(2)).strip()
        if not title.startswith("[新聞]"):
            continue
        d = re.search(r'<div class="date">([^<]+)</div>', block)
        n = re.search(r'<div class="nrec">.*?<span[^>]*>([^<]+)</span>', block, re.S)
        push = n.group(1).strip() if n else ""
        posts.append({"title": title[len("[新聞]"):].strip(),
                      "url": urllib.parse.urljoin("https://www.ptt.cc", m.group(1)),
                      "date": d.group(1).strip() if d else "",
                      "push": push})
    prev = re.search(r'href="(/bbs/Stock/index\d+\.html)"[^>]*>‹ 上頁', page_html)
    return posts, (urllib.parse.urljoin("https://www.ptt.cc", prev.group(1)) if prev else None)


def parse_ptt_article(page_html: str) -> tuple:
    """解析 PTT 內文：回 (新聞連結, 來源媒體名, 摘要, 發文時間字串)。
    連結優先新聞媒體網域；找不到回 PTT 貼文連結由呼叫端處理。"""
    m = re.search(r'<div id="main-content"[^>]*>(.*?)</div>\s*<div id="article-polling"', page_html, re.S)
    body = m.group(1) if m else page_html
    when = ""
    tm = re.search(r'<span class="article-meta-tag">時間</span>\s*'
                   r'<span class="article-meta-value">([^<]+)</span>', body)
    if tm:
        when = tm.group(1).strip()
    urls = [html.unescape(u) for u in re.findall(r"https?://[^\s<>\"\']+", body)]
    urls = [u.rstrip(").,，。") for u in urls if "ptt.cc" not in u and "imgur" not in u]
    link, source = "", "PTT股票板"
    for u in urls:  # 優先已知新聞媒體網域
        host = urllib.parse.urlparse(u).netloc.lower()
        hit = next((name for dom, name in PTT_MEDIA.items() if dom in host), None)
        if hit:
            link, source = u, hit
            break
    if not link and urls:
        link = urls[0]
    text = re.sub(r'<div class="push">.*?</div>', " ", body, flags=re.S)  # 去推文
    text = re.sub(r'<[^>]+>', " ", text)
    text = html.unescape(text)
    text = re.split(r'※ 發信站|--\s*\n', text)[0]  # 去簽名檔
    text = re.sub(r'https?://\S+', " ", text)
    text = re.sub(r'\s+', " ", text).strip()
    # 去掉作者/看板/標題/時間等 meta 前綴，取內文前段當摘要
    text = re.sub(r'^.*?時間\s*\w{3}\s+\w{3}\s+\d+\s+[\d:]+\s+\d{4}\s+', "", text, count=1)
    text = re.sub(r'^原文連結\s*', "", text)
    return link, source, text[:140], when


def parse_pttweb_index(page_html: str) -> list:
    """解析 pttweb.cc 看板列表：回 [{title,url,push,ts}]，只取 [新聞] 開頭。
    推文數 >=100 或顯示「爆」一律記「爆」（爆文必抓）。ts 為貼文 epoch 秒。"""
    posts = []
    for block in re.split(r'class="e7-container"', page_html)[1:]:
        m = re.search(r'href="(/bbs/Stock/M\.(\d+)\.[^"]+)"[^>]*>'
                      r'<span class="e7-title[^"]*"[^>]*>'
                      r'<span class="e7-show-if-device-is-not-xs"[^>]*>'
                      r'<span[^>]*>([^<]+)</span>'
                      r'(?:<span class="__e7-full-title-appended-part"[^>]*>([^<]*)</span>)?',
                      block)
        if not m:
            continue
        title = html.unescape(m.group(3) + (m.group(4) or "")).strip()
        if not title.startswith("[新聞]"):
            continue
        n = re.search(r'e7-recommendScore[^>]*>.*?</i>\s*(?:<span[^>]*>)?\s*([^<\s]+)', block, re.S)
        push = n.group(1).strip() if n else ""
        if push.isdigit() and int(push) >= 100:
            push = "爆"
        posts.append({"title": title[len("[新聞]"):].strip(),
                      "url": urllib.parse.urljoin("https://www.pttweb.cc", m.group(1)),
                      "push": push, "ts": int(m.group(2))})
    return posts


def parse_pttweb_article(page_html: str) -> tuple:
    """解析 pttweb.cc 內文 og:description：回 (新聞連結, 來源媒體名, 摘要, 發布時間字串)。
    og 內含「原文連結：… 發布時間：YYYY/MM/DD HH:MM … 原文內容：…」。"""
    m = re.search(r'property="og:description" content="([^"]*)"', page_html)
    desc = html.unescape(m.group(1)) if m else ""
    link, source, when = "", "PTT股票板", ""
    lm = re.search(r'原文連結：\s*(https?://[^\s。]+)', desc)
    if lm:
        link = lm.group(1).rstrip(").,，。")
        host = urllib.parse.urlparse(link).netloc.lower()
        source = next((name for dom, name in PTT_MEDIA.items() if dom in host), source)
    tm = re.search(r'發布時間：\s*(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2})', desc)
    if tm:
        when = tm.group(1)
    cm = re.search(r'原文內容：\s*\.?\s*(.*)', desc, re.S)
    summary = re.sub(r'\s+', " ", cm.group(1)).strip()[:140] if cm else ""
    if not link:  # og 沒給連結時，退回全文找媒體網域
        urls = [html.unescape(u).rstrip(").,，。") for u in
                re.findall(r"https?://[^\s<>\"\']+", page_html)]
        for u in urls:
            if "pttweb.cc" in u or "imgur" in u:
                continue
            host = urllib.parse.urlparse(u).netloc.lower()
            hit = next((name for dom, name in PTT_MEDIA.items() if dom in host), None)
            if hit:
                link, source = u, hit
                break
    return link, source, summary, when


def fetch_ptt_stock(existing: set, titles: set, today) -> list:
    """抓 PTT Stock [新聞] 貼文，進內文找新聞連結，組事件候選。
    優先 pttweb.cc（不擋機房 IP）；失敗退回 ptt.cc 直抓；Google News
    site:ptt.cc 查詢在 QUERIES 中另行備援。禮貌抓取：間隔 0.5 秒、
    最多進 12 篇內文；任何失敗跳過該篇/整體，不影響其他來源。"""
    candidates, seen_posts = [], 0

    def collect(posts, parse_article):
        nonlocal seen_posts
        for post in posts:
            if seen_posts >= 12:
                break
            eid = "rss-ptt-" + hashlib.sha1(post["url"].encode()).hexdigest()[:12]
            if eid in existing or re.sub(r"\W+", "", post["title"])[:24] in titles:
                continue
            seen_posts += 1
            time.sleep(0.5)
            try:
                link, source, summary, when = parse_article(_ptt_get(post["url"]))
            except Exception:
                link, source, summary, when = "", "PTT股票板", "", ""
            day, clock = today, ""
            parsed = None
            for fmt in ("%Y/%m/%d %H:%M", "%a %b %d %H:%M:%S %Y"):
                try:
                    parsed = datetime.strptime(when, fmt)
                    break
                except Exception:
                    continue
            if parsed:
                day, clock = parsed.date(), parsed.strftime("%H:%M")
            elif post.get("ts"):  # pttweb 貼文時間 epoch
                dt = datetime.fromtimestamp(post["ts"], TAIPEI)
                day, clock = dt.date(), dt.strftime("%H:%M")
            if day < today - timedelta(days=1) or day > today:
                continue
            text = post["title"] + " " + summary
            candidates.append({
                "id": eid, "date": day.isoformat(), "time": clock,
                "added_at": datetime.now(TAIPEI).strftime("%Y-%m-%d %H:%M"),
                "title": post["title"], "summary": summary or post["title"],
                "rationale": "依標題關鍵字規則初評（影響分僅供參考），深度判讀請看來源原文。",
                "category": classify(text, "財報與資金流"),
                "score": score_text(text), "companies": detect_companies(text),
                "source": source, "url": link or post["url"], "ptt_push": post.get("push", ""),
            })
            existing.add(eid)
            titles.add(re.sub(r"\W+", "", post["title"])[:24])

    try:  # 主來源：pttweb.cc 一頁約 60 篇，足夠涵蓋近兩天
        posts = parse_pttweb_index(_ptt_get("https://www.pttweb.cc/bbs/Stock"))
        posts.sort(key=lambda x: x["push"] != "爆")  # 爆文優先進內文，必抓
        collect(posts, parse_pttweb_article)
    except Exception as exc:
        print(f"skip pttweb Stock: {exc}", file=sys.stderr)
    if not candidates:  # 備援：ptt.cc 直抓最新 3 頁（機房 IP 可能 403）
        try:
            url = "https://www.ptt.cc/bbs/Stock/index.html"
            for _ in range(3):
                posts, prev = parse_ptt_index(_ptt_get(url))
                collect(posts, parse_ptt_article)
                if not prev or seen_posts >= 12:
                    break
                url = prev
                time.sleep(0.5)
        except Exception as exc:
            print(f"skip PTT Stock: {exc}", file=sys.stderr)
    return candidates

def main() -> int:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    existing = {e["id"] for e in data.get("events", [])}
    today = datetime.now(TAIPEI).date()
    cutoff = today - timedelta(days=4)
    # 排除記憶：曾進榜但已被清理移除的事件（id/標題），不再抓回，避免清理循環。
    # seen_events 隨 data.json 走，Actions 每輪讀寫；保留 6 天（抓取只收近 2 天）。
    seen = [x for x in data.get("seen_events", [])
            if x.get("d", "") >= (today - timedelta(days=6)).isoformat()]
    removed = [x for x in seen if x.get("id") not in existing]
    removed_ids = {x["id"] for x in removed}
    removed_title_keys = {x.get("k", "") for x in removed} - {""}
    removed_titles = [x.get("t", "") for x in removed if x.get("t")]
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
            if eid in existing or eid in removed_ids or title_key(title) in titles or title_key(title) in removed_title_keys:
                continue  # 已在榜或曾被清理移除，不再抓回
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
    candidates.extend(fetch_ptt_stock(existing | removed_ids, titles | removed_title_keys, today))
    # 依重要性挑選：每輪最多 12 件、每分類最多 3 件、PTT 來源最多 3 件，重要的先留
    candidates.sort(key=lambda e: importance(e, today), reverse=True)
    per_cat = {}
    ptt_added = 0
    for e in candidates:
        if e["id"].startswith("rss-ptt-") and ptt_added >= 3 and e.get("ptt_push") != "爆":
            continue
        if added >= 12 or per_cat.get(e["category"], 0) >= (1 if e["category"] == "其他" else 3):
            continue
        if any(similar(e, x) for x in data["events"]):
            continue  # 與既有新聞相似性高，剔除，留重要性高者
        if similar_removed(e, removed_titles):
            continue  # 與已被清理的同批新聞高度相似，不再抓回
        data["events"].append(e)
        per_cat[e["category"]] = per_cat.get(e["category"], 0) + 1
        if e["id"].startswith("rss-ptt-"):
            ptt_added += 1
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
    # 既有事件補標台股公司（舊事件只標了少數公司，補齊提及標籤）
    for e in data["events"]:
        detected = detect_companies(e.get("title", "") + " " + e.get("summary", ""))
        merged = list(e.get("companies") or [])
        for c in detected:
            if c not in merged:
                merged.append(c)
        e["companies"] = merged
    now = datetime.now(TAIPEI)
    update_market(data, now)
    update_tw_turnover(data, now)
    update_sector_rotation(data, now)
    data["updated_at"] = now.strftime("%Y-%m-%d %H:%M")
    data["range"] = {"start": cutoff.strftime("%Y/%m/%d"), "end": today.strftime("%Y/%m/%d")}
    for e in data["events"]:
        if e.get("summary"):
            e["summary"] = clean_summary(e["summary"], e.get("source", ""))
    # 更新排除記憶：保留未過期 seen，併入目前在榜事件（標題以最新版為準）
    seen_map = {x["id"]: x for x in seen}
    for e in data["events"]:
        seen_map[e["id"]] = {"id": e["id"], "k": title_key(e["title"]),
                             "t": e["title"], "d": e["date"]}
    data["seen_events"] = sorted(seen_map.values(), key=lambda x: x["d"], reverse=True)[:800]
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"added {added}, total {len(data['events'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
