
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


# =========================
# الإعدادات الأساسية
# =========================

TOKEN = os.getenv("DISCORD_TOKEN")
DEFAULT_CHANNEL_ID = 1584829977033969685

if not TOKEN:
    raise RuntimeError(
        "DISCORD_TOKEN environment variable is missing!"
    )

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger("VRX")


# =========================
# Render Health Server
# =========================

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

    threading.Thread(
        target=server.serve_forever,
        daemon=True
    ).start()

    logger.info("Health server running on port %s", port)


# =========================
# Discord Intents
# =========================

intents = discord.Intents.default()

intents.message_content = True
intents.members = True
intents.voice_states = True


# =========================
# Bot Class
# =========================

class VRXBot(commands.Bot):

    async def setup_hook(self):

        # تحميل إعدادات قاعدة البيانات
        await settings.load()

        # تحميل أنظمة البوت
        await self.load_extension("cogs.logs")
        await self.load_extension("cogs.general")

        # لا تحمّل cogs.voice لأنه يحتوي
        # على أوامر صوت مكررة موجودة هنا.

        synced = await self.tree.sync()

        logger.info(
            "Synced %s slash commands",
            len(synced)
        )


bot = VRXBot(
    command_prefix="!",
    intents=intents
)


# =========================
# Voice Connection System
# =========================

locks = collections.defaultdict(asyncio.Lock)
misses = collections.Counter()


def target_id(guild):

    value = settings.get(f"voice:{guild.id}")

    if value is None:
        return (
            DEFAULT_CHANNEL_ID
            if guild.get_channel(DEFAULT_CHANNEL_ID)
            else None
        )

    return value or None


async def ensure_voice(guild, force=False):

    async with locks[guild.id]:

        try:
            channel = guild.get_channel(
                target_id(guild) or 0
            )

            vc = guild.voice_client

            if not isinstance(channel, discord.VoiceChannel):
                return False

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
                logger.error(
                    "Could not find bot member in %s",
                    guild.name
                )
                return False

            perms = channel.permissions_for(me)

            if not (perms.view_channel and perms.connect):

                logger.error(
                    "Missing voice permissions in %s",
                    guild.name
                )

                return False

            await channel.connect(
                timeout=30,
                reconnect=True,
                self_deaf=True
            )

            logger.info(
                "Connected to %s",
                channel.name
            )

            misses[guild.id] = 0

            return True

        except Exception:

            logger.exception(
                "Voice error in %s",
                guild.name
            )

            return False


# =========================
# Voice Watchdog
# =========================

@tasks.loop(seconds=30)
async def voice_watchdog():

    await asyncio.gather(
        *(
            ensure_voice(guild)
            for guild in bot.guilds
        )
    )


@voice_watchdog.before_loop
async def before_voice_watchdog():

    await bot.wait_until_ready()


# =========================
# Voice Commands
# =========================

@bot.tree.command(
    name="voice-set",
    description="اختر الروم الصوتي للبوت"
)
@app_commands.describe(
    channel="اختر رومًا صوتيًا"
)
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

    ok = await ensure_voice(
        interaction.guild,
        force=True
    )

    message = (
        f"دخلت {channel.mention} ✅"
        if ok
        else (
            "لم أستطع الدخول. تحقق من صلاحيات "
            "View Channel و Connect."
        )
    )

    if not saved:
        message += (
            "\n⚠️ الحفظ مؤقت بسبب مشكلة قاعدة البيانات."
        )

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
async def voice_leave(
    interaction: discord.Interaction
):

    await interaction.response.defer(ephemeral=True)

    await settings.put(
        f"voice:{interaction.guild.id}",
        0
    )

    async with locks[interaction.guild.id]:

        if interaction.guild.voice_client:
            await interaction.guild.voice_client.disconnect(
                force=True
            )

    await interaction.followup.send(
        "خرجت من الروم الصوتي.",
        ephemeral=True
    )


@bot.tree.command(
    name="voice-status",
    description="عرض حالة اتصال البوت"
)
@app_commands.guild_only()
async def voice_status(
    interaction: discord.Interaction
):

    vc = interaction.guild.voice_client

    if vc and vc.is_connected():

        message = (
            f"متصل في {vc.channel.mention} ✅"
        )

    else:

        message = "غير متصل حاليًا."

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
async def voice_reconnect(
    interaction: discord.Interaction
):

    await interaction.response.defer(ephemeral=True)

    ok = await ensure_voice(
        interaction.guild,
        force=True
    )

    await interaction.followup.send(
        "تم الاتصال بنجاح ✅"
        if ok
        else "فشل الاتصال ❌",
        ephemeral=True
    )


# =========================
# Bot Ready
# =========================

@bot.event
async def on_ready():

    logger.info(
        "Logged in as %s in %s servers",
        bot.user,
        len(bot.guilds)
    )

    if not voice_watchdog.is_running():
        voice_watchdog.start()


# =========================
# Start Bot
# =========================

async def main():

    start_keep_alive()

    async with bot:
        await bot.start(
            TOKEN,
            reconnect=True
        )


if __name__ == "__main__":

    asyncio.run(main())





