#!/usr/bin/env python3
"""Rebuild the merged + deduped IPTV playlist from fresh upstreams.

Priority: Guovin (auto-tested CCTV+satellite) > bestK (satellite+HK/MO/TW)
         > iptv-org jp > iptv-org kr.
Dedup by normalized name, one entry per channel, first occurrence wins.
Run daily by GitHub Actions (.github/workflows/daily-rebuild.yml).
2026-11-11: 港澳台组内按香港/澳门/台湾排序；日韩频道名尽量转中文。
"""

import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request

SOURCES = [
    ("guovin", "https://raw.githubusercontent.com/Guovin/iptv-api/gd/output/ipv4/result.m3u"),
    ("bestk", "https://raw.githubusercontent.com/bestK/iptv/main/iptv.m3u"),
    ("jp", "https://iptv-org.github.io/iptv/countries/jp.m3u"),
    ("kr", "https://iptv-org.github.io/iptv/countries/kr.m3u"),
    ("hk", "https://iptv-org.github.io/iptv/countries/hk.m3u"),
    ("tw", "https://iptv-org.github.io/iptv/countries/tw.m3u"),
    ("vn", "https://iptv-org.github.io/iptv/countries/vn.m3u"),
    ("th", "https://iptv-org.github.io/iptv/countries/th.m3u"),
    ("sg", "https://iptv-org.github.io/iptv/countries/sg.m3u"),
]

REPLACEMENTS = [
    ("新聞", "新闻"), ("電視", "电视"), ("衛視", "卫视"), ("綜合", "综合"),
    ("娛樂", "娱乐"), ("體育", "体育"), ("電影", "电影"), ("資訊", "资讯"),
    ("財經", "财经"), ("綜藝", "综艺"), ("臺視", "台视"), ("民視", "民视"),
    ("亞洲", "亚洲"), ("鳳凰", "凤凰"), ("華視", "华视"),
    ("臺", "台"), ("鳳", "凤"), ("廣", "广"), ("劇", "剧"), ("亞", "亚"), ("華", "华"),
]


def to_simp(s):
    for a, b in REPLACEMENTS:
        s = s.replace(a, b)
    return s


# Region words kept inside parentheses when normalizing a name: they tell
# apart two different channels that share a base name (e.g. Good TV Taiwan
# vs Good TV South Korea). Resolution/quality parentheticals are still dropped.
REGION_WORDS = ("South Korea", "North Korea", "Taiwan", "Hong Kong", "Japan",
                "China", "Singapore", "Malaysia", "Australia", "USA", "Canada")


def _keep_region_paren(m):
    inner = m.group(1)
    if any(w in inner for w in REGION_WORDS):
        return " " + inner + " "
    return " "


def norm_key(name):
    n = name
    n = re.sub(r"\(([^)]*)\)", _keep_region_paren, n)
    n = re.sub(r"\[[^\]]*\]", "", n)
    n = n.strip()
    n = to_simp(n)
    n = re.sub(r"^TVB(?=[\u4e00-\u9fff])", "", n)
    n = n.replace("RTHK TV", "RTHK")
    n = re.sub(r"\s+(1080p|720p|1080i|4K|真4K|高清|超清|HD)\s*$", "", n, flags=re.I)
    n = re.sub(r"(高清|超清)$", "", n)
    n = re.sub(r"^(CCTV-\d+)综合$", r"\1", n)
    if n.endswith("台"):
        n = n[:-1]
    n = re.sub(r"[\s\-]", "", n)
    return ALIASES.get(n, n)


# English names that are the same channel as a Chinese entry: merge them
# into one entry instead of keeping a duplicate (e.g. TVB Jade = 翡翠台).
ALIASES = {
    "Jade": "翡翠",
    "PhoenixChineseChannel": "凤凰中文",
    "PhoenixInfoNewsChannel": "凤凰资讯",
    "CelestialMovies": "天映频道",
    "TVBSAsia": "TVBS亚洲",
    "TVBSNews": "TVBS新闻",
    "CTiNews": "中天新闻",
    "EBCFinancialNews": "东森财经新闻",
    "EBCForeignMovie": "东森洋片",
    "TaiwanIndigenousTV": "IndigenousTV",
    "ZhejiangSatelliteTV": "浙江卫视",
    "HunanTV": "湖南卫视",
    "XinjiangTV1": "新疆卫视",
    "XizangTVTibetan": "西藏卫视",
    "TTVNews": "台视新闻",
    "MeiAhMovieChannel": "美亚电影",
    "广东大湾区": "大湾区卫视",
    "EBSKids": "韩国EBS少儿",  # upstream added 韩国EBS少儿; same channel as EBS Kids
    "河南梨园": "梨园",  # bestK 的死源与 Guovin 的直播源是同一个台，合并后取先到的直播源
    "湖州公共": "湖州公共民生",  # 同上：bestK 的 freetv 死源与 Guovin 的直播源合并
    "TVBNews": "无线新闻",  # 2026-12-17：TVB News 与无线新闻同一台，合并去重（无线新闻原 kylintv 源帧验是机顶盒菜单画面，TVB News 的 jdshipin 源帧验真无线新闻台 1080p，见 SOURCE_OVERRIDES）
    "ZhejiangTVInternational": "浙江国际",  # 2026-12-17：卫视组英文名条目 ali-m-l channel10 冻结（序列恒 287140087），与地方台浙江国际同一台，合并去重走 ali-xwl 直播源
}


# Show the Chinese name for iptv-org's English-named HK/TW channels.
DISPLAY_NAMES = {
    "FTV": "民视",
    "FTVTaiwan": "民视",
    "FTVOne": "民视一台",
    "TTV": "台视",
    "CTS": "华视",
    "CTSNews": "华视新闻",
    "PTS3": "公视3台",
    "SETNews": "三立新闻",
    "EBCNews": "东森新闻",
    "CTiVariety": "中天综合",
    "DaAi1": "大爱一台",
    "DaAi2": "大爱二台",
    "HakkaTV": "客家电视",
    "IndigenousTV": "原住民电视",
    "MOMOTV": "MOMO亲子台",
    "HOYInfotainment": "HOY资讯台",
    "HongKongInternationalBusinessChannel": "香港国际财经台",
    "无线新闻": "无线新闻",
    "浙江国际": "浙江国际",
    "WorkpointTV": "Workpoint TV (576p)",  # 2026-12-20 换thaimomo 576p兜底，上游名仍标1080p，显示名改实测档
}


# 日韩频道中文名（2026-11-11 用户要求：能改成中文的就改，不能改的保持原样）。
# 键是 norm_key（已去掉清晰度/标记后缀），值是中文核心名；清晰度与 [Not 24/7]
# 等后缀会原样保留。呼号类（HLxx-DTV）与含义不明的缩写不在表里，保持原名。
JP_KR_DISPLAY_NAMES = {
    "NipponTV": "日本电视台",
    "TVTokyo": "东京电视台",
    "FujiTV": "富士电视台",  # 2026-12-26 用户点名添加，改中文名方便搜（后缀 [Not 24/7] 保留）
    "TVAsahi": "朝日电视台",
    "Arirang": "阿里郎",
    "ArirangTV": "阿里郎电视台",
    "ArirangRadio": "阿里郎电台",
    "TBSTV": "TBS电视台",
    "EBS1TV": "韩国EBS1台",
    "EBS2TV": "韩国EBS2台",
    "EBSEnglish": "韩国EBS英语台",
    "EBSKids": "韩国EBS少儿台",
    "EBSPlus1": "韩国EBS Plus 1台",
    "EBSPlus2": "韩国EBS Plus 2台",
    "TVChosun": "TV朝鲜",
    "TVChosun2": "TV朝鲜2台",
    "MBCDramaSouthKorea": "MBC电视剧台",
    "MBCGyeongnamTV": "MBC庆南电视台",
    "KTVSouthKorea": "韩国政策电视台",
    "YTN": "YTN新闻台",
    "MTN": "MTN财经台",
    "NationalAssemblyTV": "韩国国会电视台",
    "GugakTV": "韩国国乐电视台",
    "GugbangTV": "韩国国防电视台",
    "BBSTVSouthKorea": "韩国佛教电视台",
    "BTNTVSouthKorea": "BTN佛教电视台",
    "Weathernews": "气象新闻台",
}

_SUFFIX_RE = re.compile(r"^(.*?)((?: \([0-9]+[pi]\))?(?: \[[^\]]*\])?)$")


def rename_jp_kr(k, disp):
    """Rename a JP/KR display name to Chinese when a mapping exists.
    Keeps the resolution / [flag] suffix. NHK General TV is matched by
    prefix because its callsign (JOJG-DTV etc.) varies by station."""
    if k.startswith("NHKGeneralTV"):
        core = "NHK综合电视台"
    elif k in JP_KR_DISPLAY_NAMES:
        core = JP_KR_DISPLAY_NAMES[k]
    else:
        return disp
    m = _SUFFIX_RE.match(disp)
    if m:
        return core + m.group(2)
    return core


# 东南亚频道中文名（2026-11-14 用户要求：能改成中文的就改，不能改的保持原样）。
# 键是 norm_key，值是中文核心名；清晰度与 [flag] 后缀原样保留。
# 老挝 9 个台（品牌/人名，无可靠译法）与呼号、品牌缩写不在表里，保持原名。
SEA_DISPLAY_NAMES = {
    "3HD": "泰国3台",
    "AmarinTV": "阿玛林电视台",
    "AsianFoodNetworkVietnam": "亚洲美食频道",
    "BilyonaryoNewsChannel": "Bilyonaryo新闻台",
    "CaMauTV": "金瓯电视台",
    "CanThoTV": "芹苴电视台",
    "CanThoTV2": "芹苴电视台2台",
    "CanThoTV3": "芹苴电视台3台",
    "CaoBangTV": "高平电视台",
    "CartoonNetworkAsiaThailand": "卡通频道泰国台",
    "Channel8": "泰国8台",
    "DLTV1": "泰国远程教育1台",
    "DLTV10": "泰国远程教育10台",
    "DLTV11": "泰国远程教育11台",
    "DLTV12": "泰国远程教育12台",
    "DLTV13": "泰国远程教育13台",
    "DLTV14": "泰国远程教育14台",
    "DLTV15": "泰国远程教育15台",
    "DLTV2": "泰国远程教育2台",
    "DLTV3": "泰国远程教育3台",
    "DLTV4": "泰国远程教育4台",
    "DLTV5": "泰国远程教育5台",
    "DLTV6": "泰国远程教育6台",
    "DLTV7": "泰国远程教育7台",
    "DLTV8": "泰国远程教育8台",
    "DLTV9": "泰国远程教育9台",
    "DaNangTV1": "岘港电视台1台",
    "DaNangTV2": "岘港电视台2台",
    "DienBienTV": "奠边电视台",
    "DongNaiTV3": "同奈电视台3台",
    "GiaLaiTV": "嘉莱电视台",
    "HTV1": "胡志明电视台1台",
    "HTV2": "胡志明电视台2台",
    "HTV3": "胡志明电视台3台",
    "HTV5": "胡志明电视台5台",
    "HTV7": "胡志明电视台7台",
    "HTV9": "胡志明电视台9台",
    "HTVCMovies": "HTVC电影台",
    "HTVCWomen": "HTVC女性台",
    "HalalTV": "清真电视台",
    "HopeChannelPhilippines": "希望频道",
    "INCRadio": "INC电台",
    "INCTV": "INC电视台",
    "LangSonTV": "谅山电视台",
    "MCOT": "MCOT电视台",
    "NBT2": "泰国NBT2台",
    "NBTTVChiangMai": "泰国NBT清迈台",
    "NationTV": "民族电视台",
    "NgheAnTV": "义安电视台",
    "ONInfoTV": "ON资讯台",
    "ONKids": "ON少儿台",
    "ONLife": "ON生活台",
    "ONMovies": "ON电影台",
    "ONMusic": "ON音乐台",
    "ONStyleTV": "ON时尚台",
    "ONTrendingTV": "ON潮流台",
    "VinhLongTV1": "https://tv.vietanhtv.top/vieon/vieon.php?id=thvl1-hd",  # 2027-01-01 dethich404；vietanhtv10/10 1080p帧验THVL1越南语
    "ONVieDramas": "ON Vie电视剧台",
    "ONVieGiaiTri": "ON Vie娱乐台",
    "OutdoorChannelVietnam": "户外频道",
    "PremierSports": "Premier体育台",
    "PremierSports2": "Premier体育2台",
    "QuangNamTV": "广南电视台",
    "SCTV11": "SCTV11台",
    "SCTV12": "SCTV12台",
    "SCTV13": "SCTV13台",
    "SCTV14": "SCTV14台",
    "SCTV16": "SCTV16台",
    "SCTV18": "SCTV18台",
    "SCTV19": "SCTV19台",
    "SCTV20": "SCTV20台",
    "SCTV2SD": "SCTV2台",
    "SCTV3": "SCTV3台",
    "SCTV4": "SCTV4台",
    "SCTV6": "SCTV6台",
    "SCTV7": "SCTV7台",
    "SCTV9": "SCTV9台",
    "TAPSports": "TAP体育台",
    "TVMuslimThailand": "泰国穆斯林电视台",
    "TayNinhTV": "西宁电视台",
    "ThaiNguyenTV": "太原电视台",
    "ThaiPBS": "泰国公共电视台",
    "ThaiParliamentTelevision": "泰国国会电视台",
    "ThairathTV": "泰叻电视台",
    "TienGiangTV": "前江电视台",
    "VTV1": "越南电视台1台",
    "VTV10": "越南电视台10台",
    "VTV2": "越南电视台2台",
    "VTV3": "越南电视台3台",
    "VTV4": "越南电视台4台",
    "VTV5": "越南电视台5台",
    "VTV5TayNamBo": "越南电视台5台西南部",
    "VTV5TayNguyen": "越南电视台5台西原",
    "VTV6": "越南电视台6台",
    "VTV7": "越南电视台7台",
    "VTV8": "越南电视台8台",
    "VTV9": "越南电视台9台",
    "VinhLongTV1": "永隆电视台1台",
    "VinhLongTV4": "永隆电视台4台",
    "VinhLongTV5": "永隆电视台5台",
}


def rename_sea(k, disp, source):
    """Rename a SEA display name to Chinese when a mapping exists.
    Only for th/vn/la/ph sources; keeps the resolution / [flag] suffix."""
    if source not in ("th", "vn", "la", "ph") or k not in SEA_DISPLAY_NAMES:
        return disp
    m = _SUFFIX_RE.match(disp)
    if m:
        return SEA_DISPLAY_NAMES[k] + m.group(2)
    return SEA_DISPLAY_NAMES[k]


# 新加坡台中文名（2026-11-21 审计，key 为上游原名的 norm_key）。
SG_DISPLAY_NAMES = {
    "CartoonitoAsia": "卡通尼托亚洲",
    "Channel8Singapore": "新加坡8频道",
    "ChannelU": "新加坡U频道",
    "CNASingapore": "CNA亚洲新闻台",
    "CNAOriginals": "CNA原创纪录片",
    "Suria": "苏丽娅频道",
    "KCM": "KCM电影电视剧台",
}


def rename_sg(k, disp, source):
    """Rename a Singapore display name to Chinese when a mapping exists.
    Only for sg sources; keeps the resolution / [flag] suffix."""
    if source != "sg" or k not in SG_DISPLAY_NAMES:
        return disp
    m = _SUFFIX_RE.match(disp)
    if m:
        return SG_DISPLAY_NAMES[k] + m.group(2)
    return SG_DISPLAY_NAMES[k]




