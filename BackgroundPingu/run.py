import logging
from discord.errors import HTTPException
from time import sleep

from BackgroundPingu.bot import main
from BackgroundPingu import secrets
from loghelper.data import issues_sorter, mods_getter
from loghelper.logging_config import setup_logging

logger = logging.getLogger(__name__)

def run_bot():
    try:
        main.BackgroundPingu().run(secrets.Discord.TOKEN)
    except HTTPException as e:
        if e.status == 429:  # 429 is the status code for rate limiting
            logger.warning("We are being rate-limited. Sleeping for 10 minutes...")
            sleep(600)
        else:
            logger.error("An HTTP error occurred:")
            raise e

if __name__ == "__main__":
    setup_logging()
    mods_getter.get_mods()
    issues_sorter.sort()
    run_bot()
