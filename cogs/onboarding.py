# -*- coding: utf-8 -*-
import re
from dataclasses import dataclass
from datetime import datetime

import discord
from discord.ext import commands

from . import hardcoded_config as cfg
from .nick_format import strip_nick_decoration


_onboarding_embed_override: dict[str, str] = {}


def _hardcoded_value(value: str | None) -> str | None:
    value = str(value or "").strip()
    return value or None


def _split_role_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part for part in re.split(r"[\s,]+", str(raw).strip()) if part]


def _onboarding_embed_value(key: str, fallback: str) -> str:
    return _onboarding_embed_override.get(key) or fallback


def _extract_labeled_intro(text: str) -> tuple[str | None, str | None, str | None]:
    normalized = text.replace("\r", "\n")

    def _find(labels: tuple[str, ...]) -> str | None:
        for label in labels:
            pattern = re.compile(
                rf"(?:^|[\n|/,-])\s*{re.escape(label)}\s*[:：]\s*(.+?)(?=(?:[\n|/,-]\s*(?:닉네임|닉|나이|출생연도|유입경로|유입 경로|경로)\s*[:：])|$)",
                re.IGNORECASE | re.DOTALL,
            )
            match = pattern.search(normalized)
            if match:
                value = re.sub(r"\s+", " ", match.group(1)).strip()
                if value:
                    return value
        return None

    nickname = _find(("닉네임", "닉"))
    age_text = _find(("나이", "출생연도"))
    route = _find(("유입경로", "유입 경로", "경로"))
    return nickname, age_text, route


def _parse_intro(content: str) -> tuple[str | None, str | None, str | None]:
    text = content.strip()
    if not text:
        return None, None, None

    labeled_nickname, labeled_age, labeled_route = _extract_labeled_intro(text)
    if labeled_nickname and labeled_age and labeled_route:
        return labeled_nickname, labeled_age, labeled_route

    # (닉네임) (나이/출생연도) (유입경로)
    bracket_parts = re.findall(r"\(([^)]+)\)", text)
    if len(bracket_parts) >= 3:
        return bracket_parts[0].strip(), bracket_parts[1].strip(), bracket_parts[2].strip()

    # 닉네임 나이 경로(공백 포함)
    parts = text.split(maxsplit=2)
    if len(parts) >= 3:
        return parts[0].strip(), parts[1].strip(), parts[2].strip()

    return None, None, None


def _normalize_birth_year(raw: str) -> int | None:
    digits = re.findall(r"\d{2,4}", raw)
    if not digits:
        return None

    token = digits[0]
    now_year = datetime.now().year

    if len(token) == 4:
        return int(token)

    yy = int(token)
    current_yy = now_year % 100
    if yy <= current_yy:
        return 2000 + yy
    return 1900 + yy


def _has_required_intro_values(nickname: str | None, age_text: str | None, route: str | None) -> bool:
    return bool((nickname or "").strip()) and bool((age_text or "").strip()) and len((route or "").strip()) >= 2


@dataclass
class IntroSubmission:
    nickname: str
    age_text: str
    birth_year: int
    route: str


def _build_intro_confirm_embed(member: discord.Member, data: IntroSubmission) -> discord.Embed:
    embed = discord.Embed(
        title="자기소개 정보 확인",
        description="아래 정보가 맞습니까?",
        color=0x67C587,
    )
    embed.add_field(name="작성자", value=f"{member.mention} (`{member.id}`)", inline=False)
    embed.add_field(name="닉네임", value=data.nickname, inline=True)
    embed.add_field(name="출생연도", value=str(data.birth_year), inline=True)
    embed.add_field(name="입력한 나이/출생연도", value=data.age_text, inline=True)
    embed.add_field(name="들어온 경로", value=data.route, inline=False)
    embed.set_footer(text="오타가 있으면 수정, 맞으면 확인을 눌러주세요.")
    return embed


