
import asyncio
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord import app_commands
from discord.ext import commands, tasks

import settings


# =========================================
# CONFIGURATION
# =========================================

TOKEN = os.getenv("DISCORD_TOKEN")

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

log = logging.getLogger("VRX")


# =========================================
# RENDER HEALTH SERVER
# =========================================

class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"VRX System Online")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_):
        pass


def start_health_server():
    port = int(os.getenv("PORT", "10000"))

    server = ThreadingHTTPServer(
        ("0.0.0.0", port),
        HealthHandler
    )

    threading.Thread(
        target=server.serve_forever,
        daemon=True
    ).start()

    log.info("Health server started on port %s", port)


# =========================================
# INTENTS
# =========================================

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
intents.voice_states = True


# =========================================
# BOT
# =========================================

class VRXBot(commands.Bot):

    async def setup_hook(self):

        log.info("Loading settings...")
        await settings.load()

        extensions = [
            "cogs.general",
            "cogs.logs",
            "cogs.moderation",
        ]

        for extension in extensions:
            await self.load_extension(extension)
            log.info("Loaded extension: %s", extension)

        # Global commands for all servers.
        synced = await self.tree.sync()

        log.info(
            "Synced %s GLOBAL commands",
            len(synced)
        )


bot = VRXBot(
    command_prefix="!",
    intents=intents
)


# =========================================
# VOICE LOCKS
# =========================================

voice_locks = {}


def get_voice_lock(guild_id):

    if guild_id not in voice_locks:
        voice_locks[guild_id] = asyncio.Lock()

    return voice_locks[guild_id]


# =========================================
# SERVER SETTINGS
# =========================================

def target_channel_id(guild):

    saved = settings.get(f"voice:{guild.id}")

    if saved is None:
        return None

    saved = int(saved)

    if saved <= 0:
        return None

    return saved


# =========================================
# CHANNEL RESOLUTION
# =========================================

async def resolve_voice_channel(guild, channel_id):

    channel = guild.get_channel(channel_id)

    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)

        except discord.NotFound:
            log.error("Channel not found: %s", channel_id)
            return None

        except discord.Forbidden:
            log.error("Cannot access channel: %s", channel_id)
            return None

        except discord.HTTPException:
            log.exception("Channel fetch failed")
            return None

    if not isinstance(channel, discord.VoiceChannel):
        log.error(
            "Channel %s is not a normal voice channel",
            channel_id
        )
        return None

    if channel.guild.id != guild.id:
        return None

    return channel


# =========================================
# CONNECT TO VOICE
# =========================================

async def ensure_voice(guild):

    async with get_voice_lock(guild.id):

        channel_id = target_channel_id(guild)

        if not channel_id:
            return False

        channel = await resolve_voice_channel(
            guild,
            channel_id
        )

        if channel is None:
            return False

        me = guild.me

        if me is None:
            return False

        permissions = channel.permissions_for(me)

        if not permissions.view_channel:
            log.error("Missing View Channel permission")
            return False

        if not permissions.connect:
            log.error("Missing Connect permission")
            return False

        voice = guild.voice_client

        try:

            if voice and voice.is_connected():

                if voice.channel.id != channel.id:
                    await voice.move_to(channel)

                return True

            if voice:
                await voice.disconnect(force=True)

            await channel.connect(
                timeout=30,
                reconnect=True,
                self_deaf=True
            )

            log.info(
                "Connected to %s in guild %s",
                channel.name,
                guild.id
            )

            return True

        except Exception:
            log.exception(
                "Voice connection failed in guild %s",
                guild.id
            )
            return False


# =========================================
# VOICE WATCHDOG
# =========================================

@tasks.loop(seconds=45)
async def voice_watchdog():

    for guild in bot.guilds:

        try:
            if target_channel_id(guild):
                await ensure_voice(guild)

        except Exception:
            log.exception(
                "Watchdog error in guild %s",
                guild.id
            )


@voice_watchdog.before_loop
async def before_voice_watchdog():
    await bot.wait_until_ready()


# =========================================
# VOICE SET
# =========================================

