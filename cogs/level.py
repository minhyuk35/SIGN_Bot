import asyncio
import json
import os
import time
from typing import Any

import discord
from discord.ext import commands, tasks

from . import hardcoded_config as cfg
from .database import get_db_connection
from .nick_format import strip_nick_decoration


def _strip_nick_decoration(nick: str) -> str:
    """
    닉네임에서 알려진 접두/접미어를 모두 시도해 이름만 반환합니다.
    구 포맷·띄어쓰기 없는 경우도 처리합니다.
    """
    return strip_nick_decoration(nick)

LEVEL_TICK_SECONDS = int(os.environ.get("LEVEL_TICK_SECONDS", "15"))
LEVEL_ROLE_SYNC_SECONDS = int(os.environ.get("LEVEL_ROLE_SYNC_SECONDS", "60"))
LEVEL_CACHE_TTL_SECONDS = int(os.environ.get("LEVEL_CACHE_TTL_SECONDS", "60"))

POINTS_AWARDED = {
    10: 1000,
    20: 2000,
    30: 3000,
    40: 4000,
    50: 5000,
    60: 6000,
    70: 7000,
    80: 8000,
    90: 9000,
    100: 10000,
}


# ─────────────────────── UI: 레벨 역할 설정 ───────────────────────

class LevelRoleAddSelect(discord.ui.RoleSelect):
    def __init__(self, parent: "LevelRoleEditView"):
        super().__init__(
            placeholder="부여할 역할 선택 (레벨 도달 시 추가)",
            min_values=0,
            max_values=10,
            row=0,
        )
        self._view_parent = parent

    async def callback(self, interaction: discord.Interaction):
        self._view_parent.add_role_ids = [str(r.id) for r in self.values]
        await interaction.response.edit_message(embed=self._view_parent._embed())


class LevelRoleRemoveSelect(discord.ui.RoleSelect):
    def __init__(self, parent: "LevelRoleEditView"):
        super().__init__(
            placeholder="회수할 역할 선택 (레벨 도달 시 제거)",
            min_values=0,
            max_values=10,
            row=1,
        )
        self._view_parent = parent

    async def callback(self, interaction: discord.Interaction):
        self._view_parent.remove_role_ids = [str(r.id) for r in self.values]
        await interaction.response.edit_message(embed=self._view_parent._embed())


class LevelRoleEditView(discord.ui.View):
    def __init__(self, cog: "Level", guild: discord.Guild, level: int, current: dict):
        super().__init__(timeout=180)
        self.cog = cog
        self.guild = guild
        self.level = level
        self.add_role_ids: list[str] = list(current.get("add", []))
        self.remove_role_ids: list[str] = list(current.get("remove", []))
        self.add_item(LevelRoleAddSelect(self))
        self.add_item(LevelRoleRemoveSelect(self))

    def _embed(self) -> discord.Embed:
        add_text = ", ".join(f"<@&{r}>" for r in self.add_role_ids) or "없음"
        rm_text = ", ".join(f"<@&{r}>" for r in self.remove_role_ids) or "없음"
        return (
            discord.Embed(
                title=f"Lv. {self.level} 역할 설정",
                description=f"**부여할 역할**: {add_text}\n**회수할 역할**: {rm_text}",
                color=0x749FFF,
            ).set_footer(text="역할 선택 후 저장 버튼을 누르세요.")
        )

    @discord.ui.button(label="저장", style=discord.ButtonStyle.success, row=2)
    async def save(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.defer()
        await asyncio.to_thread(
            self.cog._db_save_level_role_config,
            str(self.guild.id), self.level, self.add_role_ids, self.remove_role_ids,
        )
        self.cog._level_role_cache.pop(self.guild.id, None)
        add_text = ", ".join(f"<@&{r}>" for r in self.add_role_ids) or "없음"
        rm_text = ", ".join(f"<@&{r}>" for r in self.remove_role_ids) or "없음"
        await interaction.edit_original_response(
            embed=discord.Embed(
                title=f"Lv. {self.level} 역할 설정 저장 완료",
                description=f"**부여할 역할**: {add_text}\n**회수할 역할**: {rm_text}",
                color=0x67C587,
            ),
            view=None,
        )

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=2)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.edit_message(content="설정을 취소했습니다.", embed=None, view=None)