# Channels the user asked to leave out (2026-11-11): CCTV pay channels and
# past Spring Festival Gala recordings. Matched on the normalized name, so
# they stay out of every daily rebuild, not just this one snapshot.
EXCLUDE_KEYS = {
    "文化精品", "央视台球", "风云音乐", "第一剧场", "风云剧场", "怀旧剧场",
    "女性时尚", "高尔夫网球", "风云足球", "电视指南", "世界地理", "兵器科技",
    "CHC家庭影院", "CHC动作电影",
    # CGTN channels removed at the user's request (2026-11-11)
    "CGTN英语", "CGTN法语", "CGTN俄语", "CGTN西语", "CGTN阿语", "CGTN记录",
    # premium channels that only exist as raw .ts streams (not m3u8): APTV can't play them
    "AXNAsiaTaiwan", "AnimaxAsiaTaiwan", "CinemaxAsiaTaiwan",
    "DiscoveryAsiaTaiwan", "HBOAsiaTaiwan",
    "爱奇艺",  # not a TV channel
    # 2026-11-20 地方台深查：福建省广播影视集团 2026-04-28 关停 4 个频道
    # （维基“福建省广播影视集团”条目核实）：乡村振兴•公共、电视剧、经济生活
    # （福建经视）停播；文体并入旅游频道改为文旅•体育频道。原名已不存在，
    # 找替补无意义，直接从列表删掉。福建旅游（现文旅•体育）暂留，待找新源。
    "福建乡村振兴公共", "福建电视剧", "福建文体", "福建经视",
    # 2026-11-20 地方台深查白天复查：12 个纯音频台（蜻蜓 FM/广播源，AAC 只有
    # 0.06-0.09Mbps、无视频轨，电视上永远黑屏有声），用户 2026-11-20 09:13
    # 选“删掉”。注意：三明/六安/山东生活等 8 个是帧验确认，灌阳/铜陵/黑龙江/
    # 武汉一台 4 个是分片提不出帧 + 码率 0.08-0.09 的音频特征判定。
    "三明新闻综合", "六安公共", "六安新闻综合", "山东生活",
    "灌阳新闻综合", "衡水公共", "铜陵新闻综合", "长沙新闻综合",
    "陕西公共", "靖江新闻综合", "黑龙江新闻", "武汉一台新闻综合",
    # 2026-11-20 星空卫视：唯一已知源 iot-mqqt.111yao.cn 已死；北邮 RTMP
    # 老源（同站 CCTV-5 源用户已验看不了）、2022 酒店源全死，全网无替补。
    # 用户 2026-11-20 09:28 选删掉。星空国际是另一个台，不动。
    "星空卫视",
    # 2026-12-17 用户要求老挝组只留 Oh Muang Lao TV，其余 8 台删掉
    # （norm_key 为上游原名；其 URL 同步移出 LIVE_SEA_URLS 双保险）。
    "BrianTV", "HmongStarTV", "ISTV", "LaoNetTV",
    # 2026-12-27 用户要求老挝组整组删掉（只剩 Oh Muang Lao TV 一台不要了）
    "OhMuangLaoTV",
    # 2026-12-27 用户要求删三立戏剧（全球无合格真直播源、现源冻结循环），勿重加。
    "三立戏剧",
    # 2026-12-27 用户要求删香港国际财经台（HOY 76，香港限定），勿重加。
    "HongKongInternationalBusinessChannel", "香港国际财经台", "香港国际财经",
    # 2026-12-18 台湾段重复条目合并（用户重开台湾台线，要求能换就换）：
    # Good/Good TV (Taiwan) 与 GOOD TV CH1 同一 URL、Good 2 与 CH2 同一 URL、
    # Dali TV 与大立电视台同一 URL、WXTV 与唯心电视同一 URL、
    # Beautiful Life TV 与人间卫视同一 BLTV 流。只留中文名条目，删英文重复。
    "Good", "Good2", "GoodTVTaiwan", "DaliTV", "WXTV", "BeautifulLifeTV",
    "LookThoongTV", "LSTV", "NingTV", "VatiLao",
    # 2026-12-23 用户同意删广南电视台：已并入岘港、同号替源实播岘港2台重复。
    # norm_key 为上游原名 QuangNamTV；其 URL 同步移出 LIVE_SEA_URLS 双保险。
    "QuangNamTV",
    # 2026-12-25 上游新进 15 台清理（用户选清死台/重复台、留能播新台；帧验后
    # 4 台候选亦不合格，15 台全删，norm_key 为上游原名）：
    # 重复：HOY76/77/78 与香港国际财经/HOY TV/HOY资讯同信号，
    # ArirangTVKorea 与阿里郎电视台重复。
    # 死台：ViuTVsix、nowBaoguMovies、nowBaoguSuperstars 404；
    # EBCMovie、EBCVariety、CTiEntertainment、VideolandMaxTV 超时连不上。
    # 帧验不合格：VideolandMovie、VideolandSports 两次帧验均为同一张
    # “暂无可用视频流”垫片；VideolandDrama 后端多次断连提不出帧；
    # nowChineseDramaChannel 真直播带 now华剧台台标但仅 1280x720，
    # 不达 1080p 加台标准。
    "HOY76", "HOY77", "HOY78", "ArirangTVKorea",
    "ViuTVsix", "nowBaoguMovies", "nowBaoguSuperstars",
    "EBCMovie", "EBCVariety", "CTiEntertainment", "VideolandMaxTV",
    "VideolandMovie", "VideolandSports", "VideolandDrama",
    "nowChineseDramaChannel",
    # 2026-12-04 清掉长期死台：截至 2026-12-04 连续非 LIVE >=7 天（体检窗口
    # 2026-11-20 至 2026-12-04），共 197 条 norm_key（上游原名，见 AGENTS.md
    # 教训：SOURCE_OVERRIDES/排除键必须是上游原名 norm_key，不是中文显示名）。
    # 已排除不删的：沙箱测不准 9 台（RTHK 33/34/35、HOY资讯、香港国际财经、
    # 耀才财经、CETV-1/2、CCTV4K真4K）+ [Geo-blocked] 403 的 Channel A +
    # [Not 24/7] 10 台 + Referer 限流的大爱一/二台（裸拉 403 是预期的，插件已发、
    # 2026-11-21 帧验过真节目）。待推 8 台按标准本就不在删除集里。
    # MOMO亲子台上游已删，此条防上游加回来。美亚电影的 SOURCE_OVERRIDES 同日一并移除
    # （替源本身已死 15 天，留着会让 build 的 override 断言失败）。
    '1905电影网',
    '1905电影网（国内）',
    'ASTROAOD',
    'AnshunComprehensiveNewsChannel',
    'AsianDrama',
    'AstroQJ',
    'BSTVHongKong',
    'CH5',
    'CH8',
    'CHU',
    'ELEVEN体育1',
    'ELEVEN体育2',
    'ELEVEN体育3',
    'GoldenJade',
    'GoodTVSouthKorea',
    'HLCNDTV',
    'HLCXDTV',
    'HLDEDTV',
    'HomePlus',
    'IPTV经典电影',
    'KShopping',
    'LaoSVTV',
    'MBCNet',
    'MBCDramaSouthKorea',
    'MOMO亲子',
    'MTN',
    'NOWNEWS',
    'NSHomeShopping',
    'NSShop+',
    'RTVSouthKorea',
    'SJTV',
    'YTN',
    '七台河民生社教',
    '七彩戏剧',
    '万州三峡移民',
    '万源新闻综合',
    '三明综合',
    '三立台湾',
    'SETNews',
    '上海卫视',
    '上海外语',
    '上海新闻综合',
    '上虞文化影院',
    '上虞新商都',
    'EBCNews',
    '东森洋片',
    '东莞生活资讯',
    'CTiVariety',
    '云南娱乐',
    '云南都市',
    '亳州农村',
    '亳州新闻',
    '伊犁哈萨克',
    '伊犁经济法制',
    '伊犁维吾尔',
    '优漫卡通',
    '佛山综合',
    '八大戏剧',
    '八度空间',
    'PTS3',
    '六合新闻综合',
    '内蒙农牧',
    '内蒙古少儿',
    '内蒙古文体娱乐',
    '内蒙古经济生活',
    '内蒙古蒙语文化',
    '凤凰电影',
    '剑阁综合',
    '劲爆体育',
    'CTSNews',
    '南宁公共',
    '南平综合',
    '双鸭山综合',
    '叙州新闻综合',
    '周口新闻综合',
    '哈密三套',
    '哈密二套',
    '大庆新闻综合',
    '天映经典',
    '天龙八部',
    '宁德新闻综合',
    '安徽国际',
    '安顺新闻',
    '宜兴新闻',
    '宾阳综合',
    '宿州新闻综合',
    '山东体育',
    '山东少儿',
    '山东教育',
    '平潭综合',
    '广元公共',
    '广元综合',
    '广州竞赛',
    '开封新闻综合',
    '文山州公共',
    '文山州新闻综合',
    '易门综合',
    '星空国际',
    '有线新闻',
    '朝天综合',
    '杭州影视',
    '杭州明珠',
    '杭州生活',
    '杭州综合',
    '武乡新闻综合',
    '武汉二台电视剧',
    '武汉四台经济',
    '武汉教育',
    '武汉文体',
    '武清综合',
    'FTVTaiwan',
    'FTVOne',
    '汕头经济',
    '汕头综合',
    '江苏体育休闲',
    '江苏城市',
    '江苏影视',
    '江苏教育',
    '江苏综艺',
    '江门综合',
    '沁阳新闻综合',
    '河北少儿科教',
    '河南公共',
    '河南国际',
    '河南都市',
    '河源公共',
    '河源综合',
    '泉州新闻综合',
    '泗阳资讯',
    '泰州一套新闻综合',
    '济南教育',
    '济南新闻综合',
    '济南综合',
    '海南公共',
    '海南少儿',
    '海南文旅',
    '海南新闻',
    '海南自贸',
    '淮阴综合',
    '渭源新闻',
    '湖北公共',
    '湖南公共',
    '湖南国际频道',
    '湖南娱乐频道',
    '湖南电视剧',
    '湖南都市',
    '滨海新闻综合',
    '漳州新闻综合',
    '潍坊新闻综合',
    '熊猫直播',
    '珲春新闻综合',
    '田东综合',
    '番禺综合',
    '直播中国',
    '睛彩中原',
    '石家庄娱乐',
    '石家庄生活',
    '石家庄都市',
    '福州少儿',
    '福州新闻综合',
    '福建公共',
    '福建少儿',
    '福建旅游',
    '秦安综合',
    '移动戏曲',
    '纪实人文',
    '绍兴公共',
    '绍兴文化影视',
    '绍兴文化影院',
    '绍兴新闻综合',
    '绍兴电视台公共',
    '经典电影',
    '美亚电影',
    '翡翠台4K',
    '苍南新闻综合',
    '莆田综合',
    '蓬安新闻综合',
    '衢江新闻综合',
    '西宁生活服务',
    '象视界',
    '赣州公共',
    '赣州新闻',
    '运城科技教育',
    '通海电视',
    '重温经典',
    '长宁综合',
    '长沙新闻频道',
    '陇川综合',
    '靖天戏剧',
    '靖天映画',
    'NationalAssemblyTV',
    '黄山公共生活',
    '黄山新闻综合',
    '黎城综合',
    '龙华电影',
    '龙岩综合',
    '龙祥电影',
}
EXCLUDE_SUBSTRINGS = ("春晚", "维护内容", "维护时间", "公告说明", "免费订阅")


def excluded(display):
    k = norm_key(display)
    if k in EXCLUDE_KEYS:
        return True
    return any(s in k for s in EXCLUDE_SUBSTRINGS)