@bot.tree.command(
    name="voice-set",
    description="Set the bot voice channel"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.describe(
    channel="Select a voice channel"
)
async def voice_set(
    interaction: discord.Interaction,
    channel: discord.VoiceChannel
):

    # Acknowledge immediately to prevent interaction timeout.
    await interaction.response.defer(ephemeral=True)

    guild = interaction.guild

    if guild is None:
        return await interaction.followup.send(
            "هذا الأمر يعمل داخل السيرفر فقط.",
            ephemeral=True
        )

    if channel.guild.id != guild.id:
        return await interaction.followup.send(
            "اختر قناة من نفس السيرفر.",
            ephemeral=True
        )

    me = guild.me

    if me is None:
        return await interaction.followup.send(
            "تعذر العثور على البوت داخل السيرفر.",
            ephemeral=True
        )

    permissions = channel.permissions_for(me)

    if not permissions.view_channel or not permissions.connect:
        return await interaction.followup.send(
            "البوت يحتاج View Channel و Connect.",
            ephemeral=True
        )

    saved = await settings.put(
        f"voice:{guild.id}",
        channel.id
    )

    if not saved:
        return await interaction.followup.send(
            "فشل حفظ الإعدادات في PostgreSQL. راجع DATABASE_URL.",
            ephemeral=True
        )

    connected = await ensure_voice(guild)

    if connected:
        message = f"تم حفظ القناة والاتصال بها: {channel.mention}"
    else:
        message = (
            f"تم حفظ القناة: {channel.mention}\n"
            "لكن فشل الاتصال الصوتي. راجع سجل Render."
        )

    await interaction.followup.send(
        message,
        ephemeral=True
    )


# =========================================
# VOICE STATUS
# =========================================

@bot.tree.command(
    name="voice-status",
    description="Show voice connection status"
)
@app_commands.guild_only()
async def voice_status(interaction: discord.Interaction):

    guild = interaction.guild
    voice = guild.voice_client

    if voice and voice.is_connected():

        message = (
            f"البوت متصل في {voice.channel.mention}."
        )

    elif target_channel_id(guild):

        message = (
            "البوت غير متصل، لكن توجد قناة محفوظة. "
            "استخدم /voice-reconnect."
        )

    else:

        message = (
            "لا توجد قناة محفوظة. استخدم /voice-set."
        )

    await interaction.response.send_message(
        message,
        ephemeral=True
    )


# =========================================
# VOICE RECONNECT
# =========================================

@bot.tree.command(
    name="voice-reconnect",
    description="Reconnect to the configured voice channel"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_reconnect(interaction: discord.Interaction):

    await interaction.response.defer(ephemeral=True)

    connected = await ensure_voice(interaction.guild)

    await interaction.followup.send(
        "تم الاتصال بنجاح."
        if connected
        else "فشل الاتصال. تحقق من إعداد القناة وصلاحيات البوت.",
        ephemeral=True
    )


# =========================================
# VOICE LEAVE
# =========================================

@bot.tree.command(
    name="voice-leave",
    description="Disconnect and disable automatic voice connection"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_leave(interaction: discord.Interaction):

    await interaction.response.defer(ephemeral=True)

    guild = interaction.guild

    async with get_voice_lock(guild.id):

        saved = await settings.put(
            f"voice:{guild.id}",
            0
        )

        voice = guild.voice_client

        if voice:
            await voice.disconnect(force=True)

    if saved:
        message = "غادر البوت الروم وتم إيقاف الاتصال التلقائي."
    else:
        message = "غادر البوت، لكن لم يتم حفظ الإعداد في قاعدة البيانات."

    await interaction.followup.send(
        message,
        ephemeral=True
    )


# =========================================
# EVENTS
# =========================================

@bot.event
async def on_ready():

    log.info("VRX online as %s", bot.user)
    log.info("Connected to %s servers", len(bot.guilds))

    if not voice_watchdog.is_running():
        voice_watchdog.start()


@bot.event
async def on_guild_join(guild):

    log.info(
        "Joined server %s (%s)",
        guild.name,
        guild.id
    )


@bot.event
async def on_guild_remove(guild):

    log.info(
        "Left server %s (%s)",
        guild.name,
        guild.id
    )


# =========================================
# ERROR HANDLER
# =========================================

@bot.tree.error
async def on_app_command_error(interaction, error):

    log.error(
        "Application command error",
        exc_info=(type(error), error, error.__traceback__)
    )

    if isinstance(error, app_commands.MissingPermissions):
        message = "ليس لديك الصلاحيات المطلوبة."

    elif isinstance(error, app_commands.BotMissingPermissions):
        message = "البوت لا يملك الصلاحيات المطلوبة."

    elif isinstance(error, app_commands.TransformerError):
        message = (
            "تعذر تحويل القناة. "
            "حدّث Discord ثم اختر رومًا صوتيًا عاديًا."
        )

    else:
        message = "حدث خطأ داخلي. راجع Render Logs."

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
        log.exception("Failed to send error response")


# =========================================
# START
# =========================================

async def main():

    start_health_server()

    async with bot:
        await bot.start(
            TOKEN,
            reconnect=True
        )


if __name__ == "__main__":
    asyncio.run(main())









