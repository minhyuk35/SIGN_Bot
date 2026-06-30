from __future__ import annotations

import random
import time

import discord
from discord import app_commands
from discord.ext import commands

from . import eco_data, eco_db
from .eco_data import SEEDS, apply_exp, crop_key, seed_key

# 미접속 시 패시브 성장 비율(0 = 순수 음성 게이트). 라이트 유저 포용하려면 0.1 등으로.
PASSIVE_FLOOR_RATE = 0.0


def _bar(frac: float, n: int = 10) -> str:
    frac = max(0.0, min(1.0, frac))
    filled = int(round(frac * n))
    return "▰" * filled + "▱" * (n - filled)


def _stage(frac: float) -> str:
    if frac >= 1.0:
        return "✅ 수확 가능"
    if frac >= 0.66:
        return "🌸 개화"
    if frac >= 0.33:
        return "🌿 성장"
    return "🌱 새싹"


class EcoFarm(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._join: dict[tuple[str, str], float] = {}  # (guild,user) -> monotonic join time

    # ── 음성 추적 ──────────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot:
            return
        key = (str(member.guild.id), str(member.id))
        if after.channel and not before.channel:
            self._join[key] = time.monotonic()
        elif before.channel and not after.channel:
            start = self._join.pop(key, None)
            if start is not None:
                secs = int(time.monotonic() - start)
                if secs > 0:
                    await self.bot.loop.run_in_executor(None, eco_db.add_voice_seconds, key[0], key[1], secs)

    def _effective_voice(self, guild_id: str, user_id: str) -> int:
        total = eco_db.get_voice_total(guild_id, user_id)
        start = self._join.get((guild_id, user_id))
        if start is not None:
            total += int(time.monotonic() - start)
        return total

    def _growth(self, guild_id: str, user_id: str, plot: dict, eff_voice: int) -> tuple[float, int, int]:
        spec = SEEDS[plot["seed_key"].replace("seed_", "")] if plot["seed_key"].replace("seed_", "") in SEEDS else None
        # plot seed_key 는 'seed_<base>' 형태로 저장됨
        base = plot["seed_key"][5:] if plot["seed_key"].startswith("seed_") else plot["seed_key"]
        spec = SEEDS.get(base)
        required = int(spec.voice_hours * 3600) if spec else 1
        grown_voice = max(0, eff_voice - plot["plant_voice"])
        frac = grown_voice / required if required else 1.0
        return min(1.0, frac), grown_voice, required

    eco_group = app_commands.Group(name="농장", description="ASTRA 생태계 — 재배(음성 성장)")

    @eco_group.command(name="보기", description="내 밭과 작물 성장 상태를 봅니다.")
    @app_commands.guild_only()
    async def view(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        eff = await self.bot.loop.run_in_executor(None, self._effective_voice, g, u)
        plots = await self.bot.loop.run_in_executor(None, eco_db.get_plots, g, u)
        count = await self.bot.loop.run_in_executor(None, eco_db.get_plot_count, g, u)
        in_voice = (g, u) in self._join
        embed = discord.Embed(title="🌱 내 농장", color=0x2ECC71)
        embed.description = f"누적 음성 **{eff // 3600}시간 {(eff % 3600) // 60}분** · {'🟢 성장 중(음성)' if in_voice else '⏸ 정지(음성 미접속)'}"
        for i in range(count):
            if i in plots:
                base = plots[i]["seed_key"][5:]
                spec = SEEDS.get(base)
                frac, gv, req = self._growth(g, u, plots[i], eff)
                name = f"밭 {i + 1} — {spec.crop_emoji} {spec.crop_name}" if spec else f"밭 {i + 1}"
                embed.add_field(name=name, value=f"{_bar(frac)} {int(frac*100)}%  ·  {_stage(frac)}\n음성 {gv//3600}h{(gv%3600)//60}m / {req//3600}h", inline=False)
            else:
                embed.add_field(name=f"밭 {i + 1}", value="비어 있음 — `/농장 심기`", inline=False)
        embed.set_footer(text="음성 채널(잠수방 포함)에 있으면 자동 성장 · /농장 수확")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @eco_group.command(name="심기", description="씨앗을 심습니다. (보유 씨앗 필요)")
    @app_commands.describe(씨앗="심을 씨앗")
    @app_commands.choices(씨앗=[app_commands.Choice(name=s.seed_name, value=b) for b, s in SEEDS.items()])
    @app_commands.guild_only()
    async def plant(self, interaction: discord.Interaction, 씨앗: app_commands.Choice[str]):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        base = 씨앗.value
        spec = SEEDS[base]
        inv = await self.bot.loop.run_in_executor(None, eco_db.get_inventory, g, u)
        if inv.get(seed_key(base), 0) < 1:
            await interaction.response.send_message(f"{spec.seed_name}이(가) 없습니다. `/농장 상점`에서 구매하세요.", ephemeral=True)
            return
        flv, _ = await self.bot.loop.run_in_executor(None, eco_db.get_skill, g, u, "farming")
        if flv < spec.farm_level:
            await interaction.response.send_message(f"재배 레벨 **{spec.farm_level}** 이상이어야 심을 수 있어요. (현재 Lv.{flv})", ephemeral=True)
            return
        count = await self.bot.loop.run_in_executor(None, eco_db.get_plot_count, g, u)
        plots = await self.bot.loop.run_in_executor(None, eco_db.get_plots, g, u)
        empty = next((i for i in range(count) if i not in plots), None)
        if empty is None:
            await interaction.response.send_message("빈 밭이 없습니다. 수확 후 다시 시도하세요.", ephemeral=True)
            return
        eff = await self.bot.loop.run_in_executor(None, self._effective_voice, g, u)
        await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, seed_key(base), -1)
        await self.bot.loop.run_in_executor(None, eco_db.plant_seed, g, u, empty, seed_key(base), eff)
        await interaction.response.send_message(
            f"🌱 밭 {empty + 1}에 **{spec.crop_name}**을(를) 심었어요! 음성 **{spec.voice_hours}시간** 접속하면 수확 가능. (잠수방도 인정)", ephemeral=True)

    @eco_group.command(name="수확", description="다 자란 작물을 수확합니다.")
    @app_commands.guild_only()
    async def harvest(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        eff = await self.bot.loop.run_in_executor(None, self._effective_voice, g, u)
        plots = await self.bot.loop.run_in_executor(None, eco_db.get_plots, g, u)
        harvested = []
        gained_exp = 0
        for i, plot in plots.items():
            frac, _gv, _req = self._growth(g, u, plot, eff)
            if frac < 1.0:
                continue
            base = plot["seed_key"][5:]
            spec = SEEDS.get(base)
            if not spec:
                continue
            qty = random.randint(spec.crop_min, spec.crop_max)
            await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, crop_key(base), qty)
            harvested.append(f"{spec.crop_emoji} {spec.crop_name} ×{qty}")
            if random.random() < 0.3:  # 외계포자 부산물
                await self.bot.loop.run_in_executor(None, eco_db.add_item, g, u, "spore", 1)
                harvested.append("🍄 외계포자 ×1")
            await self.bot.loop.run_in_executor(None, eco_db.clear_plot, g, u, i)
            gained_exp += int(spec.voice_hours * 10)
        if not harvested:
            await interaction.response.send_message("수확할 작물이 없습니다. (음성 접속으로 더 키우세요)", ephemeral=True)
            return
        lvl, exp = await self.bot.loop.run_in_executor(None, eco_db.get_skill, g, u, "farming")
        new_lvl, new_exp = apply_exp(lvl, exp, gained_exp)
        await self.bot.loop.run_in_executor(None, eco_db.set_skill, g, u, "farming", new_lvl, new_exp)
        embed = discord.Embed(title="🌾 수확 완료!", description="\n".join(harvested), color=0xF1C40F)
        if new_lvl > lvl:
            embed.add_field(name="📈 재배 레벨 업!", value=f"Lv.{lvl} → **Lv.{new_lvl}**", inline=False)
        embed.set_footer(text=f"재배 Lv.{new_lvl} ({new_exp}/{new_lvl*100})")
        await interaction.response.send_message(embed=embed, ephemeral=True)
        await self.bot.loop.run_in_executor(None, eco_db.add_season_score, g, u, eco_data.current_season(), 3)
        dq = self.bot.get_cog("DailyQuest")
        if dq:
            try:
                await dq.record_action(interaction.guild.id, interaction.user.id, "harvest")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

    @eco_group.command(name="상점", description="씨앗 목록을 봅니다.")
    @app_commands.guild_only()
    async def shop(self, interaction: discord.Interaction):
        embed = discord.Embed(title="🌰 씨앗 상점", color=0x16A085)
        for b, s in SEEDS.items():
            embed.add_field(
                name=f"{s.seed_name}",
                value=f"**{s.price:,}** P · 음성 {s.voice_hours}h · 재배Lv.{s.farm_level} · 수확 {s.crop_name} ×{s.crop_min}~{s.crop_max}",
                inline=False)
        embed.set_footer(text="구매: /농장 구매")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @eco_group.command(name="구매", description="씨앗을 포인트로 구매합니다.")
    @app_commands.describe(씨앗="구매할 씨앗", 수량="개수")
    @app_commands.choices(씨앗=[app_commands.Choice(name=s.seed_name, value=b) for b, s in SEEDS.items()])
    @app_commands.guild_only()
    async def buy(self, interaction: discord.Interaction, 씨앗: app_commands.Choice[str], 수량: int = 1):
        if not interaction.guild:
            return
        if 수량 < 1 or 수량 > 99:
            await interaction.response.send_message("수량은 1~99.", ephemeral=True)
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        base = 씨앗.value
        spec = SEEDS[base]
        cost = spec.price * 수량
        ok = await self.bot.loop.run_in_executor(None, eco_db.spend_points_and_add_items, g, u, cost, [(seed_key(base), 수량)])
        if not ok:
            await interaction.response.send_message(f"포인트가 부족합니다. (필요 **{cost:,}** P)", ephemeral=True)
            return
        await interaction.response.send_message(f"🌰 {spec.seed_name} ×{수량} 구매 완료! (−{cost:,} P) `/농장 심기`", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoFarm(bot))
