# -*- coding: utf-8 -*-
from __future__ import annotations


def optional_int(value: str | int | None) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def split_ids(value: str | int | None) -> list[int]:
    import re

    ids: list[int] = []
    for part in re.split(r"[\s,]+", str(value or "").strip()):
        if not part:
            continue
        try:
            parsed = int(part)
        except ValueError:
            continue
        if parsed not in ids:
            ids.append(parsed)
    return ids


# 기본 서버
ALLOWED_GUILD_ID = 1232514888841166859

# ─── 역할 ID ────────────────────────────────────────────────────────────────
# 입장 직후 기본 역할 (자기소개 전) — 🌐 미인증
JOIN_DEFAULT_ROLE_ID       = "1232572000439111732"
INTRO_CHECK_REMOVE_ROLE_ID = "1232572000439111732"   # 자기소개 완료 시 제거 (미인증)

# 자기소개 완료 시 부여 역할
INTRO_CHECK_ADD_ROLE_IDS = "1305338964479053926"      # 🌑 신성 (자기소개 완료 ~ 레벨 10, 뉴비 역할)
INTRO_COMPLETE_ROLE_IDS  = "1232561216619286568"      # 🌟 탐험가 (자기소개 완료, 영구 유지)

# 편의 상수 — 다른 코그에서도 참조
NEWCOMER_ROLE_ID = INTRO_CHECK_ADD_ROLE_IDS   # 🌑 신성 역할 ID  (레벨 10 시 자동 제거)
CREW_ROLE_ID     = INTRO_COMPLETE_ROLE_IDS    # 🌟 탐험가 역할 ID (영구 유지)

ADULT_ROLE_ID = "1282577150721134592"
MINOR_ROLE_ID = "1302087298363424778"

# ─── 닉네임 포맷 ─────────────────────────────────────────────────────────────
# 미인증 (자기소개 전): 포맷 없음 — 원본 이름 유지
# 신성 (자기소개 완료 ~ 레벨 10)
NEWCOMER_PREFIX = "🌑『"
NEWCOMER_SUFFIX = "』"
# 탐험가 (자기소개 완료 후 영구 유지, 신성 제거 후 닉네임 포맷 적용)
CREW_PREFIX = "🌟『"
CREW_SUFFIX = "』"
# 하위 호환 유지 (onboarding.py 내부 참조용 — 실제 닉네임 적용 안 됨)
NICKNAME_PREFIX = NEWCOMER_PREFIX
NICKNAME_SUFFIX = NEWCOMER_SUFFIX
# 이름 추출 시 인식할 모든 접두어 — 현재 + 구 포맷 전부
ALL_KNOWN_PREFIXES: list[str] = [
    "🌑『", "🌑 『",      # 현재 신성
    "🌟『", "🌟 『",      # 현재 탐험가
    "☾🌑☽ ", "☾🌑☽",    # 구 신성
    "✦🌟✦ ", "✦🌟✦",    # 구 탐험가
    "✦🚀✦ ", "✦🚀✦",    # 이전 탐험가 (승무원 시절)
    "☾💼☽ ", "☾💼☽",    # 구 회사 컨셉
    "✦ ",    "✦",         # 구 기본값
]
ALL_KNOWN_SUFFIXES: list[str] = [
    "』",
    " ₊", "₊",            # 구 포맷
]

INTRO_MIN_AGE = 13
INTRO_MAX_AGE = 80

# ─── 온보딩 패널 ─────────────────────────────────────────────────────────────
INTRO_CHANNEL_ID              = "1501386827259449426"
ONBOARDING_WELCOME_CHANNEL_ID = "1301508325975920754"
INTRO_ROUTE_LOG_CHANNEL_ID    = "1481235457609175110"
MAIN_CHAT_CHANNEL_ID          = "1318226180230480012"  # 자기소개 완료 후 인증완료 메시지 채널
MAFIA_CHANNEL_ID              = "1516267656196522097"  # 마피아 패널 채널 (방 생성/참가 버튼 상주)
MAFIA_CATEGORY_ID             = "1516267401262530630"  # 마피아 전용 채널이 생성되는 카테고리
# 방장이 "AI 추가" 버튼으로 끌어올 수 있는 AI 봇 계정 풀. 쉼표/공백으로 구분된 유저 ID 문자열.
# (예: "111111111111111111, 222222222222222222") 비워두면 AI 추가 기능이 "등록된 AI가 없다"고 안내한다.
MAFIA_AI_BOT_IDS              = "1247867865751621638, 1232520516305420379, 1226877051475202120, 1227356769278365826"  # Nova, Stella, Vega, Lumi
GAME_ROOM_CATEGORY_ID         = "1516267401262530630"  # 게임 방 채널이 생성되는 카테고리
JOB_CHANNEL_ID                = "1516346022752813107"  # 직업(/직업 *) 명령어 전용 채널

