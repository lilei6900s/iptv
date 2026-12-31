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
# 无节目源未映射：美亚C+、耀才财经、GOOD TV CH2、
# Supreme Master TV、Angel TV Chinese、Bread TV、新纪实；澳门莲花卫视
# 来源节目表停在 2026-12-20，映射保留、源恢复即自动有节目。
# 值: (URL, offset_fix)。offset_fix 非 None 时把 programme 时间尾部
# offset 替换为该值（数字不动）：epg.pw 整国包数字为北京时间、offset
# 错写 +0000；epgshare VN1 数字为越南当地时间、offset 错写 -0600。
# epg.pw 单台 API 数字为 UTC、+0000 正确，offset_fix=None 不改。
EXTRA_EPG_SOURCES = {
    "twepg": ("https://github.com/zzq1234567890/epg/raw/refs/heads/main/twepg.xml.gz", None),
    "epgpw_hk": ("https://epg.pw/xmltv/epg_HK.xml.gz", "+0800"),
    "epgpw_tw": ("https://epg.pw/xmltv/epg_TW.xml.gz", "+0800"),
    "epgpw_cn": ("https://epg.pw/xmltv/epg_CN.xml.gz", "+0800"),
    "epgpw_api_452935": ("https://epg.pw/api/epg.xml?channel_id=452935", None),
    "epgpw_api_577080": ("https://epg.pw/api/epg.xml?channel_id=577080", None),
    "epgpw_api_7374": ("https://epg.pw/api/epg.xml?channel_id=7374", None),
    "epgpw_api_7501": ("https://epg.pw/api/epg.xml?channel_id=7501", None),
    "epgpw_ca": ("https://epg.pw/xmltv/epg_CA.xml.gz", "+0800"),
    "epgpw_jp": ("https://epg.pw/xmltv/epg_JP.xml.gz", "+0800"),
    "epgpw_us": ("https://epg.pw/xmltv/epg_US.xml.gz", "+0800"),
    "epgpw_gb": ("https://epg.pw/xmltv/epg_GB.xml.gz", "+0800"),
    "epgpw_fr": ("https://epg.pw/xmltv/epg_FR.xml.gz", "+0800"),
    "epgshare_kr1": ("https://epgshare01.online/epgshare01/epg_ripper_KR1.xml.gz", None),
    "epgshare_ph2": ("https://epgshare01.online/epgshare01/epg_ripper_PH2.xml.gz", None),
    "epgshare_th1": ("https://epgshare01.online/epgshare01/epg_ripper_TH1.xml.gz", None),
    "epgshare_vn1": ("https://epgshare01.online/epgshare01/epg_ripper_VN1.xml.gz", "+0700"),
    "iptvepg_ph": ("https://iptv-epg.org/files/epg-ph.xml.gz", None),
    "iptvepg_sg": ("https://iptv-epg.org/files/epg-sg.xml.gz", None),
    "iptvepg_vn": ("https://iptv-epg.org/files/epg-vn.xml.gz", None),
    "karenda": ("https://github.com/karenda-jp/etc/raw/refs/heads/main/guides.xml", None),
    "koreatv_epg": ("https://kenpark76.github.io/koreatvEPG.xml", None),
    "loccc": ("https://epg.cdn.loc.cc/xml", None),
    "openepg_vn": ("https://www.open-epg.com/files/vietnam.xml", None),
    "pp112114": ("https://epg.112114.xyz/pp.xml", None),
    "src136605": ("https://epg.136605.xyz/9days.xml.gz", None),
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
    "亚洲武侠": ("twepg", "TVB功夫台"),  # Asian Action=TVB功夫台，2026-12-30 帧验节目名与排期一致
    "天映频道": ("twepg", "CELESTIAL"),  # 21:00 临场决斗与官网排期一致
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
    "海峡卫视": ("pp112114", "海峡卫视"),  # 2026-12-30 epgpw 590911滞后一天只有12-29；pp112114有当天全天
    "农林卫视": ("src136605", "209"),  # 2026-12-31 twepg 陝西農林停在12-30，src136605有今明
    "CETV3": ("epgpw_cn", "545955"),
}