class LevelSelectModal(discord.ui.Modal):
    def __init__(self, cog: "Level", guild: discord.Guild):
        super().__init__(title="레벨 역할 설정")
        self.cog = cog
        self.guild = guild
        self.level_input = discord.ui.TextInput(
            label="설정할 레벨 번호 (1 ~ 100)",
            placeholder="예: 10",
            max_length=3,
            required=True,
        )
        self.add_item(self.level_input)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            level = int(str(self.level_input.value).strip())
            if not 1 <= level <= 100:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("1~100 사이의 숫자를 입력해주세요.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        try:
            config = await asyncio.to_thread(self.cog._db_load_level_role_config, str(self.guild.id))
            current = config.get(level, {"add": [], "remove": []})
            view = LevelRoleEditView(self.cog, self.guild, level, current)
            await interaction.followup.send(embed=view._embed(), view=view, ephemeral=True)
        except Exception as e:
            try:
                await interaction.followup.send(f"오류가 발생했습니다: {e}", ephemeral=True)
            except Exception:
                pass

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        try:
            msg = f"레벨 설정 중 오류가 발생했습니다: {error}"
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except Exception:
            pass


# ─────────────────────── UI: 채널 설정 ───────────────────────

class LevelUpChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, parent: "ChannelSettingsView"):
        super().__init__(
            placeholder="레벨업 알림 채널 선택",
            min_values=0,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            row=0,
        )
        self._view_parent = parent

    async def callback(self, interaction: discord.Interaction):
        self._view_parent.level_up_ch = str(self.values[0].id) if self.values else None
        await interaction.response.defer()


class LevelAfkChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, parent: "ChannelSettingsView"):
        super().__init__(
            placeholder="AFK 채널 선택 (이 채널 접속자는 레벨 미획득)",
            min_values=0,
            max_values=1,
            channel_types=[discord.ChannelType.voice],
            row=1,
        )
        self._view_parent = parent

    async def callback(self, interaction: discord.Interaction):
        self._view_parent.afk_ch = str(self.values[0].id) if self.values else None
        await interaction.response.defer()


class ChannelSettingsView(discord.ui.View):
    def __init__(self, cog: "Level", guild_id: int, current_lvlup: str | None, current_afk: str | None):
        super().__init__(timeout=180)
        self.cog = cog
        self.guild_id = guild_id
        self.level_up_ch: str | None = current_lvlup
        self.afk_ch: str | None = current_afk
        self.add_item(LevelUpChannelSelect(self))
        self.add_item(LevelAfkChannelSelect(self))

    @discord.ui.button(label="저장", style=discord.ButtonStyle.success, row=2)
    async def save(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.defer()
        if self.level_up_ch is not None:
            await asyncio.to_thread(
                self.cog._db_save_level_channel,
                str(self.guild_id), "level_up_channel_id", self.level_up_ch,
            )
        if self.afk_ch is not None:
            await asyncio.to_thread(
                self.cog._db_save_level_channel,
                str(self.guild_id), "afk_channel_id", self.afk_ch,
            )
        lvlup = f"<#{self.level_up_ch}>" if self.level_up_ch else "미변경"
        afk = f"<#{self.afk_ch}>" if self.afk_ch else "미변경"
        await interaction.edit_original_response(
            embed=discord.Embed(
                title="채널 설정 저장 완료",
                description=f"**레벨업 알림**: {lvlup}\n**AFK 채널**: {afk}",
                color=0x67C587,
            ),
            view=None,
        )

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=2)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.edit_message(content="설정을 취소했습니다.", embed=None, view=None)


# ─────────────────────── UI: 메인 설정 패널 ───────────────────────

