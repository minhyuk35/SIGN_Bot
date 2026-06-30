from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from . import eco_data, eco_db
from .db_repo import deduct_user_points
from .eco_data import (
    ABILITY_LABEL,
    PETS,
    RARITY_META,
    RECIPES,
    Rarity,
    apply_exp,
    pet_stats_at,
)

_KST = timezone(timedelta(hours=9))
EVOLVE_COST = 25000  # 펫 진화 비용(포인트)


def _today() -> str:
    return datetime.now(_KST).strftime("%Y-%m-%d")

_FOODS = {k: r for k, r in RECIPES.items() if r.category == "food"}
_INTIMACY_STAGES = [(0, "낯섦"), (30, "친함"), (80, "애착"), (150, "유대")]


def _intimacy_label(v: int) -> str:
    label = "낯섦"
    for thr, name in _INTIMACY_STAGES:
        if v >= thr:
            label = name
    return label


def _pet_title(pet: dict) -> str:
    spec = PETS[pet["species"]]
    name = pet["nickname"] or spec.name
    return f"{spec.emoji} {name}"


class EcoPet(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    eco_group = app_commands.Group(name="펫", description="ASTRA 생태계 — 펫")

    @eco_group.command(name="보기", description="내 펫들을 확인합니다.")
    @app_commands.guild_only()
    async def view(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        pets = await self.bot.loop.run_in_executor(None, eco_db.get_pets, g, u)
        if not pets:
            await interaction.response.send_message("아직 펫이 없어요! `/펫 입양` 으로 첫 펫을 맞이하세요.", ephemeral=True)
            return
        embed = discord.Embed(title="🐾 내 펫", color=0x9B8CFF)
        for i, p in enumerate(pets):
            spec = PETS[p["species"]]
            hp, atk, dfn, spd = pet_stats_at(spec, p["level"])
            star = "⭐" if p["active"] else "　"
            embed.add_field(
                name=f"{star} {i + 1}. {_pet_title(p)}  ({RARITY_META[spec.rarity][0]})",
                value=(f"Lv.**{p['level']}** ({p['exp']}/{p['level']*100}) · 친밀도 {_intimacy_label(p['intimacy'])}({p['intimacy']})\n"
                       f"HP {hp} · 공 {atk} · 방 {dfn} · 속 {spd} · {ABILITY_LABEL.get(spec.ability,'')}"),
                inline=False)
        embed.set_footer(text="/펫 먹이 · /펫 활성 [번호] · /펫 이름 [번호] [이름]")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @eco_group.command(name="입양", description="첫 펫을 무료로 입양합니다. (1회)")
    @app_commands.guild_only()
    async def adopt(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        pets = await self.bot.loop.run_in_executor(None, eco_db.get_pets, g, u)
        if pets:
            await interaction.response.send_message("이미 펫이 있어요. 더 얻으려면 `/뽑기 알` 을 이용하세요.", ephemeral=True)
            return
        commons = [s for s, p in PETS.items() if p.rarity == Rarity.COMMON]
        species = random.choice(commons)
        await self.bot.loop.run_in_executor(None, eco_db.create_pet, g, u, species)
        spec = PETS[species]
        await interaction.response.send_message(
            f"🥚 **{spec.emoji} {spec.name}** 을(를) 입양했어요! `/펫 먹이`로 키워보세요. ({ABILITY_LABEL.get(spec.ability,'')})", ephemeral=True)

    @eco_group.command(name="먹이", description="활성 펫에게 음식을 먹입니다.")
    @app_commands.describe(음식="먹일 음식")
    @app_commands.choices(음식=[app_commands.Choice(name=f"{r.emoji} {r.name}", value=k) for k, r in _FOODS.items()])
    @app_commands.guild_only()
    async def feed(self, interaction: discord.Interaction, 음식: app_commands.Choice[str]):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        pet = await self.bot.loop.run_in_executor(None, eco_db.get_active_pet, g, u)
        if not pet:
            await interaction.response.send_message("활성 펫이 없어요. `/펫 입양` 또는 `/펫 활성`.", ephemeral=True)
            return
        recipe = RECIPES[음식.value]
        inv = await self.bot.loop.run_in_executor(None, eco_db.get_inventory, g, u)
        if inv.get(recipe.key, 0) < 1:
            await interaction.response.send_message(f"{recipe.name}이(가) 없어요. `/요리 만들기`로 만드세요.", ephemeral=True)
            return
        await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, recipe.key, -1)
        level, exp, intimacy = pet["level"], pet["exp"], pet["intimacy"]
        msg = []
        if recipe.effect.get("type") == "pet_exp":
            new_lvl, new_exp = apply_exp(level, exp, recipe.effect["value"])
            intimacy += 2
            level, exp = new_lvl, new_exp
            msg.append(f"EXP +{recipe.effect['value']}")
        elif recipe.effect.get("type") == "pet_intimacy":
            intimacy += recipe.effect["value"]
            new_lvl, new_exp = apply_exp(level, exp, 20)
            level, exp = new_lvl, new_exp
            msg.append(f"친밀도 +{recipe.effect['value']}")
        await self.bot.loop.run_in_executor(None, eco_db.update_pet, pet["pet_id"], level, exp, intimacy)
        embed = discord.Embed(title="🍽️ 냠냠!", description=f"{_pet_title(pet)} 에게 {recipe.emoji} {recipe.name}을(를) 먹였어요!\n{' · '.join(msg)}", color=0x2ECC71)
        if level > pet["level"]:
            embed.add_field(name="📈 레벨 업!", value=f"Lv.{pet['level']} → **Lv.{level}**", inline=False)
        embed.set_footer(text=f"Lv.{level} · 친밀도 {_intimacy_label(intimacy)}({intimacy})")
        await interaction.response.send_message(embed=embed, ephemeral=True)
        dq = self.bot.get_cog("DailyQuest")
        if dq:
            try:
                await dq.record_action(interaction.guild.id, interaction.user.id, "pet_feed")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

    @eco_group.command(name="부화", description="우주 알을 부화시켜 펫을 얻습니다. (부화기 보유 시 등급↑)")
    @app_commands.guild_only()
    async def hatch(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        inv = await self.bot.loop.run_in_executor(None, eco_db.get_inventory, g, u)
        if inv.get("egg", 0) < 1:
            await interaction.response.send_message("우주 알이 없어요. `/뽑기 알` 로 얻으세요.", ephemeral=True)
            return
        boosted = inv.get("incubator", 0) >= 1
        await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, "egg", -1)
        if boosted:
            await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, "incubator", -1)
        species = eco_data.roll_pet_species(boosted)
        await self.bot.loop.run_in_executor(None, eco_db.create_pet, g, u, species)
        spec = PETS[species]
        label = RARITY_META[spec.rarity][0]
        await interaction.response.send_message(
            embed=discord.Embed(title="🐣 부화 성공!", description=f"**{label}** {spec.emoji} **{spec.name}** 탄생!" + ("  (🥚부화기 사용)" if boosted else "") + "  `/펫 보기`", color=0xF1C40F), ephemeral=True)

    async def perform_gather(self, g: str, u: str) -> dict:
        """자동채집(⛏️) 펫 일일 보상 핵심 로직(채널/응답과 분리). AI DM 대행 등에서 재사용."""
        pet = await self.bot.loop.run_in_executor(None, eco_db.get_active_pet, g, u)
        if not pet or PETS[pet["species"]].ability != "auto_gather":
            return {"status": "no_pet"}
        ok = await self.bot.loop.run_in_executor(None, eco_db.incr_cap, g, u, "pet_gather", _today(), 1)
        if not ok:
            return {"status": "already"}
        amount = max(1, pet["level"] * 2)
        mat = random.choice(["stardust", "meteor", "nebula"])
        await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, mat, amount)
        return {
            "status": "ok",
            "material": mat,
            "material_name": eco_data.material_name(mat),
            "amount": amount,
            "pet_title": _pet_title(pet),
        }

    @eco_group.command(name="보상", description="자동채집(⛏️) 펫의 일일 재료를 받습니다.")
    @app_commands.guild_only()
    async def gather(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        res = await self.perform_gather(g, u)
        if res["status"] == "no_pet":
            await interaction.response.send_message("⛏️ 자동채집 능력 펫을 활성화해야 받을 수 있어요.", ephemeral=True)
            return
        if res["status"] == "already":
            await interaction.response.send_message("오늘은 이미 받았어요. 내일 다시 와주세요!", ephemeral=True)
            return
        await interaction.response.send_message(
            f"⛏️ {res['pet_title']} 가 {res['material_name']} ×**{res['amount']}** 을(를) 모아왔어요!", ephemeral=True
        )

    async def perform_evolve(self, g: str, u: str) -> dict:
        """활성 펫 진화 핵심 로직. Lv.evolve_level 이상 + 포인트 비용."""
        pet = await self.bot.loop.run_in_executor(None, eco_db.get_active_pet, g, u)
        if not pet:
            return {"status": "no_pet"}
        spec = PETS.get(pet["species"])
        if spec is None:
            return {"status": "error"}
        if not spec.evolves_to or spec.evolves_to not in PETS:
            return {"status": "max", "name": _pet_title(pet)}
        if pet["level"] < spec.evolve_level:
            return {"status": "low_level", "need": spec.evolve_level, "level": pet["level"]}
        ok, remaining = await self.bot.loop.run_in_executor(None, deduct_user_points, g, u, EVOLVE_COST)
        if not ok:
            return {"status": "poor", "need": EVOLVE_COST, "have": remaining}
        target = PETS[spec.evolves_to]
        await self.bot.loop.run_in_executor(None, eco_db.set_pet_species, pet["pet_id"], target.species)
        return {"status": "ok", "before": spec, "after": target,
                "nickname": pet["nickname"], "level": pet["level"]}

    @eco_group.command(name="진화", description=f"활성 펫을 진화시킵니다. (Lv.20+ · {EVOLVE_COST:,}P)")
    @app_commands.guild_only()
    async def evolve(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        res = await self.perform_evolve(g, u)
        st = res["status"]
        if st == "no_pet":
            await interaction.response.send_message("진화할 활성 펫이 없어요. `/펫 활성` 으로 먼저 지정하세요.", ephemeral=True)
            return
        if st == "max":
            await interaction.response.send_message(f"{res['name']} 는 이미 최종 단계예요. ✨", ephemeral=True)
            return
        if st == "low_level":
            await interaction.response.send_message(
                f"Lv.**{res['need']}** 이상이어야 진화할 수 있어요. (현재 Lv.{res['level']})", ephemeral=True
            )
            return
        if st == "poor":
            await interaction.response.send_message(
                f"포인트가 부족해요. 진화 비용 **{res['need']:,}P** (보유 {res['have']:,}P)", ephemeral=True
            )
            return
        if st != "ok":
            await interaction.response.send_message("진화 중 오류가 발생했어요.", ephemeral=True)
            return
        before, after = res["before"], res["after"]
        name = res["nickname"] or after.name
        hp, atk, dfn, spd = pet_stats_at(after, res["level"])
        embed = discord.Embed(
            title="✨ 펫 진화 성공!",
            description=f"**{before.emoji} {before.name}** → **{after.emoji} {after.name}**",
            color=0xFBBF24,
        )
        embed.add_field(name="이름", value=f"{after.emoji} {name}", inline=True)
        embed.add_field(name="등급", value=eco_data.rarity_label(after.rarity), inline=True)
        embed.add_field(name="능력", value=ABILITY_LABEL.get(after.ability, after.ability), inline=True)
        embed.add_field(
            name=f"스탯 (Lv.{res['level']})",
            value=f"HP {hp} · ATK {atk} · DEF {dfn} · SPD {spd}",
            inline=False,
        )
        embed.set_footer(text="ASTRA · 펫 진화")
        await interaction.response.send_message(embed=embed)

    @eco_group.command(name="활성", description="동행할 활성 펫을 바꿉니다.")
    @app_commands.describe(번호="/펫 보기 의 번호")
    @app_commands.guild_only()
    async def activate(self, interaction: discord.Interaction, 번호: int):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        pets = await self.bot.loop.run_in_executor(None, eco_db.get_pets, g, u)
        if 번호 < 1 or 번호 > len(pets):
            await interaction.response.send_message("올바른 번호를 입력하세요. (`/펫 보기`)", ephemeral=True)
            return
        pet = pets[번호 - 1]
        await self.bot.loop.run_in_executor(None, eco_db.set_active_pet, g, u, pet["pet_id"])
        await interaction.response.send_message(f"⭐ {_pet_title(pet)} 을(를) 활성 펫으로 지정했어요.", ephemeral=True)

    @eco_group.command(name="이름", description="펫 이름을 지어줍니다.")
    @app_commands.describe(번호="/펫 보기 의 번호", 이름="새 이름")
    @app_commands.guild_only()
    async def rename(self, interaction: discord.Interaction, 번호: int, 이름: str):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        pets = await self.bot.loop.run_in_executor(None, eco_db.get_pets, g, u)
        if 번호 < 1 or 번호 > len(pets):
            await interaction.response.send_message("올바른 번호를 입력하세요.", ephemeral=True)
            return
        name = 이름.strip()[:20]
        if not name:
            await interaction.response.send_message("이름을 입력하세요.", ephemeral=True)
            return
        await self.bot.loop.run_in_executor(None, eco_db.rename_pet, pets[번호 - 1]["pet_id"], name)
        await interaction.response.send_message(f"✏️ 펫 이름을 **{name}** (으)로 지었어요!", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoPet(bot))