# Channels whose first (Guovin/bestK) source is a recording or dead: force a
# verified-live source. Keys are normalized names; values are stable entry
# URLs (gslb redirectors). Applied in the dedup step, so every daily rebuild
# keeps the live source and the merged file still holds all backups.
SOURCE_OVERRIDES = {
    "HTVCMovies": "https://tv.vietanhtv.top/vieon/vieon.php?id=htvc-phim",  # 2026-12-29 dethich整簇间歇404；换vietanhtv同VieON后端入口8/8起播，帧验HTVC台标真节目1080p档，序列推进无ENDLIST
    "HTVCWomen": "https://tv.vietanhtv.top/vieon/vieon.php?id=htvc-phu-nu",  # 2026-12-29 同上，720p帧验PHU NU台标
    "湖南卫视": "http://hlsal-ldvt.qing.mgtv.com/nn_live/nn_x64/dWlwPTEyNy4wLjAuMSZ1aWQ9cWluZy1jbXMmbm5fdGltZXpvbmU9OCZjZG5leF9pZD1hbF9obHNfbGR2dCZ1dWlkPTliODY4NmU5ZTM2YzYwMmMmZT02OTE0NjA0JnY9MSZpZD1ITldTWkdTVCZzPTcwN2RiYTc2YzJjNmJmMTQ4MmUyZGYzOWU2NWM3YWFi/HNWSZGST.m3u8",  # 芒果 4K HEVC 源（3840x2160，沙箱验过是活的）；2026-11-27 用户要 4K 换上后手机超时，加 DIRECT 规则仍超时，重找无其他 4K 源，同日换回 63.141 1080p。勿无证据再换回。
    "广东卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gdwshd",  # 2026-12-14 体检新坏：WCETV gdsatellite 播单 404（同 host CCTV-4 仍活，复测仍 404）；换 Guovin 63.141 gdwshd，两次帧验广东卫视台标真节目/自家广告时段 1920x1080，序列推进，分片 1.6-2.3s。备选 38.75 dsdqpub 同 feed 亦干净；107.150 播无台标卖药已拒，bfgd 分片空回应。63.141 中继池会轮换，每日体检盯并台，待手机确认。
    "四川卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=scwshd",  # 2026-11-22 run #48：107.150 中继并台播同一广告，换回 63.141（播单已验各台独立）
    "江西卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=jxwshd",  # 2026-11-22 run #48：107.150 中继并台播同一广告，换回 63.141（播单已验各台独立）
    "贵州卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gzwshd",  # 2026-11-22 run #48：107.150 中继并台播同一广告，换回 63.141（播单已验各台独立）
    "宁夏卫视": "http://192.151.150.154/live/nxws.m3u8",  # 2026-11-29 run #67：63.141 并到 400-1106-678 卖药循环；Guovin 198.204 帧验真节目（台标+《破晓东方》）1920x1080（198.204 属中继类主机）。
    "新疆卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=xjws",  # 2026-11-29 run #67：63.141 并到 400-1106-678 卖药循环；Guovin 198.204 帧验带台标购物广告时段 1920x1080（次选：198.204 属中继类主机，换后复验正片）。
    "西藏卫视": "https://live.vtibet.cn/live/ZYWS20261016.stream.m3u8",  # 2026-11-20 帧验官方藏语节目
    "内蒙古卫视": "http://play1-qk.nmtv.cn/live/1769652018126032.m3u8",  # 2026-11-29 run #67：63.141 并到 400-1106-678 卖药循环；Guovin 内蒙古台官方流（nmtv.cn）帧验真节目 1920x1080。
    "陕西卫视": "http://69.30.245.50/live/snws.m3u8",  # 2026-11-20 63.141 换 107.150 中继
    "山西卫视": "http://204.12.221.218:8181/3m1080p/sxws.m3u8",  # 2026-12-03 run #70：63.141 分片 404（与 107.150 同一 479B 报错体）；204.12 帧验山西卫视台标+《等着我》1920x1080；38.75 dsdqpub sxwshd 同一 feed 备选；264788 拒（未授权+Telegram 码，账号被封）。
    # 2026-12-04 清长期死台：美亚电影替源（103.172.187.30:12000）已死 15 天，
    # 频道已进 EXCLUDE_KEYS，override 一并移除，否则 build 的 override 断言会失败。
    # 原住民电视：tw 源里排前面的 akamaized 源已死，用同文件里直播的那个
    "IndigenousTV": "https://streamipcfapp.akamaized.net/live/_definst_/live_720/key_b1500.m3u8",
    # 2026-11-13 测速换源：避开已死/极慢的中继后端（实测分片速度见注释）。
    # 74.91 中继会跳转到 192.187.115.106，后端只有约 135KB/s；tvbus 与
    # 207.56 已无响应；38.75 的跳转目标不稳定，时快时慢。
    # 2026-11-14 13:35 央视广告事件：除 CCTV-1 外所有央视台播同一推销广告，
    # 中继网(63.141/107.150/38.75/198.204/120.76)疑似全线改播广告循环，且其分片
    # 现已拒绝本沙箱请求(404)，无法在此验证内容。以下分两类：
    # [已验] 帧画面确认真实内容：CCTV4->WCETV美洲版，CCTV9->livehwc4(Y77)，
    # CCTV10->SkyGo（2026-11-19 用户报超时，改 txiptv 221.7.175.154）。[待测] 仅播放列表可达、内容待用户实测：其余改 74.91 /
    # 198.204.240 / jdshipin / GITV；用户反馈哪个仍是广告就再换。
    "CCTV2": "http://120.40.39.246:352/newlive/live/hls/2/live.m3u8",  # 2026-12-04 音画不同步：74.91 疑编码层延迟；F05 slot 2 帧验《正点财经》1920x1080。
    "CCTV3": "http://69.30.245.50/live/cctv3.m3u8",  # 2026-12-04 音画不同步：74.91 疑编码层延迟；69.30 帧验综艺 1920x1080（12-02 验过，12-04 今天复验）。
    "CCTV4": "https://h5cul1yar48um3t.wcetv.com/hls/cctv4.m3u8",  # 已验：帧确认 CCTV-4 美洲版真实内容
    "CCTV5": "http://120.40.39.246:352/newlive/live/hls/5/live.m3u8",  # 2026-11-18 深度 hunt 帧验证：真CCTV-5直播(CBA)，1920x1080/25fps/~8.6Mbps，整段下载+60秒稳定性复查通过；newlive 家族（同之前能播的 SD 源家族），电信福建。txiptv 223.78.65.165 对 2026-11-18 晚移除：用户反馈所有网络都卡，沙箱测其吞吐 1.85~8.85Mbps 剧烈波动、播放列表 9 秒才返回；该 host 是全单唯一移动(山东济南)源。勿无证据加回 txiptv。旧SD源 http://221.226.51.220:50081/newlive/live/hls/5/live.m3u8 保留作回退备选
    "CCTV5+": "http://183.129.255.66:8480/hls/6/index.m3u8",  # 2026-11-22 run #48：C29（哈尔滨电信 219.147.245.238）今早死（06:30 体检 + 07:06 复测均 HTTP 000）；换 hunt 第 3 名 C25（183.129.255.66:8480，帧验真 CCTV-5+ 直播 1920x1080/25fps ~7.9Mbps，钻石联赛多哈站男子标枪决赛，60 秒 sequence 推进；txiptv 同源 2026-11-18 因一直缓冲移除，勿无证据加回；备选 bfgd 4200000246）
    "CCTV6": "http://120.40.39.246:352/newlive/live/hls/7/live.m3u8",  # 2026-12-04 音画不同步：74.91 疑编码层延迟；F05 slot 7 帧验电影《全面回忆》1920x1080。
    "CCTV7": "http://120.40.39.246:352/newlive/live/hls/8/live.m3u8",  # 2026-12-04 14:48 用户报超时：38.75 dsdqpub 当天 5XX；F05 slot 8 帧验 CCTV 7 国防军事《潜行者》1920x1080。
    "CCTV8": "http://69.30.245.50/live/cctv8.m3u8",  # 2026-11-29 run #67：63.141 今日上午刚换上又并到卖药循环（400-689-3979/金鹿丸）；69.30 备选今早帧验《追风者》720p，换后复验正片。
    "CCTV9": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=cctv9hd",  # 2026-12-01 run #69：xykt-fix Y77 播单 0；63.141 帧验真节目（CCTV 9 纪录台标+脑科学纪录片）1920x1080。107.150/74.91/198.204 全是卖药 feed 已拒；bestK ytelc 404。
    "CCTV9纪录": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=cctv9hd",  # 2026-12-01 run #69：与 CCTV-9 同一频道；livehwc4 官方流播单 0（token 失效），换同一 63.141 源；从此丢 DIRECT（livehwc4 直连没了），走代理，画质同为 1080p。
    "VTV2": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv2/master.m3u8",  # 2026-12-15 体检新坏：125hvt.ddns 403 死、dethich vtv2 404；官方 manifest（与 VTV5/7/8/9 同族）帧验 VTV2 台标农业节目真节目 1280x720。
    "VTV3": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv3/master.m3u8",  # 2026-12-30 dethich间歇4/10；官方11/11 720p越南语帧验VTV3
    "VTV4": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv4/master.m3u8",  # 2026-12-30 dethich1080p9/10；官方11/11 720p求稳定
    "VinhLongTV4": "https://tv.vietanhtv.top/vieon/vieon.php?id=thvl4-hd",  # 2026-12-30 dethich4/10；vietanhtv11/11 1080p帧验THVL4，台方2027-01-01停播
    "VTV6": "https://dethich.pw/vtv6/index.m3u8",  # 2026-12-11 run #73：dethich vtv6 404 死；官方 manifest vtv6 两次抽帧均为 VTV10 内容（足球+VTV10 台标，720p），不能当 VTV6 用；vtvgiaitri vtv6 连不上、FPT 403、vcdn 连不上，无可用 VTV6 替源，先留死源待明早体检观察。
    "VTV7": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv7/master.m3u8",  # 2026-12-11 run #73：dethich vtv7 404 死；官方 manifest 帧验 VTV7 台标+儿童节目真节目 1280x720。
    "VTV8": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv8/master.m3u8",  # 2026-12-11 run #73：dethich vtv8 子播单 404 死；官方 manifest 帧验 VTV8 台标+民族歌舞真节目 1280x720。
    "VTV5": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv5/master.m3u8",  # 2026-12-11 run #73：dethich vtv5 子播单 404 死；官方 manifest 帧验 VTV5 台标+座谈真节目 1280x720。
    "VTV5TayNamBo": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv5tnb/master.m3u8",  # 2026-12-11 run #73：dethich vtv5tnb 子播单 404 死；官方 manifest 帧验 VTV5 TAY NAM BO 台标 1280x720。
    "VTV5TayNguyen": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv5tn/master.m3u8",  # 2026-12-11 run #73：dethich vtv5tn 子播单 404 死；官方 manifest 帧验 VTV5 TIENG K'HO（西原高棉语）台标+开学典礼真节目 1280x720。
    "VTV9": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv9/master.m3u8",  # 2026-12-11 run #73：dethich vtv9 子播单 404 死；官方 manifest 帧验 VTV9 台标+访谈真节目 1280x720。
    "VTV10": "https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/vtv6/master.m3u8",  # 2026-12-11 run #73：dethich vtv10 子播单 404 死；官方 vtv10 slug 返回 400 storage error；注意官方 vtv6 manifest 两次抽帧均为 VTV10 内容（360p 自然风光 + 720p 足球赛，VTV10 台标），故以此作 VTV10 替源，勿作 VTV6 用。
    "BloombergAsia": "https://bloomberg.com/media-manifest/streams/asia.m3u8",  # 2026-12-11 run #73：epg.pw 超时连不上；官方 asia manifest 帧验 Bloomberg The Asia Trade（亚洲股市）真节目 1280x720。
    "CCTV10": "http://69.30.245.50/live/cctv10.m3u8",  # 2026-12-24 txiptv死；69.30帧验科教台标1080约3.3Mbps,  # 2026-11-19 用户报超时：SkyGo 在沙箱仍能播（双码率分片均 200），超时是用户到蒙古 CDN 的路径问题。改 txiptv 221.7.175.154（与 5/5+ 移除的 223.78.65.165 不同 host），2026-11-19 帧验真 CCTV-10 科教内容（1080p，分片 ~5.4MB/4s）；备选 59.39.89.130:60901 同内容但慢（18s），74.91 cctv10hd 播单活、分片现 404（中继间歇性，同刻 cctv6hd 也 404）；若再卡先回 SkyGo
    "CCTV11": "http://120.40.39.246:352/newlive/live/hls/12/live.m3u8",  # 2026-12-04 14:48 用户报超时：38.75 dsdqpub 当天 5XX；F05 slot 12 帧验 CCTV 11 戏曲台标 1920x1080（当时本台广告段）。
    "CCTV12": "http://120.40.39.246:352/newlive/live/hls/13/live.m3u8",  # 2026-12-04 音画不同步：74.91 疑编码层延迟；F05 slot 13 帧验《以法之名》1920x1080。
    "CCTV13": "http://120.40.39.246:352/newlive/live/hls/14/live.m3u8",  # 2026-12-04 音画不同步：74.91 疑编码层延迟；F05 slot 14 帧验《新闻直播间》1920x1080。
    "CCTV14": "http://120.40.39.246:352/newlive/live/hls/15/live.m3u8",  # 2026-12-04 音画不同步：74.91 疑编码层延迟；F05 slot 15 帧验《猪猪侠》1920x1080。
    "CCTV15": "http://120.40.39.246:352/newlive/live/hls/16/live.m3u8",  # 2026-12-04 14:49 用户报播四五秒就缓冲：C25 slot 16 那路不稳；F05 slot 16 帧验 CCTV 15 音乐《羊城暗哨》1920x1080。
    "CCTV16": "http://198.204.240.250:82/live/cctv16hd.m3u8",  # 待测：原 38.75 播广告
    "CCTV17": "http://69.30.245.50/live/cctv17.m3u8",  # 2026-12-04 音画不同步：74.91 疑编码层延迟；69.30 帧验《鲜花盛开的村庄》1920x1080。
    "CETV1": "http://117.161.133.51:81/gitv_live/G_CETV-1/G_CETV-1.m3u8?p=GITV",  # 待测：原 198.204.228 播广告；沙箱无法直连
    "CETV2": "http://223.110.241.204:6610/gitv/live1/G_CETV-2/G_CETV-2/",  # 2026-11-20 换 GITV 全国源（陕西 PLTV 直连仍 0 字节；沙箱无法直连，待用户实测）
    # 2026-11-20 海南卫视：原 bfgd 4200000473 播单能拉、分片全超时（整个 bfgd 分片 host 挂了，用户报看不了）。换陕西移动 PLTV 3221225769（xyq254245 live.txt；同文件 CETV1=753/CETV2=756 与已上线的一致，同族邻台四川 768/东南 766/河南 767 印证 ID 映射）；沙箱无法直连，待用户在移动网实测。官方 hnntv 流帧验是真节目但 token 只活 2 小时、没法当静态源用；裸官方 URL 是 token 门（403），不换。2026-11-20 晚：陕西 PLTV 直连移动网仍 0 字节，源本身死/锁，换黑龙江 PLTV 3221226465（沙箱无法验证，待用户实测；若还超时则 PLTV 家族对该机无解）。2026-11-20 晚：黑龙江 PLTV 直连仍 0 字节，PLTV 家族对该机无解，改 GITV 全国源（Hl190909 播单，LYWS 码与深查的 GITV 302 路径一致；CETV-1/2 同换 GITV）。
    "海南卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=lywshd",  # 2026-11-23 run #52：YanG 已停用；测试订阅 6 条候选手机全超时（4G，11:36）后，探 63.141 中继 ?id=lywshd 命中：302 跳 69.30.211.138 签名播单（jsbt/jsbk 按次签发，只写干净入口 URL），序列 30996→31004 推进，分片 5.2MB/1.56s，1920x1080/25fps，帧验海南卫视台标+古装剧真节目。同 20 卫视在用中继，每日体检盯并台。
    "辽宁生活": "http://dassby.qqff.top:99/live/辽宁生活/index.m3u8",  # 2026-11-24 体检：原 120.76.248.139 源 PLAYLIST_ONLY（分片 0 字节，exit 52），已观察满一天；bestK 替源帧验 1920x1080 真节目（生活台标+电视购物广告），播单 200、序列推进、分片 9.7MB。
    "辽宁教育青少": "http://dassby.qqff.top:99/live/辽宁教育青少/index.m3u8",  # 2026-12-07 体检新坏：bfgd 4200000075 分片死；dassby 帧验 教育·青少台标+《豆娘》真节目 1920x1080（run #68 旧备选，12-01 bfgd 自愈后暂缓，今 bfgd 全灭启用）。沙箱拉 9s 分片极慢（170s 仅 4.4MB/4s），dassby 沙箱慢已知；同流“辽宁青少”条目今体检 LIVE，手机侧复核缓冲与否。
    "农林卫视": "http://dassby.qqff.top:99/live/农林卫视/index.m3u8",  # 2026-12-07 体检新坏：bfgd 4200000122 分片死（bfgd 全灭）；dassby 帧验 农林卫视台标+农产品访谈真节目 720x576 50fps，画面时钟 07:59:47 与当天对得上；9s 分片 3.0MB 沙箱拉 82s。63.141 ?id=nlws 播 400-689-3979 麦可通卖药已拒。
    "中华特产": "http://dassby.qqff.top:99/live/中华特产/index.m3u8",  # 2026-12-07 体检新坏：bfgd 4200000158 分片死（bfgd 全灭）；dassby 帧验 中华特产台标+肃北剪纸纪录片真节目 720x576 50fps；9s 分片 3.0MB 沙箱拉 55s。
    "湖州新闻综合": "https://ali-xwl.cztv.com/live/huzhouds.m3u8",  # 2026-12-08 体检新坏：hugd.com http://80 端口超时（curl 28），同一源改 https:// 即 200；帧验 公益广告剧带新闻综合台标 1280x720，分片 2s 约 1.7s 拉完；仅改 scheme，同一源同一 auth_key。
    "湖州文化娱乐": "https://hzcm-live.media.hugd.com/613c47f0ab0d4eaa98b21378d0db6ded/0051d31c9dd543a7825eea4e49675b2a.m3u8?auth_key=2277598059-0a5ebfa1c0dc4671b42a60810fc37039-0-fa625b7d1feab612062453c12e3c8887",  # 2026-12-08 体检新坏：同上 http 超时改 https；帧验《开心大赢家》棋牌节目带文化娱乐台标 1280x720，分片约 1.9s。
    "湖州公共民生": "https://hzcm-live.media.hugd.com/1e6b554b9ab74513958c0e1ffe664d22/9acaa7634309494cb29a85eb12136607.m3u8?auth_key=2272900830-9a2389b8bf4e49d580d4ad807423d326-0-ea78a5c7a678c436263582d368f5009e",  # 2026-12-08 体检新坏：同上 http 超时改 https；帧验电视购物带公共频道台标 1280x720，分片约 1.8s。
    "金川乡村": "http://139.203.180.9:90/live/jcxc.m3u8",  # 2027-01-01 域名版死；同池IP版10/10 576p唯一档帧验真节目非并台
    "黑龙江卫视": "http://112.123.243.37:50085/tsfile/live/0142_1.m3u8?key=txiptv&playlive=0&authid=0",  # 2026-12-17 体检：bfgd 连续第二天 PLAYLIST_ONLY（分片空回），换 63.141 hljwshd 备选，二次帧验龙江台标电视剧《雪狼谷》1920x1080 无卖药
    "湖南卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=hnwshd",  # 2026-11-27 换回 1080p：4K 芒果源手机超时（代理和直连都超时），重找无其他 4K 源；63.141 1080p（run #61 已验）
    # 2026-11-20 run #38: 63.141 中继同一共享广告+全超时，25 台换源（8 台帧验替源 + 17 台换同家中继 107.150.60.122，用户手机上东方/河南走它 133/261ms；海南无替源不动）
    "CCTV1": "http://php.jdshipin.com:8880/TVOD/iptv.php?id=rthk33",  # 2026-12-24 txiptv host死；HEVC1080港澳版约4.3Mbps流畅帧验台标，HEVC待手机确认；F05内地版9.1Mbps太重、63.141/198卖药拒,  # 2026-12-05 22:52 用户要 1080p：txiptv 1000_1 帧验 CCTV-1《开讲啦》1920x1080 25fps 9.2Mbps，5.4s 分片 4.7/4.4/4.3s 拉完（比值 0.79-0.87）；若家里移动 WiFi 缓冲则回退 38.75 dsdqbv 720p。
    "浙江卫视": "http://ali-xwl.cztv.com/live/channel011080Plxw.m3u8",  # 2026-11-22 run #49：原 ali-m-l channel001 冻结（序列恒 359977910，PDT 停 2025-12-30），换浙江广电官方另一路 ali-xwl，帧验《津门飞鹰》1080p，序列 101707→101711 推进
    "浙江国际": "http://ali-xwl.cztv.com/live/channel101080Plxw.m3u8",  # 2026-11-22 run #49：原 ali-m-l channel10 同样冻结（序列恒 287140087），换官方 ali-xwl，帧验《孤战迷城》1080p，序列 156835→156840 推进
    "无线新闻": "http://r.jdshipin.com/CkuBd",  # 2026-12-17 用户报无线新闻台坏：原 kylintv 源 720p 帧验机顶盒菜单画面非新闻；换 TVB News 条目的 jdshipin 源，二次帧验无线新闻台台标+2026-12-17 11:06 时钟真直播 1920x1080，序列推进；两条合并只留一条
    "ViuTV": "http://128.14.206.166/pull-f5.flive.douyincdn.com/live/viu.flv",  # 2026-12-17 用户报ViuTV画面卡住后快进追赶：原php.jdshipin跳163189中继，1080p50 4.6Mbps音视频分离fMP4、8s分片4.5MB，沙箱分片拉取不稳（IncompleteRead）真直播带台标；全球搜无muxed HLS替源（iptv-org/Guovin同源，bestK/fanmingming无，indevs池全404，官方viu.tv DRM+香港限定），换douyincdn muxed FLV 1920x1080+AAC约4.7Mbps，两次帧验ViuTV台标真节目内容推进，持续拉流稳定；APTV对FLV支持待手机确认，播不了回退原jdshipin源
    "HOYInfotainment": "https://cdn.qd.je/163189/hoy78",  # 2026-12-19 用户报HOY资讯台播不了：官方hoy.tv全CloudFront国家geo-block（沙箱403，Referer/UA无关），官网已迁ch78-live-stream子域+签名；全球搜中继163189 hoy78帧验HOY78台标真直播1920x1080、画面时钟与当前吻合、序列推进无ENDLIST，换此源免香港节点。原官方 https://hoytv-live-stream.hoy.tv/ch78/index.m3u8 作回退
    "HyundaiHomeShopping": "https://cdnlive.hmall.com/live/ngrp:hmall.stream_pc/playlist.m3u8",  # 2026-12-19 体检新坏：原 livejj.hyundaihmall.com:8443 variant/分片约半数404（Wowza集群不一致）；换官方 cdnlive.hmall.com 同体系pc入口，1280x720约2.1Mbps（官方最高档），12/12全200、两次帧验现代购物LIVE台标真直播、序列推进无ENDLIST
    "RTDocРусский（俄语纪录）": "https://rt-doc.rttv.com/live/rtdru/playlist.m3u8",  # 2026-12-18 体检新坏：原 dvr/rtdru/rtdru1080.m3u8 多次 404（bestK 同死路径）；换官方 live 路径，主播单三档至 1080p/4.35Mbps，两次帧验 RTД 台标俄语纪录片真节目 1920x1080，seq 推进无 ENDLIST，分片 8s 拉 2.9-3.2s。备选 dvr/rtdru/playlist.m3u8 同 feed 但 DVR 窗口 4 小时起播风险，thestream 仅 720p 慢，均拒。
    "新视觉HD": "http://221.7.49.226:50085/tsfile/live/0016_2.m3u8?key=txiptv&playlive=1&authid=0",  # 2026-12-18 体检新坏：bfgd 4200000249 播单活、分片 host 空回（bfgd 全站故障）；换 CCSH txiptv 0016_2，两次帧验新视觉HD台标英超回放真节目 1920x1080，seq 推进无 ENDLIST，5s 分片 4.3MB。备选 txiptv 120.238.84.45:9901 1097_1 分片慢已拒。
    "镇江二套社会民生": "http://cm-wshls.homecdn.com/live/2aa16.m3u8",  # 2026-12-18 体检新坏：原 zjtv-wshls.homecdn.com 同 id 2aa16 主机抖动（播单/分片间歇超时，曾自愈帧验真节目）；换同频道 id 的 cm-wshls.homecdn.com 主机，两次帧验教育·民生台标《健康之路》真节目 1920x1080，seq 推进无 ENDLIST，分片 1.1MB。
    "河北卫视": "https://restream.pdtvhd.com/memfs/1db8c005-9365-4b32-94a4-3736987b5646.m3u8",  # 帧验《大决战》；官方 live101 是美丽河北慢直播风景画面，不用
    "河北经济": "https://tv.pull.hebtv.com/jishi/jingjishenghuo.m3u8?t=1861317538&k=e8306e9c96fbf115da84e7d286ad8734",  # 2026-12-26体检新坏：1.94.31.214签名后端整组死；换河北广电官方tv.pull 960x540唯一档（经济生活台标真节目帧验，签名t至2028-12，官方频道表api.cmc.hebrts.cn可重签）
    "河北都市": "https://tv.pull.hebtv.com/jishi/dushipindao.m3u8?t=1861317538&k=a980d35e55b21c3c19e394a42d2c06b4",  # 2026-12-26体检新坏同上；官方960x540唯一档（河北都市台标真节目帧验，签名至2028-12）
    "河北农民": "https://tv.pull.hebtv.com/jishi/nongminpindao.m3u8?t=1861317538&k=c5151ff181b242b3ffbff7cd14aad195",  # 2026-12-26体检新坏同上；官方现名三农频道960x540唯一档（三农台标真节目帧验，签名至2028-12）
    "河北影视": "https://tv.pull.hebtv.com/zhibo/yingshijupindao.m3u8?t=1861317538&k=b5f6aed98e9c9f5a94993b419a880d58",  # 2026-12-26体检新坏同上；官方2026-05-08已改名文旅体育，960x540唯一档（文旅体育台标真节目帧验，签名至2028-12），条目名暂保留河北影视
    "吉林卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=jlwshd",  # 2026-12-24 txiptv死；63.141帧验台标1080约3.2Mbps,  # 帧验《薛仁贵传奇》ep41
    "云南卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=ynwshd",  # 2026-12-14 体检新坏：WCETV yunnantv 播单 404（复测仍 404）；换 Guovin 63.141 ynwshd，两次帧验云南卫视台标养生节目真节目 1920x1080，序列推进，分片 1.9-2.7s。备选 192.151.150.154 同 feed 亦干净；107.150 播无台标卖药、bestK nn.7x9d.cn 404 已拒，bfgd 能播但分片 9.9s 偏慢且 bfgd 今日抖动。63.141 中继池会轮换，每日体检盯并台，待手机确认。
    "北京卫视": "http://38.75.136.137:98/gslb/dsdqbv/bjwshd.m3u8?auth=test20251009",  # 2026-11-29 run #67：63.141 并到 400-689-3979/金鹿丸卖药循环；Guovin 38.75 dsdqbv 帧验带台标广告时段 1920x1080（次选：38.75 dsdq 中继，bv 分支本次帧验为真节目）。
    "重庆卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=cqwshd",  # 2026-11-22 run #48：107.150 中继并台播同一广告，换回 63.141（播单已验各台独立）
    "东南卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=dnwshd",  # 2026-12-05 bfgd 4200000483 早体检新坏、中午复查仍死（分片 curl 52）；63.141 帧验真节目带台标 1080p，7.6s 分片 2.5s 拉完。备选 107.150 dnwshd 亦真节目；拒 38.75 dsdqpub（已掉 720p 且 10s 分片拉 21.6s）、fjtv 官方（302 后 exit 7）。
    "广西卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gxwshd",  # 2026-11-22 run #48：107.150 中继并台播同一广告，换回 63.141（播单已验各台独立）
    "江苏卫视": "http://38.75.136.137:98/gslb/dsdqbv/jswshd.m3u8?auth=test20251009",  # 2026-11-29 run #67：63.141 并到 400-913-5966 金鹿丸卖药循环；Guovin 38.75 dsdqbv 帧验真节目（台标+古装剧）1920x1080（次选：38.75 dsdq 中继，bv 分支本次帧验为真节目；江苏卫视4K 独立条目未动）。
    "辽宁卫视": "http://204.12.221.218:8181/3m1080p/lnws.m3u8",  # 2026-11-29 run #67：63.141 并到 400-1106-678 卖药循环；Guovin 204.12 帧验真节目（草原纪录片）1920x1080，与 198.204 同 feed，换后复验。
    "山东卫视": "http://198.204.228.26/live/sdwshd.m3u8",  # 2026-11-29 run #67：63.141 并到 400-913-5966 金鹿丸卖药循环；Guovin 198.204 帧验真节目（台标+年代剧）1920x1080（198.204 属中继类主机）。
    "天津卫视": "http://204.12.221.218:8181/3m1080p/tjwshd.m3u8",  # 2026-11-20 63.141 换 107.150 中继
    "天津体育": "http://107.150.60.122/live/tjtv5.m3u8",  # 2026-11-20 63.141 换 107.150 中继
    "三沙卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=ssws",  # 2026-12-31 hnntv官方源404，换63.141中继1080p帧验三沙卫视台标真节目（63.141池盯并台，体检帧验）
    # 2026-11-21 台湾台：61.221.215.25:8800 中继整体冻结——TVBS新闻台/三立戏剧/纬来精采是 40-55 秒循环录像（播单 MEDIA-SEQUENCE 不动、分片逐字节相同），八大戏剧台分片全 404。TVBS新闻台换 modn 4027（2026-11-21 帧验真直播 1080p，序列 189974→189981 推进；沙箱下个别节目段出地域版权 slate，待用户香港节点实测）。大爱二台换 pulltv2（帧验《幸福的青鸟》720p）；大爱一台 URL 不变——pulltv1/pulltv2 裸拉 403、带 Referer: https://www.daai.tv/ 即 200，需另配 daai-referer 插件/模块（与 mov3-referer 同类做法），否则 APTV 仍播不了。7 条 pili 候选沙箱无法验证未上；华视新闻/东森新闻/民视/三立新闻/台视/公视3台/中天综合/纬来精采无替源，留着不动。
    "TVBS新闻": "http://38.64.72.148:80/hls/modn/list/4027/playlist.m3u8",
    "DaAi2": "https://pulltv2.wanfudaluye.com/live/tv2.m3u8",  # key 是上游原名 DaAi2 的 norm_key（不是“大爱二台”，断言已验）
    # 2026-11-19 CCTV-4K 高清：原官方 cctvnews 链接签名过期（auth_key 到期 2026-02-19，403），p.ytelc 404。换 107.150.52.50:82/live/cctv4k.m3u8——中继族中唯一真正出分片的源（同族 38.75/107.150.60.122/192.151.150.154/63.141/104.152.209.49 播单能拉、分片全 404）。2026-11-19 帧验：CCTV 4K 超高清角标、真节目，1080p25 约 15Mbps；注意是 1080p 不是真 2160p。主机不在 256 条强制代理里（美 IP，不走 DIRECT 规则，落 FINAL→代理，无需加规则）。
    "CCTV4K": "http://192.151.150.154/live/cctv4k.m3u8",
    "都市剧场": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=dsjchd",  # 2026-12-22 dsdqpub并台卖药换63.141帧验真
    "广西新闻": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gxxw",  # 2026-12-22
    "广西国际": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gxgj",  # 2026-12-22
    "HTV7": "https://tv.vietanhtv.top/vieon/vieon.php?id=htv7-hd",  # 2026-12-26体检404：dethich间歇404(4/10后5/5)，同vieon后端vietanhtv入口10/10起播1080p帧验HTV7台标AAC有声  # 2026-12-22上游换无信号占位，override回旧源  # 2026-12-03 run #70：107.150 403 连死两天（12-02/12-03 体检）；38.75 dsdqpub 帧验真节目（CCTV 4K 超高清台标+片尾字幕）1920x1080，302 到 204.12。
    # 2026-11-19 CCTV4K真4K：原 xinketongxun 已死（exit 52）。换央视官方阿里云真 4K 流 liveali-tp4k.cctv.cn/live/4K10M.stream/playlist.m3u8——沙箱 403 地域限制（境外出口），未帧验，待用户国内 IP 实测；若播不了，换与 CCTV-4K 高清相同的 107.150.52.50 1080p 源。
    "CCTV4K真4K": "https://liveali-tp4k.cctv.cn/live/4K10M.stream/playlist.m3u8",
    # 2026-11-19 CETV-1：原 GITV 117.161.133.51 已死（2026-11-14 审计 exit 52）。换移动 PLTV 同族源 .../3221225753（CETV-2 已换 .../3221225756 同族），沙箱无法直连，待用户移动网实测；备选未验：txycsbl.centv.cn/zb/0628cetv1.m3u8（CETV 自有 CDN）、charging-rh.ha.chinamobile.com 河南移动 GITV。
    "CETV1": "http://223.110.241.204:6610/gitv/live1/G_CETV-1/G_CETV-1/",  # 2026-11-20 换 GITV 全国源（陕西 PLTV 直连仍 0 字节；沙箱无法直连，待用户实测）
    "东方卫视": "http://bp-resource-dfl.bestv.cn/148/3/video.m3u8",  # 2026-11-29 run #67：63.141 并到 400-1106-678 卖药循环；bestK BesTV 官方 CDN 帧验真节目（台标+舞剧《栋梁》）1920x1080。
    "甘肃卫视": "http://69.30.245.50/live/gswshd.m3u8",  # 2026-12-05 38.75 dsdqpub 翻卖药（400-689-3979，无台标），63.141 亦卖药（金鹿丸）；69.30 帧验真节目《飞虎神鹰》37 带台标 1080p，两次拉取 1.7s/2.3s。备选 bfgd 4200000119 亦真节目但 5s 分片拉 6.3s 偏慢；198.204/74.91 均卖药。
    "安徽卫视": "http://204.12.221.218:8181/3m1080p/ahws.m3u8",  # 2026-11-29 run #67：63.141 并到 400-1106-678 卖药循环；Guovin 204.12 帧验带台标广告时段 1920x1080，与 198.204 同 feed，换后复验正片。
    "深圳卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=szwshd",  # 2026-11-22 run #48：107.150 中继并台播同一广告，换回 63.141（播单已验各台独立）
    "河南卫视": "http://107.150.60.122/live/hawshd.m3u8",  # 2026-12-06 体检新坏：69.30 haws 302 死；107.150 两次帧验真节目（河南卫视台标+少儿动画正片）1920x1080，10s 分片 1.9s。63.141 播 400-066-2600、38.75 dsdqpub 播 400-689-3979 卖药已拒；173.208 302、txiptv 000、bestK 签名 000 全死。107.150 后端轮换，偶有拉取失败。
    "湖北卫视": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=hbwshd",  # 2026-11-22 run #48：107.150 中继并台播同一广告，换回 63.141（播单已验各台独立）
    "青海卫视": "http://38.75.136.137:98/gslb/dsdqpub/qhws.m3u8?auth=testpub",  # 2026-12-03 run #70：63.141 分片 404（历史卖药 feed）；38.75 dsdqpub 帧验青海卫视台标+盐官古城纪录片 1920x1080；解掉滞留 4 台之一；198.204 拒（跳 applive/byt 卖药 400-1106-678）、bfgd 4200000111 空回應。
    # 2026-11-19 福建海峡卫视：原 Guovin 源 38.64.72.148 modn 404 已死（2026-11-14 审计即死，用户 2026-11-19 04:00 报不能看）。换官方源：r.jdshipin 短链跳转到 live1-fuyun.fjtv.net/haixiapd/hd/live.m3u8（海博TV 官方流，640x360/25fps，分片实测 200）。注意：2026-11-19 04:0x 帧验为“因版权问题暂时无法观看”slate——官方流在部分节目时段黑屏，待用户白天实测内容；短链每次跳转带 _upt 参数，勿写死最终 URL。备选未验：pi.0472.org/hls/hxws.m3u8（沙箱无法直连）。
    # 2026-12-15 体检新坏：r.jdshipin 短链 302 跳 127.0.0.1 死，官方 fjtv 直链同样跳 127（沙箱出口拦截）；Guovin modn 4009 仍 404、italkbbtv 是网页、pi.0472 空回應。换 iptv-org streams 的 ip1.xiaomidadi.cn:8004 源，两次帧验海峡卫视台标真节目《本色华年》1920x1080 HEVC、序列推进（7149→7164）、分片 2.1s。
    "福建海峡卫视": "http://r.jdshipin.com/WtYt3",  # 2026-12-30 xiaomidadi整host死0/6；换回官方短链10/10 1080p国语帧验海峡台标（晚间版权垫片风险、缓冲待手机确认）
    "福建综合": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=fjzh",  # 2026-12-28 原8.138源官方360p版权垫片；63.141 720p帧验f综合台标《公诉》国语约0.8Mbps流畅；F05 slot18有1080p但8.57Mbps太重备选http://120.40.39.246:352/newlive/live/hls/18/live.m3u8；后端107.150中继池体检盯并台
    # 2026-11-19 澳门体育/澳门综艺：原 cdn6.163189.xyz 中继已死（200 但无 #EXTM3U，2026-11-14 审计即死，用户 2026-11-19 12:04 报不能看）。先换 TDM 官方流（live3.tdm.com.mo）run #28 上线，但用户刷新后仍超时——TDM 直连疑似限澳门 IP。改换同中继的另一入口 cdn.qd.je/163189/{amty,amzy}（与在播的澳视卫星/澳视澳门同族：jdshipin 短链解析后就是 cdn.qd.je/163189/as、asam），2026-11-19 12:25 沙箱实测：主播单→cdn6.cc.cd 变体→分片 200（~3.5MB/10s），1080p25 h264，帧验真内容（体育=澳门大赛车直播，综艺=电视剧+澳门综艺角标）。
    # 2026-12-06 还原：TDM 官方 720p 四路用户手机全超时（与 11-19 相同，疑限澳门 IP），换回 163189 中继（录播循环，至少能放；待中继恢复直播再复查）。
    # 2026-12-17 全球深查：163189 四台仍录播（ENDLIST 6分片）。发现澳广视官方海外CDN
    # live5.tdm.com.mo（别名globallive；此前试的是澳门本地live3/locallive）。四台1920x1080
    # 无ENDLIST、序列推进；澳视澳门两帧04:04→04:08 12月17日真节目带台标，卫星/体育/综艺
    # 凌晨版权slate（序列推进）。大陆直连live5疑超时，靠Loon代理海外节点播，待手机确认；
    # 若手机超时则回退163189录播。官网api get-domain按网络返回live3→live5映射。
    "澳视澳门": "https://live5.tdm.com.mo/ch1/ch1.live/playlist.m3u8",
    "澳视卫星": "https://live5.tdm.com.mo/ch3/ch3.live/playlist.m3u8",
    "澳门体育": "https://live5.tdm.com.mo/ch4/sport_ch4.live/playlist.m3u8",
    "澳门综艺": "https://live5.tdm.com.mo/ch6/hd_ch6.live/playlist.m3u8",
    # 2026-11-20 地方台深查换源（371 台全验：真节目 76、死 157、播单活分片死 31、
    # 广告循环 13、夜间测试卡 94；201 个目标猎手 hunt，帧验找到 21 个替补）：
    # 浙江 6 个广告台：原 ali-m-l.cztv.com channel003/004/006 在播同步购物广告
    # （祖信堂天麻，倒计时停 01:14，30 分钟后分片字节相同=冻结循环）；换浙江广电
    # 官方另一路 ali-xwl.cztv.com 同编号 channel，帧验真节目（经济生活=电视剧《上有老
    # 下有小》1080p，民生=篮球赛，教科=直播推进；教科深夜自带招商二维码横幅，是该台
    # 自身编排）。4 个经济生活/经济/经视/生活本就是同一路 channel003 的重复条目。
    "浙江经济生活": "http://ali-xwl.cztv.com/live/channel031080Plxw.m3u8",
    "浙江经济": "http://ali-xwl.cztv.com/live/channel031080Plxw.m3u8",
    "浙江经视": "http://ali-xwl.cztv.com/live/channel031080Plxw.m3u8",
    "浙江生活": "http://ali-xwl.cztv.com/live/channel031080Plxw.m3u8",
    "浙江民生": "http://ali-xwl.cztv.com/live/channel061080Plxw.m3u8",
    "浙江教科": "http://ali-xwl.cztv.com/live/channel041080Plxw.m3u8",
    # 2026-12-15 地方台高清检查（214 台全测）：以下 4 台现源为 ali-m-l 同频道
    # 720p 版，同路径 1080p 版实测 LIVE 1920x1080 h264、帧验真节目带浙江台标
    # （浙江休闲台帧为自家购物广告时段），换 1080p 版。余姚姚江文化
    # SXyuyao3/1080p 画面解码损坏（花屏竖条），已拒、保留现源。
    "浙江教育": "http://ali-m-l.cztv.com/channels/lantian/channel04/1080p.m3u8",
    "浙江休闲": "http://ali-m-l.cztv.com/channels/lantian/channel006/1080p.m3u8",
    "浙江数码时代": "http://ali-m-l.cztv.com/channels/lantian/channel12/1080p.m3u8",
    "数码时代": "http://ali-m-l.cztv.com/channels/lantian/channel12/1080p.m3u8",
    # 浙江 6 个县级台：原 freetv.fun 全死（522），换浙江广电官方 cztvcloud
    # lantian SX* 720p（?zzhed），帧验真节目；嵊泗帧为停机检修测试卡（无台标，
    # 身份靠路径判定，恢复播出后需复验），其余 5 台均为真节目。
    "兰溪新闻综合": "http://l.cztvcloud.com/channels/lantian/SXlanxi1/720p.m3u8?zzhed",
    "嵊州新闻综合": "http://l.cztvcloud.com/channels/lantian/SXshengzhou1/720p.m3u8?zzhed",
    "嵊泗综合": "http://l.cztvcloud.com/channels/lantian/SXshengsi1/720p.m3u8?zzhed",
    "平湖新闻综合": "http://l.cztvcloud.com/channels/lantian/SXpinghu1/720p.m3u8?zzhed",
    "开化新闻综合": "http://l.cztvcloud.com/channels/lantian/SXkaihua1/720p.m3u8?zzhed",
    "武义新闻综合": "http://l.cztvcloud.com/channels/lantian/SXwuyi1/720p.m3u8?zzhed",
    "永嘉新闻综合": "http://l.cztvcloud.com/channels/lantian/SXyongjia1/720p.m3u8?zzhed",
    # 广东 3 台 + 金鹰卡通：原 38.75 中继播单活、分片 404（两次复测）；换 txiptv
    # 120.198.84.146:9901/tsfile（与 5/5+ 移除的 223.78.65.165 不同 host），帧验
    # 真节目（珠江=电视剧，体育=CBA 俱乐部杯广州龙狮直播，新闻=纪录片，卡通=动画）。
    # 注意是 txiptv 家族，若用户反馈卡，先回 38.75 再找。
    "广东珠江": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gdzj",  # 2026-12-24 txiptv9901死；63.141帧验1080,
    "广东体育": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gdty",  # 2026-12-24 63.141帧验720流畅，163189版1080约8.6Mbps重,
    "广东新闻": "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=gdxw",  # 2026-12-24 63.141帧验720唯一合格,
    "金鹰卡通": "http://dassby.qqff.top:99/live/%E9%87%91%E9%B9%B0%E5%8D%A1%E9%80%9A/index.m3u8",  # 2026-12-24 dassby帧验1080唯一，沙箱慢待手机验缓冲,
    # Astro欢喜台：原 QTV DRM 源无法解码；换 cdn3.indevs.in，帧验真节目（《金针缘》）。
    "Astro欢喜": "https://cdn3.indevs.in/stream/live/hxt/",
    # 辽宁影视剧：原 dassby 生路径（中文未编码）分片 404；换同一 URL 的百分号编码版，
    # 帧验真节目（《烽火英雄传》1080p+沈阳本地广告条）。
    "辽宁影视剧": "http://dassby.qqff.top:99/live/%E8%BE%BD%E5%AE%81%E5%BD%B1%E8%A7%86%E5%89%A7/index.m3u8",
    # 辽宁经济、广东民生：帧验真节目，但沙箱测分片极慢（辽宁经济 ~0.1-0.8Mbps，
    # 广东民生 ~0.3Mbps），可能卡；原源一个是购物广告循环、一个已死，先换上，
    # 待用户实测，若卡再撤。
    "辽宁经济": "http://dassby.qqff.top:99/live/辽宁经济/index.m3u8",
    "广东民生": "http://183.11.239.36:808/hls/18/index.m3u8",
    # 2026-11-14 泰国台缓冲降码率：源是单一码率、无低清晰度可降，
    # 节点无关（香港/新加坡/日本都缓冲）。thaimomo -3(2.3M)->-2(1.2M，同 576p)，
    # -1(240p) 13:19 已验证可用但用户认为不是码率问题，先撤回，保留 -2；
    # DLTV 3128k->1328k (SMIL 低码率分片实测可用)；x2/tpchannel 强制 480p。
    # NBT 未换：iiptvcdn chunklist 会话 ID 每次抓取都变，无法固定低码率地址；
    # Vipa 未换：音频是独立 EXT-X-MEDIA，单指视频分片会丢声音。
    "3HD": "https://live-us1.thaimomo.com/live-as/ch3hd-2/playlist.m3u8",
    "AmarinTV": "https://live-us1.thaimomo.com/live-as/chamarin-2/playlist.m3u8",
    "Channel8": "https://live-us1.thaimomo.com/live-as/cheight-2/playlist.m3u8",
    "MCOT": "https://live-us1.thaimomo.com/live-as/chmcothd-3/playlist.m3u8",  # 2026-12-17 体检：官方 edge 源沙箱四次空回 DEAD，thaimomo 已恢复，帧验 MCOT HD30 LIVE 台标时钟吻合 1024x576，换回 thaimomo
    "VTV1": "https://luuchieu.truyenhinhso.vn/media/live/C90B082632CD4A75F4B3EDB3/index.m3u8",  # 2026-12-06 体检新坏：dethich vtv1 404 死；luuchieu 帧验 VTV1 台标+新闻真节目 1280x720，5.6s 分片 2.3s。
    "NationTV": "https://live-us1.thaimomo.com/live-as/chNation-2/playlist.m3u8",
    "ThairathTV": "https://live-us1.thaimomo.com/live-as/chthairathhd-2/playlist.m3u8",
    "WorkpointTV": "https://live-us1.thaimomo.com/live-as/chworkpointt-3/playlist.m3u8",  # 2026-12-20 体检新坏：Rumble 官方直播间已结束、子播单全404，全球无1080p真直播替源（v2h泰国限定403、AIS/3BB DASH+DRM）；换回 thaimomo 最高档 -3，1024x576约2.22Mbps、10s分片拉1.7-2.0s，两帧LIVE台标曼谷时钟吻合真直播。576p兜底，官方开新1080直播间再换回。
    "13SiamThai": "https://live.x2.co.th/live/13livetv-th_480p/index.m3u8",
    "BoonniyomTV": "https://live.x2.co.th/live/bntv_480p/index.m3u8",
    "ThaiParliamentTelevision": "https://ch1-live.tpchannel.org/live/channel1.m3u8",
    # 2026-11-14 13:2x 换源（非码率问题）：CCTV-1 播放正常，证明用户线路没问题，
    # 是 thaimomo 服务器本身脆弱（分片窗口仅 1-3 个、90 秒过期）。以下 3 台换到
    # 其他主机（均实测可用）：ThaiPBS->ByteArk 480p（600 分片大窗口）；
    # News1->live14 低码率（6 分片）。v2h-cdn 全部 403（泰国限定），其余台无替代源。
    "ThaiPBS": "https://thaipbs-live.cdn.byteark.com/live/playlist_480p/index.m3u8",
    "News1": "http://news1.live14.com/stream/news1_low.m3u8",
    "DLTV1": "https://cdn-live.dltv.ac.th/smil:origin01-dltv-01-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV2": "https://cdn-live.dltv.ac.th/smil:origin01-dltv-02-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV3": "https://cdn-live.dltv.ac.th/smil:origin01-dltv-03-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV4": "https://cdn-live.dltv.ac.th/smil:origin01-dltv-04-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV5": "https://cdn-live.dltv.ac.th/smil:origin01-dltv-05-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV6": "https://cdn-live.dltv.ac.th/smil:origin02-dltv-06-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV7": "https://cdn-live.dltv.ac.th/smil:origin02-dltv-07-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV8": "https://cdn-live.dltv.ac.th/smil:origin02-dltv-08-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV9": "https://cdn-live.dltv.ac.th/smil:origin02-dltv-09-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV10": "https://cdn-live.dltv.ac.th/smil:origin02-dltv-10-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV11": "https://cdn-live.dltv.ac.th/smil:origin03-dltv-11-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV12": "https://cdn-live.dltv.ac.th/smil:origin03-dltv-12-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV13": "https://cdn-live.dltv.ac.th/smil:origin03-dltv-13-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV14": "https://cdn-live.dltv.ac.th/smil:origin03-dltv-14-adaptive.smil/chunklist_b1328000_slth.m3u8",
    "DLTV15": "https://cdn-live.dltv.ac.th/smil:origin03-dltv-15-adaptive.smil/chunklist_b1328000_slth.m3u8",
    # 港澳台 5 个台的新源（2026-11-11 全表排查后找到，变体列表实测有直播分片）
    "明珠": "https://10.fast.hidns.vip/163189/mzt/",  # 2026-12-27 用户要求修复1080p：原jdshipin短链跳163189分离fMP4 HEVC 1920x1080p50，帧验Pearl台标真节目，默认英语音轨(en)+中文备选，视频约2.2Mbps；改后端直达去跳转，起播0.7-0.9s。全球候选全收敛163189同一feed，cdn6.cc.cd muxed版ENDLIST冻结已拒，vpstv 403。hidns.vip已并入jtbc-proxy.list走策略。
    "凤凰中文": "http://php.jdshipin.com/TVOD/iptv.php?id=fhzw",  # 与凤凰卫视台同一条流
    "凤凰资讯": "http://php.jdshipin.com/TVOD/iptv.php?id=fhzx",  # 替换原来的 FLV 直连
    "凤凰香港": "http://43.152.224.209/qctv.fengshows.cn/live/0701phk72.m3u8",  # 2026-12-20 体检抽查冻结：原jdshipin yDoTN跳163189 fhhk序列停滞、帧日期9月24日录播循环；bestK cdn6 fhhk链接失效、indevs/modn/douyincdn无此台，全球无1080真直播。换凤凰秀官方香港台feed最高档720p（0701phk72），1280x720约0.8-1.3Mbps、4s分片拉1.9-2.2s，三帧香港台台标+LIVE时钟12月20日真直播。须IP主机http版，域名/https版沙箱403或秒断；待手机确认起播/分流。
    "千禧经典": "http://php.jdshipin.com/TVOD/iptv.php?id=tvbc",  # TVB千禧经典台
    "无线星河": "https://cdn3.indevs.in/stream/live/tvbxh/",  # 2026-11-22 run #48：原 jdshipin/163189 中继冻结循环（sequence 卡 2489），换 indevs（帧验《玫瑰战争》1080p；只推干净 base URL，variant 的 per-fetch token 不写）
    "天映频道": "https://cdn3.indevs.in/stream/live/typd/",  # 2026-12-25 晚用户决定还原：今晚换的 kimwang 源是粤语音轨，用户要国语，选回 indevs typd 国语版并接受晚间 host 可能卡。粤语源 50.7.38.210:8072/ctv18_twn 流畅但粤语，备选 31.43.191.125 已 404
    "翡翠": "https://10.fast.hidns.vip/163189/fct/",  # 2026-12-27 用户要求修复1080p：改163189后端直达去jdshipin解析跳转，分离fMP4 HEVC 1920x1080p50约4.9Mbps，帧验翡翠台台标真节目、双音轨默认au1粤语，起播0.7-0.8s；cdn6.cc.cd muxed H264版8.6Mbps太重已拒，iptv-org候选连不上。hidns.vip已并入jtbc-proxy.list。原fct3入口见下行历史注释。  # 2026-12-05 用户报看三四秒就缓冲：txiptv 1080p50、8.7Mbps，4.2s 分片沙箱拉 40 秒，跟 12-04 央视 1 台 F05 同因；fct3 帧验真翡翠台（台庆综艺+翡翠台台标）HEVC 1080p，4.8MB 分片拉 2.4s。注：2026-11-22 run #48 曾因 jdshipin/163189 入口抖动换走，这次 fct3 入口两次拉取都快，先用；备选：北美版 j1（TVBJ1 台标，节目编排不同）、原 txiptv 1020_1。
    "华丽翡翠": "https://cdn3.indevs.in/stream/live/hlt/",  # 2026-12-17 下午全球深查：原 jdshipin thuYX/163189 jade 是 ENDLIST 6分片录播循环（1970时间戳、序列冻结）；换 indevs hlt（东南亚版翡翠台信号，Astro华丽台2020已停播合并，台标为翡翠台、无港版时钟，与港版翡翠台编排不同），帧验《东张西望》1920x1080p50、无ENDLIST、序列实时推进；163189 hlfct 真直播但仅720p已拒。只推干净 base URL。待手机确认起播/缓冲。
    "翡翠台北美版": "https://cdn6.cc.cd/163189/j1",  # 2026-12-25 用户报昨天起手机不能看：原 jdshipin id=j1 解析器跳转（约2s）跳 cdn5.163189.xyz master 再跳 cdn6.cc.cd 后端，沙箱帧验 TVBJ1 台标真北美版 1080p 约4.3Mbps、序列推进，但手机侧播不了。全球搜（Guovin/bestK/iptv-org/suxuang/ANOKO/mavin/indevs/douyincdn）只有 163189 这一条真北美版 feed，其他候选为港版 fct/fct2 错台、cdn3.163189 409、freetv 522。改后端直达去解析器跳转，起播0.6-0.8s、10s分片拉2.1-2.8s。待手机确认；仍播不了疑 cdn6.cc.cd 不在256条force-proxy规则内走直连被挡，需加规则。
    "RTHK31": "http://php.jdshipin.com:8880/TVOD/iptv.php?id=rthk31",  # 2026-12-05 用户报 31-35 超时：31 官方 Akamai 只走香港节点，沙箱 403 属预期拦截，源没挂；163189 中继帧验真 RTHK 31（乒乓世界杯准决赛+RTHK31 台标）1080p，10s 分片 6.3MB 拉得快。33/34/35 无任何非 Akamai 备选，只能等香港节点恢复。,  # 2026-11-22 run #48：原 jdshipin/163189 中继入口抖动、用户看不了，换 txiptv 120.198.84.146（帧验翡翠台台标 1080p；不是已删的 223.78.65.165）
    "RTHK33": "http://php.jdshipin.com:8880/TVOD/iptv.php?id=rthk33",  # 2026-12-19 用户报33-35超时全球搜源：官方Akamai香港限定沙箱403、官网-vos-live入口同限；33全天转播CCTV-1港澳版，jdshipin rthk33跳163189/cctv1，两帧CCTV-1综合台标《梦想城》推进，HEVC1920x1080约4.2Mbps、8s分片拉2.4-2.7s、无ENDLIST序列推进。无RTHK33台标、港澳版与内地版画面难区分，HEVC兼容待手机确认。原源 rthktv33-live.akamaized.net/hls/live/2101641/RTHKTV33/master.m3u8；官网备选 rthktv33-vos-live.akamaized.net/Content/HLS/Live/channel(rthk_ch33)/index.m3u8（香港限定未验）。
    "RTHK34": "https://english-livebkali.cgtn.com/live/doccgtn.m3u8",  # 2026-12-19：34全天转播CGTN Documentary，全球无RTHK信号中继（163189/indevs/douyincdn/modn/六中继池/聚合全查无），换CGTN Documentary官方全球流，两帧CGTN DOCUMENTARY台标真节目，1920x1080 4.54Mbps、分片拉1.8s、无ENDLIST序列推进，免香港节点。原源 rthktv34-live.akamaized.net/hls/live/2101642/RTHKTV34/master.m3u8。
    "RTHK35": "http://38.64.72.148/hls/modn/list/2012/playlist.m3u8",  # 2026-12-19：35全天转播CGTN英语频道，全球无RTHK信号中继，换modn list/2012（CGTN英语信号，多帧CGTN台标真节目、与CGTN官方amagi同节目交叉确认），1920x1080约2.75Mbps、6s分片拉1.3-1.8s、无ENDLIST序列推进，免香港节点。备选CGTN amagi master 5.86Mbps偏重。原源 rthktv35-live.akamaized.net/hls/live/2101643/RTHKTV35/master.m3u8。
    # 全量排查修复（2026-11-14）：以下 5 个台的上游源已死，改用实测直播源
    "CCTV6电影": "http://120.40.39.246:352/newlive/live/hls/7/live.m3u8",  # 2026-12-04 音画不同步：与 CCTV-6 同源，跟 CCTV-6 一起换到 F05 slot 7。
    "安多卫视": "http://play.kankanlive.com/live/1711956137852982.m3u8",  # DB AndoTV.cn，内容待用户确认
    "新昌新闻综合": "https://l.cztvcloud.com/channels/lantian/SXxinchang1/720p.m3u8",
    "武进生活": "https://live.wjyanghu.com/live/CH2.m3u8",
    "TonghuaTV": "https://stream2.jlntv.cn/tonghua1/sd/live.m3u8",  # 沙箱测速很慢，唯一直播源
    # 2026-12-23 体检：freem3u整站502越南17台全灭，16台换源帧验1080p真节目
    # （vmttv解析器id与freem3u vid同号、间歇404起播慢待手机测；HTV5/Vie两台
    # dethich优先；ON BiBi duckdns直连起播快；广南已并入岘港、2026-12-23 用户同意删条目（EXCLUDE_KEYS））
    "AsianFoodNetworkVietnam": "https://freem3u.xyz/api/live/play.m3u8?vid=215",
    "HTV5": "https://dethich.pw/htv5/index.m3u8",
    "ONBiBi": "http://tldigital-vtvcab-tl4941320.duckdns.org:18080/263.m3u8?AdaptiveType=HLS",
    "ONCine": "https://freem3u.xyz/api/live/play.m3u8?vid=176",
    "ONEChannel": "https://freem3u.xyz/api/live/play.m3u8?vid=182",
    "ONInfoTV": "https://freem3u.xyz/api/live/play.m3u8?vid=189",
    "ONKids": "https://freem3u.xyz/api/live/play.m3u8?vid=179",
    "ONLife": "https://freem3u.xyz/api/live/play.m3u8?vid=188",
    "ONMovies": "https://freem3u.xyz/api/live/play.m3u8?vid=181",
    "ONMusic": "https://freem3u.xyz/api/live/play.m3u8?vid=185",
    "ONStyleTV": "https://freem3u.xyz/api/live/play.m3u8?vid=184",
    "ONTrendingTV": "https://freem3u.xyz/api/live/play.m3u8?vid=186",
    "CaoBangTV": "https://vtvgolive-ott4.vtvdigital.vn/live/caobangtv/playlist.m3u8",  # 2026-12-24 thingnet后端404；VTV ott4帧验CRTV台标720最高档起播5/5
    "ONVieDramas": "https://tv.vietanhtv.top/vieon/vieon.php?id=vie-dramas-hd",  # 2027-01-01 dethich404；vietanhtv10/10 1080p帧验ON Vie DRAMAS越南语,
    "ONVieGiaiTri": "https://tv.vietanhtv.top/vieon/vieon.php?id=vie-giai-tri-hd",  # 2027-01-01 dethich404；vietanhtv10/10 1080p帧验ON Vie GIAI TRI越南语,
    "OutdoorChannelVietnam": "https://freem3u.xyz/api/live/play.m3u8?vid=216",
    "VinhLongTV5": "https://freem3u.xyz/api/live/play.m3u8?vid=91",
    "ABCNewsLive": "https://pb-0n3n2ej0w8pl9.akamaized.net/ABCNewsLive_Disney.m3u8",  # 2026-12-23 Xumo 504，换ABC/Disney官方Akamai 1080p HEVC帧验真节目
}

