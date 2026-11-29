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

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tree = ET.ElementTree(root)
    ET.indent(tree, space=" ")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)
    print(f"patch_epg: wrote {out_path}")
    return True


if __name__ == "__main__":
    ok = build(sys.argv[1] if len(sys.argv) > 1 else "epg/epg.xml")
    sys.exit(0 if ok else 1)
