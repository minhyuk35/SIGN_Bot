from __future__ import annotations

import asyncio
import time
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from . import hardcoded_config as cfg
from .db_repo import (
    append_guild_event_log,
)

LOG_CHANNEL_SETTING_KEY = "server_log_channel_id"
EVENT_SETTING_PREFIX = "server_log_event_"

EVENT_LABELS: dict[str, str] = {
    "member_join": "Member Join",
    "member_leave": "Member Leave",
    "member_ban": "Member Ban",
    "member_unban": "Member Unban",
    "member_update": "Member Update",
    "channel_create": "Channel Create",
    "channel_delete": "Channel Delete",
    "channel_update": "Channel Update",
    "thread_create": "Thread Create",
    "thread_delete": "Thread Delete",
    "thread_update": "Thread Update",
    "role_create": "Role Create",
    "role_delete": "Role Delete",
    "role_update": "Role Update",
    "message_delete": "Message Delete",
    "message_edit": "Message Edit",
    "voice_channel": "Voice Channel",
    "voice_status": "Voice Status",
    "voice_update": "Voice Update",
    "invite_create": "Invite Create",
    "invite_delete": "Invite Delete",
    "guild_update": "Guild Update",
    "manual_test": "Manual Test",
}

EVENT_DEFAULTS: dict[str, bool] = {
    "member_join": True,
    "member_leave": True,
    "member_ban": True,
    "member_unban": True,
    "member_update": False,
    "channel_create": True,
    "channel_delete": True,
    "channel_update": False,
    "thread_create": False,
    "thread_delete": False,
    "thread_update": False,
    "role_create": True,
    "role_delete": True,
    "role_update": False,
    "message_delete": True,
    "message_edit": True,
    "voice_channel": False,
    "voice_status": False,
    "invite_create": False,
    "invite_delete": False,
    "guild_update": False,
    "manual_test": True,
    # Legacy combined toggle.
    "voice_update": False,
}

EVENT_COLORS: dict[str, int] = {
    "message_edit": 0x3498DB,
    "message_delete": 0xE74C3C,
}
DEFAULT_EVENT_COLOR = 0x2ECC71


def _truncate(value: str, limit: int) -> str:
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _channel_name(channel: discord.abc.GuildChannel | None) -> str:
    if channel is None:
        return "(none)"
    return f"{channel.name} ({channel.id})"


def _message_text(message: discord.Message, limit: int = 1024) -> str:
    if message.content:
        return _truncate(message.content, limit)
    if message.attachments:
        names = ", ".join(att.filename for att in message.attachments[:5])
        return _truncate(f"(첨부 파일) {names}", limit)
    if message.embeds:
        return "(임베드 메시지)"
    return "(내용 없음)"


def _toggle_from_runtime(raw: str | None, default: bool = True) -> bool:
    if raw is None:
        return default
    value = str(raw).strip().lower()
    if value in {"1", "true", "on", "yes", "y"}:
        return True
    if value in {"0", "false", "off", "no", "n"}:
        return False
    return default


