import asyncio

import discord
from discord.ext import commands

from . import hardcoded_config as cfg
from .db_repo import load_points_map, save_points_map

BOOST_REWARD_POINTS = 10000
BOOST_EMBED_DEFAULTS = {
    "boost_embed_title": cfg.BOOST_EMBED_TITLE,
    "boost_embed_description": cfg.BOOST_EMBED_DESCRIPTION,
    "boost_embed_color": cfg.BOOST_EMBED_COLOR,
    "boost_embed_image_url": cfg.BOOST_EMBED_IMAGE_URL,
    "boost_embed_footer": cfg.BOOST_EMBED_FOOTER,
}


class Boost(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.currency = "포인트"

    def add_points(self, guild_id, user_id, points_to_add):
        points = load_points_map()
        gid = str(guild_id)
        uid = str(user_id)

        current_points = points.get(gid, {}).get(uid, 0)
        points.setdefault(gid, {})[uid] = current_points + points_to_add
        save_points_map(points)

    def _embed_color(self, raw: str | None) -> int:
        value = str(raw or "").strip().lower().replace("#", "").replace("0x", "")
        try:
            return int(value, 16)
        except ValueError:
            return 0xFF589E

    def _render_template(self, template: str, member: discord.Member, points: int) -> str:
        rendered = template or ""
        replacements = {
            "{user_mention}": member.mention,
            "{user_name}": member.display_name,
            "{points}": f"{points:,}",
            "{guild_name}": member.guild.name,
        }
        for key, value in replacements.items():
            rendered = rendered.replace(key, value)
        return rendered

    BOOST_IMAGE_PATH = "img/onbording_image.png"
    BOOST_THUMBNAIL_URL = "https://tenor.com/ko/view/spae-planet-stars-dualvoidanima-gif-23234999"

    def _build_boost_embed(self, member: discord.Member, settings: dict[str, str], points: int) -> tuple[discord.Embed, discord.File]:
        title = settings.get("boost_embed_title") or BOOST_EMBED_DEFAULTS["boost_embed_title"]
        description_template = settings.get("boost_embed_description") or BOOST_EMBED_DEFAULTS["boost_embed_description"]
        color_raw = settings.get("boost_embed_color") or BOOST_EMBED_DEFAULTS["boost_embed_color"]
        footer = settings.get("boost_embed_footer") or BOOST_EMBED_DEFAULTS["boost_embed_footer"]

        embed = discord.Embed(
            title=self._render_template(title, member, points),
            description=self._render_template(description_template, member, points),
            color=self._embed_color(color_raw),
        )

        guild_icon = member.guild.icon.url if member.guild.icon else None
        embed.set_author(name="ASTRA", icon_url=guild_icon)
        embed.set_thumbnail(url=self.BOOST_THUMBNAIL_URL)

        boost_file = discord.File(self.BOOST_IMAGE_PATH, filename="boost_image.png")
        embed.set_image(url="attachment://boost_image.png")

        if footer:
            embed.set_footer(text=footer)
        return embed, boost_file

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.premium_since is None and after.premium_since is not None:
            guild = after.guild
            await asyncio.to_thread(self.add_points, guild.id, after.id, BOOST_REWARD_POINTS)

            channel_id = cfg.optional_int(cfg.BOOST_ANNOUNCE_CHANNEL_ID)
            if not channel_id:
                return

            channel = guild.get_channel(channel_id)
            if not isinstance(channel, discord.TextChannel):
                return

            embed, boost_file = self._build_boost_embed(after, BOOST_EMBED_DEFAULTS, BOOST_REWARD_POINTS)
            try:
                await channel.send(file=boost_file, embed=embed)
            except discord.HTTPException:
                return
