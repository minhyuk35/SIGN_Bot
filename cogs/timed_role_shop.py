from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .database import get_db_connection

KST = timezone(timedelta(hours=9))

# (name, color, days, price)
TIMED_ROLES: list[tuple[str, int, int, int]] = [
    ("⭐ 별빛 여행자",    0xF4D03F, 7,  12_000),
    ("🌙 달의 탐험가",    0x7D3C98, 7,  12_000),
    ("💎 수정 항해사",    0x1ABC9C, 14, 25_000),
    ("🌌 성운 기사",      0x2E86C1, 14, 25_000),
    ("👑 황금 수호자",    0xF39C12, 30, 50_000),
    ("🌟 전설의 탐험가",  0xE74C3C, 30, 50_000),
]

DURATION_LABEL = {7: "7일", 14: "14일", 30: "30일"}


# ── DB helpers ────────────────────────────────────────────────────────────────

def _db_assign(guild_id: str, user_id: str, role_id: str, expires_at: str) -> None:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        """
        INSERT OR REPLACE INTO timed_role_assignments (guild_id, user_id, role_id, expires_at)
        VALUES (?, ?, ?, ?)
        """,
        (guild_id, user_id, role_id, expires_at),
    )
    conn.commit()
    conn.close()


def _db_get_assignment(guild_id: str, user_id: str, role_id: str) -> str | None:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "SELECT expires_at FROM timed_role_assignments WHERE guild_id=? AND user_id=? AND role_id=?",
        (guild_id, user_id, role_id),
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def _db_get_expired(now_iso: str) -> list[tuple[str, str, str]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "SELECT guild_id, user_id, role_id FROM timed_role_assignments WHERE expires_at <= ?",
        (now_iso,),
    )
    rows = c.fetchall()
    conn.close()
    return [(r[0], r[1], r[2]) for r in rows]


def _db_remove_assignment(guild_id: str, user_id: str, role_id: str) -> None:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "DELETE FROM timed_role_assignments WHERE guild_id=? AND user_id=? AND role_id=?",
        (guild_id, user_id, role_id),
    )
    conn.commit()
    conn.close()


def _db_user_assignments(guild_id: str, user_id: str) -> list[tuple[str, str]]:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(
        "SELECT role_id, expires_at FROM timed_role_assignments WHERE guild_id=? AND user_id=?",
        (guild_id, user_id),
    )
    rows = c.fetchall()
    conn.close()
    return [(r[0], r[1]) for r in rows]


# ── View ──────────────────────────────────────────────────────────────────────

class RoleShopView(discord.ui.View):
    def __init__(self, cog: "TimedRoleShop", member: discord.Member):
        super().__init__(timeout=180)
        self.cog = cog
        self.member = member
        self.page = 0
        self._update_buttons()

    def _update_buttons(self):
        self.prev_btn.disabled = self.page == 0
        self.next_btn.disabled = self.page >= len(TIMED_ROLES) - 1

    def _role_embed(self) -> discord.Embed:
        guild = self.member.guild
        name, color, days, price = TIMED_ROLES[self.page]
        role = discord.utils.get(guild.roles, name=name)
        owned = False
        expires_label = ""
        if role:
            existing = _db_get_assignment(str(guild.id), str(self.member.id), str(role.id))
            if existing:
                owned = True
                try:
                    exp = datetime.fromisoformat(existing)
                    expires_label = f"만료: <t:{int(exp.timestamp())}:R>"
                except ValueError:
                    expires_label = f"만료: {existing}"

        embed = discord.Embed(
            title=f"{name} ({DURATION_LABEL[days]})",
            description=f"기간제 역할을 구매하세요.\n구매 후 **{days}일** 뒤에 자동으로 제거됩니다.",
            color=color,
        )
        embed.add_field(name="가격", value=f"**{price:,}** 포인트", inline=True)
        embed.add_field(name="기간", value=DURATION_LABEL[days], inline=True)
        status = f"✅ 보유 중  {expires_label}" if owned else "❌ 미보유"
        embed.add_field(name="상태", value=status, inline=False)
        embed.set_footer(text=f"역할 {self.page + 1} / {len(TIMED_ROLES)}")
        return embed

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def prev_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.member.id:
            await interaction.response.send_message("본인만 조작할 수 있습니다!", ephemeral=True)
            return
        self.page -= 1
        self._update_buttons()
        await interaction.response.edit_message(embed=self._role_embed(), view=self)

    @discord.ui.button(label="구매", emoji="🛒", style=discord.ButtonStyle.success)
    async def buy_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.member.id:
            await interaction.response.send_message("본인만 조작할 수 있습니다!", ephemeral=True)
            return
        name, color, days, price = TIMED_ROLES[self.page]
        await self.cog.purchase_role(interaction, self.member, name, days, price)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.member.id:
            await interaction.response.send_message("본인만 조작할 수 있습니다!", ephemeral=True)
            return
        self.page += 1
        self._update_buttons()
        await interaction.response.edit_message(embed=self._role_embed(), view=self)

    @discord.ui.button(label="내 역할 확인", emoji="📋", style=discord.ButtonStyle.primary)
    async def my_roles_btn(self, interaction: discord.Interaction, _: discord.ui.Button):
        if interaction.user.id != self.member.id:
            await interaction.response.send_message("본인만 조작할 수 있습니다!", ephemeral=True)
            return
        embed = self.cog.my_roles_embed(self.member)
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ── Cog ───────────────────────────────────────────────────────────────────────