class LevelSettingsView(discord.ui.View):
    def __init__(self, cog: "Level"):
        super().__init__(timeout=300)
        self.cog = cog

    @discord.ui.button(label="레벨 역할 설정", style=discord.ButtonStyle.primary, emoji="🎭")
    async def role_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not interaction.guild:
            return
        await interaction.response.send_modal(LevelSelectModal(self.cog, interaction.guild))

    @discord.ui.button(label="채널 설정", style=discord.ButtonStyle.secondary, emoji="📢")
    async def channel_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        gid = interaction.guild.id
        lvlup = await asyncio.to_thread(self.cog._db_load_level_channel, str(gid), "level_up_channel_id")
        afk = await asyncio.to_thread(self.cog._db_load_level_channel, str(gid), "afk_channel_id")
        lvlup_text = f"<#{lvlup}>" if lvlup else f"<#{cfg.LEVEL_UP_CHANNEL_ID}> (기본값)"
        afk_text = f"<#{afk}>" if afk else f"<#{cfg.LEVEL_AFK_CHANNEL_ID}> (기본값)"
        embed = discord.Embed(
            title="채널 설정",
            description=f"**레벨업 알림 채널**: {lvlup_text}\n**AFK 채널**: {afk_text}",
            color=0x749FFF,
        ).set_footer(text="변경할 채널 선택 후 저장 버튼을 누르세요.")
        await interaction.followup.send(
            embed=embed,
            view=ChannelSettingsView(self.cog, gid, lvlup, afk),
            ephemeral=True,
        )

    @discord.ui.button(label="현재 설정 보기", style=discord.ButtonStyle.secondary, emoji="📋")
    async def view_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if not interaction.guild:
            return
        await interaction.response.defer(ephemeral=True)
        embed = await _build_full_config_embed(self.cog, interaction.guild)
        await interaction.followup.send(embed=embed, ephemeral=True)


async def _build_full_config_embed(cog: "Level", guild: discord.Guild) -> discord.Embed:
    config = await asyncio.to_thread(cog._db_load_level_role_config, str(guild.id))
    lvlup_ch = await asyncio.to_thread(cog._db_load_level_channel, str(guild.id), "level_up_channel_id")
    afk_ch = await asyncio.to_thread(cog._db_load_level_channel, str(guild.id), "afk_channel_id")

    embed = discord.Embed(title="레벨 시스템 설정 현황", color=0x749FFF)
    lvlup_text = f"<#{lvlup_ch}>" if lvlup_ch else f"<#{cfg.LEVEL_UP_CHANNEL_ID}> (기본값)"
    afk_text = f"<#{afk_ch}>" if afk_ch else f"<#{cfg.LEVEL_AFK_CHANNEL_ID}> (기본값)"
    embed.add_field(name="레벨업 알림 채널", value=lvlup_text, inline=True)
    embed.add_field(name="AFK 채널", value=afk_text, inline=True)

    if not config:
        embed.add_field(name="레벨 역할", value="설정 없음 (기본값 사용 중)", inline=False)
    else:
        for level in sorted(config.keys()):
            lc = config[level]
            add_text = ", ".join(f"<@&{r}>" for r in lc.get("add", [])) or "없음"
            rm_text = ", ".join(f"<@&{r}>" for r in lc.get("remove", [])) or "없음"
            embed.add_field(
                name=f"Lv. {level}",
                value=f"부여: {add_text}\n회수: {rm_text}",
                inline=False,
            )
    return embed


# ─────────────────────── Cog ───────────────────────

