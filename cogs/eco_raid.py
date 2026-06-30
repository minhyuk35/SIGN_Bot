"""협동 보스 레이드 — 여러 명이 펫으로 같은 보스를 함께 잡는다.

- /레이드 소환 : 보스 출현(채널에 [⚔️ 공격] 패널). 길드당 동시 1마리.
- [⚔️ 공격] : 활성 펫 스탯으로 데미지(원자적 HP 차감). 개인 30초 쿨타임.
- 격파 시 기여도(누적 데미지) 비례로 포인트 분배 + 재료 지급 + 공지. 시간 초과 시 보스 도주.
- 세션은 DB에 저장되어 재시작에도 유지(버튼은 영속 View로 복구).
"""
from __future__ import annotations

import asyncio
import random
import time
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from . import eco_data, eco_db
from . import hardcoded_config as cfg
from .database import get_db_connection
from .db_repo import add_user_points
from .eco_data import PETS, get_boss, pet_stats_at, roll_boss

ATTACK_COOLDOWN = 30          # 개인 공격 쿨타임(초)
RAID_DURATION = 30 * 60       # 레이드 지속(초)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tables() -> None:
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS raid_session (
                guild_id   TEXT PRIMARY KEY,
                boss_key   TEXT NOT NULL,
                hp_max     INTEGER NOT NULL,
                hp_cur     INTEGER NOT NULL,
                status     TEXT NOT NULL DEFAULT 'active',
                message_id TEXT,
                channel_id TEXT,
                created_at TEXT,
                expires_at TEXT
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS raid_damage (
                guild_id TEXT NOT NULL,
                user_id  TEXT NOT NULL,
                damage   INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id)
            );
            """
        )
        conn.commit()
    except Exception as e:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        print(f"[Raid] 테이블 생성 실패: {e}")
    finally:
        conn.close()


def _get_session(g: str) -> dict | None:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute(
            "SELECT boss_key, hp_max, hp_cur, status, message_id, channel_id, expires_at "
            "FROM raid_session WHERE guild_id = ?",
            (g,),
        )
        row = cur.fetchone()
        if not row:
            return None
        return {
            "boss_key": row[0], "hp_max": int(row[1]), "hp_cur": int(row[2]),
            "status": row[3], "message_id": row[4], "channel_id": row[5], "expires_at": row[6],
        }
    finally:
        conn.close()


def _create_session(g: str, boss_key: str, hp: int, channel_id: str, message_id: str,
                    created_iso: str, expires_iso: str) -> None:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("DELETE FROM raid_damage WHERE guild_id = ?", (g,))
        cur.execute(
            """
            INSERT INTO raid_session (guild_id, boss_key, hp_max, hp_cur, status, message_id, channel_id, created_at, expires_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?)
            ON CONFLICT (guild_id) DO UPDATE SET
                boss_key = EXCLUDED.boss_key, hp_max = EXCLUDED.hp_max, hp_cur = EXCLUDED.hp_cur,
                status = 'active', message_id = EXCLUDED.message_id, channel_id = EXCLUDED.channel_id,
                created_at = EXCLUDED.created_at, expires_at = EXCLUDED.expires_at
            """,
            (g, boss_key, hp, hp, message_id, channel_id, created_iso, expires_iso),
        )
        conn.commit()
    finally:
        conn.close()


def _decrement_hp(g: str, dmg: int) -> int:
    """active 세션의 HP를 원자적으로 차감하고 차감 후 HP를 반환(없으면 0)."""
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("UPDATE raid_session SET hp_cur = hp_cur - ? WHERE guild_id = ? AND status = 'active'", (dmg, g))
        conn.commit()
        cur.execute("SELECT hp_cur FROM raid_session WHERE guild_id = ?", (g,))
        row = cur.fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _add_damage(g: str, u: str, dmg: int) -> None:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO raid_damage (guild_id, user_id, damage)
            VALUES (?, ?, ?)
            ON CONFLICT (guild_id, user_id) DO UPDATE SET
                damage = raid_damage.damage + EXCLUDED.damage
            """,
            (g, u, dmg),
        )
        conn.commit()
    finally:
        conn.close()


