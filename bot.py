
import asyncio
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord import app_commands
from discord.ext import commands, tasks

import settings


# =========================
# CONFIGURATION
# =========================

TOKEN = os.getenv("DISCORD_TOKEN")

PRIMARY_GUILD_ID = 1558793725768110160
DEFAULT_CHANNEL_ID = 1584829977033969685

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

log = logging.getLogger("VRX")


# =========================
# RENDER HEALTH SERVER
# =========================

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
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)

    threading.Thread(
        target=server.serve_forever,
        daemon=True
    ).start()

    log.info("Health server started on port %s", port)


# =========================
# BOT
# =========================

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
intents.voice_states = True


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
            try:
                await self.load_extension(extension)
                log.info("Loaded extension: %s", extension)
            except Exception:
                log.exception("Could not load %s", extension)
                raise

        synced = await self.tree.sync()
        log.info("Synced %s commands", len(synced))


bot = VRXBot(
    command_prefix="!",
    intents=intents
)


# =========================
# VOICE SYSTEM
# =========================

voice_locks = {}


def get_voice_lock(guild_id):
    if guild_id not in voice_locks:
        voice_locks[guild_id] = asyncio.Lock()
    return voice_locks[guild_id]


def target_channel_id(guild):
    saved = settings.get(f"voice:{guild.id}")

    if saved:
        return int(saved)

    # Default channel applies only to the primary server.
    if guild.id == PRIMARY_GUILD_ID:
        return DEFAULT_CHANNEL_ID

    return None


async def resolve_voice_channel(guild, channel_id):
    channel = guild.get_channel(channel_id)

    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)
        except discord.NotFound:
            log.error("Voice channel %s does not exist", channel_id)
            return None
        except discord.Forbidden:
            log.error("Cannot access voice channel %s", channel_id)
            return None
        except discord.HTTPException:
            log.exception("Could not fetch voice channel")
            return None

    if not isinstance(channel, discord.VoiceChannel):
        log.error("Configured channel is not a normal voice channel")
        return None

    return channel


async def ensure_voice(guild, force=False):
    async with get_voice_lock(guild.id):
        channel_id = target_channel_id(guild)

        if not channel_id:
            return False

        channel = await resolve_voice_channel(guild, channel_id)

        if channel is None:
            return False

        me = guild.me

        if me is None:
            return False

        permissions = channel.permissions_for(me)

        if not permissions.view_channel or not permissions.connect:
            log.error("Missing View Channel or Connect permission")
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

        except discord.Forbidden:
            log.exception("Discord denied voice connection")
            return False
        except discord.HTTPException:
            log.exception("Discord voice connection failed")
            return False
        except Exception:
            log.exception("Unexpected voice error")
            return False


# =========================
# VOICE WATCHDOG
# =========================

@tasks.loop(seconds=45)
async def voice_watchdog():
    for guild in bot.guilds:
        if target_channel_id(guild):
            await ensure_voice(guild)


@voice_watchdog.before_loop
async def before_voice_watchdog():
    await bot.wait_until_ready()


# =========================
# VOICE COMMANDS
# =========================

@bot.tree.command(
    name="voice-set",
    description="Set the bot voice channel"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.describe(channel="Choose a normal voice channel")
async def voice_set(
    interaction: discord.Interaction,
    channel: discord.VoiceChannel
):
    await interaction.response.defer(ephemeral=True)

    if interaction.guild is None:
        return

    if channel.guild.id != interaction.guild.id:
        return await interaction.followup.send(
            "القناة يجب أن تكون من نفس السيرفر.",
            ephemeral=True
        )

    saved = await settings.put(
        f"voice:{interaction.guild.id}",
        channel.id
    )

    connected = await ensure_voice(
        interaction.guild,
        force=True
    )

    if connected:
        message = f"تم الاتصال بـ {channel.mention}."
    else:
        message = (
            "تم اختيار القناة، لكن الاتصال لم ينجح. "
            "تحقق من صلاحيات View Channel و Connect."
        )

    if not saved:
        message += (
            "\nتنبيه: الإعداد محفوظ مؤقتًا فقط، "
            "ولم يتم تأكيد حفظه في PostgreSQL."
        )

    await interaction.followup.send(
        message,
        ephemeral=True
    )


@bot.tree.command(
    name="voice-leave",
    description="Disconnect the bot from voice"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_leave(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)

    guild = interaction.guild

    await settings.put(f"voice:{guild.id}", 0)

    async with get_voice_lock(guild.id):
        voice = guild.voice_client

        if voice:
            await voice.disconnect(force=True)

    await interaction.followup.send(
        "غادر البوت القناة الصوتية.",
        ephemeral=True
    )


@bot.tree.command(
    name="voice-status",
    description="Show voice connection status"
)
@app_commands.guild_only()
async def voice_status(interaction: discord.Interaction):
    voice = interaction.guild.voice_client

    if voice and voice.is_connected():
        message = f"البوت متصل في {voice.channel.mention}."
    else:
        message = "البوت غير متصل بالصوت حاليًا."

    await interaction.response.send_message(
        message,
        ephemeral=True
    )


@bot.tree.command(
    name="voice-reconnect",
    description="Reconnect the bot to its configured voice channel"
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
        else "فشل الاتصال. تحقق من صلاحيات القناة وسجل Render.",
        ephemeral=True
    )


# =========================
# EVENTS
# =========================

@bot.event
async def on_ready():
    log.info("VRX online as %s", bot.user)
    log.info("Connected to %s servers", len(bot.guilds))

    if not voice_watchdog.is_running():
        voice_watchdog.start()


# =========================
# ERROR HANDLER
# =========================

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
            "تعذر تحويل الخيار إلى قناة صوتية. "
            "تأكد من تحديث أمر Discord ومزامنة الأوامر."
        )
    else:
        message = "حدث خطأ. راجع سجل Render."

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
        log.exception("Could not send error response")


# =========================
# START
# =========================

async def main():
    start_health_server()

    async with bot:
        await bot.start(TOKEN, reconnect=True)


if __name__ == "__main__":
    asyncio.run(main())







