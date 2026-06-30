import asyncio
import os
import sys
from pathlib import Path

import discord
from discord.ext import commands
from discord.ext.commands.view import StringView

from bot_logger import logger

BASE_DIR = Path(__file__).resolve().parent

# Bot uses ONLY the repo-root `.env`.
ENV_FILES = [BASE_DIR / ".env"]

LOCK_FILE_PATH = BASE_DIR / ".bot.lock"


def load_env_file(path: Path) -> None:
    """Lightweight .env loader to avoid extra dependencies."""
    if not path.exists():
        return

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ[key] = value


for env_path in ENV_FILES:
    load_env_file(env_path)

COMMAND_PREFIX = os.environ.get("COMMAND_PREFIX", "!")
ENABLE_LEGACY_PREFIX = False
ENABLE_TEXT_COMMANDS = False
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN")
ALLOWED_GUILD_ID = int(os.environ.get("BOT_ALLOWED_GUILD_ID", "1232514888841166859"))
SHARD_COUNT = int(os.environ.get("DISCORD_SHARD_COUNT", "0") or "0") or None
SYNC_GLOBAL_COMMANDS = os.environ.get("SYNC_GLOBAL_COMMANDS", "true").lower() in {"1", "true", "yes", "on"}
SYNC_GUILD_SHADOW = os.environ.get("SYNC_GUILD_SHADOW", "false").lower() in {"1", "true", "yes", "on"}

if not DISCORD_TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing. Put it in `newSign/.env`.")


