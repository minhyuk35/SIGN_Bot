# -*- coding: utf-8 -*-
import discord
from discord import app_commands
from discord.ext import commands

CURRENT_PLAN = "enterprise"


class Plan(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _send_plan_info(self, send):
        embed = discord.Embed(title="서버 플랜", color=0x5AA9E6)
        embed.add_field(name="현재 플랜", value=CURRENT_PLAN, inline=False)
        embed.add_field(name="안내", value="지정 서버 전용 하드코딩 모드라 플랜 제한을 사용하지 않습니다.", inline=False)
        await send(embed=embed)

    @commands.command(name="플랜")
    async def plan_info(self, ctx: commands.Context):
        await self._send_plan_info(ctx.send)

    @commands.command(name="플랜목록")
    async def plan_list(self, ctx: commands.Context):
        await ctx.send("하드코딩 모드에서는 플랜 제한을 사용하지 않습니다.")

    @commands.command(name="플랜설정")
    @commands.has_permissions(administrator=True)
    async def plan_set(self, ctx: commands.Context, plan_name: str):
        await ctx.send("하드코딩 모드에서는 플랜 설정을 사용하지 않습니다.")

    @app_commands.command(name="플랜", description="현재 서버 플랜 정보를 확인합니다")
    @app_commands.guild_only()
    async def plan_info_slash(self, interaction: discord.Interaction):
        embed = discord.Embed(title="서버 플랜", color=0x5AA9E6)
        embed.add_field(name="현재 플랜", value=CURRENT_PLAN, inline=False)
        embed.add_field(name="안내", value="지정 서버 전용 하드코딩 모드라 플랜 제한을 사용하지 않습니다.", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="플랜설정", description="서버 플랜 설정 안내")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def plan_set_slash(self, interaction: discord.Interaction, plan_name: str):
        await interaction.response.send_message("하드코딩 모드에서는 플랜 설정을 사용하지 않습니다.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Plan(bot))
