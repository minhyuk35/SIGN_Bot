import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from .database import get_db_connection

POINTS_ADMIN_OWNER_ID = 496589424939761665


class PointsAdminSlash(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _owner_guard(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        is_admin = isinstance(member, discord.Member) and member.guild_permissions.administrator
        if member.id == POINTS_ADMIN_OWNER_ID or is_admin:
            return True
        await interaction.response.send_message(
            "관리자만 사용할 수 있습니다.",
            ephemeral=True,
        )
        return False

    @staticmethod
    def _give_points(guild_id: int, member_id: int, amount: int) -> int:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT points FROM points WHERE guild_id = ? AND user_id = ?",
            (str(guild_id), str(member_id)),
        )
        result = cursor.fetchone()

        if result:
            new_points = int(result[0]) + amount
            cursor.execute(
                "UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?",
                (new_points, str(guild_id), str(member_id)),
            )
        else:
            new_points = amount
            cursor.execute(
                "INSERT INTO points (guild_id, user_id, points) VALUES (?, ?, ?)",
                (str(guild_id), str(member_id), amount),
            )

        conn.commit()
        conn.close()
        return new_points

    @staticmethod
    def _confiscate_points(guild_id: int, member_id: int, amount: int) -> tuple[bool, int | None]:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT points FROM points WHERE guild_id = ? AND user_id = ?",
            (str(guild_id), str(member_id)),
        )
        result = cursor.fetchone()

        if not result:
            conn.close()
            return False, None

        user_points = int(result[0])
        if amount > user_points:
            conn.close()
            return False, user_points

        new_points = user_points - amount
        cursor.execute(
            "UPDATE points SET points = ? WHERE guild_id = ? AND user_id = ?",
            (new_points, str(guild_id), str(member_id)),
        )
        conn.commit()
        conn.close()
        return True, new_points

    @app_commands.command(name="포인트주기", description="관리자가 유저에게 포인트를 지급합니다")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(member="포인트를 지급할 유저", amount="지급할 포인트 (예: 10000)")
    async def give_points_slash(self, interaction: discord.Interaction, member: discord.Member, amount: int):
        if not interaction.guild:
            return
        if not await self._owner_guard(interaction):
            return

        if amount <= 0:
            await interaction.response.send_message("지급 포인트는 1 이상이어야 합니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        new_points = await asyncio.to_thread(self._give_points, interaction.guild.id, member.id, amount)
        await interaction.followup.send(
            f"{member.mention}에게 {amount} 포인트를 지급했습니다. 현재 포인트: {new_points}",
            ephemeral=True,
        )

    @app_commands.command(name="포인트압수", description="관리자가 유저 포인트를 차감합니다")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(member="포인트를 차감할 유저", amount="차감할 포인트 (예: 10000)")
    async def confiscate_points_slash(self, interaction: discord.Interaction, member: discord.Member, amount: int):
        if not interaction.guild:
            return
        if not await self._owner_guard(interaction):
            return

        if amount <= 0:
            await interaction.response.send_message("차감 포인트는 1 이상이어야 합니다.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        success, result = await asyncio.to_thread(
            self._confiscate_points,
            interaction.guild.id,
            member.id,
            amount,
        )

        if result is None:
            await interaction.followup.send("해당 유저의 포인트 데이터가 없습니다.", ephemeral=True)
            return

        if not success:
            await interaction.followup.send(
                f"차감 포인트가 현재 보유 포인트보다 큽니다. 현재 포인트: {result}",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            f"{member.mention}의 포인트 {amount}를 차감했습니다. 현재 포인트: {result}",
            ephemeral=True,
        )


async def setup(bot):
    await bot.add_cog(PointsAdminSlash(bot))
