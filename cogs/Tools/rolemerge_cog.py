import discord
from discord.ext import commands
from utils.logger import log_debug, log_error, log_info
import asyncio

class MergeRolesCog(commands.Cog, name="MergeRolesCog", description="A cog for merging roles."):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_command(
        name="mergeroles", 
        help="Merge the first role into the second role.",
        description="Removes the first role from all members and assigns them the second role."
    )
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def mergeroles(self, ctx: commands.Context, role1: discord.Role, role2: discord.Role):
        """
        Merges role1 into role2 by transferring members and deleting role1.
        """
        try:
            # Defer the response to prevent timeout
            await ctx.defer()

            # Check role hierarchy
            if role1 >= ctx.guild.me.top_role:
                await ctx.send(f"I cannot manage the role `{role1.name}` because it is higher than my highest role.")
                return

            if role2 >= ctx.guild.me.top_role:
                await ctx.send(f"I cannot manage the role `{role2.name}` because it is higher than my highest role.")
                return

            if role1 == role2:
                await ctx.send("Both roles are the same. Please specify two different roles to merge.")
                return

            # Fetch all members with role1
            members_with_role1 = role1.members

            if not members_with_role1:
                await ctx.send(f"No members have the role `{role1.name}`. Nothing to merge.")
                return

            log_info(self.bot, f"Starting to merge role '{role1.name}' into role '{role2.name}'. Total members to update: {len(members_with_role1)}")

            success_count = 0
            fail_count = 0

            for member in members_with_role1:
                try:
                    # Remove role1
                    await member.remove_roles(role1, reason=f"Merged into {role2.name} via mergeroles command by {ctx.author}")
                    # Add role2
                    await member.add_roles(role2, reason=f"Merged from {role1.name} via mergeroles command by {ctx.author}")
                    log_debug(self.bot, f"Updated roles for member {member} ({member.id})")
                    success_count += 1

                    # Sleep briefly to respect rate limits
                    await asyncio.sleep(0.5)  # Reduced sleep time for efficiency

                except discord.Forbidden:
                    log_error(self.bot, f"Permission denied when updating roles for member {member} ({member.id}).")
                    fail_count += 1
                except discord.HTTPException as http_exc:
                    log_error(self.bot, f"HTTP error when updating roles for member {member} ({member.id}): {http_exc}")
                    fail_count += 1
                except Exception as e:
                    log_error(self.bot, f"Unexpected error when updating roles for member {member} ({member.id}): {e}")
                    fail_count += 1

            # Attempt to delete role1 after transferring all members
            try:
                await role1.delete(reason=f"Role merged into {role2.name} by {ctx.author}")
                log_info(self.bot, f"Deleted role '{role1.name}' after merging.")
                await ctx.send(f"Successfully merged `{role1.name}` into `{role2.name}` and deleted `{role1.name}`.\n**Successfully Updated Members**: {success_count}\n**Failed to Update Members**: {fail_count}")
            except discord.Forbidden:
                await ctx.send(f"Failed to delete `{role1.name}` due to insufficient permissions.")
                log_error(self.bot, f"Permission denied when trying to delete role '{role1.name}'.")
            except discord.HTTPException as http_exc:
                await ctx.send(f"Failed to delete `{role1.name}` due to an HTTP error.")
                log_error(self.bot, f"HTTP error when trying to delete role '{role1.name}': {http_exc}")
            except Exception as e:
                await ctx.send("An unexpected error occurred while deleting the role. Please check the logs.")
                log_error(self.bot, f"Unexpected error when deleting role '{role1.name}': {e}")

        except commands.MissingPermissions:
            await ctx.send("You do not have permission to manage roles.")
            log_error(self.bot, f"User {ctx.author} lacks manage_roles permission.")
        except commands.BotMissingPermissions:
            await ctx.send("I do not have permission to manage roles.")
            log_error(self.bot, "Bot lacks manage_roles permission.")
        except Exception as e:
            await ctx.send("An unexpected error occurred. Please contact the server administrator.")
            log_error(self.bot, f"Error in mergeroles command: {e}")

    @mergeroles.error
    async def mergeroles_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.BadArgument):
            await ctx.send("One or both roles were not found. Please mention the roles correctly.")
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("Please specify both roles to merge. Usage: `/mergeroles Role1 Role2`.")
        else:
            await ctx.send("An error occurred while processing the command.")
            log_error(self.bot, f"Unhandled error in mergeroles command: {error}")
            
async def setup(bot: commands.Bot):
    try:
        await bot.add_cog(MergeRolesCog(bot))
        log_debug(bot, "MergeRolesCog loaded.")
    except Exception as e:
        log_error(bot, f"Error loading MergeRolesCog: {str(e)}")
