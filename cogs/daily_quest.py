from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .database import get_db_connection
from .db_repo import add_user_points

KST = timezone(timedelta(hours=9))

QUEST_CHANNEL_ID   = 1514869962836148245  # 퀘스트 목록 표시 채널
PANEL_MESSAGE_ID   = 1514897951313362994  # 고정 일일 퀘스트 패널 메시지 (항상 이 메시지를 수정)
NOTIFY_CHANNEL_ID  = 1514869987221966868  # 퀘스트 완료 알림 채널
ALL_COMPLETE_BONUS = 2000                 # 전체 완료 시 추가 보너스
WEEKLY_BONUS_POINTS = 10000              # 7일 연속 완료 보너스
RESET_PING_DELETE_AFTER = 10.0            # 일일 퀘스트 변경 @everyone 알림 자동 삭제(초)


@dataclass(frozen=True)
class QuestTemplate:
    id: int
    name: str
    description: str
    action: str
    target: int
    reward: int
    emoji: str


QUEST_POOL: list[QuestTemplate] = [
    QuestTemplate(1,  "채팅왕",       "메시지 5개 보내기",       "message",      5,  300,  "💬"),
    QuestTemplate(2,  "수다쟁이",     "메시지 10개 보내기",      "message",     10,  500,  "🗣️"),
    QuestTemplate(3,  "열혈 채터",    "메시지 20개 보내기",      "message",     20,  800,  "🔥"),
    QuestTemplate(4,  "출석 완료",    "오늘 출석체크 하기",      "attendance",   1,  400,  "✅"),
    QuestTemplate(5,  "탐험 준비",    "음성채널 10분 접속하기",  "voice",      600,  400,  "🎙️"),
    QuestTemplate(6,  "우주 탐험가",  "음성채널 30분 접속하기",  "voice",     1800,  700,  "🚀"),
    QuestTemplate(7,  "강도단",       "서버 강도 1회 참여하기",  "heist_join",   1,  600,  "🦹"),
    QuestTemplate(8,  "보물 사냥꾼",  "우주 유물 1회 획득하기",  "treasure_grab",1, 500,  "📦"),
    QuestTemplate(9,  "도박사",       "블랙잭 1회 플레이하기",   "blackjack",    1,  400,  "🃏"),
    QuestTemplate(10, "키노 마스터",  "키노 1회 플레이하기",     "keno",         1,  400,  "🎲"),
    QuestTemplate(11, "성실한 직장인", "일하기 2번 완료하기",     "work",         2,  500,  "💼"),
    QuestTemplate(12, "워커홀릭",      "일하기 3번 완료하기",     "work",         3,  800,  "🛠️"),
    QuestTemplate(13, "프로 갬블러",   "블랙잭 3번 플레이하기",   "blackjack",    3,  700,  "🎰"),
    QuestTemplate(14, "키노 홀릭",     "키노 3번 플레이하기",     "keno",         3,  700,  "🎯"),
    QuestTemplate(15, "대화의 신",     "메시지 30개 보내기",      "message",     30, 1000,  "📢"),
    QuestTemplate(16, "장기 탐사",     "음성채널 60분 접속하기",  "voice",     3600, 1000,  "🛰️"),
    QuestTemplate(17, "수집가",        "우주 유물 2회 획득하기",  "treasure_grab",2,  900,  "🛸"),
    QuestTemplate(18, "우주 사냥꾼",   "생명체 3마리 포획하기",   "catch",        3,  600,  "🛰️"),
    QuestTemplate(19, "성실한 농부",   "작물 2번 수확하기",       "harvest",      2,  500,  "🌾"),
    QuestTemplate(20, "검투사",        "배틀 1승 하기",           "battle_win",   1,  500,  "⚔️"),
    QuestTemplate(21, "요리사",        "요리 2번 만들기",         "cook",         2,  400,  "🍳"),
    QuestTemplate(22, "집사",          "펫 먹이 3번 주기",        "pet_feed",     3,  400,  "🐾"),
]


def _today_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def _todays_quests() -> list[QuestTemplate]:
    # 날짜 라벨/초기화 트리거와 동일하게 KST 기준으로 회전시켜야 자정에 함께 바뀐다.
    today = datetime.now(KST).date()
    rng = random.Random(today.toordinal())
    return rng.sample(QUEST_POOL, 3)


