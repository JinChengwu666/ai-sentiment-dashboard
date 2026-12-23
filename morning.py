#!/usr/bin/env python3
"""每日 8 點早報：由 GitHub Actions 約台北時間 07:15 觸發（排程常延遲，
提前觸發讓公布落在 08:00 前後），全自動生成並寫入 data.json。

- 內容：前一天 08:00 到當天 08:00（前 24 小時）已判讀事件的大事摘要。
  兩節：【昨日主軸】以台灣、美國科技股大環境分析美股台股；
  【台股分析】專注台灣科技股走勢、個股關係與新聞，技術面與新聞面並陳。
  傾向徽章與指數圖只留美股、台股（費半、標普500、那斯達克、台灣加權）。
- 免費開源小模型（Qwen3-4B）在 Actions 內單次生成整篇，不用帳號、不用金鑰、
  不經 Muse、不需人工批准；指數行情用 Yahoo 公開圖表資料（免金鑰），抓不到就略過不編造。
- 把關：繁體中文（簡體字檢查）、長度、數字查核（輸出數字須能在事件/指數輸入中找到）；
  任一段把關未過先重試一次，仍失敗就保留舊早報不覆蓋。
- 文章結尾保留「僅供參考，非投資建議」一句。
"""
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
DATA = ROOT / "data.json"
LLAMA_CLI = os.environ.get("LLAMA_CLI", "./llama/llama-cli")
MODEL_PATH = os.environ.get("MODEL_PATH", "./model.gguf")
TAIPEI = timezone(timedelta(hours=8))
MAX_EVENTS = 20          # 早報取材事件上限（依影響強度）
PER_CATEGORY_CAP = 10    # 單一分類上限，避免單一題材洗版

try:
    from update_data import TW_ALL, TW_ALIASES
except Exception:  # update_data.py 不在旁邊時退回常用台股名單（僅供點名檢查）
    TW_ALL = {n: "" for n in (
        "台積電", "鴻海", "聯發科", "廣達", "緯創", "台達電", "日月光", "聯電",
        "華碩", "技嘉", "微星", "研華", "智邦", "奇鋐", "雙鴻", "世芯", "創意",
        "緯穎", "和碩", "欣興", "聯詠", "瑞昱", "中華電", "富邦金", "國泰金")}
    TW_ALIASES = {}

try:
    from judge import SIMPLIFIED, is_pending
except Exception:  # judge.py 不在旁邊時退回最小檢查
    SIMPLIFIED = set("这们为国时过进远运还对开关闭门问间图团圆园场坏块网页现观规视觉频类项顺须顾预领头买卖实宝将专属层岁岛广庆应张强归当录忆忧怀态总链锁销锋锐错键长么个万亿仅从价众优会伟传伤伦体余债倾储儿兑党兰关兴养内册写军农冲决况冻净凉减凤凭凯击刘则刚创删剂剑剥剧劝办务动励劲劳势区医华协单卖卢卧卫却厂厅历厉压厌厕厦厨县参")
    def is_pending(e):
        return "規則初評" in (e.get("rationale") or "")

# (key, 顯示名, Yahoo 代號, 市場時區, 收盤時間)；只留美股與台股指數，
# 統一用前一交易日收盤（07:15 觸發時台股尚未開盤、美股前夜已收盤）。
INDICES = [
    ("us_sox", "費半", "^SOX", "America/New_York", (16, 0)),
    ("us_spx", "標普500", "^GSPC", "America/New_York", (16, 0)),
    ("us_ixic", "那斯達克", "^IXIC", "America/New_York", (16, 0)),
    ("tw", "台灣加權", "^TWII", "Asia/Taipei", (13, 30)),
]

