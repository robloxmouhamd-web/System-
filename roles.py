import discord
from discord import app_commands
from discord.ext import commands


class RoleButton(discord.ui.Button):
    def __init__(self, role: discord.Role):
        super().__init__(
            label=role.name,
            style=discord.ButtonStyle.secondary,
            custom_id=f"role_toggle_{role.id}",
        )
        self.role_id = role.id

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild or not isinstance(interaction.user, discord.Member):
            return
        role = guild.get_role(self.role_id)
        if not role:
            await interaction.response.send_message("الرتبة غير موجودة.", ephemeral=True)
            return

        if role in interaction.user.roles:
            await interaction.user.remove_roles(role)
            await interaction.response.send_message(f"تم إزالة {role.mention}.", ephemeral=True)
        else:
            await interaction.user.add_roles(role)
            await interaction.response.send_message(f"تم إعطاؤك {role.mention}.", ephemeral=True)


class RolePanelView(discord.ui.View):
    def __init__(self, roles: list[discord.Role]):
        super().__init__(timeout=None)
        for role in roles:
            self.add_item(RoleButton(role))


class RolesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="role-panel", description="إنشاء لوحة أزرار للرتب")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def role_panel(
        self,
        interaction: discord.Interaction,
        role1: discord.Role,
        role2: discord.Role | None = None,
        role3: discord.Role | None = None,
    ):
        roles = [r for r in (role1, role2, role3) if r is not None]
        embed = discord.Embed(
            title="اختر رتبك",
            description="اضغط على الزر لأخذ الرتبة أو إزالتها:",
            color=discord.Color.blue(),
        )
        if isinstance(interaction.channel, discord.TextChannel):
            await interaction.channel.send(embed=embed, view=RolePanelView(roles))
        await interaction.response.send_message("تم إرسال اللوحة.", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(RolesCog(bot))

