
import asyncio
import collections
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord import app_commands
from discord.ext import commands, tasks

import settings


# =====================================
# VRX SYSTEM - CONFIGURATION
# =====================================

TOKEN = os.getenv("DISCORD_TOKEN")
DEFAULT_CHANNEL_ID = 1584829977033969685

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing in Render Environment")


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

logger = logging.getLogger("VRX")


# =====================================
# RENDER HEALTH SERVER
# =====================================

class HealthHandler(BaseHTTPRequestHandler):

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()

    def do_GET(self):
        self.do_HEAD()
        self.wfile.write(b"VRX Bot is alive")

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

    logger.info("Render health server started on port %s", port)


# =====================================
# DISCORD INTENTS
# =====================================

intents = discord.Intents.default()

intents.message_content = True
intents.members = True
intents.voice_states = True


# =====================================
# BOT CLASS
# =====================================

class VRXBot(commands.Bot):

    async def setup_hook(self):

        logger.info("Loading database settings...")

        await settings.load()

        logger.info("Loading extensions...")

        extensions = [
            "cogs.logs",
            "cogs.general",
            "cogs.moderation",
        ]

        for extension in extensions:

            try:
                await self.load_extension(extension)
                logger.info("Loaded: %s", extension)

            except Exception:

                logger.exception(
                    "Failed to load extension: %s",
                    extension
                )

                raise

        synced = await self.tree.sync()

        logger.info(
            "Successfully synced %s application commands",
            len(synced)
        )


bot = VRXBot(
    command_prefix="!",
    intents=intents
)


# =====================================
# VOICE CONNECTION SYSTEM
# =====================================

locks = collections.defaultdict(asyncio.Lock)
misses = collections.Counter()


def target_id(guild):

    value = settings.get(f"voice:{guild.id}")

    if value is None:

        channel = guild.get_channel(DEFAULT_CHANNEL_ID)

        return channel.id if channel else None

    return value or None


async def ensure_voice(guild, force=False):

    async with locks[guild.id]:

        try:

            channel_id = target_id(guild)

            if not channel_id:
                return False

            channel = guild.get_channel(channel_id)

            if not isinstance(channel, discord.VoiceChannel):
                logger.warning("Configured voice channel not found")
                return False

            vc = guild.voice_client

            if vc and vc.is_connected():

                misses[guild.id] = 0

                if vc.channel.id != channel.id:
                    await vc.move_to(channel)

                return True

            if vc and not force:

                misses[guild.id] += 1

                if misses[guild.id] < 2:
                    return False

            if vc:

                await vc.disconnect(force=True)

            me = guild.me

            if me is None:
                return False

            permissions = channel.permissions_for(me)

            if not permissions.view_channel or not permissions.connect:

                logger.error(
                    "Missing voice permissions in %s",
                    channel.name
                )

                return False

            await channel.connect(
                timeout=30,
                reconnect=True,
                self_deaf=True
            )

            logger.info(
                "Connected to voice channel: %s",
                channel.name
            )

            misses[guild.id] = 0

            return True

        except Exception:

            logger.exception(
                "Voice connection failed in guild %s",
                guild.id
            )

            return False


# =====================================
# VOICE WATCHDOG
# =====================================

@tasks.loop(seconds=30)
async def voice_watchdog():

    await asyncio.gather(
        *[
            ensure_voice(guild)
            for guild in bot.guilds
        ]
    )


@voice_watchdog.before_loop
async def before_voice_watchdog():

    await bot.wait_until_ready()


# =====================================
# VOICE COMMANDS
# =====================================

@bot.tree.command(
    name="voice-set",
    description="اختر الروم الصوتي للبوت"
)
@app_commands.describe(channel="اختر رومًا صوتيًا")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_set(
    interaction: discord.Interaction,
    channel: discord.VoiceChannel
):

    await interaction.response.defer(ephemeral=True)

    saved = await settings.put(
        f"voice:{interaction.guild.id}",
        channel.id
    )

    connected = await ensure_voice(
        interaction.guild,
        force=True
    )

    if connected:

        message = f"تم الاتصال بـ {channel.mention} بنجاح."

    else:

        message = (
            "تعذر الاتصال بالقناة. تحقق من صلاحيات "
            "View Channel و Connect."
        )

    if not saved:

        message += "\nتنبيه: لم يتم تأكيد حفظ الإعداد في قاعدة البيانات."

    await interaction.followup.send(
        message,
        ephemeral=True
    )


@bot.tree.command(
    name="voice-leave",
    description="إخراج البوت من الروم الصوتي"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_leave(interaction: discord.Interaction):

    await interaction.response.defer(ephemeral=True)

    await settings.put(
        f"voice:{interaction.guild.id}",
        0
    )

    async with locks[interaction.guild.id]:

        vc = interaction.guild.voice_client

        if vc:

            await vc.disconnect(force=True)

    await interaction.followup.send(
        "غادرت الروم الصوتي.",
        ephemeral=True
    )


@bot.tree.command(
    name="voice-status",
    description="عرض حالة اتصال البوت"
)
@app_commands.guild_only()
async def voice_status(interaction: discord.Interaction):

    vc = interaction.guild.voice_client

    if vc and vc.is_connected():

        message = f"متصل في {vc.channel.mention}"

    else:

        message = "البوت غير متصل بالصوت حاليًا."

    await interaction.response.send_message(
        message,
        ephemeral=True
    )


@bot.tree.command(
    name="voice-reconnect",
    description="إعادة اتصال البوت بالصوت"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_reconnect(interaction: discord.Interaction):

    await interaction.response.defer(ephemeral=True)

    connected = await ensure_voice(
        interaction.guild,
        force=True
    )

    await interaction.followup.send(
        "تم الاتصال بنجاح."
        if connected
        else "فشل الاتصال. تحقق من إعدادات الصوت.",
        ephemeral=True
    )


# =====================================
# BOT READY
# =====================================

@bot.event
async def on_ready():

    logger.info(
        "VRX System online: %s",
        bot.user
    )

    logger.info(
        "Connected to %s servers",
        len(bot.guilds)
    )

    if not voice_watchdog.is_running():

        voice_watchdog.start()


# =====================================
# APPLICATION COMMAND ERROR HANDLER
# =====================================

@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError
):

    logger.error(
        "Application command error: %s",
        error,
        exc_info=error
    )

    if isinstance(
        error,
        app_commands.MissingPermissions
    ):

        message = "ليس لديك الصلاحيات اللازمة لهذا الأمر."

    elif isinstance(
        error,
        app_commands.BotMissingPermissions
    ):

        message = "البوت لا يملك الصلاحيات اللازمة."

    else:

        message = "حدث خطأ أثناء تنفيذ الأمر. راجع سجل Render."

    try:

        if interaction.response.is_done():

            await interaction.followup.send(
                message,
                ephemeral=True
            )

        else:

            await interaction.response.send_message(
                message,
                ephemeral=True
            )

    except discord.HTTPException:

        logger.exception("Could not send command error response")


# =====================================
# START
# =====================================

async def main():

    start_keep_alive()

    async with bot:

        await bot.start(
            TOKEN,
            reconnect=True
        )


if __name__ == "__main__":

    asyncio.run(main())






