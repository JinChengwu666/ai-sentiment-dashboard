#!/usr/bin/env python3
"""每日 9 點早報：由 GitHub Actions 在台北時間 09:00 全自動生成並寫入 data.json。

- 內容：前一天 09:00 到當天 09:00（前 24 小時）已判讀事件的大事摘要、
  美股／日股／韓股／台股分析、今日展望與風險。
- 免費開源小模型（Qwen3-4B）在 Actions 內單次生成整篇，不用帳號、不用金鑰、
  不經 Muse、不需人工批准；指數行情用 Yahoo 公開圖表資料（免金鑰），抓不到就略過不編造。
- 把關：繁體中文（簡體字檢查）、長度、數字查核（輸出數字須能在事件/指數輸入中找到）；
  任一段把關未過先重試一次，仍失敗就保留舊早報不覆蓋。
- 預測僅供參考、非投資建議（寫入 outlook 與頁面聲明）。
"""
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as dtime, timedelta, timezone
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
    from judge import SIMPLIFIED, is_pending
except Exception:  # judge.py 不在旁邊時退回最小檢查
    SIMPLIFIED = set("这们为国时过进远运还对开关闭门问间图团圆园场坏块网页现观规视觉频类项顺须顾预领头买卖实宝将专属层岁岛广庆应张强归当录忆忧怀态总链锁销锋锐错键长么个万亿仅从价众优会伟传伤伦体余债倾储儿兑党兰关兴养内册写军农冲决况冻净凉减凤凭凯击刘则刚创删剂剑剥剧劝办务动励劲劳势区医华协单卖卢卧卫却厂厅历厉压厌厕厦厨县参")
    def is_pending(e):
        return "規則初評" in (e.get("rationale") or "")

# (key, 顯示名, Yahoo 代號, 市場時區, 收盤時間)；指數統一用前一交易日收盤，
# 避免 09:00 早報把日韓盤中價與台美收盤價混在一起比較。
INDICES = [
    ("us_spx", "標普500", "^GSPC", "America/New_York", (16, 0)),
    ("us_ixic", "那斯達克", "^IXIC", "America/New_York", (16, 0)),
    ("jp", "日經225", "^N225", "Asia/Tokyo", (15, 30)),
    ("kr", "韓國KOSPI", "^KS11", "Asia/Seoul", (15, 30)),
    ("tw", "台灣加權", "^TWII", "Asia/Taipei", (13, 30)),
]