SYS = (
    "你是專業財經早報撰寫員，服務 AI 產業行情看板。只輸出一個 JSON 物件，"
    "不要任何其他文字，不要 markdown 圍欄。全部使用繁體中文，禁止簡體字。"
    "只能依據使用者提供的事件與指數數字寫作，嚴禁編造未提供的數字、公司、消息或日期；"
    "數字要照抄提供的值。傳聞性事件要標明未經證實。"
    "指數行情段是美股與台股前一交易日收盤，僅供你判斷方向：內文不得寫指數單日或近5日漲跌%數字（圖表已有），只用收紅、收黑、走強、走弱、連漲、連跌等方向詞；不要寫任何當日盤中走勢，文章中不得出現「盤中」二字；台股籌碼段是證交所盤後數據（外資買賣超與融資餘額，億元數字可寫），【台股分析】要帶籌碼判斷。"
    "地緣事件門檻：北韓飛彈試射、中共繞台軍演等多年例行動作不算重大地緣衝擊，不要寫進主軸或台股分析；只有確實打起來（開戰、空襲、入侵、封鎖實施）或確實造成市場／供應鏈實質影響（油價飆升、航運中斷、制裁生效）才寫、才當地緣風險。"
    "文章只有兩節【昨日主軸】與【台股分析】，不要寫日股、韓股，不要寫今日展望。"
    "口吻如專業經理人晨報：有觀點、有取捨、重點與分析齊全，先結論後理由，不要逐則流水帳、不要把所有事件都寫進去；判斷用「傾向」「留意」等保留語氣，"
    "不得保證漲跌，不得給買賣建議。技術面只能用提供的指數方向、近5日走勢與籌碼數據推論，嚴禁編造均線、支撐壓力價位、成交量等未提供的數字。"
)


def event_dt(e):
    """事件新聞稿時間（台北）；無 time 的舊事件以當天中午計。"""
    try:
        return datetime.strptime(f"{e.get('date','')} {e.get('time') or '12:00'}",
                                 "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
    except ValueError:
        return None


def pick_events(data, anchor):
    """前 24 小時已判讀事件，依影響強度取約 30 則（單分類上限 10）。"""
    start = anchor - timedelta(hours=24)
    pool = []
    for e in data.get("events", []):
        if is_pending(e):
            continue
        dt = event_dt(e)
        if dt and start <= dt < anchor:
            pool.append(e)
    pool.sort(key=lambda e: abs(e.get("score") or 0), reverse=True)
    picked, per_cat = [], {}
    for e in pool:
        cat = e.get("category", "")
        if per_cat.get(cat, 0) >= PER_CATEGORY_CAP:
            continue
        picked.append(e)
        per_cat[cat] = per_cat.get(cat, 0) + 1
        if len(picked) >= MAX_EVENTS:
            break
    picked.sort(key=lambda e: (e.get("date", ""), e.get("time") or "12:00"))
    return pool, picked


def fetch_index(symbol, tz_name, close_hm, now=None, cutoff=None):
    """Yahoo 公開圖表資料（免金鑰）：前一交易日收盤、單日與近 5 日漲跌。

    日線最後一根若是該市場今天且尚未收盤（例如晚間手動觸發時的美股），
    捨棄不用，改取最近一個完整交易日；
    今天已收盤則該根即為完整收盤。失敗或資料不足回 None。
    """
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?range=1mo&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        result = json.load(resp)["chart"]["result"][0]
    tz = ZoneInfo(tz_name)
    stamps = result.get("timestamp") or []
    closes = (result.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    bars = {}
    for ts, close in zip(stamps, closes):
        if ts and close:
            day = datetime.fromtimestamp(ts, tz).date()
            bars[day] = close  # 同日重複時保留最後一筆
    now_market = (now or datetime.now(timezone.utc)).astimezone(tz)
    today = now_market.date()
    closed_today = now_market.time() >= dtime(*close_hm)
    complete = [(day, bars[day]) for day in sorted(bars)
                if (day < today or (day == today and closed_today))
                and (cutoff is None or day < cutoff)]
    if len(complete) < 2:
        return None
    series = [close for _, close in complete[-5:]]
    chg1 = (series[-1] / series[-2] - 1) * 100
    chg5 = (series[-1] / series[0] - 1) * 100
    return {"price": round(series[-1], 2), "chg1": round(chg1, 2),
            "chg5": round(chg5, 2), "date": complete[-1][0].isoformat()}

def fetch_indices(cutoff=None):
    """各指數前一交易日收盤；cutoff=早報日期，只取該日之前的交易日，
    晚間手動重跑同一份早報也不會混入當日盤後資料。台灣加權優先
    證交所官方盤後，Yahoo 日期較新時才用 Yahoo，兩邊都舊就取較新者。"""
    out = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch_index, sym, tz_name, close_hm, None, cutoff): key
                for key, _, sym, tz_name, close_hm in INDICES}
        for fut, key in futs.items():
            try:
                out[key] = fut.result(timeout=30)
            except Exception as exc:
                print(f"morning: 指數 {key} 抓取失敗略過 {exc}")
                out[key] = None
    if cutoff is not None:
        try:
            twse = fetch_tw_index_twse(cutoff)
        except Exception as exc:
            print(f"morning: 台灣加權證交所抓取失敗退回 Yahoo {exc}")
            twse = None
        yahoo = out.get("tw")
        if twse and (not yahoo or twse["date"] >= yahoo.get("date", "")):
            out["tw"] = twse
    return out