def _acquire_single_instance_lock() -> object:
    """
    Prevent running multiple bot processes at the same time.
    Duplicate bot processes commonly cause "commands run twice".
    """
    try:
        lock_file = open(LOCK_FILE_PATH, "a+", encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Lock file open failed: {e}")
        return object()

    try:
        if os.name == "nt":
            import msvcrt  # noqa: WPS433

            try:
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise RuntimeError(
                    "Another bot process is already running (lock is held). "
                    "Close the other bot before starting a new one."
                )
        else:
            import fcntl  # noqa: WPS433

            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise RuntimeError(
                    "Another bot process is already running (lock is held). "
                    "Close the other bot before starting a new one."
                )

        lock_file.seek(0)
        lock_file.truncate()
        lock_file.write(str(os.getpid()))
        lock_file.flush()
        return lock_file
    except Exception:
        try:
            lock_file.close()
        except Exception:  # noqa: BLE001
            pass
        raise


intents = discord.Intents.all()
intents.presences = False  # 멤버 상태(presence) 미사용 — 무료 티어 메모리 절감(큰 폭)
intents.typing = False     # 타이핑 이벤트 수신 미사용 (typing 표시는 그대로 동작)
bot = commands.AutoShardedBot(
    command_prefix=(
        commands.when_mentioned_or(COMMAND_PREFIX)
        if ENABLE_LEGACY_PREFIX
        else commands.when_mentioned
    ),
    intents=intents,
    shard_count=SHARD_COUNT,
)

_lock_handle = None
_slash_synced = False
_global_cleared = False
_prefix_proxy_registered = False
_guild_shadow_synced = False
_guild_shadow_cleared = False


def _is_allowed_guild_id(guild_id: int | None) -> bool:
    return guild_id == ALLOWED_GUILD_ID


async def _leave_disallowed_guild(guild: discord.Guild, reason: str) -> None:
    if _is_allowed_guild_id(guild.id):
        return
    logger.warning(f"Leaving unauthorized guild {guild.name} ({guild.id}): {reason}")
    try:
        await guild.leave()
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to leave unauthorized guild {guild.id}: {e}")


@bot.tree.interaction_check
async def allowed_guild_interaction_check(interaction: discord.Interaction) -> bool:
    if _is_allowed_guild_id(interaction.guild_id):
        return True
    if not interaction.response.is_done():
        await interaction.response.send_message("이 봇은 지정된 SIGN 서버에서만 사용할 수 있습니다.", ephemeral=True)
    return False


def _sanitize_app_command_name(name: str) -> str:
    value = (name or "").strip().lower().replace(" ", "-")
    value = value[:32]
    return value


def _is_valid_app_command_name(name: str) -> bool:
    if not name or len(name) > 32:
        return False
    # Discord app command names allow lowercase and some unicode letters; keep pragmatic filter.
    disallowed = set('!"#$%&\'()*+,./:;<=>?@[\\]^`{|}~')
    if any(ch in disallowed for ch in name):
        return False
    return True


def _register_prefix_command_proxies() -> int:
    existing = {cmd.name for cmd in bot.tree.get_commands()}
    direct_only = {"출석체크", "잭팟", "키노", "포인트"}
    added = 0

    for cmd in bot.commands:
        if cmd.hidden:
            continue
        if cmd.parent is not None:
            continue

        slash_name = _sanitize_app_command_name(cmd.name)
        if not _is_valid_app_command_name(slash_name):
            continue
        if slash_name in direct_only:
            continue
        if slash_name in existing:
            continue

        description = (cmd.help or f"{cmd.name} 명령어").strip()
        if not description:
            description = f"{cmd.name} 명령어"
        description = description[:100]
        def _build_proxy(target_cmd: commands.Command):
            async def _proxy(interaction: discord.Interaction, arg_text: str = ""):
                if not interaction.response.is_done():
                    await interaction.response.defer(thinking=True)
                ctx = await commands.Context.from_interaction(interaction)
                ctx.command = target_cmd
                ctx.invoked_with = target_cmd.name
                ctx.prefix = "/"
                ctx.view = StringView(arg_text or "")
                ctx.send = interaction.followup.send
                try:
                    await target_cmd.invoke(ctx)
                except commands.CommandError as e:
                    await on_command_error(ctx, e)
            return _proxy

        app_cmd = discord.app_commands.Command(
            name=slash_name,
            description=description,
            callback=_build_proxy(cmd),
        )
        bot.tree.add_command(app_cmd)
        existing.add(slash_name)
        added += 1

    return added


@bot.event
async def on_ready():
    global _slash_synced, _global_cleared, _prefix_proxy_registered, _guild_shadow_synced, _guild_shadow_cleared
    shard_info = f"{len(bot.shards)} shard(s)" if getattr(bot, "shards", None) else "single shard"
    if ENABLE_TEXT_COMMANDS:
        prefix_mode = f"text_commands=enabled(prefix='{COMMAND_PREFIX}')"
    else:
        prefix_mode = "text_commands=disabled(slash-only)"
    logger.info(f"Logged in as {bot.user.name}. {prefix_mode}, mode: {shard_info}, allowed_guild={ALLOWED_GUILD_ID}")
    for guild in list(bot.guilds):
        await _leave_disallowed_guild(guild, "startup guild restriction")
    if not _prefix_proxy_registered:
        added = _register_prefix_command_proxies()
        _prefix_proxy_registered = True
        logger.info(f"Prefix command proxies prepared: +{added}")
    if ALLOWED_GUILD_ID and not _slash_synced:
        guild_obj = discord.Object(id=ALLOWED_GUILD_ID)
        try:
            bot.tree.copy_global_to(guild=guild_obj)
            synced = await bot.tree.sync(guild=guild_obj)
            _slash_synced = True
            logger.info(f"Guild-only slash commands synced for {ALLOWED_GUILD_ID}: {len(synced)}")
        except Exception as e:  # noqa: BLE001
            logger.error(f"Guild-only slash sync failed for {ALLOWED_GUILD_ID}: {e}")
    if ALLOWED_GUILD_ID and not _global_cleared:
        try:
            bot.tree.clear_commands(guild=None)
            await bot.tree.sync()
            _global_cleared = True
            logger.info("Global slash commands cleared")
        except Exception as e:  # noqa: BLE001
            logger.error(f"Global slash clear failed: {e}")
    if not ALLOWED_GUILD_ID and SYNC_GLOBAL_COMMANDS and not _slash_synced:
        try:
            synced = await bot.tree.sync()
            _slash_synced = True
            logger.info(f"Global slash commands synced: {len(synced)}")
        except Exception as e:  # noqa: BLE001
            logger.error(f"Global slash sync failed: {e}")
    if SYNC_GUILD_SHADOW and not _guild_shadow_synced:
        success = 0
        for guild in bot.guilds:
            try:
                guild_obj = discord.Object(id=guild.id)
                bot.tree.copy_global_to(guild=guild_obj)
                await bot.tree.sync(guild=guild_obj)
                success += 1
            except Exception as e:  # noqa: BLE001
                logger.error(f"Guild slash sync failed for {guild.id}: {e}")
        _guild_shadow_synced = True
        logger.info(f"Guild shadow sync complete: {success}/{len(bot.guilds)} guild(s)")
    if not SYNC_GUILD_SHADOW and not _guild_shadow_cleared:
        cleared = 0
        for guild in bot.guilds:
            if _is_allowed_guild_id(guild.id):
                continue
            try:
                guild_obj = discord.Object(id=guild.id)
                bot.tree.clear_commands(guild=guild_obj)
                await bot.tree.sync(guild=guild_obj)
                cleared += 1
            except Exception as e:  # noqa: BLE001
                logger.error(f"Guild shadow clear failed for {guild.id}: {e}")
        _guild_shadow_cleared = True
        logger.info(f"Guild shadow commands cleared: {cleared}/{len(bot.guilds)} guild(s)")


@bot.event
async def on_guild_join(guild: discord.Guild):
    await _leave_disallowed_guild(guild, "joined unauthorized guild")


@bot.event
async def on_message(message: discord.Message):
    # Enforce slash-only mode: never process text commands unless explicitly enabled.
    if message.author.bot:
        return
    if message.guild and not _is_allowed_guild_id(message.guild.id):
        return
    if not ENABLE_TEXT_COMMANDS:
        return
    await bot.process_commands(message)


@bot.before_invoke
async def enforce_guild_plan(ctx: commands.Context):
    if not ctx.guild or not ctx.command:
        return
    if not _is_allowed_guild_id(ctx.guild.id):
        raise commands.CheckFailure("이 봇은 지정된 SIGN 서버에서만 사용할 수 있습니다.")


@bot.event
async def on_command_error(ctx: commands.Context, error: Exception):
    if isinstance(error, commands.CheckFailure):
        await ctx.send(str(error))
        return
    if isinstance(error, commands.CommandNotFound):
        return
    logger.error(f"Command error in {getattr(ctx.command, 'qualified_name', 'unknown')}: {error}")


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: discord.app_commands.AppCommandError):
    command_name = interaction.command.qualified_name if interaction.command else "unknown"
    logger.exception(f"App command error in {command_name}: {error}")
    message = "명령어 처리 중 오류가 발생했습니다."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except Exception as send_error:  # noqa: BLE001
        logger.error(f"Failed to send app command error response: {send_error}")


async def main():
    try:
        global _lock_handle
        _lock_handle = _acquire_single_instance_lock()
        logger.info("Starting bot...")
        await bot.load_extension("cogs.cog_manager")
        logger.info("Loaded cogs.")
        await bot.start(DISCORD_TOKEN)
    except commands.ExtensionError as e:
        logger.error(f"Failed to load extension: {e}")
    except Exception as e:  # noqa: BLE001 - top-level guard for the runner
        logger.error(f"Bot crashed: {e}")
        raise


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except RuntimeError as e:
        logger.error(str(e))
        sys.exit(1)
