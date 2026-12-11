import logging, copy, sys

FORMAT = "[%(asctime)s] [%(name)s %(levelname)s] %(message)s"
RESET = "\033[0m"
COLORS = {
    logging.DEBUG: "\033[90m",
    logging.INFO: "\033[32m",
    logging.WARNING: "\033[33m",
    logging.ERROR: "\033[31m",
    logging.CRITICAL: "\033[1;31m",
}

class ColoredFormatter(logging.Formatter):
    def format(self, record):
        record = copy.copy(record)
        color = COLORS.get(record.levelno)
        if color:
            record.levelname = f"{color}{record.levelname}{RESET}"
            if record.levelno == logging.DEBUG or record.levelno >= logging.WARNING:
                record.msg = f"{color}{record.getMessage()}{RESET}"
                record.args = ()
        return super().format(record)

def setup_logging():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(ColoredFormatter(FORMAT))
    logging.basicConfig(
        level=logging.INFO,
        handlers=[handler],
    )
    logging.getLogger("discord").setLevel(logging.WARNING)