# 备用线路：同名同组多一条 URL。注意 2026-11-15 实测：APTV 在同一订阅内
# 不会把同名条目合并成多线路，而是显示成多个同名频道行，所以死线路只会
# 添乱——候选一律先验证再挂，挂上去的必须是能播的。
# gaoma 全族已死：5 个镜像（douzhicloud / 117.144.58.42 / nctv / kmhlzxs / mg）
# 2026-11-15 04:02 用户实测全部超时（家中网+代理），勿再挂。机制保留待用。
EXTRA_LINES = {}

# 越南/老挝/菲律宾只收实测能播的源（用户要求这三个组的台必须是好的）。
# 2026-11-13 逐条验证：120 条里 94 条直播（取到 m3u8 且首个分片能下载），
# 其余 26 条（403/404/超时/非 HLS）不在此表，每天重建也不会把它们加回来。
# 要加新台：先实测能播，再把 URL 加进这张表。
LIVE_SEA_URLS = {
    'http://122.55.252.134:8443/live/bba5b536faeacb9b56a3239f1ee8e3b3/1.m3u8',
    'http://125hvt.ddns.net:21585/vtv2/playlist.m3u8',
    'http://dethich.pw/vtv5tn/index.m3u8',
    'http://tldigital-17th06day-tl9648290.duckdns.org/tv.m3u8',
    'https://618b88f69e53b.streamlock.net/THDT2/thdttv2/chunklist.m3u8',
    'https://67tz1gnwrvxic.cmccdn.net/hls/NGHEANTV/03.m3u8',
    'https://amagi-live.ondemandkorea.com/amgplt0456.m3u8',
    'https://amg00861-amg00861c10-rakuten-uk-3152.playouts.now.amagi.tv/playlist.m3u8',
    'https://amg01868-amg01868c3-tvbanywhere-us-4491.playouts.now.amagi.tv/playlist/amg01868-tvbusa-tvbvietnam-tvbanywhereus/playlist.m3u8',
    'https://amg19223-amg19223c11-amgplt0352.playout.now3.amagi.tv/playlist/amg19223-amg19223c11-amgplt0352/playlist.m3u8',
    'https://amg19223-amg19223c12-amgplt0352.playout.now3.amagi.tv/playlist/amg19223-amg19223c12-amgplt0352/playlist.m3u8',
    'https://amg19223-amg19223c2-amgplt0351.playout.now3.amagi.tv/playlist/amg19223-amg19223c2-amgplt0351/playlist.m3u8',
    'https://amg19223-amg19223c3-amgplt0351.playout.now3.amagi.tv/playlist/amg19223-amg19223c3-amgplt0351/playlist.m3u8',
    'https://amg19223-amg19223c4-amgplt0351.playout.now3.amagi.tv/playlist/amg19223-amg19223c4-amgplt0351/playlist.m3u8',
    'https://dethich.pw/dongnai3/index.m3u8',
    'https://dethich.pw/htv1/index.m3u8',
    'https://dethich.pw/htv2/index.m3u8',
    'https://dethich.pw/htv3/index.m3u8',
    'https://dethich.pw/htv7/index.m3u8',
    'https://freem3u.xyz/api/live/play.m3u8?vid=193',  # HTV7上游新URL入场券，override换回dethich
    'https://live.mediatech.vn/live/2859591eef2e92249b682db021f4247c364/chunklist.m3u8',  # 义安1080p新源
    'https://dethich.pw/htv9/index.m3u8',
    'https://dethich.pw/htvcphim/index.m3u8',
    'https://tv.vietanhtv.top/vieon/vieon.php?id=htvc-phim',
    'https://tv.vietanhtv.top/vieon/vieon.php?id=htvc-phu-nu',
    'https://dethich.pw/htvcphunu/index.m3u8',
    'https://dethich.pw/thvl1/index.m3u8',
    'https://dethich.pw/thvl4/index.m3u8',
    'https://dethich.pw/vtv1/index.m3u8',
    'https://dethich.pw/vtv10/index.m3u8',
    'https://dethich.pw/vtv3/index.m3u8',
    'https://dethich.pw/vtv4/index.m3u8',
    'https://dethich.pw/vtv5/index.m3u8',
    'https://dethich.pw/vtv5tnb/index.m3u8',
    'https://dethich.pw/vtv6/index.m3u8',
    'https://dethich.pw/vtv7/index.m3u8',
    'https://dethich.pw/vtv8/index.m3u8',
    'https://dethich.pw/vtv9/index.m3u8',
    'https://freem3u.xyz/api/live/play.m3u8?vid=151',
    'https://freem3u.xyz/api/live/play.m3u8?vid=176',
    'https://freem3u.xyz/api/live/play.m3u8?vid=177',
    'https://freem3u.xyz/api/live/play.m3u8?vid=178',
    'https://freem3u.xyz/api/live/play.m3u8?vid=179',
    'https://freem3u.xyz/api/live/play.m3u8?vid=180',
    'https://freem3u.xyz/api/live/play.m3u8?vid=181',
    'https://freem3u.xyz/api/live/play.m3u8?vid=182',
    'https://freem3u.xyz/api/live/play.m3u8?vid=184',
    'https://freem3u.xyz/api/live/play.m3u8?vid=185',
    'https://freem3u.xyz/api/live/play.m3u8?vid=186',
    'https://freem3u.xyz/api/live/play.m3u8?vid=188',
    'https://freem3u.xyz/api/live/play.m3u8?vid=189',
    'https://freem3u.xyz/api/live/play.m3u8?vid=215',
    'https://freem3u.xyz/api/live/play.m3u8?vid=216',
    'https://freem3u.xyz/api/live/play.m3u8?vid=91',
    'https://jstre.am/live/jsl:nX5eC7gQvZb.m3u8',
    'https://live-hq.evgcdn.net/live/2851dc2c9af68834814a89e61db0faee561/chunklist.m3u8',
    'https://live.canthotv.vn/cs2/live.stream/playlist.m3u8',
    'https://live.canthotv.vn/cs3/tv/chunklist.m3u8',
    'https://live.canthotv.vn/live/tv/chunklist.m3u8',
    'http://tldigital-vtvcab-tl4941320.duckdns.org:18080/263.m3u8?AdaptiveType=HLS',
    'https://live.cltv36.tv:5443/LiveApp/streams/cltvlive.m3u8',
    'https://live.mediatech.vn/live/2859145290d0d7947ef88b6240123b62474/chunklist.m3u8',
    'https://live.mediatech.vn/live/285b59a111d76974225a8e3004bfc31a509/chunklist.m3u8',
    'https://livefta.malimarcdn.com/ftaedge00/laosvtv.stream/playlist.m3u8',
    'https://livefta.malimarcdn.com/ftaedge00/laothaius.sdp/playlist.m3u8',
    'https://livefta.malimarcdn.com/ftaedge00/teatv.sdp/playlist.m3u8',
    'https://livefta.malimarcdn.com/ftaedge00/uniquely.sdp/playlist.m3u8',
    'https://stream-243529.castr.net/6842a712b68c56f675d988f1/live_b60a96e056fc11f084c05f5d0649296b/rewind-1800.m3u8',
    'https://stream-243529.castr.net/6842a712b68c56f675d988f1/live_f5ac22b0566511f0805217b960326aaa/rewind-1800.m3u8',
    'https://stream.kdlc.click/hls/0/stream.m3u8',
    'https://stream.langsontv.vn/live/2855dfeccb7f49a41a2b0441b3bfeda413c/playlist.m3u8',
    'https://stream.langsontv.vn/live/285c78da0c246524c90917842f8de03bd21/playlist.m3u8',
    'https://stream.thingnet.vn/live/smil:CRTV.smil/chunklist.m3u8',
    'https://vtvgolive-ott4.vtvdigital.vn/live/caobangtv/playlist.m3u8',
    'https://streaming.thainguyentv.vn/hls/livestream.m3u8',
    'https://tv.ctvcamau.vn/live/tv/tv.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/bsod999cuteptgyoutuber/1234567890/manifest/sctv3/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv11/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv12/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv13/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv14/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv16/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv18/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv19/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv2/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv20/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv4/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv6/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv7/master.m3u8',
    'https://vtvgolive-sctvdrm.vtvdigital.vn/manifest/sctv9/master.m3u8',
}

