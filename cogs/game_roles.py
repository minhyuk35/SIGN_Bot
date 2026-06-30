from __future__ import annotations

import discord
from discord.ext import commands

from . import hardcoded_config as cfg

GAME_ROLE_PANEL_TITLE = "🛰️ 게임 신호 등록"

# 완전한 키캡 이모지(예: 1️⃣)는 "숫자 + VARIATION SELECTOR-16(FE0F) + COMBINING ENCLOSING KEYCAP(20E3)"
# 세 코드포인트로 이뤄진다. FE0F가 빠지면 디스코드가 실제로 보내주는 반응 이모지와 문자열이 달라
# 매칭에 실패할 수 있어 명시적으로 이어붙여 만든다.
_KEYCAP_SUFFIX = "️⃣"
_GAME_NAMES = [
    "리그오브레전드",
    "발로란트",
    "오버워치",
    "배틀그라운드",
    "로스트아크",
    "테트리스",
    "스팀게임",
    "기타게임",
]
GAMES: list[tuple[str, str]] = [
    (f"{i}{_KEYCAP_SUFFIX}", name) for i, name in enumerate(_GAME_NAMES, start=1)
]

_EMOJI_TO_GAME = {emoji: name for emoji, name in GAMES}


class GameRoles(commands.Cog):
    """게임 역할 패널 — 채널의 임베드에 반응을 누르면 해당 게임 역할이 부여/회수된다."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._synced_guilds: set[int] = set()

    # ── 임베드 ──────────────────────────────────────────────────────────────

    def _build_embed(self) -> discord.Embed:
        lines = "\n".join(f"{emoji}  {name}" for emoji, name in GAMES)
        embed = discord.Embed(
            title=GAME_ROLE_PANEL_TITLE,
            description=(
                "함께 즐기는 게임에 반응을 눌러 역할을 등록하세요.\n"
                "반응을 다시 누르면 역할이 해제됩니다.\n\n"
                f"{lines}"
            ),
            color=0x22D3EE,
        )
        embed.set_footer(text="ASTRA · 게임 역할 단말기")
        return embed

    def _is_panel_message(self, message: discord.Message) -> bool:
        if self.bot.user is None or message.author.id != self.bot.user.id:
            return False
        return bool(message.embeds) and message.embeds[0].title == GAME_ROLE_PANEL_TITLE

    async def _ensure_reactions(self, message: discord.Message) -> None:
        existing = {str(r.emoji) for r in message.reactions}
        for emoji, _ in GAMES:
            if emoji not in existing:
                try:
                    await message.add_reaction(emoji)
                except (discord.Forbidden, discord.HTTPException):
                    pass

    async def _sync_embed_if_needed(self, message: discord.Message, embed: discord.Embed) -> None:
        if message.embeds and message.embeds[0].to_dict() == embed.to_dict():
            return
        try:
            await message.edit(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    async def _upsert_panel(self, guild: discord.Guild) -> None:
        channel_id = cfg.optional_int(cfg.GAME_ROLE_CHANNEL_ID)
        if not channel_id:
            return
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        embed = self._build_embed()

        # 1) 설정에 메시지 ID가 박혀 있으면 그 메시지를 찾아 "수정"만 한다 (절대 새로 올리지 않음).
        configured_id = cfg.optional_int(cfg.GAME_ROLE_PANEL_MESSAGE_ID)
        if configured_id:
            try:
                message = await channel.fetch_message(configured_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                message = None
            if message is not None:
                await self._sync_embed_if_needed(message, embed)
                await self._ensure_reactions(message)
                return
            print(f"[GameRoles] 설정된 메시지(id={configured_id})를 찾지 못했습니다. 채널 기록을 확인합니다.")

        # 2) 메시지 ID 설정이 없거나 유효하지 않으면, 채널 기록에서 기존 패널을 찾아본다.
        try:
            async for message in channel.history(limit=100):
                if self._is_panel_message(message):
                    await self._sync_embed_if_needed(message, embed)
                    await self._ensure_reactions(message)
                    print(
                        f"[GameRoles] 기존 패널 메시지를 재사용합니다: message_id={message.id} "
                        "— hardcoded_config.py의 GAME_ROLE_PANEL_MESSAGE_ID 에 저장해두면 다음부터는 "
                        "채널 기록을 뒤지지 않고 바로 이 메시지를 찾습니다."
                    )
                    return
        except (discord.Forbidden, discord.HTTPException):
            pass

        # 3) 그래도 못 찾았으면 새로 올린다 (최초 1회만 발생해야 함).
        try:
            message = await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException) as e:
            print(f"[GameRoles] 패널 전송 실패: {e}")
            return
        await self._ensure_reactions(message)
        print(
            f"[GameRoles] 새 패널 메시지를 생성했습니다: message_id={message.id} "
            "— hardcoded_config.py의 GAME_ROLE_PANEL_MESSAGE_ID 에 이 값을 저장하세요."
        )

    # ── 역할 ────────────────────────────────────────────────────────────────

    async def _get_or_create_role(self, guild: discord.Guild, name: str) -> discord.Role | None:
        role = discord.utils.get(guild.roles, name=name)
        if role is not None:
            return role
        try:
            return await guild.create_role(name=name, mentionable=False, reason="게임 역할 패널: 자동 생성")
        except (discord.Forbidden, discord.HTTPException):
            return None

    async def _ensure_roles(self, guild: discord.Guild) -> None:
        for _, name in GAMES:
            await self._get_or_create_role(guild, name)

    # ── 이벤트 ──────────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            if guild.id in self._synced_guilds:
                continue
            await self._ensure_roles(guild)
            await self._upsert_panel(guild)
            self._synced_guilds.add(guild.id)

    def _target_message_id(self) -> int | None:
        return cfg.optional_int(cfg.GAME_ROLE_PANEL_MESSAGE_ID)

    def _matches_panel(self, payload: discord.RawReactionActionEvent) -> bool:
        channel_id = cfg.optional_int(cfg.GAME_ROLE_CHANNEL_ID)
        if not channel_id or payload.channel_id != channel_id:
            return False
        configured_id = self._target_message_id()
        if configured_id and payload.message_id != configured_id:
            return False
        return str(payload.emoji) in _EMOJI_TO_GAME

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if self.bot.user and payload.user_id == self.bot.user.id:
            return
        if not self._matches_panel(payload) or payload.guild_id is None:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        member = guild.get_member(payload.user_id)
        if member is None:
            return

        game_name = _EMOJI_TO_GAME[str(payload.emoji)]
        role = await self._get_or_create_role(guild, game_name)
        if role is None or role in member.roles:
            return
        try:
            await member.add_roles(role, reason="게임 역할 패널: 반응 등록")
        except (discord.Forbidden, discord.HTTPException):
            pass

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        if not self._matches_panel(payload) or payload.guild_id is None:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        member = guild.get_member(payload.user_id)
        if member is None:
            return

        game_name = _EMOJI_TO_GAME[str(payload.emoji)]
        role = discord.utils.get(guild.roles, name=game_name)
        if role is None or role not in member.roles:
            return
        try:
            await member.remove_roles(role, reason="게임 역할 패널: 반응 해제")
        except (discord.Forbidden, discord.HTTPException):
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(GameRoles(bot))
