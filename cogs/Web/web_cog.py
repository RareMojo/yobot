import os
from pathlib import Path

import discord
from aiohttp import web
from discord.ext import commands

from cogs.Web.auth import DiscordOAuth, SessionStore
from cogs.Web.web_server import KEY_WEB, create_app
from utils.logger import log_error, log_info, log_warning

DIST_DIR = Path(__file__).resolve().parents[2] / "web" / "dist"


class WebCog(commands.Cog, name="WebCog", description="Serves the music web UI."):
    """Runs the web UI server on the bot's event loop while the cog is loaded.

    Off unless `web_enabled` is true in config.json and DISCORD_CLIENT_SECRET is
    set in .env. It listens on web_host:web_port (127.0.0.1 by default); reach it
    from the internet through a tunnel or reverse proxy that serves web_public_url.
    """

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.runner = None
        self.public_url = None  # set while the server is running
        self.sessions = SessionStore()  # in memory: a restart or cog reload logs everyone out

    async def cog_load(self):
        config = self.bot.config
        if not config.get("web_enabled"):
            return
        secret = os.getenv("DISCORD_CLIENT_SECRET")
        if not secret:
            log_warning(self.bot, "Web UI is enabled but DISCORD_CLIENT_SECRET is missing from .env; not starting it.")
            return
        host, port = config.get("web_host", "127.0.0.1"), int(config.get("web_port", 8080))
        oauth = DiscordOAuth(lambda: self.bot.application_id, secret,
                             config.get("web_public_url") or f"http://localhost:{port}")
        app = create_app(self.bot, oauth, self.sessions, lambda: self.bot.get_cog("MusicCog"), DIST_DIR)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        try:
            await web.TCPSite(self.runner, host, port).start()
        except OSError as e:
            log_error(self.bot, f"Web UI couldn't listen on {host}:{port}: {e}")
            await self.runner.cleanup()
            self.runner = None
            return
        self.public_url = oauth.public_url
        log_info(self.bot, f"Web UI listening on http://{host}:{port} (public URL {oauth.public_url}).")

    async def cog_unload(self):
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None
            self.public_url = None

    @commands.hybrid_command(name="web", help="Get the link to the music web UI.")
    async def web_link(self, ctx: commands.Context):
        """Replies (only to you) with a button that opens the web UI."""
        if self.runner is None:
            await ctx.send("The music web UI isn't turned on.", ephemeral=True, delete_after=10)
            return
        embed = discord.Embed(
            title="YoBot Music", url=self.public_url, color=0x5FCC7A,
            description=("See what's playing, the queue, the play history and stats, and request songs "
                         "from your browser or phone. Log in with Discord; the controls work while "
                         "you're in the bot's voice channel."))
        if self.public_url.startswith("https://"):  # Discord can only fetch the logo from a public address
            embed.set_thumbnail(url=f"{self.public_url}/yobot.png")
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Open YoBot Music", url=self.public_url))
        await ctx.send(embed=embed, view=view, ephemeral=True)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        """Who may use the controls depends on voice channels, so refresh open pages."""
        if self.runner is None:
            return
        state = self.runner.app[KEY_WEB]
        for channel in {before.channel, after.channel} - {None}:
            state.schedule_push(channel.guild.id)


async def setup(bot: commands.Bot):
    await bot.add_cog(WebCog(bot))
