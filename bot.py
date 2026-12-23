import asyncio
import collections
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
from discord import app_commands
from discord.ext import commands, tasks

import settings  # settings.py in the repo

TOKEN = os.getenv("DISCORD_TOKEN")
DEFAULT_CHANNEL_ID = 1584829977033969685
if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing!")

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("DiscordVoiceBot")


class HealthHandler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()

    def do_GET(self):
        self.do_HEAD()
        self.wfile.write(b"Bot is alive")

    def log_message(self, format, *args):
        pass


def start_keep_alive():
    port = int(os.environ.get("PORT", 10000))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("HTTP health server running on port %s", port)


intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

locks = collections.defaultdict(asyncio.Lock)  # one per server
misses = collections.Counter()


def target_id(guild):
    value = settings.get(f"voice:{guild.id}")
    if value is None:  # nothing chosen yet: only the main server has a default
        return DEFAULT_CHANNEL_ID if guild.get_channel(DEFAULT_CHANNEL_ID) else None
    return value or None  # 0 means "leave"


async def ensure_voice(guild, force=False):
    async with locks[guild.id]:
        try:
            channel = guild.get_channel(target_id(guild) or 0)
            vc = guild.voice_client
            if not isinstance(channel, discord.VoiceChannel):
                return False
            if vc and vc.is_connected():
                misses[guild.id] = 0
                if vc.channel.id != channel.id:
                    await vc.move_to(channel)
                return True
            if vc and not force:  # let discord.py retry by itself once
                misses[guild.id] += 1
                if misses[guild.id] < 2:
                    return False
            if vc:
                await vc.disconnect(force=True)
            perms = channel.permissions_for(guild.me)
            if not (perms.view_channel and perms.connect):
                logger.error("Missing permissions in %s", guild.name)
                return False
            await channel.connect(timeout=30, reconnect=True, self_deaf=True)
            logger.info("Connected to %s in %s", channel.name, guild.name)
            return True
        except Exception as error:
            logger.warning("Voice error in %s: %r", guild.name, error)
            return False


@tasks.loop(seconds=30)
async def voice_watchdog():
    await asyncio.gather(*(ensure_voice(g) for g in bot.guilds))


@bot.tree.command(name="voice-set", description="اختر الروم الصوتي اللي يقعد فيه البوت")
@app_commands.describe(channel="الروم الصوتي")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_set(interaction: discord.Interaction, channel: discord.VoiceChannel):
    await interaction.response.defer(ephemeral=True)
    saved = await settings.put(f"voice:{interaction.guild.id}", channel.id)
    ok = await ensure_voice(interaction.guild, force=True)
    text = f"دخلت {channel.mention} ✅" if ok else "ما قدرت أدخل، تأكد من صلاحيات View Channel و Connect."
    if not saved:
        text += "\n⚠️ الاختيار مؤقت ويضيع بعد إعادة التشغيل."
    await interaction.followup.send(text, ephemeral=True)


@bot.tree.command(name="voice-leave", description="طلع البوت من الروم الصوتي")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_leave(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    await settings.put(f"voice:{interaction.guild.id}", 0)
    async with locks[interaction.guild.id]:
        if interaction.guild.voice_client:
            await interaction.guild.voice_client.disconnect(force=True)
    await interaction.followup.send("طلعت من الروم 👋", ephemeral=True)


@bot.tree.command(name="voice-status", description="حالة البوت الصوتية")
@app_commands.guild_only()
async def voice_status(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc and vc.is_connected():
        text = f"متصل في {vc.channel.mention} ✅"
    else:
        text = "مو متصل. استخدم /voice-set واختر روم."
    await interaction.response.send_message(text, ephemeral=True)


@bot.tree.command(name="voice-reconnect", description="إعادة الاتصال بالروم المحفوظ")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(manage_guild=True)
async def voice_reconnect(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    ok = await ensure_voice(interaction.guild, force=True)
    await interaction.followup.send("تم الاتصال ✅" if ok else "فشل. استخدم /voice-set وتأكد من الصلاحيات.", ephemeral=True)


@bot.tree.error
async def on_app_command_error(interaction, error):
    logger.error("Command error", exc_info=error)
    if isinstance(error, app_commands.MissingPermissions):
        text = "ما عندك صلاحية لهذا الأمر."
    elif isinstance(error, app_commands.TransformerError):
        text = "البوت مو شايف الروم. تأكد إنه عضو في السيرفر (ادعه بصلاحية bot)."
    else:
        text = "صار خطأ، شيك سجل Render."
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


@bot.event
async def setup_hook():
    for name in ("general", "logs", "moderation", "extras", "capsule", "fun"):
        try:
            await bot.load_extension(f"cogs.{name}")
            logger.info("Loaded cog: %s", name)
        except Exception:
            logger.exception("Failed to load cog %s", name)
    synced = await bot.tree.sync()
    logger.info("Synced %d global slash commands.", len(synced))


@bot.event
async def on_ready():
    logger.info("Logged in as %s in %d servers", bot.user, len(bot.guilds))
    if not voice_watchdog.is_running():
        voice_watchdog.start()


async def main():
    start_keep_alive()
    await settings.load()
    async with bot:
        await bot.start(TOKEN, reconnect=True)


if __name__ == "__main__":
    asyncio.run(main())


