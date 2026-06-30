from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import discord
from discord import app_commands
from discord.ext import commands

from . import hardcoded_config as cfg

try:
    GAME_ROOM_CATEGORY_ID = int(cfg.GAME_ROOM_CATEGORY_ID)
except (ValueError, TypeError, AttributeError):
    GAME_ROOM_CATEGORY_ID = 1232559964522807377

MIN_CAP = 2
MAX_CAP = 25
DEFAULT_CAP = 8
MAX_ROOMS = 10  # 동시에 열 수 있는 방 수

ROLE_PREFIX = "🎮 게임방 "
CHANNEL_PREFIX = "게임방-"


@dataclass
class Room:
    number: int
    guild_id: int
    host_id: int
    capacity: int
    role_id: int = 0
    channel_id: int = 0
    members: set[int] = field(default_factory=set)
    started: bool = False
    closed: bool = False
    panel_message: discord.Message | None = None
    channel_message: discord.Message | None = None  # 생성된 채널 안 임베드(인원/상태 반영)


def _clamp_capacity(value: int) -> int:
    return max(MIN_CAP, min(MAX_CAP, value))


# ─── 입장 패널 임베드 ───────────────────────────────────────────────────────────
def _room_embed(room: Room) -> discord.Embed:
    if room.closed:
        status, color = "⚫ 닫힘", 0x95A5A6
    elif room.started:
        status, color = "🔴 진행 중", 0xE74C3C
    else:
        status, color = "🟢 입장 가능", 0x2ECC71
    embed = discord.Embed(title=f"🎮 게임방 {room.number}", color=color)
    embed.add_field(name="방장", value=f"<@{room.host_id}>", inline=True)
    embed.add_field(name="인원", value=f"**{len(room.members)} / {room.capacity}**", inline=True)
    embed.add_field(name="상태", value=status, inline=True)
    if room.channel_id:
        embed.add_field(name="채널", value=f"<#{room.channel_id}>", inline=False)
    embed.set_footer(text="입장: 누구나 · 퇴장: 본인 · 시작/방 닫기: 방장")
    return embed


