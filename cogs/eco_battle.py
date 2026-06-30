from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from . import eco_data, eco_db
from .db_repo import add_user_points
from .eco_data import PETS, RARITY_META, apply_exp, pet_stats_at

KST = timezone(timedelta(hours=9))
DAILY_BATTLE_CAP = 20


def _today() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def _resolve(a: dict, b: dict) -> tuple[str, list[str]]:
    """a, b: {name, hp, atk, dfn, spd}. 반환 (승자 'a'/'b', 로그)."""
    ah, bh = a["hp"], b["hp"]
    order = [("a", a, "b"), ("b", b, "a")]
    order.sort(key=lambda x: x[1]["spd"], reverse=True)
    log: list[str] = []
    for _ in range(30):
        for who, atk_c, _ in order:
            dmg = max(1, atk_c["atk"] - (b["dfn"] if who == "a" else a["dfn"]) // 2) + random.randint(0, 3)
            if who == "a":
                bh -= dmg
            else:
                ah -= dmg
            if ah <= 0 or bh <= 0:
                break
        if ah <= 0 or bh <= 0:
            break
    if bh <= 0 and ah > 0:
        return "a", log
    if ah <= 0 and bh > 0:
        return "b", log
    # 라운드 소진 → HP 비율 높은 쪽
    return ("a" if (ah / a["hp"]) >= (bh / b["hp"]) else "b"), log


def _pet_combatant(pet: dict) -> dict:
    spec = PETS[pet["species"]]
    hp, atk, dfn, spd = pet_stats_at(spec, pet["level"])
    name = f"{spec.emoji} {pet['nickname'] or spec.name}"
    return {"name": name, "hp": hp, "atk": atk, "dfn": dfn, "spd": spd}


class EcoBattle(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    eco_group = app_commands.Group(name="배틀", description="ASTRA 생태계 — 배틀")

    async def _active_or_warn(self, interaction, g, u) -> dict | None:
        pet = await self.bot.loop.run_in_executor(None, eco_db.get_active_pet, g, u)
        if not pet:
            await interaction.response.send_message("활성 펫이 없어요. `/펫 입양` 후 도전하세요.", ephemeral=True)
        return pet

    @eco_group.command(name="야생", description="야생 생명체와 배틀합니다. (보상 있음)")
    @app_commands.guild_only()
    async def wild(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        pet = await self._active_or_warn(interaction, g, u)
        if not pet:
            return
        allowed = await self.bot.loop.run_in_executor(None, eco_db.incr_cap, g, u, "battle", _today(), DAILY_BATTLE_CAP)
        if not allowed:
            await interaction.response.send_message(f"오늘 배틀 횟수({DAILY_BATTLE_CAP})를 모두 사용했어요.", ephemeral=True)
            return

        creature = eco_data.roll_spawn()
        foe = {"name": f"{creature.emoji} 야생 {creature.name}", "hp": creature.hp, "atk": creature.atk, "dfn": creature.dfn, "spd": creature.spd}
        me = _pet_combatant(pet)
        winner, _log = _resolve(me, foe)

        label, color, _w, _b, emoji = RARITY_META[creature.rarity]
        embed = discord.Embed(title="⚔️ 야생 배틀", color=color)
        embed.add_field(name="내 펫", value=f"{me['name']} (HP{me['hp']}·공{me['atk']}·방{me['dfn']}·속{me['spd']})", inline=True)
        embed.add_field(name="상대", value=f"{foe['name']} {emoji}{label}", inline=True)
        if winner == "a":
            reward = 50 + _b // 4
            await self.bot.loop.run_in_executor(None, add_user_points, g, u, reward)
            await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, creature.drop_key, 1)
            new_lvl, new_exp = apply_exp(pet["level"], pet["exp"], 30)
            await self.bot.loop.run_in_executor(None, eco_db.update_pet, pet["pet_id"], new_lvl, new_exp, pet["intimacy"])
            embed.description = "🎉 **승리!**"
            embed.add_field(name="보상", value=f"+**{reward:,}** P · {eco_data.material_name(creature.drop_key)} ×1 · 펫 EXP +30" + (f"\n📈 펫 Lv.{pet['level']}→**{new_lvl}**" if new_lvl > pet['level'] else ""), inline=False)
        else:
            embed.description = "💀 **패배…** 펫을 더 키워보세요!"
            embed.color = 0x95A5A6
        if winner == "a":
            await self.bot.loop.run_in_executor(None, eco_db.add_season_score, g, u, eco_data.current_season(), 5)
            dq = self.bot.get_cog("DailyQuest")
            if dq:
                try:
                    await dq.record_action(interaction.guild.id, interaction.user.id, "battle_win")  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001
                    pass
        embed.set_footer(text=f"ASTRA · 배틀 · 오늘 {DAILY_BATTLE_CAP}회 한도")
        await interaction.response.send_message(embed=embed)

    @eco_group.command(name="대결", description="다른 유저의 활성 펫과 대결합니다.")
    @app_commands.describe(상대="대결할 유저")
    @app_commands.guild_only()
    async def duel(self, interaction: discord.Interaction, 상대: discord.Member):
        if not interaction.guild:
            return
        if 상대.bot or 상대.id == interaction.user.id:
            await interaction.response.send_message("다른 유저를 지정하세요.", ephemeral=True)
            return
        g = str(interaction.guild.id)
        u, ou = str(interaction.user.id), str(상대.id)
        my_pet = await self._active_or_warn(interaction, g, u)
        if not my_pet:
            return
        foe_pet = await self.bot.loop.run_in_executor(None, eco_db.get_active_pet, g, ou)
        if not foe_pet:
            await interaction.response.send_message(f"{상대.display_name} 님은 활성 펫이 없어요.", ephemeral=True)
            return
        me = _pet_combatant(my_pet)
        foe = _pet_combatant(foe_pet)
        winner, _log = _resolve(me, foe)
        win_member = interaction.user if winner == "a" else 상대
        embed = discord.Embed(title="⚔️ 펫 대결", color=0x9B59B6)
        embed.add_field(name=interaction.user.display_name, value=me["name"], inline=True)
        embed.add_field(name=상대.display_name, value=foe["name"], inline=True)
        embed.description = f"🏆 **{win_member.display_name}** 승리!"
        # 승자 소액 보상(캡 적용)
        wg = u if winner == "a" else ou
        if await self.bot.loop.run_in_executor(None, eco_db.incr_cap, g, wg, "duel", _today(), DAILY_BATTLE_CAP):
            await self.bot.loop.run_in_executor(None, add_user_points, g, wg, 50)
            embed.set_footer(text="승자 +50 P (일일 한도 내)")
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoBattle(bot))
