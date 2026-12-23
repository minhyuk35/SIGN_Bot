from __future__ import annotations

import asyncio
import random
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from uuid import uuid4

import discord
from discord.ext import commands

import ai_players
from . import hardcoded_config as cfg
from .db_repo import add_user_points, credit_points_once, deduct_user_points

# ─── 설정 상수 ───────────────────────────────────────────────────────────────────
try:
    MAFIA_CHANNEL_ID = int(cfg.MAFIA_CHANNEL_ID)
except (ValueError, TypeError, AttributeError):
    MAFIA_CHANNEL_ID = 1516267656196522097

try:
    MAFIA_CATEGORY_ID = int(cfg.MAFIA_CATEGORY_ID)
except (ValueError, TypeError, AttributeError):
    MAFIA_CATEGORY_ID = 1516267401262530630

MAFIA_PANEL_MSG_ID = 1516272172140728342  # 고정 패널 메시지 ID

MIN_PLAYERS = 5
MAX_PLAYERS = 10
MAFIA_MIN_BET = 100
MAFIA_MAX_BET = 50_000
NIGHT_SECONDS = 60
DAY_SECONDS = 90  # 토론 + 투표를 합친 낮 전체 예산
VOTE_SECONDS = 15  # 그중 투표만 진행되는 시간(토론이 다 끝난 뒤 별도 단계)
READ_PAUSE = 6
START_PAUSE = 8
MAX_ROUNDS = 30

NUM_EMOJIS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
ASTRA_FOOTER = "ASTRA · 마피아"

# ─── AI 페르소나 카드 ─────────────────────────────────────────────────────────────
# 게임마다 AI마다 서로 다른 카드를 '겹치지 않게' 배정한다(말투가 겹치면 캐릭터가 안 산다).
# 카드 = 말투(voice)·성격축(trait)·버릇(quirk)·기본 공격성(aggression 1~3)·단타성향(burst)·예시대사(examples).
# ⚠️ 전략(거짓말/커밍아웃)은 카드가 아니라 _decide_ai_claim 이 담당한다 — 카드는 '어떻게 말하나'만.
@dataclass(frozen=True)
class Persona:
    key: str
    trait: str           # 성격 한 축(설명/프롬프트 공용)
    voice: str           # 말투 지시(가장 중요)
    quirk: str           # 행동 버릇
    aggression: int      # 1(관망) ~ 3(공격적) 기본 공격성
    burst: bool          # 감정 격하면 짧게 끊어 여러 줄로 치는 성향
    examples: tuple[str, ...]  # few-shot 예시 대사(말투 시범용)


PERSONAS: list[Persona] = [
    Persona("analyst", "차분한 분석가 — 근거부터 따진다", "존댓말, 또박또박 논리적으로", "발언 순서를 정리해 짚는다", 2, False,
            ("지금까지 나온 얘기 보면 ○○가 앞뒤가 안 맞아요.", "근거 없이 찍는 건 위험하죠.")),
    Persona("gut", "직감형 의심꾼 — 느낌이 먼저다", "반말, 'ㅋㅋ' 섞고 짧게 툭툭", "확 꽂히면 바로 지목", 3, True,
            ("그냥 느낌상 ○○ 수상함 ㅋㅋ", "아 몰라 ○○ 뭔가 쎄해")),
    Persona("quiet", "과묵한 관찰자 — 말을 아낀다", "아주 짧게, 핵심만", "거의 안 말하다 한 방", 1, False,
            ("음… 글쎄.", "난 ○○ 본다.")),
    Persona("follower", "분위기 추종자 — 물타기", "반말, 잘 동조함", "남 의견에 얹는다", 1, False,
            ("나도 그런 거 같음", "다들 ○○ 미는 거면 나도 ㅇㅋ")),
    Persona("pusher", "공격적 추궁러 — 몰아세운다", "반말, 직설적으로 따지듯", "말 바뀐 걸 물고 늘어짐", 3, True,
            ("야 ○○ 너 아까 말 바꿨잖아", "똑바로 말해 누구 의심하는데?")),
    Persona("troll", "장난기 트롤 — 농담으로 흐림", "가볍게 드립, 'ㅋㅋㅋ'", "아무나 막 던짐", 2, True,
            ("ㅋㅋㅋ 다 마피아 같은데?", "○○ 너 마피아 ㅈㅈ해라")),
    Persona("skeptic", "신중한 회의론자 — 단정 안 함", "존댓말, 질문을 많이", "되묻기로 검증", 2, False,
            ("근데 그게 확실한가요?", "아직 단정하긴 이르지 않아요?")),
    Persona("cocky", "허세 자신감형 — 단정적", "반말, 확신에 차서 큰소리", "자기 판단을 밀어붙임", 3, False,
            ("내가 봤을 때 100% ○○임", "내 촉 틀린 적 없어")),
    Persona("chatty", "수다쟁이 — 말이 많다", "반말, 감탄사 많고 길게", "이것저것 다 짚음", 2, True,
            ("아 진짜 아까부터 ○○ 이상했다니까?", "어 근데 ○○은 왜 이렇게 조용해?")),
    Persona("cynic", "냉소형 — 비꼰다", "반말, 시니컬하게", "한숨 쉬듯 받아침", 2, False,
            ("또 시작이네 ㅋ", "그래서 증거는?")),
    Persona("leader", "리더형 — 판을 정리한다", "반말, 차분하게 주도", "투표를 모으려 함", 2, False,
            ("자 정리하자, ○○부터 보자.", "표 ○○으로 모으는 게 맞다고 봄")),
    Persona("timid", "소심한 변명러 — 방어적", "반말, 더듬으며 변명", "자길 향하면 움츠림", 1, True,
            ("아 나 아니야 진짜…", "왜 자꾸 나한테 그래 ㅠ")),
    Persona("conspiracy", "음모론자 — 과한 추리", "반말, 비약하며 흥분", "둘씩 엮어 짝지음", 3, True,
            ("이거 다 짜고 치는 거임", "○○랑 ○○ 둘이 한편이야 분명")),
    Persona("factcheck", "팩트체커 — 기록 집착", "존댓말, 시간·순서를 따짐", "누가 언제 뭐랬는지 들춤", 2, False,
            ("1일차에 ○○이 그렇게 말했었죠.", "발언 순서가 안 맞는데요.")),
    Persona("sly", "능청형 — 시치미", "반말, 능글맞게 회피", "슬쩍 빠져나감", 2, False,
            ("에이 내가 그랬다고~?", "글쎄 난 잘 모르겠는데")),
]


# ─── 직업 정의 ───────────────────────────────────────────────────────────────────
class Role(str, Enum):
    CITIZEN = "citizen"
    POLICE = "police"
    DOCTOR = "doctor"
    SOLDIER = "soldier"
    MEDIUM = "medium"
    REPORTER = "reporter"
    POLITICIAN = "politician"
    MAFIA = "mafia"
    SPY = "spy"
    MADAM = "madam"
    JESTER = "jester"


MAFIA_TEAM = {Role.MAFIA, Role.SPY, Role.MADAM}
TOWN_TEAM = {Role.CITIZEN, Role.POLICE, Role.DOCTOR, Role.SOLDIER, Role.MEDIUM, Role.REPORTER, Role.POLITICIAN}

ROLE_META: dict[Role, tuple[str, str, int]] = {
    Role.CITIZEN:    ("👤 시민",    "특별한 능력은 없습니다. 토론과 투표로 마피아를 찾아내세요.", 0x95A5A6),
    Role.POLICE:     ("🔍 경찰",    "밤마다 한 명을 조사해 마피아인지 확인합니다.", 0x3498DB),
    Role.DOCTOR:     ("🩺 의사",    "밤마다 한 명을 보호합니다. 마피아의 공격을 막을 수 있어요(자신도 가능).", 0x2ECC71),
    Role.SOLDIER:    ("🪖 군인",    "마피아의 공격을 한 번 자동으로 막아냅니다 (방탄 1회).", 0x16A085),
    Role.MEDIUM:     ("🔮 영매",    "매일 밤, 사망한 사람들의 진짜 직업을 알게 됩니다.", 0x8E44AD),
    Role.REPORTER:   ("📰 기자",    "게임 중 한 번, 밤에 한 명을 취재해 다음 아침 그 직업을 전체에 공개합니다.", 0xF39C12),
    Role.POLITICIAN: ("🗳️ 정치인", "낮 투표에서 당신의 표는 2표로 계산됩니다.", 0x2980B9),
    Role.MAFIA:      ("🔪 마피아",  "밤에 동료와 함께 한 명을 지목해 제거합니다.", 0xE74C3C),
    Role.SPY:        ("🕴️ 스파이", "능력은 없지만 마피아 명단을 알며, 경찰 조사에 '시민'으로 위장됩니다.", 0xC0392B),
    Role.MADAM:      ("💋 마담",    "밤에 한 명의 능력을 봉쇄합니다. 경찰 조사에 '시민'으로 위장됩니다.", 0xE84393),
    Role.JESTER:     ("🤡 광대",    "낮 투표로 처형당하면 당신 혼자 승리합니다! 의심을 사세요.", 0xF1C40F),
}

ROLE_TABLE: dict[int, list[Role]] = {
    5:  [Role.MAFIA, Role.DOCTOR, Role.POLICE, Role.CITIZEN, Role.CITIZEN],
    6:  [Role.MAFIA, Role.DOCTOR, Role.POLICE, Role.SOLDIER, Role.CITIZEN, Role.CITIZEN],
    7:  [Role.MAFIA, Role.MADAM, Role.DOCTOR, Role.POLICE, Role.SOLDIER, Role.CITIZEN, Role.CITIZEN],
    8:  [Role.MAFIA, Role.MAFIA, Role.DOCTOR, Role.POLICE, Role.SOLDIER, Role.MEDIUM, Role.CITIZEN, Role.CITIZEN],
    9:  [Role.MAFIA, Role.MAFIA, Role.SPY, Role.DOCTOR, Role.POLICE, Role.SOLDIER, Role.MEDIUM, Role.JESTER, Role.CITIZEN],
    10: [Role.MAFIA, Role.MAFIA, Role.MADAM, Role.DOCTOR, Role.POLICE, Role.SOLDIER, Role.MEDIUM, Role.REPORTER, Role.POLITICIAN, Role.JESTER],
}


