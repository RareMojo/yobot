import math

import discord
from discord.ext import commands

from utils.logger import log_debug, log_info
from utils.paginator import Paginator

SCHEMA = '''
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    quote_title TEXT NOT NULL,
    quote TEXT NOT NULL,
    author TEXT NOT NULL,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_quotes_guild_id ON quotes (guild_id);
'''

INVALID_CHARS = ['@', '#', ':', '`', '>', '<', '&']
MAX_LENGTHS = {'quote title': 256, 'quote': 2000, 'author name': 256}
QUOTES_PER_PAGE = 10

# Database errors are logged and answered by CoreCog.on_command_error.


class QuotesCog(commands.Cog, name="QuotesCog", description="A cog for managing quotes."):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.bot.db.executescript(SCHEMA)

    @commands.hybrid_command(name="quote", help="Get a random quote from the database.")
    async def quote(self, ctx: commands.Context):
        """Get a random quote from the database."""
        row = await self.bot.db.afetchone(
            'SELECT quote, author FROM quotes WHERE guild_id = ? ORDER BY RANDOM() LIMIT 1', (ctx.guild.id,))
        await ctx.send(f"{row[0]} -{row[1]}" if row else "No quotes found.")

    @commands.hybrid_command(name="getquote", help="Get a quote from the database by title.")
    async def get_quote(self, ctx: commands.Context, quote_title: str):
        """Fetch a quote from the database by title."""
        row = await self.bot.db.afetchone(
            'SELECT quote, author FROM quotes WHERE quote_title = ? AND guild_id = ?', (quote_title, ctx.guild.id))
        await ctx.send(f"{row[0]} -{row[1]}" if row else "No quote found.")

    @commands.hybrid_command(name="addquote", help="Add a quote to the database.")
    async def add_quote(self, ctx: commands.Context, quote_title: str, quote: str, author: str):
        """Add a quote to the database."""
        if not all([quote_title, quote, author]):
            await ctx.send("Please provide a quote title, quote, and author.", delete_after=12)
            return

        fields = {'quote title': quote_title, 'quote': quote, 'author name': author}
        for field_name, field_value in fields.items():
            if len(field_value) > MAX_LENGTHS[field_name]:
                await ctx.send(f"{field_name.capitalize()} is too long. Please keep it under {MAX_LENGTHS[field_name]} characters.", delete_after=12)
                return
            if any(char in field_value for char in INVALID_CHARS):
                await ctx.send(f"{field_name.capitalize()} contains invalid characters. Please remove them.", delete_after=12)
                return

        quote_id = await self.bot.db.aexecute(
            'INSERT INTO quotes (guild_id, user_id, user_name, quote_title, quote, author) VALUES (?, ?, ?, ?, ?, ?)',
            (ctx.guild.id, ctx.author.id, ctx.author.display_name, quote_title, quote, author))
        await ctx.send(f"Quote added for {author} by {ctx.author.mention} with title: {quote_title}\n**Quote ID:** {quote_id}")
        log_info(self.bot, f"Quote added by {ctx.author}.")

    @commands.hybrid_command(name="delquote", help="Delete a quote from the database by id or title.")
    @commands.has_guild_permissions(manage_messages=True)
    async def del_quote(self, ctx: commands.Context, quote_id: int = None, quote_title: str = None):
        """Delete a quote from the database by id or title."""
        if (quote_id is None) == (quote_title is None):
            await ctx.send("Please provide exactly one of quote id or title.", delete_after=12)
            return

        if quote_id is not None:
            deleted = await self.bot.db.aexecute_rowcount(
                'DELETE FROM quotes WHERE id = ? AND guild_id = ?', (quote_id, ctx.guild.id))
        else:
            deleted = await self.bot.db.aexecute_rowcount(
                'DELETE FROM quotes WHERE quote_title = ? AND guild_id = ?', (quote_title, ctx.guild.id))

        if deleted == 0:
            await ctx.send("No quote found to delete.")
            return
        await ctx.send(f"**Quote deleted.**\n\nRemoved: `{quote_id if quote_id is not None else quote_title}`")
        log_info(self.bot, f"Quote deleted by {ctx.author}.")

    @commands.hybrid_command(name="listquotes", help="List all quotes in a list by id and title.")
    async def list_quotes(self, ctx: commands.Context):
        """Lists quotes by id and title; more than 10 get page buttons."""
        quotes = await self.bot.db.afetchall(
            'SELECT id, quote_title FROM quotes WHERE guild_id = ?', (ctx.guild.id,))
        if not quotes:
            await ctx.send("No quotes found.")
            return

        total_pages = math.ceil(len(quotes) / QUOTES_PER_PAGE)
        pages = [
            "\n".join(f"**{qid}** - {title}" for qid, title in quotes[i * QUOTES_PER_PAGE:(i + 1) * QUOTES_PER_PAGE])
            for i in range(total_pages)
        ]
        if total_pages == 1:
            await ctx.send(embed=discord.Embed(title="Quotes", description=pages[0], color=discord.Color.blue()))
        else:
            await Paginator(ctx, pages, title="Quotes").start()


async def setup(bot: commands.Bot):
    await bot.add_cog(QuotesCog(bot))
    log_debug(bot, "QuotesCog loaded.")
