#!/usr/bin/env python3
"""免費開源小模型自動判讀：把 data.json 中未判讀（rationale 含「規則初評」）的事件
交給 GitHub Actions 內下載的 Qwen3-4B 模型判讀，程式端把關後寫回 data.json。

- 不用帳號、不用金鑰、不連外送資料（模型在本機跑）。
- 沒有未判讀事件時直接結束，不需要模型存在。
- `python3 judge.py --check` 只印出未判讀件數（workflow 用來決定是否還模型快取）。
- 模型判讀的事件加 judged_by:"model"，供之後人工/Muse 辨識與校正。
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data.json"
LLAMA_CLI = os.environ.get("LLAMA_CLI", "./llama/llama-cli")
MODEL_PATH = os.environ.get("MODEL_PATH", "./model.gguf")
MAX_PER_RUN = 36          # 每輪最多判讀件數（批次判讀後提高）
SHADOW_MAX_PER_RUN = 24   # 影子把關回填：已判讀但尚無 shadow_keep 者每輪補標件數
BATCH_SIZE = 6            # 一次 prompt 判讀幾則（省重複載入模型與 prompt 處理）
OVERVIEW_INTERVAL_MIN = 55  # 總覽（headline/stance/sectors/watchlist）重寫節流
TAIPEI = timezone(timedelta(hours=8))          # 每輪最多判讀件數，避免 Actions 跑太久
SCORE_SCALE = 0.5         # 4B 模型分數幅度系統性膨脹約 2 倍，程式端縮放校準
SCORE_CLAMP = 3.0

SYS = (
    "你是 AI 產業新聞判讀員。只輸出一個 JSON 物件，不要任何其他文字，不要 markdown 圍欄。\n"
    "欄位：title（簡化標題，繁體中文，25字內，掉贅字與媒體尾綴，保留主體、關鍵數字與方向）、"
    "score（影響分 -5 到 +5，一位小數的數字，正數利多、負數利空、0 中性）、"
    "rationale（一句判讀，繁體中文，40字內，說明利多或利空的理由，必須與 score 方向一致）、"
    "keep（布林值，是否合收錄標準）、keep_reason（繁體中文，20字內，keep 的理由）。\n"
    "收錄標準：只收對台股或 AI 供應鏈有實質衝擊或改變的事實型新聞。keep=false 的情況：無名專家或分析師意見、懸疑「恐」字推測、選股教學或甜甜價、ETF 換股配息、外匯走勢、物流航空簽署、地方 AI 獲獎或應用、單純油價漲跌、與台股無關的事件、北韓飛彈試射或中共繞台等例行動作（確實開戰、空襲、封鎖或供應鏈實質受影響才 keep=true）。具名大咖（川普、黃仁勳、鮑爾等）的具體政策或發言 keep=true。同一批新聞若與編號較小者是同一事件的重複報導、沒有新事實，keep=false，keep_reason 寫「重複報導」。\n"
    "全部使用繁體中文，禁止簡體字。不要編造標題與摘要沒有的數字。\n"
    "評分錨點：提前交付、簽署貿易協議、財報優於預期、訂單擴產、政策支持＝利多；"
    "股價重挫、法人大賣、出口管制升級、融資疑慮＝利空；"
    "延後付款、補貼利息、供應商墊款＝客戶資金吃緊的信用擴張風險，屬利空，不要判中性；"
    "軍用需求曝光＝升高出口管制與政治壓力，偏利空；文化交流、表揚活動等無實質產業影響＝中性或微幅。\n"
    "分數校準：一般新聞給 ±0.3 到 ±1.5；重大事件（大盤重挫、財報大幅超預期、重大政策）才超過 ±2；"
    "不要輕易給 0，除非真的與產業無關。\n"
    "標題或摘要出現「傳」「據報」「消息人士」「傳聞」等未經證實內容時，"
    "rationale 必須包含「未經證實」四個字。"
)

# 常見簡體字（與繁體不同形、繁體不會出現者），判讀句出現即視為不合格
SIMPLIFIED = set("这们为国时过进远运还对开关闭门问间图团圆园场坏块坚坛坝坠垄垒审宪宫宽宾导尘"
                 "网页现观规视觉频类项顺须顾预领头买卖实宝将专属层岁岗岛岭岳峡巩币帅师帐带帮"
                 "广庆庄应庙庞废异弃张弥弯弹强归当录彦彻径忆忧怀态怜总恋链锁销锋锐错锦键锣"
                 "锤锭锯锰镀镁镂镇镉镊镌镍镐镑镒镓镔镕镖镗镘镜镞镟镡镢镤镥镦镧镨镩镪镫镬镭镯镰"
                 "镲镳镴镵镶长么个万亿仅从仑仓仪们价众优伙会伞伟传伤伦伪体余佣侠侣侥侦侧侨"
                 "侩侪侬俭债倾偻偾偿储儿兑党兰关兴兹养兽内冈册写军农冯冲决况冻净凉减凑凛凤"
                 "凭凯击凿刘则刚创删刭刽刿剀剁剂剐剑剥剧劝办务动励劲劳势勋勐匮区医"
                 "华协单卖卢卤卧卫却厂厅历厉压厌厍厕厐厑厒厓厔厖厗厘厙厛厜厝厞原厠厡厢厣厤厥"
                 "厦厧厨厩厪厫厬厭厮厯厰厱厲厳厳厵厶厷厸厹厺去厼厽厾县叀叁参")
RUMOR_MARKERS = ("傳出", "傳聞", "據報", "消息人士", "傳", "爆料", "未經證實")


def is_pending(e):
    return "規則初評" in (e.get("rationale") or "")


def parse_model_json(text):
    """容錯解析：抓第一個 {...} 區塊，score 字串轉數字。失敗回 None。"""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    try:
        obj["score"] = float(obj.get("score"))
    except (TypeError, ValueError):
        return None
    return obj


SYS_BATCH = SYS.replace(
    "只輸出一個 JSON 物件，不要任何其他文字，不要 markdown 圍欄。\n"
    "欄位：title",
    "使用者會給多則編號新聞，逐則判讀。只輸出一個 JSON 陣列，不要任何其他文字，不要 markdown 圍欄。\n"
    "陣列每項欄位：n（新聞編號，整數，照抄）、title")


def parse_model_array(text):
    """容錯解析 JSON 陣列：stdout 含 prompt 回顯，逐個 '[' 位置嘗試 raw_decode，
    取第一個成功且為 dict 陣列者。失敗回 None。"""
    dec = json.JSONDecoder()
    for m in re.finditer(r"\[", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
            return obj
    return None


def judge_batch(events):
    """一次判讀一批（<=BATCH_SIZE 則），回 {index: obj}；解析不到的 index 不在 dict 內，
    由呼叫端退回逐則判讀補判。"""
    parts = []
    for i, e in enumerate(events, 1):
        parts.append(f"[{i}] 標題：{e.get('title', '')}\n    摘要：{e.get('summary', '')}")
    prompt = ("以下 " + str(len(events)) + " 則新聞，逐則判讀對 AI 產業與相關股票的影響，"
              "輸出 JSON 陣列，每項含 n（編號）、title、score、rationale、keep、keep_reason，"
              "編號不可缺漏或重複：\n\n" + "\n\n".join(parts))
    r = subprocess.run(
        [LLAMA_CLI, "-m", MODEL_PATH, "-t", "4", "-c", "6144",
         "--temp", "0.2", "-n", "1500", "--no-display-prompt", "--single-turn",
         "-sys", SYS_BATCH, "-p", prompt],
        capture_output=True, text=True, errors="replace", timeout=900,
        stdin=subprocess.DEVNULL)
    arr = parse_model_array(r.stdout)
    out = {}
    if arr:
        for item in arr:
            try:
                n = int(item.get("n"))
                item["score"] = float(item.get("score"))
            except (TypeError, ValueError):
                continue
            if 1 <= n <= len(events) and (n - 1) not in out:
                out[n - 1] = item
    return out


def judge_one(event):
    prompt = (f"新聞標題：{event.get('title', '')}\n"
              f"新聞摘要：{event.get('summary', '')}\n"
              "請判讀這則新聞對 AI 產業與相關股票的影響。")
    r = subprocess.run(
        [LLAMA_CLI, "-m", MODEL_PATH, "-t", "4", "-c", "2048",
         "--temp", "0.2", "-n", "300", "--no-display-prompt", "--single-turn",
         "-sys", SYS, "-p", prompt],
        capture_output=True, text=True, errors="replace", timeout=300, stdin=subprocess.DEVNULL)
    return parse_model_json(r.stdout)


def apply_judgement(event, obj):
    """把關並套用；不合格回 False（保留未判讀）。"""
    rationale = (obj.get("rationale") or "").strip()
    if not rationale:
        return False
    if any(ch in SIMPLIFIED for ch in rationale):
        return False
    try:
        raw = float(obj.get("score"))
    except (TypeError, ValueError):
        return False
    score = round(max(-SCORE_CLAMP, min(SCORE_CLAMP, raw * SCORE_SCALE)), 1)
    # 判讀句與分數方向矛盾 → 不套用
    if "利多" in rationale and score <= -0.3:
        return False
    if "利空" in rationale and score >= 0.3:
        return False
    # 傳聞件強制標示未經證實
    text = (event.get("title") or "") + (event.get("summary") or "")
    if any(m in text for m in RUMOR_MARKERS) and "未經" not in rationale:
        rationale = rationale.rstrip("。") + "，未經證實。"
    title = (obj.get("title") or "").strip()
    if title and len(title) <= 40 and not any(ch in SIMPLIFIED for ch in title):
        event["title"] = title
    event["score"] = score
    event["rationale"] = rationale
    event["judged_by"] = "model"
    # 影子把關（2026-12-30 使用者核准影子測試）：只標記不刪除、不影響顯示與統計
    keep = obj.get("keep")
    if isinstance(keep, bool):
        event["shadow_keep"] = keep
        reason = (obj.get("keep_reason") or "").strip()
        if reason and len(reason) <= 40 and not any(ch in SIMPLIFIED for ch in reason):
            event["shadow_reason"] = reason
    return True


OVERVIEW_SYS = (
    "你是 AI 產業行情看板的總覽撰寫員。依提供的近 5 天已判讀事件（分類、標題、影響分，"
    "正數利多、負數利空），重寫看板總覽。只輸出一個 JSON 物件，不要任何其他文字，不要 markdown 圍欄。\n"
    "欄位：headline（一句話整體判讀，繁體中文，50字內）、"
    "stance（物件，含 tw 與 us，各含 label 與 text；label 只能是「利多」「利空」「中性偏多」「中性偏空」「中性」之一，"
    "text 一句說明理由，60字內）、"
    "sectors（陣列，依序對應使用者給的名稱清單，每項含 name（照抄清單名稱）、"
    "stance（只能是「偏多」「偏空」「中性」「分化」「相對偏多」「相對偏空」之一）、text（一句說明，40字內））、"
    "watchlist（4 到 5 條後續觀察重點字串，每條 50 字內）。\n"
    "全部使用繁體中文，禁止簡體字。只能依據提供的事件寫，不得編造事件沒有的數字、公司或消息；"
    "事件不足以判斷的項目寫中性並說明證據有限。禁止聳動推測詞與懸疑式「恐」字說法：泡沫破裂、恐破、恐有、恐將、崩盤、危機、恐慌等，除非事件本身有明確數據或官方說法支撐；傾向理由要能對應到事件，寫具體因素不要空泛結論。"
    "地緣事件門檻：北韓飛彈試射、中共繞台軍演等多年例行動作不算重大地緣衝擊，不要寫進 headline、stance 或 watchlist 當地緣風險主軸；"
    "只有確實打起來（開戰、空襲、入侵、封鎖實施）或確實造成市場／供應鏈實質影響（油價飆升、航運中斷、制裁生效）才寫、才當地緣風險。"
)
STANCE_LABELS = {"利多", "利空", "中性偏多", "中性偏空", "中性"}
SECTOR_STANCES = {"偏多", "偏空", "中性", "分化", "相對偏多", "相對偏空", "中性偏多", "中性偏空"}
LABEL_ALIAS = {"偏多": "中性偏多", "偏空": "中性偏空"}  # 模型常這樣寫，正規化後再驗證



SHADOW_SYS = (
    "你是新聞收錄把關員。使用者會給多則編號新聞，逐則判斷是否合收錄標準。"
    "只輸出一個 JSON 陣列，不要任何其他文字，不要 markdown 圍欄。\n"
    "陣列每項欄位：n（新聞編號，整數，照抄）、keep（布林值）、keep_reason（繁體中文，20字內）。\n"
    "收錄標準：只收對台股或 AI 供應鏈有實質衝擊或改變的事實型新聞。keep=false：無名專家或分析師意見、"
    "懸疑「恐」字推測、選股教學或甜甜價、ETF 換股配息、外匯走勢、物流航空簽署、地方 AI 獲獎或應用、"
    "單純油價漲跌、與台股無關的事件、北韓飛彈試射或中共繞台等例行動作（確實開戰、空襲、封鎖或供應鏈實質受影響才 keep=true）。"
    "具名大咖（川普、黃仁勳、鮑爾等）的具體政策或發言 keep=true。"
    "同一批若與編號較小者是同一事件的重複報導、沒有新事實，keep=false，keep_reason 寫「重複報導」。全部繁體中文，禁止簡體字。"
)


def shadow_batch(events):
    """影子把關回填一批：只標 shadow_keep/shadow_reason，不刪、不改判讀。回成功標記件數。"""
    parts = []
    for i, e in enumerate(events, 1):
        parts.append(f"[{i}] 標題：{e.get('title', '')}\n    摘要：{e.get('summary', '')}")
    prompt = ("以下 " + str(len(events)) + " 則新聞，逐則判斷是否合收錄標準，"
              "輸出 JSON 陣列，每項含 n（編號）、keep、keep_reason，編號不可缺漏或重複：\n\n"
              + "\n\n".join(parts))
    r = subprocess.run(
        [LLAMA_CLI, "-m", MODEL_PATH, "-t", "4", "-c", "6144",
         "--temp", "0.2", "-n", "900", "--no-display-prompt", "--single-turn",
         "-sys", SHADOW_SYS, "-p", prompt],
        capture_output=True, text=True, errors="replace", timeout=900,
        stdin=subprocess.DEVNULL)
    arr = parse_model_array(r.stdout)
    done = 0
    if arr:
        seen = set()
        for item in arr:
            try:
                n = int(item.get("n"))
            except (TypeError, ValueError):
                continue
            if not (1 <= n <= len(events)) or n in seen:
                continue
            keep = item.get("keep")
            if not isinstance(keep, bool):
                continue
            seen.add(n)
            e = events[n - 1]
            e["shadow_keep"] = keep
            reason = (item.get("keep_reason") or "").strip()
            if reason and len(reason) <= 40 and not any(ch in SIMPLIFIED for ch in reason):
                e["shadow_reason"] = reason
            done += 1
    return done


def overview_due(data):
    ts = data.get("overview_updated_at")
    if not ts:
        return True
    try:
        last = datetime.strptime(ts, "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
    except (ValueError, TypeError):
        return True
    return datetime.now(TAIPEI) - last >= timedelta(minutes=OVERVIEW_INTERVAL_MIN)


def _clean(v, max_len):
    if not isinstance(v, str):
        return None
    v = v.strip()
    if not v or len(v) > max_len or any(ch in SIMPLIFIED for ch in v):
        return None
    return v


def rewrite_overview(data):
    """用小模型重寫總覽；把關通過才套用並回 True，失敗保留舊內容回 False。"""
    judged = [e for e in data.get("events", []) if not is_pending(e)]
    judged.sort(key=lambda e: (e.get("date", ""), e.get("time", "")), reverse=True)
    lines = [f"[{e.get('category','')}] {e.get('title','')}（{e.get('score',0):+.1f}）"
             for e in judged[:40]]
    names = [s.get("name", "") for s in data.get("sectors", [])]
    prompt = ("近 5 天已判讀事件（最新在前）：\n" + "\n".join(lines) +
              "\n\nsectors 名稱清單（依序照抄）：\n" + "\n".join(names) +
              "\n\n請重寫總覽。")
    r = subprocess.run(
        [LLAMA_CLI, "-m", MODEL_PATH, "-t", "4", "-c", "4096",
         "--temp", "0.3", "-n", "900", "--no-display-prompt", "--single-turn",
         "-sys", OVERVIEW_SYS, "-p", prompt],
        capture_output=True, text=True, errors="replace", timeout=600, stdin=subprocess.DEVNULL)
    m = re.search(r'\{\s*"headline"', r.stdout)  # stdout 含 prompt 回顯，從 headline 物件起解析
    if not m:
        return False
    try:
        obj, _ = json.JSONDecoder().raw_decode(r.stdout[m.start():])
    except json.JSONDecodeError:
        return False
    if not isinstance(obj, dict):
        return False
    headline = _clean(obj.get("headline"), 80)
    stance_in = obj.get("stance") or {}
    stance = {}
    for k in ("tw", "us"):
        item = stance_in.get(k) or {}
        label = LABEL_ALIAS.get(item.get("label"), item.get("label"))
        text = _clean(item.get("text"), 120)
        if label not in STANCE_LABELS or not text:
            return False
        stance[k] = {"label": label, "text": text}
    watch = obj.get("watchlist")
    if not isinstance(watch, list) or not 4 <= len(watch) <= 6:
        return False
    watch = [_clean(w, 120) for w in watch]
    if not headline or any(w is None for w in watch):
        return False
    # sectors：數量不符或任一不合格只放棄 sectors 部分，其餘照套
    sectors = None
    sec_in = obj.get("sectors")
    if isinstance(sec_in, list) and len(sec_in) == len(names) and names:
        cand = []
        for name, item in zip(names, sec_in):
            if not isinstance(item, dict):
                cand = None
                break
            text = _clean(item.get("text"), 120)
            if item.get("stance") not in SECTOR_STANCES or not text:
                cand = None
                break
            cand.append({"name": name, "stance": item["stance"], "text": text})
        sectors = cand
    data["headline"] = headline
    data["stance"] = stance
    data["watchlist"] = watch
    if sectors:
        data["sectors"] = sectors
    data["overview_updated_at"] = datetime.now(TAIPEI).strftime("%Y-%m-%d %H:%M")
    return True


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    pending = [e for e in data.get("events", []) if is_pending(e)]
    shadow_todo_all = [e for e in data.get("events", [])
                       if not is_pending(e) and not isinstance(e.get("shadow_keep"), bool)]
    due = overview_due(data)
    if "--check" in sys.argv:
        # workflow 以非 0 決定是否還原模型：未判讀 + 影子回填待標 + 總覽到期(1)
        print(len(pending) + len(shadow_todo_all) + (1 if due else 0))
        return 0
    # 新聞時間新到舊優先判讀（最新新聞對看板最重要；舊的下一輪補）
    pending.sort(key=lambda e: (e.get("date", ""), e.get("time", "")), reverse=True)
    todo = pending[:MAX_PER_RUN]
    judged = kept = 0
    for start in range(0, len(todo), BATCH_SIZE):
        batch = todo[start:start + BATCH_SIZE]
        try:
            results = judge_batch(batch)
        except Exception as exc:  # 整批失敗：退回逐則判讀
            print(f"judge: 批次判讀失敗，退回逐則 {exc}")
            results = {}
        for i, e in enumerate(batch):
            obj = results.get(i)
            if obj is None:  # 批次缺項/解析失敗 → 逐則補判，確保不漏
                try:
                    obj = judge_one(e)
                except Exception as exc:  # 模型缺失/逾時等：保留未判讀，不讓整輪失敗
                    print(f"judge: 判讀失敗保留未判讀《{e.get('title', '')[:30]}》{exc}")
                    kept += 1
                    continue
            if obj and apply_judgement(e, obj):
                judged += 1
                print(f"judge: 已判讀《{e['title']}》score={e['score']}")
            else:
                kept += 1
                print(f"judge: 把關未過保留未判讀《{e.get('title', '')[:30]}》")
    # 影子把關回填：已判讀但尚無 shadow_keep 者補標（只標記不刪除）
    shadow_todo_all.sort(key=lambda e: (e.get("date", ""), e.get("time", "")), reverse=True)
    shadow_done = 0
    for start in range(0, min(len(shadow_todo_all), SHADOW_MAX_PER_RUN), BATCH_SIZE):
        batch = shadow_todo_all[start:start + BATCH_SIZE]
        try:
            shadow_done += shadow_batch(batch)
        except Exception as exc:
            print(f"judge: 影子把關回填失敗，本輪跳過 {exc}")
            break
    if shadow_done:
        print(f"judge: 影子把關本輪標記 {shadow_done} 件（只標記不刪除）")
    overview_done = False
    if due:
        try:
            overview_done = rewrite_overview(data)
        except Exception as exc:  # 總覽失敗不影響事件判讀結果
            print(f"judge: 總覽重寫失敗保留舊內容 {exc}")
        print("judge: 總覽已重寫" if overview_done else "judge: 總覽把關未過保留舊內容")
    if judged or overview_done or shadow_done:
        DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(f"judge: 本輪判讀 {judged} 件、保留未判讀 {kept} 件、"
          f"待下一輪 {len(pending) - len(todo)} 件、總覽重寫 {'是' if overview_done else '否'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