def _roles_for(n: int) -> list[Role]:
    if n in ROLE_TABLE:
        return list(ROLE_TABLE[n])
    nmaf = max(1, n // 4)
    roles = [Role.MAFIA] * nmaf + [Role.DOCTOR, Role.POLICE]
    roles += [Role.CITIZEN] * (n - len(roles))
    return roles


# ─── 데이터클래스 ────────────────────────────────────────────────────────────────
@dataclass
class Player:
    user_id: int
    name: str
    member: discord.Member
    role: Role = Role.CITIZEN
    alive: bool = True
    shield: bool = False
    report_used: bool = False
    is_ai: bool = False
    # 경찰 본인의 실제 조사 기록 (대상 이름, 마피아였는지) — AI 경찰이 "조사해보니 ~였다"고
    # 말할 때 매번 같은 사실을 말하도록 서버가 들고 있는 진짜 기록.
    investigations: list[tuple[str, bool]] = field(default_factory=list)
    # AI가 스스로 밝힌(또는 거짓으로 주장한) 직업. 한 번 정해지면 게임 내내 유지해서
    # 발언이 날마다 바뀌지 않게 한다("경찰" / "의사" 등).
    claimed_role: str | None = None
    # 마피아 계열 AI가 거짓 경찰 행세를 할 때 지어낸 조사 결과(대상 이름, 판정 문구).
    # 한 번 지어낸 거짓말은 계속 같은 내용으로 우긴다.
    fabricated_investigations: list[tuple[str, str]] = field(default_factory=list)
    # 이번 게임에서 배정된 페르소나 카드(말투/성격) — 게임이 끝나고 새 Player가 만들어지면 다시 뽑힌다.
    persona: "Persona | None" = None
    # 채팅 반응 도배 방지용 — 이 AI가 마지막으로 실시간 반응을 보낸 시각(time.monotonic()).
    last_reacted_at: float = 0.0
    # 어젯밤 마담에게 능력을 봉쇄당했는지 — "내 정보" 패널에 표시.
    was_blocked_last_night: bool = False
    # 마담 전용: 낮 투표로 실제 마피아를 찍어서 "접선"하기 전까지는 마피아 명단을 모른다.
    # 밤 능력(봉쇄)은 접선 여부와 무관하게 처음부터 쓸 수 있다. 한 번 접선되면 영구적으로 유지.
    madam_contacted: bool = False


@dataclass
class MafiaGame:
    guild_id: int
    host_id: int
    bet: int
    game_id: str
    room_number: int
    players: dict[int, Player] = field(default_factory=dict)
    day: int = 0
    started: bool = False
    finished: bool = False
    last_deaths: list[Player] = field(default_factory=list)
    winner_override: str | None = None
    board: discord.Message | None = None        # temp_channel 내 보드 메시지
    temp_channel: discord.TextChannel | None = None
    temp_role: discord.Role | None = None
    host_dm_msg: discord.Message | None = None
    host_view: "MafiaHostView | None" = None
    # 직전 낮 투표에서 가장 많이 의심받은(최다 득표) 사람 이름 — 다음 낮 토론에서
    # "누가 몰리고 있는지" 맥락으로 AI에게 알려주는 용도(추방 여부와 무관하게 기록).
    last_vote_target_name: str | None = None
    # 모두에게 공개적으로 드러난 직업 (투표로 추방됐거나 기자가 특종으로 공개한 경우).
    # AI가 이미 다 아는 사실을 다시 "비밀"인 것처럼 말하지 않게 하는 용도.
    public_reveals: list[tuple[str, str]] = field(default_factory=list)
    # 최근 채팅 로그("이름: 내용") — AI가 실시간 대화에 반응할 때 맥락으로 사용.
    chat_log: list[str] = field(default_factory=list)
    # 낮 토론(투표창이 열려 있는) 시간에만 실시간 채팅 반응을 트리거한다.
    day_phase_active: bool = False
    # 채팅 반응 도배 방지용 — 게임 전체 기준 마지막 반응 시각.
    last_reaction_at: float = 0.0
    # 같은 사람이 연달아 보내는 단타 메시지를 한 번에 묶어서 처리하기 위한 디바운스용 — 가장 최근 메시지 ID.
    last_message_id: int | None = None
    # 누가 마지막으로 이름이 불려서 지목됐는지 — 이름을 다시 안 불러도 그 사람한테 묻는 후속 질문을
    # 같은 대상에게 묻는 것으로 이어서 인식하기 위함.
    last_addressed_ai_id: int | None = None
    last_addressed_at: float = 0.0
    # 핑퐁(둘이서만 계속 서로 호명하며 주고받기) 감지용 — 직전 "지목 반응"이 일어난 두 명의 쌍과 연속 횟수.
    ping_pong_pair: frozenset | None = None
    ping_pong_count: int = 0
    # 채팅에서 감지한 자칭 직업("나 경찰이야" 등) — 이름 -> 직업. 사람·AI 모두 포함해 클레임 충돌 판정에 쓴다.
    chat_claims: dict[str, str] = field(default_factory=dict)
    # 밤 행동을 "DM"이 아니라 채널의 공용 [🌙 행동하기] 버튼 + ephemeral 응답으로 처리하기 위한 상태.
    # user_id -> (제목, 설명, 선택지) — 버튼을 눌렀을 때 이 사람에게 보여줄 ephemeral 내용.
    pending_night_options: dict[int, tuple[str, str, "list[Player]"]] = field(default_factory=dict)
    # user_id -> 그 사람이 ephemeral 선택을 마치면 결과(선택한 user_id)를 채워주는 Future.
    pending_night_actions: dict[int, "asyncio.Future"] = field(default_factory=dict)

    def player_list(self) -> list[Player]:
        return list(self.players.values())

    def alive_players(self) -> list[Player]:
        return [p for p in self.players.values() if p.alive]


# ─── 임베드 빌더 (standalone) ─────────────────────────────────────────────────────
def _build_host_dm_embed(game: MafiaGame) -> discord.Embed:
    roster = "\n".join(f"`{i+1:>2}` {p.name}" for i, p in enumerate(game.player_list())) or "없음"
    embed = discord.Embed(title=f"🎭 마피아 {game.room_number}번방 — 방장 제어판", color=0x9B59B6)
    if game.temp_channel:
        embed.add_field(name="채널", value=game.temp_channel.mention, inline=True)
    embed.add_field(name="베팅", value=f"{game.bet:,} P", inline=True)
    embed.add_field(name="인원", value=f"{len(game.players)} / 최소 {MIN_PLAYERS}", inline=True)
    embed.add_field(name="🧑‍🚀 참가자", value=roster, inline=False)
    embed.set_footer(text=ASTRA_FOOTER)
    return embed


# ─── Views ───────────────────────────────────────────────────────────────────────

class MafiaBetModal(discord.ui.Modal, title="마피아 방 생성"):
    bet_input = discord.ui.TextInput(
        label="1인당 베팅 포인트",
        placeholder="예) 1000",
        min_length=1,
        max_length=6,
    )

    def __init__(self, cog: "Mafia"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.bet_input.value.replace(",", "").replace(" ", "")
        if not raw.isdigit():
            await interaction.response.send_message("숫자만 입력해주세요.", ephemeral=True)
            return
        bet = int(raw)
        if not (MAFIA_MIN_BET <= bet <= MAFIA_MAX_BET):
            await interaction.response.send_message(
                f"베팅은 **{MAFIA_MIN_BET:,}** ~ **{MAFIA_MAX_BET:,}** 포인트 사이여야 합니다.",
                ephemeral=True,
            )
            return
        await self.cog._create_room(interaction, bet)


class MafiaPanelView(discord.ui.View):
    """패널 채널에 상주하는 메인 뷰 — 방 생성 / 참가 / 도움말."""

    def __init__(self, cog: "Mafia"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="방 생성", emoji="🏠",
        style=discord.ButtonStyle.primary,
        custom_id="mafia:panel:create",
    )
    async def create_room(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.send_modal(MafiaBetModal(self.cog))

    @discord.ui.button(
        label="참가", emoji="🎭",
        style=discord.ButtonStyle.success,
        custom_id="mafia:panel:join",
    )
    async def join_room(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not interaction.guild:
            return
        rooms = [
            g for g in self.cog._guild_active_games(interaction.guild.id)
            if not g.started
        ]
        if not rooms:
            await interaction.response.send_message(
                "현재 참가 가능한 방이 없습니다. **[🏠 방 생성]** 으로 새 방을 만들어보세요!", ephemeral=True
            )
            return
        if len(rooms) == 1:
            await self.cog._handle_join(interaction, rooms[0])
            return
        view = MafiaRoomSelectView(self.cog, rooms, interaction.guild)
        await interaction.response.send_message("참가할 방을 선택하세요:", view=view, ephemeral=True)

    @discord.ui.button(
        label="도움말", emoji="❓",
        style=discord.ButtonStyle.secondary,
        custom_id="mafia:panel:help",
    )
    async def help_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        embed = discord.Embed(title="🎭 ASTRA 마피아 — 도움말", color=0x9B59B6)
        embed.add_field(
            name="🎮 진행 순서",
            value=(
                f"1. **[🏠 방 생성]** → 베팅 입력 → 전용 채널 생성\n"
                f"2. 다른 사람들이 **[🎭 참가]** 로 합류\n"
                f"3. 방장이 DM의 **[▶️ 게임 시작]** 을 누르면 시작\n"
                f"4. 직업은 채널의 **[📋 내 정보]** 버튼으로, 밤 행동은 **[🌙 행동하기]** 버튼으로 — 게임 진행은 전부 채널 안에서!\n"
                f"최소 **{MIN_PLAYERS}명** · 최대 **{MAX_PLAYERS}명**"
            ),
            inline=False,
        )
        embed.add_field(
            name="👥 직업",
            value=(
                "🔪 마피아 — 밤마다 시민 제거\n"
                "🩺 의사 — 밤마다 한 명 보호\n"
                "🔍 경찰 — 밤마다 한 명 조사\n"
                "🪖 군인 — 마피아 공격 1회 방어\n"
                "🔮 영매 — 사망자 직업 파악\n"
                "📰 기자 — 1회 직업 전체 공개\n"
                "🗳️ 정치인 — 투표 2표\n"
                "🕴️ 스파이 — 마피아 편, 시민으로 위장\n"
                "💋 마담 — 밤에 능력 봉쇄\n"
                "🤡 광대 — 처형당하면 단독 승리"
            ),
            inline=False,
        )
        embed.add_field(
            name="🏆 승리 조건",
            value=(
                "🛡️ 마피아 전멸 → 시민 승리\n"
                "🔪 마피아 수 ≥ 시민 수 → 마피아 승리\n"
                "🤡 광대가 처형 → 광대 단독 승리"
            ),
            inline=False,
        )
        embed.add_field(
            name="💰 베팅",
            value=f"{MAFIA_MIN_BET:,} ~ {MAFIA_MAX_BET:,} P / 명\n승리 진영이 팟 전체를 균등 분배",
            inline=False,
        )
        embed.add_field(
            name="🤖 AI 추가",
            value="방장 DM 제어판에서 인원이 부족할 때 AI를 채울 수 있어요. (베팅은 그 방의 베팅액과 동일)",
            inline=False,
        )
        embed.set_footer(text=ASTRA_FOOTER)
        try:
            await interaction.user.send(embed=embed)
            await interaction.response.send_message("📬 DM으로 도움말을 보내드렸습니다!", ephemeral=True)
        except (discord.Forbidden, discord.HTTPException):
            await interaction.response.send_message(
                "DM을 보낼 수 없습니다. **다이렉트 메시지 허용**을 켜주세요.", ephemeral=True
            )


class MafiaRoomSelect(discord.ui.Select):
    def __init__(self, cog: "Mafia", rooms: list[MafiaGame], guild: discord.Guild):
        self.cog = cog
        options = []
        for g in rooms:
            host = guild.get_member(g.host_id)
            host_name = host.display_name if host else "알 수 없음"
            options.append(discord.SelectOption(
                label=f"{g.room_number}번방 — {len(g.players)}명",
                value=g.game_id,
                description=f"방장: {host_name[:20]} | 베팅 {g.bet:,}P",
                emoji="🏠",
            ))
        super().__init__(placeholder="방을 선택하세요", options=options[:25])

    async def callback(self, interaction: discord.Interaction):
        game = self.cog._games.get(self.values[0])
        if not game or game.started or game.finished:
            await interaction.response.send_message("해당 방은 더 이상 참가할 수 없습니다.", ephemeral=True)
            return
        await self.cog._handle_join(interaction, game)


class MafiaRoomSelectView(discord.ui.View):
    def __init__(self, cog: "Mafia", rooms: list[MafiaGame], guild: discord.Guild):
        super().__init__(timeout=60)
        self.add_item(MafiaRoomSelect(cog, rooms, guild))


class MafiaAiAddModal(discord.ui.Modal, title="AI 추가"):
    count_input = discord.ui.TextInput(
        label="추가할 AI 인원 수",
        placeholder="예) 4",
        min_length=1,
        max_length=2,
    )

    def __init__(self, cog: "Mafia", game: MafiaGame):
        super().__init__()
        self.cog = cog
        self.game = game

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.count_input.value.strip()
        if not raw.isdigit() or int(raw) <= 0:
            await interaction.response.send_message("1 이상의 숫자를 입력해주세요.", ephemeral=True)
            return
        await self.cog._handle_ai_add(interaction, self.game, int(raw))


class MafiaHostView(discord.ui.View):
    """방장 DM 전용 제어판."""

    def __init__(self, cog: "Mafia", game: MafiaGame):
        super().__init__(timeout=None)
        self.cog = cog
        self.game = game

    @discord.ui.button(label="게임 시작", emoji="▶️", style=discord.ButtonStyle.primary)
    async def start(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.game.host_id:
            await interaction.response.send_message("방장만 가능합니다.", ephemeral=True)
            return
        await self.cog._handle_host_start(interaction, self.game)

    @discord.ui.button(label="AI 추가", emoji="🤖", style=discord.ButtonStyle.secondary)
    async def add_ai(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.game.host_id:
            await interaction.response.send_message("방장만 가능합니다.", ephemeral=True)
            return
        if self.game.started or self.game.finished:
            await interaction.response.send_message("이미 시작/종료된 게임입니다.", ephemeral=True)
            return
        await interaction.response.send_modal(MafiaAiAddModal(self.cog, self.game))

    @discord.ui.button(label="게임 취소", emoji="✖️", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.game.host_id:
            await interaction.response.send_message("방장만 가능합니다.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await self.cog._cancel_game(self.game, "방장이 게임을 취소했습니다.")
        try:
            await interaction.followup.send("게임이 취소되었습니다.", ephemeral=True)
        except discord.HTTPException:
            pass


class MafiaRestartView(discord.ui.View):
    """게임 종료 후 방장 DM으로 보내는 '다시 시작 / 종료' 선택지."""

    def __init__(self, cog: "Mafia", game: MafiaGame):
        super().__init__(timeout=60)
        self.cog = cog
        self.game = game
        self.choice: str | None = None

    async def _guard(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.game.host_id:
            await interaction.response.send_message("방장만 가능합니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="다시 시작", emoji="🔁", style=discord.ButtonStyle.primary)
    async def restart(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not await self._guard(interaction):
            return
        self.choice = "restart"
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send("같은 멤버로 다시 시작합니다! 🔁", ephemeral=True)
        self.stop()

    @discord.ui.button(label="종료", emoji="✅", style=discord.ButtonStyle.secondary)
    async def end(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not await self._guard(interaction):
            return
        self.choice = "end"
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send("방을 종료합니다.", ephemeral=True)
        self.stop()

    async def on_timeout(self):
        self.choice = "end"


class MafiaInfoButton(discord.ui.Button):
    """누구에게나 보이는 버튼이지만, 누른 사람 본인의 정보만 ephemeral로 알려준다."""

    def __init__(self, cog: "Mafia", game: MafiaGame):
        super().__init__(label="내 정보", emoji="📋", style=discord.ButtonStyle.secondary)
        self.cog = cog
        self.game = game

    async def callback(self, interaction: discord.Interaction):
        player = self.game.players.get(interaction.user.id)
        if not player:
            await interaction.response.send_message("이 방의 참가자만 사용할 수 있습니다.", ephemeral=True)
            return
        embed = self.cog._build_my_info_embed(self.game, player)
        await interaction.response.send_message(embed=embed, ephemeral=True)


class MafiaInfoView(discord.ui.View):
    """게시판 메시지에 "내 정보" 버튼만 달아주는 가벼운 뷰."""

    def __init__(self, cog: "Mafia", game: MafiaGame, timeout: float | None = None):
        super().__init__(timeout=timeout)
        self.add_item(MafiaInfoButton(cog, game))


class MafiaNightActionButton(discord.ui.Button):
    """모두에게 똑같이 보이는 공용 버튼 — 눌러야 비로소 본인 역할에 맞는 행동(있다면)이 ephemeral로 뜬다.
    이렇게 해야 채팅창에서 "이 메시지는 OOO 전용"이라고 직업이 공개되는 일이 없다."""

    def __init__(self, cog: "Mafia", game: MafiaGame):
        super().__init__(label="행동하기", emoji="🌙", style=discord.ButtonStyle.primary)
        self.cog = cog
        self.game = game

    async def callback(self, interaction: discord.Interaction):
        await self.cog._handle_night_action_click(interaction, self.game)


class MafiaNightActionView(discord.ui.View):
    def __init__(self, cog: "Mafia", game: MafiaGame, timeout: float):
        super().__init__(timeout=timeout)
        self.add_item(MafiaNightActionButton(cog, game))
        self.add_item(MafiaInfoButton(cog, game))


class MafiaNightTargetSelect(discord.ui.Select):
    def __init__(self, game: MafiaGame, options: list[Player]):
        self.game = game
        select_options = [
            discord.SelectOption(label=f"{i + 1}. {opt.name}"[:100], value=str(opt.user_id))
            for i, opt in enumerate(options)
        ]
        super().__init__(placeholder="대상을 선택하세요", options=select_options)

    async def callback(self, interaction: discord.Interaction):
        target_id = int(self.values[0])
        target = self.game.players.get(target_id)
        fut = self.game.pending_night_actions.get(interaction.user.id)
        if fut and not fut.done():
            fut.set_result(target_id)
        for item in self.view.children:
            item.disabled = True
        await interaction.response.edit_message(
            content=f"✅ **{target.name if target else '?'}** 선택 완료. (본인에게만 보입니다)", view=self.view
        )


class MafiaNightTargetView(discord.ui.View):
    def __init__(self, game: MafiaGame, options: list[Player], timeout: float):
        super().__init__(timeout=timeout)
        self.add_item(MafiaNightTargetSelect(game, options))


class MafiaVoteButton(discord.ui.Button):
    def __init__(self, target: Player, idx: int):
        super().__init__(label=f"{idx + 1}. {target.name}"[:80], style=discord.ButtonStyle.secondary)
        self.target_id = target.user_id

    async def callback(self, interaction: discord.Interaction):
        view: MafiaVoteView = self.view  # type: ignore[assignment]
        voter = view.game.players.get(interaction.user.id)
        if not voter or not voter.alive:
            await interaction.response.send_message("생존한 참가자만 투표할 수 있습니다.", ephemeral=True)
            return
        view.votes[interaction.user.id] = self.target_id
        target = view.game.players.get(self.target_id)
        await interaction.response.send_message(
            f"🗳️ **{target.name if target else '?'}** 에게 투표했습니다. (변경하려면 다시 선택)", ephemeral=True
        )


class MafiaVoteView(discord.ui.View):
    def __init__(self, game: MafiaGame, options: list[Player], timeout: float = DAY_SECONDS):
        super().__init__(timeout=timeout)
        self.game = game
        self.votes: dict[int, int] = {}
        for i, p in enumerate(options):
            self.add_item(MafiaVoteButton(p, i))


# ─── Cog ────────────────────────────────────────────────────────────────────────

class Mafia(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._games: dict[str, MafiaGame] = {}       # game_id → MafiaGame
        self._room_nums: dict[int, set[int]] = {}     # guild_id → 사용 중인 방 번호
        self._panel_msg: discord.Message | None = None

    async def cog_load(self):
        asyncio.create_task(self._init_panel())

    # ── 패널 초기화 / 갱신 ─────────────────────────────────────────────────────
    async def _init_panel(self):
        await self.bot.wait_until_ready()
        channel = self.bot.get_channel(MAFIA_CHANNEL_ID)
        if not isinstance(channel, discord.TextChannel):
            return
        # 고정 메시지 ID로 직접 fetch — 새 메시지를 보내지 않음
        try:
            msg = await channel.fetch_message(MAFIA_PANEL_MSG_ID)
            self._panel_msg = msg
            await msg.edit(embed=self._build_panel_embed(), view=MafiaPanelView(self))
        except discord.NotFound:
            print(f"[Mafia] 패널 메시지({MAFIA_PANEL_MSG_ID})를 찾을 수 없습니다. MAFIA_PANEL_MSG_ID를 확인하세요.")
        except discord.HTTPException as e:
            print(f"[Mafia] 패널 메시지 편집 실패: {e}")

    def _build_panel_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="🎭 ASTRA 마피아 게임",
            description=(
                "친구들과 마피아 게임을 즐겨보세요!\n"
                "**[🏠 방 생성]** — 새 게임 방을 만듭니다\n"
                "**[🎭 참가]** — 모집 중인 방에 합류합니다\n"
                "**[❓ 도움말]** — 게임 방법을 확인합니다"
            ),
            color=0x9B59B6,
        )
        all_games = sorted(self._games.values(), key=lambda g: g.room_number)
        if all_games:
            lines = []
            for g in all_games:
                ch = g.temp_channel.mention if g.temp_channel else f"`마피아-{g.room_number}번방`"
                if g.finished:
                    lines.append(f"✅ **{g.room_number}번방** {ch} — 종료됨")
                elif g.started:
                    lines.append(
                        f"🎮 **{g.room_number}번방** {ch} — {g.day}일차 진행 중 · {len(g.alive_players())}명 생존"
                    )
                else:
                    lines.append(
                        f"🏠 **{g.room_number}번방** {ch} — 모집 중 · {len(g.players)}/{MAX_PLAYERS}명 · {g.bet:,}P"
                    )
            embed.add_field(name="📋 현재 게임", value="\n".join(lines), inline=False)
        else:
            embed.add_field(name="📋 현재 게임", value="진행 중인 게임이 없습니다.", inline=False)
        embed.set_footer(text=ASTRA_FOOTER)
        return embed

    async def _refresh_panel(self):
        if not self._panel_msg:
            return
        try:
            await self._panel_msg.edit(embed=self._build_panel_embed())
        except discord.HTTPException:
            pass

    # ── 방 번호 관리 ──────────────────────────────────────────────────────────────
    def _next_room(self, guild_id: int) -> int:
        used = self._room_nums.setdefault(guild_id, set())
        n = 1
        while n in used:
            n += 1
        used.add(n)
        return n

    def _free_room(self, guild_id: int, n: int):
        self._room_nums.get(guild_id, set()).discard(n)

    def _guild_active_games(self, guild_id: int) -> list[MafiaGame]:
        return [g for g in self._games.values() if g.guild_id == guild_id and not g.finished]

    # ── 방 생성 ───────────────────────────────────────────────────────────────────
    async def _create_room(self, interaction: discord.Interaction, bet: int):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        host = interaction.user

        # 중복 방장 확인
        if any(g.host_id == host.id for g in self._guild_active_games(guild.id)):
            await interaction.followup.send("이미 방을 열었습니다. 먼저 취소하거나 종료해주세요.", ephemeral=True)
            return

        # DM 가능 확인
        try:
            dm_test = await host.send("🎭 마피아 방을 생성하고 있습니다...")
        except (discord.Forbidden, discord.HTTPException):
            await interaction.followup.send(
                "DM을 받을 수 없어 방을 만들 수 없습니다. **다이렉트 메시지 허용**을 켜고 다시 시도하세요.",
                ephemeral=True,
            )
            return

        # 포인트 차감
        ok, remaining = await asyncio.to_thread(deduct_user_points, str(guild.id), str(host.id), bet)
        if not ok:
            await dm_test.delete()
            await interaction.followup.send(
                f"포인트가 부족합니다! 현재 **{remaining:,}** P (필요 **{bet:,}** P)", ephemeral=True
            )
            return

        # 방 번호 배정
        n = self._next_room(guild.id)

        # 임시 역할 생성
        try:
            temp_role = await guild.create_role(name=f"🎭 마피아 {n}번방")
        except discord.HTTPException:
            self._free_room(guild.id, n)
            await asyncio.to_thread(add_user_points, str(guild.id), str(host.id), bet)
            await dm_test.delete()
            await interaction.followup.send("역할 생성에 실패했습니다. 봇 권한을 확인해주세요.", ephemeral=True)
            return

        # 전용 채널 생성 (everyone: 보기만 가능, 참가자: 보내기 가능)
        category = self.bot.get_channel(MAFIA_CATEGORY_ID)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=True, send_messages=False),
            temp_role: discord.PermissionOverwrite(view_channel=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        try:
            temp_ch = await guild.create_text_channel(
                f"마피아-{n}번방",
                category=category if isinstance(category, discord.CategoryChannel) else None,
                overwrites=overwrites,
            )
        except discord.HTTPException:
            await temp_role.delete()
            self._free_room(guild.id, n)
            await asyncio.to_thread(add_user_points, str(guild.id), str(host.id), bet)
            await dm_test.delete()
            await interaction.followup.send("채널 생성에 실패했습니다. 봇 권한을 확인해주세요.", ephemeral=True)
            return

        # 호스트 역할 부여
        try:
            await host.add_roles(temp_role)
        except discord.HTTPException:
            pass

        game_id = uuid4().hex
        game = MafiaGame(
            guild_id=guild.id,
            host_id=host.id,
            bet=bet,
            game_id=game_id,
            room_number=n,
            temp_channel=temp_ch,
            temp_role=temp_role,
        )
        game.players[host.id] = Player(user_id=host.id, name=host.display_name, member=host)
        self._games[game_id] = game

        # 전용 채널에 대기 보드 전송
        try:
            game.board = await temp_ch.send(embed=self._build_waiting_embed(game))
        except discord.HTTPException:
            pass

        # 방장 DM 제어 패널 (DM 테스트 메시지를 패널로 교체)
        host_view = MafiaHostView(self, game)
        game.host_view = host_view
        try:
            await dm_test.edit(content=None, embed=_build_host_dm_embed(game))
            # 뷰는 edit으로 추가 불가 (content 있어야 함) — 삭제 후 재전송
            await dm_test.delete()
        except discord.HTTPException:
            pass
        try:
            game.host_dm_msg = await host.send(embed=_build_host_dm_embed(game), view=host_view)
        except (discord.Forbidden, discord.HTTPException):
            pass

        await self._refresh_panel()
        await interaction.followup.send(
            f"**{n}번방** 생성 완료! {temp_ch.mention}\n방장 DM에서 게임을 시작하거나 취소할 수 있습니다.",
            ephemeral=True,
        )

    def _build_waiting_embed(self, game: MafiaGame) -> discord.Embed:
        roster = "\n".join(f"`{i+1:>2}` {p.name}" for i, p in enumerate(game.player_list())) or "없음"
        pot = game.bet * len(game.players)
        embed = discord.Embed(
            title=f"🎭 마피아 {game.room_number}번방 — 대기 중",
            description=(
                f"**베팅**: {game.bet:,} P / 명  |  **팟**: {pot:,} P\n"
                f"**인원**: {len(game.players)} / 최소 {MIN_PLAYERS} · 최대 {MAX_PLAYERS}명\n\n"
                f"패널 채널의 **[🎭 참가]** 버튼으로 합류하세요!\n"
                f"방장이 DM의 **[▶️ 게임 시작]** 을 누르면 시작됩니다."
            ),
            color=0x9B59B6,
        )
        embed.add_field(name=f"🧑‍🚀 참가자 ({len(game.players)}/{MAX_PLAYERS})", value=roster, inline=False)
        embed.set_footer(text=ASTRA_FOOTER)
        return embed

    # ── 참가 처리 ─────────────────────────────────────────────────────────────────
    async def _register_participant(
        self, game: MafiaGame, member: discord.Member, *, is_ai: bool = False, require_dm: bool = True
    ) -> tuple[str, int]:
        """베팅 차감 → DM 시도 → 명단 등록까지 처리하는 공통 로직.

        반환: (status, remaining) — status는 "ok" | "ok_no_dm" | "insufficient" | "no_dm" | "full".
        remaining은 status == "insufficient" 일 때만 의미 있는 값(현재 잔액).
        """
        ok, remaining = await asyncio.to_thread(deduct_user_points, str(game.guild_id), str(member.id), game.bet)
        if not ok:
            return "insufficient", remaining

        # 디스코드는 봇 계정끼리 DM을 막는다 — 봇이면 시도조차 하지 않는다 (괜히 실패 로그/표시만 남음).
        dm_failed = False
        if not member.bot:
            try:
                await member.send(embed=discord.Embed(
                    title="🎭 마피아 참가 완료!",
                    description=(
                        f"**{game.room_number}번방** 참가! 베팅 **{game.bet:,}** P 차감.\n"
                        f"게임이 시작되면 전용 채널에서 **[📋 내 정보]** 버튼으로 직업을 확인하세요.\n"
                        f"전용 채널: {game.temp_channel.mention if game.temp_channel else '준비 중'}"
                    ),
                    color=0x22D3EE,
                ))
            except (discord.Forbidden, discord.HTTPException):
                dm_failed = True
                if require_dm:
                    await asyncio.to_thread(add_user_points, str(game.guild_id), str(member.id), game.bet)
                    return "no_dm", 0

        # 이미 꽉 찼는지 재확인 (동시 참가 방어)
        if len(game.players) >= MAX_PLAYERS or game.started:
            await asyncio.to_thread(add_user_points, str(game.guild_id), str(member.id), game.bet)
            return "full", 0

        name = f"🤖 {member.display_name}" if is_ai else member.display_name
        game.players[member.id] = Player(user_id=member.id, name=name, member=member, is_ai=is_ai)

        if game.temp_role:
            try:
                await member.add_roles(game.temp_role)
            except discord.HTTPException:
                pass

        if is_ai and game.temp_channel:
            asyncio.create_task(ai_players.notify_ai_joined(member.id, game.temp_channel.id))

        return ("ok_no_dm" if dm_failed else "ok"), 0

    async def _handle_join(self, interaction: discord.Interaction, game: MafiaGame):
        if game.started or game.finished:
            await interaction.response.send_message("이미 시작/종료된 게임입니다.", ephemeral=True)
            return
        if interaction.user.id in game.players:
            await interaction.response.send_message("이미 참가 중입니다.", ephemeral=True)
            return
        if len(game.players) >= MAX_PLAYERS:
            await interaction.response.send_message(f"정원({MAX_PLAYERS}명)이 가득 찼습니다.", ephemeral=True)
            return
        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message("서버 멤버만 참가할 수 있습니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        status, remaining = await self._register_participant(game, member, is_ai=False, require_dm=True)
        if status == "insufficient":
            await interaction.followup.send(
                f"포인트가 부족합니다! 현재 **{remaining:,}** P (필요 **{game.bet:,}** P)", ephemeral=True
            )
            return
        if status == "no_dm":
            await interaction.followup.send(
                "DM을 받을 수 없어 참가할 수 없습니다. **다이렉트 메시지 허용**을 켜고 다시 시도하세요.",
                ephemeral=True,
            )
            return
        if status == "full":
            await interaction.followup.send("방이 가득 찼거나 게임이 시작되었습니다.", ephemeral=True)
            return

        # 대기 보드 + 패널 + 방장 DM 갱신
        await self._update_waiting_board(game)
        await self._refresh_panel()
        await self._refresh_host_dm(game)

        ch_mention = game.temp_channel.mention if game.temp_channel else ""
        await interaction.followup.send(
            f"**{game.room_number}번방** 참가 완료! 🎭 {ch_mention}", ephemeral=True
        )

    # ── AI 추가 (방장 DM 제어판) ─────────────────────────────────────────────────────
    async def _handle_ai_add(self, interaction: discord.Interaction, game: MafiaGame, count: int):
        if game.started or game.finished:
            await interaction.response.send_message("이미 시작/종료된 게임입니다.", ephemeral=True)
            return

        pool_ids = cfg.split_ids(cfg.MAFIA_AI_BOT_IDS)
        if not pool_ids:
            await interaction.response.send_message(
                "등록된 AI 봇이 없습니다. (hardcoded_config.py의 MAFIA_AI_BOT_IDS 설정 필요)", ephemeral=True
            )
            return

        guild = self.bot.get_guild(game.guild_id)
        if guild is None:
            await interaction.response.send_message("서버를 찾을 수 없습니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        slots_left = MAX_PLAYERS - len(game.players)
        if slots_left <= 0:
            await interaction.followup.send(f"정원({MAX_PLAYERS}명)이 가득 찼습니다.", ephemeral=True)
            return
        requested = min(count, slots_left)

        busy_ids = {
            p.user_id
            for g in self._guild_active_games(guild.id)
            for p in g.player_list()
            if g.game_id != game.game_id
        }

        added: list[str] = []
        skipped: list[str] = []
        for ai_id in pool_ids:
            if len(added) >= requested:
                break
            if ai_id in game.players or ai_id in busy_ids:
                continue
            member = guild.get_member(ai_id)
            if member is None:
                skipped.append(f"`{ai_id}`(서버에 없음)")
                continue

            status, remaining = await self._register_participant(game, member, is_ai=True, require_dm=False)
            if status == "insufficient":
                skipped.append(f"{member.display_name}(포인트 부족, 현재 {remaining:,}P)")
                continue
            if status == "full":
                break
            added.append(member.display_name + ("" if status == "ok" else "(DM 실패)"))

        if added:
            await self._update_waiting_board(game)
            await self._refresh_panel()
            await self._refresh_host_dm(game)

        lines = [f"요청 **{count}명** 중 **{len(added)}명** 추가됨."]
        if added:
            lines.append("✅ " + ", ".join(added))
        if skipped:
            lines.append("⚠️ 제외: " + ", ".join(skipped))
        if requested < count:
            lines.append(f"(정원 제한으로 최대 {requested}명까지만 시도했습니다.)")

        await interaction.followup.send("\n".join(lines), ephemeral=True)

    async def _update_waiting_board(self, game: MafiaGame):
        if not game.board:
            return
        try:
            await game.board.edit(embed=self._build_waiting_embed(game))
        except discord.HTTPException:
            pass

    async def _refresh_host_dm(self, game: MafiaGame):
        if not game.host_dm_msg:
            return
        try:
            await game.host_dm_msg.edit(embed=_build_host_dm_embed(game))
        except discord.HTTPException:
            pass

    # ── 게임 시작 ─────────────────────────────────────────────────────────────────
    async def _handle_host_start(self, interaction: discord.Interaction, game: MafiaGame):
        if game.started:
            await interaction.response.send_message("이미 시작되었습니다.", ephemeral=True)
            return
        if len(game.players) < MIN_PLAYERS:
            await interaction.response.send_message(
                f"최소 {MIN_PLAYERS}명이 필요합니다. (현재 {len(game.players)}명)", ephemeral=True
            )
            return
        await interaction.response.send_message("게임을 시작합니다! 🎬", ephemeral=True)
        await self._begin_game(game)

    async def _begin_game(self, game: MafiaGame):
        if game.started:
            return
        game.started = True
        if game.host_view:
            game.host_view.stop()

        self._assign_roles(game)

        try:
            if game.host_dm_msg:
                await game.host_dm_msg.edit(
                    embed=discord.Embed(
                        title=f"🎭 마피아 {game.room_number}번방 — 게임 시작!",
                        description="게임이 진행 중입니다.",
                        color=0x2ECC71,
                    ),
                    view=None,
                )
        except discord.HTTPException:
            pass

        await self._refresh_panel()
        asyncio.create_task(self._run_game(game))

    # ── 취소 ─────────────────────────────────────────────────────────────────────
    async def _cancel_game(self, game: MafiaGame, reason: str):
        if game.finished:
            return
        game.finished = True

        if game.host_view:
            game.host_view.stop()

        await self._refund_all(game)

        # 방장 DM 패널 비활성화
        try:
            if game.host_dm_msg:
                await game.host_dm_msg.edit(
                    embed=discord.Embed(
                        title=f"🎭 마피아 {game.room_number}번방 — 취소됨",
                        description=f"{reason}\n베팅이 전원 환불되었습니다.",
                        color=0x95A5A6,
                    ),
                    view=None,
                )
        except discord.HTTPException:
            pass

        # 전용 채널에 취소 안내 후 삭제
        if game.temp_channel:
            try:
                await game.temp_channel.send(embed=discord.Embed(
                    title="❌ 게임 취소",
                    description=f"{reason}\n베팅이 전원 환불되었습니다. 채널이 곧 삭제됩니다.",
                    color=0x95A5A6,
                ))
            except discord.HTTPException:
                pass
            await asyncio.sleep(5)

        await self._cleanup_game(game)
        self._games.pop(game.game_id, None)
        await self._refresh_panel()

    # ── 정리 헬퍼 ────────────────────────────────────────────────────────────────
    async def _cleanup_game(self, game: MafiaGame):
        """전용 채널·임시 역할 삭제 + 방 번호 반납."""
        if game.temp_channel:
            try:
                await game.temp_channel.delete()
            except Exception:
                pass
            game.temp_channel = None
        if game.temp_role:
            try:
                await game.temp_role.delete()
            except Exception:
                pass
            game.temp_role = None
        self._free_room(game.guild_id, game.room_number)

    async def _refund_all(self, game: MafiaGame):
        for p in game.player_list():
            await asyncio.to_thread(add_user_points, str(game.guild_id), str(p.user_id), game.bet)

    # ── 직업 배정 / DM ──────────────────────────────────────────────────────────
    def _assign_roles(self, game: MafiaGame):
        players = game.player_list()
        random.shuffle(players)
        roles = _roles_for(len(players))
        random.shuffle(roles)
        for player, role in zip(players, roles):
            player.role = role
            player.shield = role == Role.SOLDIER
        # 페르소나 카드는 AI마다 '겹치지 않게' 배정한다(부족하면 중복 허용).
        ai_list = [p for p in players if p.is_ai]
        if ai_list:
            cards = (random.sample(PERSONAS, k=len(ai_list)) if len(ai_list) <= len(PERSONAS)
                     else [random.choice(PERSONAS) for _ in ai_list])
            for p, card in zip(ai_list, cards):
                p.persona = card

    # ── 메인 루프 ────────────────────────────────────────────────────────────────
    async def _run_game(self, game: MafiaGame):
        winner: str | None = None
        try:
            await self._set_board(game, discord.Embed(
                title="🎬 게임 시작!",
                description=(
                    f"승무원 **{len(game.players)}명** — **[📋 내 정보]** 버튼으로 직업을 확인하세요.\n"
                    f"잠시 후 첫 번째 밤이 시작됩니다."
                ),
                color=0x22D3EE,
            ), MafiaInfoView(self, game))
            await asyncio.sleep(START_PAUSE)

            for _ in range(MAX_ROUNDS):
                await self._night_phase(game)
                winner = game.winner_override or self._check_win(game)
                if winner:
                    break
                await self._day_phase(game)
                winner = game.winner_override or self._check_win(game)
                if winner:
                    break
        except Exception as e:
            print(f"[Mafia] 게임 오류 ({game.game_id}): {e}")
        await self._end_game(game, winner)

    def _check_win(self, game: MafiaGame) -> str | None:
        alive = game.alive_players()
        maf = sum(1 for p in alive if p.role in MAFIA_TEAM)
        others = len(alive) - maf
        if maf == 0:
            return "town"
        if maf >= others:
            return "mafia"
        return None

    def _first_alive(self, game: MafiaGame, role: Role) -> Player | None:
        return next((p for p in game.player_list() if p.alive and p.role == role), None)

    # ── 밤 ───────────────────────────────────────────────────────────────────────
    async def _set_chat_enabled(self, game: MafiaGame, enabled: bool) -> None:
        """밤에는 채팅을 막고, 낮 토론이 시작되면 다시 풀어준다 (메인 봇은 영향 없음 — 별도 권한 부여됨)."""
        if not game.temp_channel or not game.temp_role:
            return
        try:
            await game.temp_channel.set_permissions(
                game.temp_role, view_channel=True, send_messages=enabled, reason="마피아 밤/낮 채팅 전환"
            )
        except discord.HTTPException:
            pass

    async def _night_phase(self, game: MafiaGame):
        game.day += 1
        for p in game.player_list():
            p.was_blocked_last_night = False

        await self._set_chat_enabled(game, False)
        night_view = MafiaNightActionView(self, game, timeout=NIGHT_SECONDS)
        night_end_ts = self._deadline_ts(NIGHT_SECONDS)
        await self._set_board(game, discord.Embed(
            title=f"🌌 {game.day}일차 · 밤",
            description=(
                "정거장에 어둠이 깔립니다. 모두 눈을 감으세요. (채팅 잠금)\n"
                "특별한 능력이 있다면 아래 **[🌙 행동하기]** 버튼을 눌러 조용히 행동하세요.\n"
                "*(능력이 없어도 눌러보면 알려드려요. 본인에게만 보입니다.)*\n\n"
                f"🌙 행동 마감 — <t:{night_end_ts}:R>"
            ),
            color=0x2C3E50,
        ), night_view)
        night_msg = game.board

        block_p, kill_p, heal_p, invest_p, report_p = await asyncio.gather(
            self._choose_block(game),
            self._choose_kill(game),
            self._choose_heal(game),
            self._choose_investigate(game),
            self._choose_report(game),
        )

        # 밤 행동 시간이 끝났으니 [🌙 행동하기] 버튼을 없애서, 늦게 누르면 "상호작용 실패"가
        # 뜨는 대신 버튼 자체가 사라지게 한다.
        if night_msg:
            try:
                await night_msg.edit(view=None)
            except discord.HTTPException:
                pass

        blocked_id = block_p.user_id if block_p else None
        if blocked_id:
            blocked_player = game.players.get(blocked_id)
            if blocked_player:
                blocked_player.was_blocked_last_night = True

        # 경찰 조사 결과 — DM 대신 "내 정보" 패널에서 본인이 확인한다(아래에서 기록만 남김).
        police = self._first_alive(game, Role.POLICE)
        if police and police.user_id != blocked_id and invest_p:
            is_mafia = invest_p.role == Role.MAFIA
            police.investigations.append((invest_p.name, is_mafia))

        # 기자 취재
        report_reveal: Player | None = None
        reporter = self._first_alive(game, Role.REPORTER)
        if reporter and report_p and reporter.user_id != blocked_id and not reporter.report_used:
            reporter.report_used = True
            report_reveal = report_p
            game.public_reveals.append((report_reveal.name, ROLE_META[report_reveal.role][0]))

        # 의사 치료
        healed_id: int | None = None
        doctor = self._first_alive(game, Role.DOCTOR)
        if doctor and heal_p and doctor.user_id != blocked_id:
            healed_id = heal_p.user_id

        # 마피아 공격 처리
        deaths: list[Player] = []
        if kill_p and kill_p.alive and kill_p.role not in MAFIA_TEAM:
            if kill_p.user_id == healed_id:
                pass  # 의사가 살림
            elif kill_p.role == Role.SOLDIER and kill_p.shield:
                kill_p.shield = False  # 방탄 소진
            else:
                kill_p.alive = False
                deaths.append(kill_p)
        game.last_deaths = deaths

        # 아침 보드
        if deaths:
            names = ", ".join(f"**{d.name}**" for d in deaths)
            desc = f"🌅 간밤에 {names} 님이 사망했습니다."
            color = 0xE67E22
        else:
            desc = "🌅 평화로운 밤이었습니다. 아무도 죽지 않았어요."
            color = 0xF1C40F
        if report_reveal:
            rl = ROLE_META[report_reveal.role][0]
            desc += f"\n\n📰 **특종!** 기자의 취재로 **{report_reveal.name}** 님의 정체가 공개됐습니다: **{rl}**"
        await self._set_board(
            game,
            discord.Embed(title=f"🌅 {game.day}일차 · 아침", description=desc, color=color),
            MafiaInfoView(self, game),
        )
        await asyncio.sleep(READ_PAUSE)

    async def _choose_kill(self, game: MafiaGame) -> Player | None:
        mafias = [p for p in game.alive_players() if p.role == Role.MAFIA]
        targets = [p for p in game.alive_players() if p.role not in MAFIA_TEAM]
        if not mafias or not targets:
            return None
        picks = await asyncio.gather(*[
            self._collect_choice(game, m, targets, "🔪 마피아 — 제거 대상", "오늘 밤 제거할 대상을 고르세요.", 0xE74C3C)
            for m in mafias
        ])
        chosen = [p for p in picks if p]
        if not chosen:
            return random.choice(targets)
        counts: dict[int, int] = {}
        for p in chosen:
            counts[p.user_id] = counts.get(p.user_id, 0) + 1
        top = max(counts.values())
        cand = [uid for uid, c in counts.items() if c == top]
        return game.players[random.choice(cand)]

    async def _choose_heal(self, game: MafiaGame) -> Player | None:
        doctor = self._first_alive(game, Role.DOCTOR)
        if not doctor:
            return None
        return await self._collect_choice(
            game, doctor, game.alive_players(), "🩺 의사 — 보호 대상", "오늘 밤 보호할 대상을 고르세요 (자신 가능).", 0x2ECC71
        )

    async def _choose_investigate(self, game: MafiaGame) -> Player | None:
        police = self._first_alive(game, Role.POLICE)
        if not police:
            return None
        opts = [p for p in game.alive_players() if p.user_id != police.user_id]
        return await self._collect_choice(
            game, police, opts, "🔍 경찰 — 조사 대상", "마피아인지 조사할 대상을 고르세요.", 0x3498DB
        )

    async def _choose_block(self, game: MafiaGame) -> Player | None:
        madam = self._first_alive(game, Role.MADAM)
        if not madam:
            return None
        opts = [p for p in game.alive_players() if p.user_id != madam.user_id]
        return await self._collect_choice(
            game, madam, opts, "💋 마담 — 봉쇄 대상", "오늘 밤 능력을 봉쇄할 대상을 고르세요.", 0xE84393
        )

    async def _choose_report(self, game: MafiaGame) -> Player | None:
        reporter = self._first_alive(game, Role.REPORTER)
        if not reporter or reporter.report_used:
            return None
        opts = [p for p in game.alive_players() if p.user_id != reporter.user_id]
        return await self._collect_choice(
            game, reporter, opts, "📰 기자 — 취재 대상 (1회)", "정체를 공개할 대상을 고르세요.", 0xF39C12
        )

    def _build_my_info_embed(self, game: MafiaGame, player: Player) -> discord.Embed:
        """DM 대신 채널의 [📋 내 정보] 버튼으로 본인만 보는 ephemeral 정보 패널."""
        label, desc, color = ROLE_META[player.role]
        embed = discord.Embed(title=f"📋 내 정보 — {label}", description=desc, color=color)
        embed.add_field(name="상태", value="생존" if player.alive else "💀 사망", inline=True)

        if player.role == Role.MAFIA:
            mates = [p.name for p in game.player_list() if p.role in MAFIA_TEAM and p.user_id != player.user_id]
            embed.add_field(name="🔪 같은 편(마피아)", value=", ".join(mates) if mates else "없음(단독)", inline=False)
        elif player.role == Role.SPY:
            mates = [p.name for p in game.player_list() if p.role in (Role.MAFIA, Role.MADAM)]
            embed.add_field(name="🕴️ 마피아 명단", value=", ".join(mates) if mates else "없음", inline=False)
        elif player.role == Role.MADAM:
            if player.madam_contacted:
                mates = [p.name for p in game.player_list() if p.role in MAFIA_TEAM and p.user_id != player.user_id]
                embed.add_field(name="🔪 같은 편(마피아) — 접선 완료", value=", ".join(mates) if mates else "없음", inline=False)
            else:
                embed.add_field(
                    name="🤫 접선 안 됨",
                    value="아직 마피아와 접선되지 않았습니다. **낮 투표로 실제 마피아를 찍으면** 접선되어 명단을 알 수 있어요.",
                    inline=False,
                )

        if player.role == Role.POLICE:
            if player.investigations:
                lines = "\n".join(f"{n} → {'🔴 마피아' if m else '🟢 시민'}" for n, m in player.investigations)
                embed.add_field(name="🔍 조사 기록", value=lines, inline=False)
            else:
                embed.add_field(name="🔍 조사 기록", value="아직 없음", inline=False)

        if player.role == Role.REPORTER:
            embed.add_field(
                name="📰 취재", value="이미 사용함" if player.report_used else "아직 안 씀 (1회 가능)", inline=False
            )

        if player.role == Role.MEDIUM:
            dead = [p for p in game.player_list() if not p.alive]
            if dead:
                lines = "\n".join(f"{ROLE_META[p.role][0]} — {p.name}" for p in dead)
                embed.add_field(name="🔮 부검 결과 (사망자 직업)", value=lines, inline=False)

        if player.was_blocked_last_night:
            embed.add_field(name="🚫 알림", value="어젯밤 마담에게 능력을 봉쇄당했습니다.", inline=False)

        embed.set_footer(text=f"{ASTRA_FOOTER} · 본인에게만 보입니다")
        return embed

    async def _handle_night_action_click(self, interaction: discord.Interaction, game: MafiaGame) -> None:
        player = game.players.get(interaction.user.id)
        if not player:
            await interaction.response.send_message("이 방의 참가자만 사용할 수 있습니다.", ephemeral=True)
            return
        if not player.alive:
            await interaction.response.send_message("생존한 참가자만 행동할 수 있습니다.", ephemeral=True)
            return
        pending = game.pending_night_options.get(player.user_id)
        if not pending:
            await interaction.response.send_message(
                "오늘 밤 당신에게는 특별한 행동이 없습니다. 푹 쉬세요. 😴", ephemeral=True
            )
            return
        title, desc, options = pending
        embed = discord.Embed(title=title, description=desc, color=0x2C3E50)
        embed.set_footer(text=f"{ASTRA_FOOTER} · 본인에게만 보입니다")
        view = MafiaNightTargetView(game, options, timeout=NIGHT_SECONDS)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    async def _collect_choice(
        self, game: MafiaGame, actor: Player, options: list[Player], title: str, desc: str, color: int
    ) -> Player | None:
        if not options:
            return None
        if actor.is_ai:
            # AI는 채널 버튼을 직접 누를 수 없으니(다른 계정의 컴포넌트는 클릭 불가) 서버 쪽에서 바로 무작위 처리.
            return random.choice(options)
        if not actor.alive:
            return None

        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        game.pending_night_actions[actor.user_id] = fut
        game.pending_night_options[actor.user_id] = (
            title, f"{desc}\n\n*{NIGHT_SECONDS}초 안에 선택하세요.*", options,
        )
        try:
            target_id = await asyncio.wait_for(fut, timeout=NIGHT_SECONDS)
        except asyncio.TimeoutError:
            target_id = None
        finally:
            game.pending_night_actions.pop(actor.user_id, None)
            game.pending_night_options.pop(actor.user_id, None)

        if target_id is None:
            return None
        return next((o for o in options if o.user_id == target_id), None)

    # ── 낮 투표 ──────────────────────────────────────────────────────────────────
    async def _day_phase(self, game: MafiaGame):
        alive = game.alive_players()
        if len(alive) <= 1:
            return

        await self._set_chat_enabled(game, True)

        # 1) 토론 단계 — 투표 버튼 없이 자유롭게 대화만 한다.
        discuss_seconds = max(10, DAY_SECONDS - VOTE_SECONDS)
        discuss_end_ts = self._deadline_ts(discuss_seconds)
        roster = "\n".join(f"`{i+1:>2}` {p.name}" for i, p in enumerate(alive))
        discuss_embed = discord.Embed(
            title="💬 자유 토론",
            description=(
                "마피아로 의심되는 사람을 찾아 이야기해보세요!\n"
                f"🗳️ 투표 시작 — <t:{discuss_end_ts}:R>\n\n"
                f"{roster}"
            ),
            color=0x5865F2,
        )
        for p in alive:
            if p.is_ai:
                asyncio.create_task(self._ai_discuss(game, p, alive))

        mentions = " ".join(p.member.mention for p in alive if not p.member.bot)
        ping = f"{mentions}\n지금부터 자유롭게 대화하면서 마피아를 찾아보세요!" if mentions else None
        game.day_phase_active = True
        # 투표 10초 전 경고(낮 토론이 충분히 길 때만).
        warn_task = asyncio.create_task(
            self._phase_warn(game, discuss_seconds - 10, "⏳ **10초 후 투표가 시작됩니다!** 의심 대상을 정리하세요.")
        )
        await self._set_board(game, discuss_embed, MafiaInfoView(self, game), content=ping)
        await asyncio.sleep(discuss_seconds)
        game.day_phase_active = False
        warn_task.cancel()

        # 2) 투표 단계 — 토론에서 나온 내용을 검토해서 짧게(VOTE_SECONDS) 투표한다.
        lines = "\n".join(f"`{i+1:>2}` {p.name}" for i, p in enumerate(alive))
        vote_end_ts = self._deadline_ts(VOTE_SECONDS)
        vote_embed = discord.Embed(
            title="🚨 긴급 투표",
            description=(
                "마피아로 의심되는 승무원에게 투표하세요!\n"
                f"⏰ 마감 — <t:{vote_end_ts}:R>\n\n"
                f"{lines}\n\n*생존자만 집계 · 🗳️정치인 2표 · 동점이면 추방 없음*"
            ),
            color=0x9B59B6,
        )
        view = MafiaVoteView(game, alive, timeout=VOTE_SECONDS)
        # AI는 다른 계정의 버튼을 직접 누를 수 없으므로(디스코드 API 제약),
        # 투표 단계가 열리면 방금까지의 토론 내용을 검토해서 서버 쪽에서 대신 투표를 등록해준다.
        for p in alive:
            if p.is_ai:
                asyncio.create_task(self._ai_cast_vote(game, view, p, alive))
        await self._set_board(game, vote_embed, view)
        await view.wait()

        pol = self._first_alive(game, Role.POLITICIAN)
        pol_id = pol.user_id if pol else None
        counts: dict[int, int] = {}
        for voter_id, target_id in view.votes.items():
            voter = game.players.get(voter_id)
            if not voter or not voter.alive:
                continue
            counts[target_id] = counts.get(target_id, 0) + (2 if voter_id == pol_id else 1)

            # 마담 접선: 아직 접선 전인 마담이 낮 투표로 실제 마피아를 찍으면 그 순간 접선되어
            # 그 이후로 영구적으로 마피아 명단을 알게 된다.
            if voter.role == Role.MADAM and not voter.madam_contacted:
                target = game.players.get(target_id)
                if target and target.role == Role.MAFIA:
                    voter.madam_contacted = True

        if counts:
            top_uid = max(counts, key=counts.get)
            game.last_vote_target_name = game.players[top_uid].name

        if not counts:
            await self._set_board(game, discord.Embed(
                title="🗳️ 투표 종료", description="표가 모이지 않아 추방이 없습니다.", color=0x95A5A6
            ))
            await asyncio.sleep(READ_PAUSE)
            return

        top = max(counts.values())
        cand = [uid for uid, c in counts.items() if c == top]
        if len(cand) != 1:
            await self._set_board(game, discord.Embed(
                title="🗳️ 투표 종료", description="동점으로 추방이 부결되었습니다.", color=0x95A5A6
            ))
            await asyncio.sleep(READ_PAUSE)
            return

        victim = game.players[cand[0]]
        victim.alive = False
        label = ROLE_META[victim.role][0]
        game.public_reveals.append((victim.name, label))
        if victim.role == Role.JESTER:
            game.winner_override = "jester"
            await self._set_board(game, discord.Embed(
                title="🤡 에어록 추방 — 광대의 승리!",
                description=f"**{victim.name}** 님이 추방됐습니다.\n정체는… **{label}**!\n**광대 단독 승리!**",
                color=0xF1C40F,
            ))
            await asyncio.sleep(4)
            return
        await self._set_board(game, discord.Embed(
            title="⚖️ 에어록 추방",
            description=f"**{victim.name}** 님이 추방됐습니다.\n정체는… **{label}** 였습니다!",
            color=0xC0392B,
        ))
        await asyncio.sleep(READ_PAUSE)

    async def _ai_cast_vote(self, game: MafiaGame, view: "MafiaVoteView", actor: Player, alive: list[Player]) -> None:
        # 토론은 이미 끝난 뒤(투표 단계 진입) 호출되므로, 살짝만 흩어서 그동안의 대화 전체를
        # 다시 검토하고 바로 투표를 정한다. 투표 단계 자체가 VOTE_SECONDS(짧음)라 오래 끌면 안 된다.
        await asyncio.sleep(random.uniform(0.5, min(4, VOTE_SECONDS - 3)))
        if view.is_finished():
            return
        targets = [o for o in alive if o.user_id != actor.user_id]
        if not targets:
            return

        self._decide_ai_claim(game, actor, alive)
        base = self._ai_context_line(game, actor, alive)
        transcript = self._recent_transcript(game, actor, alive, limit=40) or "(아직 대화 없음)"
        options = [f"{i + 1}. {t.name.replace('🤖 ', '')}" for i, t in enumerate(targets)]
        context = (
            f"{base} 방금까지의 토론 내용을 다시 검토하세요(이미 죽거나 추방된 사람은 후보에 없습니다):\n{transcript}\n\n"
            "검증되지 않은 주장(특히 혼자만의 '내가 경찰이다')만으로 휩쓸려 몰표를 주지 말고, "
            "실제로 가장 말이 안 맞거나 의심 근거가 분명한 사람을 고르세요."
        )

        idx = await ai_players.generate_vote_choice(actor.user_id, context, options)
        if view.is_finished():
            return
        target = targets[idx] if idx is not None else random.choice(targets)

        view.votes[actor.user_id] = target.user_id
        # 누가 누구에게 투표했는지는 사람과 동일하게 비공개로 두고, "투표를 마쳤다"는 사실만 본인 계정으로 알려준다.
        if game.temp_channel:
            asyncio.create_task(ai_players.announce_vote_cast(actor.user_id, game.temp_channel.id))

    def _decide_ai_claim(self, game: MafiaGame, actor: Player, alive: list[Player]) -> None:
        """경찰/의사가 몰리면 정체를 밝히고, 마피아 계열이면 거짓 직업을 지어내 결정한다.
        한 번 정한 클레임은 actor에 저장해 게임 내내 같은 내용을 유지한다(말 바뀜 방지)."""
        if actor.claimed_role:
            return
        suspected_self = game.last_vote_target_name == actor.name

        if actor.role == Role.POLICE:
            vouch_target = any(
                name == game.last_vote_target_name and not is_mafia
                for name, is_mafia in actor.investigations
            )
            if suspected_self or vouch_target:
                actor.claimed_role = "경찰"
            return

        if actor.role == Role.DOCTOR:
            if suspected_self:
                actor.claimed_role = "의사"
            return

        if actor.role in MAFIA_TEAM:
            if suspected_self or random.random() < 0.35:
                actor.claimed_role = random.choice(["경찰", "의사"])
                if actor.claimed_role == "경찰":
                    # 마담이 아직 접선 전이면 누가 마피아인지 몰라서 동료를 피해 고발하지 못한다.
                    knows_mates = actor.role != Role.MADAM or actor.madam_contacted
                    candidates = [
                        p for p in alive if p.user_id != actor.user_id
                        and (not knows_mates or p.role not in MAFIA_TEAM)
                    ]
                    if candidates:
                        target = random.choice(candidates)
                        verdict = "마피아" if random.random() < 0.7 else "마피아가 아님"
                        actor.fabricated_investigations.append((target.name, verdict))

    # ── 페르소나 / 강약 / 클레임 보드 헬퍼 ──────────────────────────────────────────
    @staticmethod
    def _deadline_ts(seconds: int) -> int:
        """디스코드 상대 타임스탬프(<t:UNIX:R>)용 — 지금부터 seconds 뒤의 유닉스 시각(클라이언트가 실시간 카운트다운)."""
        return int(time.time()) + max(0, seconds)

    async def _phase_warn(self, game: MafiaGame, delay: float, text: str) -> None:
        """delay초 뒤 낮 토론이 아직 진행 중이면 채널에 경고를 보낸다(예: '10초 후 투표 시작')."""
        try:
            await asyncio.sleep(max(0.0, delay))
        except asyncio.CancelledError:
            return
        if game.finished or not game.day_phase_active or not game.temp_channel:
            return
        try:
            await game.temp_channel.send(text)
        except discord.HTTPException:
            pass

    def _recent_transcript(self, game: MafiaGame, actor: Player, alive: list[Player], limit: int = 25) -> str:
        """최근 대화 — 이미 죽거나 추방된 사람의 옛 발언은 빼고(죽은 사람 물고 늘어지기 방지),
        본인 발언은 '(나)'로 표시한다."""
        alive_names = {p.name.replace("🤖 ", "") for p in alive}
        self_name = actor.name.replace("🤖 ", "")
        out: list[str] = []
        for ln in game.chat_log[-limit:]:
            spk = ln.split(": ", 1)[0] if ": " in ln else ""
            if spk and spk not in alive_names:
                continue
            out.append(f"(나) {ln}" if ln.startswith(f"{self_name}: ") else ln)
        return "\n".join(out)

    def _persona_block(self, actor: Player) -> str:
        """이 AI에게만 부여되는 캐릭터(말투/성격) 시스템 블록. ai_players 의 persona_prompt 로 전달."""
        p = actor.persona
        if not p:
            return ""
        ex = " / ".join(p.examples)
        block = (
            f"[당신의 캐릭터] 말투: {p.voice}. 성격: {p.trait}. 버릇: {p.quirk}. "
            f"이런 말투입니다(예시 — 그대로 베끼지 말고 말투·톤만 참고): {ex}. "
            "이 캐릭터의 말투와 성격을 게임 내내 일관되게 유지하세요."
        )
        if p.burst:
            block += " 감정이 격해지면 한 문장을 짧게 끊어 여러 줄로 톡톡 치듯 말해도 됩니다."
        return block

    def _intensity_hint(self, game: MafiaGame, actor: Player) -> str:
        """강약조절 — 본인이 몰리거나 지목당하거나 강한 증거가 있으면 세게, 무관하면 약하게."""
        base = actor.persona.aggression if actor.persona else 2
        boost = 0
        if game.last_vote_target_name == actor.name:
            boost += 2  # 어제 가장 몰린 게 본인
        if game.last_addressed_ai_id == actor.user_id:
            boost += 1  # 방금 직접 지목당함
        if actor.role == Role.POLICE and actor.investigations:
            boost += 1  # 강한 증거 보유
        level = base + boost
        if level >= 4:
            return " 지금은 강하게 나갈 타이밍 — 적극적으로 따지고 몰아붙이세요."
        if level <= 1:
            return " 지금은 굳이 나설 상황은 아님 — 짧게 관망하거나 동조 정도만 하세요."
        return ""

    # 채팅 자칭 직업 감지 — 1인칭+직업 또는 직업+단정 어미일 때만(질문 "경찰 누구야"는 제외).
    _CLAIM_ROLE_WORDS = ("경찰", "의사")

    def _detect_self_claim(self, content: str) -> str | None:
        for word in self._CLAIM_ROLE_WORDS:
            if word not in content:
                continue
            if re.search(rf"{word}\s*(아니|아님|아냐)", content):
                continue  # "나 경찰 아니야" 같은 부정문은 자처가 아님
            if (re.search(rf"(내가|제가|나는|난|전|나)\s*{word}", content)
                    or re.search(rf"{word}\s*(이야|이에요|예요|입니다|인데|임|이고|이라고|이라니까|함)", content)):
                return word
        return None

    def _claims_board(self, game: MafiaGame) -> dict[str, str]:
        """이름 -> 자처 직업. 생존자 한정으로 AI 확정 클레임(claimed_role) + 채팅 자칭(chat_claims) 통합.
        (죽은 사람의 옛 자칭이 남아 유령 충돌을 만드는 걸 막는다.)"""
        alive_names = {p.name.replace("🤖 ", "") for p in game.alive_players()}
        board = {n: r for n, r in game.chat_claims.items() if n in alive_names}
        for p in game.alive_players():
            if p.claimed_role:
                board[p.name.replace("🤖 ", "")] = p.claimed_role
        return board

    def _claim_rival(self, game: MafiaGame, role_word: str, exclude_id: int | None) -> Player | None:
        """role_word 직업을 (진짜든 자처든) 들고 있는 다른 생존 AI — 클레임 충돌 심문 대상."""
        return next(
            (p for p in game.alive_players()
             if p.is_ai and p.user_id != exclude_id
             and (p.claimed_role == role_word or ROLE_META[p.role][0].endswith(role_word))),
            None,
        )

    def _ai_context_line(self, game: MafiaGame, actor: Player, alive: list[Player]) -> str:
        """AI 발언 생성에 필요한 게임 상황(역할/클레임/의심/공개정보/추리보드/충돌)을 한 덩이로 묶는다.
        말투·성격은 여기 넣지 않는다(그건 _persona_block 으로 시스템에 따로 주입)."""
        label = ROLE_META[actor.role][0]
        others = ", ".join(p.name.replace("🤖 ", "") for p in alive if p.user_id != actor.user_id) or "없음"
        dead_line = ""
        if game.last_deaths:
            dead_line = f" 간밤에 {', '.join(d.name.replace('🤖 ', '') for d in game.last_deaths)} 님이 사망했습니다."
        mate_line = ""
        if actor.role in (Role.MAFIA, Role.SPY):
            mates = [p.name.replace("🤖 ", "") for p in alive if p.role in MAFIA_TEAM and p.user_id != actor.user_id]
            mate_line = f" 당신과 같은 편(마피아)은 {', '.join(mates) if mates else '없음'}입니다."
        elif actor.role == Role.MADAM:
            if actor.madam_contacted:
                mates = [p.name.replace("🤖 ", "") for p in alive if p.role in MAFIA_TEAM and p.user_id != actor.user_id]
                mate_line = f" 당신과 같은 편(마피아, 접선 완료)은 {', '.join(mates) if mates else '없음'}입니다."
            else:
                mate_line = (
                    " 당신은 마피아와 한편이지만 아직 접선되지 않아 누가 마피아인지 모릅니다. "
                    "낮 투표에서 실제 마피아를 찍으면 접선됩니다(아직은 모르니 그냥 의심되는 사람에게 투표하면 됩니다)."
                )

        police_demand = (
            " 누가 '누구 조사했어/조사 결과 뭐야'라고 물으면 절대 회피하지 말고 구체적인 이름과 판정을 바로 답하세요."
        )
        claim_line = ""
        if actor.role in MAFIA_TEAM and actor.claimed_role:
            fab = ""
            if actor.fabricated_investigations:
                fab_text = ", ".join(f"{n}→{v}" for n, v in actor.fabricated_investigations)
                fab = f" 당신은 전에 '{fab_text}'라고 조사 결과를 지어내 주장했으니 같은 내용으로 계속 우기세요."
            claim_line = f" 당신은 거짓으로 자신이 {actor.claimed_role}라고 주장하고 있습니다.{fab}"
            if actor.claimed_role == "경찰":
                claim_line += police_demand
        elif actor.role == Role.POLICE and actor.investigations:
            inv_text = ", ".join(f"{n}→{'마피아' if m else '시민'}" for n, m in actor.investigations)
            if actor.claimed_role:
                claim_line = (
                    f" 당신은 실제 경찰이고 이미 정체를 밝혔습니다. 실제 조사 기록: {inv_text}. "
                    f"이 사실을 바탕으로 말하세요.{police_demand}"
                )
            else:
                claim_line = f" 당신은 실제 경찰입니다(아직 비공개). 조사 기록: {inv_text}. 보통은 숨기되, 필요하면 밝혀도 됩니다."
        elif actor.role == Role.DOCTOR:
            claim_line = (
                " 당신은 실제 의사이고 이미 정체를 밝혔습니다."
                if actor.claimed_role
                else " 당신은 실제 의사입니다. 보통 숨기지만, 자신이 몰리면 밝혀서 변호해도 됩니다."
            )

        suspicion_line = (
            f" 어제 가장 의심받은 사람은 {game.last_vote_target_name.replace('🤖 ', '')}입니다."
            if game.last_vote_target_name else ""
        )
        reveal_line = ""
        if game.public_reveals:
            reveal_text = ", ".join(f"{n}({r})" for n, r in game.public_reveals)
            reveal_line = f" 이미 모두에게 공개된 정체: {reveal_text}."

        self_name = actor.name.replace("🤖 ", "")  # 채팅엔 디스코드가 발신자 이름을 이미 보여주니 본문엔 안 적게 함

        # 추리 보드 — 지금까지 나온 직업 주장(사람·AI 모두) + 같은 직업 중복(충돌) 감지
        board = self._claims_board(game)
        board_others = {n: r for n, r in board.items() if n != self_name}
        board_line = ""
        if board_others:
            board_line = " 지금까지 나온 직업 주장: " + ", ".join(f"{n}({r})" for n, r in board_others.items()) + "."
        seen: set[str] = set()
        dup: set[str] = set()
        for r in board.values():
            if r in seen:
                dup.add(r)
            seen.add(r)
        conflict_line = ""
        if dup:
            conflict_line = (
                f" 같은 직업({', '.join(sorted(dup))})을 두 명 이상이 주장 중입니다 — 둘 다 진짜일 순 없으니, "
                "그 직업을 자처한 사람에게 누구를 조사/보호했고 결과가 뭐였는지 구체적으로 캐물어 모순을 짚으세요."
            )

        own_recent = [
            line.split(": ", 1)[1] for line in game.chat_log
            if line.startswith(f"{self_name}: ") and ": " in line
        ][-3:]
        repeat_line = (
            f" 당신이 방금 했던 말: {' / '.join(own_recent)}. 같은 말을 또 반복하지 말고 새로운 내용으로 말하세요."
            if own_recent else ""
        )

        return (
            f"당신의 닉네임은 {self_name}, 정체는 {label}입니다.{mate_line}{claim_line}"
            f"{suspicion_line}{reveal_line}{board_line}{conflict_line}{repeat_line} "
            f"{game.day}일차입니다. 생존자: {others}.{dead_line}"
        )

    def _own_last_line(self, game: MafiaGame, actor: Player, count: int = 3) -> str:
        """이 배우가 최근에 한 말 최대 count개를 묶어서 반환 — 반복 감지용 비교 대상."""
        self_name = actor.name.replace("🤖 ", "")
        found: list[str] = []
        for line in reversed(game.chat_log):
            if line.startswith(f"{self_name}: "):
                found.append(line.split(": ", 1)[1])
                if len(found) >= count:
                    break
        return " / ".join(reversed(found))

    async def _ai_discuss(self, game: MafiaGame, actor: Player, alive: list[Player]) -> None:
        """낮 토론 시간에 AI 플레이어가 OpenAI로 만든 한 마디를 본인 계정으로 채팅에 남긴다."""
        if not game.temp_channel:
            return
        await asyncio.sleep(random.uniform(1, 8))
        if game.finished:
            return

        self._decide_ai_claim(game, actor, alive)
        base = self._ai_context_line(game, actor, alive)
        context = (
            f"{base} 낮 토론 시간입니다. 이 상황에 어울리는 발언을 한국어로 짧게 한마디 하세요."
            f"{self._intensity_hint(game, actor)}"
        )
        await ai_players.generate_day_comment(
            actor.user_id, game.temp_channel.id, context,
            avoid_text=self._own_last_line(game, actor),
            persona_prompt=self._persona_block(actor),
        )

    # ── 실시간 채팅 반응 ─────────────────────────────────────────────────────────────
    def _game_for_channel(self, channel_id: int) -> MafiaGame | None:
        for g in self._games.values():
            if g.temp_channel and g.temp_channel.id == channel_id and not g.finished:
                return g
        return None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild or (self.bot.user and message.author.id == self.bot.user.id):
            return
        game = self._game_for_channel(message.channel.id)
        if game is None or not game.started:
            return
        await self._handle_chat_message(game, message)

    def _mentioned_ai(self, game: MafiaGame, content: str, exclude_id: int | None) -> Player | None:
        """본문에 다른 생존 AI의 이름이 등장하면 그 AI를 반환한다(직접 호명 감지)."""
        lowered = content.lower()
        for p in game.alive_players():
            if not p.is_ai or p.user_id == exclude_id:
                continue
            clean = p.name.replace("🤖 ", "").strip().lower()
            if clean and clean in lowered:
                return p
        return None

    # "경찰 있으면 조사 결과 말해봐"처럼 이름 없이 직업으로만 부르는 경우 — 실제 그 직업이거나
    # 그 직업을 자처(claimed_role)한 AI를 찾아 반응하게 한다.
    _ROLE_CALLOUT_WORDS: dict[str, Role] = {"경찰": Role.POLICE, "의사": Role.DOCTOR}

    def _role_called_ai(self, game: MafiaGame, content: str, exclude_id: int | None) -> Player | None:
        for word, role in self._ROLE_CALLOUT_WORDS.items():
            if word not in content:
                continue
            candidate = next(
                (
                    p for p in game.alive_players()
                    if p.is_ai and p.user_id != exclude_id and (p.role == role or p.claimed_role == word)
                ),
                None,
            )
            if candidate:
                return candidate
        return None

    async def _handle_chat_message(self, game: MafiaGame, message: discord.Message) -> None:
        speaker = game.players.get(message.author.id)
        author_name = speaker.name if speaker else message.author.display_name
        content = (message.content or "").strip()
        claimed_now = self._detect_self_claim(content) if content else None
        # chat_log엔 '🤖 ' 접두어를 떼고 저장한다 — 본인 발언 매칭(_own_last_line/반복필터)이 정확히 되고,
        # 모델에게 누가 봇인지 노출되지 않는다(공정성·몰입).
        clean_name = author_name.replace("🤖 ", "")
        if content:
            game.chat_log.append(f"{clean_name}: {content}")
            del game.chat_log[:-40]  # 투표 단계에서 토론 전체를 다시 검토할 수 있도록 넉넉히 보관
            if claimed_now:
                game.chat_claims[clean_name] = claimed_now

        if not game.day_phase_active or not content:
            return

        # 디바운스: 같은 사람이 짧은 시간에 연달아 보내는 단타 메시지는 마지막 메시지가 도착한 뒤에만
        # 한 번 반응을 판단한다(중간 조각마다 따로 반응하지 않게).
        game.last_message_id = message.id
        await asyncio.sleep(1.0)
        if game.last_message_id != message.id:
            return

        is_human = speaker is not None and not speaker.member.bot
        now = time.monotonic()

        # 이름이 직접 불렸으면(또는 방금 불렸던 사람에게 묻는 후속 질문이면) 그 AI가 거의 바로 반응한다.
        speaker_id = speaker.user_id if speaker else None
        mentioned = self._mentioned_ai(game, content, speaker_id) or self._role_called_ai(game, content, speaker_id)
        if mentioned:
            game.last_addressed_ai_id = mentioned.user_id
            game.last_addressed_at = now
        elif is_human and game.last_addressed_ai_id and now - game.last_addressed_at < 20:
            implied = game.players.get(game.last_addressed_ai_id)
            if implied and implied.alive and implied.user_id != (speaker.user_id if speaker else None):
                mentioned = implied

        # 핑퐁 감지: AI 둘이서만 서로 이름 부르며 계속 주고받으면(같은 쌍 3연속) 강제로 끊는다.
        # 끊으면 mentioned를 비워서 아래 일반 후보 풀로 넘기고, 다른 사람(특히 사람)이 끼어들 틈을 준다.
        if mentioned and speaker is not None and speaker.is_ai and mentioned.is_ai:
            pair = frozenset({speaker.user_id, mentioned.user_id})
            if game.ping_pong_pair == pair:
                game.ping_pong_count += 1
            else:
                game.ping_pong_pair = pair
                game.ping_pong_count = 1
            if game.ping_pong_count >= 3:
                mentioned = None
                game.ping_pong_pair = None
                game.ping_pong_count = 0
        else:
            game.ping_pong_pair = None
            game.ping_pong_count = 0

        # 클레임 충돌 심문: 누가 '나 경찰/의사'라고 새로 자처했는데 같은 직업을 든 AI가 있으면,
        # 그 AI가 (핑퐁/쿨다운보다 우선) 그 화자에게 구체적으로 캐묻게 라우팅한다.
        interrogate_target: str | None = None
        if claimed_now:
            rival = self._claim_rival(game, claimed_now, speaker_id)
            if rival and rival.user_id != speaker_id:
                mentioned = rival
                interrogate_target = clean_name
                game.last_addressed_ai_id = rival.user_id
                game.last_addressed_at = now
                game.ping_pong_pair = None
                game.ping_pong_count = 0

        if mentioned and now - mentioned.last_reacted_at > 1.5:
            mentioned.last_reacted_at = now
            game.last_reaction_at = now
            game.last_addressed_at = now
            asyncio.create_task(self._ai_react_to_chat(game, mentioned, game.alive_players(), interrogate_target))
            return

        # 사람이 직접 말했을 때는 거의 즉시 누군가는 반응하게 한다(체감 응답속도 우선).
        # AI들끼리의 잡담엔 좀 더 보수적인 쿨다운/확률을 둬서 끝없이 서로 반응하는 걸 막는다.
        global_cooldown = 2.5 if is_human else 3.5
        if now - game.last_reaction_at < global_cooldown:
            return

        per_ai_cooldown = 6.0 if is_human else 9.0
        pool = [
            p for p in game.alive_players()
            if p.is_ai and (speaker is None or p.user_id != speaker.user_id)
            and now - p.last_reacted_at > per_ai_cooldown
        ]
        if not pool:
            return

        if is_human:
            candidates = [random.choice(pool)]  # 사람 말에는 누군가는 반드시 반응
        else:
            candidates = [p for p in pool if random.random() < 0.4]
            if not candidates:
                return

        reactor = random.choice(candidates)
        reactor.last_reacted_at = now
        game.last_reaction_at = now
        asyncio.create_task(self._ai_react_to_chat(game, reactor, game.alive_players()))

    async def _ai_react_to_chat(self, game: MafiaGame, actor: Player, alive: list[Player],
                                interrogate_target: str | None = None) -> None:
        if not game.temp_channel or game.finished:
            return
        self._decide_ai_claim(game, actor, alive)
        base = self._ai_context_line(game, actor, alive)
        transcript = self._recent_transcript(game, actor, alive)
        interrogate_line = ""
        if interrogate_target:
            interrogate_line = (
                f"\n\n중요: 방금 {interrogate_target} 님이 당신과 같은 직업을 자처했습니다. "
                f"둘 다 진짜일 수는 없으니 {interrogate_target} 님에게 누구를 조사/보호했고 결과가 뭐였는지 "
                "구체적으로 캐묻고, 당신의 기록·주장과 어떻게 모순되는지 짚으며 강하게 의심하세요."
            )
        context = (
            f"{base} 최근 대화 내용(시간순, '(나)'는 당신 본인 발언):\n{transcript}\n\n"
            "위 대화 기록만 근거로 삼아 자연스럽게 한마디 반응하세요. "
            "대화 기록에 실제로 없는 내용을 사실인 것처럼 지어내서 단정하지 마세요. "
            "밤마다 마피아가 누군가를 죽이는 건 이 게임의 기본 규칙이라 당연한 일입니다 — "
            "'왜 죽었지?' 같은 놀라움이 아니라, 그 죽음을 근거로 '누가 의심되는지'를 이야기하세요. "
            "직접적인 질문(예: 누구 조사했는지)에는 모호하게 흘리지 말고 구체적으로 답하세요. "
            "이미 죽거나 추방된 사람 얘기를 계속 반복하지 말고, 살아있는 사람 중에서 새로 판단하세요. "
            "오직 대화 기록에서 누군가 '직업을 밝히길 거부했다가 다시 질문받는' 흐름이 실제로 보일 때만, "
            "다음 두 태도 중 하나로 반응하세요(상황과 본인 성격에 따라 골라서, 항상 같은 식으로 말하지 마세요): "
            "① 갑자기 밝히려는 태도 변화를 의심 ② 계속된 거부 자체를 의심. "
            "그런 흐름이 대화 기록에 없다면 이 패턴을 절대 쓰지 말고, 다른 자연스러운 반응을 하세요. "
            "다들 한 사람만 몰아가더라도 근거가 약하면 무작정 휩쓸리지 말고 '왜 그렇게 확신하냐'고 의문을 던지세요. "
            "특히 검증되지 않은 '내가 경찰/의사다' 주장 하나만 믿고 몰표를 주지 마세요 — 맞경찰이 있는지, 조사 디테일이 말이 되는지 따지세요. "
            "이미 한 주장을 또 반복하지 말고, 새로 할 말(새 근거·다른 사람)이 없으면 차라리 짧게 한마디만 하거나 입을 다무세요. "
            "한국어로 짧게 한마디만, 실제 채팅처럼 캐주얼하게 말하세요."
            f"{interrogate_line}{self._intensity_hint(game, actor)}"
        )
        await ai_players.generate_day_comment(
            actor.user_id, game.temp_channel.id, context,
            avoid_text=self._own_last_line(game, actor),
            persona_prompt=self._persona_block(actor),
        )

    # ── 정산 / 종료 ──────────────────────────────────────────────────────────────
    async def _end_game(self, game: MafiaGame, winner: str | None):
        if game.finished:
            return
        game.finished = True
        await self._set_chat_enabled(game, True)  # 밤에 끝났을 수도 있으니 채팅 다시 풀어줌

        reveal = "\n".join(
            f"{ROLE_META[p.role][0]} — {p.name}{'' if p.alive else ' 💀'}"
            for p in game.player_list()
        )
        if winner == "mafia":
            wtitle, wcolor = "🔪 마피아 승리!", 0xE74C3C
            winners = [p for p in game.player_list() if p.role in MAFIA_TEAM]
        elif winner == "town":
            wtitle, wcolor = "🛡️ 시민 승리!", 0x2ECC71
            winners = [p for p in game.player_list() if p.role in TOWN_TEAM]
        elif winner == "jester":
            wtitle, wcolor = "🤡 광대 단독 승리!", 0xF1C40F
            winners = [p for p in game.player_list() if p.role == Role.JESTER]
        else:
            wtitle, wcolor = "🏳️ 게임 종료 (무승부)", 0x95A5A6
            winners = []

        embed = discord.Embed(title=wtitle, color=wcolor)
        embed.add_field(name="📋 전체 직업 공개", value=reveal, inline=False)

        pot = game.bet * len(game.players)
        if winners:
            per = pot // len(winners)
            for p in winners:
                await asyncio.to_thread(
                    credit_points_once, str(game.guild_id), str(p.user_id), per,
                    f"mafia:{game.game_id}:{p.user_id}",
                )
            names = ", ".join(f"**{p.name}**" for p in winners)
            embed.add_field(
                name="💰 정산",
                value=f"팟 **{pot:,}** P → {names} · 1인당 **{per:,}** P 획득!",
                inline=False,
            )
        else:
            await self._refund_all(game)
            embed.add_field(name="💰 정산", value="승부가 나지 않아 전원 환불되었습니다.", inline=False)

        await self._set_board(game, embed)
        await self._refresh_panel()

        # 방장에게 DM으로 "다시 시작 / 종료"를 물어본다.
        # Export only the finished, anonymous outcome. Never send player names,
        # private role DMs, or chat history to the public website.
        self.bot.dispatch("astra_game_finished", {
            "eventId": f"{game.game_id}:{game.board.id if game.board else int(discord.utils.utcnow().timestamp())}",
            "title": f"마피아 {game.room_number}번방 종료",
            "summary": f"{wtitle} · 참가 {len(game.players)}명 · {game.day}일 진행. 게임이 종료되어 결과가 확정됐습니다.",
        })

        restart_view = MafiaRestartView(self, game)
        host_player = game.players.get(game.host_id)
        if host_player and not host_player.member.bot:
            try:
                await host_player.member.send(
                    embed=discord.Embed(
                        title="🎭 게임 종료 — 다시 시작할까요?",
                        description=(
                            f"**{game.room_number}번방** 게임이 끝났습니다.\n"
                            "같은 멤버로 다시 시작할까요, 방을 종료할까요?\n"
                            "*(60초 안에 선택하지 않으면 자동으로 종료됩니다)*"
                        ),
                        color=0x9B59B6,
                    ),
                    view=restart_view,
                )
                await restart_view.wait()
            except (discord.Forbidden, discord.HTTPException):
                pass

        if restart_view.choice == "restart":
            await self._restart_game(game)
            return

        await asyncio.sleep(5)
        await self._cleanup_game(game)
        self._games.pop(game.game_id, None)
        await self._refresh_panel()

    async def _restart_game(self, game: MafiaGame) -> None:
        """같은 멤버·채널·역할·베팅으로 새 라운드를 시작한다 (재참가/재베팅 없음)."""
        for p in game.player_list():
            p.role = Role.CITIZEN
            p.alive = True
            p.shield = False
            p.report_used = False
            p.investigations = []
            p.claimed_role = None
            p.fabricated_investigations = []
            p.persona = None
            p.last_reacted_at = 0.0
            p.was_blocked_last_night = False
            p.madam_contacted = False

        game.day = 0
        game.started = False
        game.finished = False
        game.last_deaths = []
        game.winner_override = None
        game.board = None
        game.last_vote_target_name = None
        game.public_reveals = []
        game.chat_log = []
        game.day_phase_active = False
        game.last_reaction_at = 0.0
        game.last_message_id = None
        game.last_addressed_ai_id = None
        game.last_addressed_at = 0.0
        game.ping_pong_pair = None
        game.ping_pong_count = 0
        game.chat_claims = {}

        if game.temp_channel:
            try:
                await game.temp_channel.send(embed=discord.Embed(
                    title="🔁 다시 시작!",
                    description="같은 멤버로 새 라운드를 시작합니다. 직업을 다시 배정합니다.",
                    color=0x9B59B6,
                ))
            except discord.HTTPException:
                pass

        await self._begin_game(game)

    # ── 유틸 ─────────────────────────────────────────────────────────────────────
    async def _set_board(
        self, game: MafiaGame, embed: discord.Embed, view: discord.ui.View | None = None, content: str | None = None
    ):
        if not game.temp_channel:
            return
        embed.set_footer(text=ASTRA_FOOTER)
        # 메시지를 수정하면 알림이 안 가서 단계가 바뀐 걸 못 보는 사람이 많았다.
        # 그래서 단계마다 "수정"이 아니라 "새 메시지"를 올려 항상 알림이 가게 한다.
        try:
            game.board = await game.temp_channel.send(content=content, embed=embed, view=view)
        except discord.HTTPException:
            pass



async def setup(bot: commands.Bot):
    await bot.add_cog(Mafia(bot))