# ─── DB helpers ────────────────────────────────────────────────────────────────

def _db_get_progress(guild_id: str, user_id: str, quest_date: str) -> dict[int, int]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT quest_id, completed FROM daily_quest_progress WHERE guild_id=? AND user_id=? AND quest_date=?",
        (guild_id, user_id, quest_date),
    )
    rows = cursor.fetchall()
    conn.close()
    return {int(qid): int(done) for qid, done in rows}


def _db_get_progress_counts(guild_id: str, quest_date: str, quest_ids: list[int]) -> dict[int, int]:
    conn = get_db_connection()
    cursor = conn.cursor()
    placeholders = ",".join("?" * len(quest_ids))
    cursor.execute(
        f"SELECT quest_id, COUNT(*) FROM daily_quest_progress "
        f"WHERE guild_id=? AND quest_date=? AND quest_id IN ({placeholders}) AND completed=1 "
        f"GROUP BY quest_id",
        (guild_id, quest_date, *quest_ids),
    )
    rows = cursor.fetchall()
    conn.close()
    return {int(qid): int(cnt) for qid, cnt in rows}


def _db_mark_complete(guild_id: str, user_id: str, quest_date: str, quest_id: int) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT completed FROM daily_quest_progress WHERE guild_id=? AND user_id=? AND quest_date=? AND quest_id=?",
        (guild_id, user_id, quest_date, quest_id),
    )
    row = cursor.fetchone()
    if row and int(row[0]) == 1:
        conn.close()
        return False  # already done
    cursor.execute(
        "INSERT OR REPLACE INTO daily_quest_progress (guild_id, user_id, quest_date, quest_id, completed) VALUES (?,?,?,?,?)",
        (guild_id, user_id, quest_date, quest_id, 1),
    )
    conn.commit()
    conn.close()
    return True


def _db_all_complete(guild_id: str, user_id: str, quest_date: str, quest_ids: list[int]) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    placeholders = ",".join("?" * len(quest_ids))
    cursor.execute(
        f"SELECT COUNT(*) FROM daily_quest_progress "
        f"WHERE guild_id=? AND user_id=? AND quest_date=? AND quest_id IN ({placeholders}) AND completed=1",
        (guild_id, user_id, quest_date, *quest_ids),
    )
    row = cursor.fetchone()
    conn.close()
    return int(row[0]) >= len(quest_ids)


def _db_get_streak(guild_id: str, user_id: str) -> tuple[int, str | None]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT streak, last_complete_date FROM daily_quest_streak WHERE guild_id=? AND user_id=?",
        (guild_id, user_id),
    )
    row = cursor.fetchone()
    conn.close()
    return (int(row[0]), str(row[1])) if row else (0, None)


def _db_update_streak(guild_id: str, user_id: str, today: str) -> int:
    streak, last = _db_get_streak(guild_id, user_id)
    yesterday = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    new_streak = (streak + 1) if last == yesterday else 1
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR REPLACE INTO daily_quest_streak (guild_id, user_id, streak, last_complete_date) VALUES (?,?,?,?)",
        (guild_id, user_id, new_streak, today),
    )
    conn.commit()
    conn.close()
    return new_streak


def _db_track_action(guild_id: str, user_id: str, date_str: str, action: str, amount: int = 1) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT completed FROM daily_quest_progress WHERE guild_id=? AND user_id=? AND quest_date=? AND quest_id=?",
        (guild_id, user_id, date_str, -hash(action) % 100000),
    )
    # Use a tracking table entry with negative-ish quest_id for action counts
    # Actually store counts in a separate way: we re-use daily_quest_progress with quest_id = action_hash
    action_id = abs(hash(f"action_{action}")) % 900000 + 100000  # keep in high range
    cursor.execute(
        "SELECT completed FROM daily_quest_progress WHERE guild_id=? AND user_id=? AND quest_date=? AND quest_id=?",
        (guild_id, user_id, date_str, action_id),
    )
    row = cursor.fetchone()
    current = int(row[0]) if row else 0
    new_val = current + amount
    cursor.execute(
        "INSERT OR REPLACE INTO daily_quest_progress (guild_id, user_id, quest_date, quest_id, completed) VALUES (?,?,?,?,?)",
        (guild_id, user_id, date_str, action_id, new_val),
    )
    conn.commit()
    conn.close()
    return new_val


