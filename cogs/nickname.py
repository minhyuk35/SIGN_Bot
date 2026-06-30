# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime, timedelta

import discord
from discord.ext import commands

from . import hardcoded_config as cfg
from .database import get_db_connection
from .nick_format import strip_nick_decoration

MAX_NICKNAME_LENGTH = 14   # 가운데 이름 글자 수 제한
COOLDOWN_DAYS = 7


# ── DB helpers ────────────────────────────────────────────────────────────────

def can_change_nickname(guild_id: str, user_id: str) -> tuple[bool, int]:
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT next_allowed_date FROM cooldowns "
            "WHERE guild_id = ? AND user_id = ? AND command_name = 'nickname_change'",
            (guild_id, user_id),
        )
        result = cursor.fetchone()
        if result and result[0]:
            next_date = datetime.strptime(str(result[0]), "%Y-%m-%d").date()
            today = datetime.now().date()
            if today < next_date:
                return False, (next_date - today).days
        return True, 0
    finally:
        conn.close()


def update_nickname_cooldown(guild_id: str, user_id: str) -> None:
    conn = get_db_connection()
    cursor = conn.cursor()
    next_allowed = (datetime.now() + timedelta(days=COOLDOWN_DAYS)).date()
    try:
        cursor.execute(
            """
            INSERT INTO cooldowns (guild_id, user_id, command_name, next_allowed_date)
            VALUES (?, ?, 'nickname_change', ?)
            ON CONFLICT(guild_id, user_id, command_name)
            DO UPDATE SET next_allowed_date = excluded.next_allowed_date
            """,
            (guild_id, user_id, next_allowed),
        )
        conn.commit()
    finally:
        conn.close()


# ── Role-based prefix/suffix ──────────────────────────────────────────────────

def _get_prefix_suffix(member: discord.Member) -> tuple[str, str] | None:
    """
    역할에 따라 적절한 (접두어, 접미어)를 반환합니다.
    신성/탐험가 역할이 없으면 None을 반환해 변경을 차단합니다.
    """
    member_role_ids = {r.id for r in member.roles}
    newcomer_id = cfg.optional_int(cfg.NEWCOMER_ROLE_ID)
    crew_id     = cfg.optional_int(cfg.CREW_ROLE_ID)

    if newcomer_id and newcomer_id in member_role_ids:
        return str(cfg.NEWCOMER_PREFIX), str(cfg.NEWCOMER_SUFFIX)
    if crew_id and crew_id in member_role_ids:
        return str(cfg.CREW_PREFIX), str(cfg.CREW_SUFFIX)
    return None  # 미인증 등 — 변경 불가


# ── Embed builder ─────────────────────────────────────────────────────────────

def _build_confirm_embed(
    member: discord.Member,
    desired: str,
    prefix: str,
    suffix: str,
) -> discord.Embed:
    full = f"{prefix}{desired}{suffix}"
    embed = discord.Embed(
        title="닉네임 변경 확인",
        description="변경될 닉네임이 아래 형식이 맞나요?",
        color=0x8BB6FF,
    )
    embed.add_field(name="현재 닉네임", value=f"`{member.display_name}`", inline=False)
    embed.add_field(name="변경될 닉네임", value=f"`{full}`", inline=False)
    embed.set_footer(text="60초 내 응답하지 않으면 자동 취소됩니다.")
    return embed


# ── Modal: 수정 ───────────────────────────────────────────────────────────────