# 泰国只收实测能播的源（与越南/老挝/菲律宾同一标准）。
# 2026-11-14 逐条验证：73 条里 56 条直播（取到 m3u8 且首个分片能下载），
# 其余 17 条不在此表：8 条 v2h-cdn 403（Ch7/GMM25/MONO29/One31/JKN18/TNN16/
# Drama/Thaiban，换 UA+Referer 仍 403，疑似泰国境内限定）、ALTV 403、6 条超时无
# 响应、1 条分片 404、1 条裸 TS 流（World Entertainment TV 42）。每天重建也不会
# 把它们加回来；要加新台：先实测能播，再把 URL 加进这张表。
LIVE_TH_URLS = {
    'http://103.253.74.210:7070/stream/118/index.m3u8',
    'http://103.253.74.210:7070/stream/89/index.m3u8',
    'http://122.155.12.107:1935/live/sbt_tv_aac_300/playlist.m3u8',
    'http://180.180.243.239/streams/3/hls',
    'http://dopachannel.truegse.com/live/dopatv03.m3u8',
    'http://symc-cdn.violin.co.th:1935/tndedge/whitechannel/chunklist.m3u8',
    'http://www5.cabletv.co.th/StreamToCTV/cablechannel/playlist.m3u8',
    'https://cdn-edge.iiptvcdn.com/live_event/smil:4f6e-aa34-2034-5492-c82d.smil/playlist.m3u8',
    'https://cdn-edge.iiptvcdn.com/live_event/smil:f180-054a-38d7-ce66-f7cf.smil/playlist.m3u8',
    'https://cdn-live.dltv.ac.th/dltv01.m3u8',
    'https://cdn-live.dltv.ac.th/dltv02.m3u8',
    'https://cdn-live.dltv.ac.th/dltv03.m3u8',
    'https://cdn-live.dltv.ac.th/dltv04.m3u8',
    'https://cdn-live.dltv.ac.th/dltv05.m3u8',
    'https://cdn-live.dltv.ac.th/dltv06.m3u8',
    'https://cdn-live.dltv.ac.th/dltv07.m3u8',
    'https://cdn-live.dltv.ac.th/dltv08.m3u8',
    'https://cdn-live.dltv.ac.th/dltv09.m3u8',
    'https://cdn-live.dltv.ac.th/dltv10.m3u8',
    'https://cdn-live.dltv.ac.th/dltv11.m3u8',
    'https://cdn-live.dltv.ac.th/dltv12.m3u8',
    'https://cdn-live.dltv.ac.th/dltv13.m3u8',
    'https://cdn-live.dltv.ac.th/dltv14.m3u8',
    'https://cdn-live.dltv.ac.th/dltv15.m3u8',
    'https://cdn-th-vip2.livestreaming.in.th/watsanghathan/watsanghathan/playlist.m3u8',
    'https://cdn.liveplustv.com/v1/live/btl-tv/master.m3u8',
    'https://fastly.live.brightcove.com/1846248737588002042/ap-southeast-1/6075037809001/eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJob3N0IjoibzRoaGc2LmVncmVzcy5zYjBmOGsiLCJhY2NvdW50X2lkIjoiNjA3NTAzNzgwOTAwMSIsImVobiI6ImZhc3RseS5saXZlLmJyaWdodGNvdmUuY29tIiwiaXNzIjoiYmxpdmUtcGxheWJhY2stc291cmNlLWFwaSIsInN1YiI6InBhdGhtYXB0b2tlbiIsImF1ZCI6WyI2MDc1MDM3ODA5MDAxIl0sImp0aSI6IjE4NDYyNDg3Mzc1ODgwMDIwNDIifQ.HbjGHxGv87ivAdsCtAdEDjj2SVCfRnCUMYWn2fCkVPY/playlist-hls.m3u8',
    'https://live-iptv.cool-channel.com/cool/live-720P.m3u8',
    'https://live-us1.thaimomo.com/live-as/ch3hd-3/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chNation-3/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chThaipbshd-2/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chTrue4u-2/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chamarin-3/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chboomerang-2/chunklist_w135479847.m3u8',
    'https://live-us1.thaimomo.com/live-as/cheight-3/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chlantung-2/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chmcothd-3/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chnews1-2/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chthairathhd-3/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chtsport-1/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chtvb-2/playlist.m3u8',
    'https://live-us1.thaimomo.com/live-as/chworkpointt-3/playlist.m3u8',
    # 2026-12-02：iptv-org 把 Workpoint TV 上游换成 Rumble 直播（沙箱测 200，
    # 406B 播单）；只放行进 allow-list，播单里仍走已验的 thaimomo -2 替源
    # （SOURCE_OVERRIDES WorkpointTV，12-02 体检 LIVE）。不加这条，Workpoint
    # 会被 th allow-list 滤掉、build 在 override 断言处失败。
    'https://rumble.com/live-hls-dvr/QK6l2_u7Kds/playlist.m3u8',
    'https://live.bangkokstream.com:19360/suwannabhumi/suwannabhumi.m3u8',
    'https://live.thaichaiyo.tv/tcy/live-transmux.m3u8',
    'https://live.topnews.co.th/hls/topnews_a_720.m3u8',
    'https://live.x2.co.th/live/13livetv-th.m3u8',
    'https://live.x2.co.th/live/bntv.m3u8',
    'https://livefta.malimarcdn.com/ftaedge00/laothaius.sdp/playlist.m3u8',
    'https://livefta.malimarcdn.com/ftaedge00/nat.sdp/playlist.m3u8',
    'https://ramach.ddns.net/live/ramalive/index.m3u8',
    'https://stream1.stou.ac.th/live/stou_720p/playlist.m3u8',
    'https://tv-live.tpchannel.org/live/tv.m3u8',
    'https://vdo.plathong.net/Halaltv/Halaltv/playlist.m3u8',
    'https://vdo.plathong.net/flash7057/flash7057/playlist.m3u8',
    'https://vdo.plathong.net/live8794/live8794/playlist.m3u8',
    'https://vdo.plathong.net/tvmuslim/tvmuslim/playlist.m3u8',
}

# Group order the user asked for (2026-11-11): 央视, 卫视, 港澳台, 日韩,
# then 地方台. Anything that fits none of those (international news,
# Malaysia/Singapore, movie/sports/shopping/documentary specialty channels)
# goes to a trailing 其他 group.
# 新加坡：2026-11-21 审计（sg-audit-2026-11-21.json）帧验通过的 5 条真直播；其余 4 条未入选：5频道中继冻结、TechStorm 已死、meWATCH 只有 DASH、Suria 沙箱无法验证待用户新加坡节点实测。
LIVE_SG_URLS = {
    'http://cdn4.skygo.mn/live/disk1/Boomerang/HLSv3-FTA/Boomerang.m3u8',
    'https://cdn.qd.je/163189/ch8',
    'https://cdn.qd.je/163189/chu',
    'https://d2e1asnsl7br7b.cloudfront.net/7782e205e72f43aeb4a48ec97f66ebbe/index.m3u8',
    'https://amg01082-cna-amg01082c1-rlaxx-us-11304.playouts.now.amagi.tv/playlist.m3u8',
    # KCM (KC Global Media FAST, movies/series) 2026-12-17 added: amagi 1080p
    # true live, frame-verified KCM True Crime / The New Detectives.
    'https://cdn-apse1-prod.tsv2.amagi.tv/linear/amg02159-kcglobalmediasi-kcm-asia-hls-sooka-sooka/playlist.m3u8',
}

GROUP_ORDER = ["央视", "卫视", "港澳台", "新加坡", "日本", "韩国", "泰国", "越南", "美国", "英国", "法国", "地方台", "其他"]  # 2026-12-27 删菲律宾组、新增美英法三组（老挝后地方台前）

# 港澳台组内排序（2026-11-11 用户要求）：香港在上，澳门其次，台湾最后，
# 归属不明的（CNA 等海外/综合台）排在末尾、保持原有相对顺序。
HK_TIER = ("凤凰", "翡翠", "明珠", "RTHK", "港台", "有线新闻", "HOY",
           "ViuTV", "香港", "耀才", "NOW NEWS", "星空", "美亚", "无线",
           "千禧", "华丽", "BSTV", "阳光卫视", "亚洲武侠")
# 注意：TVB 与天映不用子串匹配——TVBS（台湾）含 TVB，靖天（台湾）含“天映”，
# 必须用正则排除这两种台湾台。
TW_TIER = ("TVBS", "东森", "EBC", "三立", "台视", "华视", "民视", "中天", "大爱",
           "客家", "原住民", "MOMO", "公视", "Good TV", "GOOD TV", "人间卫视",
           "靖天", "唯心", "纬来", "八大", "ELEVEN", "NTD", "大立", "台湾",
           "Beautiful Life", "Dali TV", "Supreme Master", "TTV", "WXTV")


def hkmo_tier(disp):
    if "澳门" in disp or "澳视" in disp or "澳亚" in disp:
        return 1
    if (re.search(r"TVB(?!S)", disp) or re.search(r"(?<!靖)天映", disp)
            or any(m in disp for m in HK_TIER)):
        return 0
    if disp in ("Good", "Good 2") or any(m in disp for m in TW_TIER):
        return 2
    return 3