# 台股籌碼：證交所公開盤後資料（免費免金鑰）。外資買賣超 BFI82U 三大法人
# 買賣金額統計表；融資餘額 MI_MARGN 信用交易統計（融資金額，仟元）。
# 早報清晨生成時取前一交易日盤後，口徑與指數圖一致；晚間手動觸發
# （21:00 後融資已公布）則含當日。抓不到回 None，顯示資料暫缺不編造。
def _twse_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def _num(text):
    try:
        return float(str(text).replace(",", "").strip())
    except (ValueError, AttributeError):
        return None


def fetch_foreign_day(day):
    """單日外資買賣超（億元）：外資及陸資＋外資自營商的買賣差額。非交易日回 None。"""
    url = ("https://www.twse.com.tw/rwd/zh/fund/BFI82U?dayDate="
           + day.strftime("%Y%m%d") + "&type=day&response=json")
    d = _twse_json(url)
    if d.get("stat") != "OK" or not d.get("data"):
        return None
    total = 0.0
    found = False
    for row in d["data"]:
        if row and row[0].startswith("外資"):
            v = _num(row[3]) if len(row) > 3 else None
            if v is not None:
                total += v
                found = True
    return round(total / 1e8, 1) if found else None


def fetch_margin_day(day):
    """單日融資餘額（億元）：融資金額今日餘額（仟元換算）。非交易日回 None。"""
    url = ("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date="
           + day.strftime("%Y%m%d") + "&selectType=MS&response=json")
    d = _twse_json(url)
    if d.get("stat") != "OK":
        return None
    for table in d.get("tables") or []:
        for row in table.get("data") or []:
            if row and row[0].startswith("融資金額"):
                v = _num(row[5]) if len(row) > 5 else None
                return round(v / 1e5, 1) if v is not None else None
    return None



def _roc_day(text):
    """證交所民國日期 115/12/22 -> date(2026,12,22)。"""
    y, m, d = (int(x) for x in str(text).strip().split("/"))
    return date(y + 1911, m, d)


def fetch_tw_index_twse(cutoff):
    """台灣加權指數以證交所盤後 FMTQIK 為準（免費免金鑰）。

    Yahoo ^TWII 曾缺最新交易日日線（2026-12-22 為 null），導致早報
    指數停在前一日、內文方向寫反；證交所是官方盤後資料，與籌碼同源。
    只取 cutoff（早報日期）之前的交易日，晚間重跑也不會混入當日收盤。
    抓不到或資料不足回 None，由呼叫端退回 Yahoo。
    """
    bars = {}
    # 最新可能交易日所在月與前月各抓一次，月初也湊得滿近 5 日；
    # 用 cutoff 前一天當查詢日，避免查未來日期整月回空
    latest = cutoff - timedelta(days=1)
    months = [latest, latest.replace(day=1) - timedelta(days=1)]
    for ref in months:
        url = ("https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date="
               + ref.strftime("%Y%m%d") + "&response=json")
        d = _twse_json(url)
        if d.get("stat") != "OK":
            continue
        for row in d.get("data") or []:
            try:
                day = _roc_day(row[0])
                close = _num(row[4])
            except (IndexError, ValueError):
                continue
            if close and day < cutoff:
                bars[day] = close
    complete = [(day, bars[day]) for day in sorted(bars)]
    if len(complete) < 2:
        return None
    series = [close for _, close in complete[-5:]]
    return {"price": round(series[-1], 2),
            "chg1": round((series[-1] / series[-2] - 1) * 100, 2),
            "chg5": round((series[-1] / series[0] - 1) * 100, 2),
            "date": complete[-1][0].isoformat()}