class TimedRoleShop(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.expire_check.start()
        await asyncio.sleep(3)  # wait for guild cache
        for guild in self.bot.guilds:
            await self._ensure_roles(guild)

    async def cog_unload(self) -> None:
        self.expire_check.cancel()

    async def _ensure_roles(self, guild: discord.Guild) -> None:
        existing_names = {r.name for r in guild.roles}
        for name, color, _days, _price in TIMED_ROLES:
            if name not in existing_names:
                try:
                    await guild.create_role(
                        name=name,
                        color=discord.Color(color),
                        reason="기간제 역할 상점 — 자동 생성",
                        mentionable=False,
                        hoist=False,
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self._ensure_roles(guild)

    @tasks.loop(minutes=30)
    async def expire_check(self) -> None:
        now = datetime.now(KST)
        expired = await asyncio.to_thread(_db_get_expired, now.isoformat())
        for guild_id, user_id, role_id in expired:
            guild = self.bot.get_guild(int(guild_id))
            if not guild:
                await asyncio.to_thread(_db_remove_assignment, guild_id, user_id, role_id)
                continue
            member = guild.get_member(int(user_id))
            role = guild.get_role(int(role_id))
            if member and role and role in member.roles:
                try:
                    await member.remove_roles(role, reason="기간제 역할 만료")
                except (discord.Forbidden, discord.HTTPException):
                    pass
            await asyncio.to_thread(_db_remove_assignment, guild_id, user_id, role_id)

    @expire_check.before_loop
    async def before_expire_check(self) -> None:
        await self.bot.wait_until_ready()

    async def purchase_role(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        role_name: str,
        days: int,
        price: int,
    ) -> None:
        guild = member.guild
        role = discord.utils.get(guild.roles, name=role_name)
        if role is None:
            await self._ensure_roles(guild)
            role = discord.utils.get(guild.roles, name=role_name)
        if role is None:
            await interaction.response.send_message("역할을 찾지 못했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
            return

        # Check already owned
        existing = await asyncio.to_thread(_db_get_assignment, str(guild.id), str(member.id), str(role.id))
        if existing:
            await interaction.response.send_message(
                f"이미 **{role_name}** 역할을 보유하고 있습니다!", ephemeral=True
            )
            return

        # Deduct points
        from .db_repo import deduct_user_points
        ok, remaining = await asyncio.to_thread(deduct_user_points, str(guild.id), str(member.id), price)
        if not ok:
            await interaction.response.send_message(
                f"포인트가 부족합니다! 현재 **{remaining:,}** 포인트 (필요: **{price:,}** 포인트)",
                ephemeral=True,
            )
            return

        # Give role
        try:
            await member.add_roles(role, reason=f"기간제 역할 상점 구매 ({days}일)")
        except (discord.Forbidden, discord.HTTPException):
            from .db_repo import add_user_points
            await asyncio.to_thread(add_user_points, str(guild.id), str(member.id), price)
            await interaction.response.send_message("역할 지급에 실패해 결제를 취소했습니다.", ephemeral=True)
            return

        expires_at = (datetime.now(KST) + timedelta(days=days)).isoformat()
        await asyncio.to_thread(_db_assign, str(guild.id), str(member.id), str(role.id), expires_at)

        exp_dt = datetime.fromisoformat(expires_at)
        embed = discord.Embed(
            title="🛒 역할 구매 완료!",
            description=f"**{role_name}** 역할을 구매했습니다.",
            color=role.color.value,
        )
        embed.add_field(name="기간", value=DURATION_LABEL[days], inline=True)
        embed.add_field(name="만료", value=f"<t:{int(exp_dt.timestamp())}:F>", inline=True)
        embed.add_field(name="차감", value=f"**{price:,}** 포인트", inline=True)
        embed.add_field(name="남은 포인트", value=f"**{remaining:,}** 포인트", inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=False)

    def my_roles_embed(self, member: discord.Member) -> discord.Embed:
        guild = member.guild
        assignments = _db_user_assignments(str(guild.id), str(member.id))
        embed = discord.Embed(title=f"{member.display_name}의 기간제 역할", color=0x5865F2)
        if not assignments:
            embed.description = "현재 보유 중인 기간제 역할이 없습니다."
            return embed
        lines: list[str] = []
        for role_id, expires_at in assignments:
            role = guild.get_role(int(role_id))
            rname = role.name if role else f"(ID {role_id})"
            try:
                exp = datetime.fromisoformat(expires_at)
                exp_str = f"<t:{int(exp.timestamp())}:R>"
            except ValueError:
                exp_str = expires_at
            lines.append(f"**{rname}** — 만료 {exp_str}")
        embed.description = "\n".join(lines)
        return embed

    @app_commands.command(name="역할상점", description="기간제 역할 상점을 엽니다.")
    @app_commands.guild_only()
    async def role_shop_slash(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        view = RoleShopView(self, interaction.user)
        embed = view._role_embed()
        await interaction.response.send_message(embed=embed, view=view)

    @app_commands.command(name="내역할", description="보유 중인 기간제 역할 목록을 확인합니다.")
    @app_commands.guild_only()
    async def my_roles_slash(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return
        embed = self.my_roles_embed(interaction.user)
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(TimedRoleShop(bot))
