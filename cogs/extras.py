"""Temporary voice rooms, welcome + auto role, new-account alert."""
import logging

import discord
from discord import app_commands
from discord.ext import commands

import settings

log = logging.getLogger("Extras")


class ValueModal(discord.ui.Modal):
    value = discord.ui.TextInput(label="اكتب هنا", max_length=50)

    def __init__(self, title, action):
        super().__init__(title=title)
        self.action = action

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        channel, text = interaction.channel, str(self.value).strip()
        if self.action == "name" and text:
            await channel.edit(name=text)
        elif text.isdigit() and int(text) <= 99:
            await channel.edit(user_limit=int(text))
        else:
            return await interaction.followup.send("اكتب رقم من 0 إلى 99.", ephemeral=True)
        await interaction.followup.send("تم ✅", ephemeral=True)


class RoomPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def interaction_check(self, interaction):
        if settings.get(f"tmp:{interaction.channel_id}") == interaction.user.id:
            return True
        await interaction.response.send_message("الأزرار لصاحب الروم بس.", ephemeral=True)
        return False

    async def change(self, interaction, **perms):
        await interaction.response.defer(ephemeral=True)
        role = interaction.guild.default_role
        overwrite = interaction.channel.overwrites_for(role)
        overwrite.update(**perms)
        await interaction.channel.set_permissions(role, overwrite=overwrite)
        await interaction.followup.send("تم ✅", ephemeral=True)

    @discord.ui.button(label="🔒 قفل", custom_id="room_lock")
    async def lock(self, interaction, button):
        await self.change(interaction, connect=False)

    @discord.ui.button(label="🔓 فتح", custom_id="room_unlock")
    async def unlock(self, interaction, button):
        await self.change(interaction, connect=None)

    @discord.ui.button(label="🙈 إخفاء", custom_id="room_hide")
    async def hide(self, interaction, button):
        await self.change(interaction, view_channel=False)

    @discord.ui.button(label="👀 إظهار", custom_id="room_show")
    async def show(self, interaction, button):
        await self.change(interaction, view_channel=None)

    @discord.ui.button(label="✏️ الاسم", custom_id="room_name", row=1)
    async def rename(self, interaction, button):
        await interaction.response.send_modal(ValueModal("اسم الروم", "name"))

    @discord.ui.button(label="🎚️ العدد", custom_id="room_limit", row=1)
    async def limit(self, interaction, button):
        await interaction.response.send_modal(ValueModal("حد الأعضاء (0 = بدون)", "limit"))


class Extras(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(RoomPanel())

    @app_commands.command(name="setup-rooms", description="إنشاء روم يصنع رومات خاصة")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_rooms(self, interaction: discord.Interaction, category: discord.CategoryChannel | None = None):
        await interaction.response.defer(ephemeral=True)
        try:
            channel = await interaction.guild.create_voice_channel("➕ أنشئ روم", category=category)
        except discord.Forbidden:
            return await interaction.followup.send("أعطني صلاحية Manage Channels.", ephemeral=True)
        await settings.put(f"creator:{interaction.guild.id}", channel.id)
        await interaction.followup.send(f"جاهز: {channel.mention}", ephemeral=True)

    @app_commands.command(name="setup-welcome", description="روم الترحيب والرتبة التلقائية")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_welcome(self, interaction: discord.Interaction, channel: discord.TextChannel,
                            role: discord.Role | None = None):
        p = role.permissions if role else None
        if role and (not role.is_assignable() or p.administrator or p.manage_guild or p.manage_roles
                     or p.manage_channels or p.ban_members or p.kick_members):
            return await interaction.response.send_message(
                "الرتبة إدارية أو أعلى من رتبة البوت.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await settings.put(f"welcome:{interaction.guild.id}", channel.id)
        await settings.put(f"autorole:{interaction.guild.id}", role.id if role else 0)
        await interaction.followup.send("تم حفظ الترحيب ✅", ephemeral=True)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        guild = member.guild
        role = guild.get_role(settings.get(f"autorole:{guild.id}", 0))
        channel = guild.get_channel(settings.get(f"welcome:{guild.id}", 0))
        alerts = guild.get_channel(settings.get(f"logs:{guild.id}", 0))
        age = (discord.utils.utcnow() - member.created_at).days
        try:
            if role and not member.bot:
                await member.add_roles(role)
            if channel:
                await channel.send(f"👋 أهلاً {member.mention} في **{guild.name}**! أنت العضو رقم {guild.member_count}.")
            if alerts and age < 7:
                await alerts.send(f"⚠️ حساب جديد: {member.mention} عمره {age} يوم.")
        except discord.HTTPException as error:
            log.warning("Join handling failed: %s", error)

    async def remove_if_empty(self, channel):
        if settings.get(f"tmp:{channel.id}") and not channel.members:
            try:
                await channel.delete()
            except discord.NotFound:
                pass
            await settings.put(f"tmp:{channel.id}", 0)

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            for channel in guild.voice_channels:
                await self.remove_if_empty(channel)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return
        if before.channel:
            await self.remove_if_empty(before.channel)
        creator = after.channel
        if member.bot or not creator or creator.id != settings.get(f"creator:{member.guild.id}"):
            return
        try:
            for channel in member.guild.voice_channels:  # already owns a room
                if settings.get(f"tmp:{channel.id}") == member.id:
                    return await member.move_to(channel)
            overwrites = dict(creator.category.overwrites) if creator.category else {}
            overwrites[member] = discord.PermissionOverwrite(view_channel=True, connect=True)
            overwrites[member.guild.me] = discord.PermissionOverwrite(view_channel=True, connect=True)
            room = await member.guild.create_voice_channel(
                f"روم {member.display_name}", category=creator.category, overwrites=overwrites)
            await settings.put(f"tmp:{room.id}", member.id)
            await member.move_to(room)
            await room.send(f"{member.mention} هذا رومك، تحكم فيه من هنا:", view=RoomPanel())
        except discord.HTTPException as error:
            log.warning("Temp room failed: %s", error)


async def setup(bot):
    await bot.add_cog(Extras(bot))