def fetch_chips(now=None, end=None):
    """最近 5 個交易日外資買賣超＋融資餘額。任一項抓不到該項為空，不編造。"""
    now = now or datetime.now(TAIPEI)
    if end is None:
        end = now.date() if now.hour >= 21 else now.date() - timedelta(days=1)
    days = [end - timedelta(days=i) for i in range(14)]
    foreign = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch_foreign_day, d): d for d in days}
        for fut, d in futs.items():
            try:
                v = fut.result(timeout=30)
            except Exception as exc:
                print(f"morning: 外資買賣超 {d} 抓取失敗略過 {exc}")
                v = None
            if v is not None:
                foreign[d] = v
    trading = sorted(foreign)[-5:]
    if not trading:
        return None
    margin = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch_margin_day, d): d for d in trading}
        for fut, d in futs.items():
            try:
                v = fut.result(timeout=30)
            except Exception as exc:
                print(f"morning: 融資餘額 {d} 抓取失敗略過 {exc}")
                v = None
            if v is not None:
                margin[d] = v
    chips = {
        "foreign_5d": [{"date": d.isoformat(), "net_yi": foreign[d]} for d in trading],
        "foreign_total_yi": round(sum(foreign[d] for d in trading), 1),
    }
    if margin:
        m_days = sorted(margin)
        latest = m_days[-1]
        change = (round(margin[latest] - margin[m_days[-2]], 1)
                  if len(m_days) >= 2 else None)
        chips["margin"] = {
            "date": latest.isoformat(),
            "balance_yi": margin[latest],
            "change_yi": change,
            "series": [{"date": d.isoformat(), "balance_yi": margin[d]} for d in m_days],
        }
    return chips


def chips_lines(chips):
    """籌碼段 prompt 文字；無資料明示暫缺、不要寫籌碼數字。"""
    if not chips or not chips.get("foreign_5d"):
        return ["台股籌碼：資料暫缺（不要寫外資買賣超或融資數字）"]
    f5 = chips["foreign_5d"]
    total = chips.get("foreign_total_yi") or 0
    # 連買/連賣天數（由最近一日往回同號計數）
    streak, sign = 0, 0
    for item in reversed(f5):
        v = item["net_yi"]
        if v == 0:
            break
        if sign == 0:
            sign = 1 if v > 0 else -1
        if (v > 0) == (sign > 0):
            streak += 1
        else:
            break
    streak_text = (f"，外資連續{'買超' if sign > 0 else '賣超'}{streak}日"
                   if streak >= 2 else "")
    daily = "、".join(f"{i['date'][5:].replace('-', '/')} {i['net_yi']:+.1f}億" for i in f5)
    lines = [f"外資買賣超（證交所盤後）：近5日依序 {daily}；"
             f"5日合計{'買超' if total >= 0 else '賣超'}{abs(total):.1f}億{streak_text}。"]
    m = chips.get("margin")
    if m:
        chg = m.get("change_yi")
        chg_text = (f"，單日{'增加' if chg >= 0 else '減少'}{abs(chg):.1f}億"
                    if chg is not None else "")
        lines.append(f"融資餘額（{m['date'][5:].replace('-', '/')}盤後）："
                     f"{m['balance_yi']:.1f}億{chg_text}。")
    else:
        lines.append("融資餘額：資料暫缺（不要寫融資數字）")
    return lines


