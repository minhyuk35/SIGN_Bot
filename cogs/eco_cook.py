from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from . import eco_data, eco_db
from .eco_data import RECIPES, apply_exp, item_label


class EcoCook(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    eco_group = app_commands.Group(name="요리", description="ASTRA 생태계 — 요리/제작")

    @eco_group.command(name="목록", description="레시피 목록과 제작 가능 여부를 봅니다.")
    @app_commands.guild_only()
    async def recipes(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        inv = await self.bot.loop.run_in_executor(None, eco_db.get_inventory, g, u)
        clv, _ = await self.bot.loop.run_in_executor(None, eco_db.get_skill, g, u, "cooking")
        embed = discord.Embed(title="📖 레시피", description=f"요리 Lv.**{clv}**", color=0xE67E22)
        for r in RECIPES.values():
            ing = " + ".join(f"{item_label(k)}×{v}" for k, v in r.ingredients.items())
            can = clv >= r.cook_level and all(inv.get(k, 0) >= v for k, v in r.ingredients.items())
            mark = "✅" if can else ("🔒" if clv < r.cook_level else "❌재료부족")
            eff = ""
            if r.effect.get("type") == "pet_exp":
                eff = f"펫 EXP +{r.effect['value']}"
            elif r.effect.get("type") == "pet_intimacy":
                eff = f"펫 친밀도 +{r.effect['value']}"
            elif r.effect.get("type") == "fertilizer":
                eff = "비료(성장 보조)"
            elif r.effect.get("type") == "catch_net":
                eff = "포획망"
            elif r.effect.get("type") == "incubator":
                eff = "부화기"
            embed.add_field(name=f"{r.emoji} {r.name} {mark}  (요리Lv.{r.cook_level})",
                            value=f"{ing}\n→ {eff}", inline=False)
        embed.set_footer(text="제작: /요리 만들기")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @eco_group.command(name="만들기", description="레시피로 음식/아이템을 만듭니다.")
    @app_commands.describe(레시피="만들 레시피")
    @app_commands.choices(레시피=[app_commands.Choice(name=f"{r.emoji} {r.name}", value=k) for k, r in RECIPES.items()])
    @app_commands.guild_only()
    async def make(self, interaction: discord.Interaction, 레시피: app_commands.Choice[str]):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        r = RECIPES[레시피.value]
        clv, cexp = await self.bot.loop.run_in_executor(None, eco_db.get_skill, g, u, "cooking")
        if clv < r.cook_level:
            await interaction.response.send_message(f"요리 레벨 **{r.cook_level}** 이상 필요. (현재 Lv.{clv})", ephemeral=True)
            return
        ok = await self.bot.loop.run_in_executor(None, eco_db.craft, g, u, r.ingredients, r.key, 1)
        if not ok:
            await interaction.response.send_message("재료가 부족합니다. `/요리 목록`에서 확인하세요.", ephemeral=True)
            return
        new_lvl, new_exp = apply_exp(clv, cexp, r.cook_level * 20)
        await self.bot.loop.run_in_executor(None, eco_db.set_skill, g, u, "cooking", new_lvl, new_exp)
        embed = discord.Embed(title="🍳 제작 완료!", description=f"{r.emoji} **{r.name}** ×1 을(를) 만들었어요!", color=0x2ECC71)
        if new_lvl > clv:
            embed.add_field(name="📈 요리 레벨 업!", value=f"Lv.{clv} → **Lv.{new_lvl}**", inline=False)
        embed.set_footer(text=f"요리 Lv.{new_lvl} · /채집 가방")
        await interaction.response.send_message(embed=embed, ephemeral=True)
        await self.bot.loop.run_in_executor(None, eco_db.add_season_score, g, u, eco_data.current_season(), 2)
        dq = self.bot.get_cog("DailyQuest")
        if dq:
            try:
                await dq.record_action(interaction.guild.id, interaction.user.id, "cook")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoCook(bot))
