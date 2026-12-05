"""Quotes commands and the paginator's buttons."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cogs.Quotes.quotes_cog import QuotesCog
from conftest import make_ctx, sent_text
from utils.paginator import Paginator


@pytest.fixture
async def cog(bot):
    return QuotesCog(bot)


async def add(cog, title, text='quote text', author='Someone'):
    ctx = make_ctx()
    await cog.add_quote.callback(cog, ctx, title, text, author)
    return sent_text(ctx.send)


async def test_quote_lifecycle(cog):
    ctx = make_ctx()
    await cog.quote.callback(cog, ctx)
    assert sent_text(ctx.send) == 'No quotes found.'
    assert 'Quote ID:** 1' in await add(cog, 'first', 'hello there')
    await cog.get_quote.callback(cog, ctx, 'first')
    assert sent_text(ctx.send) == 'hello there -Someone'
    await cog.quote.callback(cog, ctx)
    assert sent_text(ctx.send) == 'hello there -Someone'
    await cog.del_quote.callback(cog, ctx, None, 'first')
    assert 'Quote deleted' in sent_text(ctx.send)
    await cog.del_quote.callback(cog, ctx, 1, None)
    assert sent_text(ctx.send) == 'No quote found to delete.'
    await cog.del_quote.callback(cog, ctx, None, None)
    assert 'exactly one' in sent_text(ctx.send)


async def test_add_quote_validation(cog):
    assert 'invalid characters' in await add(cog, 'bad', 'ping @everyone')
    assert 'too long' in await add(cog, 'x' * 300)


async def test_list_quotes_single_page_and_paginator(cog):
    ctx = make_ctx()
    await add(cog, 'only')
    await cog.list_quotes.callback(cog, ctx)
    assert ctx.send.call_args.kwargs['embed'].title == 'Quotes'

    for i in range(11):
        await add(cog, f't{i}')
    ctx = make_ctx()
    ctx.send = AsyncMock(return_value=SimpleNamespace(edit=AsyncMock()))
    await cog.list_quotes.callback(cog, ctx)
    kwargs = ctx.send.call_args.kwargs
    view = kwargs['view']
    assert kwargs['embed'].title == 'Quotes - Page 1/2' and isinstance(view, Paginator)

    # discord.py 2.x calls button callbacks as callback(interaction)
    interaction = SimpleNamespace(user=ctx.author,
                                  response=SimpleNamespace(edit_message=AsyncMock(), defer=AsyncMock()))
    buttons = {item.label: item for item in view.children}
    await buttons['Next'].callback(interaction)
    assert interaction.response.edit_message.call_args.kwargs['embed'].title == 'Quotes - Page 2/2'
    await buttons['Next'].callback(interaction)   # last page: just acknowledges
    assert interaction.response.defer.await_count == 1
    await buttons['Previous'].callback(interaction)
    assert view.current_page == 0
    await buttons['Stop'].callback(interaction)
    assert all(item.disabled for item in view.children)
