import asyncio, logging
import discord
from discord import app_commands
from discord.ext import commands, tasks

import settings

logger = logging.getLogger("VoiceCog")
DEFAULT_CHANNEL_ID = 1584829977033969685


class VoiceCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.target_channel_id = settings.get("voice_channel", DEFAULT_CHANNEL_ID)
        self.voice_lock = asyncio.Lock()
        self.misses = 0
        self.voice_watchdog.start()

    async def cog_unload(self):
        self.voice_watchdog.cancel()

    async def ensure_voice_connection(self, force=False) -> bool:
        async with self.voice_lock:
            try:
                channel = self.bot.get_channel(self.target_channel_id) or await self.bot.fetch_channel(self.target_channel_id)
                if not isinstance(channel, discord.VoiceChannel):
                    return False
                vc = channel.guild.voice_client
                if vc and not force:
                    if vc.is_connected():
                        self.misses = 0
                        if vc.channel.id != channel.id:
                            await vc.move_to(channel)
                        return True
                    # give discord.py one cycle to reconnect by itself
                    self.misses += 1
                    if self.misses < 2:
                        return False
                if vc:
                    await vc.disconnect(force=True)
                self.misses = 0
                await channel.connect(timeout=30, reconnect=True, self_deaf=True)
                logger.info("Connected to: %s", channel.name)
                return True
            except Exception as e:
                logger.warning("Voice connect error: %r", e)
                return False

    @tasks.loop(seconds=30)
    async def voice_watchdog(self):
        await self.ensure_voice_connection()

    @voice_watchdog.before_loop
    async def before_watchdog(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="voice-status", description="عرض حالة الاتصال الصوتي")
    @app_commands.guild_only()
    async def voice_status(self, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        text = f"متصل في: {vc.channel.mention} ✅" if vc and vc.is_connected() else "غير متصل، الـ Watchdog يحاول..."
        await interaction.response.send_message(text, ephemeral=True)

    @app_commands.command(name="voice-reconnect", description="إعادة الاتصال بالروم الصوتي")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def voice_reconnect(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        ok = await self.ensure_voice_connection(force=True)
        await interaction.followup.send("تمت إعادة الاتصال." if ok else "فشل الاتصال، شيك الـ Logs.", ephemeral=True)

    @app_commands.command(name="voice-set", description="تغيير الروم الصوتي الأساسي")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def voice_set(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        await interaction.response.defer(ephemeral=True)
        self.target_channel_id = channel.id
        saved = await settings.put("voice_channel", channel.id)
        ok = await self.ensure_voice_connection()
        await interaction.followup.send(
            f"الروم: {channel.mention} | الاتصال: {'✅' if ok else '❌'} | حفظ دائم: {'✅' if saved else '❌'}",
            ephemeral=True)


async def setup(bot):
    await bot.add_cog(VoiceCog(bot))
