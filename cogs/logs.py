import discord
from discord import app_commands
from discord.ext import commands
import settings


class LogsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def send(self, guild: discord.Guild, title: str, color: discord.Color, fields: list[tuple[str, str]]):
        channel_id = settings.get(f"logs:{guild.id}", 0)
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(title=title, color=color)
        for name, value in fields:
            safe_val = (value or "بدون نص")[:1024]
            embed.add_field(name=name, value=safe_val, inline=False)
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass

    @app_commands.command(name="logs-set", description="تحديد روم السجل")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def logs_set(self, interaction: discord.Interaction, channel: discord.TextChannel):
        await interaction.response.defer(ephemeral=True)
        saved = await settings.put(f"logs:{interaction.guild.id}", channel.id)
        note = "محفوظ بشكل دائم" if saved else "مؤقت (يرجع بعد إعادة التشغيل)"
        await interaction.followup.send(f"تم تحديد {channel.mention} ({note}).", ephemeral=True)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self.send(
            member.guild,
            "دخول عضو",
            discord.Color.green(),
            [("العضو", f"{member.mention} ({member.id})")],
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self.send(
            member.guild,
            "خروج عضو",
            discord.Color.orange(),
            [("العضو", f"{member.mention} ({member.id})")],
        )

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.guild and not message.author.bot:
            await self.send(
                message.guild,
                "حذف رسالة",
                discord.Color.red(),
                [
                    ("العضو", message.author.mention),
                    ("الروم", message.channel.mention),
                    ("المحتوى", message.content),
                ],
            )

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.guild and not before.author.bot and before.content != after.content:
            await self.send(
                before.guild,
                "تعديل رسالة",
                discord.Color.blue(),
                [
                    ("العضو", before.author.mention),
                    ("الروم", before.channel.mention),
                    ("قبل", before.content),
                    ("بعد", after.content),
                ],
            )


async def setup(bot: commands.Bot):
    await bot.add_cog(LogsCog(bot))