SYS = (
    "你是專業財經早報撰寫員，服務 AI 產業行情看板。只輸出一個 JSON 物件，"
    "不要任何其他文字，不要 markdown 圍欄。全部使用繁體中文，禁止簡體字。"
    "只能依據使用者提供的事件與指數數字寫作，嚴禁編造未提供的數字、公司、消息或日期；"
    "數字要照抄提供的值。傳聞性事件要標明未經證實。"
    "指數行情段是各市場前一交易日收盤，不要寫成盤中走勢；台股籌碼段是證交所盤後數據（外資買賣超與融資餘額），台股敘述可帶一句籌碼判斷；只有另行標示的「日韓盤中快照」才是今日盤中資訊，日股、韓股敘述可且應先提盤中走勢，美股、台股維持前一交易日收盤敘述。"
    "口吻如專業經理人晨報：簡潔有力、有觀點、有取捨，每節只寫2到3句短句，先結論後理由，不要條列、不要逐則流水帳、不要把所有事件都寫進去；預測用「傾向」「留意」等保留語氣，"
    "不得保證漲跌，不得給買賣建議。"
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


def fetch_index(symbol, tz_name, close_hm, now=None):
    """Yahoo 公開圖表資料（免金鑰）：前一交易日收盤、單日與近 5 日漲跌。

    日線最後一根若是該市場今天且尚未收盤（例如台北 09:00 的日經/KOSPI
    已開盤、晚間的美股盤中），捨棄不用，改取最近一個完整交易日；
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
                if day < today or (day == today and closed_today)]
    if len(complete) < 2:
        return None
    series = [close for _, close in complete[-5:]]
    chg1 = (series[-1] / series[-2] - 1) * 100
    chg5 = (series[-1] / series[0] - 1) * 100
    return {"price": round(series[-1], 2), "chg1": round(chg1, 2),
            "chg5": round(chg5, 2), "date": complete[-1][0].isoformat()}

def fetch_indices():
    out = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch_index, sym, tz_name, close_hm): key
                for key, _, sym, tz_name, close_hm in INDICES}
        for fut, key in futs.items():
            try:
                out[key] = fut.result(timeout=30)
            except Exception as exc:
                print(f"morning: 指數 {key} 抓取失敗略過 {exc}")
                out[key] = None
    return out


# 日股/韓股台北 08:00 開盤，09:00 早報生成時已盤中約 1 小時：
# 內文納入盤中快照（圖表仍維持前一交易日收盤口徑）。
INTRADAY = [("jp", "日經225", "^N225", "Asia/Tokyo", (9, 0), (15, 30)),
            ("kr", "韓國KOSPI", "^KS11", "Asia/Seoul", (9, 0), (15, 30))]


def fetch_intraday_one(symbol, tz_name, open_hm, close_hm, now=None):
    """盤中快照：最新價、相對前收漲跌%、抓取時間（台北）、是否盤中。失敗回 None。"""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?range=1d&interval=5m")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        meta = json.load(resp)["chart"]["result"][0]["meta"]
    price = meta.get("regularMarketPrice")
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    if not price or not prev:
        return None
    tz = ZoneInfo(tz_name)
    now_mkt = (now or datetime.now(timezone.utc)).astimezone(tz)
    is_open = dtime(*open_hm) <= now_mkt.time() < dtime(*close_hm) and now_mkt.weekday() < 5
    stamp = meta.get("regularMarketTime")
    at = (datetime.fromtimestamp(stamp, TAIPEI) if stamp
          else datetime.now(TAIPEI)).strftime("%H:%M")
    return {"price": round(price, 2), "prev_close": round(prev, 2),
            "chg": round((price / prev - 1) * 100, 2),
            "at_taipei": at, "is_open": is_open}


def fetch_intraday(now=None):
    out = {}
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(fetch_intraday_one, sym, tz, o, c, now): key
                for key, _, sym, tz, o, c in INTRADAY}
        for fut, key in futs.items():
            try:
                out[key] = fut.result(timeout=30)
            except Exception as exc:
                print(f"morning: 盤中快照 {key} 抓取失敗略過 {exc}")
                out[key] = None
    return out


def intraday_lines(intraday):
    """只在市場盤中時提供快照行；已收盤/未開盤不混入內文。"""
    lines = []
    for key, label, *_ in INTRADAY:
        v = intraday.get(key)
        if v and v.get("is_open"):
            lines.append(f"{label}盤中（台北{v['at_taipei']}，開盤約1小時）："
                         f"{v['price']:,.2f}點，相對前收{v['chg']:+.2f}%")
        elif v:
            lines.append(f"{label}盤中快照：目前非盤中時段，內文只寫前一交易日收盤")
        else:
            lines.append(f"{label}盤中快照：資料暫缺（不要寫盤中數字，內文只寫前收）")
    return lines



# 台股籌碼：證交所公開盤後資料（免費免金鑰）。外資買賣超 BFI82U 三大法人
# 買賣金額統計表；融資餘額 MI_MARGN 信用交易統計（融資金額，仟元）。
# 早報 09:00 生成時取前一交易日盤後，口徑與指數圖一致；晚間手動觸發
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


def fetch_chips(now=None):
    """最近 5 個交易日外資買賣超＋融資餘額。任一項抓不到該項為空，不編造。"""
    now = now or datetime.now(TAIPEI)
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
    anchor = now.replace(hour=9, minute=0, second=0, microsecond=0)
    if now.hour < 8:  # 凌晨手動觸發：歸屬前一天的早報
        anchor -= timedelta(days=1)
    pool, picked = pick_events(data, anchor)
    if len(picked) < 5:
        print(f"morning: 前24小時已判讀事件僅 {len(picked)} 件，保留舊早報")
        return None
    indices = fetch_indices()
    idx_lines = index_lines(indices)
    intraday = fetch_intraday()
    intra_lines = intraday_lines(intraday)
    try:
        chips = fetch_chips(now)
    except Exception as exc:
        print(f"morning: 台股籌碼抓取失敗略過 {exc}")
        chips = None
    chip_lines = chips_lines(chips)
    ev_lines = event_lines(picked)
    scores = [e.get("score") or 0 for e in pool]
    avg = sum(scores) / len(scores) if scores else 0
    bull = sum(1 for s in scores if s > 0.3)
    bear = sum(1 for s in scores if s < -0.3)
    stats = (f"前24小時共{len(pool)}件已判讀事件，利多{bull}件、利空{bear}件、"
             f"平均影響分{avg:+.2f}（正數利多、負數利空）。")
    allowed = allowed_numbers(ev_lines + idx_lines + intra_lines + chip_lines + [stats])
    window = (f"{(anchor - timedelta(hours=24)).strftime('%m/%d %H:%M')} 至 "
              f"{anchor.strftime('%m/%d %H:%M')}（台北時間）")
    base = (f"早報日期 {anchor.strftime('%Y-%m-%d')}，涵蓋 {window}。\n{stats}\n"
            "指數行情（統一為各市場前一交易日收盤，非盤中價）：\n" + "\n".join(idx_lines) +
 "\n日韓盤中快照（今日開盤後資訊，僅供日股/韓股內文使用）：\n" + "\n".join(intra_lines) +
            "\n台股籌碼（證交所盤後，僅供台股內文使用）：\n" + "\n".join(chip_lines) +
            "\n\n重要事件（影響分正數利多、負數利空）：\n" + "\n".join(ev_lines))

    # 單次生成整篇晨報（避免 3 次呼叫重複處理長 prompt，Actions 10 分鐘內完成）
    labels = {"偏多", "偏空", "中性", "分化", "中性偏多", "中性偏空"}
    def validate(obj):
        headline = clean(obj.get("headline"), 8, 60)
        article = clean(obj.get("article"), 240, 700)
        if not headline or not article:
            return None
        for sec in ("【昨日主軸】", "【四大市場】", "【今日展望】"):
            if sec not in article:
                print(f"morning: 文章缺 {sec}")
                return None
        markets = {}
        for k in ("us", "jp", "kr", "tw"):
            label = obj.get(k + "_label")
            if label not in labels:
                return None
            markets[k] = {"label": label}
        ok, bad = numbers_ok(headline + article, allowed, max_unmatched=3)
        if not ok:
            print(f"morning: 數字查核未過 {sorted(bad)[:6]}")
            return None
        return headline, article, markets

    prompt = (base + "\n\n請寫一篇簡潔有力的專業經理人晨報，輸出 JSON，欄位："
              "headline（一句話點出昨日主軸與今日氣氛，40字內）、"
              "article（全篇300到450字，短句、不要條列，分三節，節標題照抄，每節2到3句："
              "【昨日主軸】只挑最關鍵的一兩條主軸，串連因果與資金流向，給明確判斷；"
              "【四大市場】美股、日股、韓股、台股各一句（句首寫市場名），"
              "日股、韓股先提盤中快照走勢，寫法須帶今天日期讓讀者知道是今日晨報盤中而非昨日，例如「今日12/17盤中漲0.6%，扭轉昨日跌勢」（日期用快照的今日日期），再給判斷，盤中資料暫缺時只寫前收；美股結合前一交易日收盤與事件判斷，不要寫成盤中；台股結合前一交易日收盤、事件與台股籌碼判斷，帶一句籌碼方向（如外資連買或連賣、5日合計買超或賣超、融資增減），籌碼資料暫缺時不寫籌碼數字；證據不足就明說；"
              "【今日展望】未來一天傾向、催化劑與主要風險各一句，語氣保留，"
              "結尾提醒僅供參考、非投資建議）、"
              "us_label、jp_label、kr_label、tw_label（各市場短線判斷，"
              "只能是「偏多」「偏空」「中性」「分化」「中性偏多」「中性偏空」之一，"
              "須與文章內容一致）。")
    got = segment(prompt, validate, "晨報文章", 900)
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
        "events_text": section("【昨日主軸】", "【四大市場】"),
        "markets": markets,
        "outlook": section("【今日展望】"),
        "indices": {k: v for k, v in indices.items() if v},
 "intraday": {k: v for k, v in intraday.items() if v},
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
