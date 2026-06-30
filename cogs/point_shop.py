from __future__ import annotations

import asyncio
import re

import discord
from discord.ext import commands

from .db_repo import (
    POINT_SHOP_EMBED_DEFAULTS,
    append_point_shop_item,
    delete_point_shop_item,
    get_point_shop_items,
    load_points_map,
    save_points_map,
)

SHOP_CURRENCY = "P"
MAX_SHOP_ITEMS = 25
_shop_embed_overrides: dict[str, str] = {}


def _shop_embed_setting(key: str) -> str:
    return _shop_embed_overrides.get(key) or POINT_SHOP_EMBED_DEFAULTS.get(key, "")


def _normalize_hex_color(raw: str | None, default: int = 0x5865F2) -> int:
    if not raw:
        return default
    value = str(raw).strip().lower().replace("#", "").replace("0x", "")
    try:
        return int(value, 16)
    except ValueError:
        return default


def _truncate(value: str, max_len: int) -> str:
    text = (value or "").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


class ShopEmbedModal(discord.ui.Modal):
    def __init__(self, parent_view: "ShopSettingsView", guild_id: int):
        super().__init__(title="상점 임베드 설정")
        self.parent_view = parent_view

        self.title_input = discord.ui.TextInput(
            label="제목",
            required=False,
            max_length=100,
            default=_shop_embed_setting("point_shop_embed_title"),
        )
        self.desc_input = discord.ui.TextInput(
            label="본문",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=1000,
            default=(
                _shop_embed_setting("point_shop_embed_description")
            ),
        )
        self.color_input = discord.ui.TextInput(
            label="색상 (#hex)",
            required=False,
            max_length=16,
            default=_shop_embed_setting("point_shop_embed_color"),
        )
        self.thumb_input = discord.ui.TextInput(
            label="썸네일 URL (선택)",
            required=False,
            max_length=300,
            default=_shop_embed_overrides.get("point_shop_embed_thumbnail_url", ""),
        )
        self.image_input = discord.ui.TextInput(
            label="배너 이미지 URL (선택)",
            required=False,
            max_length=300,
            default=_shop_embed_overrides.get("point_shop_embed_image_url", ""),
        )

        self.add_item(self.title_input)
        self.add_item(self.desc_input)
        self.add_item(self.color_input)
        self.add_item(self.thumb_input)
        self.add_item(self.image_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not await self.parent_view.ensure_owner_admin(interaction):
            return

        values = {
            "point_shop_embed_title": str(self.title_input.value or "").strip(),
            "point_shop_embed_description": str(self.desc_input.value or "").strip(),
            "point_shop_embed_color": str(self.color_input.value or "").strip(),
            "point_shop_embed_thumbnail_url": str(self.thumb_input.value or "").strip(),
            "point_shop_embed_image_url": str(self.image_input.value or "").strip(),
        }
        values["point_shop_embed_footer"] = _shop_embed_setting("point_shop_embed_footer")
        _shop_embed_overrides.update(values)
        await interaction.response.send_message("상점 임베드 설정을 저장했습니다.", ephemeral=True)
        await self.parent_view.refresh_panel()


class ShopFooterModal(discord.ui.Modal):
    def __init__(self, parent_view: "ShopSettingsView", guild_id: int):
        super().__init__(title="상점 푸터 설정")
        self.parent_view = parent_view
        self.footer_input = discord.ui.TextInput(
            label="푸터 문구",
            required=False,
            max_length=200,
            default=_shop_embed_setting("point_shop_embed_footer"),
        )
        self.add_item(self.footer_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not await self.parent_view.ensure_owner_admin(interaction):
            return

        _shop_embed_overrides["point_shop_embed_footer"] = str(self.footer_input.value or "").strip()
        await interaction.response.send_message("상점 푸터를 저장했습니다.", ephemeral=True)
        await self.parent_view.refresh_panel()


class ShopAddItemModal(discord.ui.Modal):
    def __init__(self, parent_view: "ShopSettingsView"):
        super().__init__(title="상점 상품 추가")
        self.parent_view = parent_view

        self.name_input = discord.ui.TextInput(label="상품 이름", required=True, max_length=80, placeholder="예: VIP 역할")
        self.price_input = discord.ui.TextInput(label="상품 가격", required=True, max_length=16, placeholder="예: 5000")
        self.role_input = discord.ui.TextInput(
            label="지급 역할 (ID/멘션/이름)",
            required=True,
            max_length=120,
            placeholder="예: 1234567890 또는 @VIP 또는 VIP",
        )
        self.desc_input = discord.ui.TextInput(
            label="상품 설명",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=300,
            placeholder="구매 시 지급되는 내용",
        )

        self.add_item(self.name_input)
        self.add_item(self.price_input)
        self.add_item(self.role_input)
        self.add_item(self.desc_input)

    def _resolve_role(self, guild: discord.Guild, raw: str) -> discord.Role | None:
        value = raw.strip()
        if not value:
            return None
        mention = re.fullmatch(r"<@&(\d+)>", value)
        if mention:
            return guild.get_role(int(mention.group(1)))
        if value.isdigit():
            return guild.get_role(int(value))
        return discord.utils.get(guild.roles, name=value)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not await self.parent_view.ensure_owner_admin(interaction):
            return

        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return

        items = await asyncio.to_thread(get_point_shop_items, guild.id)
        if len(items) >= MAX_SHOP_ITEMS:
            await interaction.response.send_message(f"상품은 최대 {MAX_SHOP_ITEMS}개까지 등록할 수 있습니다.", ephemeral=True)
            return

        price_raw = str(self.price_input.value).strip()
        if not price_raw.isdigit():
            await interaction.response.send_message("상품 가격은 숫자만 입력해 주세요.", ephemeral=True)
            return

        price = int(price_raw)
        if price <= 0:
            await interaction.response.send_message("상품 가격은 1 이상이어야 합니다.", ephemeral=True)
            return

        role = self._resolve_role(guild, str(self.role_input.value))
        if role is None:
            await interaction.response.send_message(
                "입력한 역할을 찾지 못했습니다. 먼저 서버에서 역할을 만든 뒤 설정해 주세요.",
                ephemeral=True,
            )
            return

        item_name = _truncate(str(self.name_input.value), 80)
        description = _truncate(str(self.desc_input.value or ""), 300)
        order_no = await asyncio.to_thread(
            append_point_shop_item,
            guild.id,
            item_name=item_name,
            role_name=role.name,
            role_id=role.id,
            price=price,
            description=description,
        )
        await interaction.response.send_message(f"{order_no}번 상품을 추가했습니다.", ephemeral=True)
        await self.parent_view.refresh_panel()


class ShopRemoveItemModal(discord.ui.Modal):
    def __init__(self, parent_view: "ShopSettingsView"):
        super().__init__(title="상점 상품 삭제")
        self.parent_view = parent_view
        self.number_input = discord.ui.TextInput(label="삭제할 상품 번호", required=True, max_length=4, placeholder="예: 2")
        self.add_item(self.number_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not await self.parent_view.ensure_owner_admin(interaction):
            return

        raw = str(self.number_input.value).strip()
        if not raw.isdigit():
            await interaction.response.send_message("상품 번호는 숫자만 입력해 주세요.", ephemeral=True)
            return

        deleted = await asyncio.to_thread(delete_point_shop_item, interaction.guild.id, int(raw))
        if not deleted:
            await interaction.response.send_message("해당 번호의 상품이 없습니다.", ephemeral=True)
            return

        await interaction.response.send_message(f"{raw}번 상품을 삭제했습니다.", ephemeral=True)
        await self.parent_view.refresh_panel()


class ShopSettingsView(discord.ui.View):
    def __init__(self, cog: "PointShop", owner_id: int, guild_id: int):
        super().__init__(timeout=900)
        self.cog = cog
        self.owner_id = owner_id
        self.guild_id = guild_id
        self.message: discord.Message | None = None

    async def ensure_owner_admin(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("설정 패널을 연 관리자만 조작할 수 있습니다.", ephemeral=True)
            return False
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("관리자만 사용할 수 있습니다.", ephemeral=True)
            return False
        return True

    async def refresh_panel(self) -> None:
        if not self.message:
            return
        guild = self.message.guild
        if guild is None:
            return
        embed = await asyncio.to_thread(self.cog.build_setup_embed, guild)
        await self.message.edit(embed=embed, view=self)

    @discord.ui.button(label="임베드 편집", style=discord.ButtonStyle.primary)
    async def edit_embed(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not await self.ensure_owner_admin(interaction):
            return
        await interaction.response.send_modal(ShopEmbedModal(self, interaction.guild.id))

    @discord.ui.button(label="푸터 편집", style=discord.ButtonStyle.secondary)
    async def edit_footer(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not await self.ensure_owner_admin(interaction):
            return
        await interaction.response.send_modal(ShopFooterModal(self, interaction.guild.id))

    @discord.ui.button(label="상품 추가", style=discord.ButtonStyle.success)
    async def add_item(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not await self.ensure_owner_admin(interaction):
            return
        await interaction.response.send_modal(ShopAddItemModal(self))

    @discord.ui.button(label="상품 삭제", style=discord.ButtonStyle.danger)
    async def remove_item(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not await self.ensure_owner_admin(interaction):
            return
        await interaction.response.send_modal(ShopRemoveItemModal(self))

    @discord.ui.button(label="상점 미리보기", style=discord.ButtonStyle.secondary)
    async def preview_shop(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not await self.ensure_owner_admin(interaction):
            return
        embed = self.cog.build_shop_embed(interaction.guild)
        await interaction.response.send_message(embed=embed, ephemeral=True)


class PointShop(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _resolve_role_from_text(self, guild: discord.Guild, raw: str) -> discord.Role | None:
        value = (raw or "").strip()
        if not value:
            return None
        mention = re.fullmatch(r"<@&(\d+)>", value)
        if mention:
            return guild.get_role(int(mention.group(1)))
        if value.isdigit():
            return guild.get_role(int(value))
        return discord.utils.get(guild.roles, name=value)

    def _parse_item_text(self, raw: str) -> tuple[str, str]:
        parts = (raw or "").split("|", 1)
        name = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else ""
        return _truncate(name, 80), _truncate(desc, 300)

    def _shop_embed_values(self, guild_id: int) -> dict[str, str]:
        return {
            "title": _shop_embed_setting("point_shop_embed_title"),
            "description": _shop_embed_setting("point_shop_embed_description"),
            "color": _shop_embed_setting("point_shop_embed_color"),
            "thumbnail": _shop_embed_overrides.get("point_shop_embed_thumbnail_url", ""),
            "image": _shop_embed_overrides.get("point_shop_embed_image_url", ""),
            "footer": _shop_embed_setting("point_shop_embed_footer"),
        }

    def build_shop_embed(self, guild: discord.Guild) -> discord.Embed:
        values = self._shop_embed_values(guild.id)
        items = get_point_shop_items(guild.id)

        embed = discord.Embed(
            title=values["title"],
            description=values["description"],
            color=_normalize_hex_color(values["color"]),
        )
        if values["thumbnail"].startswith("http"):
            embed.set_thumbnail(url=values["thumbnail"])
        if values["image"].startswith("http"):
            embed.set_image(url=values["image"])
        if values["footer"]:
            embed.set_footer(text=values["footer"])

        if not items:
            embed.add_field(name="상품 목록", value="등록된 상품이 없습니다.", inline=False)
            return embed

        lines: list[str] = []
        for item in items:
            item_no = int(item["item_order"])
            name = _truncate(str(item["item_name"]), 80)
            price = int(item["price"])
            desc = _truncate(str(item["description"]), 280) or "설명 없음"
            lines.append(f"{item_no}. **{name}** **{price:,}{SHOP_CURRENCY}**\n{desc}")

        chunk_size = 6
        for idx in range(0, len(lines), chunk_size):
            title = "상품 목록" if idx == 0 else "상품 목록 (계속)"
            embed.add_field(name=title, value="\n\n".join(lines[idx : idx + chunk_size]), inline=False)
        return embed

    def build_setup_embed(self, guild: discord.Guild) -> discord.Embed:
        values = self._shop_embed_values(guild.id)
        items = get_point_shop_items(guild.id)
        embed = discord.Embed(title="상점 설정 패널", color=0x5865F2)
        embed.description = (
            "버튼으로 임베드/상품을 관리하세요.\n"
            "구매는 `상점구매 <번호>`로 진행됩니다."
        )
        embed.add_field(
            name="임베드 설정",
            value=(
                f"- 제목: `{_truncate(values['title'], 60)}`\n"
                f"- 본문: `{_truncate(values['description'], 80)}`\n"
                f"- 색상: `{values['color']}`\n"
                f"- 썸네일: {values['thumbnail'] or '미설정'}\n"
                f"- 배너: {values['image'] or '미설정'}\n"
                f"- 푸터: `{_truncate(values['footer'], 60)}`"
            ),
            inline=False,
        )

        if items:
            lines = [
                f"{int(item['item_order'])}. **{_truncate(str(item['item_name']), 40)}** "
                f"**{int(item['price']):,}{SHOP_CURRENCY}** -> @{_truncate(str(item['role_name']), 30)}"
                for item in items
            ]
            embed.add_field(name=f"상품 ({len(items)}개)", value="\n".join(lines[:20]), inline=False)
            if len(lines) > 20:
                embed.add_field(name="안내", value=f"표시는 20개까지만 노출됩니다. 전체 개수: {len(lines)}", inline=False)
        else:
            embed.add_field(name="상품", value="등록된 상품이 없습니다.", inline=False)

        embed.set_footer(text="관리자만 변경 가능")
        return embed

    @commands.command(name="상점", aliases=["상점열기"])
    @commands.guild_only()
    async def show_shop(self, ctx: commands.Context, *, action: str = ""):
        text = (action or "").strip()
        if not text or text in {"열기", "보기", "목록"}:
            embed = await asyncio.to_thread(self.build_shop_embed, ctx.guild)
            await ctx.send(embed=embed)
            return

        if text.startswith("구매"):
            raw_number = text[2:].strip()
            if not raw_number.isdigit():
                await ctx.send("형식: `상점 구매 <번호>`")
                return
            await self.buy_shop_item(ctx, int(raw_number))
            return

        if text.startswith("설정"):
            if not isinstance(ctx.author, discord.Member) or not ctx.author.guild_permissions.administrator:
                await ctx.send("관리자만 `상점 설정`을 사용할 수 있습니다.")
                return
            await self.shop_settings(ctx)
            return

        if text.startswith("추가"):
            if not isinstance(ctx.author, discord.Member) or not ctx.author.guild_permissions.administrator:
                await ctx.send("관리자만 `상점 추가`를 사용할 수 있습니다.")
                return
            payload = text[2:].strip()
            parts = payload.split(maxsplit=2)
            if len(parts) < 3:
                await ctx.send("형식: `상점 추가 <역할멘션/ID/이름> <가격> <상품명 | 설명>`")
                return

            role = self._resolve_role_from_text(ctx.guild, parts[0])
            if role is None:
                await ctx.send("역할을 찾지 못했습니다. 역할 멘션/ID/이름을 확인해 주세요.")
                return

            if not parts[1].isdigit():
                await ctx.send("가격은 숫자만 입력해 주세요.")
                return
            price = int(parts[1])
            if price <= 0:
                await ctx.send("가격은 1 이상이어야 합니다.")
                return

            items = await asyncio.to_thread(get_point_shop_items, ctx.guild.id)
            if len(items) >= MAX_SHOP_ITEMS:
                await ctx.send(f"상품은 최대 {MAX_SHOP_ITEMS}개까지 등록할 수 있습니다.")
                return

            item_name, desc = self._parse_item_text(parts[2])
            if not item_name:
                await ctx.send("상품명을 입력해 주세요. 형식: `상점 추가 <역할> <가격> <상품명 | 설명>`")
                return

            order_no = await asyncio.to_thread(
                append_point_shop_item,
                ctx.guild.id,
                item_name=item_name,
                role_name=role.name,
                role_id=role.id,
                price=price,
                description=desc,
            )
            await ctx.send(f"상점 {order_no}번 상품을 추가했습니다.")
            return

        await ctx.send(
            "사용법: `상점`, `상점 열기`, `상점 구매 <번호>`, `상점 추가 <역할> <가격> <상품명 | 설명>`, `상점 설정`"
        )

    @commands.command(name="상점구매", aliases=["구매"])
    @commands.guild_only()
    async def buy_shop_item(self, ctx: commands.Context, item_number: int):
        if item_number <= 0:
            await ctx.send("상품 번호는 1 이상이어야 합니다.")
            return

        items = await asyncio.to_thread(get_point_shop_items, ctx.guild.id)
        selected = next((item for item in items if int(item["item_order"]) == item_number), None)
        if selected is None:
            await ctx.send("해당 번호의 상품이 없습니다.")
            return

        role: discord.Role | None = None
        role_id = str(selected.get("role_id") or "").strip()
        role_name = str(selected.get("role_name") or "").strip()

        if role_id.isdigit():
            role = ctx.guild.get_role(int(role_id))
        if role is None and role_name:
            role = discord.utils.get(ctx.guild.roles, name=role_name)
        if role is None and role_name:
            try:
                role = await ctx.guild.create_role(name=role_name, reason="상점 상품 역할 자동 생성")
            except (discord.Forbidden, discord.HTTPException):
                await ctx.send("역할을 찾지 못했고 자동 생성에도 실패했습니다. 관리자에게 문의해 주세요.")
                return

        if role and role in ctx.author.roles:
            await ctx.send(f"{ctx.author.mention}님은 이미 `{role.name}` 역할을 가지고 있습니다.")
            return

        guild_id = str(ctx.guild.id)
        user_id = str(ctx.author.id)
        price = int(selected["price"])

        points_map = await asyncio.to_thread(load_points_map)
        guild_points = points_map.setdefault(guild_id, {})
        current_points = int(guild_points.get(user_id, 0))
        if current_points < price:
            await ctx.send(
                f"포인트가 부족합니다. 현재 `{current_points:,}{SHOP_CURRENCY}`, 필요 `{price:,}{SHOP_CURRENCY}`",
            )
            return

        guild_points[user_id] = current_points - price
        await asyncio.to_thread(save_points_map, points_map)

        if role is not None:
            try:
                await ctx.author.add_roles(role, reason=f"상점 구매: {selected['item_name']}")
            except (discord.Forbidden, discord.HTTPException):
                guild_points[user_id] = current_points
                await asyncio.to_thread(save_points_map, points_map)
                await ctx.send("역할 지급에 실패해 결제를 취소했습니다.")
                return

        remain = int(guild_points[user_id])
        embed = discord.Embed(title="구매 완료", color=0x2ECC71)
        embed.add_field(name="상품", value=str(selected["item_name"]), inline=True)
        embed.add_field(name="가격", value=f"{price:,}{SHOP_CURRENCY}", inline=True)
        embed.add_field(name="남은 포인트", value=f"{remain:,}{SHOP_CURRENCY}", inline=True)
        if role:
            embed.add_field(name="지급 역할", value=role.mention, inline=False)
        await ctx.send(embed=embed)

    @commands.command(name="상점추가")
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    async def add_shop_item_command(
        self,
        ctx: commands.Context,
        role: discord.Role,
        price: int,
        *,
        item_text: str,
    ):
        if price <= 0:
            await ctx.send("가격은 1 이상이어야 합니다.")
            return

        items = await asyncio.to_thread(get_point_shop_items, ctx.guild.id)
        if len(items) >= MAX_SHOP_ITEMS:
            await ctx.send(f"상품은 최대 {MAX_SHOP_ITEMS}개까지 등록할 수 있습니다.")
            return

        item_name, desc = self._parse_item_text(item_text)
        if not item_name:
            await ctx.send("형식: `상점추가 @역할 <가격> <상품명 | 설명>`")
            return

        order_no = await asyncio.to_thread(
            append_point_shop_item,
            ctx.guild.id,
            item_name=item_name,
            role_name=role.name,
            role_id=role.id,
            price=price,
            description=desc,
        )
        await ctx.send(f"상점 {order_no}번 상품을 추가했습니다.")

    @commands.command(name="상점설정")
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    async def shop_settings(self, ctx: commands.Context):
        view = ShopSettingsView(self, owner_id=ctx.author.id, guild_id=ctx.guild.id)
        embed = await asyncio.to_thread(self.build_setup_embed, ctx.guild)
        message = await ctx.send(embed=embed, view=view)
        view.message = message

    @shop_settings.error
    async def shop_settings_error(self, ctx: commands.Context, error: Exception):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("관리자만 `상점설정` 명령어를 사용할 수 있습니다.")
        elif isinstance(error, commands.NoPrivateMessage):
            await ctx.send("이 명령어는 서버에서만 사용할 수 있습니다.")

    @add_shop_item_command.error
    async def add_shop_item_error(self, ctx: commands.Context, error: Exception):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("관리자만 `상점추가` 명령어를 사용할 수 있습니다.")
        elif isinstance(error, commands.BadArgument):
            await ctx.send("형식: `상점추가 @역할 <가격> <상품명 | 설명>`")
        elif isinstance(error, commands.NoPrivateMessage):
            await ctx.send("이 명령어는 서버에서만 사용할 수 있습니다.")


async def setup(bot):
    await bot.add_cog(PointShop(bot))
