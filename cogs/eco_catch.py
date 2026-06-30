from __future__ import annotations

import random
import time

import discord
from discord import app_commands
from discord.ext import commands

from . import eco_data, eco_db
from .db_repo import add_user_points
from .eco_data import DEX_MILESTONES, MATERIALS, PETS, RARITY_META, Rarity

# ─── 스폰 튜닝 ──────────────────────────────────────────────────────────────────
ECO_SPAWN_CHANCE = 0.06       # 적격 메시지마다 스폰 확률
ECO_SPAWN_COOLDOWN = 120      # 채널당 최소 스폰 간격(초)
ECO_CATCH_TIMEOUT = 30        # 포획 제한시간(초)
DUP_REWARD = 10               # 중복 포획 시 소액 보상


def _spawn_embed(creature: eco_data.Creature) -> discord.Embed:
    label, color, _w, _b, emoji = RARITY_META[creature.rarity]
    embed = discord.Embed(
        title=f"{emoji} 야생 {creature.emoji} {creature.name} 등장!",
        description=f"**{label}** 등급 · {ECO_CATCH_TIMEOUT}초 안에 **[🎯 포획]** 버튼을 눌러 잡으세요!",
        color=color,
    )
    embed.set_footer(text="ASTRA · 채집")
    return embed


