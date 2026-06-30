from __future__ import annotations

import asyncio
import time

import discord
from discord.ext import commands

from . import hardcoded_config as cfg


class VoiceNameModal(discord.ui.Modal):
    def __init__(self, view: "VoiceControlView"):
        super().__init__(title="방 이름 변경")
        self.control_view = view
        self.name_input = discord.ui.TextInput(
            label="새 방 이름",
            placeholder="예: 민혁의 작업방",
            max_length=100,
            required=True,
        )
        self.add_item(self.name_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        channel = await self.control_view.resolve_channel(interaction)
        if channel is None:
            return

        new_name = str(self.name_input.value).strip()
        if not new_name:
            await interaction.response.send_message("방 이름을 입력해 주세요.", ephemeral=True)
            return

        try:
            await channel.edit(name=new_name, reason=f"음성방 설정 변경: {interaction.user}")
        except discord.Forbidden:
            await interaction.response.send_message("봇에 음성방 이름 변경 권한이 없습니다.", ephemeral=True)
            return
        except discord.HTTPException:
            await interaction.response.send_message("방 이름 변경 중 오류가 발생했습니다.", ephemeral=True)
            return

        await interaction.response.send_message(f"방 이름을 `{new_name}`으로 변경했습니다.", ephemeral=True)


class VoiceLimitModal(discord.ui.Modal):
    def __init__(self, view: "VoiceControlView"):
        super().__init__(title="인원 수 제한")
        self.control_view = view
        self.limit_input = discord.ui.TextInput(
            label="인원 수 제한",
            placeholder="0은 제한 없음, 1~99 입력",
            max_length=2,
            required=True,
        )
        self.add_item(self.limit_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        channel = await self.control_view.resolve_channel(interaction)
        if channel is None:
            return

        raw = str(self.limit_input.value).strip()
        if not raw.isdigit():
            await interaction.response.send_message("인원 수는 숫자로 입력해 주세요.", ephemeral=True)
            return

        limit = int(raw)
        if limit < 0 or limit > 99:
            await interaction.response.send_message("인원 수는 0~99 사이로 입력해 주세요.", ephemeral=True)
            return

        try:
            await channel.edit(user_limit=limit, reason=f"음성방 설정 변경: {interaction.user}")
        except discord.Forbidden:
            await interaction.response.send_message("봇에 음성방 인원 제한 변경 권한이 없습니다.", ephemeral=True)
            return
        except discord.HTTPException:
            await interaction.response.send_message("인원 제한 변경 중 오류가 발생했습니다.", ephemeral=True)
            return

        message = "인원 제한을 해제했습니다." if limit == 0 else f"인원 제한을 `{limit}`명으로 변경했습니다."
        await interaction.response.send_message(message, ephemeral=True)


class VoiceStatusModal(discord.ui.Modal):
    def __init__(self, view: "VoiceControlView"):
        super().__init__(title="채널 상태 메시지")
        self.control_view = view
        self.status_input = discord.ui.TextInput(
            label="상태 메시지",
            placeholder="비워두면 상태 메시지를 제거합니다.",
            style=discord.TextStyle.paragraph,
            max_length=500,
            required=False,
        )
        self.add_item(self.status_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        channel = await self.control_view.resolve_channel(interaction)
        if channel is None:
            return

        status = str(self.status_input.value or "").strip() or None
        try:
            await channel.edit(status=status, reason=f"음성방 상태 메시지 변경: {interaction.user}")
        except TypeError:
            await interaction.response.send_message("현재 discord.py 버전에서 채널 상태 메시지 변경을 지원하지 않습니다.", ephemeral=True)
            return
        except discord.Forbidden:
            await interaction.response.send_message("봇에 채널 상태 메시지 변경 권한이 없습니다.", ephemeral=True)
            return
        except discord.HTTPException:
            await interaction.response.send_message("채널 상태 메시지 변경 중 오류가 발생했습니다.", ephemeral=True)
            return

        message = "채널 상태 메시지를 제거했습니다." if status is None else "채널 상태 메시지를 변경했습니다."
        await interaction.response.send_message(message, ephemeral=True)


class VoiceControlView(discord.ui.View):
    def __init__(self, owner_id: int, channel_id: int):
        super().__init__(timeout=None)
        self.owner_id = owner_id
        self.channel_id = channel_id

    async def resolve_channel(self, interaction: discord.Interaction) -> discord.VoiceChannel | None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("이 방을 생성한 사람만 사용할 수 있습니다.", ephemeral=True)
            return None
        if not interaction.guild:
            await interaction.response.send_message("서버 안에서만 사용할 수 있습니다.", ephemeral=True)
            return None

        channel = interaction.guild.get_channel(self.channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            await interaction.response.send_message("음성방을 찾지 못했습니다.", ephemeral=True)
            return None
        return channel

    @discord.ui.button(label="방 이름 변경", style=discord.ButtonStyle.primary)
    async def rename_channel(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if await self.resolve_channel(interaction) is None:
            return
        await interaction.response.send_modal(VoiceNameModal(self))

    @discord.ui.button(label="인원 제한", style=discord.ButtonStyle.secondary)
    async def limit_channel(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if await self.resolve_channel(interaction) is None:
            return
        await interaction.response.send_modal(VoiceLimitModal(self))

    @discord.ui.button(label="상태 메시지", style=discord.ButtonStyle.secondary)
    async def status_channel(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if await self.resolve_channel(interaction) is None:
            return
        await interaction.response.send_modal(VoiceStatusModal(self))


class VoiceChannel(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cache_ttl_seconds = 60
        self._feature_cache: dict[int, tuple[bool, float]] = {}
        self._plan_limit_cache: dict[int, tuple[int, float]] = {}
        self._configured_pairs_cache: dict[int, tuple[list[tuple[int, int]], float]] = {}
        self._member_create_locks: dict[tuple[int, int], asyncio.Lock] = {}

    async def _plan_voice_slot_limit(self, guild_id: int) -> int:
        return 3

    async def _configured_pairs(self, guild: discord.Guild) -> list[tuple[int, int]]:
        now = time.monotonic()
        cached = self._configured_pairs_cache.get(guild.id)
        if cached and cached[1] > now:
            return cached[0]

        pairs: list[tuple[int, int]] = []
        max_slots = await self._plan_voice_slot_limit(guild.id)
        for idx, (lobby_raw, category_raw) in enumerate(cfg.VOICE_CHANNEL_PAIRS, start=1):
            if idx > max_slots:
                break

            lobby_id = cfg.optional_int(lobby_raw)
            category_id = cfg.optional_int(category_raw)

            if lobby_id and category_id:
                pairs.append((lobby_id, category_id))

        self._configured_pairs_cache[guild.id] = (pairs, now + self._cache_ttl_seconds)
        return pairs

    async def _create_voice_channel(self, member: discord.Member, category_id: int, channel_name: str):
        category = discord.utils.get(member.guild.categories, id=category_id)
        if category is None:
            return None

        new_channel = await member.guild.create_voice_channel(name=channel_name, category=category)
        await member.move_to(new_channel)
        await self._send_voice_control_panel(new_channel, member)
        return new_channel

    async def _send_voice_control_panel(self, channel: discord.VoiceChannel, owner: discord.Member) -> None:
        embed = discord.Embed(
            title="음성방 설정",
            description="아래 버튼으로 이 음성방을 설정할 수 있습니다.",
            color=0x5B8DEF,
        )
        embed.add_field(name="생성자", value=owner.mention, inline=True)
        embed.add_field(name="현재 방 이름", value=channel.name, inline=True)
        embed.add_field(name="인원 제한", value="제한 없음" if channel.user_limit == 0 else f"{channel.user_limit}명", inline=True)
        embed.set_footer(text="이 패널은 방 생성자만 사용할 수 있습니다.")

        try:
            await channel.send(
                content=owner.mention,
                embed=embed,
                view=VoiceControlView(owner.id, channel.id),
                allowed_mentions=discord.AllowedMentions(users=True),
            )
        except (discord.Forbidden, discord.HTTPException):
            return

    async def _feature_enabled(self, guild_id: int) -> bool:
        return True

    def _get_member_lock(self, guild_id: int, member_id: int) -> asyncio.Lock:
        key = (guild_id, member_id)
        lock = self._member_create_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._member_create_locks[key] = lock
        return lock

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        if member.bot:
            return
        if before.channel == after.channel:
            return
        if not await self._feature_enabled(member.guild.id):
            return

        configured_pairs = await self._configured_pairs(member.guild)
        if not configured_pairs:
            return

        configured_map = {lobby_id: category_id for lobby_id, category_id in configured_pairs}
        configured_lobbies = set(configured_map.keys())
        configured_categories = set(configured_map.values())

        if after.channel:
            target_category_id = configured_map.get(after.channel.id)
            if target_category_id:
                member_lock = self._get_member_lock(member.guild.id, member.id)
                async with member_lock:
                    current_channel = member.voice.channel if member.voice else None
                    if current_channel is None or current_channel.id != after.channel.id:
                        return
                    await self._create_voice_channel(member, target_category_id, f"{member.display_name}의 음성방")

        if before.channel and before.channel != after.channel:
            category_id = before.channel.category.id if before.channel.category else None
            if (
                category_id in configured_categories
                and len(before.channel.members) == 0
                and before.channel.id not in configured_lobbies
            ):
                await before.channel.delete(reason="빈 임시 음성방 정리")


async def setup(bot: commands.Bot):
    await bot.add_cog(VoiceChannel(bot))
