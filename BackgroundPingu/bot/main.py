import discord, os, dotenv, logging

from discord import AutoShardedBot
from discord.enums import IntegrationType
from time import perf_counter

logger = logging.getLogger(__name__)

class BackgroundPingu(AutoShardedBot):
    def __init__(self):
        dotenv.load_dotenv()

        self.start_time: float | None = perf_counter()
        self.disconnect_time: float | None = None

        self.cog_blacklist = []
        self.cog_folder_blacklist = ["__pycache__"]
        self.cogs_path = "./BackgroundPingu/bot/cogs"
        self.debug = os.environ.get("DEBUG", False)

        self.color = 0xFFFFFF

        intents = discord.Intents.default()
        intents.message_content = True

        super().__init__(
            intents=intents,
            case_insensitive=True,
            allowed_mentions=discord.AllowedMentions(everyone=False),
            owner_ids=[695658634436411404],
            debug_guilds=[781169188550869022] if self.debug else None,
            default_command_integration_types={
                IntegrationType.guild_install,
                IntegrationType.user_install,
            },
        )

        self.load_cogs()

    def load_cogs(self, folder=None):
        start = perf_counter()
        loaded = []
        
        if not folder is None: self.cogs_path = os.path.join(self.cogs_path, folder)
        formatted_path = self.cogs_path.strip("./").replace("/", ".").replace("\\", ".")

        for file in os.listdir(self.cogs_path):
            if not os.path.isdir(os.path.join(self.cogs_path, file)):
                if not file in self.cog_blacklist:
                    try:
                        self.load_extension(f"{formatted_path}.{file.removesuffix('.py')}")
                        loaded.append(file.removesuffix('.py'))
                    except Exception:
                        logger.exception(f"Failed to load '{file}'")
            else:
                if not file in self.cog_folder_blacklist:
                    loaded.extend(self.load_cogs(file))

        if folder is None:
            logger.info(f"Loaded {len(loaded)} cogs: {', '.join(loaded)} ({perf_counter() - start:.2f}s)")
        return loaded
    
    async def on_connect(self):
        logger.info("Connected. Registering commands...")
        await self.sync_commands()
        await self.register_commands()
    
    async def on_disconnect(self):
        if self.disconnect_time is None:
            self.disconnect_time = perf_counter()
            logger.warning("Disconnected from Discord")

    async def on_resumed(self):
        self.log_reconnected()

    def log_reconnected(self):
        if self.disconnect_time is not None:
            logger.info(f"Reconnected, took {perf_counter() - self.disconnect_time:.2f} seconds.")
            self.disconnect_time = None

    async def on_ready(self):
        if self.start_time is not None:
            logger.info(f"Ready, took {perf_counter() - self.start_time:.2f} seconds.")
            self.start_time = None
            self.disconnect_time = None
        elif self.disconnect_time is not None:
            self.log_reconnected()
        else:
            logger.info("Ready")

if __name__ == "__main__":
    exit("The bot cannot be run directly from the bot file.")
