import asyncio
from typing import List, Tuple

import discord
from discord.ext import commands

from .db_repo import load_levels_map, load_points_map, load_wallet_balances_map


def _clean_name(member: discord.Member | None) -> str:
    if not member:
        return "알 수 없음"
    name = member.nick or member.name
    return name.strip() if name else "알 수 없음"


class Rankings(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def format_top(self, items: List[Tuple[str, int]], fetch_member) -> List[str]:
        lines = []
        for idx, (user_id, value) in enumerate(items[:10], start=1):
            member = fetch_member(int(user_id))
            lines.append(f"{idx}. {_clean_name(member)} - {value}")
        while len(lines) < 10:
            lines.append(f"{len(lines)+1}. -")
        return lines

    def build_embeds(self, guild: discord.Guild):
        points = load_points_map()
        levels = load_levels_map()
        wallet = load_wallet_balances_map()
        gid = str(guild.id)

        points_sorted = sorted(points.get(gid, {}).items(), key=lambda x: x[1], reverse=True)
        levels_sorted = sorted(levels.get(gid, {}).items(), key=lambda x: x[1][1], reverse=True)
        wallet_sorted = sorted(wallet.get(gid, {}).items(), key=lambda x: x[1], reverse=True)

        fetch_member = guild.get_member

        pts_lines = self.format_top(points_sorted, fetch_member)
        lvl_lines = []
        for idx, (uid, (_, lvl)) in enumerate(levels_sorted[:10], start=1):
            member = fetch_member(int(uid))
            lvl_lines.append(f"{idx}. {_clean_name(member)} - Lv {lvl}")
        while len(lvl_lines) < 10:
            lvl_lines.append(f"{len(lvl_lines)+1}. -")

        wal_lines = self.format_top(wallet_sorted, fetch_member)

        def embed_three():
            embed = discord.Embed(title="랭킹 (상위 10명)", color=0xCBD288)
            embed.add_field(name="포인트", value="\n".join(pts_lines), inline=True)
            embed.add_field(name="레벨", value="\n".join(lvl_lines), inline=True)
            embed.add_field(name="코인", value="\n".join(wal_lines), inline=True)
            return embed

        def embed_single(title, lines):
            return discord.Embed(title=title, description="\n".join(lines), color=0xCBD288)

        return [
            embed_three(),
            embed_single("포인트 랭킹", pts_lines),
            embed_single("레벨 랭킹", lvl_lines),
            embed_single("코인 랭킹", wal_lines),
        ]

    @commands.command(name="rank")
    async def rank(self, ctx):
        embeds = self.build_embeds(ctx.guild)
        if not embeds:
            await ctx.send("데이터가 없습니다.")
            return

        index = 0
        message = await ctx.send(embed=embeds[index])

        controls = ["◀️", "▶️", "⏹️"]
        for emoji in controls:
            await message.add_reaction(emoji)

        def check(reaction, user):
            return (
                reaction.message.id == message.id
                and user == ctx.author
                and str(reaction.emoji) in controls
            )

        while True:
            try:
                reaction, user = await self.bot.wait_for("reaction_add", timeout=60.0, check=check)
            except asyncio.TimeoutError:
                break

            emoji = str(reaction.emoji)
            if emoji == "◀️":
                index = (index - 1) % len(embeds)
                await message.edit(embed=embeds[index])
            elif emoji == "▶️":
                index = (index + 1) % len(embeds)
                await message.edit(embed=embeds[index])
            elif emoji == "⏹️":
                break

            try:
                await message.remove_reaction(reaction.emoji, user)
            except Exception:
                pass