class IntroModal(discord.ui.Modal):
    def __init__(
        self,
        cog: "Onboarding",
        member_id: int,
        source_channel_id: int,
        *,
        nickname: str = "",
        age_text: str = "",
        route: str = "",
        confirmation_message_id: int | None = None,
    ):
        super().__init__(title="자기소개 작성")
        self.cog = cog
        self.member_id = member_id
        self.source_channel_id = source_channel_id
        self.confirmation_message_id = confirmation_message_id
        self.nickname_input = discord.ui.TextInput(
            label="닉네임",
            placeholder="예: 민혁",
            default=nickname[:32],
            max_length=32,
            required=True,
        )
        self.age_input = discord.ui.TextInput(
            label="나이 또는 출생연도",
            placeholder="예: 05 / 2005 / 20살",
            default=age_text[:100],
            max_length=20,
            required=True,
        )
        self.route_input = discord.ui.TextInput(
            label="유입경로",
            placeholder="예: 친구 소개 / 틱톡 / 검색",
            default=route[:300],
            style=discord.TextStyle.paragraph,
            max_length=300,
            required=True,
        )
        self.add_item(self.nickname_input)
        self.add_item(self.age_input)
        self.add_item(self.route_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or interaction.user.id != self.member_id:
            await interaction.response.send_message("본인의 자기소개만 작성할 수 있습니다.", ephemeral=True)
            return

        member = interaction.guild.get_member(self.member_id)
        if member is None:
            await interaction.response.send_message("서버 멤버 정보를 찾지 못했습니다.", ephemeral=True)
            return

        nickname = str(self.nickname_input.value).strip()
        age_text = str(self.age_input.value).strip()
        route = str(self.route_input.value).strip()
        if not _has_required_intro_values(nickname, age_text, route):
            await interaction.response.send_message("닉네임, 나이/출생연도, 유입경로를 모두 입력해 주세요.", ephemeral=True)
            return

        birth_year = _normalize_birth_year(age_text)
        if birth_year is None:
            await interaction.response.send_message("나이/출생연도를 인식하지 못했습니다. 예: `05`, `2005`, `20살`", ephemeral=True)
            return

        is_allowed, range_message = self.cog._intro_age_or_birth_year_allowed(interaction.guild.id, birth_year)
        if not is_allowed:
            await interaction.response.send_message(f"허용 범위를 벗어났습니다. {range_message}", ephemeral=True)
            return

        data = IntroSubmission(nickname=nickname, age_text=age_text, birth_year=birth_year, route=route)
        if self.confirmation_message_id:
            source_channel = interaction.guild.get_channel(self.source_channel_id)
            if isinstance(source_channel, discord.TextChannel):
                try:
                    confirmation_message = await source_channel.fetch_message(self.confirmation_message_id)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    confirmation_message = None
                if confirmation_message is not None:
                    await confirmation_message.edit(
                        content=f"{member.mention}",
                        embed=_build_intro_confirm_embed(member, data),
                        view=IntroConfirmView(self.cog, member.id, self.source_channel_id, data),
                        allowed_mentions=discord.AllowedMentions(users=True),
                    )
                    await interaction.response.send_message("자기소개 정보를 수정했습니다.", ephemeral=True)
                    return

        await interaction.response.send_message(
            content=f"{member.mention}",
            embed=_build_intro_confirm_embed(member, data),
            view=IntroConfirmView(self.cog, member.id, self.source_channel_id, data),
            allowed_mentions=discord.AllowedMentions(users=True),
        )


def _build_rules_embed() -> discord.Embed:
    embed = discord.Embed(
        title="📜 ASTRA 탑승 규정",
        description=(
            "탑승 전, 아래 규정을 확인하고 동의해 주세요.\n\n"
            "`①` 서로 **존중** — 욕설·차별·혐오 발언 금지\n"
            "`②` **도배·스팸·광고** 금지\n"
            "`③` 불법·유해물 및 **타인 개인정보** 공유 금지\n"
            "`④` 관제탑(운영진) 안내에 협조\n"
            "`⑤` 자기소개는 **사실대로** 작성\n\n"
            "아래 **[ ✅ 동의하고 작성하기 ]** 를 누르면 규정에 동의한 것으로 간주되며, "
            "자기소개 작성으로 넘어갑니다."
        ),
        color=0x22D3EE,
    )
    embed.set_footer(text="ASTRA · 탑승 수속")
    return embed


class IntroConsentView(discord.ui.View):
    """시작하기 → 규정 안내 후 '동의하고 작성하기'(동의 체크) → 자기소개 모달."""

    def __init__(self, cog: "Onboarding", member_id: int, source_channel_id: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.member_id = member_id
        self.source_channel_id = source_channel_id

    @discord.ui.button(label="동의하고 작성하기", emoji="✅", style=discord.ButtonStyle.success)
    async def agree(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if interaction.user.id != self.member_id:
            await interaction.response.send_message("본인만 누를 수 있습니다.", ephemeral=True)
            return
        await interaction.response.send_modal(
            IntroModal(self.cog, self.member_id, self.source_channel_id)
        )


class IntroStartView(discord.ui.View):
    def __init__(self, cog: "Onboarding"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="시작하기", emoji="🚀", style=discord.ButtonStyle.primary, custom_id="sign:intro:start")
    async def start_intro(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버 안에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if interaction.channel_id is None:
            await interaction.response.send_message("자기소개 작성 채널을 찾지 못했습니다.", ephemeral=True)
            return
        # 시작 → 규정 안내 + 동의 버튼(체크) → 동의 시 자기소개 모달
        await interaction.response.send_message(
            embed=_build_rules_embed(),
            view=IntroConsentView(self.cog, interaction.user.id, interaction.channel_id),
            ephemeral=True,
        )


class IntroConfirmView(discord.ui.View):
    def __init__(self, cog: "Onboarding", member_id: int, source_channel_id: int, data: IntroSubmission):
        super().__init__(timeout=900)
        self.cog = cog
        self.member_id = member_id
        self.source_channel_id = source_channel_id
        self.data = data

    async def _member_guard(self, interaction: discord.Interaction) -> discord.Member | None:
        if not interaction.guild or interaction.user.id != self.member_id:
            await interaction.response.send_message("작성자만 누를 수 있습니다.", ephemeral=True)
            return None
        member = interaction.guild.get_member(self.member_id)
        if member is None:
            await interaction.response.send_message("서버 멤버 정보를 찾지 못했습니다.", ephemeral=True)
            return None
        return member

    @discord.ui.button(label="수정", style=discord.ButtonStyle.secondary)
    async def edit_intro(self, interaction: discord.Interaction, _button: discord.ui.Button):
        member = await self._member_guard(interaction)
        if member is None:
            return
        await interaction.response.send_modal(
            IntroModal(
                self.cog,
                self.member_id,
                self.source_channel_id,
                nickname=self.data.nickname,
                age_text=self.data.age_text,
                route=self.data.route,
                confirmation_message_id=interaction.message.id if interaction.message else None,
            )
        )

    @discord.ui.button(label="확인", style=discord.ButtonStyle.success)
    async def confirm_intro(self, interaction: discord.Interaction, _button: discord.ui.Button):
        member = await self._member_guard(interaction)
        if member is None:
            return

        await interaction.response.defer()
        if interaction.message:
            try:
                await interaction.message.delete()
            except discord.NotFound:
                pass
            except (discord.Forbidden, discord.HTTPException):
                try:
                    await interaction.message.edit(content=None, embed=None, view=None)
                except (discord.Forbidden, discord.HTTPException):
                    pass

        ok, message = await self.cog._complete_intro_submission(
            member,
            self.data,
            source_channel_id=self.source_channel_id,
        )
        if not ok:
            await interaction.followup.send(message, ephemeral=True)
            return
        if not interaction.message:
            await interaction.followup.send(message, ephemeral=True)


class OnboardingSettingsModal(discord.ui.Modal):
    def __init__(self, cog: "Onboarding", guild_id: int):
        super().__init__(title="온보딩 임베드 설정")
        self.cog = cog
        self.guild_id = guild_id

        self.title_input = discord.ui.TextInput(
            label="제목",
            required=False,
            max_length=100,
            default=_onboarding_embed_value("title", cfg.ONBOARDING_EMBED_TITLE),
        )
        self.desc_input = discord.ui.TextInput(
            label="본문",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=1000,
            default=_onboarding_embed_value("description", cfg.ONBOARDING_EMBED_DESCRIPTION),
        )
        self.color_input = discord.ui.TextInput(
            label="색상 (hex, 예: #4F86F7)",
            required=False,
            max_length=16,
            default=_onboarding_embed_value("color", cfg.ONBOARDING_EMBED_COLOR),
        )
        self.thumb_input = discord.ui.TextInput(
            label="썸네일 URL (선택)",
            required=False,
            max_length=300,
            default=_onboarding_embed_value("thumbnail_url", cfg.ONBOARDING_EMBED_THUMBNAIL_URL),
        )
        self.image_input = discord.ui.TextInput(
            label="배너 이미지 URL (선택)",
            required=False,
            max_length=300,
            default=_onboarding_embed_value("image_url", cfg.ONBOARDING_EMBED_IMAGE_URL),
        )

        self.add_item(self.title_input)
        self.add_item(self.desc_input)
        self.add_item(self.color_input)
        self.add_item(self.thumb_input)
        self.add_item(self.image_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            await interaction.response.send_message("서버 안에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("관리자만 온보딩 설정을 사용할 수 있습니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        _onboarding_embed_override.update(
            {
                "title": str(self.title_input.value).strip() or cfg.ONBOARDING_EMBED_TITLE,
                "description": str(self.desc_input.value).strip() or cfg.ONBOARDING_EMBED_DESCRIPTION,
                "color": str(self.color_input.value).strip() or cfg.ONBOARDING_EMBED_COLOR,
                "thumbnail_url": str(self.thumb_input.value).strip(),
                "image_url": str(self.image_input.value).strip(),
            }
        )
        await interaction.followup.send("온보딩 임베드 설정을 저장했습니다.", ephemeral=True)


class Onboarding(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._intro_panel_synced_guilds: set[int] = set()
        self.bot.add_view(IntroStartView(self))

    def _get_setting(self, guild_id: int, key: str, default: str | None = None) -> str | None:
        hardcoded = {
            "intro_channel_id": cfg.INTRO_CHANNEL_ID,
            "onboarding_welcome_channel_id": cfg.ONBOARDING_WELCOME_CHANNEL_ID,
            "intro_route_log_channel_id": cfg.INTRO_ROUTE_LOG_CHANNEL_ID,
            "join_default_role_id": cfg.JOIN_DEFAULT_ROLE_ID,
            "intro_check_remove_role_id": cfg.INTRO_CHECK_REMOVE_ROLE_ID,
            "intro_check_add_role_id": cfg.INTRO_CHECK_ADD_ROLE_IDS,
            "intro_complete_role_id": cfg.INTRO_COMPLETE_ROLE_IDS,
            "adult_role_id": cfg.ADULT_ROLE_ID,
            "minor_role_id": cfg.MINOR_ROLE_ID,
            "nickname_prefix": cfg.NICKNAME_PREFIX,
            "nickname_suffix": cfg.NICKNAME_SUFFIX,
            "intro_min_birth_year": str(cfg.INTRO_MIN_AGE),
            "intro_max_birth_year": str(cfg.INTRO_MAX_AGE),
        }.get(key)
        return _hardcoded_value(hardcoded) or default

    def _get_int_setting(self, guild_id: int, key: str, default: int) -> int:
        raw = self._get_setting(guild_id, key)
        if not raw:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    def _intro_age_or_birth_year_allowed(self, guild_id: int, birth_year: int) -> tuple[bool, str]:
        raw_min = self._get_int_setting(guild_id, "intro_min_birth_year", 1900)
        raw_max = self._get_int_setting(guild_id, "intro_max_birth_year", datetime.now().year)
        if raw_min > raw_max:
            raw_min, raw_max = raw_max, raw_min

        if raw_min <= 150 and raw_max <= 150:
            age = datetime.now().year - birth_year + 1
            return raw_min <= age <= raw_max, f"허용 나이 범위: `{raw_min}` ~ `{raw_max}`"

        return raw_min <= birth_year <= raw_max, f"허용 출생연도 범위: `{raw_min}` ~ `{raw_max}`"

    def _parse_color(self, raw: str | None, default: int = 0x4F86F7) -> int:
        if not raw:
            return default
        value = raw.strip().lower().replace("0x", "").replace("#", "")
        try:
            return int(value, 16)
        except ValueError:
            return default

    async def _apply_age_roles(self, member: discord.Member, birth_year: int) -> None:
        adult_role_id_raw = self._get_setting(member.guild.id, "adult_role_id")
        minor_role_id_raw = self._get_setting(member.guild.id, "minor_role_id")
        if not adult_role_id_raw and not minor_role_id_raw:
            return

        adult_role = None
        minor_role = None

        try:
            if adult_role_id_raw:
                adult_role = member.guild.get_role(int(adult_role_id_raw))
        except ValueError:
            adult_role = None

        try:
            if minor_role_id_raw:
                minor_role = member.guild.get_role(int(minor_role_id_raw))
        except ValueError:
            minor_role = None

        age = datetime.now().year - birth_year + 1
        is_adult = age >= 19

        try:
            if is_adult and adult_role:
                await member.add_roles(adult_role, reason="온보딩 나이 역할 부여")
                if minor_role and minor_role in member.roles:
                    await member.remove_roles(minor_role, reason="온보딩 나이 역할 정리")
            elif not is_adult and minor_role:
                await member.add_roles(minor_role, reason="온보딩 나이 역할 부여")
                if adult_role and adult_role in member.roles:
                    await member.remove_roles(adult_role, reason="온보딩 나이 역할 정리")
        except (discord.Forbidden, discord.HTTPException):
            return

    def _get_role_from_setting(self, guild: discord.Guild, setting_key: str) -> discord.Role | None:
        role_id_raw = self._get_setting(guild.id, setting_key)
        if not role_id_raw:
            return None
        try:
            return guild.get_role(int(role_id_raw))
        except ValueError:
            return None

    def _get_roles_from_setting(self, guild: discord.Guild, setting_key: str) -> list[discord.Role]:
        role_ids_raw = self._get_setting(guild.id, setting_key)
        roles: list[discord.Role] = []
        for role_id in _split_role_ids(role_ids_raw):
            try:
                role = guild.get_role(int(role_id))
            except ValueError:
                role = None
            if role and all(existing.id != role.id for existing in roles):
                roles.append(role)
        return roles

    async def _apply_intro_completion_roles(self, member: discord.Member) -> None:
        remove_candidates = [
            self._get_role_from_setting(member.guild, "intro_check_remove_role_id"),
            self._get_role_from_setting(member.guild, "join_default_role_id"),
        ]
        add_candidates = self._get_roles_from_setting(
            member.guild,
            "intro_check_add_role_id",
        ) + self._get_roles_from_setting(
            member.guild,
            "intro_complete_role_id",
        )

        remove_roles: list[discord.Role] = []
        add_roles: list[discord.Role] = []

        for role in remove_candidates:
            if role and all(existing.id != role.id for existing in remove_roles):
                remove_roles.append(role)
        for role in add_candidates:
            if role and all(existing.id != role.id for existing in add_roles):
                add_roles.append(role)

        for role in remove_roles:
            if role not in member.roles:
                continue
            try:
                await member.remove_roles(role, reason="자기소개 체크 완료: 제거 역할 적용")
            except (discord.Forbidden, discord.HTTPException):
                continue

        for role in add_roles:
            if role in member.roles:
                continue
            try:
                await member.add_roles(role, reason="자기소개 체크 완료: 부여 역할 적용")
            except (discord.Forbidden, discord.HTTPException):
                continue

    def _build_intro_panel_embed(self, guild: discord.Guild) -> discord.Embed:
        color_value = self._parse_color(cfg.INTRO_PANEL_COLOR)
        embed = discord.Embed(
            title=cfg.INTRO_PANEL_TITLE,
            description=cfg.INTRO_PANEL_DESCRIPTION,
            color=color_value,
        )
        embed.add_field(
            name="🔓 인증 완료 시 개방",
            value="🪙 포인트　🃏 블랙잭　🎲 잭팟　🎯 일일퀘스트　🏆 레벨",
            inline=False,
        )
        embed.set_footer(text="ASTRA · 탑승 수속")
        return embed

    def _build_onboarding_embed(self, guild: discord.Guild) -> discord.Embed:
        title = _onboarding_embed_value("title", cfg.ONBOARDING_EMBED_TITLE)
        description = _onboarding_embed_value("description", cfg.ONBOARDING_EMBED_DESCRIPTION)
        color_value = self._parse_color(
            _onboarding_embed_value("color", cfg.ONBOARDING_EMBED_COLOR),
            default=self._parse_color(cfg.ONBOARDING_EMBED_COLOR),
        )
        thumbnail_url = _onboarding_embed_value("thumbnail_url", cfg.ONBOARDING_EMBED_THUMBNAIL_URL)
        image_url = _onboarding_embed_value("image_url", cfg.ONBOARDING_EMBED_IMAGE_URL)
        footer_text = _onboarding_embed_value("footer", cfg.ONBOARDING_EMBED_FOOTER)
        embed = discord.Embed(title=title, description=description, color=color_value)
        if thumbnail_url.startswith("http"):
            embed.set_thumbnail(url=thumbnail_url)
        if image_url.startswith("http"):
            embed.set_image(url=image_url)
        intro_channel_id = _hardcoded_value(cfg.INTRO_CHANNEL_ID)
        if intro_channel_id:
            embed.add_field(
                name="📍 다음 단계",
                value=f"<#{intro_channel_id}> 채널에서 자기소개 인증을 완료하세요",
                inline=False,
            )
        if footer_text:
            embed.set_footer(text=footer_text)
        return embed

    def _is_intro_panel_message(self, message: discord.Message, embed: discord.Embed) -> bool:
        if self.bot.user is None or message.author.id != self.bot.user.id:
            return False

        if message.embeds and message.embeds[0].title == embed.title:
            return True

        for row in message.components:
            for component in getattr(row, "children", ()):
                if getattr(component, "custom_id", None) == "sign:intro:start":
                    return True
        return False

    async def _upsert_intro_panel(self, guild: discord.Guild) -> tuple[bool, str]:
        channel_id_raw = self._get_setting(guild.id, "intro_channel_id")
        if not channel_id_raw:
            return False, "자기소개 채널 ID가 설정되지 않았습니다."
        try:
            channel = guild.get_channel(int(channel_id_raw))
        except ValueError:
            return False, "자기소개 채널 ID가 올바르지 않습니다."

        if not isinstance(channel, discord.TextChannel):
            return False, "자기소개 채널을 찾지 못했습니다."

        embed = self._build_intro_panel_embed(guild)
        try:
            async for message in channel.history(limit=100):
                if not self._is_intro_panel_message(message, embed):
                    continue
                try:
                    await message.edit(embed=embed, view=IntroStartView(self))
                except (discord.Forbidden, discord.HTTPException):
                    return False, "기존 자기소개 패널을 수정하지 못했습니다."
                return True, f"{channel.mention}의 자기소개 패널을 수정했습니다."
        except (discord.Forbidden, discord.HTTPException):
            return False, "기존 자기소개 패널을 확인하지 못했습니다."

        try:
            await channel.send(embed=embed, view=IntroStartView(self))
        except (discord.Forbidden, discord.HTTPException):
            return False, "자기소개 패널을 올리지 못했습니다."
        return True, f"{channel.mention}에 자기소개 패널을 올렸습니다."

    @discord.app_commands.command(name="온보딩설정", description="입장 온보딩 임베드를 수정합니다.")
    @discord.app_commands.guild_only()
    @discord.app_commands.default_permissions(administrator=True)
    async def onboarding_settings_slash(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            await interaction.response.send_message("서버 안에서만 사용할 수 있습니다.", ephemeral=True)
            return
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("관리자만 온보딩 설정을 사용할 수 있습니다.", ephemeral=True)
            return
        try:
            await interaction.response.send_modal(OnboardingSettingsModal(self, interaction.guild.id))
        except Exception:  # noqa: BLE001 - slash command must respond instead of timing out
            if interaction.response.is_done():
                await interaction.followup.send("온보딩 설정 모달을 열지 못했습니다.", ephemeral=True)
            else:
                await interaction.response.send_message("온보딩 설정 모달을 열지 못했습니다.", ephemeral=True)

    async def _send_onboarding_embed(self, member: discord.Member) -> None:
        channel_id_raw = self._get_setting(member.guild.id, "onboarding_welcome_channel_id")
        if not channel_id_raw:
            return

        try:
            channel = member.guild.get_channel(int(channel_id_raw))
        except ValueError:
            return

        if not isinstance(channel, discord.TextChannel):
            return

        embed = self._build_onboarding_embed(member.guild)
        try:
            await channel.send(
                content=f"{member.mention} 환영합니다!",
                embed=embed,
                allowed_mentions=discord.AllowedMentions(users=True),
            )
        except (discord.Forbidden, discord.HTTPException):
            return

    async def _send_intro_complete_message(self, member: discord.Member) -> None:
        """자기소개 완료 시 메인채팅에 ASTRA 테마 인증완료(PROGRESS 100%) 메시지를 보낸다."""
        channel_id_raw = _hardcoded_value(cfg.MAIN_CHAT_CHANNEL_ID)
        if not channel_id_raw:
            return
        try:
            channel = member.guild.get_channel(int(channel_id_raw))
        except (ValueError, TypeError):
            return
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title="✅ ACCESS GRANTED",
            description=(
                "```\n"
                "┌ AUTHENTICATION COMPLETE\n"
                "│\n"
                "├ STATUS   : ✅ 인증 완료\n"
                "├ PROGRESS : ████████ 100%\n"
                "│\n"
                "└ 전체 기능이 해제되었습니다\n"
                "```"
            ),
            color=0x22C55E,
        )
        embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
        embed.add_field(
            name="🔓 해금된 기능",
            value="🪙 포인트　🃏 블랙잭　🎲 잭팟　🎯 일일퀘스트　🏆 레벨　💬 커뮤니티",
            inline=False,
        )
        embed.set_footer(text="ASTRA에 오신 걸 환영합니다 🚀")
        try:
            await channel.send(
                content=f"{member.mention} 환영합니다!",
                embed=embed,
                allowed_mentions=discord.AllowedMentions(users=True),
            )
        except (discord.Forbidden, discord.HTTPException):
            return

    async def _ensure_required_roles(self, guild: discord.Guild) -> None:
        """필요한 역할이 없으면 생성하고, 이름이 다르면 자동으로 수정합니다."""
        for role_def in cfg.REQUIRED_MEMBER_ROLES:
            role_id   = cfg.optional_int(role_def.get("id"))
            role_name = role_def["name"]
            # ID로 먼저 탐색
            role: discord.Role | None = guild.get_role(role_id) if role_id else None
            if role is not None:
                # ID로 찾았지만 이름이 다르면 설정 이름으로 수정
                if role.name != role_name:
                    try:
                        await role.edit(name=role_name, reason="봇 자동 동기화: 역할 이름 변경")
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                continue
            # 이름으로 탐색
            role = discord.utils.get(guild.roles, name=role_name)
            if role is not None:
                continue
            # 없으면 생성
            try:
                await guild.create_role(
                    name=role_name,
                    color=discord.Color(role_def.get("color", 0x99aab5)),
                    hoist=role_def.get("hoist", False),
                    reason=role_def.get("reason", "봇 자동 생성"),
                )
            except (discord.Forbidden, discord.HTTPException):
                pass

    @staticmethod
    def _strip_decoration(nick: str) -> str:
        """
        닉네임에서 알려진 접두/접미어를 모두 시도해 이름만 반환합니다.
        구 포맷·띄어쓰기 없는 경우도 처리합니다.
        """
        return strip_nick_decoration(nick)

    @staticmethod
    def _expected_format(member: discord.Member) -> tuple[str, str] | None:
        """
        멤버의 역할에 따라 올바른 (prefix, suffix)를 반환합니다.
        외부인이거나 관리자 권한이 있으면 None 반환 (수정 안 함).
        """
        if member.guild_permissions.administrator:
            return None
        role_ids = {r.id for r in member.roles}
        newcomer_id = cfg.optional_int(cfg.NEWCOMER_ROLE_ID)
        crew_id     = cfg.optional_int(cfg.CREW_ROLE_ID)
        if newcomer_id and newcomer_id in role_ids:
            return str(cfg.NEWCOMER_PREFIX), str(cfg.NEWCOMER_SUFFIX)
        if crew_id and crew_id in role_ids:
            return str(cfg.CREW_PREFIX), str(cfg.CREW_SUFFIX)
        return None  # 외부인 등 — 포맷 강제 안 함

    async def _sync_all_nicknames(self, guild: discord.Guild) -> None:
        """
        서버원 전체 닉네임을 역할에 맞는 포맷으로 일괄 수정합니다.
        관리자 권한 보유자와 포맷이 이미 맞는 멤버는 건너뜁니다.
        """
        import asyncio
        for member in guild.members:
            if member.bot:
                continue
            fmt = self._expected_format(member)
            if fmt is None:
                continue
            prefix, suffix = fmt
            current = member.nick or member.name or ""
            # 가운데 이름 추출
            middle = self._strip_decoration(current)
            if not middle:
                continue
            new_nick = f"{prefix}{middle}{suffix}"
            if len(new_nick) > 32:
                continue
            # 이미 정확히 맞는 포맷이면 건너뜀
            if current == new_nick:
                continue
            try:
                await member.edit(nick=new_nick, reason="봇 시작: 닉네임 포맷 일괄 동기화")
            except (discord.Forbidden, discord.HTTPException):
                pass
            await asyncio.sleep(0.5)  # rate-limit 방지

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            await self._ensure_required_roles(guild)
            await self._sync_all_nicknames(guild)
            if guild.id in self._intro_panel_synced_guilds:
                continue
            ok, _message = await self._upsert_intro_panel(guild)
            if ok:
                self._intro_panel_synced_guilds.add(guild.id)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        # 외부인 역할 부여 (자기소개 전, 닉네임 포맷은 아직 적용 안 함)
        default_role = self._get_role_from_setting(member.guild, "join_default_role_id")
        if default_role:
            try:
                await member.add_roles(default_role, reason="서버 입장: 외부인 역할 부여")
            except (discord.Forbidden, discord.HTTPException):
                pass
        await self._send_onboarding_embed(member)

    async def _send_route_log(
        self,
        member: discord.Member,
        source_channel: discord.TextChannel,
        nickname: str,
        birth_year: int,
        route: str,
    ) -> None:
        log_channel_id_raw = self._get_setting(member.guild.id, "intro_route_log_channel_id")
        if not log_channel_id_raw:
            return

        try:
            log_channel = member.guild.get_channel(int(log_channel_id_raw))
        except ValueError:
            return

        if not isinstance(log_channel, discord.TextChannel):
            return

        embed = discord.Embed(title="신규 유입 로그", color=0x67C587)
        embed.add_field(name="유저", value=f"{member.mention} (`{member.id}`)", inline=False)
        embed.add_field(name="닉네임", value=nickname, inline=True)
        embed.add_field(name="출생연도", value=str(birth_year), inline=True)
        embed.add_field(name="들어온 경로", value=route, inline=False)
        embed.add_field(name="작성 채널", value=source_channel.mention, inline=False)
        await log_channel.send(embed=embed)

    async def _complete_intro_submission(
        self,
        member: discord.Member,
        data: IntroSubmission,
        *,
        source_channel_id: int,
    ) -> tuple[bool, str]:
        source_channel = member.guild.get_channel(source_channel_id)
        if not isinstance(source_channel, discord.TextChannel):
            return False, "자기소개 작성 채널을 찾지 못했습니다."

        # 자기소개 완료 → 지원자(신입사원) 역할 부여, NEWCOMER prefix 적용
        # (레벨 10 달성 시 지원자 역할 제거 + CREW prefix 로 자동 전환)
        prefix = str(cfg.NEWCOMER_PREFIX)
        suffix = str(cfg.NEWCOMER_SUFFIX)
        middle = strip_nick_decoration(data.nickname)
        if not middle:
            return False, "닉네임에서 사용할 수 있는 글자를 찾지 못했습니다."

        new_nick = f"{prefix}{middle}{suffix}".strip()
        if len(new_nick) > 32:
            return False, "접두/접미 포함 닉네임 길이가 32자를 초과합니다. 이름을 줄여주세요."

        try:
            await member.edit(nick=new_nick)
        except discord.Forbidden:
            return False, "봇에 닉네임 변경 권한이 없습니다."
        except discord.HTTPException:
            return False, "닉네임 변경 중 오류가 발생했습니다."

        await self._apply_age_roles(member, data.birth_year)
        await self._apply_intro_completion_roles(member)
        await self._send_route_log(
            member,
            source_channel,
            nickname=data.nickname,
            birth_year=data.birth_year,
            route=data.route,
        )
        await self._send_intro_complete_message(member)
        return True, "자기소개가 처리되었습니다."

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        intro_channel_id_raw = self._get_setting(message.guild.id, "intro_channel_id")
        if not intro_channel_id_raw:
            return

        try:
            intro_channel_id = int(intro_channel_id_raw)
        except ValueError:
            return

        if message.channel.id != intro_channel_id:
            return
        await message.reply("자기소개는 위 안내 임베드의 `자기소개 작성` 버튼으로 작성해 주세요.", delete_after=8)


async def setup(bot):
    await bot.add_cog(Onboarding(bot))
