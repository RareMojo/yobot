import discord
from discord.ext import commands, tasks
from utils.logger import log_debug, log_error, log_info
import asyncio
import re

class NicknameManagerCog(commands.Cog, name="NicknameManagerCog", description="A cog for managing user nickname prefixes."):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_command(
        name="changeprefix",
        help="Change an existing prefix to a new prefix for all users.",
        description="Replaces old_prefix with new_prefix in all user nicknames."
    )
    @commands.has_permissions(manage_nicknames=True)
    @commands.bot_has_permissions(manage_nicknames=True)
    async def changeprefix(self, ctx: commands.Context, old_prefix: str, new_prefix: str):
        """
        Replaces old_prefix with new_prefix in all user nicknames.
        Ensures a space follows the prefix and preserves the original nickname casing.
        """
        try:
            await ctx.defer()  # Defer the response as this might take time

            # Ensure prefixes end with a space
            old_prefix_with_space = old_prefix if old_prefix.endswith(' ') else old_prefix + ' '
            new_prefix_with_space = new_prefix if new_prefix.endswith(' ') else new_prefix + ' '

            # Compile regex for case-insensitive matching of the old prefix
            prefix_pattern = re.compile(rf"^{re.escape(old_prefix_with_space)}", re.IGNORECASE)

            members = ctx.guild.members
            affected_members = [
                member for member in members
                if member.nick and prefix_pattern.match(member.nick)
            ]

            if not affected_members:
                await ctx.send(f"No members have the prefix `{old_prefix_with_space}` in their nicknames.")
                return

            log_info(self.bot, f"Changing prefix from '{old_prefix_with_space}' to '{new_prefix_with_space}' for {len(affected_members)} members.")

            success_count = 0
            fail_count = 0

            for member in affected_members:
                try:
                    # Remove existing prefix (case-insensitive) and add new prefix
                    # This preserves the original casing of the nickname's core part
                    nickname_without_old_prefix = prefix_pattern.sub('', member.nick).strip()
                    new_nick = new_prefix_with_space + nickname_without_old_prefix

                    # Ensure the new nickname is within Discord's limit
                    if len(new_nick) > 32:
                        log_error(self.bot, f"New nickname for {member} exceeds 32 characters. Skipping.")
                        fail_count += 1
                        continue

                    await member.edit(nick=new_nick, reason=f"Changed prefix from {old_prefix_with_space} to {new_prefix_with_space} by {ctx.author}")
                    log_debug(self.bot, f"Changed nickname for {member} to '{new_nick}'.")
                    success_count += 1

                    await asyncio.sleep(1)  # Sleep to respect rate limits

                except discord.Forbidden:
                    log_error(self.bot, f"Permission denied when changing nickname for {member}.")
                    fail_count += 1
                except discord.HTTPException as http_exc:
                    log_error(self.bot, f"HTTP error when changing nickname for {member}: {http_exc}")
                    fail_count += 1
                except Exception as e:
                    log_error(self.bot, f"Unexpected error when changing nickname for {member}: {e}")
                    fail_count += 1

            await ctx.send(f"Prefix changed from `{old_prefix_with_space}` to `{new_prefix_with_space}` for {success_count} members. Failed to update {fail_count} members.")
            log_info(self.bot, f"Prefix change completed: {success_count} succeeded, {fail_count} failed.")

        except commands.MissingPermissions:
            await ctx.send("You do not have permission to manage nicknames.")
            log_error(self.bot, f"User {ctx.author} lacks manage_nicknames permission.")
        except commands.BotMissingPermissions:
            await ctx.send("I do not have permission to manage nicknames.")
            log_error(self.bot, "Bot lacks manage_nicknames permission.")
        except Exception as e:
            await ctx.send("An unexpected error occurred. Please contact the server administrator.")
            log_error(self.bot, f"Error in changeprefix command: {e}")

    @changeprefix.error
    async def changeprefix_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("Please specify both the old prefix and the new prefix. Usage: `/changeprefix [old_prefix] [new_prefix]`.")
        elif isinstance(error, commands.BadArgument):
            await ctx.send("Invalid arguments. Please ensure you're using the correct format.")
        else:
            await ctx.send("An error occurred while processing the command.")
            log_error(self.bot, f"Unhandled error in changeprefix command: {error}")

    @commands.hybrid_command(
        name="addprefix",
        help="Add a prefix to all members of a specified role.",
        description="Adds the specified prefix to the nicknames of all members with the given role."
    )
    @commands.has_permissions(manage_nicknames=True)
    @commands.bot_has_permissions(manage_nicknames=True)
    async def addprefix(self, ctx: commands.Context, prefix: str, role: discord.Role):
        """
        Adds a prefix to the nicknames of all members with the specified role.
        Ensures a space follows the prefix and preserves the original nickname casing.
        """
        try:
            await ctx.defer()

            # Ensure prefix ends with a space
            prefix_with_space = prefix if prefix.endswith(' ') else prefix + ' '

            # Compile regex for case-insensitive matching to prevent duplicates
            prefix_pattern = re.compile(rf"^{re.escape(prefix_with_space)}", re.IGNORECASE)

            members_with_role = role.members

            if not members_with_role:
                await ctx.send(f"No members have the role `{role.name}`. Nothing to update.")
                return

            log_info(self.bot, f"Adding prefix '{prefix_with_space}' to {len(members_with_role)} members with role '{role.name}'.")

            success_count = 0
            fail_count = 0

            for member in members_with_role:
                try:
                    # Avoid adding the prefix multiple times (case-insensitive)
                    if member.nick and prefix_pattern.match(member.nick):
                        log_debug(self.bot, f"Member {member} already has the prefix '{prefix_with_space}'. Skipping.")
                        continue

                    base_nick = member.nick if member.nick else member.name
                    new_nick = prefix_with_space + base_nick  # Preserve original casing

                    if len(new_nick) > 32:
                        log_error(self.bot, f"New nickname for {member} exceeds 32 characters. Skipping.")
                        fail_count += 1
                        continue

                    await member.edit(nick=new_nick, reason=f"Added prefix {prefix_with_space} via addprefix command by {ctx.author}")
                    log_debug(self.bot, f"Added prefix '{prefix_with_space}' to {member}. New nickname: '{new_nick}'.")
                    success_count += 1

                    await asyncio.sleep(1)  # Sleep to respect rate limits

                except discord.Forbidden:
                    log_error(self.bot, f"Permission denied when changing nickname for {member}.")
                    fail_count += 1
                except discord.HTTPException as http_exc:
                    log_error(self.bot, f"HTTP error when changing nickname for {member}: {http_exc}")
                    fail_count += 1
                except Exception as e:
                    log_error(self.bot, f"Unexpected error when changing nickname for {member}: {e}")
                    fail_count += 1

            await ctx.send(f"Added prefix `{prefix_with_space}` to {success_count} members with role `{role.name}`. Failed to update {fail_count} members.")
            log_info(self.bot, f"Add prefix completed: {success_count} succeeded, {fail_count} failed.")

        except commands.MissingPermissions:
            await ctx.send("You do not have permission to manage nicknames.")
            log_error(self.bot, f"User {ctx.author} lacks manage_nicknames permission.")
        except commands.BotMissingPermissions:
            await ctx.send("I do not have permission to manage nicknames.")
            log_error(self.bot, "Bot lacks manage_nicknames permission.")
        except Exception as e:
            await ctx.send("An unexpected error occurred. Please contact the server administrator.")
            log_error(self.bot, f"Error in addprefix command: {e}")

    @addprefix.error
    async def addprefix_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("Please specify both the prefix and the role. Usage: `/addprefix [prefix] @role`.")
        elif isinstance(error, commands.BadArgument):
            await ctx.send("Invalid arguments. Please ensure you're mentioning the role correctly.")
        else:
            await ctx.send("An error occurred while processing the command.")
            log_error(self.bot, f"Unhandled error in addprefix command: {error}")

    @commands.hybrid_command(
        name="removeprefix",
        help="Remove a prefix from all members of a specified role.",
        description="Removes the specified prefix from the nicknames of all members with the given role."
    )
    @commands.has_permissions(manage_nicknames=True)
    @commands.bot_has_permissions(manage_nicknames=True)
    async def removeprefix(self, ctx: commands.Context, prefix: str, role: discord.Role):
        """
        Removes a prefix from the nicknames of all members with the specified role.
        Ensures a space follows the prefix and preserves the original nickname casing.
        """
        try:
            await ctx.defer()

            # Ensure prefix ends with a space
            prefix_with_space = prefix if prefix.endswith(' ') else prefix + ' '

            # Compile regex for case-insensitive matching of the prefix
            prefix_pattern = re.compile(rf"^{re.escape(prefix_with_space)}", re.IGNORECASE)

            members_with_role = role.members

            if not members_with_role:
                await ctx.send(f"No members have the role `{role.name}`. Nothing to update.")
                return

            log_info(self.bot, f"Removing prefix '{prefix_with_space}' from {len(members_with_role)} members with role '{role.name}'.")

            success_count = 0
            fail_count = 0

            for member in members_with_role:
                try:
                    if not member.nick or not prefix_pattern.match(member.nick):
                        log_debug(self.bot, f"Member {member} does not have the prefix '{prefix_with_space}'. Skipping.")
                        continue

                    # Remove the prefix and the following space, preserving original casing
                    nickname_without_prefix = prefix_pattern.sub('', member.nick).strip()
                    new_nick = nickname_without_prefix if nickname_without_prefix else None  # Remove nickname if empty

                    if new_nick and len(new_nick) > 32:
                        log_error(self.bot, f"New nickname for {member} exceeds 32 characters. Skipping.")
                        fail_count += 1
                        continue

                    await member.edit(nick=new_nick, reason=f"Removed prefix {prefix_with_space} via removeprefix command by {ctx.author}")
                    log_debug(self.bot, f"Removed prefix '{prefix_with_space}' from {member}. New nickname: '{new_nick}'.")
                    success_count += 1

                    await asyncio.sleep(1)  # Sleep to respect rate limits

                except discord.Forbidden:
                    log_error(self.bot, f"Permission denied when changing nickname for {member}.")
                    fail_count += 1
                except discord.HTTPException as http_exc:
                    log_error(self.bot, f"HTTP error when changing nickname for {member}: {http_exc}")
                    fail_count += 1
                except Exception as e:
                    log_error(self.bot, f"Unexpected error when changing nickname for {member}: {e}")
                    fail_count += 1

            await ctx.send(f"Removed prefix `{prefix_with_space}` from {success_count} members with role `{role.name}`. Failed to update {fail_count} members.")
            log_info(self.bot, f"Remove prefix completed: {success_count} succeeded, {fail_count} failed.")

        except commands.MissingPermissions:
            await ctx.send("You do not have permission to manage nicknames.")
            log_error(self.bot, f"User {ctx.author} lacks manage_nicknames permission.")
        except commands.BotMissingPermissions:
            await ctx.send("I do not have permission to manage nicknames.")
            log_error(self.bot, "Bot lacks manage_nicknames permission.")
        except Exception as e:
            await ctx.send("An unexpected error occurred. Please contact the server administrator.")
            log_error(self.bot, f"Error in removeprefix command: {e}")

    @removeprefix.error
    async def removeprefix_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("Please specify both the prefix and the role. Usage: `/removeprefix [prefix] @role`.")
        elif isinstance(error, commands.BadArgument):
            await ctx.send("Invalid arguments. Please ensure you're mentioning the role correctly.")
        else:
            await ctx.send("An error occurred while processing the command.")
            log_error(self.bot, f"Unhandled error in removeprefix command: {error}")

async def setup(bot: commands.Bot):
    try:
        await bot.add_cog(NicknameManagerCog(bot))
        log_debug(bot, "NicknameManagerCog loaded.")
    except Exception as e:
        log_error(bot, f"Error loading NicknameManagerCog: {str(e)}")
