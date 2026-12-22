
import os
import logging
from datetime import timedelta

import asyncpg
import discord
from discord import app_commands
from discord.ext import commands

logger = logging.getLogger("VRX.Moderation")


async def get_db():
    url = os.getenv("DATABASE_URL")
    if not url:
        return None

    return await asyncpg.connect(url)


async def ensure_table(conn):
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS moderation_warnings (
            id BIGSERIAL PRIMARY KEY,
            guild_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            moderator_id BIGINT NOT NULL,
            reason TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
    """)


class Moderation(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    async def check_target(self, interaction, member):
        if member.id == interaction.user.id:
            await interaction.response.send_message(
                "لا يمكنك تطبيق هذا الإجراء على نفسك.",
                ephemeral=True
            )
            return False

        if member.id == interaction.guild.owner_id:
            await interaction.response.send_message(
                "لا يمكن تنفيذ هذا الإجراء على مالك السيرفر.",
                ephemeral=True
            )
            return False

        if member.top_role >= interaction.user.top_role:
            await interaction.response.send_message(
                "رتبة هذا العضو أعلى من رتبتك أو مساوية لها.",
                ephemeral=True
            )
            return False

        if member.top_role >= interaction.guild.me.top_role:
            await interaction.response.send_message(
                "رتبة البوت يجب أن تكون أعلى من رتبة العضو.",
                ephemeral=True
            )
            return False

        return True

    @app_commands.command(
        name="warn",
        description="إرسال تحذير لعضو"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.default_permissions(moderate_members=True)
    async def warn(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str
    ):
        if not await self.check_target(interaction, member):
            return

        if len(reason) > 500:
            return await interaction.response.send_message(
                "السبب طويل جدًا. الحد الأقصى 500 حرف.",
                ephemeral=True
            )

        conn = None
        try:
            conn = await get_db()
            if conn is None:
                return await interaction.response.send_message(
                    "قاعدة البيانات غير متصلة. لم يتم حفظ التحذير.",
                    ephemeral=True
                )

            await ensure_table(conn)
            await conn.execute(
                """
                INSERT INTO moderation_warnings
                (guild_id, user_id, moderator_id, reason)
                VALUES ($1, $2, $3, $4)
                """,
                interaction.guild.id,
                member.id,
                interaction.user.id,
                reason
            )

            await interaction.response.send_message(
                f"تم تحذير {member.mention}.\nالسبب: {reason}"
            )

        except Exception:
            logger.exception("Warn command failed")
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "حدث خطأ أثناء حفظ التحذير.",
                    ephemeral=True
                )
        finally:
            if conn:
                await conn.close()

    @app_commands.command(
        name="warnings",
        description="عرض تحذيرات عضو"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.default_permissions(moderate_members=True)
    async def warnings(
        self,
        interaction: discord.Interaction,
        member: discord.Member
    ):
        conn = None
        try:
            conn = await get_db()
            if conn is None:
                return await interaction.response.send_message(
                    "قاعدة البيانات غير متصلة.",
                    ephemeral=True
                )

            await ensure_table(conn)
            rows = await conn.fetch(
                """
                SELECT reason, moderator_id, created_at
                FROM moderation_warnings
                WHERE guild_id = $1 AND user_id = $2
                ORDER BY created_at DESC
                LIMIT 10
                """,
                interaction.guild.id,
                member.id
            )

            if not rows:
                return await interaction.response.send_message(
                    f"لا توجد تحذيرات مسجلة لـ {member.mention}.",
                    ephemeral=True
                )

            embed = discord.Embed(
                title=f"تحذيرات {member}",
                color=discord.Color.gold()
            )

            for index, row in enumerate(rows, start=1):
                date = discord.utils.format_dt(
                    row["created_at"],
                    style="R"
                )
                embed.add_field(
                    name=f"تحذير {index}",
                    value=(
                        f"السبب: {row['reason']}\n"
                        f"بواسطة: <@{row['moderator_id']}>\n"
                        f"التاريخ: {date}"
                    ),
                    inline=False
                )

            await interaction.response.send_message(
                embed=embed,
                ephemeral=True
            )

        except Exception:
            logger.exception("Warnings command failed")
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "حدث خطأ أثناء قراءة التحذيرات.",
                    ephemeral=True
                )
        finally:
            if conn:
                await conn.close()

    @app_commands.command(
        name="timeout",
        description="إسكات عضو لمدة محددة بالدقائق"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.default_permissions(moderate_members=True)
    async def timeout(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        minutes: app_commands.Range[int, 1, 40320],
        reason: str = "لم يتم تحديد سبب"
    ):
        if not await self.check_target(interaction, member):
            return

        try:
            await member.timeout(
                timedelta(minutes=minutes),
                reason=reason
            )

            await interaction.response.send_message(
                f"تم إسكات {member.mention} لمدة {minutes} دقيقة."
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "البوت لا يملك صلاحية الإسكات.",
                ephemeral=True
            )

    @app_commands.command(
        name="untimeout",
        description="إزالة الإسكات عن عضو"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.default_permissions(moderate_members=True)
    async def untimeout(
        self,
        interaction: discord.Interaction,
        member: discord.Member
    ):
        if not await self.check_target(interaction, member):
            return

        try:
            await member.timeout(None)
            await interaction.response.send_message(
                f"تمت إزالة الإسكات عن {member.mention}."
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "البوت لا يملك صلاحية تعديل الإسكات.",
                ephemeral=True
            )

    @app_commands.command(
        name="kick",
        description="طرد عضو من السيرفر"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(kick_members=True)
    @app_commands.default_permissions(kick_members=True)
    async def kick(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "لم يتم تحديد سبب"
    ):
        if not await self.check_target(interaction, member):
            return

        try:
            await member.kick(reason=reason)
            await interaction.response.send_message(
                f"تم طرد {member.mention}."
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "البوت لا يملك صلاحية الطرد.",
                ephemeral=True
            )

    @app_commands.command(
        name="ban",
        description="حظر عضو من السيرفر"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.default_permissions(ban_members=True)
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "لم يتم تحديد سبب"
    ):
        if not await self.check_target(interaction, member):
            return

        try:
            await member.ban(reason=reason)
            await interaction.response.send_message(
                f"تم حظر {member.mention}."
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "البوت لا يملك صلاحية الحظر.",
                ephemeral=True
            )

    @app_commands.command(
        name="clear",
        description="حذف عدد من الرسائل"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.default_permissions(manage_messages=True)
    async def clear(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, 100]
    ):
        await interaction.response.defer(ephemeral=True)

        try:
            deleted = await interaction.channel.purge(
                limit=amount
            )
            await interaction.followup.send(
                f"تم حذف {len(deleted)} رسالة.",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "البوت لا يملك صلاحية إدارة الرسائل.",
                ephemeral=True
            )

    @app_commands.command(
        name="slowmode",
        description="تحديد مدة الانتظار بين الرسائل بالثواني"
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.default_permissions(manage_channels=True)
    async def slowmode(
        self,
        interaction: discord.Interaction,
        seconds: app_commands.Range[int, 0, 21600]
    ):
        try:
            await interaction.channel.edit(
                slowmode_delay=seconds
            )
            await interaction.response.send_message(
                f"تم ضبط Slowmode على {seconds} ثانية."
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "البوت لا يملك صلاحية إدارة القناة.",
                ephemeral=True
            )


async def setup(bot):
    await bot.add_cog(Moderation(bot))

