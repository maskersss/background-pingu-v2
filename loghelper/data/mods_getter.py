import json, logging, requests
from pathlib import Path

from loghelper.config import LEGALMODS_JSON_URL

logger = logging.getLogger(__name__)

ignored = []

def get_mods(start: bool=True):
    """I hate python semver. If it wasn't for that I wouldn't have to do all this..."""

    def format_version(version: str) -> str:
        if version.count(".") == 1: version += ".0"
        if version.count(".") != 2 and (len(version) <= 2 or version[2] != "w"):
            logger.warning(f"potentially invalid version while downloading mod metadata: {version}")
        return version

    path = Path(__file__).parent / "mods.json"
    mods = []
    link = LEGALMODS_JSON_URL
    if start: logger.info(f"Fetching mods from {link}")
    headers = {'Cache-Control': 'no-cache'}
    res = requests.get(link, headers=headers, timeout=10)
    if res.status_code == 200:
        content = res.text
        for item in ignored: content = content.replace(item, "")
        content = json.loads(content)
        content = content["mods"]
        for item in content:
            item.pop("description", "")
            item.pop("recommended", "")
            item.pop("traits", "")
            item.pop("modid", "")
            item["files"] = item.pop("versions", [])
            item["incompatible"] = item.pop("incompatibilities", [])
            for fi in item["files"]:
                fi.pop("sha1", "")
                fi.pop("sha512", "")
                fi.pop("size", "")
                fi["game_versions"] = [f"=={format_version(a)}" for a in fi.pop("target_version")]
                fi["name"] = fi["url"].split("/")[-1]
                fi["page"] = fi.pop("url")
            mods.append(item)
        with open(path, "w") as f:
            json.dump(mods, f, indent=4)
        if start: logger.info(f"Loaded {len(mods)} mods")
    else:
        logger.warning(f"Failed to fetch mods (HTTP {res.status_code})")

    return mods