# ─── 상점 장식 역할 ───────────────────────────────────────────────────────────
# 봇이 길드에 실제 역할을 생성하고 guild_point_shop_items 에 등록한다.
# price = 디코 포인트(봇 /상점구매 기준). 사이트는 환전율 100:1 로 ÷100 하여 사이트 포인트로 표시·판매.
SHOP_DECOR_ROLES: list[dict] = [
    # 일반 (30,000P = 300 site-p)
    {"tier": "일반", "name": "⟡ ｡ﾟ☆ 𝐒𝐓𝐀𝐑𝐃𝐔𝐒𝐓 ☆ﾟ｡ ⟡", "color": 0x9BD2F7, "price": 30000},
    {"tier": "일반", "name": "╰┈➤ ✶ 𝐂𝐎𝐌𝐄𝐓 ✶",          "color": 0x5DADE2, "price": 30000},
    {"tier": "일반", "name": "꒰ ⊹ 𝐍𝐎𝐕𝐀 ⊹ ꒱",            "color": 0xF5B7B1, "price": 30000},
    {"tier": "일반", "name": "➶ ｡˚ 𝐌𝐄𝐓𝐄𝐎𝐑 ˚｡ ➶",        "color": 0xA3E4D7, "price": 30000},
    # 레어 (70,000P = 700 site-p)
    {"tier": "레어", "name": "⊰•➤ 𝐍𝐄𝐁𝐔𝐋𝐀 ◈",            "color": 0xBB8FCE, "price": 70000},
    {"tier": "레어", "name": "☽◯☾ 𝐋𝐔𝐍𝐀𝐑 ☽◯☾",          "color": 0xCACFD2, "price": 70000},
    {"tier": "레어", "name": "➷ ⟆ 𝐀𝐔𝐑𝐎𝐑𝐀 ⟆ ➷",         "color": 0x48C9B0, "price": 70000},
    {"tier": "레어", "name": "⫶ ✧ 𝐐𝐔𝐀𝐍𝐓𝐔𝐌 ✧ ⫶",        "color": 0x22D3EE, "price": 70000},
    # 에픽 (150,000P = 1,500 site-p)
    {"tier": "에픽", "name": "𓂃 ⋆｡˚ 𝐒𝐔𝐏𝐄𝐑𝐍𝐎𝐕𝐀 ˚｡⋆ 𓂃", "color": 0xF5A623, "price": 150000},
    {"tier": "에픽", "name": "⸸ 𝐃𝐀𝐑𝐊 𝐌𝐀𝐓𝐓𝐄𝐑 ⸸",        "color": 0x5D6D7E, "price": 150000},
    {"tier": "에픽", "name": "𖤐 ✦ 𝐏𝐔𝐋𝐒𝐀𝐑 ✦ 𖤐",          "color": 0xE74C3C, "price": 150000},
    {"tier": "에픽", "name": "⊹ ⋆ 𝐂𝐎𝐒𝐌𝐎𝐒 ⋆ ⊹",          "color": 0x9B8CFF, "price": 150000},
    # 전설 (300,000P = 3,000 site-p)
    {"tier": "전설", "name": "𓆩 ♱ 𓆪 𝐄𝐂𝐋𝐈𝐏𝐒𝐄 𓆩 ♱ 𓆪",   "color": 0x1C2833, "price": 300000},
    {"tier": "전설", "name": "⟆ ◈ ⟆ 𝐕𝐎𝐈𝐃𝐖𝐀𝐋𝐊𝐄𝐑 ⟆ ◈ ⟆", "color": 0x17202A, "price": 300000},
    {"tier": "전설", "name": "✶⋆｡ 𝐂𝐄𝐋𝐄𝐒𝐓𝐈𝐀𝐋 ｡⋆✶",       "color": 0xFDEBD0, "price": 300000},
    {"tier": "전설", "name": "⟁ ⟁ 𝐎𝐌𝐄𝐆𝐀 ⟁ ⟁",            "color": 0xFBBF24, "price": 300000},
]

