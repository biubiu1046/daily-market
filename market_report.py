#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日行情播报：国际现货黄金 + A股主要指数，推送到微信（Server酱 Turbo）。

推送规则：
- 周末（周六/周日）：黄金与A股均休市 → 整天跳过，不推送。
- 工作日 + A股开市：黄金 + A股主要指数一起推。
- 工作日 + A股休市（国内节假日）：只推黄金，跳过A股（伦敦金照常交易）。

判断方式：用行情接口返回的 A股数据日期与今天比较，当天数据=开市，旧数据=休市。

数据源（均为公开接口，无需 key）：
- A股指数：腾讯财经 qt.gtimg.cn，失败时降级新浪
- 国际现货黄金：新浪财经 hf_XAU

用法：
  python market_report.py            # 抓取并推送
  python market_report.py --dry-run  # 只打印，不推送（本地测试用）
"""
import os
import sys
import json
import urllib.request
from datetime import datetime, timezone, timedelta, date

CST = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

INDEX_CODES = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
]


def http_get(url, headers=None, decode="utf-8", timeout=15):
    req = urllib.request.Request(url, headers=headers or UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(decode, errors="ignore")


def fetch_a_shares(today):
    """返回 (lines, note, trade_date)。trade_date 为数据对应日期，失败为 None。"""
    # 主源：腾讯
    try:
        raw = http_get(
            "https://qt.gtimg.cn/q=" + ",".join(c for c, _ in INDEX_CODES),
            decode="gbk",
        )
        lines, stamp = [], ""
        for code, name in INDEX_CODES:
            key = "v_%s=" % code
            if key not in raw:
                continue
            body = raw.split(key, 1)[1].split('"')[1]
            f = body.split("~")
            price, change, pct = f[3], f[31], f[32]
            stamp = f[30]  # 20261218120100
            lines.append(f"- {name}：{price}，{change}（{pct}%）")
        if lines:
            t = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=CST)
            note = "截至 " + t.strftime("%m-%d %H:%M")
            return lines, note, t.date()
    except Exception:
        pass

    # 备源：新浪（无精确日期字段，视作可推送，note 注明为最近交易日）
    try:
        sina_codes = ",".join("s_" + c for c, _ in INDEX_CODES)
        raw = http_get(
            "https://hq.sinajs.cn/list=" + sina_codes,
            headers={**UA, "Referer": "https://finance.sina.com.cn"},
            decode="gbk",
        )
        lines = []
        for (code, name), line in zip(INDEX_CODES, raw.strip().split("\n")):
            if '="' not in line:
                continue
            f = line.split('"')[1].split(",")
            # s_ 格式：名称,当前价,涨跌,涨跌幅,成交量,成交额
            if len(f) >= 4:
                lines.append(f"- {name}：{f[1]}，{f[2]}（{f[3]}%）")
        if lines:
            return lines, "截至最近交易日（新浪）", today
    except Exception:
        pass

    return [], "", None


def fetch_gold():
    """国际现货黄金，返回 (line, note) 或 (None, '')。"""
    try:
        raw = http_get(
            "https://hq.sinajs.cn/list=hf_XAU",
            headers={**UA, "Referer": "https://finance.sina.com.cn"},
            decode="gbk",
        )
        f = raw.split('"')[1].split(",")
        price = float(f[0])
        prev = float(f[7]) if f[7] else 0
        tm = f[6]
        if prev:
            diff = price - prev
            pct = diff / prev * 100
            sign = "+" if diff >= 0 else ""
            line = f"- 国际现货黄金（伦敦金）：{price:.2f} 美元/盎司，{sign}{diff:.2f}（{sign}{pct:.2f}%）"
        else:
            line = f"- 国际现货黄金（伦敦金）：{price:.2f} 美元/盎司"
        return line, "截至 " + tm
    except Exception:
        return None, ""


def build_message(now=None):
    """返回 (title, desp)；周末休市时返回 None 表示不推送。"""
    now = now or datetime.now(CST)
    today = now.date()

    # 周末：伦敦金与A股均休市，整天跳过
    if now.weekday() >= 5:
        return None

    gold_line, gold_note = fetch_gold()
    idx_lines, idx_note, trade_date = fetch_a_shares(today)

    desp = [f"**{now.strftime('%Y-%m-%d %H:%M')}**（北京时间）", "", "**黄金**"]
    if gold_line:
        desp += [gold_line]
        if gold_note:
            desp += [gold_note]
    else:
        desp += ["- 国际现货黄金：数据获取失败"]

    # A股当天开市才播报；节假日休市则跳过并说明
    if trade_date == today and idx_lines:
        desp += ["", "**A股主要指数**", *idx_lines]
        if idx_note:
            desp += [idx_note]
    else:
        desp += ["", "_今日A股休市（节假日），仅播报黄金_"]

    desp += ["", "_数据来源：新浪财经 / 腾讯财经，仅供参考_"]
    return f"早间行情 {now.strftime('%m-%d')}", "\n".join(desp)


def push(title, desp, key):
    url = f"https://sctapi.ftqq.com/{key}.send"
    data = json.dumps({"title": title, "desp": desp}).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={**UA, "Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8")


def main():
    result = build_message()
    if result is None:
        print("今日为周末休市日，跳过推送。")
        return
    title, desp = result
    print(title)
    print(desp)
    if "--dry-run" in sys.argv:
        print("\n[dry-run] 未推送")
        return
    key = os.environ.get("SERVERCHAN_SENDKEY", "")
    if not key:
        print("\n错误：未设置 SERVERCHAN_SENDKEY 环境变量", file=sys.stderr)
        sys.exit(1)
    print("\n推送结果：", push(title, desp, key))


if __name__ == "__main__":
    main()
