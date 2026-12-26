#!/usr/bin/env python3
"""Build a patched EPG: fanmingming e.xml + CCTVCat schedules for the two
channels whose guide data fanmingming lacks.

- 黑龙江卫视：fanmingming 整周只有“暂无导播信息”占位条目。
- 重庆卫视：fanmingming 每天缺 08:24-12:00、12:49-17:47 两段（英雄剧场）。
CCTVCat（m.hul.hu）有这两台的完整节目表（与 fanmingming 其余条目
时间完全一致，属同一上游数据），用它替换这两台的全部 programme 条目，
其余频道原样保留。输出 epg/epg.xml，播单头 x-tvg-url 指向它。

失败时不抛异常（由调用方决定）：返回 False，播单构建不受影响。
"""
import datetime
import gzip
import html
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

FAN_EPG_URL = "https://raw.githubusercontent.com/fanmingming/live/main/e.xml"
# CCTVCat 每台一个 Service 页（HTML，H4 成对出现：台名 日期 时间 / 节目名）
CCTVCAT = {
    "黑龙江卫视": "https://m.hul.hu/cctvcat/v2/?Service=600002498",
    "重庆卫视": "https://m.hul.hu/cctvcat/v2/?Service=600002531",
}
UA = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15"}


def fetch_text(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return raw.decode("utf-8", errors="replace")


def parse_cctvcat(page):
    """Return [(channel, date, start_hhmmss, title)] from a CCTVCat page."""
    page = re.sub(r"<style.*?</style>", "", page, flags=re.S)
    h4s = [html.unescape(re.sub(r"<[^>]+>", "", h)).strip()
           for h in re.findall(r"<h4[^>]*>(.*?)</h4>", page, re.S)]
    out = []
    for i in range(0, len(h4s) - 1, 2):
        m = re.match(r"^(\S+)\s+(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})$", h4s[i])
        if m:
            out.append((m.group(1), m.group(2), m.group(3), h4s[i + 1]))
    return out


# 2026-12-24：港澳台组 57 台原只有凤凰资讯有节目信息（fanmingming 底表
# 只有凤凰中文/凤凰资讯两台港澳台相关）。从公开 EPG 源合并港澳台节目表：
# twepg（zzq1234567890/epg 繁体版，覆盖港澳台，时间 +0800 正确）为主，
# epg.pw HK/TW 为辅（RTHK 31-35、东森超视；其 XMLTV 时间数字是当地时间
# 但 offset 错写 +0000，合并时改回 +0800）。键为我方 tvg-id（与
# build_playlist.py 的 EPG_TVG_IDS 值一致），值为 (来源, 来源 channel id)。
# 无节目源未映射：亚洲武侠（FAST 轮播）、美亚C+、耀才财经、GOOD TV CH2、
# Supreme Master TV、Angel TV Chinese、Bread TV、新纪实；澳门莲花卫视
# 来源节目表停在 2026-12-20，映射保留、源恢复即自动有节目。
EXTRA_EPG_SOURCES = {
    "twepg": "https://github.com/zzq1234567890/epg/raw/refs/heads/main/twepg.xml.gz",
    "epgpw_hk": "https://epg.pw/xmltv/epg_HK.xml.gz",
    "epgpw_tw": "https://epg.pw/xmltv/epg_TW.xml.gz",
    "epgpw_cn": "https://epg.pw/xmltv/epg_CN.xml.gz",
}
HKMO_TW_EPG_MAP = {
    "无线新闻": ("twepg", "無線新聞(國際版)"),
    "RTHK31": ("epgpw_hk", "368550"),
    "RTHK32": ("epgpw_hk", "368551"),
    "RTHK33": ("epgpw_hk", "574571"),
    "RTHK34": ("epgpw_hk", "368553"),
    "RTHK35": ("epgpw_hk", "574572"),
    "TVB娱乐新闻台": ("twepg", "娛樂新聞台 (免費)"),
    "TVB无线星河": ("twepg", "TVB星河"),
    "TVB明珠台": ("twepg", "明珠台 (免費)"),
    "TVB翡翠台": ("twepg", "翡翠台"),
    "凤凰香港": ("twepg", "鳳凰香港"),
    "华丽翡翠台": ("twepg", "翡翠台(國際版)"),  # 东南亚版翡翠台信号
    "翡翠台北美版": ("twepg", "翡翠一台(TVB1)"),  # 北美版（含美加新闻）
    "HOY TV": ("twepg", "HOY 77"),
    "千禧经典台": ("twepg", "千禧經典台"),
    "天映频道": ("twepg", "CELESTIAL"),  # 21:00 临场决斗与官网排期一致
    "香港国际财经台": ("twepg", "HOY 76"),
    "HOY资讯台": ("twepg", "HOY 78"),
    "ViuTV": ("twepg", "ViuTV"),
    "澳视卫星": ("twepg", "澳門-Macau 96台"),
    "澳视澳门": ("twepg", "澳視澳門 91台"),
    "澳门体育": ("twepg", "澳門體育 93台"),
    "澳门综艺": ("twepg", "澳門綜藝 95台"),
    "澳门莲花卫视": ("twepg", "蓮花衛視"),
    "澳视葡文": ("twepg", "澳視葡文 92台"),
    "TVBS亚洲": ("twepg", "TVBS ASIA"),
    "东森超视": ("epgpw_tw", "456533"),
    "人间卫视": ("twepg", "人間衛視HD"),
    "TVBS新闻台": ("twepg", "TVBS新聞台"),
    "三立戏剧": ("twepg", "三立戲劇台HD"),
    "台视新闻": ("twepg", "台視新聞HD"),
    "GOOD TV CH1": ("twepg", "Good TV"),
    "NTD TV Asia-Pacific": ("twepg", "新唐人亞太台"),
    "唯心电视": ("twepg", "唯心電視HD"),
    "大立电视台": ("twepg", "大立電視台 HD"),
    "纬来精采": ("twepg", "緯來精采HD"),
    "大爱一台": ("twepg", "大愛電視HD"),
    "大爱二台": ("twepg", "大愛二台HD"),
    "东森财经新闻": ("twepg", "東森財經新聞台"),
    "客家电视": ("twepg", "客家電視HD"),
    "原住民电视": ("twepg", "原住民族電視HD"),
    "TTV": ("twepg", "台視HD"),
    "中天新闻": ("twepg", "中天新聞台"),
    "民视新闻": ("twepg", "民視新聞台HD"),
    "华视新闻": ("twepg", "華視新聞資訊HD"),
    "CNA": ("twepg", "CNA"),
    # 2026-12-26：央视/卫视缺口（fanmingming 底表无此四台）。
    # 大湾区卫视用 twepg 廣東大灣區衛視（epg.pw CN 同名条目实为职教台
    # 节目，错台不用）；海峡卫视用 epg.pw CN 590911（twepg 同 id 重复
    # 条目致节目翻倍）；农林卫视即陕西农林卫视；CETV-3 只有 epg.pw CN。
    "大湾区卫视": ("twepg", "廣東大灣區衛視"),
    "海峡卫视": ("epgpw_cn", "590911"),
    "农林卫视": ("twepg", "陝西農林"),
    "CETV3": ("epgpw_cn", "545955"),
}


def fetch_bytes(url, timeout=90):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def merge_hkmo_tw(root):
    """Merge HK/MO/TW programmes from EXTRA_EPG_SOURCES into root.

    Extra-source failure only skips that source; the base EPG still ships.
    """
    existing = {c.get("id") for c in root.findall("channel")}
    by_source = {}
    for our_id, (src, src_id) in HKMO_TW_EPG_MAP.items():
        by_source.setdefault(src, {})[src_id] = our_id
    cutoff = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y%m%d")
    for src, id_map in by_source.items():
        try:
            raw = fetch_bytes(EXTRA_EPG_SOURCES[src])
            if EXTRA_EPG_SOURCES[src].endswith(".gz"):
                raw = gzip.decompress(raw)
            src_root = ET.fromstring(raw)
        except Exception as e:
            print(f"patch_epg: {src} fetch/parse failed, skipped: {e}")
            continue
        added = 0
        seen = set()
        for prog in src_root.findall("programme"):
            our_id = id_map.get(prog.get("channel"))
            if not our_id:
                continue
            start = prog.get("start") or ""
            stop = prog.get("stop") or ""
            if start[:8] < cutoff:
                continue
            title_el = prog.find("title")
            title = (title_el.text or "").strip() if title_el is not None else ""
            if not title:
                continue
            key = (our_id, start[:14], title)
            if key in seen:
                continue
            seen.add(key)
            if src.startswith("epgpw"):
                # epg.pw 时间数字为当地时间、offset 错写 +0000，改回 +0800
                start = re.sub(r"\+0000$", "+0800", start)
                stop = re.sub(r"\+0000$", "+0800", stop)
            new_prog = ET.Element("programme", {
                "channel": our_id, "start": start, "stop": stop,
            })
            t = ET.SubElement(new_prog, "title", {"lang": "zh"})
            t.text = title
            root.append(new_prog)
            added += 1
            if our_id not in existing:
                ch = ET.Element("channel", {"id": our_id})
                dn = ET.SubElement(ch, "display-name", {"lang": "zh"})
                dn.text = our_id
                root.insert(0, ch)
                existing.add(our_id)
        print(f"patch_epg: {src}: merged {added} HK/MO/TW programmes")


def build(out_path="epg/epg.xml"):
    try:
        fan = fetch_text(FAN_EPG_URL)
    except Exception as e:
        print(f"patch_epg: fanmingming e.xml fetch failed: {e}")
        return False
    try:
        root = ET.fromstring(fan)
    except Exception as e:
        print(f"patch_epg: fanmingming e.xml parse failed: {e}")
        return False

    # gather CCTVCat entries per channel: [(datetime_str, title)]
    patched = {}
    for ch, url in CCTVCAT.items():
        try:
            entries = parse_cctvcat(fetch_text(url))
        except Exception as e:
            print(f"patch_epg: CCTVCat {ch} fetch failed: {e}")
            return False
        items = sorted((d.replace("-", "") + t.replace(":", ""), title)
                       for c, d, t, title in entries if c == ch)
        if len(items) < 10:
            print(f"patch_epg: CCTVCat {ch} only {len(items)} entries, aborting")
            return False
        patched[ch] = items
        print(f"patch_epg: {ch}: {len(items)} entries "
              f"{items[0][0][:8]}..{items[-1][0][:8]}")

    # drop fanmingming programmes for the two channels
    removed = 0
    for prog in list(root.findall("programme")):
        if prog.get("channel") in patched:
            root.remove(prog)
            removed += 1
    print(f"patch_epg: removed {removed} fanmingming programmes")

    # insert CCTVCat programmes (stop = next start; last one +60min)
    added = 0
    for ch, items in patched.items():
        for idx, (start, title) in enumerate(items):
            if idx + 1 < len(items):
                stop = items[idx + 1][0]
            else:
                # last entry: +60 min
                y, mo, d = int(start[0:4]), int(start[4:6]), int(start[6:8])
                hh, mm = int(start[8:10]), int(start[10:12])
                mm += 60
                hh += mm // 60
                mm %= 60
                stop = f"{y:04d}{mo:02d}{d:02d}{hh:02d}{mm:02d}00"
            prog = ET.Element("programme", {
                "channel": ch,
                "start": f"{start} +0800",
                "stop": f"{stop} +0800",
            })
            t = ET.SubElement(prog, "title", {"lang": "zh"})
            t.text = title
            root.append(prog)
            added += 1
    print(f"patch_epg: added {added} CCTVCat programmes")
    merge_hkmo_tw(root)

    # 瘦身：去掉 desc 并取消缩进（合并港澳台后文件约 8MB，API 推送 413；
    # 播放器只需要 channel/programme/title）
    _cutoff = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y%m%d")
    for prog in list(root.findall("programme")):
        if (prog.get("start") or "")[:8] < _cutoff:
            root.remove(prog)
            continue
        for desc in prog.findall("desc"):
            prog.remove(desc)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    tree = ET.ElementTree(root)
    tree.write(out_path, encoding="utf-8", xml_declaration=True)
    print(f"patch_epg: wrote {out_path}")
    return True


if __name__ == "__main__":
    ok = build(sys.argv[1] if len(sys.argv) > 1 else "epg/epg.xml")
    sys.exit(0 if ok else 1)
