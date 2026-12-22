
import os
import asyncio
import logging
import threading

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord.ext import commands, tasks


# =====================================
# CONFIGURATION
# =====================================

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID = 1584829977033969685

WATCHDOG_INTERVAL = 30
CONNECT_TIMEOUT = 30

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing!")


# =====================================
# LOGGING
# =====================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger("DiscordVoiceBot")


# =====================================
# HTTP HEALTH SERVER
# =====================================

class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "text/plain; charset=utf-8"
        )
        self.end_headers()
        self.wfile.write(b"Bot is alive")

    def log_message(self, format, *args):
        pass


def start_keep_alive():
    port = int(os.environ.get("PORT", 10000))

    server = ThreadingHTTPServer(
        ("0.0.0.0", port),
        HealthHandler
    )

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True
    )

    thread.start()

    logger.info("HTTP health server running on port %s", port)


# =====================================
# DISCORD BOT
# =====================================

intents = discord.Intents.default()

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)

# Prevent simultaneous voice connections
voice_lock = asyncio.Lock()


# =====================================
# VOICE CLIENT CLEANUP
# =====================================

async def cleanup_voice(guild):

    voice_client = guild.voice_client

    if voice_client is None:
        return

    logger.warning("Cleaning up old voice connection...")

    try:
        await voice_client.disconnect(force=True)

    except Exception as error:
        logger.warning(
            "Voice disconnect failed: %s",
            error
        )

        try:
            voice_client.cleanup()
        except Exception as cleanup_error:
            logger.error(
                "Voice cleanup failed: %s",
                cleanup_error
            )


# =====================================
# CONNECT / RECONNECT
# =====================================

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

            # Already connected
            if voice_client and voice_client.is_connected():

                # Make sure we are in the correct channel
                if voice_client.channel.id == CHANNEL_ID:
                    return

                logger.warning(
                    "Bot is in the wrong channel. Moving..."
                )

                try:
                    await voice_client.move_to(
                        channel,
                        timeout=CONNECT_TIMEOUT
                    )

                    logger.info("Moved to the correct voice channel.")
                    return

                except Exception as error:
                    logger.warning(
                        "Move failed: %s",
                        error
                    )

                    await cleanup_voice(guild)

            # Remove stale connection
            elif voice_client is not None:

                logger.warning(
                    "Detected disconnected/stale VoiceClient."
                )

                await cleanup_voice(guild)

            # Check permissions
            permissions = channel.permissions_for(guild.me)

            if not permissions.view_channel:
                logger.error("Missing View Channel permission.")
                return

            if not permissions.connect:
                logger.error("Missing Connect permission.")
                return

            # Connect
            logger.info(
                "Connecting to voice channel: %s",
                channel.name
            )

            await channel.connect(
                timeout=CONNECT_TIMEOUT,
                reconnect=True,
                self_deaf=True
            )

            logger.info(
                "Successfully connected to: %s",
                channel.name
            )

        except discord.NotFound:
            logger.error("Voice channel not found.")

        except discord.Forbidden:
            logger.error(
                "Discord permission denied. Check channel permissions."
            )

        except discord.ClientException as error:
            logger.error(
                "Discord client connection error: %s",
                error
            )

        except asyncio.TimeoutError:
            logger.error("Voice connection timed out.")

        except discord.HTTPException as error:
            logger.error(
                "Discord HTTP error: %s",
                error
            )

        except Exception:
            logger.exception(
                "Unexpected voice connection error."
            )


# =====================================
# AUTOMATIC WATCHDOG
# =====================================

@tasks.loop(seconds=WATCHDOG_INTERVAL)
async def voice_watchdog():

    logger.info("Running voice connection watchdog...")

    await ensure_voice_connection()


@voice_watchdog.before_loop
async def before_watchdog():

    await bot.wait_until_ready()


# =====================================
# BOT EVENTS
# =====================================

@bot.event
async def on_ready():

    logger.info(
        "Logged in as %s (%s)",
        bot.user,
        bot.user.id
    )

    if not voice_watchdog.is_running():
        voice_watchdog.start()

    # Check connection immediately
    await ensure_voice_connection()


@bot.event
async def on_disconnect():

    logger.warning(
        "Discord Gateway disconnected. Waiting for reconnection..."
    )


@bot.event
async def on_resumed():

    logger.info("Discord Gateway session resumed.")

    await ensure_voice_connection()


# =====================================
# START
# =====================================

async def main():

    start_keep_alive()

    async with bot:
        await bot.start(TOKEN, reconnect=True)


if __name__ == "__main__":
    asyncio.run(main())


