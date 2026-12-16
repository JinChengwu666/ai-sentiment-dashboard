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
from datetime import datetime, timedelta, timezone
from pathlib import Path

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

INDICES = [
    ("us_spx", "標普500", "^GSPC"),
    ("us_ixic", "那斯達克", "^IXIC"),
    ("jp", "日經225", "^N225"),
    ("kr", "韓國KOSPI", "^KS11"),
    ("tw", "台灣加權", "^TWII"),
]

SYS = (
    "你是專業財經早報撰寫員，服務 AI 產業行情看板。只輸出一個 JSON 物件，"
    "不要任何其他文字，不要 markdown 圍欄。全部使用繁體中文，禁止簡體字。"
    "只能依據使用者提供的事件與指數數字寫作，嚴禁編造未提供的數字、公司、消息或日期；"
    "數字要照抄提供的值。傳聞性事件要標明未經證實。"
    "口吻如專業經理人晨報：有觀點、有取捨、串連事件之間的因果與資金流向，寫成連貫段落，不要條列、不要逐則流水帳、不要把所有事件都寫進去；先結論後理由；預測用「傾向」「留意」等保留語氣，"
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


def fetch_index(symbol):
    """Yahoo 公開圖表資料（免金鑰）：最新價、近 5 日收盤。失敗回 None。"""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?range=7d&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        result = json.load(resp)["chart"]["result"][0]
    closes = [c for c in result["indicators"]["quote"][0]["close"] if c]
    price = result["meta"]["regularMarketPrice"]
    if not closes or not price:
        return None
    series = closes[-5:]
    series[-1] = price
    chg1 = (series[-1] / series[-2] - 1) * 100 if len(series) >= 2 else None
    chg5 = (series[-1] / series[0] - 1) * 100 if len(series) >= 2 else None
    return {"price": round(price, 2), "chg1": round(chg1, 2) if chg1 is not None else None,
            "chg5": round(chg5, 2) if chg5 is not None else None}


def fetch_indices():
    out = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch_index, sym): key for key, _, sym in INDICES}
        for fut, key in futs.items():
            try:
                out[key] = fut.result(timeout=30)
            except Exception as exc:
                print(f"morning: 指數 {key} 抓取失敗略過 {exc}")
                out[key] = None
    return out


def index_lines(indices):
    lines = []
    for key, label, _ in INDICES:
        v = indices.get(key)
        if v:
            lines.append(f"{label}：{v['price']:,.2f}點，單日{v['chg1']:+.2f}%，近5日{v['chg5']:+.2f}%")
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
    ev_lines = event_lines(picked)
    scores = [e.get("score") or 0 for e in pool]
    avg = sum(scores) / len(scores) if scores else 0
    bull = sum(1 for s in scores if s > 0.3)
    bear = sum(1 for s in scores if s < -0.3)
    stats = (f"前24小時共{len(pool)}件已判讀事件，利多{bull}件、利空{bear}件、"
             f"平均影響分{avg:+.2f}（正數利多、負數利空）。")
    allowed = allowed_numbers(ev_lines + idx_lines + [stats])
    window = (f"{(anchor - timedelta(hours=24)).strftime('%m/%d %H:%M')} 至 "
              f"{anchor.strftime('%m/%d %H:%M')}（台北時間）")
    base = (f"早報日期 {anchor.strftime('%Y-%m-%d')}，涵蓋 {window}。\n{stats}\n"
            "指數行情（最新）：\n" + "\n".join(idx_lines) +
            "\n\n重要事件（影響分正數利多、負數利空）：\n" + "\n".join(ev_lines))

    # 單次生成整篇晨報（避免 3 次呼叫重複處理長 prompt，Actions 10 分鐘內完成）
    labels = {"偏多", "偏空", "中性", "分化", "中性偏多", "中性偏空"}
    def validate(obj):
        headline = clean(obj.get("headline"), 10, 80)
        article = clean(obj.get("article"), 500, 2400)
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

    prompt = (base + "\n\n請寫一篇專業經理人晨報文章，輸出 JSON，欄位："
              "headline（一句話點出昨日主軸與今日氣氛，50字內）、"
              "article（整篇文章，750到1000字，連貫段落、不要條列，分三節，節標題照抄："
              "【昨日主軸】挑兩三條最關鍵主軸串連因果與資金流向，給判斷，不要逐則流水帳；"
              "【四大市場】依序寫美股、日股、韓股、台股各一段（段首寫市場名），"
              "先指數表現再結合事件分析、給短線走勢判斷，相關事件不足的市場明說證據有限；"
              "【今日展望】未來一天傾向預測、催化劑與主要風險，語氣保留，"
              "結尾提醒僅供參考、非投資建議）、"
              "us_label、jp_label、kr_label、tw_label（各市場短線判斷，"
              "只能是「偏多」「偏空」「中性」「分化」「中性偏多」「中性偏空」之一，"
              "須與文章內容一致）。")
    got = segment(prompt, validate, "晨報文章", 1550)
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
