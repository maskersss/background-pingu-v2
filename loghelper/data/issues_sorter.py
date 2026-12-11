import json, logging
from pathlib import Path

logger = logging.getLogger(__name__)

def sort():
    path = Path(__file__).parent / "issues.json"
    added_periods = 0
    with open(path, "r") as f:
        strings = json.load(f)
        for key, string in strings.items():
            if not string[len(string) - 1] in [".", ",", ";", "!", "?", "*", ":", ")", "}", "`"]:
                strings[key] = string + "."
                added_periods += 1
        with open(path, "w") as w:
            json.dump(dict(sorted(strings.items())), w, indent=4)
    logger.info(f"Sorted {len(strings)} issues, added {added_periods} period{'s' if added_periods != 1 else ''}")

if __name__ == "__main__":
    sort()