INTRO_PANEL_TITLE       = "🛰️ ASTRA ACCESS TERMINAL"
INTRO_PANEL_DESCRIPTION = (
    "```\n"
    "┌ ASTRA ACCESS TERMINAL\n"
    "│\n"
    "├ STATUS   : 🔒 인증 필요\n"
    "├ PROGRESS : ░░░░░░░░ 0%\n"
    "├ STEP :\n"
    "│   [1] 자기소개 작성\n"
    "│   [2] 역할 지급\n"
    "│   [3] 서버 개방\n"
    "│\n"
    "└ 준비되면 아래 [ 🚀 시작하기 ] 버튼을 누르세요\n"
    "```"
)
INTRO_PANEL_COLOR       = "#22D3EE"

ONBOARDING_EMBED_TITLE         = "🛰️ ASTRA · 탑승 수속"
ONBOARDING_EMBED_DESCRIPTION   = (
    "```\n"
    "┌ INCOMING TRANSMISSION\n"
    "│\n"
    "├ 승무원님, ASTRA에 연결되었습니다.\n"
    "├ ACCESS   : 🔒 제한됨\n"
    "├ PROGRESS : ░░░░░░░░ 0%\n"
    "├ NEXT     : 자기소개 인증\n"
    "│\n"
    "└ 아래 안내를 따라 인증을 완료하세요\n"
    "```"
)
ONBOARDING_EMBED_COLOR         = "#22D3EE"
ONBOARDING_EMBED_THUMBNAIL_URL = ""
ONBOARDING_EMBED_IMAGE_URL     = ""
ONBOARDING_EMBED_FOOTER        = "ASTRA · 인증이 완료되면 전체 기능이 해제됩니다"

# ─── 티켓 ─────────────────────────────────────────────────────────────────────
TICKET_PANEL_CHANNEL_ID = "1303770001047683204"
TICKET_CATEGORY_ID      = "1318242162881593345"

# ─── 음성방 자동 생성: (로비 채널 ID, 카테고리 ID) ──────────────────────────
VOICE_CHANNEL_PAIRS = [
    ("1301985470674370641", "1232601010313363466"),
    ("1302189948421537874", "1301905085835772028"),
    ("1301984885074038885", "1232560826905268234"),
    ("1305336338958127164", "1305335834895188100"),
]

# ─── 레벨 ─────────────────────────────────────────────────────────────────────
LEVEL_UP_CHANNEL_ID  = "1301989390624620618"
LEVEL_AFK_CHANNEL_ID = "1303977714474160188"

LEVEL_ROLE_REWARDS: dict[int, dict[str, str]] = {
    10:  {"role_id": "1301947545718751303", "role_name": ": ̗̀➛ Lv. 10 ｡ﾟ⥽ Cadet .͙·☽"},
    20:  {"role_id": "1301947553067044975", "role_name": ": ̗̀➛ Lv. 20 ｡ﾟ⥽ Pioneer .͙·☽"},
    30:  {"role_id": "1301947556720414771", "role_name": ": ̗̀➛ Lv. 30 ｡ﾟ⥽ Voyager .͙·☽"},
    40:  {"role_id": "1301947559702691902", "role_name": ": ̗̀➛ Lv. 40 ｡ﾟ⥽ Navigator .͙·☽"},
    50:  {"role_id": "1301947562680389753", "role_name": ": ̗̀➛ Lv. 50 ｡ﾟ⥽ Astronaut .͙·☽"},
    60:  {"role_id": "1301947566123913286", "role_name": ": ̗̀➛ Lv. 60 ｡ﾟ⥽ Commander .͙·☽"},
    70:  {"role_id": "1301947569135681577", "role_name": ": ̗̀➛ Lv. 70 ｡ﾟ⥽ Captain .͙·☽"},
    80:  {"role_id": "1301947572155449386", "role_name": ": ̗̀➛ Lv. 80 ｡ﾟ⥽ Admiral .͙·☽"},
    90:  {"role_id": "1301947575234068520", "role_name": ": ̗̀➛ Lv. 90 ｡ﾟ⥽ Stargazer .͙·☽"},
    100: {"role_id": "1301947578048577630", "role_name": ": ̗̀➛ Lv. 100 ｡ﾟ⥽ Cosmic .͙·☽"},
}

