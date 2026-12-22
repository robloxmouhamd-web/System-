import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import discord
from discord.ext import commands

# Bot configuration
TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID = 1584829977033969685

# Lightweight HTTP server for Render Web Service port check
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Bot is alive")

    def log_message(self, format, *args):
        return  # Silence HTTP access logs

def start_keep_alive():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

intents = discord.Intents.default()

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)

@bot.event
async def on_ready():
    print(f"✅ Logged in as: {bot.user} ({bot.user.id})")

    channel = bot.get_channel(CHANNEL_ID)

    if channel is None:
        try:
            channel = await bot.fetch_channel(CHANNEL_ID)
        except discord.NotFound:
            print("❌ Voice channel not found.")
            return
        except discord.Forbidden:
            print("❌ Missing permission to access this channel.")
            return

    if not isinstance(channel, discord.VoiceChannel):
        print("❌ The specified channel is not a voice channel.")
        return

    if channel.guild.voice_client:
        print("ℹ️ Bot is already connected to a voice channel.")
        return

    try:
        await channel.connect()
        print(f"🔊 Connected to: {channel.name}")

    except discord.Forbidden:
        print("❌ Missing Connect or View Channel permission.")

    except discord.ClientException as e:
        print(f"❌ Connection error: {e}")

    except Exception as e:
        print(f"❌ Unexpected error: {e}")


if not TOKEN:
    raise RuntimeError(
        "DISCORD_TOKEN environment variable is missing!"
    )

start_keep_alive()
bot.run(TOKEN)

