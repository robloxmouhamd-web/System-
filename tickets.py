import asyncio
import discord
from discord import app_commands
from discord.ext import commands

lock = asyncio.Lock()  # prevents duplicate tickets on double click


class CloseTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="إغلاق التذكرة", style=discord.ButtonStyle.danger, custom_id="close_ticket_btn", emoji="🔒")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("جاري إغلاق التذكرة...", ephemeral=True)
        await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="فتح تذكرة", style=discord.ButtonStyle.primary, custom_id="open_ticket_btn", emoji="🎫")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        guild, user = interaction.guild, interaction.user
        async with lock:
            name = f"ticket-{user.id}"
            channel = discord.utils.get(guild.text_channels, name=name)
            if channel:
                await interaction.followup.send(f"عندك تذكرة مفتوحة: {channel.mention}", ephemeral=True)
                return
            see = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
            try:
                channel = await guild.create_text_channel(
                    name, category=interaction.channel.category,
                    overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=False),
                                user: see, guild.me: see})
                await channel.send(f"أهلاً {user.mention}! اكتب طلبك هنا.", view=CloseTicketView())
            except discord.HTTPException:
                await interaction.followup.send("تعذر فتح التذكرة، تأكد من صلاحيات البوت.", ephemeral=True)
                return
        await interaction.followup.send(f"تم فتح تذكرتك: {channel.mention}", ephemeral=True)


class TicketsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        bot.add_view(TicketPanelView())
        bot.add_view(CloseTicketView())

    @app_commands.command(name="ticket-panel", description="إرسال لوحة التذاكر")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def ticket_panel(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(title="نظام التذاكر والدعم", description="اضغط الزر لفتح تذكرة خاصة.", color=discord.Color.blue())
        await interaction.channel.send(embed=embed, view=TicketPanelView())
        await interaction.followup.send("تم إرسال اللوحة!", ephemeral=True)


async def setup(bot):
    await bot.add_cog(TicketsCog(bot))
