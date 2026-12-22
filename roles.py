import discord
from discord import app_commands
from discord.ext import commands

import settings


class LogsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def send(self, guild, title, color, fields):
        channel = guild.get_channel(settings.get(f"logs:{guild.id}", 0))
        if not isinstance(channel, discord.TextChannel):
            return
        embed = discord.Embed(title=title, color=color)
        for name, value in fields:
            embed.add_field(name=name, value=(value or "*بدون نص*")[:1024], inline=False)
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass

    @app_commands.command(name="logs-set", description="تحديد روم السجل")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def logs_set(self, interaction: discord.Interaction, channel: discord.TextChannel):
        await interaction.response.defer(ephemeral=True)
        saved = await settings.put(f"logs:{interaction.guild_id}", channel.id)
        note = "محفوظ بشكل دائم ✅" if saved else "مؤقت، يضيع بعد إعادة التشغيل ⚠️"
        await interaction.followup.send(f"روم اللوقز: {channel.mention} ({note})", ephemeral=True)

    @commands.Cog.listener()
    async def on_member_join(self, m):
        await self.send(m.guild, "دخول عضو", discord.Color.green(), [("العضو", f"{m.mention} (`{m.id}`)")])

    @commands.Cog.listener()
    async def on_member_remove(self, m):
        await self.send(m.guild, "خروج عضو", discord.Color.orange(), [("العضو", f"{m.mention} (`{m.id}`)")])

    @commands.Cog.listener()
    async def on_message_delete(self, m):
        if m.guild and not m.author.bot:
            await self.send(m.guild, "حذف رسالة", discord.Color.red(),
                            [("العضو", m.author.mention), ("الروم", m.channel.mention), ("المحتوى", m.content)])

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if before.guild and not before.author.bot and before.content != after.content:
            await self.send(before.guild, "تعديل رسالة", discord.Color.blue(),
                            [("العضو", before.author.mention), ("الروم", before.channel.mention),
                             ("قبل", before.content), ("بعد", after.content)])


async def setup(bot):
    await bot.add_cog(LogsCog(bot))