HK_MARKERS = (
    "凤凰", "TVB", "翡翠", "明珠台", "RTHK", "港台", "TVBS", "中天", "CTi",
    "东森", "EBC", "民视", "FTV", "三立", "SET", "华视", "CTS", "公视", "PTS",
    "台视", "TTV", "澳视", "澳门", "澳門", "澳亚", "香港卫视", "阳光卫视",
    "卫视中文", "纬来", "八大", "年代", "非凡", "壹电视", "寰宇", "东风",
    "超视", "无线", "J2", "Viu", "HOY", "奇妙", "开电视", "有线", "TDM",
    "唯心", "大立", "天才", "NTD", "Taiwan Plus", "耀才",
    "亚洲武侠", "天映", "美亚", "千禧", "新纪实", "星空", "Momo", "MOMO",
    "ET Mall", "东森购物", "DaAi", "大爱", "Hakka", "客家", "Indigenous",
    "原住民", "Jade", "Phoenix", "Celestial", "Golden Jade", "Asian Drama",
    "BSTV", "Mei Ah", "靖天", "Bread", "Beautiful Life", "Angel TV",
    "Supreme Master", "CNA", "NOW NEWS", "WXTV", "SJTV", "Dali TV",
    "人间卫视", "ELEVEN",
)
JP_MARKERS = (
    "NHK", "Nippon", "TV Tokyo", "Fuji", "TV Asahi", "WOWOW", "日本",
    "Japan", "Japanese", "JP1", "BS-", "Yamagata", "Sakuranbo", "GSTV",
    "CNNj", "气象新闻台", "东京电视台",
)
KR_MARKERS = (
    "KBS", "SBS", "MBC", "JTBC", "tvN", "Arirang", "阿里郎", "EBS",
    "YTN", "KPop", "韩国", "Korea", "Korean", "TV朝鲜",
)
# Upstream groups that are specialty content, not local channels.
SPECIALTY_GROUPS = {
    "Shop", "电影", "🎬电影频道", "Religious", "Education", "🏛经典剧场",
    "🎵音乐频道", "少儿", "Kids", "Music", "Entertainment", "Weather",
    "Legislative", "Legislative;News", "General", "General;News", "Undefined",
}
# Keywords that mark a leftover (upstream group "其他") as specialty, not local.
OTHER_KEYWORDS = (
    "电影", "影院", "剧场", "购物", "Shop", "纪实", "纪录", "人文", "科教",
    "少儿", "动画", "卡通", "宗教", "戏曲", "曲艺", "音乐", "综艺", "经典",
    "重温", "武侠", "体育", "足球", "篮球", "宠物", "游戏", "电竞", "收藏",
    "汽车", "旅游", "军事", "农业", "天气", "Weather", "Kids", "Documentary",
    "Sports", "Movies", "Shopping", "Religious", "Entertainment",
    "Legislative", "环球", "围棋", "棋牌",
)
# English-named mainland local channels (would otherwise land in 其他).
LOCAL_ENGLISH = ("Guangzhou", "Siping", "Tonghua", "Anshun", "Chifeng", "Harbin")
# Shopping markers: a jp/kr-source channel with one of these is a shopping
# channel, not a regular Japanese/Korean TV channel.
SHOP_MARKERS = ("购物", "Shopping", "Shop", "OnStyle", "Lotte", "Hyundai",
                "Shinsegae", "QVC", "Home &")


def classify(display, upstream_group, source):
    """Assign one of the six groups. Name rules first, then source, then
    upstream group, then a local-channel default."""
    d = to_simp(display)
    # 泰国/越南/老挝/菲律宾按来源分组（放最前：TVB Vietnam 含 TVB，
    # 按名字会被误分到港澳台）。
    if source == "th":
        return "泰国"
    if source == "vn":
        return "越南"
    if source == "la":
        return "老挝"
    if source == "us":
        return "美国"
    if source == "uk":
        return "英国"
    if source == "fr":
        return "法国"
    if source == "sg":
        return "新加坡"
    if d.startswith("CCTV") or d.startswith("CGTN") or d.startswith("CETV"):
        return "央视"
    # Taiwan's GOOD TV (not Korea's Good TV, which has the same base name)
    if d.startswith("GOOD TV") or d.startswith("Good TV (Taiwan)") or d in ("Good", "Good 2"):
        return "港澳台"
    if any(m in d for m in HK_MARKERS):
        return "港澳台"
    if "卫视" in d or any(m in d for m in ("Satellite TV", "Hunan TV",
                                          "Xinjiang TV", "Xizang TV",
                                          "Zhejiang TV")):
        return "卫视"
    if source in ("jp", "kr"):
        if any(m in d for m in SHOP_MARKERS):
            return "其他"
        return "日本" if source == "jp" else "韩国"
    if re.search(r"[\u3040-\u30ff]", d) or any(m in d for m in JP_MARKERS):
        return "日本"
    if re.search(r"[\uac00-\ud7af]", d) or any(m in d for m in KR_MARKERS):
        return "韩国"
    if any(k in d for k in ("围棋", "棋牌")):
        return "其他"
    if source in ("hk", "tw"):
        return "港澳台"
    if d.startswith("QTV") or any(p in d for p in LOCAL_ENGLISH):
        return "地方台"
    if upstream_group in SPECIALTY_GROUPS:
        return "其他"
    if not re.search(r"[\u4e00-\u9fff]", d):
        return "其他"
    if upstream_group == "其他" and any(k in d for k in OTHER_KEYWORDS):
        return "其他"
    return "地方台"


def group_of_extinf(extinf):
    m = re.search(r'group-title="([^"]*)"', extinf)
    return m.group(1) if m else ""


def fetch(url):
    # 2026-12-27: iptv-org 经代理偶发 IncompleteRead/断连，重试3次
    last = None
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status != 200:
                    raise SystemExit(f"fetch failed {r.status}: {url}")
                return r.read().decode("utf-8", errors="ignore")
        except SystemExit:
            raise
        except Exception as e:
            last = e
    # urllib 经代理截断时 curl 可完整拉取，作兜底
    try:
        r = subprocess.run(["curl", "-sL", "--max-time", "30", url],
                           capture_output=True, timeout=40)
        if r.returncode == 0 and r.stdout:
            return r.stdout.decode("utf-8", errors="ignore")
    except Exception as e:
        last = e
    raise SystemExit(f"fetch failed after retries: {url}: {last}")


def parse(text):
    """Return (header_lines, [(extinf_line, display, url, vlcopts), ...])."""
    lines = text.splitlines()
    header = []
    entries = []
    i = 0
    while i < len(lines) and not lines[i].startswith("#EXTINF"):
        if lines[i].strip():
            header.append(lines[i])
        i += 1
    while i < len(lines):
        line = lines[i]
        if line.startswith("#EXTINF"):
            display = line.rsplit(",", 1)[-1].strip()
            # skip directive lines (#EXTVLCOPT etc.) until the URL line
            j = i + 1
            vlcopts = []
            while j < len(lines) and lines[j].startswith("#"):
                vlcopts.append(lines[j])
                j += 1
            url = lines[j].strip() if j < len(lines) else ""
            # 上游 URL 偶带畸形字符：末尾多余的引号、查询串里的原始方括号
            # （微信推广标签），播放器无法解析。只清洗查询串里的方括号，
            # 避免误伤 IPv6 字面量；引号只去末尾的。
            url = url.rstrip('"')
            if "?" in url:
                _base, _, _q = url.partition("?")
                url = _base + "?" + _q.replace("[", "%5B").replace("]", "%5D")
            entries.append((line, display, url, vlcopts))
            i = j + 1
        else:
            i += 1
    return header, entries


