import discord, hashlib, logging, psutil, random, re, time, traceback
from datetime import datetime
from discord import commands
from discord.ext.commands import Cog
from time import perf_counter

from BackgroundPingu.bot.main import BackgroundPingu
from BackgroundPingu.bot import ocr
from loghelper.issues.builder import IssueBuilder
from loghelper.issues.checker import IssueChecker
from loghelper import parser
from loghelper.config import *
from BackgroundPingu.bot.ui import views

logger = logging.getLogger(__name__)
process = psutil.Process()

class Core(Cog):
    def __init__(self, bot: BackgroundPingu) -> None:
        super().__init__()
        self.bot = bot
        self._recent_messages: dict[bytes, float] = {}
    
    @staticmethod
    def _key(user_id: int, channel_id: int) -> bytes:
        return hashlib.blake2b(
            f"{user_id}\0{channel_id}".encode("utf-8"),
            digest_size=16,
        ).digest()

    def _is_first_message(self, user_id: int, channel_id: int) -> bool:
        key = self._key(user_id, channel_id)
        now = time.monotonic()
        self._recent_messages = {
            key: expiry
            for key, expiry in self._recent_messages.items()
            if expiry > now
        }

        is_first_message = key not in self._recent_messages
        # check for messages within the last 30 min
        self._recent_messages[key] = now + 30 * 60
        return is_first_message
    
    async def get_logs_from_message(self, msg: discord.Message, include_content=False):
        link_pattern = LINK_PATTERN
        matches = re.findall(link_pattern, msg.content)
        if len(msg.attachments) > 0:
            for attachment in msg.attachments:
                matches.append(attachment.url)
        matches = list(dict.fromkeys(matches))  # deduplicate while preserving order
        if len(matches) > 3: matches = random.sample(matches, 3)

        logs = [(
            match.split("?ex")[0].split("?backend")[0],
            parser.Log.from_link(link=match),
        ) for match in matches]
        logs = [(link, log) for (link, log) in logs if not log is None]
        logs = sorted(logs, key=lambda x: len(x[1]._content), reverse=True) # check the longest logs first
        if include_content:
            content = msg.content
            # import time
            # start = time.time()
            # ocr_text = await ocr.extract_text(msg)
            # end = time.time()
            # print("\n\n")
            # print(f"OCR: '{ocr_text}'")
            # print(f"OCR time: {end - start}s")
            # if ocr_text:
            #     content = f"{content}\n{ocr_text}" if content else ocr_text
            logs.append(("message", parser.Log(content)))

        return logs
    
    async def check_log(
        self,
        msg: discord.Message,
        include_content: bool = False,
        uid: int | None = None,
        first_message: bool = False,
    ):
        if uid is None: uid = msg.author.id
        if (not include_content
            and not msg.author.id in IGNORED_USERS
            and any(msg.channel.id in [t[1], t[2]] for t in SERVER_SUPPORT_BOT_CHANNEL_IDS)
        ):
            include_content = True

        start = perf_counter()
        found_result = False
        result = {
            "text": None,
            "embed": None,
            "view": None
        }
        logs = await self.get_logs_from_message(msg, include_content)
        size = sum(len(log._content) for link, log in logs if link != "message")
        
        for link, log in logs:
            try:
                results = IssueChecker(
                    log,
                    link,
                    msg.guild.id if not msg.guild is None else None,
                    msg.channel.id if not msg.channel is None else None,
                    msg.author.id if not msg.author is None else None,
                    "discord",
                    message_content=msg.content,
                    first_message=first_message,
                ).check()
                if results.has_values():
                    messages = results.build()
                    result["embed"] = await self.build_embed(results, messages, msg)
                    result["view"] = views.Paginator(messages, results, msg)
                    found_result = True
            except Exception as e:
                error = "".join(traceback.format_exception(e))
                result["text"] = f"```\n{error}\n```\n<@695658634436411404> :bug:"
                found_result = True
            if found_result: break
        
        if size:
            logger.info(
                f"Parsed {sum(1 for link, log in logs if link != 'message')} logs from {uid}: "
                f"{size / 1024:.0f} KB, "
                f"{perf_counter() - start:.2f}s, "
                f"{process.memory_info().rss / 1024**2:.1f} MB RSS"
            )
        return result
    
    async def get_settings(self, msg: discord.Message, uid: int | None = None) -> tuple[str, bool]:
        if uid is None: uid = msg.author.id
        start = perf_counter()
        found_result = False
        result = None
        
        logs = await self.get_logs_from_message(msg, include_content=False)

        for link, log in logs:
            try:
                reply, success = IssueChecker(
                    log,
                    link,
                    msg.guild.id if not msg.guild is None else None,
                    msg.channel.id if not msg.channel is None else None,
                    msg.author.id if not msg.author is None else None,
                    "discord",
                ).seedqueue_settings()
                if success:
                    result = reply
                    found_result = True
            except Exception as e:
                error = "".join(traceback.format_exception(e))
                result = f"```\n{error}\n```\n<@695658634436411404> :bug:"
                found_result = True
            if found_result: break
        
        if logs:
            size = sum(len(log._content) for link, log in logs)
            logger.info(
                f"Parsed {len(logs)} logs from {uid}: "
                f"{size / 1024:.0f} KB, "
                f"{perf_counter() - start:.2f}s, "
                f"{process.memory_info().rss / 1024**2:.1f} MB RSS"
            )
        return (result, found_result)

    async def build_embed(self, results: IssueBuilder, messages: list[str], msg: discord.Message):
        if len(messages) > 0:
            title = f"{results.amount} Issue{'s' if results.amount > 1 else ''} Found:"
        else:
            title = "0 Issues Found."
            messages = [""]
        embed = discord.Embed(
            title=title,
            description=messages[0],
            color=0xFFFFFF,
            timestamp=datetime.now()
        )
        embed.set_author(name=msg.author.name, icon_url=msg.author.avatar.url if msg.author.avatar is not None else "")
        footer = []
        if len(messages) > 1:
            footer.append(f"Page 1/{len(messages)}")
        if len(results.footer) > 0:
            footer.append(results.footer)
        footer = " • ".join(footer)
        embed.set_footer(text=footer)
        return embed
    
    def should_reply(self, result: dict):
        return not result["text"] is None or (not result["embed"] is None and not result["view"] is None)

    @Cog.listener()
    async def on_message(self, msg: discord.Message):
        if msg.author.id == self.bot.user.id:
            return
        first_message = self._is_first_message(msg.author.id, msg.channel.id)
        if re.compile(IGNORE_FLAG).search(msg.content):
            return
        result = await self.check_log(msg, first_message=first_message)
        if self.should_reply(result):
            try:
                # discord has a 2000 character limit
                if isinstance(result["text"], str) and len(result["text"]) > 1950:
                    # keep the first and last 900 characters
                    result["text"] = result["text"][:900] + "\n\n...\n\n" + result["text"][-900:]
                await msg.reply(content=result["text"], embed=result["embed"], view=result["view"])
            except discord.errors.Forbidden: pass
    
    @commands.message_command(name="Delete this bot's message")
    async def delete_reply_cmd(self, ctx: discord.ApplicationContext, msg: discord.Message):
        if msg.author.id != self.bot.user.id:
            return await ctx.response.send_message(":x: **This command is only for deleting messages sent by this bot.**", ephemeral=True)

        if msg.interaction_metadata is not None and msg.interaction_metadata.type == discord.InteractionType.application_command:
            # slash commands
            if msg.interaction_metadata.user.id != ctx.author.id:
                return await ctx.response.send_message(":x: **You can only delete your own command responses.**", ephemeral=True)
        else:
            # replies
            if msg.reference is None or msg.reference.message_id is None:
                return await ctx.response.send_message(":x: **This message isn't a reply or a command response.**", ephemeral=True)

            try:
                original = await msg.channel.fetch_message(msg.reference.message_id)
            except discord.NotFound:
                return await ctx.response.send_message(":x: **The original message could not be found.**", ephemeral=True)

            if original.author.id != ctx.author.id:
                return await ctx.response.send_message(":x: **You can only delete bot replies to your own messages.**", ephemeral=True)
        
        try:
            await msg.delete()
        except discord.Forbidden:
            return await ctx.response.send_message(":x: **I don't have permission to delete this message.**", ephemeral=True)
        except discord.NotFound:
            return await ctx.response.send_message(":x: **This message has already been deleted?**", ephemeral=True)

        return await ctx.response.send_message(":white_check_mark: **Deleted.**", ephemeral=True)
    
    @commands.message_command(name="Check Log")
    async def check_log_cmd(self, ctx: discord.ApplicationContext, msg: discord.Message):
        result = await self.check_log(msg, uid=ctx.author.id, include_content=True)
        if self.should_reply(result):
            return await ctx.response.send_message(content=result["text"], embed=result["embed"], view=result["view"])
        return await ctx.response.send_message(":x: **No log or no issues found in this message.**", ephemeral=True)
    
    @commands.message_command(name="Recommend Settings")
    async def recommend_settings_cmd(self, ctx: discord.ApplicationContext, msg: discord.Message):
        reply, found_result = await self.get_settings(msg, uid=ctx.author.id)
        if found_result:
            return await ctx.response.send_message(content=reply)
        return await ctx.response.send_message("❌ **No log found in this message.**", ephemeral=True)

def setup(bot: BackgroundPingu):
    bot.add_cog(Core(bot))