def _get_damages(g: str) -> list[tuple[str, int]]:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT user_id, damage FROM raid_damage WHERE guild_id = ? ORDER BY damage DESC", (g,))
        return [(str(uid), int(d)) for uid, d in cur.fetchall()]
    finally:
        conn.close()


def _try_begin_settle(g: str) -> bool:
    """HP가 0 이하인 active 세션을 'settling'으로 단 한 번만 전이(동시 막타 가드)."""
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("UPDATE raid_session SET status = 'settling' WHERE guild_id = ? AND status = 'active' AND hp_cur <= 0", (g,))
        ok = cur.rowcount == 1
        conn.commit()
        return ok
    finally:
        conn.close()


def _set_status(g: str, status: str) -> bool:
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute("UPDATE raid_session SET status = ? WHERE guild_id = ?", (status, g))
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def _expire_active(g: str, now_iso: str) -> dict | None:
    """만료된 active 세션을 'expired'로 바꾸고 그 세션 정보를 반환(없으면 None)."""
    conn = get_db_connection(); cur = conn.cursor()
    try:
        cur.execute(
            "UPDATE raid_session SET status = 'expired' WHERE guild_id = ? AND status = 'active' AND expires_at < ?",
            (g, now_iso),
        )
        changed = cur.rowcount == 1
        conn.commit()
    finally:
        conn.close()
    return _get_session(g) if changed else None


def _hp_bar(ratio: float) -> str:
    ratio = max(0.0, min(1.0, ratio))
    filled = int(round(ratio * 10))
    return "🟥" * filled + "⬛" * (10 - filled)


class RaidView(discord.ui.View):
    def __init__(self, cog: "EcoRaid"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="⚔️ 공격", style=discord.ButtonStyle.danger, custom_id="raid:attack")
    async def attack(self, interaction: discord.Interaction, _button: discord.ui.Button):
        await self.cog.handle_attack(interaction)