class ServerLogs(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cache_ttl_seconds = 45.0
        self._gate_cache: dict[int, tuple[bool, float]] = {}
        self._channel_cache: dict[int, tuple[int | None, float]] = {}
        self._event_toggle_cache: dict[tuple[int, str], tuple[bool, float]] = {}

    async def _can_use_with_reason(self, guild_id: int) -> tuple[bool, str]:
        return True, "ok"

    async def _is_enabled(self, guild_id: int) -> bool:
        now = time.monotonic()
        cached = self._gate_cache.get(guild_id)
        if cached and cached[1] > now:
            return cached[0]

        enabled, _ = await self._can_use_with_reason(guild_id)
        self._gate_cache[guild_id] = (enabled, now + self._cache_ttl_seconds)
        return enabled

    async def _get_log_channel_id(self, guild_id: int) -> int | None:
        now = time.monotonic()
        cached = self._channel_cache.get(guild_id)
        if cached and cached[1] > now:
            return cached[0]

        channel_id = cfg.optional_int(cfg.SERVER_LOG_CHANNEL_ID)
        self._channel_cache[guild_id] = (channel_id, now + self._cache_ttl_seconds)
        return channel_id

    async def _is_event_enabled(self, guild_id: int, event_key: str) -> bool:
        cache_key = (guild_id, event_key)
        now = time.monotonic()
        cached = self._event_toggle_cache.get(cache_key)
        if cached and cached[1] > now:
            return cached[0]

        enabled = bool(cfg.SERVER_LOG_EVENT_ENABLED.get(event_key, EVENT_DEFAULTS.get(event_key, True)))
        self._event_toggle_cache[cache_key] = (enabled, now + self._cache_ttl_seconds)
        return enabled

    async def _log_event(
        self,
        guild: discord.Guild | None,
        event_key: str,
        summary: str,
        details: str = "",
        actor_user_id: int | None = None,
        target_user_id: int | None = None,
        channel_id: int | None = None,
        fields: list[tuple[str, str, bool]] | None = None,
    ) -> None:
        if guild is None:
            return
        if not await self._is_enabled(guild.id):
            return

        normalized_event_key = str(event_key or "").strip().lower()
        if not normalized_event_key:
            return
        if not await self._is_event_enabled(guild.id, normalized_event_key):
            return

        safe_summary = _truncate(summary, 500)
        safe_details = _truncate(details, 2000)
        safe_event_key = _truncate(normalized_event_key, 64)

        try:
            await asyncio.to_thread(
                append_guild_event_log,
                guild.id,
                safe_event_key,
                safe_summary,
                safe_details,
                actor_user_id,
                target_user_id,
                channel_id,
            )
        except Exception:
            pass

        log_channel_id = await self._get_log_channel_id(guild.id)
        if not log_channel_id:
            return

        channel = guild.get_channel(log_channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title=f"Server Log · {EVENT_LABELS.get(safe_event_key, safe_event_key)}",
            description=safe_summary,
            color=EVENT_COLORS.get(safe_event_key, DEFAULT_EVENT_COLOR),
            timestamp=datetime.utcnow(),
        )
        for name, value, inline in fields or []:
            embed.add_field(name=name, value=_truncate(value, 1024), inline=inline)
        if safe_details:
            embed.add_field(name="Details", value=_truncate(safe_details, 1024), inline=False)

        meta: list[str] = []
        if actor_user_id:
            meta.append(f"actor={actor_user_id}")
        if target_user_id:
            meta.append(f"target={target_user_id}")
        if channel_id:
            meta.append(f"channel={channel_id}")
        if meta:
            embed.set_footer(text=" | ".join(meta))

        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except (discord.Forbidden, discord.HTTPException):
            return

    async def _latest_audit_executor_is_bot(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        *,
        target_id: int | None = None,
        channel_id: int | None = None,
    ) -> bool:
        me = guild.me or (guild.get_member(self.bot.user.id) if self.bot.user else None)
        if me is None or not me.guild_permissions.view_audit_log:
            return False

        try:
            async for entry in guild.audit_logs(limit=5, action=action):
                if entry.user is None or not entry.user.bot:
                    continue
                if target_id is not None and getattr(entry.target, "id", None) != target_id:
                    continue
                extra_channel = getattr(getattr(entry, "extra", None), "channel", None)
                if channel_id is not None and extra_channel is not None and getattr(extra_channel, "id", None) != channel_id:
                    continue
                delta = datetime.utcnow().replace(tzinfo=entry.created_at.tzinfo) - entry.created_at
                if abs(delta.total_seconds()) <= 5:
                    return True
        except (discord.Forbidden, discord.HTTPException):
            return False
        return False

    @app_commands.command(name="서버로그테스트", description="서버 로그 저장/전송 테스트")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def server_log_test(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("Guild only command.", ephemeral=True)
            return

        enabled, reason = await self._can_use_with_reason(guild.id)
        if not enabled:
            await interaction.response.send_message(
                f"Server logs are not available. ({reason})",
                ephemeral=True,
            )
            return

        await self._log_event(
            guild,
            "manual_test",
            f"Manual log test requested by {interaction.user} ({interaction.user.id}).",
            details="If this appears in dashboard and log channel, logging is active.",
            actor_user_id=interaction.user.id,
        )
        await interaction.response.send_message("Server log test event has been recorded.", ephemeral=True)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self._log_event(
            member.guild,
            "member_join",
            f"{member} ({member.id}) joined the guild.",
            details=f"account_created_at={member.created_at.isoformat(timespec='seconds')}",
            target_user_id=member.id,
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        joined_at = member.joined_at.isoformat(timespec="seconds") if member.joined_at else "unknown"
        await self._log_event(
            member.guild,
            "member_leave",
            f"{member} ({member.id}) left the guild.",
            details=f"joined_at={joined_at}",
            target_user_id=member.id,
        )

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User | discord.Member):
        await self._log_event(
            guild,
            "member_ban",
            f"{user} ({user.id}) was banned.",
            target_user_id=user.id,
        )

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        await self._log_event(
            guild,
            "member_unban",
            f"{user} ({user.id}) was unbanned.",
            target_user_id=user.id,
        )

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if before.guild.id != after.guild.id:
            return

        changes: list[str] = []
        if before.nick != after.nick:
            changes.append(f"nick: {before.nick or '(none)'} -> {after.nick or '(none)'}")

        before_roles = {role.id for role in before.roles if role.name != "@everyone"}
        after_roles = {role.id for role in after.roles if role.name != "@everyone"}
        added = [before.guild.get_role(rid) for rid in sorted(after_roles - before_roles)]
        removed = [before.guild.get_role(rid) for rid in sorted(before_roles - after_roles)]
        added_names = [role.name for role in added if role]
        removed_names = [role.name for role in removed if role]
        if added_names:
            changes.append("roles_added: " + ", ".join(added_names))
        if removed_names:
            changes.append("roles_removed: " + ", ".join(removed_names))

        if before.timed_out_until != after.timed_out_until:
            before_timeout = before.timed_out_until.isoformat(timespec="seconds") if before.timed_out_until else "(cleared)"
            after_timeout = after.timed_out_until.isoformat(timespec="seconds") if after.timed_out_until else "(cleared)"
            changes.append(f"timeout: {before_timeout} -> {after_timeout}")

        if not changes:
            return

        await self._log_event(
            after.guild,
            "member_update",
            f"Member profile updated: {after} ({after.id})",
            details="\n".join(changes),
            target_user_id=after.id,
        )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        if await self._latest_audit_executor_is_bot(channel.guild, discord.AuditLogAction.channel_create, target_id=channel.id):
            return
        await self._log_event(
            channel.guild,
            "channel_create",
            f"Channel created: {_channel_name(channel)}",
            channel_id=channel.id,
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        if await self._latest_audit_executor_is_bot(channel.guild, discord.AuditLogAction.channel_delete, target_id=channel.id):
            return
        await self._log_event(
            channel.guild,
            "channel_delete",
            f"Channel deleted: {_channel_name(channel)}",
            channel_id=channel.id,
        )

    @commands.Cog.listener()
    async def on_guild_channel_update(
        self,
        before: discord.abc.GuildChannel,
        after: discord.abc.GuildChannel,
    ):
        changes: list[str] = []
        if before.name != after.name:
            changes.append(f"name: {before.name} -> {after.name}")
        if before.category_id != after.category_id:
            changes.append(f"category: {before.category_id} -> {after.category_id}")
        if before.position != after.position:
            changes.append(f"position: {before.position} -> {after.position}")
        if isinstance(before, discord.TextChannel) and isinstance(after, discord.TextChannel):
            if before.topic != after.topic:
                changes.append("topic changed")
            if before.slowmode_delay != after.slowmode_delay:
                changes.append(f"slowmode: {before.slowmode_delay}s -> {after.slowmode_delay}s")
            if before.nsfw != after.nsfw:
                changes.append(f"nsfw: {before.nsfw} -> {after.nsfw}")
        if not changes:
            return
        if await self._latest_audit_executor_is_bot(after.guild, discord.AuditLogAction.channel_update, target_id=after.id):
            return
        await self._log_event(
            after.guild,
            "channel_update",
            f"Channel updated: {_channel_name(after)}",
            details="\n".join(changes),
            channel_id=after.id,
        )

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        if await self._latest_audit_executor_is_bot(thread.guild, discord.AuditLogAction.thread_create, target_id=thread.id):
            return
        await self._log_event(
            thread.guild,
            "thread_create",
            f"Thread created: {thread.name} ({thread.id})",
            channel_id=thread.id,
        )

    @commands.Cog.listener()
    async def on_thread_delete(self, thread: discord.Thread):
        if await self._latest_audit_executor_is_bot(thread.guild, discord.AuditLogAction.thread_delete, target_id=thread.id):
            return
        await self._log_event(
            thread.guild,
            "thread_delete",
            f"Thread deleted: {thread.name} ({thread.id})",
            channel_id=thread.id,
        )

    @commands.Cog.listener()
    async def on_thread_update(self, before: discord.Thread, after: discord.Thread):
        changes: list[str] = []
        if before.name != after.name:
            changes.append(f"name: {before.name} -> {after.name}")
        if before.archived != after.archived:
            changes.append(f"archived: {before.archived} -> {after.archived}")
        if before.locked != after.locked:
            changes.append(f"locked: {before.locked} -> {after.locked}")
        if not changes:
            return
        await self._log_event(
            after.guild,
            "thread_update",
            f"Thread updated: {after.name} ({after.id})",
            details="\n".join(changes),
            channel_id=after.id,
        )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        if await self._latest_audit_executor_is_bot(role.guild, discord.AuditLogAction.role_create, target_id=role.id):
            return
        await self._log_event(
            role.guild,
            "role_create",
            f"Role created: {role.name} ({role.id})",
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        if await self._latest_audit_executor_is_bot(role.guild, discord.AuditLogAction.role_delete, target_id=role.id):
            return
        await self._log_event(
            role.guild,
            "role_delete",
            f"Role deleted: {role.name} ({role.id})",
        )

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role):
        changes: list[str] = []
        if before.name != after.name:
            changes.append(f"name: {before.name} -> {after.name}")
        if before.color != after.color:
            changes.append(f"color: {before.color} -> {after.color}")
        if before.hoist != after.hoist:
            changes.append(f"hoist: {before.hoist} -> {after.hoist}")
        if before.mentionable != after.mentionable:
            changes.append(f"mentionable: {before.mentionable} -> {after.mentionable}")
        if before.permissions.value != after.permissions.value:
            changes.append("permission bits changed")
        if not changes:
            return
        if await self._latest_audit_executor_is_bot(after.guild, discord.AuditLogAction.role_update, target_id=after.id):
            return
        await self._log_event(
            after.guild,
            "role_update",
            f"Role updated: {after.name} ({after.id})",
            details="\n".join(changes),
        )

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if not message.guild:
            return
        if message.author and message.author.bot:
            return
        if await self._latest_audit_executor_is_bot(
            message.guild,
            discord.AuditLogAction.message_delete,
            target_id=message.author.id if message.author else None,
            channel_id=message.channel.id,
        ):
            return

        fields = [
            ("작성자", f"{message.author.mention if message.author else '(알 수 없음)'} (`{message.author.id if message.author else 'unknown'}`)", False),
            ("채널", message.channel.mention if isinstance(message.channel, discord.abc.GuildChannel) else f"`{message.channel.id}`", True),
            ("삭제된 메시지", _message_text(message), False),
        ]
        if message.attachments:
            fields.append(("첨부 파일", "\n".join(att.url for att in message.attachments[:5]), False))

        await self._log_event(
            message.guild,
            "message_delete",
            "메시지가 삭제되었습니다.",
            target_user_id=message.author.id if message.author else None,
            channel_id=message.channel.id,
            fields=fields,
        )

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if not before.guild:
            return
        if before.author and before.author.bot:
            return
        if before.content == after.content:
            return

        fields = [
            ("작성자", f"{before.author.mention if before.author else '(알 수 없음)'} (`{before.author.id if before.author else 'unknown'}`)", False),
            ("채널", before.channel.mention if isinstance(before.channel, discord.abc.GuildChannel) else f"`{before.channel.id}`", True),
            ("원래 메시지", _message_text(before), False),
            ("수정된 메시지", _message_text(after), False),
        ]
        await self._log_event(
            before.guild,
            "message_edit",
            "메시지가 수정되었습니다.",
            target_user_id=before.author.id if before.author else None,
            channel_id=before.channel.id,
            fields=fields,
        )

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        if member.bot:
            return

        channel_changes: list[str] = []
        if before.channel != after.channel:
            if before.channel is None and after.channel is not None:
                channel_changes.append(f"channel_join: {_channel_name(after.channel)}")
            elif before.channel is not None and after.channel is None:
                channel_changes.append(f"channel_leave: {_channel_name(before.channel)}")
            else:
                channel_changes.append(f"channel_move: {_channel_name(before.channel)} -> {_channel_name(after.channel)}")

        status_changes: list[str] = []
        if before.self_mute != after.self_mute:
            status_changes.append(f"self_mute: {before.self_mute} -> {after.self_mute}")
        if before.self_deaf != after.self_deaf:
            status_changes.append(f"self_deaf: {before.self_deaf} -> {after.self_deaf}")
        if before.mute != after.mute:
            status_changes.append(f"server_mute: {before.mute} -> {after.mute}")
        if before.deaf != after.deaf:
            status_changes.append(f"server_deaf: {before.deaf} -> {after.deaf}")
        if not channel_changes and not status_changes:
            return

        target_channel = after.channel or before.channel
        if channel_changes:
            await self._log_event(
                member.guild,
                "voice_channel",
                f"Voice channel activity: {member} ({member.id})",
                details="\n".join(channel_changes),
                target_user_id=member.id,
                channel_id=target_channel.id if target_channel else None,
            )
        if status_changes:
            await self._log_event(
                member.guild,
                "voice_status",
                f"Voice status changed: {member} ({member.id})",
                details="\n".join(status_changes),
                target_user_id=member.id,
                channel_id=target_channel.id if target_channel else None,
            )

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite):
        guild = invite.guild
        if not isinstance(guild, discord.Guild):
            return
        channel_name = getattr(invite.channel, "name", "(none)") if invite.channel else "(none)"
        inviter_id = invite.inviter.id if invite.inviter else None
        await self._log_event(
            guild,
            "invite_create",
            f"Invite created: {invite.code}",
            details=f"channel={channel_name}",
            actor_user_id=inviter_id,
            channel_id=invite.channel.id if invite.channel else None,
        )

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite):
        guild = invite.guild
        if not isinstance(guild, discord.Guild):
            return
        channel_name = getattr(invite.channel, "name", "(none)") if invite.channel else "(none)"
        await self._log_event(
            guild,
            "invite_delete",
            f"Invite deleted: {invite.code}",
            details=f"channel={channel_name}",
            channel_id=invite.channel.id if invite.channel else None,
        )

    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild):
        changes: list[str] = []
        if before.name != after.name:
            changes.append(f"name: {before.name} -> {after.name}")
        if before.afk_timeout != after.afk_timeout:
            changes.append(f"afk_timeout: {before.afk_timeout} -> {after.afk_timeout}")
        if before.verification_level != after.verification_level:
            changes.append(f"verification_level: {before.verification_level} -> {after.verification_level}")
        if before.explicit_content_filter != after.explicit_content_filter:
            changes.append(f"content_filter: {before.explicit_content_filter} -> {after.explicit_content_filter}")
        if not changes:
            return

        await self._log_event(
            after,
            "guild_update",
            f"Guild setting updated: {after.name} ({after.id})",
            details="\n".join(changes),
        )


async def setup(bot):
    await bot.add_cog(ServerLogs(bot))