# 레벨 도달 시 자동 회수 역할
# 10레벨 → 신성 역할 제거 + 닉네임 탐험가 포맷으로 자동 전환
LEVEL_ROLE_REMOVE_AT: dict[int, list[str]] = {
    10: [NEWCOMER_ROLE_ID],   # 신성 역할 ID
}

# 레벨 도달 시 유지해야 하는 핵심 역할
# DB 레벨 설정에 실수로 회수 대상이 들어가도 탐험가는 유지합니다.
LEVEL_ROLE_KEEP_AT: dict[int, list[str]] = {
    10: [CREW_ROLE_ID],       # 탐험가 역할 ID
}

# ─── 포인트 채널 ──────────────────────────────────────────────────────────────
POINT_ATTENDANCE_CHANNEL_ID = "1301866358958723082"
POINT_JACKPOT_CHANNEL_ID    = "1301866438134468629"
POINT_KENO_CHANNEL_ID       = "1301866422976249988"

# ─── 닉네임 변경 채널 ────────────────────────────────────────────────────────
NICKNAME_COMMAND_CHANNEL_ID = "1318243737608126504"

# ─── 게임 역할 패널 ──────────────────────────────────────────────────────────
GAME_ROLE_CHANNEL_ID = "1517103893236940841"
# 봇이 패널을 처음 올리면 콘솔에 message_id가 출력된다. 그 값을 여기에 채워두면
# 재시작 시 항상 같은 메시지를 찾아 "수정"만 하고, 절대 새로 올리지 않는다.
GAME_ROLE_PANEL_MESSAGE_ID = "1517106231334932601"

# ─── 봇 시작 시 없으면 자동 생성할 역할 ─────────────────────────────────────
REQUIRED_MEMBER_ROLES: list[dict] = [
    {
        "id":     "1232572000439111732",
        "name":   "🌐 미인증",
        "color":  0x36393f,
        "hoist":  False,
        "reason": "봇 자동 생성: 입장 기본 역할 (자기소개 전)",
    },
    {
        "id":     "1305338964479053926",
        "name":   "🌑 신성",
        "color":  0x747f8d,
        "hoist":  False,
        "reason": "봇 자동 생성: 신성 역할 (자기소개 완료 ~ 레벨 10)",
    },
    {
        "id":     "1232561216619286568",
        "name":   "🌟 탐험가",
        "color":  0x5865f2,
        "hoist":  True,
        "reason": "봇 자동 생성: 탐험가 역할 (자기소개 완료, 영구)",
    },
]

# ─── 부스트 ───────────────────────────────────────────────────────────────────
BOOST_ANNOUNCE_CHANNEL_ID = "1302180537817108490"
BOOST_EMBED_TITLE         = "서버 부스트 감사합니다"
BOOST_EMBED_DESCRIPTION   = "{user_mention}님이 서버를 부스트했습니다!\n보상으로 **{points} 포인트**를 지급했습니다."
BOOST_EMBED_COLOR         = "#FF589E"
BOOST_EMBED_IMAGE_URL     = ""
BOOST_EMBED_FOOTER        = "SIGN Boost Reward"

# ─── 서버 로그 ────────────────────────────────────────────────────────────────
SERVER_LOG_CHANNEL_ID = "1318183452717350952"
SERVER_LOG_EVENT_ENABLED = {
    "member_join":    True,
    "member_leave":   True,
    "member_ban":     True,
    "member_unban":   True,
    "member_update":  False,
    "channel_create": True,
    "channel_delete": True,
    "channel_update": False,
    "thread_create":  False,
    "thread_delete":  False,
    "thread_update":  False,
    "role_create":    True,
    "role_delete":    True,
    "role_update":    False,
    "message_delete": True,
    "message_edit":   True,
    "voice_channel":  False,
    "voice_status":   False,
    "invite_create":  False,
    "invite_delete":  False,
    "guild_update":   False,
    "manual_test":    True,
}
