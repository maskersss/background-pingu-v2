import asyncio, discord, hashlib, io, json, logging, psutil, re, requests, sqlite3, time, traceback
from contextlib import contextmanager, closing
from datetime import datetime, timezone, timedelta
from discord import commands
from discord.ext.commands import Cog
from typing import Literal
from pathlib import Path

from BackgroundPingu.bot.main import BackgroundPingu
from loghelper.issues.builder import IssueBuilder
from loghelper.issues.checker import IssueChecker
from loghelper import parser
from loghelper.config import *

logger = logging.getLogger(__name__)
process = psutil.Process()

COMMAND_USAGE_DB = Path(__file__).resolve().parents[2] / "command_usage.db"

class Tips(Cog):
    def __init__(self, bot: BackgroundPingu) -> None:
        super().__init__()
        self._ratelimits: dict[bytes, float] = {}
        self._lock = asyncio.Lock()
        self.bot = bot

    @staticmethod
    @contextmanager
    def _usage_db():
        COMMAND_USAGE_DB.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(COMMAND_USAGE_DB, timeout=1)) as db:
            with db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS command_usage (
                        date TEXT NOT NULL,
                        command TEXT NOT NULL,
                        count INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (date, command)
                    )
                """)
                yield db

    def _record_command(self, command: str):
        today = datetime.now(timezone.utc).date().isoformat()

        with self._usage_db() as db:
            db.execute("""
                INSERT INTO command_usage (date, command, count)
                VALUES (?, ?, 1)
                ON CONFLICT (date, command)
                DO UPDATE SET count = count + 1
            """, (today, command))
    
    def _get_command_usage(self, days: int) -> dict[str, int]:
        today = datetime.now(timezone.utc).date()
        since = today - timedelta(days=days) if days else datetime.min.date()

        with self._usage_db() as db:
            return dict(db.execute("""
                SELECT command, SUM(count)
                FROM command_usage
                WHERE date >= ? AND date < ?
                GROUP BY command
            """, (since.isoformat(), today.isoformat())))

    async def _tag_stats(
        self,
        ctx: discord.ApplicationContext,
        period: Literal["30 days", "180 days", "All time"],
    ):
        days = {"30 days": 30, "180 days": 180, "All time": 0}[period]
        ephemeral = any(ctx.channel_id == cid for _, cid, _ in SERVER_SUPPORT_BOT_CHANNEL_IDS)

        try:
            usage = await asyncio.to_thread(self._get_command_usage, days)
        except Exception:
            logger.exception("Failed to get tag usage stats")
            return await self._respond(ctx, "Failed to get tag usage stats", ephemeral=True)

        for command in self.get_commands():
            if isinstance(command, discord.SlashCommand):
                usage.setdefault(command.name, 0)

        usage = dict(sorted(usage.items(), key=lambda item: (-item[1], item[0])))
        file = discord.File(
            io.BytesIO(json.dumps(usage, indent=4).encode("utf-8")),
            filename = "tag_stats.json",
        )

        return await self._respond(ctx, "", ephemeral=ephemeral, file=file)
    
    @staticmethod
    def likely_os(server_id: int | None) -> Literal["Linux", "Windows", "macOS"]:
        if server_id == 1095808506239651942: # linuxcord
            return "Linux"
        if server_id == 1115090280719339520: # maccord
            return "macOS"
        return "Windows"
    
    @staticmethod
    def _key(channel_id: int, text: str) -> bytes:
        return hashlib.blake2b(
            f"{channel_id}\0{text}".encode("utf-8"),
            digest_size=16,
        ).digest()

    async def _should_ratelimit(self, channel_id: int, text: str) -> bool:
        key = self._key(channel_id, text)
        async with self._lock:
            now = time.monotonic()
            self._ratelimits = {
                key: expiry
                for key, expiry in self._ratelimits.items()
                if expiry > now
            }
            if key in self._ratelimits:
                return True
            self._ratelimits[key] = now + COMMAND_DELAY
            return False

    async def _respond(self, ctx, text, mention=None, *, ephemeral=False, ratelimit=True, file=None):
        if any(ctx.channel_id == cid for _, cid, _ in SERVER_SUPPORT_BOT_CHANNEL_IDS):
            try:
                await asyncio.to_thread(self._record_command, ctx.command.name)
            except Exception:
                logger.exception("Failed to record command usage")
        if not ephemeral and ratelimit:
            if await self._should_ratelimit(ctx.channel_id, text):
                text = "This exact command was just sent in this channel."
                ephemeral = True
                file = None
        if mention:
            text = f"{mention.mention}\n{text}"
        return await ctx.respond(text, ephemeral=ephemeral, file=file)
    
    @commands.slash_command(name="recommend_settings", description="Gives recommended settings for SeedQueue based on a log.")
    async def recommend_settings(
        self,
        ctx: discord.ApplicationContext,
        log: discord.Option(str, required=False),
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        if log is None:
            text = "Please get a link to the log and provide it as a command parameter for this command[:](https://cdn.discordapp.com/attachments/531598137790562305/575381000398569493/unknown.png)"
            return await self._respond(ctx, text, mention)

        match = re.search(LINK_PATTERN, log)
        if match is None:
            text = "No pastee.dev or mclo.gs link found. Please get a link to the log and provide it as a command parameter for this command[:](https://cdn.discordapp.com/attachments/531598137790562305/575381000398569493/unknown.png)"
            if ctx.channel_id == 1271835972912545904: text += "\n_If you're still confused, you should ask in https://discord.com/channels/1262887973154848828/1262901524619595887._"
            return await self._respond(ctx, text, mention)

        link = match.group(0)
        start = time.perf_counter()
        (link, log) = (link.split("?ex")[0], parser.Log.from_link(link=link, timeout=2))
        if log is None:
            text = "The link you provided is not valid. Please get a link to the log and provide it as a command parameter for this command[:](https://cdn.discordapp.com/attachments/531598137790562305/575381000398569493/unknown.png)"
            if ctx.channel_id == 1271835972912545904: text += "\n_If you're still confused, you should ask in https://discord.com/channels/1262887973154848828/1262901524619595887._"
            return await self._respond(ctx, text, mention)

        text, success = IssueChecker(
            log,
            link,
            ctx.guild_id,
            ctx.channel_id,
            ctx.author.id,
            "discord",
        ).seedqueue_settings()
        logger.info(
            f"Parsed 1 log from {ctx.author.id}: "
            f"{len(log._content) / 1024:.0f} KB, "
            f"{time.perf_counter() - start:.2f}s, "
            f"{process.memory_info().rss / 1024**2:.1f} MB RSS"
        )
        
        if not success:
            if re.fullmatch(LINK_PATTERN, log._content.strip()):
                text = "❌ You uploaded a link to the log instead of a log. Press the `Copy` button instead of the `Upload` button to copy the log, and **not** the link to it."
            else:
                text = "❌ The link you provided is not a valid log. Please get a link to the log and provide it as a command parameter by uploading it from your launcher[:](https://cdn.discordapp.com/attachments/531598137790562305/575381000398569493/unknown.png)"
            if ctx.channel_id == 1271835972912545904: text += "\n_If you're still confused, you should ask in https://discord.com/channels/1262887973154848828/1262901524619595887._"
        
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="fabric", description="A guide on how to install Fabric.")
    async def fabric(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        launcher: discord.Option(str, choices=["MultiMC / Prism", "MCSR Launcher", "Official Launcher", "All"], required=False, default="All"),
    ):
        text = "For your mods to work, you need to install Fabric Loader."
        if launcher in ["MultiMC / Prism", "All"]: text += "\n- For MultiMC and Prism Launcher, see the image how to do that[.](https://i.imgur.com/ZR6UJCA.png)"
        if launcher in ["MCSR Launcher", "All"]: text += "\n- For MCSR Launcher, you can install Fabric by right clicking your instance and doing `Edit Instance > Version > Change Version`."
        if launcher in ["Official Launcher", "All"]: text += """\n- For official Minecraft Launcher, follow the instructions [**here**](<https://wiki.fabricmc.net/player:tutorials:install_mcl:windows>), up to step 3. Do **NOT** install Fabric API."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="fastloot", description="Gives links to fastloot guides.")
    async def fastloot(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """### Guides on different types of fastlooting:

* RSG Fastlooting: <https://www.youtube.com/watch?v=ebd3q3HNnQA>
* SSG Fastlooting: <https://www.youtube.com/watch?v=uZC_XE1t5yQ>"""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="log", description="Shows how to send a log.")
    async def log(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        launcher: discord.Option(str, choices=["MultiMC", "Prism", "Modrinth App", "Other", "Prism (launcher log)"], required=False, default="MultiMC"),
    ):
        if launcher == "MultiMC": link = "https://i.imgur.com/MfrJwcM.png"
        elif launcher == "Prism": link = "https://i.imgur.com/b8HOzdP.png"
        elif launcher == "Modrinth App": link = "https://media.discordapp.net/attachments/727673359860760627/1446445444732420179/image.png"
        elif launcher == "Prism (launcher log)": link = "https://i.imgur.com/Te1GYuD.png"
        else: link = "https://media.discordapp.net/attachments/433058639956410383/1061333462826614844/image.png"
        text = f"Please send a log by following this image[:]({link})"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="mmclog", description="Shows how to send a log on MultiMC/Prism Launcher.")
    async def mmclog(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        return await self.log(ctx, launcher="MultiMC", mention=mention)

    @commands.slash_command(name="borderless", description="Explains how to run Minecraft as a borderless window.")
    async def borderless(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """:information_source: Make sure to **disable fullscreen** in `Options ➔ Video Settings` and `Options ➔ Book & Quill ➔ StandardSettings`
* If you're using [Toolscreen](<https://github.com/jojoe77777/Toolscreen/releases/latest>) (recommended): `Ctrl+I` to open the menu, enable **Auto-Borderless** in `Basic ➔ Other ➔ Window Hotkeys`, then click the **Go Borderless** button once.
* Otherwise, if you're using [Jingle](<https://github.com/DuncanRuns/Jingle/releases/latest>): click **Go Borderless**.
* Otherwise, you may download this [application to run Minecraft as a borderless window](<https://github.com/Mr-Technician/BorderlessMinecraft/releases/latest>)."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="mcsr", description="Explains that MCSR != Ranked.")
    async def mcsr(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """"MCSR" is short for "minecraft speedrunning", and is usually used to refer to the minecraft speedrunning community.
If you're referring to the mod that allows people to speedrun 1v1, that's __**not**__ "MCSR", but "MCSR Ranked" or "Ranked" for short <:Okayge:796454436427005984>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="onedrive", description="Explains that OneDrive is bad.")
    async def onedrive(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """OneDrive can mess with your game files to save space, and this can lead to issues. If your launcher folder is located in OneDrive, you should move it out to a different folder, for example to "C:/MultiMC/".
If you want to unlink OneDrive, follow [this link](<https://support.microsoft.com/en-au/office/turn-off-disable-or-uninstall-onedrive-f32a17ce-3336-40fe-9c38-6efb09f944b0>)."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="oneshot", description="Links guides for killing the dragon with a single arrow.")
    async def oneshot(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """<https://youtu.be/717kfB39gjQ> - original oneshot tutorial with lots of detail on underlying mechanics, but outdated for specific technique. worth watching if you want to understand the mechanics.
https://youtu.be/R3iebSGQPkU - damageless oneshot tutorial, light on details but explains the technique that is best for regular speedruns.
-# <https://youtu.be/jFNXJIXuDj0> - rsg damageless
-# [zero oneshot tutorial](<https://youtu.be/15zK6zejNAk>) - only applicable for ranked weekly race and doesn't explain mechanics."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="regions", description="Gives an infographic about structure regions.")
    async def regions(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """https://cdn.discordapp.com/attachments/83066801105145856/1033984974614962286/1.16.1_Regions.png"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="ahk", description="Gives a guide to rebind keys using AutoHotkey.")
    async def ahk(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """To rebind keys, you can download AutoHotkey (<https://www.autohotkey.com/>, **make sure to get version 1.1**) and create a file with your desired key bindings. For instance, if you want to swap the keys "F3" and "r", you can create a file and name it *something*.ahk with the following content:
```ahk
#IfWinActive Minecraft
*F3::r
*r::F3```Launch the file, and the input of keys "F3" and "r" will be swapped (which means pressing "r" will open the debug menu).
You can customize the key bindings as desired, see this for help: <https://www.autohotkey.com/docs/v1/KeyList.htm> 

**Rebind Rules**
You may remap keys using external programs, but:
• Each game input may have only one key, and each key may cause only one game input
• F3 shortcuts (such as F3+C, Shift+F3, etc.) can't be bound to a single button
• Inputs must be buttons - no scrolling the scroll-wheel or similar
• Rebinding "Attack/Destroy" or "Use Item/Place Block" to a keyboard button in order to abuse as an autoclicker is not allowed"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="rebind", description="Gives a guide to rebind keys using Toolscreen.")
    async def rebind(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        cmd_prefix = "/"
        in_channel = ""
        for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if ctx.guild_id == server_id and not bot_cid is None:
                in_channel = f" in <#{bot_cid}>"
                cmd_prefix = "!!" if ctx.guild_id == 83066801105145856 else "/"
                break
        
        text = f"""• To rebind keys on Windows, install [Toolscreen](<https://www.youtube.com/watch?v=YqS-fxPx_jo>)
• In Toolscreen, navigate to Advanced  ➔ Inputs  ➔ Keyboard  ➔ Open Keyboard Layout
• Rebind keys by right-clicking. A more detailed rebind tutorial is available [here](<https://youtu.be/LG13ljK9RPs?t=486>) (timestamped)

If you are on Mac or Linux, type `{cmd_prefix}mac` or `{cmd_prefix}linux`{in_channel} for other resources.

**Rebind Rules**
You may remap keys using external programs, but:
• Each game input may have only one key, and each key may cause only one game input
• F3 shortcuts (such as F3+C, Shift+F3, etc.) can't be bound to a single button
• Inputs must be buttons - no scrolling the scroll-wheel or similar
• Rebinding "Attack/Destroy" or "Use Item/Place Block" to a keyboard button in order to abuse as an autoclicker is not allowed

For other uses, see [AutoHotkey](https://discord.com/channels/83066801105145856/433058639956410383/1483327618622165103)."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="narrator", description="Gives a guide to disable the narrator on MultiMC/Prism.")
    async def narrator(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Disabling the narrator hotkey:
* If this is an MCSR Ranked instance: Go to the Ranked main menu ⟶ **Settings** and set "Narrator Hotkey" to **OFF**.
* Otherwise, if you're using [Toolscreen](<https://github.com/jojoe77777/Toolscreen/releases/latest>): **Ctrl+I** to open the menu, then go to **Advanced** ⟶ **Hotkeys** ⟶ **Add New Hotkey** ⟶ choose **Ctrl+B** and tick "Block key from game".
  * Note that this prevents **Ctrl+B** from being sent to the game at all. If you still require that input to be functional (e.g. you have **B** bound to **Drop item** and would like to drop a stack of an item without toggling the narrator), see the guide below instead.
* Otherwise, follow this guide (for MultiMC / Prism Launcher): https://discord.com/channels/83066801105145856/405839885509984256/1412190230655799337"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="new", description="Provides a comprehensive guide to start learning speedrunning.")
    async def new(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = ""
        if ctx.guild_id != 1056779246728658984:  # rankedcord
            text += """The most popular category/version to run is 1.16.1 Any% Random Seed Glitchless, so we're assuming you're planning to run this category.\n\n"""
        text += """Follow this video for a tutorial to set up Minecraft for speedrunning: <https://youtu.be/l-q-_4R8_6M>. It goes through everything from setting up Prism Launcher to installing mods and practice maps, so it's highly recommended to watch this first.

The most important things to learn when starting out are bastion routes and one-cycling – see the below guide.

In general, it's a good idea to watch top runs and top runners' streams to get a feel of how a speedrun goes. Here's a full comprehensive guide: <https://metafy.gg/guides/view/ultimate-minecraft-speedrun-guide-cIzfjeTmwOm>, but since it covers a lot of strategies it may seem overwhelming at first, so take it easy."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="tandem", description="Links MCSR Tandem, a mod to play 2v2 coop similar to MCSR Ranked.")
    async def tandem(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """MCSR Tandem is a mod (currently closed beta) which allows duos to 2v2, similar to MCSR Ranked.
Website: <https://mcsrtandem.com>
Modrinth: <https://modrinth.com/mod/mcsr-tandem>
Discord: https://discord.com/invite/sHY3G68rvj"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="tutorial", description="Links Couriway's Metafy guide.")
    async def tutorial(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Couriway's Metafy guide is a free comprehensive guide to getting into speedrunning: <https://metafy.gg/guides/view/ultimate-minecraft-speedrun-guide-cIzfjeTmwOm>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="jarfix", description="Explains how to fix jar files not opening.")
    async def jarfix(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """If you're having issues with .jar programs on Windows, download and run **Jarfix.exe** from <https://github.com/qMaxXen/Jarfix/releases/latest> .
-# ⚠️ This is a different program from the Jarfix commonly found elsewhere, e.g. Google. We strongly recommend using the program linked above."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="folderinafolder", description="Explains the correct practice map folder structure.")
    async def folderinafolder(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://cdn.discordapp.com/attachments/433058639956410383/1195805874120314941/image.png"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="java", description="Gives a guide to update Java.")
    async def java(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        launcher: discord.Option(str, choices=["Prism", "MultiMC", "Modrinth App", "Official Launcher", "MCSR Launcher", "All"], required=False, default="All"),
        os: discord.Option(str, choices=["Windows", "Linux", "macOS"], required=False, default=None),
        java_25: discord.Option(bool, "Whether to link the guide for Java 25", choices=[True, False], required=False, default=False),
    ):
        if os is None:
            os = self.likely_os(ctx.guild_id)
        
        text = ""

        if launcher == "Official Launcher":
            text += f"We do not recommend using the official Minecraft launcher since it is [tedious](<https://bit.ly/updatejavamc>) to switch Java versions. Type `/setup` to set up Prism for speedrunning.\n"
        elif launcher == "MCSR Launcher":
            text += "On MCSR Launcher, use this guide to update your Java version[:](https://gist.github.com/user-attachments/assets/60d308c6-5782-469a-a532-a2c57993881b.png) <https://gist.github.com/maskersss/ee30ca16d33e7b8bb51e246ff62c83d6>.\n"
            if java_25: text += "You should install and select **Java 25** instead of Java 21.\n"
        elif launcher == "Prism":
            text += "On Prism, use this guide (timestamped) to update your Java version: <https://youtu.be/aaxASwZUPkQ?t=29>.\n"
            if java_25: text += "You should install and select **Java 25** instead of Java 21.\n"
        elif launcher == "Modrinth App":
            text += "On Modrinth App, use this guide to update your Java version: <https://youtu.be/XeVKnvYEVSg>.\n"
            if java_25: text += "You should install and select **Java 25** instead of Java 21.\n"
        elif launcher == "All":
            if java_25:
                text += "Use [**this guide**](<https://gist.github.com/maskersss/574d81800bfd1051c4f3315ccc825c64>) to update your Java version to version 25.\n"
            else:
                text += "* If you're using Prism: use [**this video guide (timestamped)**](<https://youtu.be/aaxASwZUPkQ?t=29>) to update your Java version.\n"
                text += "* If you're using Modrinth App: use [**this video guide**](<https://youtu.be/XeVKnvYEVSg>) to update your Java version.\n"
                text += "* If you're using MultiMC: use [**this video guide**](<https://youtu.be/WGFEMkWilK0>) or [**this text guide**](<https://gist.github.com/maskersss/89428e4bb1cb64b4e7b9c6346dbf1732#multimc>) to update your Java version.\n"
                text += f"* We do not recommend using the official Minecraft launcher since it is [tedious](<https://bit.ly/updatejavamc>) to switch Java versions. Type `/setup` to set up Prism for speedrunning.\n"
        else: # multimc
            if java_25:
                text += "Use [**this guide**](<https://gist.github.com/maskersss/574d81800bfd1051c4f3315ccc825c64#multimc>) to update your Java version.\n"
            else:
                text += "* If you're using MultiMC: use [**this video guide**](<https://youtu.be/WGFEMkWilK0>) or read the instructions below to update your Java version.\n"
                if os == "Linux":
                    text += f"  * You can install the latest version of Java [**here**](<https://www.google.com/search?q=%7Binsert+your+distro+name+here%7D+how+to+install+java+21>).\n"
                elif os == "Windows":
                        text += "  * On Windows, install the latest version of Java by downloading **and running** the Microsoft Java installer: <https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.msi>.\n"
                        text += "    * When prompted, it is recommended you install Java **for all users**.\n"
                else: # macos
                    query_string = "?os=mac&package=jdk&version=21&mode=filter"
                    text += f"*  * On macOS, you can install the latest version of Java [**here**](<https://adoptium.net/temurin/releases/{query_string}>)."
                    text += " Download and run the `.pkg` file.\n"

            text += "  * After installing Java, follow the steps in the image below[:](https://cdn.discordapp.com/attachments/433058639956410383/1172533931485175879/image.png)\n"
            text += "    * If the Java you installed doesn't show up, click `Refresh` on the bottom left in the `Auto-detect` menu.\n"
        
        return await self._respond(ctx, text.strip(), mention)

    @commands.slash_command(name="ninjabrainbot", description="Gives a guide to using Ninjabrain Bot.")
    async def ninjabrainbot(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Ninjabrain Bot is a calculator used to find the location of Strongholds.

Download: <https://github.com/Ninjabrain1/Ninjabrain-Bot/releases/latest>
Tutorial: https://youtu.be/l-q-_4R8_6M?t=713 (timestamped)"""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="nbbdebug", description="Gives a guide to debugging Ninjabrain Bot.")
    async def nbbdebug(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        method: discord.Option(str, choices=["Manual", "Bosefi (Windows)"], required=False, default=None),
    ):
        if method is None:
            if self.likely_os(ctx.guild_id) == "Linux":
                method = "Manual"
            else:
                method = "Bosefi (Windows)"
        
        cmd_prefix = "/"
        in_channel = ""
        nbbdebug2 = "/nbbdebug method:Manual"
        for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if ctx.guild_id == server_id:
                if not support_cid is None:
                    if ctx.channel_id == support_cid: in_channel = " in this channel"
                    else: in_channel = f" in <#{support_cid}>"
                    if ctx.guild_id == 83066801105145856:
                        cmd_prefix = "!!"
                        nbbdebug2 = "!!nbbdebug2"
                break
        
        if method == "Manual":
            if self.likely_os(ctx.guild_id) == "Windows":
                eyezoom = "Toolscreen ➔ Basic ➔ General ➔ EyeZoom"
            else:
                eyezoom = "EyeZoom"
            text = f"""* Make sure that the resolution for {eyezoom} is set to `384x16384`, and make sure you're switching to 30 FOV when measuring.
* Make sure you are measuring in accordance to [this image](<https://iili.io/Cpir6n2.jpg>).
* If you are doing the above correctly then please send **__all__** of the following information{in_channel} so someone can review it:
  * Screenshots of these Ninjabrain Bot tabs in options: `Basic`, `Advanced`, Optional features ➔ `Angle adjustment` & `Boat measurement`
  * Drag and drop these files from your instance folder into Discord: `minecraft/config/mcsr/standardsettings.json` and `minecraft/options.txt` 
-# You don't need to retype this command, it just sends this text."""
        else:
            w = m = l = ""
            if self.likely_os(ctx.guild_id) == "Windows": w = "**"
            elif self.likely_os(ctx.guild_id) == "Linux": l = "**"
            else: m = "**"
            text = f"""* Make sure you're switching to 30 FOV when measuring.
* Make sure you are measuring in accordance to [this image](<https://iili.io/Cpir6n2.jpg>).
* If you are doing the above correctly, to fix your settings:
  * {w}if you're on Windows: download and run [Bosefi](<https://github.com/greenfrogee/Bosefi/releases/latest>).{w}
  * {m}if you're on macOS: make sure you are using [SlackowWall](<https://github.com/Slackow/SlackowWall>).{m}
  * {l}if you're on Linux: run `{nbbdebug2}` instead.{l}
* If you are still missing after doing the above, use `{cmd_prefix}stillmissing` for more solutions."""

        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="stillmissing", description="Gives other Ninjabrain Bot debugging solutions.")
    async def stillmissing(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        in_channel = " in a help channel"
        for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if ctx.guild_id == server_id:
                if not support_cid is None:
                    if ctx.channel_id == support_cid: in_channel = " in this channel"
                    else: in_channel = f" in <#{support_cid}>"
                break
        
        text = f"""If you're still missing after changing your settings to the correct values, make sure:
- you are measuring in accordance with [this image](<https://iili.io/Cpir6n2.jpg>)
- your +1 and -1 hotkeys are not swapped
- you are accounting for desync ([see here](<https://www.youtube.com/watch?v=uBqAeZMlEFQ>) for more information)
- you are accounting for eye wiggle ([see here](<https://frontcage.com/t/what-to-do-about-eye-wiggle/14>) for more information)
If you still can't figure out why you're missing, send a clip of a missed measurement{in_channel} with Ninjabrain Bot visible."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="bedtiming", description="Links an infographic for timing beds for one cycle.")
    async def bedtiming(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://cdn.discordapp.com/attachments/405839885509984256/914350693312266300/bedtiming.png"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="noinv", description="Explains how to stop Toolscreen resize hotkeys from triggering in the inventory.")
    async def noinv(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """If you are using [Toolscreen](<https://www.youtube.com/watch?v=YqS-fxPx_jo>), to stop resize hotkeys from triggering while the inventory or chat is open, go to Advanced ➔ Hotkeys ➔ (Select the hotkey) ➔ Required Game States, untick `Any`, tick `Any (Cursor Grabbed)` and untick `Any (Cursor Free)`

More information on Toolscreen hotkeys is available [here](<https://youtu.be/LG13ljK9RPs?t=738>) (timestamped)"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="mpkdebug", description="Gives a guide to debugging MiniPracticeKit not working.")
    async def mpkdebug(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """To troubleshoot MiniPracticeKit not working, please verify the following:
- A file that's at least 20 KB named **exactly** "hotbar" or "hotbar.nbt", __not__ "hotbar (1).nbt" or similar, exists in your .minecraft folder.
- You are pressing your **Hotbar slot 1** hotkey while holding your **Load hotbar activator** hotkey, and both of these aren't conflicting with other hotkeys."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="performance", description="Gives a guide to debugging poor Minecraft performance/lag.")
    async def performance(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        os: discord.Option(str, choices=["Windows", "Linux", "macOS"], required=False, default=None),
    ):
        if os is None:
            os = self.likely_os(ctx.guild_id)

        if os == "Windows":
            performance = "- A screenshot of: Ctrl+Shift+Esc ➔ **Performance** tab"
        elif os == "Linux":
            performance = "- A `fastfetch` or similar screenshot"
        elif os == "macOS":
            performance = ""
        
        text = f"""To troubleshoot performance issues, please provide the following:
- A screenshot of the F3 screen in Minecraft
{performance}
- A Minecraft log[:](https://i.imgur.com/MfrJwcM.png)""".replace("\n\n", "\n")
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="prism", description="Gives a link to download Prism Launcher.")
    async def prism(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        nightly: discord.Option(bool, choices=[True, False], required=False, default=False),
    ):
        text = "Prism Launcher is a more updated fork of MultiMC. "
        if not nightly:
            text += """You can download it here: https://prismlauncher.org/"""
        else:
            text += """You can download the latest development builds of it here: https://nightly.link/PrismLauncher/PrismLauncher/workflows/trigger_builds/develop.

> :warning: Warning :warning:
> Development builds have been less tested and are therefore more likely to have bugs! For this reason, it's recommended to use Portable builds – for Windows, that would be the second lowest option on the above page."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="setup", description="Gives a link to a tutorial to setup Minecraft Speedrunning.")
    async def setup(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        os: discord.Option(str, choices=["Windows", "Linux", "macOS"], required=False, default=None),
    ):
        if os is None:
            os = self.likely_os(ctx.guild_id)
        
        if os == "macOS": text = """To set up speedrunning on Mac, follow the macOS setup guide: https://www.youtube.com/watch?v=sRSR55A7VCE.

To run several instances, use **SeedQueue** (watch the above video).
[SlackowWall](<https://github.com/Slackow/SlackowWall/releases/latest>): used for resizing Minecraft.
Boateye guide: <https://youtu.be/RmAmL7JhGJw>

Mac speedrunning discord: <https://discord.gg/invite/sczfsdE39W>"""
        elif os == "Linux": text = """Guide to setup Minecraft for speedrunning on Linux: <https://its-saanvi.github.io/linux-mcsr>
Collection of Linux MCSR resources: <https://linux-mcsr-resources.github.io/>

resetti (for window resizing on X11, and multi-instancing on versions without SeedQueue): <https://github.com/tesselslate/resetti>
waywall (for window resizing on Wayland + many useful features): <https://tesselslate.github.io/waywall>

MCSR Linux Discord server: https://discord.gg/CVxuagAXMt"""
        else: text = """1.16.1 setup video tutorial, including SeedQueue and MCSR Ranked: https://youtu.be/l-q-_4R8_6M
For other categories/versions, change the relevant options on the MCSR Mods List webpage at 1:41."""
        
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="dmvc", description="Explains why using DMs/VCs for support is bad.")
    async def dmvc(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None)
    ):
        server_id = ctx.guild_id
        channel = "a support channel"
        for sid, cid, _ in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if sid == server_id and not cid is None:
                channel = f"<#{cid}> "
                break
        
        text = f"""If you have a problem, type your problem in {channel}. Please do not ask to VC or DM or ping people out of nowhere, using voice chats or direct messages are a bad way to solve your problem, since:

1) You are making the other person to commit to helping you.
2) The person might not know how to solve your issue.
3) Other people can't correct them if they are wrong.
4) They require the person's schedule and availability to line up with yours."""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="linux", description="Gives a link to a Linux tutorial for MCSR.")
    async def linux(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        return await self.setup(ctx, os="Linux", mention=mention)

    @commands.slash_command(name="mac", description="Gives links to tutorials for Minecraft Speedrunning on a Mac.")
    async def mac(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        return await self.setup(ctx, os="macOS", mention=mention)

    @commands.slash_command(name="1_16_1", description="Explains why using 1.16.1 is standard for Minecraft speedrunning.")
    async def one_sixteen_one(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "1.16.1 gives 4x more pearls and 3x more string from piglin barters on average compared to later versions. This, as well as not having piglin brutes, means that using 1.16.1 is standard and recommended for Minecraft speedrunning. You can play later versions if you wish (the category is 1.16+) but it will put you at a severe disadvantage. This only applies for RSG Any%, not SSG (which uses different versions) or other category extensions."
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="mapless", description="Gives links to mapless tutorials.")
    async def mapless(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """* Meebie's tutorial: https://youtu.be/o0LDg3fe2iI
  * [Toolscreen](<https://github.com/jojoe77777/Toolscreen/releases/latest>) is now recommended over Jingle for resizing
* Older tutorials: https://discord.com/channels/83066801105145856/433058639956410383/1310491974381600788
* Mapless practice map: <https://github.com/Mescht/BTPractice/releases/latest>
* PeepoPractice mod (includes mapless split) *(‼️Requires Java 17+ and is incompatible with FastReset mod):*
<https://github.com/faluhub/peepoPractice/releases/latest>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="discords", description="Gives a link to the MCSR discords spreadsheet.")
    async def discords(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://docs.google.com/spreadsheets/d/1W5D6sxqBfIdyxS1pVEAi2ZaFhOhj4x-9bZwD39HbgLo"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="draftout", description="Explains what Draftout is.")
    async def draftout(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """## Draftout
Share a 5x5 board of goals with your opponent. - First to 13 goals wins.
<https://draftoutmc.com/> (Works on recent version, not 1.16.1)
Discord: <https://discord.gg/NSpJHVRgAR>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="preemptivebug", description="Explains the preemptive bug.")
    async def preemptivebug(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """The pie chart may occasionally bug and give spikes significantly higher than expected. Assuming you're on Windows and your Minecraft is using an NVIDIA GPU, you can fix this by turning off "Threaded optimization" in the NVIDIA Control Panel, which you can access by right-clicking your Desktop (see below image)[.](https://cdn.discordapp.com/attachments/433058639956410383/1166992505296920628/image.png)
For Linux users, refer to [this](<https://github.com/CaffeineMC/sodium-fabric/wiki/Driver-Compatibility#for-linux-users>) link."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="jingle", description="Gives a link to Jingle's GitHub page.")
    async def jingle(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Speedrunning utility application by DuncanRuns
Download: <https://github.com/DuncanRuns/Jingle/releases>
Support discord: <https://discord.gg/cXf86mXAWR>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="worldbopper", description="Gives links to programs for auto-deleting worlds.")
    async def worldbopper(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """To delete worlds:
- For MCSR Ranked, you can configure how many saves are kept in Ranked Settings ➔ Performance ➔ Max World Saves.
- For other cases, you can use the **Clear Worlds** button in [**Jingle**](<https://github.com/DuncanRuns/Jingle/releases/latest>) for manual deletion, or the **WorldBopper** plugin (Jingle ➔ Plugins ➔ World Bopper) in Jingle for automatic deletion and more customization."""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="seedqueue", description="Gives resources for SeedQueue, a wall/multiinstance mod.")
    async def seedqueue(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """SeedQueue is a mod that is meant to replace multi-instancing. Instead of having multiple Minecrafts generating worlds open at the same time, it does it all in just one Minecraft instance. This greatly improves performance, especially for lower end hardware, and is also aimed to make speedrunning more accessible.
Tutorial: <https://www.youtube.com/watch?v=l-q-_4R8_6M>
Download: <https://github.com/contariaa/seedqueue/releases>
Wiki: <https://github.com/contariaa/seedqueue/wiki>
Discord server: https://discord.gg/9P6PJkHCdU"""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="cape", description="Links a guide for customising your cape.")
    async def cape(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://youtu.be/izyY35w30II"
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="cobblestone", description="Explains how to prevent cobblestone in 2x1 portals.")
    async def cobblestone(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://youtu.be/SSlsWfwdkb8"
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="coaching", description="Provides information on coaching / learning speedrunning.")
    async def coaching(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        cmd_prefix = "/"
        in_channel = ""
        for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if ctx.guild_id == server_id and not bot_cid is None:
                in_channel = f" in <#{bot_cid}>"
                cmd_prefix = "!!" if ctx.guild_id == 83066801105145856 else "/"
                break
        
        text = f"""Coaching in MCSR isn’t something most people have access to. 
Long-term coaching usually only happens between friends, content creators who stream it, or paid services.

**If you’re looking for help starting out, type `{cmd_prefix}new`{in_channel} for setup information and resources.**

If you want an idea of what coaching looks like, here are some playlists of coaching VODs you can learn from:

Couriway - Midoffs S1 <https://www.youtube.com/watch?v=1h-Uqhc_DtQ&list=PLiNXLWzA7YLYKZ_KYdn3N52we4B3bn4vK>
Nerdi - Speedrun Bootcamp <https://www.youtube.com/watch?v=pDLufpy11GY&list=PLiNHtofX3klVmUMUxRbi2R8jcVSW9OE9_>"""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="notsupport", description="Explains this isn't the support channel.")
    async def notsupport(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        channel = None
        for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if ctx.guild_id == server_id and not support_cid is None:
                channel = f"<#{support_cid}>"
                break
        
        if channel is None:
            text = "No known support channel for this server :( if you think there should be one, feel free to ping `maskers`"
            return await self._respond(ctx, text, mention, ephemeral=True)
        
        if support_cid == ctx.channel_id:
            text = "This is already a support channel :question:"
            return await self._respond(ctx, text, mention, ephemeral=True)
        
        text = f"""This channel is not meant for support!
Please use :point_right: {channel} :point_left: to ask for help, this will increase the likelihood of you getting a good answer."""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="bot", description="Redirects using bot commands to a bot channel.")
    async def bot(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        support_channel = None
        bot_channel = None
        for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if ctx.guild_id == server_id:
                if not bot_cid is None: bot_channel = f"<#{bot_cid}>"
                if not support_cid is None: support_channel = f"<#{support_cid}>"
                break
        
        if bot_channel is None:
            text = "No known bot commands channel for this server :( if you think there should be one, feel free to ping `maskers`"
            return await self._respond(ctx, text, mention, ephemeral=True)
        
        if bot_cid == ctx.channel_id:
            text = "This is already a bot commands channel :question:"
            return await self._respond(ctx, text, mention, ephemeral=True)
        
        if ctx.channel_id == support_cid:
            temp = f" here"
        elif support_channel is not None:
            temp = f" in {support_channel}"
        text = f"""If you want to use bot commands, please use {bot_channel}.
Otherwise, if you have an issue/a question, describe it{temp}, and try to provide as much information as possible."""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="godsens", description="Gives a godsens guide for boateye.")
    async def godsens(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        method: discord.Option(str, choices=["Bosefi (Windows)", "Manual"], required=False, default="Bosefi (Windows)"),
    ):
        if method == "Bosefi (Windows)":
            text = """Download and run this program to set up godsens: <https://github.com/greenfrogee/Bosefi/releases/latest>. Follow all instructions Bosefi gives you.
"""
        else: # Manual
            text = """* Use [this calculator](https://qmaxxen.github.io/Toolscreen-sens-calc/) to set up your godsens
* Change your mouse sensitivity in config/mcsr/standardsettings.json to the one given by the calculator (alternatively you can change it in options.txt **IF** you are not using Standard Settings)
* Change the Global Sensitivity in *Toolscreen ➔ Basic* to the number given by the calculator (you can press Tab after clicking on the slider to type in specific numbers)
* Enable green boat and update the sensitivity in *Ninjabrain Bot Settings ➔ Optional features ➔ Boat measurement*"""
        text += """
### Green boat explanation:
Green boat allows you to measure without having to get into a boat, which is easier and is helpful if you don't have one. However, if you ever turn a boat left or right during a run, you must get in and out of a boat without turning left or right to reset your boat angle. You can overlap this with going through a Nether Portal; it's recommended to always do this if you have a boat."""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="graalvm", description="Gives a link to the GraalVM guide.")
    async def graalvm(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """GraalVM is a Java compiler that performs worse than other compilers at the start of sessions, but speeds up as the session goes on.
[Download (Windows)](https://download.oracle.com/graalvm/21/latest/graalvm-jdk-21_windows-x64_bin.zip)
[Guide](<https://gist.github.com/maskersss/5847d594fc6ce4feb66fbd2d3fda281d#graalvm>)"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="modcheck", description="Gives a link to ModCheck.")
    async def modcheck(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "Application that helps install the allowed mods: <https://github.com/tildejustin/modcheck/releases/latest>"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="1_16mods", description="Gives an explanation of 1.16 mods.")
    async def one_sixteen_mods(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Download the mods from <https://mc.sr/mods/> or by using [**ModCheck**](<https://github.com/tildejustin/modcheck/releases/latest>).
All other mods are banned[.](https://i.imgur.com/L7s7wDq.png)"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="peepopractice", description="Gives a link to PeepoPractice.")
    async def peepopractice(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """PeepoPractice is a versatile Fabric 1.16.1 mod to practice splits of Minecraft speedruns. It includes mapless, bastion, fortress, postblind, stronghold, end, AA splits and more.
Don't forget to check the FAQ in the readme! 
<https://github.com/faluhub/peepoPractice>
:warning: *PeepoPractice is incompatible with FastReset and requires Java 17+. Do `/java` if you need help with updating your Java version.*"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="mods", description="Gives a link to allowed mods.")
    async def mods(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """If you use OptiFine (allowed only before 1.15), please read section A.8 of the [detailed rules](<https://mc.sr/rules/>).
All allowed mods can be downloaded from <https://mc.sr/mods/> or by using [**ModCheck**](<https://github.com/tildejustin/modcheck/releases/latest>).
All other mods, including Fabric API, are banned[.](https://i.imgur.com/ulBwh7C.png)"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="eray", description="Links a basic guide for finding the bastion.")
    async def eray(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://www.youtube.com/watch?v=M-sffdCnv-4"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="pieray", description="Links an advanced guide for finding the fortress.")
    async def pieray(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://www.youtube.com/watch?v=fw0KzXyEFtY"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="glowdar", description="Links an advanced guide for finding the fortress without breaking the spawner in treasure.")
    async def glowdar(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Chloe tutorial: https://youtu.be/8r4icysEvsI
Priffie tutorial: <https://frontcage.com/t/glowdar-guide-tips-information-examples-etc/98>
Adding mob_spawner mirror with Toolscreen (timestamped): <https://youtu.be/LG13ljK9RPs?t=195>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="piedirectory", description="Gives the useful pie directories.")
    async def piedirectory(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        draftout: discord.Option(bool, "Whether to give a response for Draftout", choices=[True, False], required=False, default=False),
        directory: discord.Option(str, choices=["Mapless / Preemptive", "Village / Fortress", "All"], required="False", default="All"),
    ):
        if draftout: text = "Common piechart directories on 26.3:"
        else: text = "Common piechart directories on 1.16.1:"

        if directory in ["Mapless / Preemptive", "All"]:
            if draftout:
                text += "\n- Mapless / Preemptive: ```root.frame.extract.level```\n-# look at the # of blockEntities, or you can press into blockEntities and look at the number top right"
            else:
                text += "\n- Mapless / Preemptive: ```root.gameRenderer.level.entities```"
        if directory in ["Village / Fortress", "All"]:
            if draftout:
                text += "\n- Village / Fortress: ```root.tick.blockEntities```"""
            else:
                text += "\n- Village / Fortress: ```root.tick.level.entities.blockEntities```"""
        
        text += "\n\nPie Chart directories for other Minecraft versions: <https://docs.google.com/spreadsheets/d/1Z3yi0v4snTotHmMe_Xu42vt36TmBejYuNOKr3OjXu6Y>"
        text += "\n\nIf you're using the StandardSettings mod, paste them into the `Pie Directory` option in `Options ➔ Book and Quill ➔ StandardSettings` to reset your Pie Chart to the given directory on reset."

        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="perch", description="Gives the command to force the dragon to perch.")
    async def perch(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """1.13+:```/data merge entity @e[type=ender_dragon,limit=1] {DragonPhase:2}```1.11-1.12:```/entitydata @e[type=ender_dragon] {DragonPhase:2}```1.9-1.10:```/entitydata @e[type=EnderDragon] {DragonPhase:3}```"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="standardsettings", description="Explains what StandardSettings is.")
    async def standardsettings(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """If your settings reset whenever you create a world, you are probably using [StandardSettings](<https://github.com/contariaa/StandardSettings>).
If you want to change which settings reset and what do they reset to, go to Options > Book and Quill > StandardSettings and configure them.
If you don't want your settings to reset, set "Use StandardSettings" there to "OFF"."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="stablestriple", description="Explains how to know which triple you're in in a stables.")
    async def stablestriple(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://i.imgur.com/luqad2E.png"
        return await self._respond(ctx, text, mention)

    # remove the spaces          (here) when uncommenting
    '''@commands.slash_command(name = "modpack_list", description="Gives a list of MCSR modpacks.")
    async def modpack_list(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """### Modpacks for [PrismLauncher](<https://prismlauncher.org/>) / [MultiMC](<https://multimc.org/>) / [ATLauncher](<https://atlauncher.com/>)
Do `/modpack` for a tutorial on how to import them.
If the game crashes when it starts up, do `/java`.
If you're wondering why your settings keep resetting, do `/standardsettings`.
- **Full RSG 1.16.1 Pack (Includes all RSG mods, __RECOMMENDED__) (Requires Java 17+ (`/java`))**
  - Download: **[Windows](https://mods.tildejustin.dev/modpacks/v4/MCSR-1.16.1-Windows-RSG.mrpack) | [macOS](https://mods.tildejustin.dev/modpacks/v4/MCSR-1.16.1-OSX-RSG.mrpack) | [Linux](https://mods.tildejustin.dev/modpacks/v4/MCSR-1.16.1-Linux-RSG.mrpack)**
- **Full SSG 1.16.5 Pack (Includes all SSG mods, __RECOMMENDED__) (Requires Java 17+ (`/java`))**
  - Download: **[Windows](https://mods.tildejustin.dev/modpacks/v4/MCSR-1.16.5-Windows-SSG.mrpack) | [macOS](https://mods.tildejustin.dev/modpacks/v4/MCSR-1.16.5-OSX-SSG.mrpack) | [Linux](https://mods.tildejustin.dev/modpacks/v4/MCSR-1.16.5-Linux-SSG.mrpack)**
- **Normal Ranked Pack (Includes basic mods for MCSR Ranked, __RECOMMENDED__)**
  - Download: **[Windows](https://mods.tildejustin.dev/modpacks/v4/MCSRRanked-Windows-1.16.1.mrpack) | [macOS](https://mods.tildejustin.dev/modpacks/v4/MCSRRanked-OSX-1.16.1.mrpack) | [Linux](https://mods.tildejustin.dev/modpacks/v4/MCSRRanked-Linux-1.16.1.mrpack)**
- **Full Ranked Pack (Requires __Java 17+__ (`/java`))**
  - Download: **[Windows](https://mods.tildejustin.dev/modpacks/v4/MCSRRanked-Windows-1.16.1-Pro.mrpack) | [macOS](https://mods.tildejustin.dev/modpacks/v4/MCSRRanked-OSX-1.16.1-Pro.mrpack) | [Linux](https://mods.tildejustin.dev/modpacks/v4/MCSRRanked-Linux-1.16.1-Pro.mrpack)**"""
        return await self._respond(ctx, text, mention)'''

    @commands.slash_command(name="modpack", description="Links a speedrunning Modrinth modpack.")
    async def modpack(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Contains all mods that are verifiable on speedrun.com for modern versions of Minecraft.
To import it into MultiMC/Prism, go to Add Instance > Modrinth, search for "SpeedrunPack", select it and press OK.
https://modrinth.com/modpack/speedrun"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="practicemaps", description="Gives a list of practice maps.")
    async def practicemaps(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """*Consider getting [**MapCheck**](<https://github.com/cylorun/Map-Check/releases/latest>) to download multiple maps at once.*
*Otherwise, [**see here**](<https://gist.github.com/greenfrogee/b11b285406911fb4f2721e9e47a022c0>) for a guide to download the below practice maps.*
[MCSR Practice Map](<https://github.com/Dibedy/The-MCSR-Practice-Map/releases/latest>)
[Bastions](<https://github.com/LlamaPag/bastion/releases/latest>)
[Blaze](<https://github.com/Mescht/Blaze-Practice/releases/latest>)
[Buried treasure](<https://github.com/Mescht/BTPractice/releases/latest>)
[Crafting](<https://github.com/Semperzz/Crafting-Practice-v2/releases/latest>) / [Search crafting](<https://github.com/Mescht/Searchcraft-Practice/releases/latest>)
[One cycle & End practice](<https://github.com/ryguy2k4/ryguy2k4endpractice/releases/latest>)
[Overworld](<https://github.com/7rowl/OWPractice/releases/latest>)
[Portals](<https://github.com/Mescht/Portal-Practice/releases/latest>)
[Preemptive](<https://github.com/lollip0529/Preemptive-Map/releases/latest>)
[Zero cycle](<https://github.com/Mescht/Zero-Practice/releases/latest>) / [Mongeycoaster variant](<https://drive.google.com/drive/folders/1Z9RSDIwlg5E6U5JdrdZPRvqM8AyqZDP->)
Practice mods:
[PeepoPractice, for practicing splits](<https://github.com/faluhub/peepoPractice>) (:bangbang: needs java 17+ and is incompatible with fastreset)"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="mapcheck", description="Gives a link to MapCheck.")
    async def mapcheck(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "Application that helps downloading minecraft speedrun practice maps: <https://github.com/cylorun/Map-Check/releases/latest>"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="boateye", description="Gives a link to boat measurement setup guide.")
    async def boateye(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        os: discord.Option(str, choices=["Windows", "Linux", "macOS"], required=False, default=None),
    ):
        if os is None:
            os = self.likely_os(ctx.guild_id)
        
        if os == "macOS":
            guide = "https://youtu.be/RmAmL7JhGJw"
            temp = " on macOS"
        elif os == "Linux":
            guide = "https://its-saanvi.github.io/linux-mcsr/minecraft/wayland/boat-eye.html"
            temp = " on Linux"
        else:
            guide = "https://youtu.be/l-q-_4R8_6M?t=713"
            temp = " on Windows (timestamped)"

        text = f"Guide to set up boateye{temp}: {guide}"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="entity_culling", description="Explains how to turn off Entity Culling to fix e-1.")
    async def entity_culling(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "If your entity counter on F3 is `-1` or there isn't a `blockEntities` slice on the piechart in `root.gameRenderer.level.entities`, turn off `Entity Culling` in `Video Settings`."
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="multidraw", description="Explains how to turn off Chunk Multidraw.")
    async def multidraw(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "If you're experiencing graphics related issues, such as water being invisible or blocks being inside you, try turning off `Chunk Multidraw` in `Options > Book and Quill > Sodium`."
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="igpu", description="Gives a guide to get Minecraft to use the high-performance GPU.")
    async def igpu(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "If you are experiencing bad performance or graphics-related issues, it's possible that Minecraft is using your integrated GPU. To ensure that Minecraft uses your high-performance GPU, please follow this guide: <https://docs.google.com/document/d/1aPF1lyBAfPWyeHIH80F8JJw8rvvy6lRm0WJ2xxSrRh8/edit#heading=h.4oyoeerdwbr2>"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="desync", description="Gives a guide to ender eye desync for Minecraft speedruns.")
    async def desync(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://www.youtube.com/watch?v=uBqAeZMlEFQ"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="elaborate", description="Tells someone to describe their issue in more detail.")
    async def elaborate(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Please describe your issue in as much detail as possible.
Screenshots are always a great way to describe what you did or what the issue is, try not to crop them if possible to not leave out important context.
If your issue is with Minecraft, make sure to send a log by following [this image](<https://iili.io/CyBnHml.png>)."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="ram", description="Gives a guide to change the amount of allocated RAM.")
    async def ram(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        launcher: discord.Option(str, choices=["MultiMC / Prism", "Official Launcher"], required=False, default="MultiMC / Prism"),
    ):
        if launcher == "MultiMC / Prism": text = "https://i.imgur.com/AOiPPIx.png"
        else: text = "https://media.discordapp.net/attachments/433058639956410383/996360988179828746/unknown.png"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="rules", description="Links the speedrun.com rules document.")
    async def rules(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None)
    ):
        text = "https://mc.sr/rules"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="packs", description="Links the speedrun.com resource packs rules.")
    async def packs(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Read section A.4 for speedrun.com resource pack rules: <https://mc.sr/rules>.
For MCSR Ranked, all external resourcepacks are not allowed."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="toolscreen", description="Explains what Toolscreen is.")
    async def toolscreen(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Toolscreen is a program that uses DLL injection to add overlays and instant resizing to the game, in fullscreen or borderless. It also has other functionality such as key rebinding and a virtual camera for screensharing. Magnifiers for EyeZoom, mapless, and preemptive are already set up.
Setup video: https://youtu.be/YqS-fxPx_jo
Advanced configuration tutorial: <https://youtu.be/LG13ljK9RPs>
Discord: <https://discord.gg/invite/A2v6bCJg6K>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="threaddump", description="Explains how to capture a thread dump for freezes / ghost nethers/dimensions.")
    async def threaddump(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Thread dumps are very helpful for diagnosing ghost dimensions or freezes or similar issues. If you encounter one, please get one __before closing Minecraft__ by following this frontcage post: https://frontcage.com/t/how-to-capture-a-thread-dump/91"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="fnlock", description="Explains that you need to turn off FnLock.")
    async def fnlock(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """If you need to press Fn-F3 to use F3, and/or some F3 hotkeys (such as F3-B) don't work, toggle Fn-lock on your pc <https://www.thewindowsclub.com/how-to-lock-and-unlock-function-fn-key-in-windows>. If you're on a Lenovo, the setting is in Lenovo Vantage > Device > Input & Accessories > Select F1-F12 function.

If you don't have an F3 key at all, which means you need to press Fn-3 to use F3, type `/rebind` for a tutorial on how to rebind a key to F3."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="bastions", description="Gives links to bastion routes.")
    async def bastions(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """You can find a detailed guide for modern bastion routes in Couriway's metafy guide: <https://metafy.gg/guides/view/ultimate-minecraft-speedrun-guide-cIzfjeTmwOm/chapter-3-the-nether-part-1-WmN8KSvRDDz>

Bastion practice map: <https://github.com/LlamaPag/bastion/releases/latest>"""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="fortress", description="Gives links to guides for finding and routing fortresses.")
    async def fortress(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Basic fortress guide: <https://youtu.be/pmx9LyUvLTk> (find fortress with pieray, blaze bed/tnt, spawnerless and more)
More tips: <https://youtu.be/9LpyDBPC3u4>
More updated blaze bed setups: <https://youtu.be/n11v-59LJnA>
Dynamic rd spawnerless (advanced technique): <https://youtu.be/qfwyFWTY3ds>
Blaze practice map: <https://github.com/Mescht/Blaze-Practice/releases/latest>"""
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="fsg", description="Gives a link to the FSG mod and discord server.")
    async def fsg(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """FSG Mod: <https://modrinth.com/mod/fsg-mod>
This mod requires Atum, which should be obtained from <https://mc.sr/mods/> alongside other mods.

Join the FSG discord for the latest resources : https://discord.gg/cADcJe8ND8"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="coop", description="Gives different ways to set up coop speedrunning, including MCSR Tandem.")
    async def coop(
        self,
        ctx: discord.ApplicationContext,
        type: discord.Option(str, choices=["e4mcbiat", "bore", "ngrok", "Tandem (2v2)"], required=True),
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        if type == "bore":
            text = """Download: <https://github.com/ekzhang/bore/releases/latest>
Tutorial: <https://www.youtube.com/watch?v=8NYvWOt42kg>
⚠️ Bore is often flagged as malware - that's a false positive."""
        elif type == "e4mcbiat":
            text = """e4mcbiat is a java program for co-op that allows anyone to join open-to-lan worlds with a temporary address: https://discord.com/channels/83066801105145856/405839885509984256/1344741097964044299
⚠️ It needs to be ran with Java 11+ for it to work."""
        elif type == "ngrok":
            text = """Tutorial: <https://youtu.be/lGlnVMDIZNo>
⚠️ For some people, ngrok seems to require credit card details."""
        else: # tandem
            text = """MCSR Tandem is a mod (currently closed beta) which allows duos to 2v2, similar to MCSR Ranked.
Website: <https://mcsrtandem.com>
Modrinth: <https://modrinth.com/mod/mcsr-tandem>
Discord: https://discord.com/invite/sHY3G68rvj
⚠️ MCSR Tandem is not a way to set up regular co-op speedrunning."""

        text = f"{text}\nFor alternatives, re-run this command with different options."
        return await self._respond(ctx, text, mention)
    
    @commands.slash_command(name="crafting", description="Gives links to search crafting resources.")
    async def crafting(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Crafting practice maps:
[Crafting](<https://github.com/Semperzz/Crafting-Practice-v2/releases/latest>)
[Search Crafting](<https://github.com/Mescht/Searchcraft-Practice/releases/latest>)
[Search Crafting (Modified presets)](<https://discord.com/channels/83066801105145856/405839885509984256/1543544418710200392>)

Search crafting Discord:
<https://discord.gg/invite/8Cr723teyN>

Search crafting resources:
https://frontcage.com/t/search-crafting-resource-collection/32"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="eyelineup", description="Gives a guide to lining up the crosshair on the ender eye for measuring.")
    async def eyelineup(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Line up the crosshair with the eye as shown in the [image](https://iili.io/Cpir6n2.jpg) below. The vertical line-up does __not__ matter."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="eyewiggle", description="Links a page explaining eye wiggle.")
    async def eyewiggle(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """https://frontcage.com/t/what-to-do-about-eye-wiggle/14"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="gamma", description="Gives a guide for increasing brightness past 100%.")
    async def gamma(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
        draftout: discord.Option(bool, "Whether to give a response for Draftout", choices=[True, False], required=False, default=False),
    ):
        if draftout:
            text = f"""Draftout allows you to set gamma to up to 5.0 in video settings."""
            return await self._respond(ctx, text, mention)
        
        cmd_prefix = "/"
        in_channel = ""
        for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if ctx.guild_id == server_id and not bot_cid is None:
                in_channel = f" in <#{bot_cid}>"
                cmd_prefix = "!!" if ctx.guild_id == 83066801105145856 else "/"
                break
        
        text = f"""It is legal to set gamma to up to 5.0.
If you're using Speedrunning Sodium or Planifolia, you can adjust the brightness level up to 500% in-game via `Options > Video Settings` in the title screen, **not** in the world.
Otherwise, open your `options.txt` file in your Minecraft directory and change the value next to `gamma` to `5.0`, or do `{cmd_prefix}setup`{in_channel} for a guide on setting up mods."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="ghostbucket", description="Gives an explanation for ghost buckets.")
    async def ghostbucket(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "Ghost buckets occur if your crosshair moves from one block to another as you right click with a bucket. Keep your mouse still while you right click to prevent them from occurring."
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="lazychunks", description="Gives an explanation of lazy chunks for pie-ray.")
    async def lazychunks(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Spawners up to 3 chunks outside your render distance remain loaded and will still show up on the pie chart. This is why just dropping your render distance by 1 won't unload the spawner. You have to drop it by at least 4 to unload it.

*Example: If the spawner loads in at 15 chunks, you should decrease your render distance to 11 (press Shift-F3-F four times), then increase it to 14 (press F3-F three times). Reopen the pie chart and the spawner should be gone.*"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="mpk", description="Explains what MiniPracticeKit is.")
    async def mpk(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """MiniPracticeKit is a customisable saved hotbar used for practicing splits.
Tutorial: <https://youtu.be/o1AwsJ3adso>
Editor: <https://repeater64.github.io/AdvancedMpkEditor>
Github: <https://github.com/Knawk/mc-MiniPracticeKit>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="onecycle", description="Gives a link to a onecycle tutorial.")
    async def onecycle(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """One Cycle practice maps:
[End practice](<https://github.com/ryguy2k4/ryguy2k4endpractice/releases/latest>)
[Zero Cycle (Includes one cycle practice)](<https://github.com/Mescht/Zero-Practice/releases/latest>)

One Cycle tutorial:
https://youtu.be/JaVyuTyDxxs"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="portals", description="Gives a link to the portals spreadsheet.")
    async def portals(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Portal practice map:
<https://github.com/Mescht/Portal-Practice/releases/latest>

Common magma ravine portals:
<https://www.youtube.com/watch?v=mLuxNQZshy0>

Other portals:
https://docs.google.com/spreadsheets/d/1VU6IZpyhr-3tMXC5GG4ryuqrbmQkvCKE_1nJm2eym4c"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="portalheight", description="Links the 2nd portal y height distribution graph.")
    async def portalheight(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = "https://cdn.discordapp.com/attachments/727673359860760627/1110309490324164658/image.png"
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="preemptive", description="Gives links to preemptive resources.")
    async def preemptive(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """Video tutorial by meebie: https://youtu.be/yF4kcBk3lKo
Original video explanation/tutorial by addlama: <https://youtu.be/2dWq2wXy43M>
Detailed document by Mimi: <https://docs.google.com/document/d/1Xnmki5jOwuiwVnyv1b3VJLpiDWfNixgKW3zQowmpsYo/edit>
Practice map by lollip0529: <https://github.com/lollip0529/Preemptive-Map/releases>"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="zerocycle", description="Gives links to zero cycle resources.")
    async def zerocycle(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """[Zero Cycle tutorial](https://youtu.be/CSdkCmZ69RI)
[More setups](<https://youtu.be/2Nw7Y5QxYFg>)
[Couriway Metafy Guide End section (requires account)](<https://metafy.gg/guides/view/ultimate-minecraft-speedrun-guide-cIzfjeTmwOm/chapter-6-the-end-I88hY9AXfrU>)
[Zero practice map](<https://github.com/Mescht/Zero-Practice/releases/latest>)

[Zero Cycle music video by Dylqn & Fulham](<https://youtu.be/iuti2oacMNI>)"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="extraoptions", description="Links the Extra Options mod and an explanation of SRC rules regarding it.")
    async def extraoptions(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        text = """ExtraOptions is a mod that allows you to adjust FOV and distortion effects. It can be configured through Options ➔ Book and Quill ➔ ExtraOptions, __**not**__ through accessibility settings.
-# <:MCSRRanked:1310948334604783627> If you're playing MCSR Ranked, this mod is already bundled in the Ranked mod and is therefore not needed.

⚠️ **__Warning!__** ⚠️
This mod is allowed, but may result in your run being **rejected** if it is used to gain an advantage that was otherwise unavailable, such as the examples listed here: https://discord.com/channels/83066801105145856/765767120008773662/1251662769518936064. If you are unsure whether something may be deemed an abuse of unintended behavior, you may ask by opening a thread in <#728007511386488872>.

Download **(read the above warning)**:
||<https://mc.sr/mods/>||"""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="seedwave", description="Gives the current Seedwave level.")
    async def seedwave(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        url = "https://seedwave.vercel.app/api/seedwave"
        try:
            response = requests.get(url)
            response.raise_for_status()
            data = json.loads(response.text)
            text = f"{data['seedwave']}"
            if data["isBloodseed"]: text += " 🩸"
        except Exception as e:
            error = "".join(traceback.format_exception(e))
            text = f"```\n{error}\n```\n<@695658634436411404> :bug:"
        return await self._respond(ctx, text.strip(), mention)
    
    @commands.slash_command(name="help", description="Gives a guide to using the bot.")
    async def help(
        self,
        ctx: discord.ApplicationContext,
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        server_id = ctx.guild_id
        s_channel = "a support channel"
        b_channel = ""
        for sid, s_cid, b_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
            if sid == server_id:
                if not s_cid is None:
                    s_channel = f"<#{s_cid}> "
                if not b_cid is None:
                    b_channel = f" in <#{b_cid}>"
                break
        
        text = f"""If you have an issue with Minecraft, send the log as an attachment or as a [mclo.gs](<https://mclo.gs/>)/pastee.dev link for the bot to provide suggestions.
Do `/tags`{b_channel} for a list of all available tags related to MCSR strategies, guides, and more.
If you need help, please ask in {s_channel}.

If you have any questions/suggestions about the bot, feel free to ping or dm `maskers`.
Source code available on [GitHub](<https://github.com/maskersss/background-pingu-v2>)."""
        return await self._respond(ctx, text, mention)

    @commands.slash_command(name="tags", description="Lists all possible tags.")
    async def tags(
        self,
        ctx: discord.ApplicationContext,
        stats: discord.Option(
            str,
            description="Fetch tag usage statistics",
            choices=["30 days", "180 days", "All time"],
            required=False,
            default=None,
        ),
        mention: discord.Option(discord.Member, "User to ping with the response", required=False, default=None),
    ):
        if stats is not None:
            return await self._tag_stats(ctx, stats)
        try:
            with open("BackgroundPingu/bot/cogs/tips.py", "r", errors="replace") as file:
                text = file.read()
            tags = re.findall(r"name=\"([^\"]*)\"", text)
            tag_count = len(tags)

            # Separate tags into groups based on first letter
            groups = {}
            for tag in tags:
                if len(tag) == 0: continue
                first_letter = tag[0].upper() if tag[0].isalpha() else "#"
                groups.setdefault(first_letter, []).append(tag)

            # Sort each group
            for group in groups.values():
                group.sort()

            # Format and print the groups
            text = ""
            for letter, group in sorted(groups.items()):
                if letter.isalpha():
                    text += f"[{letter}] {', '.join(group)}\n"
                else:
                    text += f"[#] {', '.join(group)}\n"
            text = text.strip()

            in_channel = ""
            ephemeral = False
            for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
                if ctx.guild_id == server_id:
                    if not bot_cid is None:
                        in_channel = f" in <#{bot_cid}>"
                        ephemeral = ctx.channel_id != bot_cid
                        break
                    else:
                        ephemeral = ctx.channel_id == support_cid
            
            text = f"{tag_count} available tags (use with `/tag`{in_channel}):```\n{text}\n```"
            return await self._respond(ctx, text, mention, ephemeral=ephemeral)
        except Exception as e:
            error = "".join(traceback.format_exception(e))
            text = f"```\n{error}\n```\n<@695658634436411404> :bug:"
            return await self._respond(ctx, text, mention)

def setup(bot: BackgroundPingu):
    bot.add_cog(Tips(bot))
