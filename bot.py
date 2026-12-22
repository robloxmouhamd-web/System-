
import asyncio
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord import app_commands
from discord.ext import commands, tasks

import settings


# =====================================
# CONFIGURATION
# =====================================

TOKEN = os.getenv("DISCORD_TOKEN")

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

log = logging.getLogger("VRX")


# =====================================
# RENDER HEALTH SERVER
# =====================================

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


# =====================================
# BOT INTENTS
# =====================================

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
intents.voice_states = True


# =====================================
# BOT CLASS
# =====================================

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

        # Global sync: commands are shared across all servers.
        synced = await self.tree.sync()

        log.info(
            "Successfully synced %s GLOBAL commands",
            len(synced)
        )


bot = VRXBot(
    command_prefix="!",
    intents=intents
)


# =====================================
# VOICE SYSTEM
# =====================================

voice_locks = {}


def get_voice_lock(guild_id):
    if guild_id not in voice_locks:
        voice_locks[guild_id] = asyncio.Lock()

    return voice_locks[guild_id]


def target_channel_id(guild):
    """
    Each server has its own setting:
    voice:SERVER_ID

    None or 0 means no configured voice channel.
    """

    saved = settings.get(f"voice:{guild.id}")

    # Important: 0 means disabled.
    # Do not fall back to another server's channel.
    if saved is not None:
        saved = int(saved)
        return saved if saved > 0 else None

    # No default channel is forced on other servers.
    return None


async def resolve_voice_channel(guild, channel_id):
    channel = guild.get_channel(channel_id)

    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)

        except discord.NotFound:
            log.error(
                "Voice channel %s does not exist in guild %s",
                channel_id,
                guild.id
            )
            return None

        except discord.Forbidden:
            log.error(
                "Cannot access voice channel %s in guild %s",
                channel_id,
                guild.id
            )
            return None

        except discord.HTTPException:
            log.exception("Could not fetch voice channel")
            return None

    # Accept only normal voice channels.
    if not isinstance(channel, discord.VoiceChannel):
        log.error(
            "Configured channel %s is not a normal voice channel",
            channel_id
        )
        return None

    if channel.guild.id != guild.id:
        log.error("Channel belongs to another guild")
        return None

    return channel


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

        if not permissions.view_channel or not permissions.connect:
            log.error(
                "Missing View Channel or Connect permission in guild %s",
                guild.id
            )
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
            log.exception(
                "Discord denied voice connection in guild %s",
                guild.id
            )
            return False

        except discord.HTTPException:
            log.exception(
                "Discord voice connection failed in guild %s",
                guild.id
            )
            return False

        except Exception:
            log.exception(
                "Unexpected voice error in guild %s",
                guild.id
            )
            return False


# =====================================
# VOICE WATCHDOG
# =====================================

@tasks.loop(seconds=45)
async def voice_watchdog():

    for guild in bot.guilds:
        try:
            if target_channel_id(guild):
                await ensure_voice(guild)

        except Exception:
            # One server's problem must not stop the others.
            log.exception(
                "Voice watchdog failed in guild %s",
                guild.id
            )


@voice_watchdog.before_loop
async def before_voice_watchdog():
    await bot.wait_until_ready()


# =====================================
# VOICE COMMANDS
# =====================================

@bot.tree.command(
    name="voice-set",
    description="Set the bot voice channel"
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.describe(
    channel="Choose a channel; it must be a normal voice channel"
)
async def voice_set(
    interaction: discord.Interaction,
    channel: discord.abc.GuildChannel
):
    await interaction.response.defer(ephemeral=True)

    guild = interaction.guild

    if guild is None:
        return await interaction.followup.send(
            "هذا الأمر يعمل داخل السيرفر فقط.",
            ephemeral=True
        )

    # Validate channel after Discord resolves the generic channel.
    if not isinstance(channel, discord.VoiceChannel):
        return await interaction.followup.send(
            "اختر روم صوتي عادي، وليس روم نصي أو Stage.",
            ephemeral=True
        )

    if channel.guild.id != guild.id:
        return await interaction.followup.send(
            "القناة يجب أن تكون من نفس السيرفر.",
            ephemeral=True
        )

    me = guild.me

    if me is None:
        return await interaction.followup.send(
            "لم أستطع العثور على عضوية البوت في هذا السيرفر.",
            ephemeral=True
        )

    permissions = channel.permissions_for(me)

    if not permissions.view_channel or not permissions.connect:
        return await interaction.followup.send(
            "أعطني صلاحية View Channel و Connect في هذا الروم.",
            ephemeral=True
        )

    saved = await settings.put(
        f"voice:{guild.id}",
        channel.id
    )

    if not saved:
        return await interaction.followup.send(
            "تعذر حفظ إعداد القناة في قاعدة البيانات. "
            "تحقق من إعدادات PostgreSQL في Render.",
            ephemeral=True
        )

    connected = await ensure_voice(guild)

    if connected:
        message = f"تم حفظ القناة والاتصال بها: {channel.mention}"
    else:
        message = (
            f"تم حفظ القناة: {channel.mention}\n"
            "لكن الاتصال لم ينجح. راجع صلاحيات البوت وسجل Render."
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

    if guild is None:
        return

    # 0 disables the voice connection for this server.
    saved = await settings.put(
        f"voice:{guild.id}",
        0
    )

    async with get_voice_lock(guild.id):
        voice = guild.voice_client

        if voice:
            await voice.disconnect(force=True)

    if saved:
        message = "غادر البوت الروم الصوتي وتم إيقاف الاتصال التلقائي لهذا السيرفر."
    else:
        message = (
            "غادر البوت الروم، لكن تعذر حفظ إعداد الإيقاف في قاعدة البيانات."
        )

    await interaction.followup.send(
        message,
        ephemeral=True
    )


@bot.tree.command(
    name="voice-status",
    description="Show voice connection status"
)
@app_commands.guild_only()
async def voice_status(interaction: discord.Interaction):

    guild = interaction.guild
    voice = guild.voice_client

    if voice and voice.is_connected():
        message = f"البوت متصل في {voice.channel.mention}."

    else:
        configured = target_channel_id(guild)

        if configured:
            message = (
                "البوت غير متصل حاليًا، لكن توجد قناة محفوظة. "
                "جرّب /voice-reconnect."
            )
        else:
            message = (
                "البوت غير متصل. استخدم /voice-set لاختيار روم لهذا السيرفر."
            )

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

    connected = await ensure_voice(interaction.guild)

    await interaction.followup.send(
        "تم الاتصال بنجاح."
        if connected
        else "فشل الاتصال. تأكد من إعداد /voice-set وصلاحيات الروم وسجل Render.",
        ephemeral=True
    )


# =====================================
# EVENTS
# =====================================

@bot.event
async def on_ready():

    log.info("VRX online as %s", bot.user)
    log.info("Connected to %s servers", len(bot.guilds))

    if not voice_watchdog.is_running():
        voice_watchdog.start()


@bot.event
async def on_guild_join(guild):
    log.info(
        "Joined new server: %s (%s)",
        guild.name,
        guild.id
    )


@bot.event
async def on_guild_remove(guild):
    log.info(
        "Removed from server: %s (%s)",
        guild.name,
        guild.id
    )


# =====================================
# ERROR HANDLER
# =====================================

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
            "تعذر قراءة القناة التي اخترتها. "
            "جرّب تحديث Discord واختيار روم صوتي عادي."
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


# =====================================
# START
# =====================================

async def main():

    start_health_server()

    async with bot:
        await bot.start(
            TOKEN,
            reconnect=True
        )


if __name__ == "__main__":
    asyncio.run(main())








