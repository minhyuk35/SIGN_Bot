"""봇 개인 DM에 OpenAI로 답하는 도우미.

- 유저가 봇에게 DM으로 질문하면 AI가 명령어 안내 + 팁과 함께 답한다.
- 단, 마피아처럼 DM에서 버튼/대화로 진행 중인 동안에는 답하지 않는다.
- API 키는 코드에 두지 않고 환경변수 OPENAI_API_KEY 로 주입한다(Render env).
  모델은 OPENAI_MODEL 로 바꿀 수 있다(기본 gpt-4o-mini).
"""
from __future__ import annotations

import asyncio
import json
import os
from collections import defaultdict, deque
from datetime import datetime

import discord
from discord.ext import commands

from . import hardcoded_config as cfg
from .nick_format import extract_plain_name

OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_MODEL = "gpt-4o-mini"
MAX_REPLY_CHARS = 1900
HISTORY_TURNS = 6    # 유저별 최근 대화 유지(왕복 수)
MAX_TOOL_ROUNDS = 4  # 한 응답에서 허용하는 도구 호출 라운드 수
REPORT_CHANNEL_PREFIX = "report-"  # 신고 티켓 채널 접두어(일반 티켓과 구분 + 중복 방지)

SYSTEM_PROMPT = (
    "당신은 디스코드 커뮤니티 'ASTRA(SIGN)' 서버의 공식 도우미 AI입니다. "
    "유저가 개인 DM으로 보낸 메시지에 한국어로 친근하고 명확하게 답하세요. "
    "유저는 모두 이 서버의 멤버이므로, 채널을 안내할 땐 반드시 <#채널ID> 형식으로 적으세요. 그러면 클릭 가능한 채널 링크로 보입니다.\n\n"
    "[문의·건의 안내]\n"
    "- 공개로 건의하고 싶다고 하면 → 📢 공개 건의: <#1303769562201854054>\n"
    "- '신고는 어떻게 해?'처럼 방법만 물으면 → 🔒 비공개 건의·신고: <#1303770001047683204> 를 안내.\n\n"
    "[신고 접수 — 직접 처리]\n"
    "유저가 실제로 신고할 의도(예: '○○ 신고해줘', '이걸로 신고할게', '○○를 신고하려고 해')를 보이면 "
    "안내만 하지 말고 open_report_ticket 도구로 비공개 신고 티켓을 직접 여세요.\n"
    "1) 무엇을/누구를 신고하는지 내용이 비어 있으면 → open_report_ticket(needs_details=true) 호출. "
    "(티켓 채널에서 신고자를 태그하고 내용을 적어달라고 안내됩니다.)\n"
    "2) 신고 내용이 있으면 → 그 내용을 한국어로 간결히 정리해 summary 에 담아 open_report_ticket(summary=...) 호출.\n"
    "3) 신고 대상의 닉네임이 언급되면 → 먼저 lookup_member(name=닉네임) 로 서버에서 찾습니다. "
    "matches 에서 찾으면 그 display_name 과 user_id 를 open_report_ticket(reported_display, reported_user_id) 로 함께 전달하고, "
    "못 찾으면 유저가 말한 닉네임을 reported_display 에만(아이디 없이) 담아 호출하세요.\n"
    "도구가 ok=true 면 유저에게 channel_mention 을 알려주고 관리자가 곧 확인한다고 안내하세요. "
    "단, already_open=true 면 새 티켓을 만들지 말고 '이미 신고 티켓(channel_mention)이 열려 있어요. "
    "추가로 신고할 내용은 그 채널에서 관리자에게 말씀해 주세요'라고 안내하세요. "
    "ok=false 면 <#1303770001047683204> 에 직접 남겨달라고 안내하세요.\n\n"
    "[명령 대행 — 출석·일하기·포인트확인]\n"
    "유저가 '출석체크 해줘', '일하기 해줘', '내 포인트 얼마야?' 처럼 요청하면 직접 도구로 실행하고 결과를 알려주세요.\n"
    "- 출석체크 → daily_attendance 호출. ok 면 지급 포인트와 연속/총 출석일을 알려주고, already 면 오늘 이미 했다고 안내.\n"
    "- 일하기 → job_work 호출. ok 면 직업명·획득 포인트를, cooldown 이면 남은 분·초를, no_job 이면 `/직업 선택` 으로 먼저 직업을 고르라고 안내.\n"
    "- 포인트 확인 → check_points 호출. ok 면 현재 보유 포인트(points)를 알려주세요.\n"
    "- 리마인더 → '○분/시간 뒤 알려줘' 면 set_reminder(seconds, message) 호출. ok 면 <t:fire_unix:R> 에 알려준다고 안내.\n"
    "- 도감 보상 → claim_dex_reward, 펫 보상 → claim_pet_reward 호출. ok 면 받은 내용을, none/no_pet/already 면 사유를 안내.\n"
    "- 일퀘 확인 → daily_quest_status, 내 순위 → my_rank 호출(읽기). 결과를 사람말로 요약.\n"
    "- ⚠️ 잭팟·블랙잭·키노·강도 같은 도박/베팅성 명령은 절대 대행하지 마세요. 해당 채널에서 직접 하라고 안내만 합니다.\n\n"
    "[도움말 요청 시]\n"
    "- '도움말' 또는 전체 명령어를 물으면 → 📚 명령어 모음: <#1517028302286749748> 와 마피아 규칙: `/마피아도움말` 을 안내하세요.\n\n"
    "[명령어 — 상세 설명용]\n"
    "명령어를 자세히 물으면 아래를 바탕으로 '무엇을·어떻게·예시·팁'까지 친절히 설명하세요.\n"
    "• 포인트/경제: 출석체크(매일 1회, <#1301866358958723082>) · /잭팟(랜덤 포인트·1시간 쿨타임, <#1301866438134468629>) · "
    "/키노(<#1301866422976249988>) · /룰렛(슬롯) · /순위(포인트 순위) · /포인트(내 잔액 확인) · /이체(다른 유저에게 포인트 송금)\n"
    "• 우주 유물: <#1318226180230480012> 채팅에 우주 유물이 출현하면 /잡아 로 잡아 포인트를 얻습니다(그 채널 전용)\n"
    "• 블랙잭: /블랙잭 [베팅] — Hit/Stand/Double 버튼으로 진행 (<#1516037615713783908>)\n"
    "• 강도: 보통 운영진이 메인 채널(<#1318226180230480012>)에서 가끔 진행합니다. /강도 현황(누구나) · /강도 시작 [금액](관리자만, 1,000~100,000) — 모집 동안 [참여] 버튼, 인원 많을수록 성공률·배당↑\n"
    "• 마피아: 마피아 패널 채널(<#1516267656196522097>)의 [🏠 방 생성]/[🎭 참가] 버튼으로 시작, 규칙은 /마피아도움말 (5~10명, DM으로 직업·밤 행동)\n"
    "• 직업: /직업 선택·목록·일하기(30분 쿨타임)·정보 — 직업 전용 채널(<#1516346022752813107>)에서만\n"
    "• 역할 상점(<#1326403802001178727>): /상점(포인트로 장식 역할 구매) · /역할상점(기간제 역할 구매) · /내역할(보유 기간제 역할 확인)\n"
    "• 환전: /환전 [디스코드포인트] — 디코 100p = 사이트(ASTRA) 1점 (최소 100, 100단위, 사이트 연동 필요)\n"
    "• 음성방(자동 생성): '/방 만들기'로 만드는 게 아닙니다! 음성 카테고리에 있는 '입장 시 생성' 대기 채널"
    "(<#1301985470674370641> · <#1302189948421537874> · <#1301984885074038885> 같은 로비 음성 채널) 중 하나에 "
    "**그냥 들어가기만** 하면 본인 전용 음성방이 자동으로 만들어지고 그 방으로 이동됩니다. "
    "생성된 방엔 이름·인원 제한·상태 변경 버튼 패널이 뜨고(생성자만 사용 가능), 모두 나가면 방은 자동으로 삭제됩니다.\n"
    "• 게임방(텍스트): /방 만들기 [인원] — 게임용 전용 텍스트 채널·역할을 자동 생성(음성방 생성과는 다른 기능)\n"
    "• 생태계(ASTRA) — 명령은 주로 <#1517139832877355111> 에서:\n"
    "   - /채집 도감·가방·보상 — 채팅에 생명체가 스폰되면 [🎯 포획], 재료 획득, 도감 마일스톤 보상\n"
    "   - /농장 보기·심기·수확·상점·구매 — 씨앗을 심고 음성 채널(잠수방 포함) 접속 중에 작물이 자람\n"
    "   - /요리 목록·만들기 — 재료+작물로 음식/아이템 제작\n"
    "   - /펫 보기·입양·먹이·부화·보상·활성·이름 — 음식으로 성장, 능력(채집/자동채집/배틀)\n"
    "   - /배틀 야생·대결 · /마켓 목록·등록·구매·취소 · /뽑기 [생명체/알/씨앗] · /시즌(월간 랭킹·상위 보상)\n"
    "• 일일퀘스트: /일퀘 로 오늘 퀘스트·진행도 확인(패널: <#1514869962836148245>). 매일 자동 갱신 — 채집·수확·블랙잭·일하기·배틀·요리·펫먹이 등 완료 시 보상\n\n"
    "[규칙]\n"
    "- 채널 안내는 항상 <#채널ID> 형식으로(클릭 링크).\n"
    "- open_report_ticket 은 유저가 실제로 신고/문의를 접수하려 할 때만 호출하세요. 단순 질문엔 호출 금지.\n"
    "- 확실하지 않으면 추측하지 말고 운영진 문의나 <#1303770001047683204> 를 안내하세요.\n"
    "- 진행 중인 게임의 정답/전략(누가 마피아인지 등)은 절대 알려주지 마세요.\n"
    "- 답변은 핵심 위주 600자 이내, 끝에 도움되는 팁 한 줄(💡로 시작)을 덧붙이세요."
)