def index_lines(indices):
    lines = []
    for key, label, *_ in INDICES:
        v = indices.get(key)
        if v:
            day = (v.get("date") or "")[5:].replace("-", "/")
            when = f"{day}收盤" if day else "前一交易日收盤"
            lines.append(f"{label}（{when}）：{v['price']:,.2f}點，"
                         f"單日{v['chg1']:+.2f}%，近5日{v['chg5']:+.2f}%")
        else:
            lines.append(f"{label}：資料暫缺（不要寫該指數數字）")
    return lines


def hot_lines(data):
    """台股成交金額前10素材（個股/ETF）；無資料回空清單，不編造。
    相容舊 tw_hot 熱門榜欄位（新欄位 tw_turnover_top10 優先）。"""
    items = ((data.get("tw_turnover_top10") or {}).get("items") or [])[:6]
    if items:
        parts = []
        for i in items:
            seg = f"{i.get('name','')}（{i.get('code','')}"
            if i.get("industry"):
                seg += f"，{i['industry']}"
            if i.get("value_yi") is not None:
                seg += f"，成交{i['value_yi']}億"
            if i.get("chg_pct") is not None:
                seg += f"，漲跌{i['chg_pct']:+.2f}%"
            parts.append(seg + "）")
        return ["台股成交金額前10大（盤後成交值排名，含ETF，供個股段挑選點名對象）："
                + "、".join(parts) + "。"]
    items = ((data.get("tw_hot") or {}).get("items") or [])[:8]
    if not items:
        return []
    parts = []
    for i in items:
        seg = f"{i.get('name','')}（{i.get('code','')}，{i.get('label','')}，近3天提及{i.get('n',0)}件"
        if i.get("value_yi") is not None:
            seg += f"，成交{i['value_yi']}億"
        parts.append(seg + "）")
    return ["台股熱門榜（近3天熱議利多標的，供個股段挑選點名對象）："
            + "、".join(parts) + "。"]


def rotation_lines(data):
    """資金輪動素材（判讀句＋流入/流出前段）；無資料回空清單，不編造。"""
    sr = data.get("sector_rotation") or {}
    items = sr.get("items") or []
    if not items:
        return []
    inflow = [i for i in items if (i.get("delta_pp") or 0) > 0.05][:4]
    outflow = [i for i in reversed(items) if (i.get("delta_pp") or 0) < -0.05][:4]
    lines = []
    if sr.get("verdict"):
        # 判讀句尾段含占比%數字，台股分析段禁寫%，餵素材前先去掉數字句
        verdict = re.split(r"[；;]", sr["verdict"])[0]
        lines.append(f"台股資金輪動（證交所類股成交占比變化）：{verdict}。")
    if inflow:
        lines.append("資金流入類股：" + "、".join(i["name"] for i in inflow) + "。")
    if outflow:
        lines.append("資金流出類股：" + "、".join(i["name"] for i in outflow) + "。")
    return lines


def named_tw_stocks(text):
    """台股分析段點名的台股公司（對照表名稱比對，別名歸一，長名優先遮罩）。"""
    found, masked = [], text or ""
    for name in sorted(list(TW_ALL) + list(TW_ALIASES), key=len, reverse=True):
        if name and name in masked:
            canon = name if name in TW_ALL else TW_ALIASES.get(name)
            if canon and canon not in found:
                found.append(canon)
            masked = masked.replace(name, "　" * len(name))
    return found


def event_lines(events):
    return [f"[{e.get('date','')[5:]} {e.get('time') or ''}][{e.get('category','')}]"
            f"{e.get('title','')}（{e.get('score',0):+.1f}）{(e.get('rationale','') or '')[:60]}"
            for e in events]


NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def allowed_numbers(texts):
    """輸入文字中出現過的數字集合（含去逗號、去尾零變體），供輸出查核。"""
    ok = set()
    for t in texts:
        for m in NUM_RE.findall(t or ""):
            s = m.replace(",", "")
            ok.add(s)
            try:
                v = float(s)
                ok.add(f"{v:g}")
                ok.add(f"{v:.1f}")
                ok.add(f"{v:.2f}")
                ok.add(str(int(round(v))))
            except ValueError:
                pass
    return ok