# 2026-12-26：其余分组（地方台/日本/韩国/新加坡/泰国/越南/菲律宾/
# 其他）EPG 映射，键为我方 tvg-id，值为 (来源, 来源 channel id)。
# 逐台核验记录见 diag-epg-rest-groups-2026-12-26；无源台不映射
# （县区级地方台、FAST 轮播、地方加盟台等公开源无节目表）。
REST_EPG_MAP = {
    "广东珠江": ("twepg", "廣東珠江"),
    "广东体育": ("twepg", "廣東體育"),
    "广东新闻": ("twepg", "廣東新聞"),
    "广东民生": ("twepg", "廣東民生"),
    "广州综合": ("loccc", "132"),
    "浙江钱江": ("twepg", "浙江錢江都市"),
    "浙江经济生活": ("twepg", "浙江經濟"),
    "浙江教育": ("twepg", "浙江科教"),
    "浙江民生": ("twepg", "浙江民生"),
    "浙江新闻": ("twepg", "浙江新聞"),
    "浙江少儿": ("twepg", "浙江少兒"),
    "之江纪录": ("src136605", "244"),
    "浙江国际": ("twepg", "浙江國際"),
    "浙江数码时代": ("twepg", "浙江數碼時代"),
    "浙江公共新闻": ("pp112114", "浙江公共新闻"),
    "北京新闻": ("src136605", "835"),
    "北京科教": ("src136605", "81"),
    "上海第一财经": ("twepg", "第一財經"),
    "新闻综合": ("loccc", "150"),
    "重庆新闻": ("loccc", "101"),
    "苏州4k": ("loccc", "191"),
    "苏州文化生活": ("loccc", "190"),
    "苏州生活资讯": ("loccc", "192"),
    "苏州社会经济": ("loccc", "193"),
    "辽宁影视剧": ("loccc", "246"),
    "辽宁教育青少": ("loccc", "247"),
    "辽宁生活": ("loccc", "248"),
    "辽宁经济": ("loccc", "249"),
    "广西新闻": ("twepg", "廣西新聞頻道"),
    "广西国际": ("twepg", "廣西國際頻道"),
    "福建新闻": ("src136605", "33"),
    "吉林乡村": ("loccc", "265"),
    "天津体育": ("loccc", "283"),
    "东莞新闻综合": ("src136605", "415"),
    "中华特产": ("loccc", "348"),
    "南京十八": ("src136605", "142"),
    "南京教科": ("src136605", "143"),
    "南京新闻综合": ("src136605", "141"),
    "南通新闻综合": ("src136605", "191"),
    "哈尔滨影视": ("src136605", "808"),
    "哈尔滨新闻综合": ("src136605", "806"),
    "哈尔滨生活": ("src136605", "807"),
    "四川科教": ("loccc", "85"),
    "广州新闻": ("src136605", "405"),
    "河北农民": ("loccc", "289"),  # 2026-12-31 twepg河北三農无节目，loccc河北三农有当天
    "河北影视": ("pp112114", "河北影视"),
    "河北经济": ("loccc", "292"),  # loccc河北经济生活
    "河北都市": ("loccc", "293"),
    "淮安新闻综合": ("src136605", "177"),
    "福建综合": ("src136605", "30"),
    "西宁新闻综合": ("pp112114", "西宁综合"),
    "西安新闻": ("loccc", "227"),
    "西安都市": ("loccc", "228"),
    "辽宁体育": ("loccc", "243"),
    "辽宁公共": ("loccc", "244"),
    "辽宁北方": ("loccc", "245"),
    "辽宁都市": ("loccc", "250"),
    "连云港新闻综合": ("src136605", "171"),
    "陕西体育休闲": ("src136605", "853"),
    "陕西新闻资讯": ("src136605", "852"),
    "陕西秦腔": ("twepg", "陝西秦腔頻道"),
    "陕西都市青春": ("twepg", "陝西都市青春"),
    "陕西银龄": ("src136605", "849"),
    "QTV-3": ("pp112114", "青岛tv3"),
    "QTV-1": ("pp112114", "青岛tv1"),
    "QTV-2": ("pp112114", "青岛tv2"),
    "QTV-4": ("pp112114", "青岛tv4"),
    "QTV-5": ("pp112114", "青岛tv5"),
    "QTV-6": ("pp112114", "青岛tv6"),
    "南国都市": ("loccc", "130"),
    "新视觉HD": ("loccc", "365"),
    "CNNj (1080p)": ("karenda", "CNNj_jp"),
    "Disney Channel (Japan)": ("karenda", "ディズニー・チャンネル_jp"),
    "Fuji TV [Not 24/7]": ("karenda", "フジテレビ_jp"),
    "GSTV (720p)": ("karenda", "ジュエリー☆GSTV_jp"),
    "MTV (Japan)": ("karenda", "MTV_jp"),
    "NHK综合电视台 (1080i)": ("karenda", "NHK山形・総合_jp"),
    "日本电视台": ("karenda", "日本テレビ_jp"),
    "TV Asahi [Not 24/7]": ("karenda", "テレビ朝日_jp"),
    "东京电视台": ("karenda", "テレ東_jp"),
    "气象新闻台 (720p)": ("karenda", "rch_45"),
    "日本TBS电视台": ("karenda", "TBS_jp"),
    "日本时代剧TV": ("karenda", "FastTV_samri"),
    "日本亚洲娱乐台": ("karenda", "FastTV_asdrm"),
    "LeminoTV": ("karenda", "FastTV_comdy"),
    "Animax FREE": ("karenda", "FastTV_kids"),
    "KBS1": ("epgshare_kr1", "KBS1.kr"),
    "KBS2": ("epgshare_kr1", "KBS2.kr"),
    "MBC": ("epgshare_kr1", "MBC.kr"),
    "tvN": ("epgshare_kr1", "tvN.kr"),
    "JTBC": ("epgshare_kr1", "JTBC.kr"),
    "ENA": ("epgshare_kr1", "ENA.kr"),
    "OCN": ("epgshare_kr1", "OCN.kr"),
    "阿里郎": ("epgshare_kr1", "아리랑TV.kr"),
    "韩国佛教电视台 (1080p)": ("epgshare_kr1", "BBS.불교방송.kr"),
    "BTN佛教电视台 (1080p)": ("epgshare_kr1", "BTN불교TV.kr"),
    "Channel A [Geo-blocked]": ("epgshare_kr1", "채널A.kr"),
    "韩国EBS1台 (400p) [Not 24/7]": ("epgshare_kr1", "EBS.kr"),
    "韩国EBS2台 (400p) [Not 24/7]": ("koreatv_epg", "2438226.naver"),
    "韩国EBS英语台 (400p) [Not 24/7]": ("epgshare_kr1", "EBS.English.kr"),
    "韩国EBS Plus 1台 (400p)": ("epgshare_kr1", "EBS플러스1.kr"),
    "韩国EBS Plus 2台 (400p)": ("epgshare_kr1", "EBS플러스2.kr"),
    "韩国国防电视台 (1080p) [Not 24/7]": ("epgshare_kr1", "KFN.kr"),
    "HLQS-DTV (540p) [Not 24/7]": ("epgshare_kr1", "OBS.kr"),
    "韩国政策电视台 (1080p)": ("epgshare_kr1", "KTV.kr"),
    "NBS (720p)": ("epgshare_kr1", "NBS한국농업방송.kr"),
    "OUN (1080p)": ("epgshare_kr1", "OUN.kr"),
    "TV朝鲜2台 (720p)": ("epgshare_kr1", "TVCHOSUN2.kr"),
    "TV朝鲜 (720p)": ("epgshare_kr1", "TV조선.kr"),
    "WBC TV (1080p)": ("epgshare_kr1", "복지TV.kr"),
    "新加坡8频道 (720p)": ("iptvepg_sg", "Ch8.sg"),
    "新加坡U频道 (720p)": ("iptvepg_sg", "ChU.sg"),
    "CNA亚洲新闻台 (1080p) [Geo-blocked]": ("iptvepg_sg", "CNA.sg"),
    "CNA原创纪录片 (1080p)": ("iptvepg_sg", "cnaoriginals.sg"),
    "泰国3台 (576p)": ("epgshare_th1", "TH.-.3HD.th"),
    "阿玛林电视台 (576p)": ("epgshare_th1", "TH.-.AMARIN.th"),
    "泰国8台 (576p)": ("epgshare_th1", "TH.-.CH8.th"),
    "T Sports 7 (240p)": ("epgshare_th1", "TH.-.T.SPORT.7.th"),
    "泰叻电视台 (576p)": ("epgshare_th1", "TH.-.TRATH.th"),
    "Workpoint TV (576p)": ("epgshare_th1", "TH.-.WORKPOINT.th"),
    "亚洲美食频道 (1080p)": ("openepg_vn", "AsianFoodNetwork.vn"),
    "金瓯电视台 (720p) [Geo-blocked]": ("openepg_vn", "CaMau.vn"),
    "芹苴电视台2台 (1080p)": ("epgshare_vn1", "Cần.Thơ.TV2.vn"),
    "芹苴电视台3台 (1080p)": ("epgshare_vn1", "Cần.Thơ.TV3.vn"),
    "芹苴电视台 (1080p)": ("iptvepg_vn", "CANTHO.vn"),
    "高平电视台 (720p)": ("openepg_vn", "CaoBNgTV.vn"),
    "岘港电视台1台 (1080p) [Not 24/7]": ("openepg_vn", "DaNNg1.vn"),
    "岘港电视台2台 (1080p) [Not 24/7]": ("openepg_vn", "DaNNg2.vn"),
    "奠边电视台 (1080p)": ("openepg_vn", "DiNBienTV.vn"),
    "嘉莱电视台 (720p)": ("epgshare_vn1", "Gia.Lai.TV.vn"),
    "胡志明电视台5台 (1080p)": ("epgshare_vn1", "HTV5.vn"),
    "胡志明电视台7台 (1080p)": ("iptvepg_vn", "HTV7.vn"),
    "HTVC电影台 (720p)": ("iptvepg_vn", "HTVCPhimTruyen.vn"),
    "HTVC女性台 (720p)": ("openepg_vn", "HTVPhN.vn"),
    "谅山电视台 (720p) [Geo-blocked]": ("openepg_vn", "LNgSNTV.vn"),
    "ON BiBi (1080p)": ("epgshare_vn1", "ON.Bibi.HD.vn"),
    "ON Cine": ("openepg_vn", "ONCine.vn"),
    "ON E Channel (1080p)": ("epgshare_vn1", "ON.E.Channel.vn"),
    "ON资讯台 (1080p)": ("epgshare_vn1", "ON.InfoTV.HD.vn"),
    "ON少儿台 (720p)": ("openepg_vn", "ONKids.vn"),
    "ON生活台 (720p)": ("openepg_vn", "ONLife.vn"),
    "ON电影台 (720p)": ("openepg_vn", "ONMOVIES.vn"),
    "ON音乐台 (1080p)": ("openepg_vn", "ONMUSIC.vn"),
    "ON时尚台 (1080p)": ("openepg_vn", "ONStyleTV.vn"),
    "ON潮流台 (1080p)": ("epgshare_vn1", "ON.Trending.HD.vn"),
    "ON Vie电视剧台 (1080i)": ("iptvepg_vn", "VTVCab19-VIEDRAMAS.vn"),
    "ON Vie娱乐台 (1080p)": ("epgshare_vn1", "ON.Vie.Giải.trí.vn"),  # 2026-12-30 openepg停12-29；epgshare有12-30
    "户外频道 (1080p)": ("openepg_vn", "Outdoor.vn"),
    "SCTV2台 (720p)": ("openepg_vn", "SCTV2.vn"),
    "SCTV3台 (720p)": ("openepg_vn", "SCTV3.vn"),
    "SCTV6台 (720p)": ("iptvepg_vn", "SCTV6.vn"),
    "SCTV7台 (720p)": ("openepg_vn", "SCTV7.vn"),
    "SCTV11台 (720p)": ("openepg_vn", "SCTV11.vn"),
    "SCTV12台 (720p)": ("epgshare_vn1", "SCTV12.vn"),
    "SCTV14台 (720p)": ("openepg_vn", "SCTV14.vn"),
    "SCTV16台 (720p)": ("openepg_vn", "SCTV16.vn"),
    "SCTV18台 (720p)": ("openepg_vn", "SCTV18.vn"),
    "太原电视台 (720p)": ("iptvepg_vn", "THAINGUYEN.vn"),
    "前江电视台 (540p)": ("openepg_vn", "TiNGiang.vn"),
    "永隆电视台1台 (720p)": ("iptvepg_vn", "VINHLONG1.vn"),
    "永隆电视台4台 (720p)": ("openepg_vn", "VinhLong4.vn"),
    "永隆电视台5台 (1080p)": ("epgshare_vn1", "Vĩnh.Long.5.vn"),
    "越南电视台1台 (720p)": ("iptvepg_vn", "VTV1.vn"),
    "越南电视台2台 (1080p)": ("iptvepg_vn", "VTV2.vn"),
    "越南电视台3台 (720p)": ("iptvepg_vn", "VTV3.vn"),
    "越南电视台4台 (720p)": ("iptvepg_vn", "VTV4.vn"),
    "越南电视台5台 (720p)": ("iptvepg_vn", "VTV5.vn"),
    "越南电视台5台西南部 (1080p)": ("openepg_vn", "VTV5TayNamB.vn"),
    "越南电视台5台西原 (1080p)": ("iptvepg_vn", "VTV5TayNguyen.vn"),
    "越南电视台7台 (720p)": ("iptvepg_vn", "VTV7.vn"),
    "越南电视台8台 (720p)": ("iptvepg_vn", "VTV8.vn"),
    "越南电视台9台 (720p)": ("iptvepg_vn", "VTV9.vn"),
    "越南电视台10台 (720p)": ("iptvepg_vn", "VTV6.vn"),
    "纪实科教": ("pp112114", "纪实科教"),
# 2026-12-27：美英法三组新增台 EPG（epg.pw US/GB/FR 包，逐台核
    # 今天有节目；FAST台/无源台不映射：ION Plus/Hallmark/ET/MovieSphere
    # 美英、GREAT浪漫/BBC剧集/True Crime/喜剧中心、Sony One两台/队报）。
    "美国公共电视台 PBS (720p)": ("epgpw_us", "465245"),
    "Bounce XL娱乐台 (720p)": ("epgpw_us", "465292"),
    "Grit Xtra西部台 (720p)": ("epgpw_us", "465117"),
    "彗星电影台 Comet (720p)": ("epgpw_us", "465305"),
    "Buzzr游戏综艺台 (720p)": ("epgpw_us", "473210"),
    "Laff More喜剧台 (720p)": ("epgpw_us", "496614"),
    "游戏秀频道 Game Show Network (720p)": ("epgpw_us", "464810"),
    "CBS新闻24/7 (720p)": ("epgpw_us", "464941"),
    "BBC一台 BBC One (1080p)": ("epgpw_gb", "12249"),
    "BBC二台 BBC Two (720p)": ("epgpw_gb", "12499"),
    "BBC四台 BBC Four (1080p)": ("epgpw_gb", "12300"),
    "第四频道 Channel 4 (720p)": ("epgpw_gb", "12113"),
    "GREAT!电影台 GREAT! movies (1080p)": ("epgpw_gb", "12143"),
    "BBC新闻台 BBC News (720p)": ("epgpw_gb", "12162"),
    "法国二台 France 2 (1080p)": ("epgpw_fr", "55812"),
    "法国一台 TF1 (720p)": ("epgpw_fr", "443174"),
    "法德文化台 Arte (1080p)": ("epgpw_fr", "55730"),
    "M6综合台 M6 (1080p)": ("epgpw_fr", "485681"),
    "TV5Monde法语台 (720p)": ("epgpw_fr", "54020"),
    "W9娱乐台 (1080p)": ("epgpw_fr", "55815"),
    "TMC娱乐台 (1080p)": ("epgpw_fr", "55851"),
    "CStar娱乐台 (1080p)": ("epgpw_fr", "55905"),
    "RMC故事台 RMC Story (1080p)": ("epgpw_fr", "54996"),
    "RMC探索台 RMC Découverte (1080p)": ("epgpw_fr", "54916"),
    "欧洲新闻法语台 Euronews (720p)": ("epgpw_fr", "52000"),
    "法国24英语台 France 24 (720p)": ("epgpw_fr", "443227"),
    "ABC News Live": ("epgpw_us", "465150"),
    "Bloomberg Asia": ("epgpw_hk", "410308"),
    "CBC News": ("epgpw_ca", "470695"),
    "Newsmax": ("epgpw_us", "464863"),
    "Pet Club TV": ("twepg", "Pet Club TV"),
    "RT Doc-Русский（俄语纪录）": ("epgpw_api_7501", "7501"),
    "RT Documentary（英语纪录）": ("epgpw_api_7374", "7374"),
    "Trace Sports": ("epgpw_tw", "370207"),
    "Wild Earth": ("epgpw_api_452935", "452935"),
    "WionNews": ("epgpw_api_577080", "577080"),
    "QVC (Japan) (1080p)": ("epgpw_jp", "10777"),
    "Shop Channel (1080p) [Not 24/7]": ("epgpw_jp", "10724"),
    "CJ OnStyle (540p)": ("epgshare_kr1", "CJ.온스타일.kr"),
    "CJ OnStyle+ (540p)": ("epgshare_kr1", "CJ.온스타일플러스.kr"),
    "Gongyoung Home Shopping (720p)": ("epgshare_kr1", "공영쇼핑.kr"),
    "GS My Shop (1080p)": ("epgshare_kr1", "GS.MY.SHOP.kr"),
    "GS Shop (1080p)": ("epgshare_kr1", "GS.SHOP.kr"),
    "Home & Shopping (720p)": ("epgshare_kr1", "홈&쇼핑.kr"),
    "Hyundai Home Shopping (720p)": ("epgshare_kr1", "현대홈쇼핑.kr"),
    "Hyundai Home Shopping + Shop (720p)": ("epgshare_kr1", "현대홈쇼핑+Shop.kr"),
    "Lotte Home Shopping (720p)": ("epgshare_kr1", "롯데홈쇼핑.kr"),
    "Shopping NT (720p)": ("epgshare_kr1", "쇼핑엔티.kr"),
    "W Shopping (720p)": ("epgshare_kr1", "W쇼핑.kr"),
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
    for our_id, (src, src_id) in {**HKMO_TW_EPG_MAP, **REST_EPG_MAP}.items():
        by_source.setdefault(src, {}).setdefault(src_id, []).append(our_id)
    cutoff = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y%m%d")
    horizon = (datetime.date.today() + datetime.timedelta(days=1)).strftime("%Y%m%d")
    for src, id_map in by_source.items():
        src_url, offset_fix = EXTRA_EPG_SOURCES[src]
        try:
            raw = fetch_bytes(src_url)
            if src_url.endswith(".gz") or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            src_root = ET.fromstring(raw)
        except Exception as e:
            print(f"patch_epg: {src} fetch/parse failed, skipped: {e}")
            continue
        added = 0
        seen = set()
        for prog in src_root.findall("programme"):
            our_ids = id_map.get(prog.get("channel"))
            if not our_ids:
                continue
            start = prog.get("start") or ""
            stop = prog.get("stop") or ""
            if start[:8] < cutoff or start[:8] > horizon:
                continue
            title_el = prog.find("title")
            title = (title_el.text or "").strip() if title_el is not None else ""
            if not title or title in ("精彩节目", "电视节目", "暂无导播信息",
                                      "편성예정 입니다") or title.startswith("暂无"):
                continue
            if offset_fix:
                start = re.sub(r"\s*[+-]\d{4}$", " " + offset_fix, start)
                stop = re.sub(r"\s*[+-]\d{4}$", " " + offset_fix, stop)
            for our_id in our_ids:
                key = (our_id, start[:14], title)
                if key in seen:
                    continue
                seen.add(key)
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
        print(f"patch_epg: {src}: merged {added} programmes")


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
    _today = datetime.date.today()
    _horizon = (_today + datetime.timedelta(days=1)).strftime("%Y%m%d")
    _day_start = datetime.datetime(_today.year, _today.month, _today.day,
                                   tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
    for prog in list(root.findall("programme")):
        if (prog.get("start") or "")[:8] > _horizon:
            root.remove(prog)
            continue
        try:
            _stop = datetime.datetime.strptime(prog.get("stop") or "",
                                               "%Y%m%d%H%M%S %z")
            if _stop <= _day_start:
                root.remove(prog)
                continue
        except ValueError:
            pass
        for desc in prog.findall("desc"):
            prog.remove(desc)
        for t in prog.findall("title"):
            t.attrib.pop("lang", None)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    tree = ET.ElementTree(root)
    tree.write(out_path, encoding="utf-8", xml_declaration=True)
    print(f"patch_epg: wrote {out_path}")
    return True


if __name__ == "__main__":
    ok = build(sys.argv[1] if len(sys.argv) > 1 else "epg/epg.xml")
    sys.exit(0 if ok else 1)