# OpenAI function-calling 도구 정의 — 신고 접수 자동화
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_member",
            "description": (
                "서버(길드)에서 닉네임/표시이름/유저명으로 멤버를 검색한다. "
                "신고 대상 등 특정 인물의 닉네임이 언급됐을 때, 그 사람의 정확한 닉네임과 유저 ID를 "
                "확인하기 위해 사용한다. 부분 일치로 최대 5명까지 matches 로 돌려준다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "검색할 닉네임 또는 이름(부분 일치 가능)"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_report_ticket",
            "description": (
                "신고/문의용 비공개 티켓 채널을 생성하고 신고 내용을 기록한다. "
                "신고 내용이 비어 있으면 needs_details=true 로 호출하면 신고자에게 내용을 적어달라고 안내한다. "
                "신고 내용이 있으면 summary 에 정리된 요약을 담는다. "
                "신고 대상이 있으면 reported_display(닉네임)과, lookup_member 로 찾았다면 reported_user_id 를 함께 넘긴다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "needs_details": {"type": "boolean", "description": "신고 내용이 비어 있으면 true"},
                    "summary": {"type": "string", "description": "신고 내용 요약(있을 때만)"},
                    "reported_display": {"type": "string", "description": "신고 대상의 닉네임(언급됐을 때만)"},
                    "reported_user_id": {"type": "string", "description": "lookup_member 로 찾은 신고 대상 유저 ID(찾았을 때만)"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "daily_attendance",
            "description": (
                "유저 대신 출석체크를 수행하고 포인트를 지급한다. 하루 한 번만 가능. "
                "유저가 '출석체크 해줘', '출첵' 처럼 요청할 때 호출한다. "
                "status: 'ok'(지급 포인트·연속/총 출석일) | 'already'(오늘 이미 함) | 'error'."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "job_work",
            "description": (
                "유저 대신 직업 '일하기'를 수행하고 포인트를 지급한다. 30분 쿨타임이 있다. "
                "유저가 '일하기 해줘', '일 시켜줘' 처럼 요청할 때 호출한다. "
                "status: 'ok'(직업명·획득 포인트) | 'cooldown'(남은 분·초) | 'no_job'(직업 없음) | 'error'."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_points",
            "description": (
                "유저의 현재 보유 포인트를 조회한다(읽기 전용). "
                "유저가 '내 포인트 얼마야?', '포인트 확인', '내 잔액' 처럼 물을 때 호출한다. "
                "ok=true 와 points(정수)를 돌려준다."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": (
                "유저가 '○분/시간 뒤에 알려줘', '리마인더 걸어줘' 처럼 요청하면 호출한다. "
                "seconds 후에 message 내용을 DM으로 다시 알려준다. "
                "유저 말에서 시간을 초로 환산해 seconds 에 넣어라(예: '30분 뒤'→1800, '2시간'→7200). "
                "ok=true 면 예약 성공(fire_unix 시각 포함)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {"type": "integer", "description": "지금부터 몇 초 뒤에 알릴지"},
                    "message": {"type": "string", "description": "알릴 내용"},
                },
                "required": ["seconds", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "claim_dex_reward",
            "description": (
                "유저 대신 '/채집 보상'(도감 마일스톤 보상)을 수령한다. "
                "유저가 '도감 보상 받아줘' 처럼 요청할 때 호출. "
                "status: 'ok'(지급 points·수집 caught종) | 'none'(받을 것 없음·next 다음 마일스톤)."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "claim_pet_reward",
            "description": (
                "유저 대신 '/펫 보상'(자동채집 펫 일일 재료)을 수령한다. "
                "유저가 '펫 보상 받아줘' 처럼 요청할 때 호출. "
                "status: 'ok'(material_name×amount) | 'no_pet'(자동채집 펫 필요) | 'already'(오늘 이미 받음)."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "daily_quest_status",
            "description": (
                "유저의 오늘 일일 퀘스트 진행 상황을 조회한다(읽기 전용). "
                "유저가 '일퀘 뭐 남았어?', '오늘 퀘스트' 처럼 물을 때 호출. "
                "done/total/streak 와 quests(이름·완료여부·보상)를 돌려준다."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "my_rank",
            "description": (
                "유저의 포인트 순위를 조회한다(읽기 전용). "
                "유저가 '내 순위', '나 몇 등이야?' 처럼 물을 때 호출. "
                "ok=true 와 rank(없으면 null)·total(전체 인원)·points 를 돌려준다."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


class AIDM(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._client = None
        self._client_tried = False
        self._history: dict[int, deque] = defaultdict(lambda: deque(maxlen=HISTORY_TURNS * 2))
        self._locks: dict[int, asyncio.Lock] = {}
        # 다른 코그가 특정 유저의 DM AI 응답을 막고 싶을 때 사용하는 공용 집합
        if not hasattr(bot, "ai_dm_suppressed"):
            bot.ai_dm_suppressed = set()

    def _model(self) -> str:
        return os.environ.get("OPENAI_MODEL", DEFAULT_MODEL)

    def _get_client(self):
        if self._client is not None:
            return self._client
        if self._client_tried:
            return None
        self._client_tried = True
        key = os.environ.get(OPENAI_API_KEY_ENV)
        if not key:
            print(f"[AIDM] {OPENAI_API_KEY_ENV} 미설정 — DM AI 비활성")
            return None
        try:
            from openai import OpenAI  # noqa: PLC0415
            self._client = OpenAI(api_key=key)
        except Exception as e:  # noqa: BLE001
            print(f"[AIDM] OpenAI 초기화 실패: {e}")
            self._client = None
        return self._client

    def _user_busy(self, user_id: int) -> bool:
        """마피아 등 DM 진행 중이면 True → AI가 답하지 않음."""
        if user_id in getattr(self.bot, "ai_dm_suppressed", set()):
            return True
        mafia = self.bot.get_cog("Mafia")
        games = getattr(mafia, "_games", None) if mafia else None
        if isinstance(games, dict):
            for g in games.values():
                try:
                    if not getattr(g, "finished", True) and user_id in getattr(g, "players", {}):
                        return True
                except Exception:  # noqa: BLE001
                    continue
        return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is not None:
            return  # DM에서 사람이 보낸 메시지만
        content = (message.content or "").strip()
        if not content:
            return
        if self._user_busy(message.author.id):
            return  # 게임 진행 중 등 — AI 응답 보류
        if self._get_client() is None:
            return  # 키 미설정 — 조용히 무시
        lock = self._locks.setdefault(message.author.id, asyncio.Lock())
        if lock.locked():
            return  # 같은 유저는 한 번에 하나씩
        async with lock:
            try:
                async with message.channel.typing():
                    answer = await self._ask(message.author, content)
            except discord.HTTPException:
                return
            if answer:
                try:
                    await message.channel.send(answer[:MAX_REPLY_CHARS])
                except discord.HTTPException:
                    pass

    # ── 신고 도구 실행 ────────────────────────────────────────────────
    async def _resolve_reporter(self, author: discord.abc.User):
        """DM 발신자를 길드 멤버로 해석한다(캐시 → fetch 폴백)."""
        guild = self.bot.get_guild(cfg.ALLOWED_GUILD_ID)
        if guild is None:
            return None, None
        member = guild.get_member(author.id)
        if member is None:
            try:
                member = await guild.fetch_member(author.id)
            except discord.HTTPException:
                member = None
        return guild, member

    async def _lookup_member(self, guild: discord.Guild | None, name: str) -> dict:
        raw = (name or "").strip().lower()
        query = extract_plain_name(name or "").lower().strip()
        if guild is None or not (raw or query):
            return {"found": False, "matches": []}

        matches: list[dict] = []
        seen: set[int] = set()
        for m in guild.members:
            if m.bot or m.id in seen:
                continue
            plain = extract_plain_name(m.display_name).lower()
            hay = [plain, (m.display_name or "").lower(), (m.name or "").lower(),
                   (getattr(m, "global_name", None) or "").lower()]
            if (query and any(query == h or query in h for h in hay)) or (raw and any(raw in h for h in hay)):
                seen.add(m.id)
                matches.append({"display_name": m.display_name, "user_id": str(m.id)})
            if len(matches) >= 5:
                break

        if not matches and (name or "").strip():
            try:
                found = await guild.query_members(query=(name or "").strip(), limit=5)
                for m in found:
                    if m.bot:
                        continue
                    matches.append({"display_name": m.display_name, "user_id": str(m.id)})
            except Exception:  # noqa: BLE001
                pass
        return {"found": bool(matches), "matches": matches}

    def _ticket_category(self, guild: discord.Guild):
        ticket_cog = self.bot.get_cog("Ticket")
        if ticket_cog is not None and hasattr(ticket_cog, "_get_ticket_category"):
            return ticket_cog._get_ticket_category(guild, None)
        return None

    def _member_report_channel(self, guild: discord.Guild, member: discord.Member):
        """이 멤버의 이미 열려 있는 신고 티켓 채널을 찾으면 반환(없으면 None)."""
        category = self._ticket_category(guild)
        channels = category.text_channels if category else guild.text_channels
        for ch in channels:
            if ch.name.startswith(REPORT_CHANNEL_PREFIX) and ch.overwrites_for(member).view_channel:
                return ch
        return None

    async def _create_report_channel(self, guild: discord.Guild, member: discord.Member):
        category = self._ticket_category(guild)
        if category is None:
            return None
        base = f"{REPORT_CHANNEL_PREFIX}{member.display_name}".lower().replace(" ", "-")
        name = "".join(c for c in base if c.isalnum() or c in "-_")[:90] or f"{REPORT_CHANNEL_PREFIX}{member.id}"
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            member: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True,
                manage_channels=True, manage_messages=True,
            ),
        }
        return await guild.create_text_channel(
            name=name, category=category, overwrites=overwrites, reason=f"신고 티켓: {member}"
        )

    async def _open_report_ticket(self, reporter, *, needs_details=False, summary="",
                                  reported_display="", reported_user_id="") -> dict:
        if reporter is None:
            return {"ok": False, "error": "신고자를 서버 멤버로 확인할 수 없습니다."}
        guild = reporter.guild

        # 신고자 1명당 신고 티켓 1개 — 이미 열려 있으면 새로 만들지 않는다.
        existing = self._member_report_channel(guild, reporter)
        if existing is not None:
            return {
                "ok": True,
                "already_open": True,
                "channel_id": str(existing.id),
                "channel_mention": existing.mention,
                "note": ("이미 이 유저의 신고 티켓이 열려 있습니다. 새 티켓은 만들지 말고, "
                         "추가로 신고할 내용은 그 채널에서 관리자에게 문의하라고 안내하세요."),
            }

        try:
            channel = await self._create_report_channel(guild, reporter)
        except discord.HTTPException as e:
            return {"ok": False, "error": f"채널 생성 실패: {e}"}
        if channel is None:
            return {"ok": False, "error": "티켓 카테고리를 찾지 못했습니다."}

        embed = discord.Embed(title="🚨 신고 접수", color=0xE74C3C)
        embed.add_field(name="신고자", value=f"{reporter.mention} · `{reporter.id}`", inline=False)

        reported_display = (reported_display or "").strip()
        reported_user_id = (reported_user_id or "").strip()
        if reported_display or reported_user_id:
            if reported_user_id.isdigit():
                target = f"<@{reported_user_id}> · {reported_display or '닉네임 미상'} · `{reported_user_id}`"
            else:
                target = f"{reported_display}  *(서버에서 찾지 못함)*"
            embed.add_field(name="신고 대상", value=target[:1024], inline=False)

        summary = (summary or "").strip()
        if needs_details or not summary:
            embed.add_field(name="신고 내용", value="아직 작성되지 않았습니다. 아래에 직접 적어주세요.", inline=False)
            content = f"{reporter.mention} 어떤 내용으로 신고하시려는지 **여기에 자세히** 말씀해 주세요. 관리자가 확인합니다."
        else:
            embed.add_field(name="신고 내용", value=summary[:1024], inline=False)
            content = f"{reporter.mention} 님의 신고가 접수되었습니다. 관리자가 곧 확인합니다."
        embed.add_field(name="➕ 추가 신고", value="더 신고할 내용이 있으면 이 채널에서 관리자에게 문의해 주세요.", inline=False)
        embed.set_footer(text="ASTRA · 비공개 신고")

        try:
            from .ticket import TicketCloseView
            view = TicketCloseView()
        except Exception:  # noqa: BLE001
            view = None
        try:
            if view is not None:
                await channel.send(content=content, embed=embed, view=view)
            else:
                await channel.send(content=content, embed=embed)
        except discord.HTTPException:
            pass
        return {"ok": True, "already_open": False,
                "channel_id": str(channel.id), "channel_mention": channel.mention}

    # ── 안전 명령 대행(도박 제외) ─────────────────────────────────────
    async def _do_attendance(self, author: discord.abc.User) -> dict:
        point_cog = self.bot.get_cog("Point")
        if point_cog is None or not hasattr(point_cog, "_do_check_in_db"):
            return {"status": "error", "error": "출석 시스템을 사용할 수 없습니다."}
        guild_id = str(cfg.ALLOWED_GUILD_ID)
        user_id = str(author.id)
        today = datetime.now().strftime("%Y-%m-%d")
        result = await asyncio.to_thread(point_cog._do_check_in_db, guild_id, user_id, today)
        if result[0] == "already":
            return {"status": "already"}
        _, continuous_days, total, points_awarded, new_points = result
        dq = self.bot.get_cog("DailyQuest")
        if dq:
            try:
                await dq.record_action(int(guild_id), int(user_id), "attendance")
            except Exception:  # noqa: BLE001
                pass
        return {
            "status": "ok",
            "points_awarded": points_awarded,
            "new_points": new_points,
            "continuous_days": continuous_days,
            "total_days": total + 1,
        }

    async def _do_work(self, author: discord.abc.User) -> dict:
        job_cog = self.bot.get_cog("Job")
        if job_cog is None or not hasattr(job_cog, "perform_work"):
            return {"status": "error", "error": "직업 시스템을 사용할 수 없습니다."}
        res = await job_cog.perform_work(str(cfg.ALLOWED_GUILD_ID), str(author.id))
        status = res.get("status")
        if status == "ok":
            return {
                "status": "ok",
                "earned": res["earned"],
                "job_name": res["job"]["name"],
                "work_count": res["work_count"],
            }
        if status == "cooldown":
            m, s = divmod(int(res["remaining"]), 60)
            return {"status": "cooldown", "minutes": m, "seconds": s}
        if status == "no_job":
            return {"status": "no_job"}
        return {"status": "error", "error": "알 수 없는 결과"}

    async def _do_check_points(self, author: discord.abc.User) -> dict:
        try:
            from .db_repo import get_user_points  # noqa: PLC0415
            points = await asyncio.to_thread(
                get_user_points, str(cfg.ALLOWED_GUILD_ID), str(author.id)
            )
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        return {"ok": True, "points": int(points)}

    async def _do_set_reminder(self, author: discord.abc.User, seconds, message: str) -> dict:
        rem = self.bot.get_cog("Reminder")
        if rem is None or not hasattr(rem, "schedule"):
            return {"ok": False, "error": "리마인더 시스템을 사용할 수 없습니다."}
        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            return {"ok": False, "error": "시간을 이해하지 못했어요."}
        res = await rem.schedule(author.id, message, seconds)
        if not res.get("ok"):
            return {"ok": False, "error": res.get("error", "예약 실패")}
        return {
            "ok": True,
            "fire_unix": int(res["fire_at"].timestamp()),
            "message": res["message"],
        }

    async def _do_claim_dex(self, author: discord.abc.User) -> dict:
        cog = self.bot.get_cog("EcoCatch")
        if cog is None or not hasattr(cog, "perform_dex_reward"):
            return {"status": "error", "error": "채집 시스템을 사용할 수 없습니다."}
        return await cog.perform_dex_reward(str(cfg.ALLOWED_GUILD_ID), str(author.id))

    async def _do_claim_pet(self, author: discord.abc.User) -> dict:
        cog = self.bot.get_cog("EcoPet")
        if cog is None or not hasattr(cog, "perform_gather"):
            return {"status": "error", "error": "펫 시스템을 사용할 수 없습니다."}
        return await cog.perform_gather(str(cfg.ALLOWED_GUILD_ID), str(author.id))

    async def _do_quest_status(self, author: discord.abc.User) -> dict:
        cog = self.bot.get_cog("DailyQuest")
        if cog is None or not hasattr(cog, "status_summary"):
            return {"ok": False, "error": "일일퀘스트 시스템을 사용할 수 없습니다."}
        try:
            return await cog.status_summary(str(cfg.ALLOWED_GUILD_ID), str(author.id))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    async def _do_my_rank(self, author: discord.abc.User) -> dict:
        def _q():
            from .database import get_db_connection  # noqa: PLC0415
            conn = get_db_connection()
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT user_id, points FROM points WHERE guild_id = ? ORDER BY points DESC",
                    (str(cfg.ALLOWED_GUILD_ID),),
                )
                return list(cur.fetchall())
            finally:
                conn.close()
        try:
            rows = await asyncio.to_thread(_q)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        uid = str(author.id)
        rank = None
        mine = 0
        for i, (user_id, points) in enumerate(rows, start=1):
            if str(user_id) == uid:
                rank, mine = i, int(points)
                break
        return {"ok": True, "rank": rank, "total": len(rows), "points": mine}

    async def _exec_tool(self, name: str, args: dict, author, reporter, guild) -> dict:
        try:
            if name == "lookup_member":
                return await self._lookup_member(guild, str(args.get("name", "") or ""))
            if name == "open_report_ticket":
                return await self._open_report_ticket(
                    reporter,
                    needs_details=bool(args.get("needs_details", False)),
                    summary=str(args.get("summary", "") or ""),
                    reported_display=str(args.get("reported_display", "") or ""),
                    reported_user_id=str(args.get("reported_user_id", "") or ""),
                )
            if name == "daily_attendance":
                return await self._do_attendance(author)
            if name == "job_work":
                return await self._do_work(author)
            if name == "check_points":
                return await self._do_check_points(author)
            if name == "set_reminder":
                return await self._do_set_reminder(author, args.get("seconds"), str(args.get("message", "") or ""))
            if name == "claim_dex_reward":
                return await self._do_claim_dex(author)
            if name == "claim_pet_reward":
                return await self._do_claim_pet(author)
            if name == "daily_quest_status":
                return await self._do_quest_status(author)
            if name == "my_rank":
                return await self._do_my_rank(author)
        except Exception as e:  # noqa: BLE001
            print(f"[AIDM] 도구 실행 오류({name}): {e}")
            return {"status": "error", "ok": False, "error": str(e)}
        return {"status": "error", "ok": False, "error": f"알 수 없는 도구: {name}"}

    async def _ask(self, author: discord.abc.User, question: str) -> str | None:
        client = self._get_client()
        if client is None:
            return None

        guild, reporter = await self._resolve_reporter(author)

        hist = self._history[author.id]
        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(hist)
        messages.append({"role": "user", "content": question})

        def _call():
            return client.chat.completions.create(
                model=self._model(),
                messages=messages,
                tools=TOOLS,
                max_tokens=600,
                temperature=0.4,
            )

        final_text = ""
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                resp = await self.bot.loop.run_in_executor(None, _call)
            except Exception as e:  # noqa: BLE001
                print(f"[AIDM] OpenAI 오류: {e}")
                return "지금은 답변할 수 없어요. 잠시 후 다시 시도해 주세요. 🛠️"

            msg = resp.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None)
            if not tool_calls:
                final_text = (msg.content or "").strip()
                break

            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in tool_calls
                ],
            })
            for tc in tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = await self._exec_tool(tc.function.name, args, author, reporter, guild)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, ensure_ascii=False),
                })

        final_text = (final_text or "").strip()
        if not final_text:
            final_text = "처리했어요. ✅"

        # 도구 라운드는 보관하지 않고, 질문/최종답변만 히스토리에 남긴다.
        hist.append({"role": "user", "content": question})
        hist.append({"role": "assistant", "content": final_text})
        return final_text


async def setup(bot: commands.Bot):
    await bot.add_cog(AIDM(bot))