def _db_get_action_count(guild_id: str, user_id: str, date_str: str, action: str) -> int:
    action_id = abs(hash(f"action_{action}")) % 900000 + 100000
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT completed FROM daily_quest_progress WHERE guild_id=? AND user_id=? AND quest_date=? AND quest_id=?",
        (guild_id, user_id, date_str, action_id),
    )
    row = cursor.fetchone()
    conn.close()
    return int(row[0]) if row else 0


# ─── Voice time tracking ────────────────────────────────────────────────────────

def _db_add_daily_voice(guild_id: str, user_id: str, date_str: str, seconds: int):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO daily_voice_time (guild_id, user_id, date, seconds) VALUES (?,?,?,?) "
        "ON CONFLICT(guild_id, user_id, date) DO UPDATE SET seconds = seconds + ?",
        (guild_id, user_id, date_str, seconds, seconds),
    )
    conn.commit()
    conn.close()


def _db_get_daily_voice(guild_id: str, user_id: str, date_str: str) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT seconds FROM daily_voice_time WHERE guild_id=? AND user_id=? AND date=?",
        (guild_id, user_id, date_str),
    )
    row = cursor.fetchone()
    conn.close()
    return int(row[0]) if row else 0


# ─── Embed builder ─────────────────────────────────────────────────────────────

def _build_quest_embed(quests: list[QuestTemplate], counts: dict[int, int], today: str) -> discord.Embed:
    embed = discord.Embed(
        title="🌌 오늘의 일일 퀘스트",
        description=f"📅 **{today}** | 퀘스트를 완료하고 포인트를 획득하세요!",
        color=0x9B59B6,
    )
    for q in quests:
        done = counts.get(q.id, 0)
        embed.add_field(
            name=f"{q.emoji} {q.name}",
            value=(
                f"{q.description}\n"
                f"보상: **{q.reward:,}** 포인트\n"
                f"완료 인원: **{done}명**"
            ),
            inline=False,
        )
    embed.add_field(
        name="🎁 전체 완료 보너스",
        value=f"3개 모두 완료 시 **{ALL_COMPLETE_BONUS:,}** 포인트 추가 지급!",
        inline=False,
    )
    embed.set_footer(text="자정에 퀘스트가 초기화됩니다")
    return embed


# ─── Cog ───────────────────────────────────────────────────────────────────────

