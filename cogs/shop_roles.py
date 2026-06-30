from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

from . import hardcoded_config as cfg
from . import site_db
from .database import get_db_connection
from .db_repo import add_user_points, append_point_shop_item, get_point_shop_items

GRANT_POLL_SECONDS = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _db_pending_grants(limit: int = 20):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT grant_id, guild_id, discord_user_id, role_id, site_user_id, refund_points "
        "FROM shop_role_grants WHERE status = ? ORDER BY created_at LIMIT ?",
        ("pending", limit),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def _db_mark_grant(grant_id: str, status: str):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE shop_role_grants SET status = ?, processed_at = ? WHERE grant_id = ?",
        (status, _now(), grant_id),
    )
    conn.commit()
    conn.close()


class ShopRoles(commands.Cog):
    """상점 장식 역할 자동 생성·등록 + 사이트 구매 지급 큐 처리."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._synced_guilds: set[int] = set()

    async def cog_load(self) -> None:
        self.grant_poller.start()

    def cog_unload(self):
        self.grant_poller.cancel()

    # ── 역할 생성 & 상점 등록 ─────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            if guild.id in self._synced_guilds:
                continue
            await self._ensure_roles_and_shop(guild)
            self._synced_guilds.add(guild.id)

    async def _ensure_roles_and_shop(self, guild: discord.Guild):
        if not guild.me or not guild.me.guild_permissions.manage_roles:
            print("[ShopRoles] manage_roles 권한 없음 — 역할 생성 건너뜀")
            return
        try:
            items = await asyncio.to_thread(get_point_shop_items, guild.id)
        except Exception as e:  # noqa: BLE001
            print(f"[ShopRoles] 상점 조회 실패: {e}")
            items = []
        existing_names = {str(it.get("item_name") or "").strip() for it in items}

        for spec in cfg.SHOP_DECOR_ROLES:
            name = spec["name"]
            role = discord.utils.get(guild.roles, name=name)
            if role is None:
                try:
                    role = await guild.create_role(
                        name=name,
                        color=discord.Color(int(spec["color"])),
                        reason="상점 장식 역할 자동 생성",
                    )
                except (discord.Forbidden, discord.HTTPException) as e:
                    print(f"[ShopRoles] 역할 생성 실패({name}): {e}")
                    continue
            if name not in existing_names:
                try:
                    await asyncio.to_thread(
                        append_point_shop_item,
                        guild.id,
                        item_name=name,
                        role_name=role.name,
                        role_id=role.id,
                        price=int(spec["price"]),
                        description=f"{spec['tier']} 장식 역할",
                    )
                    existing_names.add(name)
                except Exception as e:  # noqa: BLE001
                    print(f"[ShopRoles] 상점 등록 실패({name}): {e}")

    # ── 사이트 구매 → 역할 지급 큐 폴링 ───────────────────────────────────────────
    @tasks.loop(seconds=GRANT_POLL_SECONDS)
    async def grant_poller(self):
        try:
            rows = await asyncio.to_thread(_db_pending_grants)
        except Exception as e:  # noqa: BLE001
            print(f"[ShopRoles] 지급 큐 조회 실패: {e}")
            return
        for grant_id, guild_id, discord_user_id, role_id, site_user_id, refund_points in rows:
            await self._process_grant(
                str(grant_id),
                str(guild_id),
                str(discord_user_id),
                str(role_id),
                str(site_user_id or ""),
                int(refund_points or 0),
            )

    @grant_poller.before_loop
    async def _before_poller(self):
        await self.bot.wait_until_ready()

    async def _process_grant(
        self, grant_id: str, guild_id: str, discord_user_id: str, role_id: str,
        site_user_id: str, refund_points: int,
    ):
        guild = self.bot.get_guild(int(guild_id)) if guild_id.isdigit() else None
        role = guild.get_role(int(role_id)) if (guild and role_id.isdigit()) else None
        member = guild.get_member(int(discord_user_id)) if (guild and discord_user_id.isdigit()) else None
        if member is None and guild is not None and discord_user_id.isdigit():
            try:
                member = await guild.fetch_member(int(discord_user_id))
            except (discord.NotFound, discord.HTTPException):
                member = None

        if guild is None or role is None or member is None:
            await asyncio.to_thread(_db_mark_grant, grant_id, "failed")
            await self._refund(guild_id, discord_user_id, site_user_id, refund_points)
            return

        if role in member.roles:
            # 이미 보유 — 중복 지급 방지(완료 처리, 환불 없음)
            await asyncio.to_thread(_db_mark_grant, grant_id, "done")
            return

        try:
            await member.add_roles(role, reason="사이트 상점 역할 구매")
        except (discord.Forbidden, discord.HTTPException) as e:
            print(f"[ShopRoles] 역할 지급 실패: {e}")
            await asyncio.to_thread(_db_mark_grant, grant_id, "failed")
            await self._refund(guild_id, discord_user_id, site_user_id, refund_points)
            return

        await asyncio.to_thread(_db_mark_grant, grant_id, "done")
        try:
            await member.send(f"🎭 사이트 상점에서 구매한 역할 **{role.name}** 이(가) 지급되었습니다!")
        except (discord.Forbidden, discord.HTTPException):
            pass

    async def _refund(self, guild_id: str, discord_user_id: str, site_user_id: str, refund_points: int):
        if refund_points <= 0:
            return
        # 구매는 사이트 포인트로 했으므로 사이트 포인트로 환불
        if site_user_id and site_db.site_db_available():
            ok = await asyncio.to_thread(site_db.add_site_points, site_user_id, refund_points)
            if ok:
                return
        # 사이트 환불 실패 시 최후수단: 디코 포인트로 환산 환불(100:1)
        try:
            await asyncio.to_thread(add_user_points, guild_id, discord_user_id, refund_points * 100)
        except Exception as e:  # noqa: BLE001
            print(f"[ShopRoles] 환불 실패: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(ShopRoles(bot))
