"""Stats charts (matplotlib), rendered in a worker process.

matplotlib is CPU-heavy and holds the GIL; rendering on the event loop's thread
was shown to make audio drift. A separate process keeps the bot responsive.
"""
import asyncio
from concurrent.futures import ProcessPoolExecutor
from io import BytesIO
from typing import Optional

import discord

from utils.discord_helpers import DAY_NAMES

_pool: Optional[ProcessPoolExecutor] = None


def chart_labels_values(data: list, group: str) -> tuple[list, list]:
    """Labels and counts from stats rows. Raises ValueError for an unknown group."""
    if group == 'song':
        return [row[0] for row in data], [row[2] for row in data]       # media_title, count
    if group == 'command':
        return [row[0] for row in data], [row[1] for row in data]       # command_name, count
    if group == 'hour':
        return [f"{int(row[0]):02d}:00" for row in data], [row[1] for row in data]
    if group == 'day':
        return [DAY_NAMES[int(row[0])] for row in data], [row[1] for row in data]
    raise ValueError(f"unknown group {group!r}")


def render_chart(kind: str, data: list, title: str = '', xlabel: str = '', ylabel: str = '',
                 group: str = 'song') -> bytes:
    """Renders a bar or pie chart to PNG bytes. Runs in the worker process."""
    import matplotlib
    matplotlib.use('Agg')  # render to files only; never open a GUI window
    import matplotlib.pyplot as plt

    labels, values = chart_labels_values(data, group)
    if kind == 'bar':
        plt.figure(figsize=(10, 6))
        bars = plt.bar(labels, values, color='skyblue')
        plt.xlabel(xlabel or '')
        plt.ylabel(ylabel or '')
        plt.xticks(rotation=45, ha='right')
        for bar in bars:
            height = bar.get_height()
            plt.text(bar.get_x() + bar.get_width() / 2.0, height + 0.05, int(height), ha='center', va='bottom')
    elif kind == 'pie':
        plt.figure(figsize=(8, 8))
        plt.pie(values, labels=labels, autopct='%1.1f%%', startangle=140)
    else:
        raise ValueError(f"unknown chart kind {kind!r}")
    plt.title(title or '')
    plt.tight_layout()
    buffer = BytesIO()
    plt.savefig(buffer, format='png')
    plt.close()
    return buffer.getvalue()


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(max_workers=1)
    return _pool


def shutdown_chart_pool() -> None:
    """Stops the worker process (on bot shutdown)."""
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


async def send_chart(ctx, kind: str, data: list, title: str = '', xlabel: str = '', ylabel: str = '',
                     group: str = 'song') -> None:
    """Renders a chart off the event loop and sends it to the channel."""
    if not data:
        await ctx.send("No data available to generate the chart.")
        return
    try:
        chart_labels_values(data, group)
    except (ValueError, IndexError):
        await ctx.send("Data format not recognized.")
        return
    loop = asyncio.get_running_loop()
    png = await loop.run_in_executor(_get_pool(), render_chart, kind, data, title, xlabel, ylabel, group)
    await ctx.send(file=discord.File(fp=BytesIO(png), filename=f'{kind}_chart.png'))