class DailyQuest(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._voice_join_time: dict[tuple[int, int], datetime] = {}
        self._last_date: str = _today_kst()

    async def cog_load(self) -> None:
        self.midnight_reset.start()

    def cog_unload(self):
        self.midnight_reset.cancel()

    # ── Voice tracking ──────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        if member.bot:
            return
        key = (member.guild.id, member.id)
        today = _today_kst()

        if after.channel and not before.channel:
            self._voice_join_time[key] = datetime.now(KST)
        elif not after.channel and before.channel:
            join_dt = self._voice_join_time.pop(key, None)
            if join_dt:
                seconds = int((datetime.now(KST) - join_dt).total_seconds())
                if seconds > 0:
                    await asyncio.to_thread(
                        _db_add_daily_voice, str(member.guild.id), str(member.id), today, seconds
                    )
                    await self._check_voice_quests(member.guild.id, member.id, today)

    async def _check_voice_quests(self, guild_id: int, user_id: int, today: str):
        total = await asyncio.to_thread(_db_get_daily_voice, str(guild_id), str(user_id), today)
        quests = _todays_quests()
        for q in quests:
            if q.action == "voice" and total >= q.target:
                await self._try_complete(guild_id, user_id, q, today)

    # ── Message tracking ────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        today = _today_kst()
        guild_id = message.guild.id
        user_id = message.author.id

        new_count = await asyncio.to_thread(
            _db_track_action, str(guild_id), str(user_id), today, "message"
        )

        quests = _todays_quests()
        for q in quests:
            if q.action == "message" and new_count >= q.target:
                await self._try_complete(guild_id, user_id, q, today)

    # ── Action recording (called by other cogs) ─────────────────────────────────

    async def record_action(self, guild_id: int, user_id: int, action: str):
        today = _today_kst()
        await asyncio.to_thread(_db_track_action, str(guild_id), str(user_id), today, action)

        quests = _todays_quests()
        for q in quests:
            if q.action == action:
                count = await asyncio.to_thread(
                    _db_get_action_count, str(guild_id), str(user_id), today, action
                )
                if count >= q.target:
                    await self._try_complete(guild_id, user_id, q, today)

    # ── Completion logic ────────────────────────────────────────────────────────

    async def _try_complete(self, guild_id: int, user_id: int, quest: QuestTemplate, today: str):
        newly_done = await asyncio.to_thread(
            _db_mark_complete, str(guild_id), str(user_id), today, quest.id
        )
        if not newly_done:
            return

        await asyncio.to_thread(add_user_points, str(guild_id), str(user_id), quest.reward)

        guild = self.bot.get_guild(guild_id)
        member = guild.get_member(user_id) if guild else None

        await self._send_quest_notification(guild_id, user_id, quest, member)
        await self._render_panel(guild_id)

        quests = _todays_quests()
        quest_ids = [q.id for q in quests]
        all_done = await asyncio.to_thread(_db_all_complete, str(guild_id), str(user_id), today, quest_ids)
        if all_done:
            await self._handle_all_complete(guild_id, user_id, today, member)

    async def _send_quest_notification(
        self,
        guild_id: int,
        user_id: int,
        quest: QuestTemplate,
        member: discord.Member | None,
    ):
        channel = self.bot.get_channel(NOTIFY_CHANNEL_ID)
        if not isinstance(channel, discord.TextChannel):
            return
        name = member.display_name if member else f"<@{user_id}>"
        embed = discord.Embed(
            title=f"{quest.emoji} 퀘스트 완료!",
            description=f"**{name}** 님이 **{quest.name}** 퀘스트를 완료했습니다!",
            color=0x2ECC71,
        )
        embed.add_field(name="보상", value=f"**{quest.reward:,}** 포인트", inline=True)
        if member:
            embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
        try:
            await channel.send(embed=embed)
        except Exception:
            pass

    async def _handle_all_complete(
        self, guild_id: int, user_id: int, today: str, member: discord.Member | None
    ):
        await asyncio.to_thread(add_user_points, str(guild_id), str(user_id), ALL_COMPLETE_BONUS)
        streak = await asyncio.to_thread(_db_update_streak, str(guild_id), str(user_id), today)

        channel = self.bot.get_channel(NOTIFY_CHANNEL_ID)
        if not isinstance(channel, discord.TextChannel):
            return

        name = member.display_name if member else f"<@{user_id}>"
        embed = discord.Embed(
            title="🌟 일일 퀘스트 전체 완료!",
            description=(
                f"**{name}** 님이 오늘의 모든 퀘스트를 완료했습니다!\n"
                f"보너스 **{ALL_COMPLETE_BONUS:,}** 포인트 지급!"
            ),
            color=0xFFD700,
        )
        embed.add_field(name="연속 완료", value=f"🔥 **{streak}일** 연속", inline=True)
        if member:
            embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)

        if streak > 0 and streak % 7 == 0:
            await asyncio.to_thread(add_user_points, str(guild_id), str(user_id), WEEKLY_BONUS_POINTS)
            embed.add_field(
                name="🎊 7일 연속 보너스!",
                value=f"**{WEEKLY_BONUS_POINTS:,}** 포인트 추가 지급!",
                inline=True,
            )

        try:
            await channel.send(embed=embed)
        except Exception:
            pass

    # ── Panel management ────────────────────────────────────────────────────────

    async def _render_panel(self, guild_id: int):
        """고정 패널 메시지(PANEL_MESSAGE_ID)를 오늘 퀘스트/진행상황으로 갱신한다.

        날짜가 바뀌면 새 날짜의 완료 인원이 0이므로, 같은 메시지를 수정하는 것만으로
        자동으로 초기화된 일일 퀘스트 임베드가 표시된다. (한 명 완료 시에도 동일 호출)
        """
        today = _today_kst()
        quests = _todays_quests()
        counts = await asyncio.to_thread(
            _db_get_progress_counts, str(guild_id), today, [q.id for q in quests]
        )
        embed = _build_quest_embed(quests, counts, today)

        try:
            ch = self.bot.get_channel(QUEST_CHANNEL_ID) or await self.bot.fetch_channel(QUEST_CHANNEL_ID)
            if not isinstance(ch, discord.TextChannel):
                print(f"[DailyQuest] 퀘스트 채널({QUEST_CHANNEL_ID})이 TextChannel이 아님")
                return
            msg = await ch.fetch_message(PANEL_MESSAGE_ID)
            await msg.edit(embed=embed)
        except Exception as e:
            print(f"[DailyQuest] 패널 업데이트 실패(msg_id={PANEL_MESSAGE_ID}): {e}")

    async def _announce_reset(self):
        """일일 퀘스트가 갱신될 때 @everyone 핑으로 알리고, 메시지는 잠시 뒤 자동 삭제한다."""
        try:
            ch = self.bot.get_channel(QUEST_CHANNEL_ID) or await self.bot.fetch_channel(QUEST_CHANNEL_ID)
            if not isinstance(ch, discord.TextChannel):
                return
            await ch.send(
                content="@everyone 🌅 새로운 **일일 퀘스트**가 도착했어요! 오늘의 퀘스트를 확인하고 포인트를 챙기세요 🎯",
                allowed_mentions=discord.AllowedMentions(everyone=True),
                delete_after=RESET_PING_DELETE_AFTER,
            )
        except Exception as e:
            print(f"[DailyQuest] 일일 퀘스트 변경 알림 실패: {e}")

    # ── Daily reset task ────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_ready(self):
        # 재시작/재접속 시 고정 패널을 현재 상태로 다시 그린다(날짜가 지났으면 자동 초기화).
        for guild in self.bot.guilds:
            await self._render_panel(guild.id)

    @tasks.loop(minutes=1)
    async def midnight_reset(self):
        today = _today_kst()
        if today == self._last_date:
            return
        self._last_date = today
        self._voice_join_time.clear()
        for guild in self.bot.guilds:
            await self._render_panel(guild.id)
        await self._announce_reset()

    @midnight_reset.before_loop
    async def before_midnight_reset(self):
        await self.bot.wait_until_ready()

    # ── Slash commands ──────────────────────────────────────────────────────────

    async def status_summary(self, guild_id: str, user_id: str) -> dict:
        """오늘 퀘스트·진행도 요약(읽기 전용). AI DM 등에서 재사용."""
        today = _today_kst()
        quests = _todays_quests()
        progress = await asyncio.to_thread(_db_get_progress, guild_id, user_id, today)
        streak, _ = await asyncio.to_thread(_db_get_streak, guild_id, user_id)
        items = [
            {"name": q.name, "done": bool(progress.get(q.id, 0)), "reward": q.reward}
            for q in quests
        ]
        return {
            "date": today,
            "streak": streak,
            "done": sum(1 for it in items if it["done"]),
            "total": len(items),
            "quests": items,
        }

    @app_commands.command(name="일퀘", description="오늘의 일일 퀘스트와 내 진행상황을 확인합니다.")
    @app_commands.guild_only()
    async def daily_quest_slash(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        today = _today_kst()
        guild_id = str(interaction.guild.id)
        user_id = str(interaction.user.id)
        quests = _todays_quests()

        progress = await asyncio.to_thread(_db_get_progress, guild_id, user_id, today)
        streak, _ = await asyncio.to_thread(_db_get_streak, guild_id, user_id)

        embed = discord.Embed(
            title="🌌 나의 일일 퀘스트 현황",
            description=f"📅 **{today}** | 🔥 연속 완료: **{streak}일**",
            color=0x9B59B6,
        )

        for q in quests:
            done = progress.get(q.id, 0)
            status = "✅ 완료" if done else "⏳ 진행 중"
            if q.action in ("message", "voice"):
                count = await asyncio.to_thread(_db_get_action_count, guild_id, user_id, today, q.action)
                progress_text = f"{min(count, q.target)}/{q.target}"
                embed.add_field(
                    name=f"{q.emoji} {q.name} — {status}",
                    value=f"{q.description}\n진행: **{progress_text}** | 보상: **{q.reward:,}** 포인트",
                    inline=False,
                )
            else:
                embed.add_field(
                    name=f"{q.emoji} {q.name} — {status}",
                    value=f"{q.description}\n보상: **{q.reward:,}** 포인트",
                    inline=False,
                )

        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(DailyQuest(bot))
