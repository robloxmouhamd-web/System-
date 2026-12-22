import asyncio
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord.ext import commands, tasks

# ==========================================
# CONFIGURATION
# ==========================================

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID = 1584829977033969685
GUILD_ID = os.getenv("GUILD_ID")  # اختياري: حط ID السيرفر لو تبي مزامنة فورية

WATCHDOG_INTERVAL = 30
CONNECT_TIMEOUT = 30

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing!")

# ==========================================
# LOGGING
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger("DiscordVoiceBot")

# ==========================================
# HTTP HEALTH SERVER
# ==========================================


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Bot is alive")

    def log_message(self, format, *args):
        pass


def start_keep_alive():
    port = int(os.environ.get("PORT", 10000))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info("HTTP health server running on port %s", port)


# ==========================================
# DISCORD BOT
# ==========================================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents,
)

voice_lock = asyncio.Lock()
_commands_synced = False

# ==========================================
# VOICE CLIENT CLEANUP
# ==========================================


async def cleanup_voice(guild: discord.Guild):
    voice_client = guild.voice_client
    if voice_client is None:
        return

    logger.warning("Cleaning up old voice connection...")
    try:
        await voice_client.disconnect(force=True)
    except Exception as error:
        logger.warning("Voice disconnect failed: %s", error)
        try:
            voice_client.cleanup()
        except Exception as cleanup_error:
            logger.error("Voice cleanup failed: %s", cleanup_error)


# ==========================================
# CONNECT / RECONNECT
# ==========================================


async def ensure_voice_connection():
    async with voice_lock:
        try:
            channel = bot.get_channel(CHANNEL_ID)
            if channel is None:
                channel = await bot.fetch_channel(CHANNEL_ID)

            if not isinstance(channel, discord.VoiceChannel):
                logger.error("Configured channel is not a voice channel.")
                return

            guild = channel.guild
            voice_client = guild.voice_client

            if voice_client and voice_client.is_connected():
                if voice_client.channel and voice_client.channel.id == CHANNEL_ID:
                    return

                logger.warning("Bot is in the wrong channel. Moving...")
                try:
                    await voice_client.move_to(channel)
                    logger.info("Moved to the correct voice channel.")
                    return
                except Exception as error:
                    logger.warning("Move failed: %s", error)
                    await cleanup_voice(guild)

            elif voice_client is not None:
                logger.warning("Detected disconnected/stale VoiceClient.")
                await cleanup_voice(guild)

            me = guild.me
            if me is None:
                logger.warning("Bot member not available in guild yet.")
                return

            permissions = channel.permissions_for(me)
            if not permissions.view_channel:
                logger.error("Missing View Channel permission.")
                return

            if not permissions.connect:
                logger.error("Missing Connect permission.")
                return

            logger.info("Connecting to voice channel: %s", channel.name)
            await asyncio.wait_for(
                channel.connect(reconnect=True, self_deaf=True),
                timeout=CONNECT_TIMEOUT,
            )
            logger.info("Successfully connected to: %s", channel.name)

        except discord.NotFound:
            logger.error("Voice channel not found.")
        except discord.Forbidden:
            logger.error("Discord permission denied. Check channel permissions.")
        except discord.ClientException as error:
            logger.error("Discord client connection error: %s", error)
        except asyncio.TimeoutError:
            logger.error("Voice connection timed out.")
        except discord.HTTPException as error:
            logger.error("Discord HTTP error: %s", error)
        except Exception:
            logger.exception("Unexpected voice connection error.")


# ==========================================
# AUTOMATIC WATCHDOG
# ==========================================


@tasks.loop(seconds=WATCHDOG_INTERVAL)
async def voice_watchdog():
    logger.info("Running voice connection watchdog...")
    await ensure_voice_connection()


@voice_watchdog.before_loop
async def before_watchdog():
    await bot.wait_until_ready()


# ==========================================
# SLASH COMMANDS
# ==========================================


@bot.tree.command(name="voice-status", description="Show bot voice connection status")
async def voice_status(interaction: discord.Interaction):
    guild = interaction.guild
    vc = guild.voice_client if guild else None

    if vc and vc.is_connected() and vc.channel:
        await interaction.response.send_message(
            f"Connected to **{vc.channel.name}**."
        )
    else:
        await interaction.response.send_message("Not connected to a voice channel.")


# ==========================================
# BOT EVENTS
# ==========================================


@bot.event
async def on_ready():
    global _commands_synced
    logger.info("Logged in as %s (%s)", bot.user, bot.user.id)

    if not _commands_synced:
        try:
            if GUILD_ID:
                guild_obj = discord.Object(id=int(GUILD_ID))
                bot.tree.copy_global_to(guild=guild_obj)
                synced = await bot.tree.sync(guild=guild_obj)
                logger.info("Synced %d slash commands to guild %s.", len(synced), GUILD_ID)
            else:
                synced = await bot.tree.sync()
                logger.info("Synced %d global slash commands.", len(synced))
            _commands_synced = True
        except Exception as error:
            logger.error("Failed to sync slash commands: %s", error)

    if not voice_watchdog.is_running():
        voice_watchdog.start()

    await ensure_voice_connection()


@bot.event
async def on_disconnect():
    logger.warning("Discord Gateway disconnected. Waiting for reconnection...")


@bot.event
async def on_resumed():
    logger.info("Discord Gateway session resumed.")
    await ensure_voice_connection()


# ==========================================
# START
# ==========================================


async def main():
    start_keep_alive()
    async with bot:
        await bot.start(TOKEN, reconnect=True)


if __name__ == "__main__":
    asyncio.run(main())


