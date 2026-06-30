import discord
from discord import app_commands
from discord.ext import commands

from . import hardcoded_config as cfg


class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="티켓 닫기", style=discord.ButtonStyle.danger, custom_id="ticket:close")
    async def close_ticket(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not isinstance(interaction.channel, discord.abc.GuildChannel):
            return

        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("관리자만 티켓을 닫을 수 있습니다.", ephemeral=True)
            return

        await interaction.response.send_message("티켓 채널을 닫습니다.", ephemeral=True)
        await interaction.channel.delete(reason=f"티켓 종료: {interaction.user}")


class TicketOpenView(discord.ui.View):
    def __init__(self, cog: "Ticket"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="티켓 생성", style=discord.ButtonStyle.green, custom_id="ticket:open")
    async def open_ticket(self, interaction: discord.Interaction, _button: discord.ui.Button):
        if not interaction.guild:
            await interaction.response.send_message("서버에서만 사용할 수 있습니다.", ephemeral=True)
            return

        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("서버 멤버만 티켓을 생성할 수 있습니다.", ephemeral=True)
            return

        ticket_channel = await self.cog.create_ticket_channel(
            guild=interaction.guild,
            member=interaction.user,
            source_channel=interaction.channel,
        )
        if not ticket_channel:
            await interaction.response.send_message("티켓을 생성하지 못했습니다. 카테고리 설정을 확인해 주세요.", ephemeral=True)
            return

        await interaction.response.send_message(f"티켓이 생성되었습니다: {ticket_channel.mention}", ephemeral=True)


class Ticket(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.open_view = TicketOpenView(self)

    @commands.Cog.listener()
    async def on_ready(self):
        self.bot.add_view(self.open_view)

    async def send_ticket_panel(self, channel: discord.TextChannel):
        embed = discord.Embed(
            title="티켓 안내",
            description="아래 버튼을 눌러 티켓을 생성하세요.",
            color=discord.Color.green(),
        )
        embed.add_field(name="주의", value="불필요한 티켓 생성은 제한될 수 있습니다.", inline=False)
        await channel.send(embed=embed, view=self.open_view)

    def _pick_fallback_text_channel(
        self,
        guild: discord.Guild,
        fallback_channel: discord.abc.Messageable | None,
    ) -> discord.TextChannel | None:
        if isinstance(fallback_channel, discord.TextChannel):
            return fallback_channel
        if isinstance(fallback_channel, discord.Thread) and isinstance(fallback_channel.parent, discord.TextChannel):
            return fallback_channel.parent

        me = guild.me or guild.get_member(self.bot.user.id if self.bot.user else 0)
        candidates: list[discord.TextChannel] = []
        if isinstance(guild.system_channel, discord.TextChannel):
            candidates.append(guild.system_channel)
        candidates.extend(guild.text_channels)

        unique_candidates: list[discord.TextChannel] = []
        seen_ids: set[int] = set()
        for ch in sorted(candidates, key=lambda item: item.position):
            if ch.id in seen_ids:
                continue
            seen_ids.add(ch.id)
            unique_candidates.append(ch)

        for ch in unique_candidates:
            if me is None:
                return ch
            perms = ch.permissions_for(me)
            if perms.view_channel and perms.send_messages:
                return ch
        return unique_candidates[0] if unique_candidates else None

    def _resolve_panel_channel(
        self,
        guild: discord.Guild,
        fallback_channel: discord.abc.Messageable | None,
    ) -> tuple[discord.TextChannel | None, str]:
        warning = ""
        channel_id = cfg.optional_int(cfg.TICKET_PANEL_CHANNEL_ID)
        if channel_id:
            channel = guild.get_channel(channel_id)
            if isinstance(channel, discord.TextChannel):
                return channel, warning
            if isinstance(channel, discord.ForumChannel):
                warning = "티켓 패널 채널은 포럼 채널을 지원하지 않아 기본 텍스트 채널로 보냈습니다."
            elif channel is None and not warning:
                warning = "설정된 티켓 패널 채널을 찾지 못해 기본 텍스트 채널로 보냈습니다."
            elif channel is not None and not warning:
                warning = "티켓 패널 채널은 텍스트 채널만 지원해 기본 텍스트 채널로 보냈습니다."

        return self._pick_fallback_text_channel(guild, fallback_channel), warning

    def _get_ticket_category(self, guild: discord.Guild, source_channel: discord.abc.GuildChannel | None):
        category_id = cfg.optional_int(cfg.TICKET_CATEGORY_ID)
        if category_id:
            cat = guild.get_channel(category_id)
            if isinstance(cat, discord.CategoryChannel):
                return cat

        if source_channel and getattr(source_channel, "category", None):
            return source_channel.category
        return None

    async def create_ticket_channel(self, guild: discord.Guild, member: discord.Member, source_channel=None):
        category = self._get_ticket_category(guild, source_channel)
        if not category:
            return None

        base_name = f"ticket-{member.display_name}".lower().replace(" ", "-")
        channel_name = "".join(ch for ch in base_name if ch.isalnum() or ch in "-_")[:90] or f"ticket-{member.id}"

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            member: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
            ),
        }

        ticket_channel = await guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites,
            reason=f"티켓 생성: {member}",
        )

        embed = discord.Embed(
            title="티켓이 열렸습니다",
            description="문의 내용을 남겨주시면 관리자가 확인합니다.",
            color=discord.Color.blue(),
        )
        await ticket_channel.send(content=member.mention, embed=embed, view=TicketCloseView())
        return ticket_channel

    async def _create_ticket_panel(
        self,
        guild: discord.Guild,
        fallback_channel: discord.abc.Messageable | None,
    ) -> tuple[discord.TextChannel, str]:
        panel_channel, warning = self._resolve_panel_channel(guild, fallback_channel)
        if not panel_channel:
            raise RuntimeError("티켓 패널을 보낼 수 있는 텍스트 채널을 찾지 못했습니다.")
        await self.send_ticket_panel(panel_channel)
        return panel_channel, warning

    @commands.command(name="티켓패널생성")
    @commands.has_permissions(administrator=True)
    async def create_panel(self, ctx: commands.Context):
        if not ctx.guild:
            await ctx.send("서버 안에서만 사용할 수 있습니다.")
            return
        try:
            panel_channel, warning = await self._create_ticket_panel(ctx.guild, ctx.channel)
        except RuntimeError as exc:
            await ctx.send(str(exc))
            return
        except discord.Forbidden:
            await ctx.send("티켓 패널을 보낼 권한이 없습니다. 채널 권한을 확인해 주세요.")
            return
        except discord.HTTPException:
            await ctx.send("티켓 패널 전송 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.")
            return

        message = f"티켓 패널을 {panel_channel.mention}에 생성했습니다."
        if warning:
            message += f"\n{warning}"
        await ctx.send(message)

    @app_commands.command(name="티켓패널생성", description="티켓 생성 버튼 패널을 보냅니다")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def create_panel_slash(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message("서버 안에서만 사용할 수 있습니다.", ephemeral=True)
            return
        fallback = interaction.channel if isinstance(interaction.channel, discord.abc.Messageable) else None
        try:
            panel_channel, warning = await self._create_ticket_panel(interaction.guild, fallback)
        except RuntimeError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        except discord.Forbidden:
            await interaction.response.send_message(
                "티켓 패널을 보낼 권한이 없습니다. 채널 권한을 확인해 주세요.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await interaction.response.send_message(
                "티켓 패널 전송 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
                ephemeral=True,
            )
            return

        message = f"티켓 패널을 {panel_channel.mention}에 생성했습니다."
        if warning:
            message += f"\n{warning}"
        await interaction.response.send_message(message, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Ticket(bot))
