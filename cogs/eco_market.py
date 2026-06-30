from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from . import eco_data, eco_db
from .eco_data import GACHA_PACKS, ITEM_INFO, RARITY_META, item_label, seed_key

_ITEM_CHOICES = [app_commands.Choice(name=f"{v[1]} {v[0]}", value=k) for k, v in list(ITEM_INFO.items())[:25]]
MARKET_FEE_RATE = 0.05  # 등록 수수료(가격의 5%, 포인트 sink)


class EcoMarket(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    market = app_commands.Group(name="마켓", description="ASTRA 생태계 — 유저 거래소")

    @market.command(name="목록", description="판매 중인 매물을 봅니다.")
    @app_commands.guild_only()
    async def listings(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        rows = await self.bot.loop.run_in_executor(None, eco_db.get_open_listings, str(interaction.guild.id))
        embed = discord.Embed(title="🤝 거래소", color=0x22D3EE)
        if not rows:
            embed.description = "매물이 없습니다. `/마켓 등록` 으로 올려보세요!"
        else:
            lines = []
            for i, r in enumerate(rows):
                lines.append(f"`{i+1}` {item_label(r['item_key'])} ×{r['qty']} — **{r['price']:,}** P  ·  <@{r['seller_id']}>")
            embed.description = "\n".join(lines)
        embed.set_footer(text="구매: /마켓 구매 [번호] · 취소: /마켓 취소 [번호]")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @market.command(name="등록", description="아이템을 판매 등록합니다. (등록 즉시 보관됨)")
    @app_commands.describe(아이템="판매할 아이템", 수량="개수", 가격="총 판매가(포인트)")
    @app_commands.choices(아이템=_ITEM_CHOICES)
    @app_commands.guild_only()
    async def register(self, interaction: discord.Interaction, 아이템: app_commands.Choice[str], 수량: int, 가격: int):
        if not interaction.guild:
            return
        if 수량 < 1 or 가격 < 1:
            await interaction.response.send_message("수량/가격은 1 이상.", ephemeral=True)
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        lid = await self.bot.loop.run_in_executor(None, eco_db.create_listing, g, u, 아이템.value, 수량, 가격)
        if not lid:
            await interaction.response.send_message("보유 수량이 부족합니다.", ephemeral=True)
            return
        await interaction.response.send_message(f"🏷️ {item_label(아이템.value)} ×{수량} 을(를) **{가격:,}** P에 등록했어요.", ephemeral=True)

    @market.command(name="구매", description="매물 번호로 구매합니다.")
    @app_commands.describe(번호="/마켓 목록 의 번호")
    @app_commands.guild_only()
    async def buy(self, interaction: discord.Interaction, 번호: int):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        rows = await self.bot.loop.run_in_executor(None, eco_db.get_open_listings, g)
        if 번호 < 1 or 번호 > len(rows):
            await interaction.response.send_message("올바른 번호를 입력하세요. (`/마켓 목록`)", ephemeral=True)
            return
        listing = rows[번호 - 1]
        ok, info = await self.bot.loop.run_in_executor(None, eco_db.buy_listing, g, u, listing["listing_id"])
        if not ok:
            await interaction.response.send_message(str(info), ephemeral=True)
            return
        await interaction.response.send_message(
            f"✅ {item_label(info['item_key'])} ×{info['qty']} 구매 완료! (−{info['price']:,} P)", ephemeral=True)

    @market.command(name="취소", description="내 매물을 취소하고 아이템을 돌려받습니다.")
    @app_commands.describe(번호="/마켓 목록 의 번호")
    @app_commands.guild_only()
    async def cancel(self, interaction: discord.Interaction, 번호: int):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        rows = await self.bot.loop.run_in_executor(None, eco_db.get_open_listings, g)
        mine = [r for r in rows if r["seller_id"] == u]
        if 번호 < 1 or 번호 > len(rows):
            await interaction.response.send_message("올바른 번호를 입력하세요.", ephemeral=True)
            return
        target = rows[번호 - 1]
        if target["seller_id"] != u:
            await interaction.response.send_message("본인 매물만 취소할 수 있어요.", ephemeral=True)
            return
        ok = await self.bot.loop.run_in_executor(None, eco_db.cancel_listing, g, u, target["listing_id"])
        if not ok:
            await interaction.response.send_message("취소에 실패했어요(이미 판매/취소됨).", ephemeral=True)
            return
        await interaction.response.send_message(f"↩️ {item_label(target['item_key'])} ×{target['qty']} 을(를) 회수했어요.", ephemeral=True)

    # ── 가챠 ───────────────────────────────────────────────────────────────────
    @app_commands.command(name="뽑기", description="포인트로 팩을 뽑습니다.")
    @app_commands.describe(팩="뽑을 팩")
    @app_commands.choices(팩=[app_commands.Choice(name=f"{v[0]} ({v[1]:,}P)", value=k) for k, v in GACHA_PACKS.items()])
    @app_commands.guild_only()
    async def gacha(self, interaction: discord.Interaction, 팩: app_commands.Choice[str]):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        pack = 팩.value
        _name, price = GACHA_PACKS[pack]

        if pack == "씨앗":
            bases = eco_data.roll_seed_bases(3)
            from collections import Counter
            items = [(seed_key(b), n) for b, n in Counter(bases).items()]
            ok = await self.bot.loop.run_in_executor(None, eco_db.spend_points_and_add_items, g, u, price, items)
            if not ok:
                await interaction.response.send_message(f"포인트 부족 (필요 {price:,}P).", ephemeral=True)
                return
            desc = "\n".join(f"🌱 {eco_data.SEEDS[b].seed_name} ×{n}" for b, n in Counter(bases).items())
            await interaction.response.send_message(embed=discord.Embed(title="🎁 씨앗 팩!", description=desc, color=0x16A085), ephemeral=True)
            return

        if pack == "생명체":
            ok = await self.bot.loop.run_in_executor(None, eco_db.spend_points_and_add_items, g, u, price, [])
            if not ok:
                await interaction.response.send_message(f"포인트 부족 (필요 {price:,}P).", ephemeral=True)
                return
            c = eco_data.roll_spawn()
            first = await self.bot.loop.run_in_executor(None, eco_db.add_catch, g, u, c.id)
            await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, c.drop_key, 1)
            label, color, _w, _b, emoji = RARITY_META[c.rarity]
            embed = discord.Embed(title="🎁 생명체 팩!", description=f"{emoji} **{label}** {c.emoji} **{c.name}**" + (" · 📖신규!" if first else ""), color=color)
            embed.add_field(name="재료", value=f"{eco_data.material_name(c.drop_key)} ×1", inline=True)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        # 알 팩 → 우주 알 아이템 (부화는 /펫 부화, 거래 가능)
        ok = await self.bot.loop.run_in_executor(None, eco_db.spend_points_and_add_items, g, u, price, [("egg", 1)])
        if not ok:
            await interaction.response.send_message(f"포인트 부족 (필요 {price:,}P).", ephemeral=True)
            return
        await interaction.response.send_message(
            embed=discord.Embed(title="🥚 알 획득!", description="🥚 **우주 알** ×1 을(를) 얻었어요! `/펫 부화` 로 부화시키세요. (부화기 보유 시 등급 ↑)", color=0xF1C40F), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoMarket(bot))