class EcoRaid(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        _ensure_tables()
        self._view = RaidView(self)
        self._cd: dict[tuple[int, int], float] = {}
        self._view_registered = False
        self._expire_loop.start()

    def cog_unload(self):
        self._expire_loop.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        if not self._view_registered:
            self.bot.add_view(self._view)
            self._view_registered = True

    raid_group = app_commands.Group(name="레이드", description="협동 보스 레이드")

    # ── 패널 임베드 ───────────────────────────────────────────────────
    def _boss_embed(self, boss, hp_cur: int, hp_max: int, status: str, top: list[tuple[str, int]]) -> discord.Embed:
        hp_cur = max(0, hp_cur)
        ratio = (hp_cur / hp_max) if hp_max else 0
        if status == "active":
            title = f"{boss.emoji} 보스 출현 — {boss.name}"
            color = 0xE74C3C
        elif status in ("settling", "done"):
            title = f"☠️ {boss.name} 격파!"
            color = 0x2ECC71
        else:
            title = f"🏃 {boss.name} 도주…"
            color = 0x95A5A6
        embed = discord.Embed(title=title, color=color)
        embed.add_field(name="HP", value=f"{_hp_bar(ratio)}\n**{hp_cur:,} / {hp_max:,}**", inline=False)
        if top:
            medals = ["🥇", "🥈", "🥉"]
            lines = [f"{medals[i] if i < 3 else '🎖️'} <@{uid}> — {dmg:,} 데미지" for i, (uid, dmg) in enumerate(top[:3])]
            embed.add_field(name="기여 순위", value="\n".join(lines), inline=False)
        if status == "active":
            embed.set_footer(text=f"[⚔️ 공격] 으로 함께 잡으세요! · 개인 {ATTACK_COOLDOWN}초 쿨타임")
        return embed

    async def _update_panel(self, g: str) -> None:
        sess = await asyncio.to_thread(_get_session, g)
        if not sess or not sess.get("message_id") or not sess.get("channel_id"):
            return
        boss = get_boss(sess["boss_key"])
        if boss is None:
            return
        try:
            channel = self.bot.get_channel(int(sess["channel_id"]))
            if channel is None:
                return
            msg = await channel.fetch_message(int(sess["message_id"]))
        except (discord.HTTPException, ValueError):
            return
        top = await asyncio.to_thread(_get_damages, g)
        embed = self._boss_embed(boss, sess["hp_cur"], sess["hp_max"], sess["status"], top)
        view = self._view if sess["status"] == "active" else None
        try:
            await msg.edit(embed=embed, view=view)
        except discord.HTTPException:
            pass

    # ── /레이드 소환 ──────────────────────────────────────────────────
    @raid_group.command(name="소환", description="협동 보스를 소환합니다. (동시 1마리)")
    @app_commands.guild_only()
    async def summon(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.channel, discord.abc.Messageable):
            await interaction.response.send_message("서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        g = str(interaction.guild.id)
        sess = await asyncio.to_thread(_get_session, g)
        now = _utcnow()
        if sess and sess["status"] == "active":
            try:
                exp = datetime.fromisoformat(sess["expires_at"])
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
            except Exception:  # noqa: BLE001
                exp = now
            if exp > now:
                await interaction.response.send_message("이미 진행 중인 레이드가 있어요! `/레이드 현황` 확인.", ephemeral=True)
                return

        boss = roll_boss()
        await interaction.response.send_message(f"{boss.emoji} **{boss.name}** 을(를) 소환합니다!", ephemeral=True)
        embed = self._boss_embed(boss, boss.hp, boss.hp, "active", [])
        try:
            msg = await interaction.channel.send(embed=embed, view=self._view)
        except discord.HTTPException:
            await interaction.followup.send("패널을 게시하지 못했어요.", ephemeral=True)
            return
        expires = now + timedelta(seconds=RAID_DURATION)
        await asyncio.to_thread(
            _create_session, g, boss.key, boss.hp, str(interaction.channel.id),
            str(msg.id), now.isoformat(), expires.isoformat(),
        )

    @raid_group.command(name="현황", description="진행 중인 레이드 현황을 봅니다.")
    @app_commands.guild_only()
    async def status(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g = str(interaction.guild.id)
        sess = await asyncio.to_thread(_get_session, g)
        if not sess or sess["status"] != "active":
            await interaction.response.send_message("진행 중인 레이드가 없어요. `/레이드 소환` 으로 시작하세요!", ephemeral=True)
            return
        boss = get_boss(sess["boss_key"])
        top = await asyncio.to_thread(_get_damages, g)
        embed = self._boss_embed(boss, sess["hp_cur"], sess["hp_max"], "active", top)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── [⚔️ 공격] ─────────────────────────────────────────────────────
    async def handle_attack(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 가능해요.", ephemeral=True)
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        sess = await asyncio.to_thread(_get_session, g)
        if not sess or sess["status"] != "active":
            await interaction.response.send_message("진행 중인 레이드가 없어요.", ephemeral=True)
            return

        # 만료 체크
        now = _utcnow()
        try:
            exp = datetime.fromisoformat(sess["expires_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            exp = now
        if exp <= now:
            await asyncio.to_thread(_set_status, g, "expired")
            await self._update_panel(g)
            await interaction.response.send_message("보스가 도주했어요…", ephemeral=True)
            return

        # 개인 쿨타임
        key = (interaction.guild.id, interaction.user.id)
        last = self._cd.get(key, 0.0)
        remaining = ATTACK_COOLDOWN - (time.monotonic() - last)
        if remaining > 0:
            await interaction.response.send_message(f"⏳ {int(remaining)+1}초 후에 다시 공격할 수 있어요.", ephemeral=True)
            return

        pet = await asyncio.to_thread(eco_db.get_active_pet, g, u)
        if not pet:
            await interaction.response.send_message("활성 펫이 없어요. `/펫 입양` 후 참가하세요.", ephemeral=True)
            return

        boss = get_boss(sess["boss_key"])
        spec = PETS.get(pet["species"])
        if boss is None or spec is None:
            await interaction.response.send_message("레이드 정보를 찾지 못했어요.", ephemeral=True)
            return
        _hp, atk, _dfn, _spd = pet_stats_at(spec, pet["level"])
        dmg = max(1, atk * 3 - boss.dfn // 2) + random.randint(0, max(1, atk // 2))

        new_hp = await asyncio.to_thread(_decrement_hp, g, dmg)
        await asyncio.to_thread(_add_damage, g, u, dmg)
        self._cd[key] = time.monotonic()

        if new_hp <= 0:
            won = await asyncio.to_thread(_try_begin_settle, g)
            if won:
                await self._settle(g, boss)
            await interaction.response.send_message(f"💥 **{dmg:,}** 데미지! 🎯 **막타**로 보스를 쓰러뜨렸어요!", ephemeral=True)
            return

        await interaction.response.send_message(f"⚔️ **{dmg:,}** 데미지! (남은 HP {max(0, new_hp):,})", ephemeral=True)
        await self._update_panel(g)

    # ── 격파 정산 ─────────────────────────────────────────────────────
    async def _settle(self, g: str, boss):
        damages = await asyncio.to_thread(_get_damages, g)
        total = sum(d for _, d in damages) or 1
        awards: list[tuple[str, int]] = []
        given = 0
        for uid, dmg in damages:
            share = int(boss.reward_pool * (dmg / total))
            awards.append((uid, share))
            given += share
        if awards and given < boss.reward_pool:
            uid, share = awards[0]
            awards[0] = (uid, share + (boss.reward_pool - given))
        for uid, share in awards:
            if share > 0:
                await asyncio.to_thread(add_user_points, g, uid, share)
            await asyncio.to_thread(eco_db.add_item, g, uid, boss.drop_key, boss.drop_qty)

        await asyncio.to_thread(_set_status, g, "done")
        await self._update_panel(g)
        await self._announce_defeat(g, boss, awards)

    async def _announce_defeat(self, g: str, boss, awards: list[tuple[str, int]]):
        sess = await asyncio.to_thread(_get_session, g)
        channel = None
        if sess and sess.get("channel_id"):
            try:
                channel = self.bot.get_channel(int(sess["channel_id"]))
            except (ValueError, TypeError):
                channel = None
        if channel is None:
            try:
                channel = self.bot.get_channel(int(cfg.MAIN_CHAT_CHANNEL_ID))
            except (ValueError, TypeError):
                return
        if not isinstance(channel, discord.abc.Messageable):
            return
        medals = ["🥇", "🥈", "🥉"]
        lines = [
            f"{medals[i] if i < 3 else '🎖️'} <@{uid}> — **{share:,} P**"
            for i, (uid, share) in enumerate(awards[:10])
        ]
        drop = f"{eco_data.material_name(boss.drop_key)} ×{boss.drop_qty}"
        embed = discord.Embed(
            title=f"☠️ {boss.emoji} {boss.name} 격파!",
            description=f"참가자 전원 **{drop}** 획득! 기여도 비례 포인트 분배:\n\n" + "\n".join(lines),
            color=0x2ECC71,
        )
        embed.set_footer(text="ASTRA · 협동 보스 레이드")
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ── 만료 루프 ─────────────────────────────────────────────────────
    @tasks.loop(seconds=60)
    async def _expire_loop(self):
        g = str(cfg.ALLOWED_GUILD_ID)
        try:
            expired = await asyncio.to_thread(_expire_active, g, _utcnow().isoformat())
        except Exception as e:  # noqa: BLE001
            print(f"[Raid] 만료 처리 실패: {e}")
            return
        if expired:
            await self._update_panel(g)

    @_expire_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoRaid(bot))