class RoomPanelView(discord.ui.View):
    """방마다 붙는 입장/퇴장/시작/닫기 버튼 (인메모리, timeout 없음)."""

    def __init__(self, cog: "GameRoom", number: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.number = number

    @discord.ui.button(label="입장", emoji="✅", style=discord.ButtonStyle.success)
    async def join(self, interaction: discord.Interaction, _: discord.ui.Button):
        await self.cog._btn_join(interaction, self.number)

    @discord.ui.button(label="퇴장", emoji="🚪", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction: discord.Interaction, _: discord.ui.Button):
        await self.cog._btn_leave(interaction, self.number)

    @discord.ui.button(label="시작", emoji="▶️", style=discord.ButtonStyle.primary)
    async def start(self, interaction: discord.Interaction, _: discord.ui.Button):
        await self.cog._btn_start(interaction, self.number)

    @discord.ui.button(label="방 닫기", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def close(self, interaction: discord.Interaction, _: discord.ui.Button):
        await self.cog._btn_close(interaction, self.number)


# ─── 생성 패널(티켓형) ──────────────────────────────────────────────────────────
class RoomCreateModal(discord.ui.Modal):
    def __init__(self, cog: "GameRoom"):
        super().__init__(title="게임방 만들기")
        self.cog = cog
        self.cap_input = discord.ui.TextInput(
            label="최대 인원",
            placeholder=f"{MIN_CAP} ~ {MAX_CAP} (기본 {DEFAULT_CAP})",
            default=str(DEFAULT_CAP),
            max_length=2,
            required=True,
        )
        self.add_item(self.cap_input)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            capacity = _clamp_capacity(int(str(self.cap_input.value).strip()))
        except ValueError:
            await interaction.response.send_message("인원은 숫자로 입력해 주세요.", ephemeral=True)
            return
        await self.cog._create_room_interaction(interaction, capacity)


class RoomLobbyPanelView(discord.ui.View):
    """관리자가 게시하는 영구 '방 만들기' 패널 버튼."""

    def __init__(self, cog: "GameRoom"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="방 만들기", emoji="🎮", style=discord.ButtonStyle.success, custom_id="gameroom:create")
    async def create(self, interaction: discord.Interaction, _: discord.ui.Button):
        await interaction.response.send_modal(RoomCreateModal(self.cog))


class GameRoom(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._rooms: dict[int, Room] = {}  # number -> Room
        self.lobby_view = RoomLobbyPanelView(self)

    @commands.Cog.listener()
    async def on_ready(self):
        self.bot.add_view(self.lobby_view)

    room_group = app_commands.Group(name="방", description="게임 방(로비)")

    # ── 명령어 ────────────────────────────────────────────────────────────────
    @room_group.command(name="만들기", description="전용 채널 게임 방을 만들고 입장 패널을 엽니다.")
    @app_commands.describe(인원=f"최대 인원 ({MIN_CAP} ~ {MAX_CAP}, 기본 {DEFAULT_CAP})")
    @app_commands.guild_only()
    async def make_room(self, interaction: discord.Interaction, 인원: int = DEFAULT_CAP):
        await self._create_room_interaction(interaction, _clamp_capacity(인원))

    @room_group.command(name="패널", description="'방 만들기' 버튼 패널을 게시합니다. (관리자)")
    @app_commands.guild_only()
    async def panel(self, interaction: discord.Interaction):
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("관리자만 사용할 수 있습니다.", ephemeral=True)
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("텍스트 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        embed = discord.Embed(
            title="🎮 게임 방 만들기",
            description="아래 버튼을 눌러 전용 방을 만드세요. 인원을 정하면 입장 패널이 열립니다.",
            color=0x5865F2,
        )
        await interaction.channel.send(embed=embed, view=self.lobby_view)
        await interaction.response.send_message("방 만들기 패널을 게시했습니다.", ephemeral=True)

    @room_group.command(name="정리", description="남은 게임방 채널/역할을 정리합니다. (관리자)")
    @app_commands.guild_only()
    async def cleanup(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("관리자만 사용할 수 있습니다.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        # 추적 중인 방 닫기
        for room in list(self._rooms.values()):
            await self._close_room(room, "관리자 정리")
        # 잔여 채널/역할 청소
        removed_ch = removed_role = 0
        category = guild.get_channel(GAME_ROOM_CATEGORY_ID)
        if isinstance(category, discord.CategoryChannel):
            for ch in list(category.channels):
                if ch.name.startswith(CHANNEL_PREFIX):
                    try:
                        await ch.delete(reason="게임방 정리")
                        removed_ch += 1
                    except discord.HTTPException:
                        pass
        for role in list(guild.roles):
            if role.name.startswith(ROLE_PREFIX):
                try:
                    await role.delete(reason="게임방 정리")
                    removed_role += 1
                except discord.HTTPException:
                    pass
        await interaction.followup.send(
            f"정리 완료 — 채널 {removed_ch}개 · 역할 {removed_role}개 삭제.", ephemeral=True
        )

    # ── 방 생성 ──────────────────────────────────────────────────────────────────
    def _next_number(self) -> int:
        n = 1
        while n in self._rooms:
            n += 1
        return n

    async def _create_room_interaction(self, interaction: discord.Interaction, capacity: int):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        guild = interaction.guild
        host = interaction.user
        lobby = interaction.channel if isinstance(interaction.channel, discord.TextChannel) else None
        if lobby is None:
            await interaction.response.send_message("텍스트 채널에서만 방을 만들 수 있습니다.", ephemeral=True)
            return

        # 역할+채널 생성으로 3초를 넘길 수 있어 먼저 defer
        await interaction.response.defer(ephemeral=True)
        room, err = await self._create_room(guild, host, capacity, lobby)
        if not room:
            await interaction.followup.send(err, ephemeral=True)
            return
        await interaction.followup.send(
            f"게임방 {room.number}을(를) 만들었습니다! <#{room.channel_id}>", ephemeral=True
        )

    async def _create_room(
        self, guild: discord.Guild, host: discord.Member, capacity: int, lobby: discord.TextChannel
    ) -> tuple[Room | None, str]:
        perms = guild.me.guild_permissions
        if not (perms.manage_roles and perms.manage_channels):
            return None, "봇에 **역할 관리 / 채널 관리** 권한이 필요합니다."
        category = guild.get_channel(GAME_ROOM_CATEGORY_ID)
        if not isinstance(category, discord.CategoryChannel):
            return None, "게임방 카테고리를 찾지 못했습니다. 관리자에게 문의하세요."
        if len(self._rooms) >= MAX_ROOMS:
            return None, f"동시에 열 수 있는 방({MAX_ROOMS}개)을 초과했습니다."
        if any((not r.closed) and r.host_id == host.id for r in self._rooms.values()):
            return None, "이미 운영 중인 방이 있습니다. 먼저 닫아 주세요."

        # 번호 동기 예약 (동시 생성 충돌 방지)
        number = self._next_number()
        room = Room(number=number, guild_id=guild.id, host_id=host.id, capacity=capacity)
        self._rooms[number] = room

        role: discord.Role | None = None
        channel: discord.TextChannel | None = None
        try:
            role = await guild.create_role(name=f"{ROLE_PREFIX}{number}", mentionable=True, reason="게임방 임시 역할")
            room.role_id = role.id
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                role: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True
                ),
                guild.me: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True, manage_channels=True
                ),
            }
            channel = await guild.create_text_channel(
                name=f"{CHANNEL_PREFIX}{number}", category=category, overwrites=overwrites,
                reason=f"게임방 생성: {host}",
            )
            room.channel_id = channel.id
            try:
                await host.add_roles(role, reason="게임방 방장")
            except discord.HTTPException:
                pass
            room.members.add(host.id)
            view = RoomPanelView(self, number)
            msg = await lobby.send(embed=_room_embed(room), view=view)
            room.panel_message = msg
            try:
                ch_msg = await channel.send(content=host.mention, embed=_room_embed(room))
                room.channel_message = ch_msg
            except discord.HTTPException:
                pass
            return room, ""
        except discord.Forbidden:
            await self._rollback_create(room, role, channel)
            return None, "방을 만들 권한이 없습니다. 역할 위치/권한을 확인하세요."
        except discord.HTTPException:
            await self._rollback_create(room, role, channel)
            return None, "방 생성 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."

    async def _rollback_create(self, room: Room, role: discord.Role | None, channel: discord.TextChannel | None):
        self._rooms.pop(room.number, None)
        if channel is not None:
            try:
                await channel.delete(reason="게임방 생성 롤백")
            except discord.HTTPException:
                pass
        if role is not None:
            try:
                await role.delete(reason="게임방 생성 롤백")
            except discord.HTTPException:
                pass

    # ── 버튼 처리 ─────────────────────────────────────────────────────────────────
    def _get_room(self, number: int) -> Room | None:
        room = self._rooms.get(number)
        if not room or room.closed:
            return None
        return room

    async def _btn_join(self, interaction: discord.Interaction, number: int):
        room = self._get_room(number)
        if not room:
            await interaction.response.send_message("이미 종료된 방입니다.", ephemeral=True)
            return
        if room.started:
            await interaction.response.send_message("이미 시작되어 입장할 수 없습니다.", ephemeral=True)
            return
        if interaction.user.id in room.members:
            await interaction.response.send_message("이미 입장해 있습니다.", ephemeral=True)
            return
        if len(room.members) >= room.capacity:
            await interaction.response.send_message("정원이 가득 찼습니다.", ephemeral=True)
            return
        guild = interaction.guild
        role = guild.get_role(room.role_id) if guild else None
        if not role or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("역할을 찾지 못했습니다.", ephemeral=True)
            return
        try:
            await interaction.user.add_roles(role, reason=f"게임방 {number} 입장")
        except discord.HTTPException:
            await interaction.response.send_message("역할 부여에 실패했습니다(권한 확인).", ephemeral=True)
            return
        room.members.add(interaction.user.id)
        await interaction.response.send_message(f"입장 완료! <#{room.channel_id}>", ephemeral=True)
        await self._update_panel(room)

    async def _btn_leave(self, interaction: discord.Interaction, number: int):
        room = self._get_room(number)
        if not room:
            await interaction.response.send_message("이미 종료된 방입니다.", ephemeral=True)
            return
        if interaction.user.id not in room.members:
            await interaction.response.send_message("이 방에 참가하고 있지 않습니다.", ephemeral=True)
            return
        if interaction.user.id == room.host_id:
            await interaction.response.send_message("방장은 **🗑️ 방 닫기**를 사용하세요.", ephemeral=True)
            return
        guild = interaction.guild
        role = guild.get_role(room.role_id) if guild else None
        if role and isinstance(interaction.user, discord.Member):
            try:
                await interaction.user.remove_roles(role, reason=f"게임방 {number} 퇴장")
            except discord.HTTPException:
                pass
        room.members.discard(interaction.user.id)
        await interaction.response.send_message("퇴장했습니다.", ephemeral=True)
        if isinstance(interaction.user, discord.Member):
            await self._dm(interaction.user, f"🚪 게임방 {number}에서 퇴장 처리되었습니다.")
        await self._update_panel(room)

    async def _btn_start(self, interaction: discord.Interaction, number: int):
        room = self._get_room(number)
        if not room:
            await interaction.response.send_message("이미 종료된 방입니다.", ephemeral=True)
            return
        if interaction.user.id != room.host_id:
            await interaction.response.send_message("방장만 시작할 수 있습니다.", ephemeral=True)
            return
        if room.started:
            await interaction.response.send_message("이미 시작되었습니다.", ephemeral=True)
            return
        room.started = True
        await interaction.response.send_message("게임을 시작합니다! ▶️", ephemeral=True)
        await self._update_panel(room)
        guild = interaction.guild
        channel = guild.get_channel(room.channel_id) if guild else None
        role = guild.get_role(room.role_id) if guild else None
        if isinstance(channel, discord.TextChannel):
            mention = role.mention if role else ""
            try:
                await channel.send(
                    content=mention,
                    embed=discord.Embed(
                        title="▶️ 게임 시작!",
                        description=f"방장 <@{room.host_id}> 님이 게임을 시작했습니다. (참가 {len(room.members)}명)",
                        color=0x2ECC71,
                    ),
                    allowed_mentions=discord.AllowedMentions(roles=True),
                )
            except discord.HTTPException:
                pass

    async def _btn_close(self, interaction: discord.Interaction, number: int):
        room = self._get_room(number)
        if not room:
            await interaction.response.send_message("이미 종료된 방입니다.", ephemeral=True)
            return
        if interaction.user.id != room.host_id:
            await interaction.response.send_message("방장만 방을 닫을 수 있습니다.", ephemeral=True)
            return
        await interaction.response.send_message("방을 닫습니다.", ephemeral=True)
        await self._close_room(room, "방장이 방을 닫았습니다")

    # ── 방 닫기/정리 ──────────────────────────────────────────────────────────────
    async def _close_room(self, room: Room, reason: str):
        if room.closed:
            return
        room.closed = True
        self._rooms.pop(room.number, None)
        guild = self.bot.get_guild(room.guild_id)

        # 참가자 DM
        if guild:
            for uid in list(room.members):
                member = guild.get_member(uid)
                if member:
                    await self._dm(member, f"🗑️ 게임방 {room.number}이(가) 닫혔습니다. ({reason})")

        # 패널 닫힘 처리
        if room.panel_message:
            try:
                await room.panel_message.edit(embed=_room_embed(room), view=None)
            except discord.HTTPException:
                pass

        # 채널/역할 삭제 (역할 삭제 시 부여된 멤버에서 자동 회수)
        if guild:
            channel = guild.get_channel(room.channel_id)
            if isinstance(channel, (discord.TextChannel, discord.VoiceChannel)):
                try:
                    await channel.delete(reason="게임방 종료")
                except discord.HTTPException:
                    pass
            role = guild.get_role(room.role_id)
            if role:
                try:
                    await role.delete(reason="게임방 종료")
                except discord.HTTPException:
                    pass

    # ── 유틸 ──────────────────────────────────────────────────────────────────────
    async def _update_panel(self, room: Room):
        # 로비 패널 + 생성된 채널 안 임베드 둘 다 인원/상태를 반영해 갱신
        embed = _room_embed(room)
        for msg in (room.panel_message, room.channel_message):
            if not msg:
                continue
            try:
                await msg.edit(embed=embed)
            except discord.HTTPException:
                pass

    async def _dm(self, member: discord.Member, content: str):
        try:
            await member.send(content)
        except (discord.Forbidden, discord.HTTPException):
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(GameRoom(bot))
