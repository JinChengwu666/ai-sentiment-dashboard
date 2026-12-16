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
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data.json"
LLAMA_CLI = os.environ.get("LLAMA_CLI", "./llama/llama-cli")
MODEL_PATH = os.environ.get("MODEL_PATH", "./model.gguf")
MAX_PER_RUN = 24          # 每輪最多判讀件數，避免 Actions 跑太久
SCORE_SCALE = 0.5         # 4B 模型分數幅度系統性膨脹約 2 倍，程式端縮放校準
SCORE_CLAMP = 3.0

SYS = (
    "你是 AI 產業新聞判讀員。只輸出一個 JSON 物件，不要任何其他文字，不要 markdown 圍欄。\n"
    "欄位：title（簡化標題，繁體中文，25字內，掉贅字與媒體尾綴，保留主體、關鍵數字與方向）、"
    "score（影響分 -5 到 +5，一位小數的數字，正數利多、負數利空、0 中性）、"
    "rationale（一句判讀，繁體中文，40字內，說明利多或利空的理由，必須與 score 方向一致）。\n"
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


def judge_one(event):
    prompt = (f"新聞標題：{event.get('title', '')}\n"
              f"新聞摘要：{event.get('summary', '')}\n"
              "請判讀這則新聞對 AI 產業與相關股票的影響。")
    r = subprocess.run(
        [LLAMA_CLI, "-m", MODEL_PATH, "-t", "4", "-c", "2048",
         "--temp", "0.2", "-n", "300", "--no-display-prompt", "--single-turn",
         "-sys", SYS, "-p", prompt],
        capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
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
    return True


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    pending = [e for e in data.get("events", []) if is_pending(e)]
    if "--check" in sys.argv:
        print(len(pending))
        return 0
    if not pending:
        print("judge: 無未判讀事件，跳過")
        return 0
    todo = pending[:MAX_PER_RUN]
    judged = kept = 0
    for e in todo:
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
    if judged:
        DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(f"judge: 本輪判讀 {judged} 件、保留未判讀 {kept} 件、"
          f"待下一輪 {len(pending) - len(todo)} 件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