# 澳门莲花卫视：官网首页内嵌趣看 (quklive) 直播间，入口带 auth_key 签名。
# 直播间号会换（旧号停推：1780907795235397 已死），签名本身长期有效
# （auth_key 首字段为 2036 年到期）。每天重建时重新解析当前入口；解析
# 失败时用上次的 URL 顶上，不让构建失败。签名不打印到日志。
LOTUSTV_FALLBACK_URL = "https://play-sh-qudao.quklive.com/live/1793853943346050.m3u8?token=c895f7ab6f3ea341861cf4825c764a6c-47975a22899799cd191022ef20f1b334&auth_key=2109213943-baec122a884d0dc319e3c9ab35376f52-0-8d6175cf97efd15869ff5050daa0d867"
LOTUSTV_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def _fetch_text_lotus(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": LOTUSTV_UA, "Referer": "https://www.lotustv.mo/",
        "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=20) as r:
        if r.status != 200:
            raise ValueError(f"HTTP {r.status}")
        return r.read().decode("utf-8", errors="ignore")


def resolve_lotustv_url():
    try:
        home = _fetch_text_lotus("https://www.lotustv.mo/")
        tag = re.search(r'<iframe\b[^>]*\bid\s*=\s*["\']onlive["\'][^>]*>',
                        home, re.I).group(0)
        src = re.search(r'\bsrc\s*=\s*["\']([^"\']+)["\']',
                        tag, re.I).group(1).strip()
        if src.startswith("//"):
            src = "https:" + src
        room = re.match(r"https://cloud\.quklive\.com/cloud/a/embed/(\d+)$",
                        src).group(1)
        page = _fetch_text_lotus(src)
        act = json.loads(re.search(
            r"\bvar\s+activity\s*=\s*(\{.*\})\s*;", page, re.S).group(1))
        if str(act.get("id")) != room:
            raise ValueError("room mismatch")
        url = act["urlGroup"]["hlsUrl"]
        u = urllib.parse.urlparse(url)
        if (u.scheme != "https"
                or not re.fullmatch(r"play-[a-z0-9-]+\.quklive\.com",
                                    u.hostname or "")
                or u.path != f"/live/{room}.m3u8"
                or "auth_key" not in urllib.parse.parse_qs(u.query)):
            raise ValueError("unexpected entry")
        print(f"lotustv: resolved room {room}")
        return url
    except Exception as e:
        print(f"lotustv: resolve failed ({e}), using fallback URL")
        return LOTUSTV_FALLBACK_URL


# KCM 电影电视剧台（2026-12-17 用户反馈手机看两秒卡住）：sooka 主播单
# 播放器选最高档 1920x1080（BANDWIDTH 6.71Mbps、平均 5.16Mbps），且
# 302 跳欧洲 playout（ts-eu-w1），手机经香港节点拉不动。1280x720 档
# BANDWIDTH 3.71Mbps、平均 2.85Mbps，分片约 2.1MB/6s。sooka 分档 URL
# 带每次变的 session UUID 不能写死；Samsung India 版主播单分档 URL
# 稳定，但仍可能轮换，故每次重建时重新解析 720p 分档，失败回退 sooka
# 主播单（1080p 卡版）不让构建失败。分档 token 不打印到日志。
KCM_MASTER_URL = ("https://amg02159-amg02159c7-samsung-in-4001.playouts."
                  "now.amagi.tv/playlist/amg02159-kcglobal-kcm-samsungin/"
                  "playlist.m3u8")
KCM_FALLBACK_URL = ("https://cdn-apse1-prod.tsv2.amagi.tv/linear/"
                    "amg02159-kcglobalmediasi-kcm-asia-hls-sooka-sooka/"
                    "playlist.m3u8")


def resolve_kcm_url():
    try:
        req = urllib.request.Request(
            KCM_MASTER_URL, headers={"User-Agent": LOTUSTV_UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            if r.status != 200:
                raise ValueError(f"HTTP {r.status}")
            master = r.read().decode("utf-8", errors="ignore")
        url = re.search(r"RESOLUTION=1280x720[^\n]*\n(https://\S+)",
                        master).group(1).strip()
        u = urllib.parse.urlparse(url)
        if (u.scheme != "https"
                or not (u.hostname or "").endswith(".amagi.tv")
                or "1280x720" not in u.path):
            raise ValueError("unexpected variant")
        print("kcm: resolved 720p variant")
        return url
    except Exception as e:
        print(f"kcm: resolve failed ({e}), using fallback master URL")
        return KCM_FALLBACK_URL


# 日本电视剧/娱乐台补充（2026-12-11 用户要求多加能播电视剧的日本台；
# 以下 6 条均已抽帧验为真节目。TBS 走 mov3，需已有 Referer 插件）。
# fastv 四台 2026-12-26 钉 720p 档 master_3（1080p 峰值 4.3-14.2Mbps 手机慢/超时，720p 平均 0.64-1.12Mbps 流畅优先；variant 相对路径无 token）。
EXTRA_JP_CHANNELS = [
    ('日本电视台', 'https://ntv5.mov3.co/hls/ntv.m3u8'),  # 2026-12-27 上游jp表删条目致重建掉台/断言失败；现源带Referer实测活，兜底注入防再掉
    ('日本TBS电视台', 'https://tbs5.mov3.co/hls/tbs.m3u8'),
    ('日本时代剧TV', 'https://livetv.fastv.jp/channel_assembly/696074B664B80F46A876/master_3.m3u8'),
    ('日本亚洲娱乐台', 'https://livetv.fastv.jp/channel_assembly/696078CF64B81069221E/master_3.m3u8'),
    ('LeminoTV', 'https://livetv.fastv.jp/channel_assembly/696082290000105F1525/master_3.m3u8'),
    ('Animax FREE', 'https://livetv.fastv.jp/channel_assembly/69608FB2725E0FA3B972/master_3.m3u8'),
    ('日本电影电视剧台', 'https://cdn-apne1.tsv2.amagi.tv/linear/amg01287-rakutentvjapan-moviecmaf-rakutenjp/playlist.m3u8'),  # ムビドラTV（Rakuten TV Japan 电影电视剧 FAST 台；2026-12-11 run #73 补加：播单 200、10 分片、序列推进、无 ENDLIST，probe 1920x1080，抽帧真实动画节目画面；电影+电视剧轮播，非剧集专属台）
]


# 澳门影视台补充（2026-12-17 用户要求只加澳门播电视剧/电影的台）：
# 澳视葡文 Canal Macau 葡语综合娱乐台，播葡语/英文电视剧并转播 RTP Mundo；
# live5 官方海外 CDN 1920x1080 真直播（序列推进、无 ENDLIST、两次帧验
# RTP Telejornal 带澳门台标）。澳门资讯 ch5 同为 live5 1080p，但为新闻
# 财经台、不播影视，未加，待用户决定。
EXTRA_MO_CHANNELS = [
    ('澳视葡文', 'https://live5.tdm.com.mo/ch2/ch2.live/playlist.m3u8'),
]

# 台湾新闻台补充（2026-12-18 用户重开台湾台线，全球搜源时在 modn 池
# 38.64.72.148 全扫发现，均为 1920x1080 真直播、序列推进、帧验带台标：
# 中天新闻 list/4010、民视新闻 list/4012（画面时钟与当晚对上）、
# 华视新闻 list/4025（CTS HD 台标）。此前 2026-11-21 深查无此三台替源。
EXTRA_TW_CHANNELS = [
    ('中天新闻', 'http://38.64.72.148/hls/modn/list/4010/playlist.m3u8'),
    ('民视新闻', 'http://38.64.72.148/hls/modn/list/4012/playlist.m3u8'),
    ('华视新闻', 'http://38.64.72.148/hls/modn/list/4025/playlist.m3u8'),
]

# 韩国韩剧大台补充（2026-12-20 用户问为何无 SBS/KBS/tvN 全球搜源）：
# iptv-org/Guovin/bestK/fanmingming 均无主台条目（韩剧版权按地区出售、
# 官方 onair 韩国限定+登录+动态签名）；合格源来自 GitHub 聚合的解析器/
# 服务端更新 playlist，均为真直播帧验带台标时钟。MBC 1080p 约1.9Mbps，
# 其余 720p（无 1080p 主台源；aria 标 tvN 1080p 实为 Samsung FAST 轮播已拒）。
# ENA 解析器间歇 expired 打不开重试；OCN 原124解析器用户手机打不开、
# 复测仅2/8，2026-12-20 换141解析器后用户手机仍无法播放（跳转3.5s），
# 同日换后端直达218.98.50.141:8089（0.5-0.9s，720p约1.2Mbps帧验OCN台标）。JTBC 音视频
# 分离 rendition，手机确认有声。SBS 主台唯一真直播 token 仅2小时、静态
# 播单撑不住，未加。记录 diag-korea-drama-2026-12-20/。
EXTRA_VN_CHANNELS = [
    ('Vietnam Today (1080p)', 'https://amagi-live.ondemandkorea.com/amgplt0456.m3u8'),  # 2026-12-29 上游vn表删条目致Pages614台，现源LIVE，兜底防掉台(URL已在LIVE_SEA_URLS)
    ('芹苴电视台 (1080p)', 'https://live.canthotv.vn/live/tv/chunklist.m3u8'),  # 2026-12-27 上游vn表删条目，现源实测活，兜底防掉台
    ('芹苴电视台3台 (1080p)', 'https://live.canthotv.vn/cs3/tv/chunklist.m3u8'),
    ('ON BiBi (1080p)', 'http://tldigital-vtvcab-tl4941320.duckdns.org:18080/263.m3u8?AdaptiveType=HLS'),
    ('HTV7 (1080p)', 'https://tv.vietanhtv.top/vieon/vieon.php?id=htv7-hd'),
    ('Nghe An TV (720p)', 'https://67tz1gnwrvxic.cmccdn.net/hls/NGHEANTV/03.m3u8'),
]
# 2026-12-24 iptv-org拆Arirang feed致kr国家表丢Arirang TV条目静默掉台；
# EXTRA兜底注入，上游恢复时norm_key碰撞自动去重。勿塞EXTRA_KR_CHANNELS(会被搬组首)
EXTRA_KR_FALLBACK = [
    ('Arirang TV (1080p)', 'http://amdlive-ch01.ctnd.com.edgesuite.net/arirang_1ch/smil:arirang_1ch.smil/playlist.m3u8'),
]
EXTRA_KR_CHANNELS = [
    ('KBS1', 'https://backup.760515.xyz/playlist/KBS1-playlist.m3u8'),  # 2026-12-30 kakaotv整池空0/10；760515整组续期10/10 720p帧验KBS1台标,
    ('KBS2', 'https://backup.760515.xyz/playlist/KBS2-playlist.m3u8'),
    ('MBC', 'http://koreatv.dothome.co.kr/mbc.php'),  # 2026-12-27 streamlock实为丽水MBC加盟台1080p手机慢起播、分片6.1-6.6s/10s；换dothome解析器跳imbc主台720p、帧验MBC UHD台标同节目、分片2.7-4.0s/10s、AAC韩语
    ('tvN', 'https://backup.760515.xyz/playlist/tvN-playlist.m3u8'),  # 2026-12-30 同上10/10 720p韩语分离音轨  # 2026-12-28 760515 variant403未续期；kakaotv真主台720p帧验tvN台标韩语，起播间歇约4/15需重试，mujilive规则已覆盖
    ('JTBC', 'https://backup.760515.xyz/playlist/JTBC-playlist.m3u8'),  # 2026-12-30 kakaotv整池空0/10；760515续期10/10 720p韩语帧验JTBC台标  # 2026-12-27 backup.760515 TVING token过期整组401/403未续；kakaotv解析器720p帧验JTBC台标时钟、AAC韩语、起播5/5
    ('ENA', 'http://218.98.50.141:8089/live/ENA.m3u8'),
    ('OCN', 'http://218.98.50.141:8089/live/OCN.m3u8'),
]


# 美国/英国/法国组（2026-12-27 用户要求新增三组电视/电影/综艺高清台，
# 显示名中文+英文原名；同日删菲律宾组）。全部帧验真节目带台标、序列
# 推进、无ENDLIST、起播3/3；记录 diag-us-uk-fr-2026-12-27/。
# 美12台：CBS amagi源实为Scripps News错台已拒，MeTV低清/CW/NBC帧验
# 失败不收，Pluto系沙箱超时不收。英15台：BBC/C4为redge中继720/1080p
# 分片贴近实时余量小，ITV/Comedy Central为http裸IP中继，BBC News为
# 国际版信号。法15台：France2/TF1/Arte为redge中继1080p分片贴近实时，
# 其余omxx/cloudfront/官方海外流。
EXTRA_US_CHANNELS = [
    ('美国公共电视台 PBS (720p)', 'https://pbs.lls.cdn.pbs.org/est/index_720p.m3u8'),
    ('ION综合台 ION Plus (720p)', 'https://pb-tcsruiaw9dc0i.akamaized.net/Ion_Plus_US_1.m3u8'),
    ('Bounce XL娱乐台 (720p)', 'https://pb-xp0ozx9lyqeiv.akamaized.net/BounceXL_US_1.m3u8'),
    ('Grit Xtra西部台 (720p)', 'https://pb-7k9tqpp5wqdnj.akamaized.net/Grit_Xtra_US_1.m3u8'),
    ('贺曼电影台 Hallmark Movies & More (720p)', 'https://pb-clwlfvkqpn19r.akamaized.net/Hallmark_Movies_&_More720P.m3u8'),
    ('彗星电影台 Comet (720p)', 'https://fast-channels.sinclairstoryline.com/COMET/index_2.m3u8'),
    ('MovieSphere电影台 (720p)', 'https://amg00353-amg00353c32-samsung-nz-3588.playouts.now.amagi.tv/720p-vtt/index.m3u8'),
    ('Buzzr游戏综艺台 (720p)', 'https://buzzr-vizio.amagi.tv/720p-cc/index.m3u8'),
    ('Laff More喜剧台 (720p)', 'https://amg01438-amg01438c45-vizio-us-9921.playouts.now.amagi.tv/playlist720p.m3u8'),
    ('游戏秀频道 Game Show Network (720p)', 'https://a-cdn.klowdtv.com/live2/gsn_720p/playlist.m3u8'),
    ('娱乐今夜 Entertainment Tonight (720p)', 'https://enterbcef94b.airspace-cdn.cbsivideo.com/master_6.m3u8'),
    ('CBS新闻24/7 (720p)', 'https://cbsn-us.cbsnstream.cbsnews.com/out/v1/55a8648e8f134e82a470f83d562deeca/master_23.m3u8'),
]
# 2026-12-27 用户确认删除ITV一/二/三/四台（全球无合格源、港/美出口播不了），勿重加。
EXTRA_UK_CHANNELS = [
    ('BBC一台 BBC One (1080p)', 'http://85.237.89.70:9590/uk-s/BBC-One-HD/index.m3u8'),
    ('BBC二台 BBC Two (720p)', 'http://85.237.89.70:9590/uk-s/BBC-Two-HD/index.m3u8'),
    ('BBC四台 BBC Four (1080p)', 'http://85.237.89.70:9590/uk-s/BBC-Four-HD/index.m3u8'),
    ('第四频道 Channel 4 (720p)', 'http://85.237.89.70:9590/uk-s/Channel-4/index.m3u8'),
    ('GREAT!电影台 GREAT! movies (1080p)', 'https://amg01753-narrativeuk-amg01753c3-lg-gb-1833.playouts.now.amagi.tv/playlist/amg01753-narrativeuk-greatmovies-lggb/playlist.m3u8'),
    ('GREAT!浪漫电影台 GREAT! romance (720p)', 'https://amg01753-narrativeuk-amg01753c2-lg-gb-1832.playouts.now.amagi.tv/720p/index.m3u8'),
    ('BBC剧集台 BBC Drama (720p)', 'https://linear-938.frequency.stream/mt/vizio/938/hls/master/playlist_1280x720.m3u8'),
    ('MovieSphere英国电影台 (720p)', 'https://moviesphereuk-samsunguk.amagi.tv/720p-vtt/index.m3u8'),
    ('True Crime犯罪纪实台 (1080p)', 'https://b6cca454.wurl.com/master/f36d25e7e52f1ba8d7e56eb859c636563214f541/U2Ftc3VuZy1nYl9UcnVlQ3JpbWVVS2Zyb21DQlNSZWFsaXR5X0hMUw/playlist.m3u8'),
    ('喜剧中心美版 Comedy Central US (1080p)', 'http://23.237.104.27:8080/USA_COMEDY_CENTRAL/index.m3u8'),
    ('BBC新闻台 BBC News (720p)', 'https://pb-iiczlgfysam0q.akamaized.net/v1/amcnetworks_bbcnews_1/samsungheadend_us/V00000002/0/HLS/playlist_3000k.m3u8'),
]
EXTRA_FR_CHANNELS = [
    ('法国二台 France 2 (1080p)', 'http://99.27.51.147:8080/France2/index.m3u8'),  # 2026-12-28 omxx整组401死；换迈阿密池1080p法语音轨帧验france.tv台标，美国节点播，码率约5.7-6.7Mbps偏重无低档
    ('法国一台 TF1 (720p)', 'https://r.eu.cdn-redge.media/livehls/oeu/mt/live/tf1/live.livx/playlist.m3u8?bitrate=5192000&audioId=1&videoId=4'),  # 2026-12-28 omxx401死、迈阿密池TF1后端挂死；redge钉720p法语，分片贴实时，节点host轮换靠cdn-redge.media后缀规则
    ('法德文化台 Arte (1080p)', 'http://99.27.51.147:8080/Arte/index.m3u8'),  # 2026-12-28 omxx401死；换迈阿密池1080p，音轨fra确认法语版，帧验arte台标未串台，美国节点播
    ('M6综合台 M6 (1080p)', 'http://99.27.51.147:8080/M6/index.m3u8'),
    ('TV5Monde法语台 (720p)', 'http://5.9.121.178/tv5monde/index.m3u8'),
    ('W9娱乐台 (1080p)', 'http://99.27.51.147:8080/W9/index.m3u8'),
    ('TMC娱乐台 (1080p)', 'http://99.27.51.147:8080/TMC/index.m3u8'),
    ('CStar娱乐台 (1080p)', 'http://99.27.51.147:8080/D17/index.m3u8'),
    ('RMC故事台 RMC Story (1080p)', 'https://d15aro46bnpfm8.cloudfront.net/v1/master/3722c60a815c199d9c0ef36c5b73da68a62b09d1/cc-fqkqiax1078up/RMC_Story_FR.m3u8'),
    ('RMC探索台 RMC Découverte (1080p)', 'https://d16zzycxcd0m0r.cloudfront.net/v1/master/3722c60a815c199d9c0ef36c5b73da68a62b09d1/cc-hixvx5kymecr9/RMC_Decouverte_FR.m3u8'),
    ('Sony One动作电影台 (720p)', 'https://d1tvu4639eiqii.cloudfront.net/playlist_2.m3u8'),
    ('Sony One喜剧电影台 (720p)', 'https://d3nvxupr08boay.cloudfront.net/playlist_2.m3u8'),
    ("队报体育台 L'Équipe (1080p)", 'https://dq37unyetkpcz.cloudfront.net/v1/master/3722c60a815c199d9c0ef36c5b73da68a62b09d1/cc-m04j89j7k5gtp/LEquipe_FR.m3u8'),
    ('欧洲新闻法语台 Euronews (720p)', 'https://cdn-euronews.akamaized.net/live/eds/euronews-fr/25026/euronews-fr-avc1_2000000=6-mp4a_143200_fra=2.m3u8'),
    ('法国24英语台 France 24 (720p)', 'https://france24.lls.pbs.org/index_720p.m3u8'),
]


# 2026-12-24：港澳台组 EPG 对应关系。键为 norm_key(display)，值为写入
# EXTINF 的 tvg-id（须与 patch_epg.py 合并出的 EPG channel id 一致；
# 凤凰资讯/凤凰中文走 fanmingming 底表）。无节目源的台不写：
# 美亚C+、耀才财经、GOOD TV CH2、Supreme Master TV、
# Angel TV Chinese、Bread TV、新纪实。
EPG_TVG_IDS = {
    "凤凰资讯": "凤凰资讯",
    "无线新闻": "无线新闻",
    "凤凰卫视": "凤凰中文",  # 与凤凰中文高清同一条流
    "RTHK31": "RTHK31",
    "RTHK32": "RTHK32",
    "RTHK33": "RTHK33",
    "RTHK34": "RTHK34",
    "RTHK35": "RTHK35",
    "娱乐新闻": "TVB娱乐新闻台",
    "无线星河": "TVB无线星河",
    "明珠": "TVB明珠台",
    "翡翠": "TVB翡翠台",
    "凤凰中文": "凤凰中文",
    "凤凰香港": "凤凰香港",
    "华丽翡翠": "华丽翡翠台",
    "翡翠台北美版": "翡翠台北美版",
    "HOYTV": "HOY TV",
    "千禧经典": "千禧经典台",
    "亚洲武侠": "亚洲武侠",  # EPG 源 twepg TVB功夫台（Asian Action）
    "天映频道": "天映频道",
    "HOY资讯": "HOY资讯台",
    "ViuTV": "ViuTV",
    "澳视卫星": "澳视卫星",
    "澳视澳门": "澳视澳门",
    "澳门体育": "澳门体育",
    "澳门综艺": "澳门综艺",
    "澳门莲花卫视": "澳门莲花卫视",
    "澳视葡文": "澳视葡文",
    "TVBS亚洲": "TVBS亚洲",
    "东森超视": "东森超视",
    "人间卫视": "人间卫视",
    "TVBS新闻": "TVBS新闻台",
    "台视新闻": "台视新闻",
    "GOODTVCH1综合": "GOOD TV CH1",
    "NTDTVAsiaPacific": "NTD TV Asia-Pacific",
    "唯心电视": "唯心电视",
    "大立电视": "大立电视台",
    "纬来精采": "纬来精采",
    "大爱一": "大爱一台",
    "大爱二": "大爱二台",
    "东森财经新闻": "东森财经新闻",
    "客家电视": "客家电视",
    "原住民电视": "原住民电视",
    "TTVTaiwan": "TTV",
    "中天新闻": "中天新闻",
    "民视新闻": "民视新闻",
    "华视新闻": "华视新闻",
    "CNA": "CNA",
    # 2026-12-26：央视/卫视 EPG。fanmingming 底表 channel id 为 CCTV1
    # （无连字符），播单原 tvg-id 为 CCTV-1，对不上致央视整组无节目信息。
    # 键为 norm_key(display)。CCTV-6电影/CCTV-9纪录/4K 变体与主台同信号
    # 同节目表；东方卫视4K/江苏卫视4K 同理。CETV-3/大湾区卫视/海峡卫视/
    # 农林卫视底表无，由 patch_epg.py 合并 twepg/epg.pw CN。
    "CCTV1": "CCTV1", "CCTV2": "CCTV2", "CCTV3": "CCTV3",
    "CCTV4": "CCTV4", "CCTV5": "CCTV5", "CCTV5+": "CCTV5+",
    "CCTV6": "CCTV6", "CCTV7": "CCTV7", "CCTV8": "CCTV8",
    "CCTV9": "CCTV9", "CCTV10": "CCTV10", "CCTV11": "CCTV11",
    "CCTV12": "CCTV12", "CCTV13": "CCTV13", "CCTV14": "CCTV14",
    "CCTV15": "CCTV15", "CCTV16": "CCTV16", "CCTV17": "CCTV17",
    "CETV1": "CETV1", "CETV2": "CETV2", "CETV3": "CETV3",
    "CCTV4K": "CCTV4K", "CCTV4K真4K": "CCTV4K",
    "CCTV6电影": "CCTV6", "CCTV9纪录": "CCTV9",
    "大湾区卫视": "大湾区卫视", "福建海峡卫视": "海峡卫视",
    "农林卫视": "农林卫视", "安多卫视": "安多卫视",
    "东方卫视4K": "东方卫视", "江苏卫视4K": "江苏卫视",
    # 2026-12-26：其余分组 EPG（地方台/日韩/东南亚/其他），
    # 源与逐台核验见 diag-epg-rest-groups-2026-12-26。
    "广东珠江": "广东珠江",
    "广东体育": "广东体育",
    "广东新闻": "广东新闻",
    "广东民生": "广东民生",
    "广州综合": "广州综合",
    "浙江钱江": "浙江钱江",
    "浙江经济生活": "浙江经济生活",
    "浙江教育": "浙江教育",
    "浙江民生": "浙江民生",
    "浙江新闻": "浙江新闻",
    "浙江少儿": "浙江少儿",
    "浙江教科": "浙江教育",
    "浙江经济": "浙江经济生活",
    "之江纪录": "之江纪录",
    "浙江国际": "浙江国际",
    "浙江经视": "浙江经济生活",
    "浙江数码时代": "浙江数码时代",
    "浙江教科影视": "浙江教育",
    "浙江公共新闻": "浙江公共新闻",
    "数码时代": "浙江数码时代",
    "北京新闻": "北京新闻",
    "北京科教": "北京科教",
    "上海第一财经": "上海第一财经",
    "新闻综合": "新闻综合",
    "欢笑剧场": "欢笑剧场",
    "第一财经": "上海第一财经",
    "都市剧场": "都市剧场",
    "重庆新闻": "重庆新闻",
    "苏州4k": "苏州4k",
    "苏州文化生活": "苏州文化生活",
    "苏州新闻综合": "苏州4k",
    "苏州生活资讯": "苏州生活资讯",
    "苏州社会经济": "苏州社会经济",
    "辽宁影视剧": "辽宁影视剧",
    "辽宁教育青少": "辽宁教育青少",
    "辽宁生活": "辽宁生活",
    "辽宁经济": "辽宁经济",
    "广西新闻": "广西新闻",
    "广西国际": "广西国际",
    "福建新闻": "福建新闻",
    "梨园": "梨园",
    "吉林乡村": "吉林乡村",
    "天津体育": "天津体育",
    "BRTV纪实科教": "北京科教",
    "东莞新闻综合": "东莞新闻综合",
    "中华特产": "中华特产",
    "南京十八": "南京十八",
    "南京教科": "南京教科",
    "南京新闻综合": "南京新闻综合",
    "南通新闻综合": "南通新闻综合",
    "哈尔滨影视": "哈尔滨影视",
    "哈尔滨新闻综合": "哈尔滨新闻综合",
    "哈尔滨生活": "哈尔滨生活",
    "四川科教": "四川科教",
    "广州新闻": "广州新闻",
    "河北农民": "河北农民",
    "河北影视": "河北影视",
    "河北经济": "河北经济",
    "河北都市": "河北都市",
    "浙江民生休闲": "浙江民生",
    "浙江钱江都市": "浙江钱江",
    "淮安新闻综合": "淮安新闻综合",
    "福建综合": "福建综合",
    "西宁新闻综合": "西宁新闻综合",
    "西安新闻": "西安新闻",
    "西安都市": "西安都市",
    "辽宁体育": "辽宁体育",
    "辽宁公共": "辽宁公共",
    "辽宁北方": "辽宁北方",
    "辽宁影视": "辽宁影视剧",
    "辽宁都市": "辽宁都市",
    "辽宁青少": "辽宁教育青少",
    "连云港新闻综合": "连云港新闻综合",
    "金鹰卡通": "金鹰卡通",
    "陕西体育休闲": "陕西体育休闲",
    "陕西新闻资讯": "陕西新闻资讯",
    "陕西秦腔": "陕西秦腔",
    "陕西都市青春": "陕西都市青春",
    "陕西银龄": "陕西银龄",
    "HarbinMovieChannel": "哈尔滨影视",
    "QTV3": "QTV-3",
    "GuangzhouTV": "广州综合",
    "HarbinComprehensiveNewsChannel": "哈尔滨新闻综合",
    "QTV1": "QTV-1",
    "QTV2": "QTV-2",
    "QTV4": "QTV-4",
    "QTV5": "QTV-5",
    "QTV6": "QTV-6",
    "南国都市": "南国都市",
    "南国都市4K": "南国都市",
    "新视觉HD": "新视觉HD",
    "苏州4K": "苏州4k",
    "CNNj": "CNNj (1080p)",
    "DisneyChannelJapan": "Disney Channel (Japan)",
    "富士电视": "Fuji TV [Not 24/7]",  # 2026-12-26 显示名改富士电视台，tvg-id 不变保 EPG
    "GSTV": "GSTV (720p)",
    "MTVJapan": "MTV (Japan)",
    "NHK综合电视": "NHK综合电视台 (1080i)",
    "日本电视": "日本电视台",
    "朝日电视": "TV Asahi [Not 24/7]",  # 2026-12-26 显示名改朝日电视台，tvg-id 不变保 EPG
    "东京电视": "东京电视台",
    "气象新闻": "气象新闻台 (720p)",
    "日本TBS电视": "日本TBS电视台",
    "日本时代剧TV": "日本时代剧TV",
    "日本亚洲娱乐": "日本亚洲娱乐台",
    "LeminoTV": "LeminoTV",
    "AnimaxFREE": "Animax FREE",
    "KBS1": "KBS1",
    "KBS2": "KBS2",
    "MBC": "MBC",
    "tvN": "tvN",
    "JTBC": "JTBC",
    "ENA": "ENA",
    "OCN": "OCN",
    "阿里郎": "阿里郎",
    "韩国佛教电视": "韩国佛教电视台 (1080p)",
    "BTN佛教电视": "BTN佛教电视台 (1080p)",
    "ChannelA": "Channel A [Geo-blocked]",
    "韩国EBS1": "韩国EBS1台 (400p) [Not 24/7]",
    "韩国EBS2": "韩国EBS2台 (400p) [Not 24/7]",
    "韩国EBS英语": "韩国EBS英语台 (400p) [Not 24/7]",
    "韩国EBSPlus1": "韩国EBS Plus 1台 (400p)",
    "韩国EBSPlus2": "韩国EBS Plus 2台 (400p)",
    "韩国国防电视": "韩国国防电视台 (1080p) [Not 24/7]",
    "HLQSDTV": "HLQS-DTV (540p) [Not 24/7]",
    "韩国政策电视": "韩国政策电视台 (1080p)",
    "NBS": "NBS (720p)",
    "OUN": "OUN (1080p)",
    "TV朝鲜2": "TV朝鲜2台 (720p)",
    "TV朝鲜": "TV朝鲜 (720p)",
    "WBCTV": "WBC TV (1080p)",
    "阿里郎电视": "阿里郎",
    "新加坡8频道": "新加坡8频道 (720p)",
    "新加坡U频道": "新加坡U频道 (720p)",
    "CNA亚洲新闻": "CNA亚洲新闻台 (1080p) [Geo-blocked]",
    "CNA原创纪录片": "CNA原创纪录片 (1080p)",
    "泰国3": "泰国3台 (576p)",
    "阿玛林电视": "阿玛林电视台 (576p)",
    "泰国8": "泰国8台 (576p)",
    "TSports7": "T Sports 7 (240p)",
    "泰叻电视": "泰叻电视台 (576p)",
    "WorkpointTV": "Workpoint TV (576p)",
    "亚洲美食频道": "亚洲美食频道 (1080p)",
    "金瓯电视": "金瓯电视台 (720p) [Geo-blocked]",
    "芹苴电视台2": "芹苴电视台2台 (1080p)",
    "芹苴电视台3": "芹苴电视台3台 (1080p)",
    "芹苴电视": "芹苴电视台 (1080p)",
    "高平电视": "高平电视台 (720p)",
    "岘港电视台1": "岘港电视台1台 (1080p) [Not 24/7]",
    "岘港电视台2": "岘港电视台2台 (1080p) [Not 24/7]",
    "奠边电视": "奠边电视台 (1080p)",
    "嘉莱电视": "嘉莱电视台 (720p)",
    "胡志明电视台5": "胡志明电视台5台 (1080p)",
    "胡志明电视台7": "胡志明电视台7台 (1080p)",
    "HTVC电影": "HTVC电影台 (720p)",
    "HTVC女性": "HTVC女性台 (720p)",
    "谅山电视": "谅山电视台 (720p) [Geo-blocked]",
    "ONBiBi": "ON BiBi (1080p)",
    "ONCine": "ON Cine",
    "ONEChannel": "ON E Channel (1080p)",
    "ON资讯": "ON资讯台 (1080p)",
    "ON少儿": "ON少儿台 (720p)",
    "ON生活": "ON生活台 (720p)",
    "ON电影": "ON电影台 (720p)",
    "ON音乐": "ON音乐台 (1080p)",
    "ON时尚": "ON时尚台 (1080p)",
    "ON潮流": "ON潮流台 (1080p)",
    "ONVie电视剧": "ON Vie电视剧台 (1080i)",
    "ONVie娱乐": "ON Vie娱乐台 (1080p)",
    "户外频道": "户外频道 (1080p)",
    "SCTV2": "SCTV2台 (720p)",
    "SCTV3": "SCTV3台 (720p)",
    "SCTV6": "SCTV6台 (720p)",
    "SCTV7": "SCTV7台 (720p)",
    "SCTV11": "SCTV11台 (720p)",
    "SCTV12": "SCTV12台 (720p)",
    "SCTV14": "SCTV14台 (720p)",
    "SCTV16": "SCTV16台 (720p)",
    "SCTV18": "SCTV18台 (720p)",
    "太原电视": "太原电视台 (720p)",
    "前江电视": "前江电视台 (540p)",
    "永隆电视台1": "永隆电视台1台 (720p)",
    "永隆电视台4": "永隆电视台4台 (720p)",
    "永隆电视台5": "永隆电视台5台 (1080p)",
    "越南电视台1": "越南电视台1台 (720p)",
    "越南电视台2": "越南电视台2台 (1080p)",
    "越南电视台3": "越南电视台3台 (720p)",
    "越南电视台4": "越南电视台4台 (720p)",
    "越南电视台5": "越南电视台5台 (720p)",
    "越南电视台5台西南部": "越南电视台5台西南部 (1080p)",
    "越南电视台5台西原": "越南电视台5台西原 (1080p)",
    "越南电视台7": "越南电视台7台 (720p)",
    "越南电视台8": "越南电视台8台 (720p)",
    "越南电视台9": "越南电视台9台 (720p)",
    "越南电视台10": "越南电视台10台 (720p)",
    "AbanteNewsTV": "Abante News TV (1080p)",
    "Bilyonaryo新闻": "Bilyonaryo新闻台 (1080p) [Geo-blocked]",
    "CLTV36": "CLTV 36 (720p) [Not 24/7]",
    "Premier体育2": "Premier体育2台 (1080p)",
    "SMNI": "SMNI (720p)",
    "TAP体育": "TAP体育台 (1080p) [Geo-blocked]",
    "天元围棋": "天元围棋",
    "纪实科教": "纪实科教",
    # 2026-12-27 美英法组 EPG（值=显示名，与patch_epg映射键一致）
    "美国公共电视台PBS": "美国公共电视台 PBS (720p)",
    "BounceXL娱乐": "Bounce XL娱乐台 (720p)",
    "GritXtra西部": "Grit Xtra西部台 (720p)",
    "彗星电影台Comet": "彗星电影台 Comet (720p)",
    "Buzzr游戏综艺": "Buzzr游戏综艺台 (720p)",
    "LaffMore喜剧": "Laff More喜剧台 (720p)",
    "游戏秀频道GameShowNetwork": "游戏秀频道 Game Show Network (720p)",
    "CBS新闻24/7": "CBS新闻24/7 (720p)",
    "BBC一台BBCOne": "BBC一台 BBC One (1080p)",
    "BBC二台BBCTwo": "BBC二台 BBC Two (720p)",
    "BBC四台BBCFour": "BBC四台 BBC Four (1080p)",
    "第四频道Channel4": "第四频道 Channel 4 (720p)",
    "GREAT!电影台GREAT!movies": "GREAT!电影台 GREAT! movies (1080p)",
    "BBC新闻台BBCNews": "BBC新闻台 BBC News (720p)",
    "法国二台France2": "法国二台 France 2 (1080p)",
    "法国一台TF1": "法国一台 TF1 (720p)",
    "法德文化台Arte": "法德文化台 Arte (1080p)",
    "M6综合台M6": "M6综合台 M6 (1080p)",
    "TV5Monde法语": "TV5Monde法语台 (720p)",
    "W9娱乐": "W9娱乐台 (1080p)",
    "TMC娱乐": "TMC娱乐台 (1080p)",
    "CStar娱乐": "CStar娱乐台 (1080p)",
    "RMC故事台RMCStory": "RMC故事台 RMC Story (1080p)",
    "RMC探索台RMCDécouverte": "RMC探索台 RMC Découverte (1080p)",
    "欧洲新闻法语台Euronews": "欧洲新闻法语台 Euronews (720p)",
    "法国24英语台France24": "法国24英语台 France 24 (720p)",
    "ABCNewsLive": "ABC News Live",
    "BloombergAsia": "Bloomberg Asia",
    "CBCNews": "CBC News",
    "Newsmax": "Newsmax",
    "PetClubTV": "Pet Club TV",
    "RTDocРусский（俄语纪录）": "RT Doc-Русский（俄语纪录）",
    "RTDocumentary（英语纪录）": "RT Documentary（英语纪录）",
    "TraceSports": "Trace Sports",
    "WildEarth": "Wild Earth",
    "WionNews": "WionNews",
    "QVCJapan": "QVC (Japan) (1080p)",
    "ShopChannel": "Shop Channel (1080p) [Not 24/7]",
    "CJOnStyle": "CJ OnStyle (540p)",
    "CJOnStyle+": "CJ OnStyle+ (540p)",
    "GongyoungHomeShopping": "Gongyoung Home Shopping (720p)",
    "GSMyShop": "GS My Shop (1080p)",
    "GSShop": "GS Shop (1080p)",
    "Home&Shopping": "Home & Shopping (720p)",
    "HyundaiHomeShopping": "Hyundai Home Shopping (720p)",
    "HyundaiHomeShopping+Shop": "Hyundai Home Shopping + Shop (720p)",
    "LotteHomeShopping": "Lotte Home Shopping (720p)",
    "ShoppingNT": "Shopping NT (720p)",
    "WShopping": "W Shopping (720p)",
}


def main():
    all_entries = []  # (source, extinf, display, url)
    header = ["#EXTM3U"]
    for src, url in SOURCES:
        text = fetch(url)
        h, entries = parse(text)
        if src == "guovin":
            header = [x for x in h if x.startswith("#EXTM3U") or "x-tvg-url" in x] or ["#EXTM3U"]
        print(f"{src}: {len(entries)} entries")
        for extinf, display, u, vlcopts in entries:
            all_entries.append((src, extinf, display, u, vlcopts))

    # 2026-11-29：Guovin 头里的 x-tvg-url 指向 master 分支 output/epg/epg.gz，
    # 该文件不存在（404；gd 分支的有，但节目单停在 2026-08-07）。改用
    # 自家补好的节目单 epg/epg.xml（fanmingming e.xml 为底，黑龙江/重庆两台
    # 用 CCTVCat 的完整节目表替换；每天重建时由 patch_epg.py 重新生成）。
    # 注意：黑龙江（整周只有“暂无导播信息”占位）、重庆（每天 12:49–17:47
    # 空档）的缺失是节目单数据源本身没有这两台的数据，换源修不了，只能这样补。
    # 2026-12-27：EPG 地址改 GitHub Pages，避免 jsDelivr @main 分支缓存滞后。
    _epg_url = "https://lilei6900s.github.io/iptv/epg/epg.xml"
    header = [x for x in header if "x-tvg-url" not in x]
    if header and header[0].startswith("#EXTM3U"):
        header[0] = f'#EXTM3U x-tvg-url="{_epg_url}"'
    else:
        header.insert(0, f'#EXTM3U x-tvg-url="{_epg_url}"')

    # 澳门莲花卫视（用户 2026-11-19 要求加入澳门栏）：不在任何上游源里，
    # 在此注入一条。display 含“澳门”→ classify 分到港澳台、hkmo_tier 1（澳门栏）。
    _lotus_url = resolve_lotustv_url()
    SOURCE_OVERRIDES["KCM"] = resolve_kcm_url()
    _lotus_extinf = ('#EXTINF:-1 tvg-id="LotusTV.mo" tvg-name="澳门莲花卫视" '
                     'tvg-logo="https://www.lotustv.mo/view/assets/image/logo.png" '
                     'group-title="港澳台",澳门莲花卫视')
    all_entries.append(("hk", _lotus_extinf, "澳门莲花卫视", _lotus_url, []))
    for _jp_name, _jp_url in EXTRA_JP_CHANNELS:
        if "mov3.co" in _jp_url:  # TBS: mov3 需 Referer，补标签与富士/朝日等一致（2026-12-26）
            _jp_extinf = f'#EXTINF:-1 http-referrer="https://mov3.co/" group-title="日本",{_jp_name}'
            all_entries.append(("jp", _jp_extinf, _jp_name, _jp_url,
                                ["#EXTVLCOPT:http-referrer=https://mov3.co/"]))
        else:
            _jp_extinf = f'#EXTINF:-1 group-title="日本",{_jp_name}'
            all_entries.append(("jp", _jp_extinf, _jp_name, _jp_url, []))
    for _mo_name, _mo_url in EXTRA_MO_CHANNELS:
        _mo_extinf = f'#EXTINF:-1 group-title="港澳台",{_mo_name}'
        all_entries.append(("hk", _mo_extinf, _mo_name, _mo_url, []))
    for _tw_name, _tw_url in EXTRA_TW_CHANNELS:
        _tw_extinf = f'#EXTINF:-1 group-title="港澳台",{_tw_name}'
        all_entries.append(("hk", _tw_extinf, _tw_name, _tw_url, []))
    for _vn_name, _vn_url in EXTRA_VN_CHANNELS:
        _vn_extinf = f'#EXTINF:-1 group-title="越南",{_vn_name}'
        all_entries.append(("vn", _vn_extinf, _vn_name, _vn_url, []))
    for _kr_name, _kr_url in EXTRA_KR_FALLBACK:
        _kr_extinf = f'#EXTINF:-1 group-title="韩国",{_kr_name}'
        all_entries.append(("kr", _kr_extinf, _kr_name, _kr_url, []))
    for _kr_name, _kr_url in EXTRA_KR_CHANNELS:
        _kr_extinf = f'#EXTINF:-1 group-title="韩国",{_kr_name}'
        all_entries.append(("kr", _kr_extinf, _kr_name, _kr_url, []))

    for _us_name, _us_url in EXTRA_US_CHANNELS:
        _us_extinf = f'#EXTINF:-1 group-title="美国",{_us_name}'
        all_entries.append(("us", _us_extinf, _us_name, _us_url, []))
    for _uk_name, _uk_url in EXTRA_UK_CHANNELS:
        _uk_extinf = f'#EXTINF:-1 group-title="英国",{_uk_name}'
        all_entries.append(("uk", _uk_extinf, _uk_name, _uk_url, []))
    for _fr_name, _fr_url in EXTRA_FR_CHANNELS:
        _fr_extinf = f'#EXTINF:-1 group-title="法国",{_fr_name}'
        all_entries.append(("fr", _fr_extinf, _fr_name, _fr_url, []))

    # merged: drop exact (display, url) duplicates, drop junk entries
    merged = []
    seen_pair = set()
    n_excluded = 0
    for src, extinf, display, url, vlcopts in all_entries:
        if not display or not url.startswith("http"):
            continue
        if re.match(r"^\d{4}-\d{2}-\d{2}", display):  # Guovin "update time" pseudo-channel
            continue
        if excluded(display):
            n_excluded += 1
            continue
        # ChiSheng9's m3u8 files are not streams at all: each contains only a
        # YouTube watch URL (verified 2026-11-11, all 17 TV files), which an
        # m3u8 player cannot play. Drop them so they never appear as dead
        # channels (20 entries across 港澳台/日韩/其他）.
        if "raw.githubusercontent.com/ChiSheng9" in url:
            n_excluded += 1
            continue
        # DASH (.mpd) 无法在 APTV 播放（只支持 HLS）：直接排除，避免列表里
        # 留一个永远播不了的台（目前只有 MNB World 一个，2026-11-14 全量排查）。
        if url.split("?", 1)[0].lower().endswith(".mpd"):
            n_excluded += 1
            continue
        if src in ("vn", "la", "ph") and url not in LIVE_SEA_URLS:
            n_excluded += 1
            continue
        if src == "th" and url not in LIVE_TH_URLS:
            n_excluded += 1
            continue
        if src == "sg" and url not in LIVE_SG_URLS:
            n_excluded += 1
            continue
        key = (display, url)
        if key in seen_pair:
            continue
        seen_pair.add(key)
        merged.append((src, extinf, display, url, vlcopts))
    print(f"merged (exact-dup removed): {len(merged)} (excluded {n_excluded} entries)")

    # deduped: one entry per normalized name, first occurrence wins
    deduped = []
    seen_key = set()
    seen_final = set()
    for src, extinf, display, url, vlcopts in merged:
        k = norm_key(display)
        if not k or k in seen_key:
            continue
        seen_key.add(k)
        disp = to_simp(display)
        disp = DISPLAY_NAMES.get(k, disp)
        disp = rename_jp_kr(k, disp)
        disp = rename_sea(k, disp, src)
        disp = rename_sg(k, disp, src)
        fk = norm_key(disp)
        if fk in seen_final:
            print(f"  skip rename-collision: {display!r} -> {disp!r} (key {fk})")
            continue
        seen_final.add(fk)
        if k in SOURCE_OVERRIDES:
            url = SOURCE_OVERRIDES[k]
            vlcopts = []
        grp = classify(disp, group_of_extinf(extinf), src)
        deduped.append((src, extinf, disp, url, vlcopts, grp))
    # sort into the user's group order, keeping upstream order inside a group
    deduped.sort(key=lambda e: GROUP_ORDER.index(e[5]))
    # 港澳台组内按 香港 > 澳门 > 台湾 > 其他 重排（稳定排序，组内原顺序保留）
    _hkmo_idx = [i for i, e in enumerate(deduped) if e[5] == "港澳台"]
    _hkmo_sub = [deduped[i] for i in _hkmo_idx]
    _hkmo_sub.sort(key=lambda e: hkmo_tier(e[2]))
    for i, e in zip(_hkmo_idx, _hkmo_sub):
        deduped[i] = e

# 韩国韩剧大台排韩国组最前（2026-12-20 新增 KBS1/KBS2/MBC/tvN/JTBC/ENA/OCN）
    _kr_names = [n for n, _ in EXTRA_KR_CHANNELS]
    _kr_block = [e for n in _kr_names for e in deduped if e[5] == "韩国" and e[2] == n]
    if _kr_block:
        _kr_first = [i for i, e in enumerate(deduped) if e[5] == "韩国"][0]
        _kr_set = set(id(e) for e in _kr_block)
        deduped = [e for e in deduped if id(e) not in _kr_set]
        deduped[_kr_first:_kr_first] = _kr_block

    # 亚洲武侠是香港台，固定排在天映频道正上方（2026-12-17 用户要求；
    # 此前漏在台湾段末尾）。只在两台都在港澳台组时移动。
    _yz_idx = [i for i, e in enumerate(deduped)
               if e[5] == "港澳台" and e[2] == "亚洲武侠"]
    _ty_idx = [i for i, e in enumerate(deduped)
               if e[5] == "港澳台" and e[2] == "天映频道"]
    if _yz_idx and _ty_idx and _yz_idx[0] != _ty_idx[0] - 1:
        _yz = deduped.pop(_yz_idx[0])
        _ty = [i for i, e in enumerate(deduped)
               if e[5] == "港澳台" and e[2] == "天映频道"][0]
        deduped.insert(_ty, _yz)

    # RTHK 31-35 聚在一起（2026-11-14 用户要求）：把港澳台组内的 RTHK 31~35
    # 按台号排成连续一块，放回第一个 RTHK 原来的位置，其余顺序不动。
    _rthk_idx = [i for i, e in enumerate(deduped)
                 if e[5] == "港澳台" and re.fullmatch(r"RTHK3[1-5]", norm_key(e[2]))]
    if len(_rthk_idx) > 1:
        _rthk_block = sorted((deduped[i] for i in _rthk_idx),
                             key=lambda e: int(norm_key(e[2])[4:]))
        _first = _rthk_idx[0]
        _rthk_set = set(_rthk_idx)
        deduped = [e for j, e in enumerate(deduped) if j not in _rthk_set]
        deduped[_first:_first] = _rthk_block

    # CETV-1/2/3 按顺序放（2026-11-20 用户要求）：CETV-2 来自另一上游，排在 CETV-3
    # 后面；把央视组内的 CETV-1~3 按台号排成连续一块，放回第一个 CETV 原来的位置。
    _cetv_idx = [i for i, e in enumerate(deduped)
                 if e[5] == "央视" and re.fullmatch(r"CETV[1-3]", norm_key(e[2]))]
    if len(_cetv_idx) > 1:
        _cetv_block = sorted((deduped[i] for i in _cetv_idx),
                             key=lambda e: int(norm_key(e[2])[4:]))
        _first = _cetv_idx[0]
        _cetv_set = set(_cetv_idx)
        deduped = [e for j, e in enumerate(deduped) if j not in _cetv_set]
        deduped[_first:_first] = _cetv_block
    print(f"deduped: {len(deduped)}")
    for g in GROUP_ORDER:
        print(f"  group {g}: {sum(1 for e in deduped if e[5] == g)}")

    # verification
    _tiers = [hkmo_tier(d) for _, _, d, _, _, g in deduped if g == "港澳台"]
    assert _tiers == sorted(_tiers), "港澳台 tiers out of order!"
    print(f"  港澳台 tiers 香港/澳门/台湾/其他: {[_tiers.count(t) for t in range(4)]}")

    _rthk_pos = [i for i, e in enumerate(deduped)
                 if e[5] == "港澳台" and re.fullmatch(r"RTHK3[1-5]", norm_key(e[2]))]
    if _rthk_pos:
        assert _rthk_pos == list(range(_rthk_pos[0], _rthk_pos[0] + len(_rthk_pos))), "RTHK not clustered!"
        assert [int(norm_key(deduped[i][2])[4:]) for i in _rthk_pos] == sorted(
            int(norm_key(deduped[i][2])[4:]) for i in _rthk_pos), "RTHK out of order!"
        print(f"  RTHK cluster: {[deduped[i][2] for i in _rthk_pos]}")
    _cetv_pos = [i for i, e in enumerate(deduped)
                 if e[5] == "央视" and re.fullmatch(r"CETV[1-3]", norm_key(e[2]))]
    if _cetv_pos:
        assert _cetv_pos == list(range(_cetv_pos[0], _cetv_pos[0] + len(_cetv_pos))), "CETV not clustered!"
        assert [int(norm_key(deduped[i][2])[4:]) for i in _cetv_pos] == sorted(
            int(norm_key(deduped[i][2])[4:]) for i in _cetv_pos), "CETV out of order!"
        print(f"  CETV cluster: {[deduped[i][2] for i in _cetv_pos]}")
    keys = [norm_key(d) for _, _, d, _, _, _ in deduped]
    assert len(keys) == len(set(keys)), "normalized name repeats!"
    disps = [d for _, _, d, _, _, _ in deduped]
    assert len(disps) == len(set(disps)), "display name repeats!"
    assert not any("春晚" in d for d in disps), "春晚 entries remain!"
    assert not any(norm_key(d) in EXCLUDE_KEYS for d in disps), "pay channels remain!"
    # overrides are keyed by the ORIGINAL norm_key, but renamed channels are
    # stored under their Chinese display name (suffix kept), so undo renames
    # via the reverse display-name maps before comparing
    _rev = {v: k for k, v in {**DISPLAY_NAMES, **JP_KR_DISPLAY_NAMES, **SEA_DISPLAY_NAMES, **SG_DISPLAY_NAMES}.items()}
    for name, want_url in SOURCE_OVERRIDES.items():
        def _orig_key(d):
            m = _SUFFIX_RE.match(d)
            core = m.group(1) if m else d
            return _rev.get(core, core)
        hit = [u for _, _, d, u, _, _ in deduped
               if norm_key(d) == norm_key(name)
               or norm_key(_orig_key(d)) == norm_key(name)]
        assert hit and hit[0] == want_url, f"override missing for {name}"
    assert [e[5] for e in deduped] == sorted(
        [e[5] for e in deduped], key=lambda g: GROUP_ORDER.index(g)), "groups out of order!"
    for want in ["CCTV-1", "CCTV-5", "CCTV-13", "湖南卫视", "广东卫视", "浙江卫视",
                 "东方卫视", "北京卫视", "江苏卫视", "凤凰卫视", "TVBS新闻台",
                 "东森财经新闻", "NHK综合电视台", "日本电视台", "东京电视台", "阿里郎", "阿里郎电视台",
                 "翡翠", "中天新闻", "RTHK31", "VTV1", "HTV7", "LS TV",
                 "Thai PBS", "MCOT HD", "NBT 2 HD",
                 "Amarin TV", "泰国公共电视台", "越南电视台1台",
                 "胡志明电视台7台"]:
        hit = [d for d in disps if norm_key(d) == norm_key(want)]
        print(f"  check {want}: {'OK ' + str(hit) if hit else 'MISSING'}")

    # 备用线路：在全部校验之后插入（校验要求显示名唯一），紧跟主条目之后，
    # 只进 deduped 列表。APTV 同名同组条目显示为同一频道的多条线路。
    for _key, _urls in EXTRA_LINES.items():
        for _i, _e in enumerate(deduped):
            if norm_key(_e[2]) == norm_key(_key):
                for _j, _u in enumerate(_urls):
                    deduped.insert(_i + 1 + _j, (_e[0], _e[1], _e[2], _u, [], _e[5]))
                print(f"  extra lines for {_e[2]}: {len(_urls)}")
                break
        else:
            raise AssertionError(f"EXTRA_LINES key not found: {_key}")

    def render(entries, regroup=False):
        out = list(header) + [""]
        for entry in entries:
            if regroup:
                _, extinf, display, url, vlcopts, grp = entry
                base = extinf.rsplit(",", 1)[0]
                if 'group-title="' in base:
                    base = re.sub(r'group-title="[^"]*"', f'group-title="{grp}"', base)
                else:
                    base = base + f' group-title="{grp}"'
                if norm_key(display) in EPG_TVG_IDS:  # 2026-12-26 起全分组
                    _tid = EPG_TVG_IDS[norm_key(display)]
                    if 'tvg-id="' in base:
                        base = re.sub(r'tvg-id="[^"]*"', f'tvg-id="{_tid}"', base)
                    else:
                        base = base.replace("#EXTINF:-1", f'#EXTINF:-1 tvg-id="{_tid}"', 1)
                    if 'tvg-name="' in base:
                        base = re.sub(r'tvg-name="[^"]*"', f'tvg-name="{_tid}"', base)
                    else:
                        base = base.replace(f'tvg-id="{_tid}"', f'tvg-id="{_tid}" tvg-name="{_tid}"', 1)
            else:
                _, extinf, display, url, vlcopts = entry
                base = extinf.rsplit(",", 1)[0]
            out.append(f"{base},{display}")
            out.extend(vlcopts)
            out.append(url)
        return "\n".join(out) + "\n"

    merged_text = render(merged)
    deduped_text = render(deduped, regroup=True)
    with open("IPTV-全频道-央视卫视港澳台日韩.m3u", "w", encoding="utf-8") as f:
        f.write(merged_text)
    with open("IPTV-全频道-去重版.m3u", "w", encoding="utf-8") as f:
        f.write(deduped_text)
    # ASCII-named copy of the deduped list, for clients that dislike
    # non-ASCII URLs (e.g. some IPTV players).
    with open("iptv.m3u", "w", encoding="utf-8") as f:
        f.write(deduped_text)
    print("written.")


if __name__ == "__main__":
    main()