class CatchView(discord.ui.View):
    def __init__(self, cog: "EcoCatch", creature: eco_data.Creature):
        super().__init__(timeout=ECO_CATCH_TIMEOUT)
        self.cog = cog
        self.creature = creature
        self.caught_by: int | None = None
        self.message: discord.Message | None = None

    @discord.ui.button(label="포획", emoji="🎯", style=discord.ButtonStyle.success)
    async def catch(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.caught_by is not None:
            await interaction.response.send_message("이미 누군가 포획했어요!", ephemeral=True)
            return
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버에서만 포획할 수 있어요.", ephemeral=True)
            return
        self.caught_by = interaction.user.id  # 선점(첫 클릭 1명)
        self.stop()
        button.disabled = True
        await self.cog._do_catch(interaction, self.creature, self)

    async def on_timeout(self):
        if self.caught_by is not None:
            return
        if self.message:
            try:
                embed = discord.Embed(
                    title=f"💨 {self.creature.emoji} {self.creature.name} 도망갔다…",
                    description="아무도 잡지 못했습니다.",
                    color=0x95A5A6,
                )
                embed.set_footer(text="ASTRA · 채집")
                await self.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass
        self.cog._active_channels.discard(self.message.channel.id if self.message else 0)


class EcoCatch(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cooldowns: dict[int, float] = {}   # channel_id -> last spawn (monotonic)
        self._active_channels: set[int] = set()  # 현재 스폰 진행 중인 채널

    eco_group = app_commands.Group(name="채집", description="ASTRA 생태계 — 채집/도감")

    # ── 스폰 엔진 ──────────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        channel = message.channel
        if not isinstance(channel, discord.TextChannel):
            return
        if channel.id in self._active_channels:
            return
        now = time.monotonic()
        last = self._cooldowns.get(channel.id, 0.0)
        if now - last < ECO_SPAWN_COOLDOWN:
            return
        if random.random() >= ECO_SPAWN_CHANCE:
            return
        perms = channel.permissions_for(message.guild.me) if message.guild.me else None
        if perms is not None and not (perms.send_messages and perms.view_channel):
            return

        self._cooldowns[channel.id] = now
        self._active_channels.add(channel.id)
        creature = eco_data.roll_spawn()
        view = CatchView(self, creature)
        try:
            msg = await channel.send(embed=_spawn_embed(creature), view=view)
            view.message = msg
        except discord.HTTPException:
            self._active_channels.discard(channel.id)

    async def _do_catch(self, interaction: discord.Interaction, creature: eco_data.Creature, view: CatchView):
        guild_id = str(interaction.guild.id)
        user_id = str(interaction.user.id)
        self._active_channels.discard(interaction.channel.id if interaction.channel else 0)

        loop = self.bot.loop
        # 전설 포획 판정(50%) — 포획망 보유 시 자동 사용으로 확정
        net_used = False
        if creature.rarity == Rarity.LEGENDARY and random.random() >= 0.5:
            inv = await loop.run_in_executor(None, eco_db.get_inventory, guild_id, user_id)
            if inv.get("catch_net", 0) >= 1:
                await loop.run_in_executor(None, eco_db.add_item, guild_id, user_id, "catch_net", -1)
                net_used = True
            else:
                lbl, _c, _w, _b, em = RARITY_META[creature.rarity]
                miss = discord.Embed(
                    title=f"💨 {creature.emoji} {creature.name} 놓침!",
                    description=f"{em} **{lbl}** 은(는) 포획 확률 50%! 🕸️ **포획망**이 있으면 확실히 잡혀요.",
                    color=0x95A5A6,
                )
                try:
                    await interaction.response.edit_message(embed=miss, view=view)
                except discord.HTTPException:
                    pass
                return

        first = await loop.run_in_executor(None, eco_db.add_catch, guild_id, user_id, creature.id)
        qty = random.randint(creature.drop_min, creature.drop_max)

        pet = await loop.run_in_executor(None, eco_db.get_active_pet, guild_id, user_id)
        boost = bool(pet and PETS.get(pet["species"]) and PETS[pet["species"]].ability == "catch_boost")
        if boost:
            qty += 1
        await loop.run_in_executor(None, eco_db.add_item, guild_id, user_id, creature.drop_key, qty)

        label, color, _w, bonus, emoji = RARITY_META[creature.rarity]
        reward = bonus if first else DUP_REWARD
        if boost:
            reward = int(reward * 1.2)
        await loop.run_in_executor(None, add_user_points, guild_id, user_id, reward)
        await loop.run_in_executor(None, eco_db.add_season_score, guild_id, user_id, eco_data.current_season(), 1)

        embed = discord.Embed(
            title=f"🎯 {creature.emoji} {creature.name} 포획!",
            description=f"{interaction.user.mention} 님이 **{emoji} {label}** {creature.emoji} **{creature.name}** 을(를) 포획했습니다!" + ("\n🕸️ 포획망 사용!" if net_used else ""),
            color=color,
        )
        if first:
            embed.add_field(name="📖 도감 신규 등록!", value=f"+**{reward:,}** P (첫 포획 보너스)", inline=False)
        else:
            embed.add_field(name="포획", value=f"+**{reward:,}** P", inline=True)
        embed.add_field(name="획득 재료", value=f"{eco_data.material_name(creature.drop_key)} ×**{qty}**" + (" 🐾동행" if boost else ""), inline=True)
        embed.set_footer(text="ASTRA · 채집  ·  /채집 도감 · /채집 가방 · /채집 보상")
        try:
            await interaction.response.edit_message(embed=embed, view=view)
        except discord.HTTPException:
            pass
        dq = self.bot.get_cog("DailyQuest")
        if dq:
            try:
                await dq.record_action(interaction.guild.id, interaction.user.id, "catch")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

    # ── /채집 도감 ──────────────────────────────────────────────────────────────
    @eco_group.command(name="도감", description="포획한 생명체 도감을 확인합니다.")
    @app_commands.guild_only()
    async def dex(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        dex = await self.bot.loop.run_in_executor(
            None, eco_db.get_dex, str(interaction.guild.id), str(interaction.user.id)
        )
        total = len(eco_data.CREATURES)
        caught = sum(1 for c in eco_data.CREATURES if c.id in dex)
        embed = discord.Embed(
            title="📖 채집 도감",
            description=f"수집 **{caught} / {total}** 종 ({int(caught / total * 100)}%)",
            color=0x9B8CFF,
        )
        order = [Rarity.LEGENDARY, Rarity.EPIC, Rarity.RARE, Rarity.UNCOMMON, Rarity.COMMON]
        for rarity in order:
            crs = [c for c in eco_data.CREATURES if c.rarity == rarity]
            if not crs:
                continue
            label, _color, _w, _b, emoji = RARITY_META[rarity]
            lines = []
            for c in crs:
                cnt = dex.get(c.id, 0)
                if cnt > 0:
                    lines.append(f"{c.emoji} {c.name} ×{cnt}")
                else:
                    lines.append(f"❔ ??? (미포획)")
            embed.add_field(name=f"{emoji} {label}", value="\n".join(lines), inline=False)
        embed.set_footer(text="ASTRA · 채집")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── /채집 가방 ──────────────────────────────────────────────────────────────
    @eco_group.command(name="가방", description="보유한 재료/아이템을 확인합니다.")
    @app_commands.guild_only()
    async def bag(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        inv = await self.bot.loop.run_in_executor(
            None, eco_db.get_inventory, str(interaction.guild.id), str(interaction.user.id)
        )
        embed = discord.Embed(title="🎒 가방", color=0x22D3EE)
        if not inv:
            embed.description = "아직 아무것도 없습니다. 채팅에 등장하는 생명체를 포획해 재료를 모으세요!"
        else:
            # 재료 먼저 보기 좋게 정렬
            lines = []
            for key, (name, ico) in MATERIALS.items():
                if key in inv:
                    lines.append(f"{ico} {name} ×**{inv[key]}**")
            # 정의에 없는 키(작물 등 추후)도 표시
            for key, qty in inv.items():
                if key not in MATERIALS:
                    lines.append(f"📦 {key} ×**{qty}**")
            embed.description = "\n".join(lines)
        embed.set_footer(text="ASTRA · 생태계")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def perform_dex_reward(self, g: str, u: str) -> dict:
        """도감 마일스톤 보상 수령 핵심 로직(채널/응답과 분리). AI DM 대행 등에서 재사용."""
        dex = await self.bot.loop.run_in_executor(None, eco_db.get_dex, g, u)
        caught = sum(1 for c in eco_data.CREATURES if c.id in dex)
        _, claimed = await self.bot.loop.run_in_executor(None, eco_db.get_skill, g, u, "dex_claimed")
        total = 0
        new_claimed = claimed
        for i, (thr, rew) in enumerate(DEX_MILESTONES):
            if i < claimed:
                continue
            if caught >= thr:
                total += rew
                new_claimed = i + 1
        if new_claimed > claimed:
            await self.bot.loop.run_in_executor(None, eco_db.set_skill, g, u, "dex_claimed", 1, new_claimed)
            await self.bot.loop.run_in_executor(None, add_user_points, g, u, total)
            return {"status": "ok", "points": total, "caught": caught}
        nxt = next((thr for i, (thr, _r) in enumerate(DEX_MILESTONES) if i >= claimed), None)
        return {"status": "none", "caught": caught, "next": nxt}

    @eco_group.command(name="보상", description="도감 수집 마일스톤 보상을 받습니다.")
    @app_commands.guild_only()
    async def reward(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        g, u = str(interaction.guild.id), str(interaction.user.id)
        res = await self.perform_dex_reward(g, u)
        if res["status"] == "ok":
            await interaction.response.send_message(
                f"📖 도감 보상 수령! +**{res['points']:,}** P (수집 {res['caught']}종)", ephemeral=True
            )
        else:
            nxt = res.get("next")
            msg = f"받을 보상이 없어요. (현재 {res['caught']}종)" + (f" · 다음 마일스톤 {nxt}종" if nxt else " · 전부 수령 완료!")
            await interaction.response.send_message(msg, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(EcoCatch(bot))