def numbers_ok(text, allowed, max_unmatched=2):
    """輸出數字查核：年份/日期/小整數（條列序號等）放行，
    其餘數字須能在輸入中找到；未對上超過門檻視為可能編造。"""
    unmatched = set()
    for m in NUM_RE.findall(text or ""):
        s = m.replace(",", "")
        try:
            v = float(s)
        except ValueError:
            continue
        if v <= 31 and "." not in s:      # 日期、序號、市場數等小整數
            continue
        if 2020 <= v <= 2030 and "." not in s:  # 年份
            continue
        if s not in allowed and f"{v:g}" not in allowed:
            unmatched.add(s)
    return len(unmatched) <= max_unmatched, unmatched


def clean(v, min_len, max_len):
    if not isinstance(v, str):
        return None
    v = v.strip()
    if not (min_len <= len(v) <= max_len):
        return None
    if any(ch in SIMPLIFIED for ch in v):
        return None
    return v


def call_model(prompt, max_tokens=900):
    r = subprocess.run(
        [LLAMA_CLI, "-m", MODEL_PATH, "-t", "4", "-c", "6144",
         "--temp", "0.3", "-n", str(max_tokens), "--no-display-prompt", "--single-turn",
         "-sys", SYS, "-p", prompt],
        capture_output=True, text=True, errors="replace", timeout=600,
        stdin=subprocess.DEVNULL)
    # stdout 含 prompt 回顯：逐個 '{' 位置 raw_decode，取最後一個成功且含目標欄位者
    dec = json.JSONDecoder()
    found = None
    for m in re.finditer(r"\{", r.stdout):
        try:
            obj, _ = dec.raw_decode(r.stdout[m.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj:
            found = obj
    return found


def segment(prompt, validate, label, max_tokens=800):
    """跑一段生成並把關；失敗重試一次（附更嚴格提醒），仍失敗回 None。"""
    for attempt in (1, 2):
        p = prompt if attempt == 1 else prompt + (
            "\n\n注意：上次輸出不合格。請嚴格只輸出 JSON、全部繁體中文、"
            "數字只能照抄上方提供的，不要新增任何數字。")
        try:
            obj = call_model(p, max_tokens)
        except Exception as exc:
            print(f"morning: {label} 第{attempt}次模型呼叫失敗 {exc}")
            continue
        result = validate(obj) if obj else None
        if result:
            return result
        print(f"morning: {label} 第{attempt}次把關未過")
    return None


def build_report(data, now=None):
    now = now or datetime.now(TAIPEI)
    anchor = now.replace(hour=8, minute=0, second=0, microsecond=0)
    if now.hour < 6:  # 凌晨手動觸發：歸屬前一天的早報（07:15 排程觸發歸屬當天）
        anchor -= timedelta(days=1)
    pool, picked = pick_events(data, anchor)
    if len(picked) < 5:
        print(f"morning: 前24小時已判讀事件僅 {len(picked)} 件，保留舊早報")
        return None
    indices = fetch_indices(cutoff=anchor.date())
    idx_lines = index_lines(indices)
    try:
        chips = fetch_chips(now, end=anchor.date() - timedelta(days=1))
    except Exception as exc:
        print(f"morning: 台股籌碼抓取失敗略過 {exc}")
        chips = None
    # 日期一致性把關：台股指數日期落後籌碼最新日期（來源缺日線）時，
    # 寧可標資料暫缺，也不讓內文用舊方向寫（2026-12-23 指數停 12/21、
    # 籌碼已到 12/22，內文把收黑寫成收紅）。
    tw_idx = indices.get("tw")
    chip_latest = None
    if chips and chips.get("foreign_5d"):
        chip_latest = chips["foreign_5d"][-1]["date"]
    if tw_idx and chip_latest and tw_idx.get("date", "") < chip_latest:
        print(f"morning: 台灣加權日期 {tw_idx.get('date')} 落後籌碼 {chip_latest}，"
              "指數改標資料暫缺，避免內文方向寫反")
        indices["tw"] = None
        idx_lines = index_lines(indices)
    chip_lines = chips_lines(chips)
    ev_lines = event_lines(picked)
    scores = [e.get("score") or 0 for e in pool]
    avg = sum(scores) / len(scores) if scores else 0
    bull = sum(1 for s in scores if s > 0.3)
    bear = sum(1 for s in scores if s < -0.3)
    stats = (f"前24小時共{len(pool)}件已判讀事件，利多{bull}件、利空{bear}件、"
             f"平均影響分{avg:+.2f}（正數利多、負數利空）。")
    extra_lines = hot_lines(data) + rotation_lines(data)
    allowed = allowed_numbers(ev_lines + idx_lines + chip_lines + extra_lines + [stats])
    window = (f"{(anchor - timedelta(hours=24)).strftime('%m/%d %H:%M')} 至 "
              f"{anchor.strftime('%m/%d %H:%M')}（台北時間）")
    base = (f"早報日期 {anchor.strftime('%Y-%m-%d')}，涵蓋 {window}。\n{stats}\n"
            "指數行情（統一為各市場前一交易日收盤）：\n" + "\n".join(idx_lines) +
            "\n台股籌碼（證交所盤後，僅供台股內文使用）：\n" + "\n".join(chip_lines) +
            ("\n台股成交金額前10大與資金輪動（僅供台股分析段參考）：\n" + "\n".join(extra_lines)
             if extra_lines else "") +
            "\n\n重要事件（影響分正數利多、負數利空）：\n" + "\n".join(ev_lines))

    # 單次生成整篇晨報（避免 3 次呼叫重複處理長 prompt，Actions 10 分鐘內完成）
    labels = {"偏多", "偏空", "中性", "分化", "中性偏多", "中性偏空"}
    def validate(obj):
        headline = clean(obj.get("headline"), 8, 60)
        article = clean(obj.get("article"), 300, 1600)
        if not headline or not article:
            return None
        if "盤中" in article or "盤中" in headline:
            print("morning: 文章出現盤中字樣，不合格")
            return None
        if any(k in article for k in ("_label", '"headline"', '"article"')):
            print("morning: 文章混入JSON欄位，不合格")
            return None
        for sec in ("【昨日主軸】", "【台股分析】"):
            if sec not in article:
                print(f"morning: 文章缺 {sec}")
                return None
        if "【四大市場】" in article or "【今日展望】" in article:
            print("morning: 文章出現已取消的舊節名，不合格")
            return None
        # 方向把關：內文收紅/收黑不得與實際指數方向矛盾
        for label, key in (("台灣加權", "tw"), ("台股", "tw"),
                           ("費半", "us_sox"), ("那斯達克", "us_ixic"),
                           ("標普500", "us_spx"), ("美股", "us_spx")):
            v = indices.get(key)
            if not v:
                continue
            if v["chg1"] < -0.05 and f"{label}收紅" in article:
                print(f"morning: {label}實際收黑，內文寫收紅，不合格")
                return None
            if v["chg1"] > 0.05 and f"{label}收黑" in article:
                print(f"morning: {label}實際收紅，內文寫收黑，不合格")
                return None
        if not indices.get("tw") and ("台灣加權收紅" in article
                                       or "台灣加權收黑" in article):
            print("morning: 台灣加權資料暫缺，內文不得斷言收紅收黑，不合格")
            return None
        tw_sec = article.split("【台股分析】", 1)[-1]
        # 軟檢查：台股分析段至少點名 2 檔不同台股（prompt 要求 3 檔，
        # 把關門檻放寬到 2 檔避免誤殺；只圍繞單一公司視為不合格退回重寫）
        named = named_tw_stocks(tw_sec)
        if len(named) < 2:
            print(f"morning: 台股分析段只點名 {named}，個股太單一，不合格")
            return None
        # 台股分析段的%數字自動移除（圖表已有），不整篇退回
        article = re.sub(r"[+\-−]?\d+(?:\.\d+)?\s*[%％]", "", article)
        markets = {}
        for k in ("us", "tw"):
            label = obj.get(k + "_label")
            if label not in labels:
                return None
            markets[k] = {"label": label}
        ok, bad = numbers_ok(headline + article, allowed, max_unmatched=3)
        if not ok:
            print(f"morning: 數字查核未過 {sorted(bad)[:6]}")
            return None
        return headline, article, markets

    prompt = (base + "\n\n請寫一篇專業經理人晨報，輸出 JSON，欄位："
              "headline（一句話點出昨日主軸與台股氣氛，40字內）、"
              "article（不限字數，以內容完整、重點與分析齊全為主，用字精簡不冗長，分兩節，節標題照抄，不要其他節："
              "【昨日主軸】以台灣、美國科技股大環境為主軸，分析美股與台股：串連最關鍵的一兩條主線、因果與資金流向，多寫科技發展與權值股動向（如輝達、台積電、博通、微軟等AI與半導體權值股的訂單、財報、擴產與股價反應），給明確判斷；不寫指數漲跌%數字，只用收紅、收黑、走強、走弱等方向詞；"
              "【台股分析】專注台灣科技股在今早發布之前的走勢、與台灣個股的關係和新聞，從技術層面與新聞層面探討走勢與判斷，不得出現「盤中」二字，也不得寫指數單日或近5日漲跌%數字（圖表已有），只用收紅、收黑、走強、走弱、連漲、連跌等方向詞。"
              "分三到四個短段落，每段以小標開頭（走勢面：／個股與供應鏈：／籌碼面：／判斷：）："
              "走勢面寫台灣加權與科技權值股近期走勢方向與強弱（依提供的單日與近5日方向判斷趨勢是延續、反彈或轉弱，不寫%數字），可引用資金輪動的類股方向（資金由哪些類股流出、轉向哪些類股，只寫方向與類股名，不抄成交占比或百分點數字）；"
              "個股與供應鏈段至少點名 3 檔不同台股公司（依事件與台股成交金額前10大素材挑，如台積電、鴻海、聯發科、廣達、緯創、台達電、日月光、智邦、奇鋐等），不得整段只圍繞單一公司；寫各權值股及供應鏈個股動向、彼此與美股科技股的連動、相關新聞事件對個股的影響，證據不足就明說；"
              "籌碼面寫外資連買或連賣、5日合計買超或賣超、融資增減的意涵，籌碼資料暫缺時不寫籌碼數字；"
              "判斷段給技術面與新聞面綜合判斷和後續觀察點，語氣保留。技術面只能用提供的指數方向、近5日走勢與籌碼推論，不得編造均線、支撐壓力價位、成交量等未提供的數字。"
              "文章結尾提醒僅供參考、非投資建議）、"
              "us_label、tw_label（美股與台股短線判斷，"
              "只能是「偏多」「偏空」「中性」「分化」「中性偏多」「中性偏空」之一，"
              "須與文章內容一致）。")
    got = segment(prompt, validate, "晨報文章", 1400)
    if not got:
        return None
    headline, article, markets = got
    if "非投資建議" not in article:
        article = article.rstrip("。") + "。以上僅供參考，非投資建議。"
    # 由文章切出相容欄位（舊版渲染/查閱用）
    def section(name, nxt=None):
        part = article.split(name, 1)[-1]
        if nxt:
            part = part.split(nxt, 1)[0]
        return part.strip()
    return {
        "date": anchor.strftime("%Y-%m-%d"),
        "updated_at": now.strftime("%Y-%m-%d %H:%M"),
        "window": window,
        "headline": headline,
        "article": article,
        "events_text": section("【昨日主軸】", "【台股分析】"),
        "markets": markets,
        "indices": {k: v for k, v in indices.items() if v},
        "chips": chips,
    }


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    try:
        report = build_report(data)
    except Exception as exc:
        print(f"morning: 生成失敗保留舊早報 {exc}")
        return 0
    if not report:
        print("morning: 把關未過，保留舊早報不覆蓋")
        return 0
    data["morning_report"] = report
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"morning: {report['date']} 早報已寫入（{report['headline']}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
