MAX_STARTING_LOG_LINES = 3500
MAX_ENDING_LOG_LINES = 6000

SERVER_SUPPORT_BOT_CHANNEL_IDS = [
    # server id         , support channel id , bot cmds channel id
    (83066801105145856  , 727673359860760627 , 433058639956410383 ), # javacord
    (1056779246728658984, 1074385256070791269, 1074343944822992966), # rankedcord
    (1262887973154848828, 1262901524619595887, 1271835972912545904), # seedqueuecord
    (1472102343381352539, 1472103453806563484, 1472498007877484724), # toolscreencord
    (1062467800641306696, 1062467804877561878, None               ), # jinglecord
    (1095808506239651942, 1424239180313264250, 1467700446989910199), # linuxcord
    (1115090280719339520, 1115780015943061595, 1115804537006071890), # maccord
    (933654537057738812 , 933914673437368380 , 1123664786341773432), # fsgcord
    (1033677387143061574, 1033763530798800908, None               ), # srigtcord
    (1493030345048719483, 1495250366873206965, 1507390946910928916), # draftoutcord
    (1567936318644953279, 1575373548028035132, 1567998751698718810), # tandemcord
    (1553408353529630830, None,                1553457449648918640), # requested, random server
    (781169188550869022 , 1071138999604891729, None               ), # for testing
]
BUG_REPORT_CHANNEL_IDS = [
    1076298795496775710, # rankedcord
    1506411992620072960, # draftoutcord
    1572462717313482874, # tandemcord
]

IGNORED_USERS = [
    473868086773153793,    # zeppelin
    1110166332059697222,   # pingu
    834848683697635328,    # test
]

COMMAND_DELAY = 5.0        # seconds

IGNORE_FLAG   = r"/[xX]\s*$"

LEGALMODS_JSON_URL = "https://meta.mc.sr/schema-7/mods.json"

MINIMUM_MOD_VERSIONS = [
    # mod name substring, version , name         , update link
    ("mcsrranked"       , "6.0.12", "MCSR Ranked", "https://modrinth.com/mod/mcsr-ranked/versions/"),
    ("draftout"         , "1.18.0", "Draftout"   , "https://modrinth.com/mod/draftout/versions/"   ),
    ("fsg-mod"          , "2.4.1" , "FSG Mod"    , "https://modrinth.com/mod/fsg-mod/versions/"    ),
]

# 1.16.1 only
# other mods may not work, i.e. antigone's & krypton's versions get extracted as 1.16.1
MINIMUM_LEGAL_MOD_VERSIONS = [
    # mod name substring , version , name
    ("seedqueue"         , "1.8.1" , "SeedQueue"         ),
    ("sodium"            , "2.3.0" , "Sodium"            ),
    ("worldpreview"      , "6.0.0" , "WorldPreview"      ),
    ("antiresourcereload", "1.2.1" , "AntiResourceReload"),
    ("chunkcacher"       , "any"   , "Chunkcacher"       ),
]

LINK_PATTERN = r"https:\/\/(?:api\.)?(?:pastee\.dev|paste.ee)\/.\/\w+|https://(?:api\.)?mclo\.gs/(?:1/raw/)?\w+|https?:\/\/[\w\-_\/.]+\.(?:json|txt|log|tdump)\?(?:backend=[^&]+&)?ex=[^&]+&is=[^&]+&hm=[^&]+&|https?:\/\/[\w\-_\/.]+\.(?:json|txt|log|tdump)"
# there's more hardcoded stuff in the code so you generally can't just update ^