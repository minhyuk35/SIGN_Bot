"""Optional ASTRA website bridge. No bot token or database URL is sent to the web.

Set ASTRA_WEB_URL and ASTRA_BOT_SECRET, or use the ignored .env.astra file.
The website verifies signed requests and resolves Discord IDs to linked accounts.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands


def _read_settings(path: Path, allowed: set[str] | None = None) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if allowed is None or key in allowed:
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


class AstraWeb(commands.Cog):
    web = app_commands.Group(name="웹", description="ASTRA 웹의 루미·포인트·AI와 연결합니다")

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        _read_settings(Path(__file__).resolve().parent.parent / ".env.astra")
        shared_path = os.environ.get("ASTRA_WEB_ENV_PATH")
        if shared_path:
            _read_settings(Path(shared_path), {"ASTRA_BOT_SECRET", "OPENAI_API_KEY", "OPENAI_MODEL"})
        self.base = os.environ.get("ASTRA_WEB_URL", "").rstrip("/")
        self.secret = os.environ.get("ASTRA_BOT_SECRET", "")

    async def _request(self, payload: dict) -> dict:
        parsed = urlparse(self.base)
        local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if not self.secret or not self.base:
            return {"error": "웹 연결이 설정되지 않았어요. 운영팀에 문의해주세요."}
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            return {"error": "운영 웹 연결에는 HTTPS 주소가 필요해요."}
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        stamp = str(int(time.time()))
        signature = hmac.new(self.secret.encode(), f"{stamp}.{raw}".encode(), hashlib.sha256).hexdigest()
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=35)) as session:
                async with session.post(
                    f"{self.base}/api/integrations/discord",
                    data=raw.encode(),
                    headers={"Content-Type": "application/json", "x-astra-timestamp": stamp, "x-astra-signature": signature},
                ) as response:
                    if response.content_type != "application/json":
                        return {"error": "웹이 잠시 응답하지 않아요. 잠시 뒤 다시 시도해주세요."}
                    return await response.json()
        except (aiohttp.ClientError, TimeoutError):
            return {"error": "웹 연결을 확인하지 못했어요. 잠시 뒤 다시 시도해주세요."}

    @web.command(name="프로필", description="웹 포인트와 루미 상태를 확인합니다")
    async def profile(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        data = await self._request({"action": "snapshot", "discordId": str(interaction.user.id)})
        if data.get("error"):
            await interaction.followup.send(data["error"], ephemeral=True)
            return
        pet = data.get("pet")
        lines = [f"**{data.get('nickname', '항해자')}** · 웹 포인트 **{data.get('points', 0):,}P**"]
        if pet:
            lines.append(f"✦ {pet['name']} · {pet['stage']} · 성장 {pet['xp']} XP")
            lines.append(f"포만감 {pet['hunger']} / 행복 {pet['happiness']} / 에너지 {pet['energy']}")
        else:
            lines.append("웹의 루미의 방에서 무료 입양할 수 있어요.")
        await interaction.followup.send("\n".join(lines), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @web.command(name="루미", description="웹에서 키우는 루미를 여기서도 돌봅니다")
    @app_commands.choices(행동=[
        app_commands.Choice(name="입양", value="adopt"), app_commands.Choice(name="별가루 사료 먹이기", value="feed"),
        app_commands.Choice(name="놀이", value="play"), app_commands.Choice(name="휴식", value="rest"),
        app_commands.Choice(name="훈련", value="train"), app_commands.Choice(name="탐험", value="explore"),
        app_commands.Choice(name="진화", value="evolve"),
    ])
    async def care(self, interaction: discord.Interaction, 행동: app_commands.Choice[str]):
        await interaction.response.defer(ephemeral=True)
        data = await self._request({"action": "pet-action", "discordId": str(interaction.user.id), "petAction": 행동.value, "requestKey": str(interaction.id)})
        await interaction.followup.send(data.get("message") or data.get("error", "다시 시도해주세요."), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @web.command(name="관제사", description="웹의 공개 활동과 내 기록을 바탕으로 AI에게 물어봅니다")
    async def guide(self, interaction: discord.Interaction, 질문: str):
        await interaction.response.defer(ephemeral=True)
        data = await self._request({"action": "guide", "discordId": str(interaction.user.id), "prompt": 질문[:1500]})
        await interaction.followup.send((data.get("text") or data.get("error", "다시 시도해주세요."))[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @commands.Cog.listener()
    async def on_astra_game_finished(self, payload: dict):
        # Only the already-public final result is exported; no game-time DMs.
        if self.base and self.secret:
            await self._request({"action": "game-finished", **payload})


async def setup(bot: commands.Bot):
    await bot.add_cog(AstraWeb(bot))