class Level(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._runtime_setting_cache: dict[int, dict[str, tuple[str | None, float]]] = {}
        self._level_role_cache: dict[int, tuple[dict[int, dict[str, str]], float]] = {}
        self.update_voice_time.start()
        self.sync_level_roles.start()

    def cog_unload(self):
        if self.update_voice_time.is_running():
            self.update_voice_time.cancel()
        if self.sync_level_roles.is_running():
            self.sync_level_roles.cancel()

    # ── DB helpers ──

    @staticmethod
    def _db_load_level_role_config(guild_id: str) -> dict[int, dict[str, list[str]]]:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT level, add_role_ids, remove_role_ids FROM level_role_config WHERE guild_id = ?",
                (guild_id,),
            )
            rows = cursor.fetchall()
        finally:
            conn.close()
        result: dict[int, dict[str, list[str]]] = {}
        for level, add_raw, rm_raw in rows:
            try:
                add_ids = json.loads(add_raw or "[]")
            except (json.JSONDecodeError, TypeError):
                add_ids = []
            try:
                rm_ids = json.loads(rm_raw or "[]")
            except (json.JSONDecodeError, TypeError):
                rm_ids = []
            result[int(level)] = {"add": add_ids, "remove": rm_ids}
        return result

    @staticmethod
    def _db_save_level_role_config(
        guild_id: str, level: int, add_ids: list[str], remove_ids: list[str]
    ) -> None:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                INSERT OR REPLACE INTO level_role_config (guild_id, level, add_role_ids, remove_role_ids)
                VALUES (?, ?, ?, ?)
                """,
                (guild_id, level, json.dumps(add_ids), json.dumps(remove_ids)),
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _db_load_level_channel(guild_id: str, key: str) -> str | None:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT value FROM level_channel_config WHERE guild_id = ? AND key = ?",
                (guild_id, key),
            )
            row = cursor.fetchone()
            return row[0] if row else None
        finally:
            conn.close()

    @staticmethod
    def _db_save_level_channel(guild_id: str, key: str, value: str) -> None:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT OR REPLACE INTO level_channel_config (guild_id, key, value) VALUES (?, ?, ?)",
                (guild_id, key, value),
            )
            conn.commit()
        finally:
            conn.close()

    # ── channel resolution (DB override → hardcoded fallback) ──

    def _parse_channel_id(self, raw: str | None) -> int | None:
        try:
            return int(raw) if raw else None
        except ValueError:
            return None

    async def _get_level_up_channel_id(self, guild_id: int) -> int | None:
        db_val = await asyncio.to_thread(self._db_load_level_channel, str(guild_id), "level_up_channel_id")
        return self._parse_channel_id(db_val or cfg.LEVEL_UP_CHANNEL_ID)

    async def _get_afk_channel_id(self, guild_id: int) -> int | None:
        db_val = await asyncio.to_thread(self._db_load_level_channel, str(guild_id), "afk_channel_id")
        return self._parse_channel_id(db_val or cfg.LEVEL_AFK_CHANNEL_ID)

    # ── level math ──

    @staticmethod
    def _required_seconds(level: int) -> int:
        if level <= 10:
            return level * 3600
        if level <= 20:
            return 10 * 3600 + (level - 10) * 7200
        if level <= 30:
            return 10 * 3600 + 10 * 7200 + (level - 20) * 10800
        if level <= 40:
            return 10 * 3600 + 10 * 7200 + 10 * 10800 + (level - 30) * 14400
        if level <= 50:
            return 10 * 3600 + 10 * 7200 + 10 * 10800 + 10 * 14400 + (level - 40) * 18000
        if level <= 60:
            return 10 * 3600 + 10 * 7200 + 10 * 10800 + 10 * 14400 + 10 * 18000 + (level - 50) * 21600
        if level <= 70:
            return (
                10 * 3600 + 10 * 7200 + 10 * 10800 + 10 * 14400 + 10 * 18000 + 10 * 21600
                + (level - 60) * 25200
            )
        if level <= 80:
            return (
                10 * 3600 + 10 * 7200 + 10 * 10800 + 10 * 14400 + 10 * 18000 + 10 * 21600 + 10 * 25200
                + (level - 70) * 28800
            )
        if level <= 90:
            return (
                10 * 3600 + 10 * 7200 + 10 * 10800 + 10 * 14400 + 10 * 18000 + 10 * 21600 + 10 * 25200
                + 10 * 28800 + (level - 80) * 32400
            )
        if level <= 100:
            return (
                10 * 3600 + 10 * 7200 + 10 * 10800 + 10 * 14400 + 10 * 18000 + 10 * 21600 + 10 * 25200
                + 10 * 28800 + 10 * 32400 + (level - 90) * 36000
            )
        return (
            10 * 3600 + 10 * 7200 + 10 * 10800 + 10 * 14400 + 10 * 18000 + 10 * 21600 + 10 * 25200
            + 10 * 28800 + 10 * 32400 + 10 * 36000 + (level - 100) * 43200
        )

    # ── hardcoded fallback role helpers ──

    async def _get_level_role_records_cached(self, guild_id: int) -> dict[int, dict[str, str]]:
        now = time.monotonic()
        cached = self._level_role_cache.get(guild_id)
        if cached and cached[1] > now:
            return cached[0]
        records = {
            int(level): {"role_id": str(data.get("role_id", "")), "role_name": str(data.get("role_name", ""))}
            for level, data in cfg.LEVEL_ROLE_REWARDS.items()
        }
        self._level_role_cache[guild_id] = (records, now + LEVEL_CACHE_TTL_SECONDS)
        return records

    async def _level_role_config(self, guild_id: int, level: int) -> tuple[str | None, str | None, bool]:
        records = await self._get_level_role_records_cached(guild_id)
        if level in records:
            rec = records[level]
            return rec.get("role_name") or None, rec.get("role_id") or None, True
        return None, None, False

    async def _ensure_level_role(self, guild: discord.Guild, level: int) -> discord.Role | None:
        role_name, role_id, _ = await self._level_role_config(guild.id, level)
        if not role_name:
            return None
        role: discord.Role | None = None
        if role_id:
            try:
                role = guild.get_role(int(role_id))
            except ValueError:
                role = None
        if role is None:
            role = discord.utils.get(guild.roles, name=role_name)
        if role is None:
            try:
                role = await guild.create_role(name=role_name, reason=f"레벨 {level} 역할 자동 생성")
            except (discord.Forbidden, discord.HTTPException):
                return None
        elif role.name != role_name:
            # ID로 찾았지만 이름이 다르면 설정된 이름으로 업데이트
            try:
                await role.edit(name=role_name, reason=f"레벨 {level} 역할 이름 자동 동기화")
            except (discord.Forbidden, discord.HTTPException):
                pass
        return role

    # ── voice time sync ──

    @staticmethod
    def _update_voice_time_sync(active_member_ids_by_guild: dict[int, list[int]]) -> list[tuple[int, int, int]]:
        level_up_events: list[tuple[int, int, int]] = []
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            for guild_id_int, member_ids in active_member_ids_by_guild.items():
                if not member_ids:
                    continue
                guild_id = str(guild_id_int)
                member_id_set = {str(mid) for mid in member_ids}
                cursor.execute("SELECT user_id, time, level FROM levels WHERE guild_id = ?", (guild_id,))
                rows = cursor.fetchall()
                level_map: dict[str, tuple[int, int]] = {
                    str(uid): (int(t or 0), int(lv or 1))
                    for uid, t, lv in rows
                }
                for user_id in member_id_set:
                    time_spent, level = level_map.get(user_id, (0, 1))
                    old_level = level
                    time_spent += LEVEL_TICK_SECONDS
                    while time_spent >= Level._required_seconds(level + 1):
                        level += 1
                    cursor.execute(
                        "UPDATE levels SET time = ?, level = ? WHERE user_id = ? AND guild_id = ?",
                        (time_spent, level, user_id, guild_id),
                    )
                    if cursor.rowcount == 0:
                        cursor.execute(
                            "INSERT INTO levels (user_id, guild_id, time, level) VALUES (?, ?, ?, ?)",
                            (user_id, guild_id, time_spent, level),
                        )
                    if level > old_level:
                        for gained in range(old_level + 1, level + 1):
                            level_up_events.append((guild_id_int, int(user_id), gained))
            conn.commit()
            return level_up_events
        finally:
            conn.close()

    @tasks.loop(seconds=LEVEL_ROLE_SYNC_SECONDS)
    async def sync_level_roles(self):
        for guild in self.bot.guilds:
            records = {
                int(lv): {"role_id": str(d.get("role_id", "")), "role_name": str(d.get("role_name", ""))}
                for lv, d in cfg.LEVEL_ROLE_REWARDS.items()
            }
            self._level_role_cache[guild.id] = (records, time.monotonic() + LEVEL_CACHE_TTL_SECONDS)
            for lv, rec in records.items():
                if (rec.get("role_name") or "").strip():
                    await self._ensure_level_role(guild, lv)

    @sync_level_roles.before_loop
    async def before_sync_level_roles(self):
        await self.bot.wait_until_ready()

    @tasks.loop(seconds=LEVEL_TICK_SECONDS)
    async def update_voice_time(self):
        active_member_ids_by_guild: dict[int, list[int]] = {}
        member_lookup: dict[tuple[int, int], discord.Member] = {}

        for guild in self.bot.guilds:
            afk_channel_id = await self._get_afk_channel_id(guild.id)
            afk_channel = guild.get_channel(afk_channel_id) if afk_channel_id else None
            active_ids: list[int] = []
            for member in guild.members:
                if member.bot:
                    continue
                if not member.voice or not member.voice.channel:
                    continue
                if afk_channel and member.voice.channel == afk_channel:
                    continue
                active_ids.append(member.id)
                member_lookup[(guild.id, member.id)] = member
            if active_ids:
                active_member_ids_by_guild[guild.id] = active_ids

        level_up_events = await asyncio.to_thread(self._update_voice_time_sync, active_member_ids_by_guild)

        for guild_id, member_id, gained_level in level_up_events:
            member = member_lookup.get((guild_id, member_id))
            if member is None:
                guild = self.bot.get_guild(guild_id)
                if guild is None:
                    continue
                member = guild.get_member(member_id)
                if member is None:
                    continue
            await self.handle_level_rewards(member, gained_level)
            level_up_channel_id = await self._get_level_up_channel_id(member.guild.id)
            level_up_channel = self.bot.get_channel(level_up_channel_id) if level_up_channel_id else None
            if gained_level % 10 != 0 and level_up_channel:
                embed = discord.Embed(
                    description=f"**{member.display_name}** 님이 **{gained_level}레벨**이 되었습니다!",
                    color=0x5865F2,
                )
                try:
                    from cogs.job import jobs_unlocked_at
                    unlocked = jobs_unlocked_at(gained_level)
                    if unlocked:
                        unlock_str = "  ".join(f"{j['emoji']} **{j['name']}**" for _, j in unlocked)
                        embed.add_field(name="🆕 해금된 직업", value=unlock_str, inline=False)
                except Exception:
                    pass
                embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
                await level_up_channel.send(embed=embed)

    @update_voice_time.before_loop
    async def before_update_voice_time(self):
        await self.bot.wait_until_ready()

    # ── points ──

    @staticmethod
    def _award_points(guild_id: str, user_id: str, amount: int) -> int:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT points FROM points WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
            row = cursor.fetchone()
            current = int(row[0]) if row else 0
            current += amount
            cursor.execute(
                "UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?",
                (current, guild_id, user_id),
            )
            if cursor.rowcount == 0:
                cursor.execute(
                    "INSERT INTO points (guild_id, user_id, points) VALUES (?, ?, ?)",
                    (guild_id, user_id, current),
                )
            conn.commit()
            return current
        finally:
            conn.close()

    # ── level rewards ──

    async def handle_level_rewards(self, member: discord.Member, level: int):
        guild_id = str(member.guild.id)
        user_id = str(member.id)

        points_reward = POINTS_AWARDED.get(level)
        if points_reward:
            await asyncio.to_thread(self._award_points, guild_id, user_id, points_reward)

        db_config = await asyncio.to_thread(self._db_load_level_role_config, guild_id)
        level_cfg = db_config.get(level)

        roles_added: list[discord.Role] = []
        roles_removed: list[discord.Role] = []
        keep_role_ids = {str(rid) for rid in cfg.LEVEL_ROLE_KEEP_AT.get(level, [])}

        if level_cfg:
            for rid in level_cfg.get("remove", []):
                if str(rid) in keep_role_ids:
                    continue
                try:
                    role = member.guild.get_role(int(rid))
                except (ValueError, TypeError):
                    role = None
                if role and role in member.roles:
                    try:
                        await member.remove_roles(role, reason=f"레벨 {level} 역할 교체")
                        roles_removed.append(role)
                    except (discord.Forbidden, discord.HTTPException):
                        pass

            for rid in level_cfg.get("add", []):
                try:
                    role = member.guild.get_role(int(rid))
                except (ValueError, TypeError):
                    role = None
                if role and role not in member.roles:
                    try:
                        await member.add_roles(role, reason=f"레벨 {level} 보상")
                        roles_added.append(role)
                    except (discord.Forbidden, discord.HTTPException):
                        pass
        else:
            role = await self._ensure_level_role(member.guild, level)
            if role and role not in member.roles:
                try:
                    await member.add_roles(role, reason=f"레벨 {level} 보상")
                    roles_added.append(role)
                except (discord.Forbidden, discord.HTTPException):
                    pass

            # 현재 레벨보다 낮은 레벨 역할 제거
            for prev_level, prev_data in cfg.LEVEL_ROLE_REWARDS.items():
                if prev_level >= level:
                    continue
                try:
                    prev_role = member.guild.get_role(int(prev_data["role_id"]))
                except (ValueError, TypeError):
                    prev_role = None
                if prev_role and prev_role in member.roles:
                    try:
                        await member.remove_roles(prev_role, reason=f"레벨 {level} 역할 교체 (이전 레벨 {prev_level} 제거)")
                        roles_removed.append(prev_role)
                    except (discord.Forbidden, discord.HTTPException):
                        pass

        # 하드코딩 제거 목록 처리 (DB 설정 여부와 무관하게 항상 적용)
        removed_newcomer = False
        for rid in cfg.LEVEL_ROLE_REMOVE_AT.get(level, []):
            try:
                rm_role = member.guild.get_role(int(rid))
            except (ValueError, TypeError):
                rm_role = None
            if rm_role and rm_role in member.roles:
                try:
                    await member.remove_roles(rm_role, reason=f"레벨 {level} 자동 역할 제거")
                    if rm_role not in roles_removed:
                        roles_removed.append(rm_role)
                    removed_newcomer = True
                except (discord.Forbidden, discord.HTTPException):
                    pass

        for rid in cfg.LEVEL_ROLE_KEEP_AT.get(level, []):
            try:
                keep_role = member.guild.get_role(int(rid))
            except (ValueError, TypeError):
                keep_role = None
            if keep_role and keep_role not in member.roles:
                try:
                    await member.add_roles(keep_role, reason=f"레벨 {level} 서버원 역할 유지 보정")
                    if keep_role not in roles_added:
                        roles_added.append(keep_role)
                except (discord.Forbidden, discord.HTTPException):
                    pass

        # 신성 역할 제거 시 닉네임을 탐험가 포맷으로 자동 업데이트
        if removed_newcomer:
            current_nick = member.nick or ""
            middle = _strip_nick_decoration(current_nick)
            if middle:
                new_nick = f"{cfg.CREW_PREFIX}{middle}{cfg.CREW_SUFFIX}"
                if len(new_nick) <= 32:
                    try:
                        await member.edit(nick=new_nick, reason=f"레벨 {level}: 탐험가 닉네임 포맷 자동 전환")
                    except (discord.Forbidden, discord.HTTPException):
                        pass

        if level % 10 == 0:
            level_up_channel_id = await self._get_level_up_channel_id(member.guild.id)
            level_up_channel = self.bot.get_channel(level_up_channel_id) if level_up_channel_id else None
            if level_up_channel:
                if level == 10:
                    embed = discord.Embed(
                        title="🌟 탐험가 승격",
                        description=(
                            f"**{member.display_name}** 님이 **10레벨**을 달성했습니다!\n"
                            "🌑 신성 역할을 벗어나 🌟 탐험가로 거듭났습니다."
                        ),
                        color=0xF1C40F,
                    )
                else:
                    role_info = cfg.LEVEL_ROLE_REWARDS.get(level, {})
                    role_name = role_info.get("role_name", f"Lv.{level}")
                    embed = discord.Embed(
                        title=f"🎉 레벨 달성",
                        description=(
                            f"**{member.display_name}** 님이 **{level}레벨**을 달성해\n"
                            f"**{role_name}** 역할을 받았습니다!"
                        ),
                        color=0x749FFF,
                    )
                if points_reward:
                    embed.add_field(name="포인트 보상", value=f"**{points_reward:,}** 포인트", inline=True)
                if roles_added:
                    embed.add_field(name="획득 역할", value=" ".join(r.mention for r in roles_added), inline=True)
                non_newcomer_removed = [r for r in roles_removed if str(r.id) != cfg.NEWCOMER_ROLE_ID]
                if non_newcomer_removed:
                    embed.add_field(name="회수 역할", value=" ".join(r.mention for r in non_newcomer_removed), inline=True)
                try:
                    from cogs.job import jobs_unlocked_at
                    unlocked = jobs_unlocked_at(level)
                    if unlocked:
                        unlock_str = "  ".join(f"{j['emoji']} **{j['name']}**" for _, j in unlocked)
                        embed.add_field(name="🆕 해금된 직업", value=unlock_str, inline=False)
                except Exception:
                    pass
                embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
                await level_up_channel.send(embed=embed)

    # ── commands ──

    @commands.command(name="레벨")
    async def check_level(self, ctx: commands.Context):
        if not ctx.guild:
            await ctx.send("서버 안에서만 사용할 수 있습니다.")
            return
        required_channel_id = await self._get_level_up_channel_id(ctx.guild.id)
        if required_channel_id and ctx.channel.id != required_channel_id:
            await ctx.send(f"레벨 명령어는 <#{required_channel_id}> 채널에서만 사용할 수 있습니다.")
            return

        guild_id = str(ctx.guild.id)
        user_id = str(ctx.author.id)
        row = await asyncio.to_thread(self._get_level_row, user_id, guild_id)

        if row is None:
            await ctx.send("아직 음성 채널 활동 기록이 없습니다.")
            return

        total_seconds, level = int(row[0]), int(row[1])
        days, remainder = divmod(total_seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)

        embed = discord.Embed(title=f"{ctx.author.display_name}님의 레벨", color=0x749FFF)
        embed.add_field(name="레벨", value=f"{level} Lv", inline=True)
        embed.add_field(name="총 음성 시간", value=f"{days}일 {hours}시간 {minutes}분 {seconds}초", inline=True)
        await ctx.send(embed=embed)

    @staticmethod
    def _get_level_row(user_id: str, guild_id: str) -> tuple[Any, Any] | None:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT time, level FROM levels WHERE user_id = ? AND guild_id = ?", (user_id, guild_id))
            return cursor.fetchone()
        finally:
            conn.close()

    @discord.app_commands.command(name="레벨설정", description="레벨 시스템 설정 패널을 엽니다.")
    @discord.app_commands.guild_only()
    @discord.app_commands.default_permissions(administrator=True)
    async def level_settings_slash(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버 안에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("관리자만 사용할 수 있습니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        embed = await _build_full_config_embed(self, interaction.guild)
        embed.set_footer(text="버튼을 눌러 설정을 변경하세요.")
        await interaction.followup.send(embed=embed, view=LevelSettingsView(self), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Level(bot))