class NicknameEditModal(discord.ui.Modal, title="닉네임 수정"):
    def __init__(self, parent: "NicknameConfirmView") -> None:
        super().__init__()
        self.parent = parent
        self.name_input = discord.ui.TextInput(
            label="변경할 이름",
            default=parent.desired,
            max_length=MAX_NICKNAME_LENGTH,
            required=True,
        )
        self.add_item(self.name_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        new_name = strip_nick_decoration(str(self.name_input.value))
        if not new_name:
            await interaction.response.send_message("이름을 입력해주세요.", ephemeral=True)
            return
        full = f"{self.parent.prefix}{new_name}{self.parent.suffix}"
        if len(full) > 32:
            await interaction.response.send_message(
                f"접두어/접미어 포함 시 {len(full)}자로 32자를 초과합니다.", ephemeral=True
            )
            return
        self.parent.desired = new_name
        embed = _build_confirm_embed(self.parent.member, new_name, self.parent.prefix, self.parent.suffix)
        await interaction.response.edit_message(embed=embed, view=self.parent)


# ── View: 확인 / 수정 / 취소 ──────────────────────────────────────────────────

class NicknameConfirmView(discord.ui.View):
    def __init__(
        self,
        member: discord.Member,
        desired: str,
        prefix: str,
        suffix: str,
    ) -> None:
        super().__init__(timeout=60)
        self.member = member
        self.desired = desired
        self.prefix = prefix
        self.suffix = suffix
        self.message: discord.Message | None = None

    async def _guard(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.member.id:
            await interaction.response.send_message("본인의 확인 버튼만 누를 수 있습니다.", ephemeral=True)
            return False
        return True

    async def _cleanup(self, delay: float = 4.0) -> None:
        if self.message:
            try:
                await self.message.delete(delay=delay)
            except (discord.NotFound, discord.HTTPException):
                pass

    @discord.ui.button(label="확인", style=discord.ButtonStyle.success, emoji="✅")
    async def confirm(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not await self._guard(interaction):
            return

        can, days = can_change_nickname(str(self.member.guild.id), str(self.member.id))
        if not can:
            next_date = datetime.now().date() + timedelta(days=days)
            await interaction.response.edit_message(
                content=f"닉네임 변경은 {days}일 후 ({next_date}) 에 가능합니다.",
                embed=None, view=None,
            )
            await self._cleanup()
            self.stop()
            return

        full = f"{self.prefix}{self.desired}{self.suffix}"
        if len(full) > 32:
            await interaction.response.edit_message(
                content="접두어/접미어 포함 시 32자를 초과합니다. 이름을 줄여주세요.",
                embed=None, view=None,
            )
            await self._cleanup()
            self.stop()
            return

        try:
            await self.member.edit(nick=full)
        except discord.Forbidden:
            await interaction.response.edit_message(
                content="봇에 닉네임 변경 권한이 없습니다.", embed=None, view=None,
            )
            await self._cleanup()
            self.stop()
            return
        except discord.HTTPException:
            await interaction.response.edit_message(
                content="닉네임 변경 중 오류가 발생했습니다.", embed=None, view=None,
            )
            await self._cleanup()
            self.stop()
            return

        update_nickname_cooldown(str(self.member.guild.id), str(self.member.id))
        next_date = datetime.now().date() + timedelta(days=COOLDOWN_DAYS)

        embed = discord.Embed(
            title="✅ 닉네임 변경 완료",
            description=f"새 닉네임: **{full}**",
            color=0x67C587,
        )
        embed.set_footer(text=f"다음 변경 가능일: {next_date}")
        await interaction.response.edit_message(embed=embed, view=None)
        await self._cleanup(delay=6.0)
        self.stop()

    @discord.ui.button(label="수정", style=discord.ButtonStyle.secondary, emoji="✏️")
    async def edit(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.send_modal(NicknameEditModal(self))

    @discord.ui.button(label="취소", style=discord.ButtonStyle.danger, emoji="✕")
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.edit_message(
            content="닉네임 변경을 취소했습니다.", embed=None, view=None,
        )
        await self._cleanup(delay=3.0)
        self.stop()

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(content="(닉네임 변경 시간 초과)", embed=None, view=None)
                await self.message.delete(delay=3.0)
            except (discord.NotFound, discord.HTTPException):
                pass


# ── Cog ───────────────────────────────────────────────────────────────────────

class Nickname(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild:
            return

        channel_id = cfg.optional_int(cfg.NICKNAME_COMMAND_CHANNEL_ID)
        if not channel_id or message.channel.id != channel_id:
            return

        # 입력된 이름 추출 (첫 단어)
        desired_raw = message.content.strip().split(maxsplit=1)[0] if message.content.strip() else ""
        desired = strip_nick_decoration(desired_raw)
        if not desired:
            reply = await message.reply("변경할 이름을 입력해 주세요. (공백 없이)")
            await reply.delete(delay=5)
            try:
                await message.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return

        if len(desired) > MAX_NICKNAME_LENGTH:
            reply = await message.reply(f"이름은 최대 {MAX_NICKNAME_LENGTH}자까지 가능합니다.")
            await reply.delete(delay=5)
            try:
                await message.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return

        member = message.author
        if not isinstance(member, discord.Member):
            return

        fmt = _get_prefix_suffix(member)
        if fmt is None:
            reply = await message.reply("자기소개를 완료한 후 닉네임을 변경할 수 있습니다.")
            await reply.delete(delay=5)
            try:
                await message.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return
        prefix, suffix = fmt
        full = f"{prefix}{desired}{suffix}"

        if len(full) > 32:
            reply = await message.reply(
                f"접두어/접미어 포함 시 {len(full)}자로 32자를 초과합니다. 이름을 줄여주세요."
            )
            await reply.delete(delay=6)
            try:
                await message.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return

        # 원래 메시지 삭제
        try:
            await message.delete()
        except (discord.Forbidden, discord.HTTPException):
            pass

        embed = _build_confirm_embed(member, desired, prefix, suffix)
        view = NicknameConfirmView(member, desired, prefix, suffix)

        sent = await message.channel.send(
            content=f"{member.mention}",
            embed=embed,
            view=view,
            allowed_mentions=discord.AllowedMentions(users=True),
        )
        view.message = sent


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Nickname(bot))
