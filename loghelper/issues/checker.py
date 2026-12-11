import semver, json, random, re
from packaging import version
from math import sqrt
from pathlib import Path
from ..data_loader import load_mods_json, load_issues_json
from ..parser import Log
from .builder import IssueBuilder
from ..parser import Log, ModLoader, OperatingSystem, LogType, Launcher
from ..config import *

class IssueChecker:
    def __init__(self,
        log: Log,
        link: str,
        server_id: int,
        channel_id: int,
        user_id: int,
        mode: str = "web",
        message_content: str | None = None,
        first_message: bool = False,
    ) -> None:
        self.legal_mods = load_mods_json()
        self.log = log
        self.link = link
        self.server_id = server_id
        self.channel_id = channel_id
        self.user_id = user_id
        self.mode = mode
        self.message_content = message_content
        self.first_message = first_message
        self.is_discord = (mode == "discord")
        self.is_web = (mode == "web")
        self.not_mods = [
            "Julti",
            "Jingle",
            "Toolscreen",
        ]
        self.java_17_mods = [
            "mcsr-tandem",
            "areessgee",
            "peepopractice",
            "standardsettings-1.2.3.1+1.16.5",
        ]
        self.outdated_java_17_mods = [
            "antiresourcereload-1.16.1-4.0.0",
            "speedrunapi-1.2+1.16.1",
            "hermes-0.12.0",
            "hermes-0.11",
        ]
        self.not_needed_java_17_mods = [
            "serversiderng",
        ]
        self.assume_as_latest = [
            "sodiummac",
            "optifine",
            "sodium-extra",
            "biomethreadlocalfix",
            "tab-focus",
            "voyager",
            "forceport",
        ]
        self.assume_as_legal = [
            "mcsrranked",
            "mcsr-tandem",
            "mangodfps",
            "statsperreset",
            "ninjabrain-bot",
        ] + self.not_mods
        self.assume_as_legal_draftout = [
            "draftout",
            "commandqmod",
            "no-telemetry",
            "nochatrestrictions",
        ]
        self.assume_as_legal_ranked = [
            "replaymod",
            "eyezoommod",
            "betteraasaving",
            "oneslot",
        ]
        self.mcsr_mods = [
            "draftout",
            "worldpreview",
            "anchiale",
            "sleepbackground",
            "StatsPerWorld",
            "z-buffer-fog",
            "tab-focus",
            "setspawn",
            "SpeedRunIGT",
            "standardsettings",
            "forceport",
            "lazystronghold",
            "antiresourcereload",
            "extra-options",
            "chunkcacher",
            "serverSideRNG",
            "peepopractice",
            "fast-reset",
            "antigone",
            "mcsrranked",
            "speedrunapi",
            "seedqueue",
            "glacier",
        ]
        self.general_mods = [
            "atum",
            "sodium",
            "lithium",
            "starlight",
            "krypton",
            "lazydfu",
            "dynamicfps",
            "voyager",
            "planifolia",
            "retino",
            "ferritecore",
        ]
        self.cmd_prefix = "!!" if self.server_id == 83066801105145856 else "/"
    
    def get_mod_metadata(self, mod_filename: str) -> dict | None:
        mod_filename = mod_filename.lower().replace("optifine", "optifabric")
        filename = mod_filename.replace(" ", "").replace("-", "").replace("+", "").replace("_", "")
        for mod in self.legal_mods:
            mod_name = mod["name"].lower().replace(" ", "").replace("-", "").replace("_", "")
            mod_name = "zbufferfog" if mod_name == "legacyplanarfog" else mod_name
            mod_name = "dynamicmenufps" if mod_name == "dynamicfps" else mod_name
            if mod_name.endswith("mod"): mod_name = mod_name[:-3]
            if mod_name in filename:
                return mod
        return None
    
    def get_latest_version(self, metadata: dict) -> bool:
        if self.log.minecraft_version is None: return None
        formatted_mc_version = self.log.minecraft_version
        if formatted_mc_version.count(".") == 1: formatted_mc_version += ".0"
        try: minecraft_version = semver.Version.parse(formatted_mc_version)
        except: return None
        latest_match = None
        for file_data in metadata["files"]:
            for game_version in file_data["game_versions"]:
                all_versions = game_version.split(" ")
                for version in all_versions:
                    try:
                        if minecraft_version.match(version):
                            latest_match = file_data
                            if str(minecraft_version) in version:
                                return latest_match
                    except ValueError: continue
        return latest_match

    def is_boateye_sens(self, sens: float) -> bool:
        tolerance = 0.0002 * sens  # 0.02% of given sens

        with open(Path(__file__).parent.parent / "data"/ "boatEyeSensitivitiesv1_16.txt", 'r') as file:
            for line in file:
                val = float(line.strip())
                if abs(val - sens) <= tolerance:
                    return True
        return False

    def get_dll(self, line: str) -> str | None:
        line = line.rsplit("hookTarget=", 1)[-1]

        match = re.search(r'path="[^"]+(?:\\|\/)([^"]+\.dll)"', line, re.IGNORECASE)
        if not match: return None
        dll_name = match.group(1).lower()

        matches = list(re.finditer(r'product="([^"]*)"', line))
        product_name = matches[-1].group(1) if matches else None

        if dll_name in [
            "toolscreen.dll",
            "opengl32.dll",        # ??
            "graphics-hook64.dll", # obs
        ]: return None
        if dll_name == "medal-hook64.dll": product_name = "Medal"
        if dll_name == "rtsshooks64.dll": product_name = "RivaTuner Statistics Server"

        if product_name is None:
            product_name = dll_name

        return product_name

    def check(self) -> IssueBuilder:
        if (self.is_discord
            and self.log.is_definitely_log
            and any(self.channel_id in [t[1], t[2]] for t in SERVER_SUPPORT_BOT_CHANNEL_IDS)
        ):
            should_always_reply = True
        else:
            should_always_reply = False
        builder = IssueBuilder(self.log, self.mode, should_always_reply)

        if self.log.has_pattern(r"^__PINGU__DOWNLOAD_ERROR__(\d+|timeout)__"):
            # when updating it, also update upload_button.disabled in views.py
            match = re.search(r"^__PINGU__DOWNLOAD_ERROR__(\d+|timeout)__", self.log._content)
            if "mclo.gs" in self.link: website = "<https://pastee.dev/>"
            else: website = "<https://mclo.gs/>"
            if not match is None: builder.error("failed_to_download_log", match.group(1), website)
            return builder

        is_mcsr_log = any(self.log.has_mod(mcsr_mod) for mcsr_mod in self.mcsr_mods) or self.log.minecraft_version == "1.16.1"
        found_crash_cause = False
        illegal_mods = []
        missing_mods = []
        checked_mods = {}
        outdated_mods = {}
        all_incompatible_mods = {}
        duplicate_mods = []
        footer = ""

        # ranked legal mods are all kinda weird, should maybe still yell at them idk
        if self.log.is_ranked_log: self.assume_as_legal += self.assume_as_legal_ranked
        if self.log.is_draftout_log: self.assume_as_legal += self.assume_as_legal_draftout

        if self.log.operating_system == OperatingSystem.MACOS: footer += " MacOS"
        elif self.log.operating_system == OperatingSystem.LINUX: footer += " Linux"

        if not self.log.launcher is None: footer += f" {self.log.launcher.value}"
        
        if not self.log.minecraft_version is None: footer += f" {self.log.minecraft_version}"

        if self.log.is_ranked_log: footer += " Ranked"
        elif self.log.is_draftout_log: footer += " Draftout"
        elif self.log.is_ssg_log: footer += " SSG"
        elif self.log.has_mod("fsg-mod"): footer += " FSG"
        elif self.log.is_tandem_log: footer += " Tandem"
        elif is_mcsr_log: footer += " RSG"
        elif not self.log.mod_loader is None: footer += f" {self.log.mod_loader.value}"
        
        if self.log.type in [
            LogType.HS_ERR_PID_LOG,
            LogType.CRASH_REPORT,
            LogType.THREAD_DUMP,
            LogType.LAUNCHER_LOG,
            LogType.TOOLSCREEN_LOG,
        ]:
            if self.log.type in [LogType.CRASH_REPORT, LogType.HS_ERR_PID_LOG] and self.log.stacktrace_hash:
                footer += f" {self.log.stacktrace_hash}"
            footer += f" {self.log.type.value}"
        elif self.log.type == LogType.LATEST_LOG:
            footer += " latest.log"
            if self.log.stacktrace or self.log.exitcode:
                if self.log.stacktrace_hash: footer += f" {self.log.stacktrace_hash}"
                footer += " crash"
        elif self.log.stacktrace or self.log.exitcode:
            if self.log.stacktrace_hash: footer += f" {self.log.stacktrace_hash}"
            footer += " crash"
        elif footer == "" and self.link == "message": footer += " message"
        elif self.link.endswith("standardsettings.json"): footer += " standardsettings.json"
        elif self.link.endswith("options.txt"): footer += " options.txt"
        else: footer += " log"
        
        builder.set_footer(footer.strip())

        if self.is_discord and self.log.leaked_session_id:
            builder.error("leaked_session_id_token")
        
        if self.is_discord and not self.link == "message" and self.log.leaked_pc_username:
            builder.info("leaked_username").add("upload_log_leaked_username")
            if self.log.lines > MAX_STARTING_LOG_LINES + MAX_ENDING_LOG_LINES:
                builder.add("upload_log_too_large", MAX_STARTING_LOG_LINES, MAX_ENDING_LOG_LINES)
        
        if self.link.endswith("standardsettings.json"):
            try:
                data = json.loads(self.log._content)
                sens = data["mouseSensitivity"]
                if isinstance(sens, dict): sens = sens["value"]
                if not self.is_boateye_sens(float(sens)):
                    builder.error("wrong_sens", sens, "standardsettings.json")
            except: pass
            
            found_crash_cause = True
        
        if self.link.endswith("options.txt"):
            match = re.search(r"mouseSensitivity:([0-9]*\.?[0-9]+)", self.log._content)
            if not match is None:
                sens = match.group(1)
                try:
                    if not self.is_boateye_sens(float(sens)):
                        builder.error("wrong_sens", sens, "options.txt")
                except ValueError:
                    pass
            
            found_crash_cause = True

        if is_mcsr_log:
            for mod in self.log.mods:
                metadata = self.get_mod_metadata(mod)
                if not metadata is None:
                    mod_name = metadata["name"]

                    try:
                        for incompatible_mod in metadata["incompatible"]:
                            if all_incompatible_mods[mod_name] is None:
                                all_incompatible_mods[mod_name] = [incompatible_mod]
                            else:
                                all_incompatible_mods[mod_name].append(incompatible_mod)
                    except KeyError: pass
                    
                    if mod_name.lower() in checked_mods and not mod_name.lower() == "optifabric":
                        duplicate_mods.append(mod_name)
                        if checked_mods[mod_name.lower()] and mod_name in outdated_mods:
                            outdated_mods.pop(mod_name)
                        else:
                            continue
                    
                    latest_version = self.get_latest_version(metadata)
                    if not latest_version is None and not (latest_version["name"] == mod or latest_version["version"].replace("+","").replace(" ","") in mod.replace("+","").replace(" ","")):
                        if all(not weird_mod in mod.lower() for weird_mod in self.assume_as_latest):
                            outdated_mods[mod_name] = latest_version["page"]
                            checked_mods[mod_name.lower()] = True
                    else: checked_mods[mod_name.lower()] = False
                elif all(not weird_mod.lower() in mod.lower() for weird_mod in self.assume_as_legal): illegal_mods.append(mod)
        
        if is_mcsr_log and len(self.log.whatever_mods) > 0:
            for recommended_mod in self.log.recommended_mods:
                if not self.log.has_mod(recommended_mod):
                    metadata = self.get_mod_metadata(recommended_mod)
                    if metadata is None: continue
                    latest_version = self.get_latest_version(metadata)
                    if latest_version is None: continue
                    missing_mods.append([recommended_mod, latest_version["page"]])
        
        if len(outdated_mods) + len(missing_mods) > 5:
            if len(missing_mods) == 0:
                builder.warning(
                    "outdated_mods",
                    len(outdated_mods),
                    "`, `".join([mod for mod in outdated_mods.keys()]),
                ).add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
            elif len(outdated_mods) == 0:
                builder.warning(
                    "missing_mods",
                    len(missing_mods),
                    "`, `".join([mod[0] for mod in missing_mods]),
                ).add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
            else:
                builder.warning(
                    "missing_and_outdated_mods",
                    len(missing_mods),
                    "s" if len(missing_mods) > 1 else "",
                    "`, `".join([mod[0] for mod in missing_mods]),
                    len(outdated_mods),
                    "s" if len(outdated_mods) > 1 else "",
                    "`, `".join([mod for mod in outdated_mods.keys()]),
                ).add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
        elif len(outdated_mods) + len(missing_mods) > 0:
            if len(outdated_mods) > 0:
                builder.note(
                    "outdated_mods_linked",
                    len(outdated_mods),
                    "s" if len(outdated_mods) > 1 else "",
                    "s" if len(outdated_mods) > 1 else "",
                    ", ".join(f"[**{name}**]({link})" for name, link in outdated_mods.items()),
                )
            if len(missing_mods) > 0:
                builder.warning(
                    "missing_mods_linked",
                    len(missing_mods),
                    "s" if len(missing_mods) > 1 else "",
                    "them" if len(missing_mods) > 1 else "it",
                    ", ".join(f"[**{name}**]({link})" for name, link in missing_mods),
                )
            builder.add(*self.log.update_mods).add(self.log.modcheck_v1_warning)

        for key, value in all_incompatible_mods.items():
            for incompatible_mod in value:
                if self.log.has_mod(incompatible_mod):
                    builder.error("incompatible_mod", key, incompatible_mod)
        
        if len(duplicate_mods) > 0:
            builder.note("duplicate_mods", "`, `".join(set(duplicate_mods)))
        
        if len(illegal_mods) > 0:
            if len(illegal_mods) > 6: temp = "s"
            elif len(illegal_mods) > 1: temp = f"s (`{'`, `'.join(illegal_mods)}`)"
            else: temp = f" (`{illegal_mods[0]}`)"
            builder.note("amount_illegal_mods", len(illegal_mods), temp)

        if len(self.log.mods) == 0:
            for mod in self.log.fabric_mods:
                if any(weird_mod.lower() in mod.lower() for weird_mod in self.assume_as_legal): continue
                metadata = self.get_mod_metadata(mod)
                if metadata is None: illegal_mods.append(mod)
            if is_mcsr_log and len(illegal_mods) > 0:
                if len(illegal_mods) > 6: temp = "s"
                elif len(illegal_mods) > 1: temp = f"s (`{'`, `'.join(illegal_mods)}`)"
                else: temp = f" (`{illegal_mods[0]}`)"
                builder.note(
                    "amount_illegal_mods",
                    len(illegal_mods),
                    temp,
                )
        
        if self.log.minecraft_version == "1.16.1" and not self.log.is_ranked_log:
            illegal_mod_versions = []
            for (filename, needed_ver, mod_name) in MINIMUM_LEGAL_MOD_VERSIONS:
                if needed_ver == "any":
                    if self.log.has_mod(filename):
                        illegal_mod_versions.append(mod_name)
                else:
                    mod_ver = self.log.get_mod_version(filename)
                    needed_ver = version.parse(needed_ver)
                    if mod_ver is not None and mod_ver < needed_ver:
                        illegal_mod_versions.append(f"{mod_name} {mod_ver}")
            if len(illegal_mod_versions) > 0:
                builder.warning("illegal_mod_versions", "`, `".join(illegal_mod_versions))
                builder.add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
        
        if self.log.launcher == Launcher.TL:
            builder.error("tl_malware").add(self.log.setup_guide)
        
        if (self.log.operating_system == OperatingSystem.MACOS
            and is_mcsr_log
            and self.log.has_mod("sodium") and not self.log.has_mod("sodiummac")
        ):
            if self.log.minecraft_version is None:
                builder.warning("not_using_mac_sodium", experimental=True)
            elif self.log.minecraft_version == "1.16.1":
                builder.warning("not_using_mac_sodium")
        
        wrong_not_needed_mods = []
        if not self.log.major_java_version is None and self.log.major_java_version < 17:
            wrong_mods = []
            wrong_outdated_mods = []

            for mod in self.java_17_mods:
                if self.log.has_mod(mod):
                    wrong_mods.append(mod)
            for mod in self.outdated_java_17_mods:
                if self.log.has_mod(mod):
                    wrong_outdated_mods.append(mod)
            for mod in self.not_needed_java_17_mods:
                if self.log.has_mod(mod):
                    wrong_not_needed_mods.append(mod)
            
            if len(wrong_mods) == 0:
                for mod in self.java_17_mods:
                    if self.log.has_content_in_stacktrace(mod):
                        wrong_mods.append(mod)
            
            if len(wrong_mods) > 0:
                wrong_mods += wrong_outdated_mods
                builder.error(
                    "need_java_17_mods",
                    "mods" if len(wrong_mods) > 1 else "a mod",
                    "`, `".join(wrong_mods),
                    "s" if len(wrong_mods) == 1 else "",
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.java_update_guide)
                if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
                found_crash_cause = True
            elif len(wrong_outdated_mods) > 0:
                builder.error(
                    "need_java_17_outdated_mods",
                    "mods" if len(wrong_outdated_mods) > 1 else "a mod",
                    "`, `".join(wrong_outdated_mods),
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                    "it" if len(wrong_outdated_mods) == 1 else "them"
                ).add(self.log.java_update_guide)
                if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
                found_crash_cause = True
        
        if not found_crash_cause:
            if self.log.has_content("require the use of Java 25"):
                builder.error(
                    "need_new_java_mc",
                    25,
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.java_update_guide)
                found_crash_cause = True
            elif self.log.has_pattern(r"require the use of Java 1(7|6)"):
                builder.error(
                    "need_new_java_mc",
                    17,
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.java_update_guide)
                found_crash_cause = True
            elif (self.log.is_newer_than("26.1")
                and not self.log.major_java_version is None
                and self.log.major_java_version < 25
            ):
                builder.error(
                    "need_new_java_mc",
                    25,
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.java_update_guide)
                found_crash_cause = True
            elif (self.log.is_newer_than("1.20.5")
                and not self.log.major_java_version is None
                and self.log.major_java_version < 21
            ):
                builder.error(
                    "need_new_java_mc",
                    21,
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.java_update_guide)
                found_crash_cause = True
        
        if not found_crash_cause and len(wrong_not_needed_mods) == 0:
            needed_java_version = None
            if self.log.has_content("java.lang.UnsupportedClassVersionError"):
                match = re.compile(r"class file version (\d+\.\d+)").search(self.log._content)
                if not match is None:
                    needed_java_version = round(float(match.group(1))) - 44
            compatibility_match = re.compile(r"The requested compatibility level (JAVA_\d+) could not be set.").search(self.log._content)
            if not compatibility_match is None:
                try:
                    parsed_version = int(compatibility_match.group(1).split("_")[1])
                    if needed_java_version is None or parsed_version > needed_java_version:
                        needed_java_version = parsed_version
                except: pass
            if not needed_java_version is None:
                builder.error(
                    "need_new_java",
                    needed_java_version,
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.java_update_guide)
                if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
                found_crash_cause = True
            elif self.log.has_content("java.lang.UnsupportedClassVersionError: net/minecraft/class_310"):
                builder.error(
                    "need_new_java",
                    17,
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.setup_guide)
                found_crash_cause = True
        
        pattern = r"This instance is not compatible with Java version (\d+)\.\n+Please switch to one of the following Java versions for this instance:\nJava version (\d+)"
        match = re.search(pattern, self.log._content)
        if not found_crash_cause and not match is None:
            switch_java = False
            if self.log.is_newer_than("26.1"):
                try:
                    current_version = int(match.group(1))
                    switch_java = (current_version < 25)
                except: switch_java = True
            elif self.log.is_newer_than("1.20.5"):
                try:
                    current_version = int(match.group(1))
                    switch_java = (current_version < 21)
                except: switch_java = True
            elif self.log.is_newer_than("1.17"):
                try:
                    current_version = int(match.group(1))
                    switch_java = (current_version < 17)
                except: switch_java = True
            elif self.log.mod_loader == ModLoader.FORGE: switch_java = True
            if switch_java:
                current_version = match.group(1)
                compatible_version = match.group(2)
                builder.error(
                    "incorrect_java_prism",
                    current_version,
                    compatible_version,
                    compatible_version,
                    " (download the `.msi` file)" if self.log.operating_system == OperatingSystem.WINDOWS else
                    " (download the `.pkg` file)" if self.log.operating_system == OperatingSystem.MACOS else
                    "",
                    compatible_version
                )
            else: builder.error("java_comp_check")
            found_crash_cause = True
        
        if not found_crash_cause and any(self.log.has_pattern(crash_32_bit_java) for crash_32_bit_java in [
            r"Could not reserve enough space for",
            r"Invalid (maximum|initial) heap size",
            r"OpenAL32\.dll",
        ]):
            builder.error("32_bit_java_crash").add(self.log.java_update_guide)
            if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                builder.add("read_pls")
            found_crash_cause = True
        
        if not found_crash_cause and (any(self.log.has_content(broken_java) for broken_java in [
            "Could not start java:\n\n\nCheck your ",
            "Incompatible magic value 0 in class file sun/security/provider/SunEntries",
            "Assertion `version->filename == NULL || ! _dl_name_match_p (version->filename, map)' failed"
        ]) or self.log.has_pattern(r"The java binary \"(.+)\" couldn't be found")):
            builder.error("broken_java").add(self.log.java_update_guide)
            if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                builder.add("read_pls")
            found_crash_cause = True
        
        if not found_crash_cause and self.log.has_content("The java binary \"\" couldn't be found"):
            if self.log.has_content("Please set up java in the settings."): # java isn't selected globally & no override
                builder.error("no_java").add(self.log.java_update_guide)
                if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
            else: # java isn't selected in instance settings
                builder.error("no_java").add(self.log.java_update_guide)
                if self.log.is_prism and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
                else: builder.add("java_override_warning")
            found_crash_cause = True
        
        if not found_crash_cause and self.log.has_content("java.awt.AWTError: Assistive Technology not found: org.GNOME.Accessibility.AtkWrapper"):
            builder.error("headless_java")
            found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.type in [None, LogType.FULL_LOG]
            and self.log.has_content("VM option '")
        ):
            pattern = r" VM option '(.*)\n\s*'"
            match = re.search(pattern, self.log._content)
            if not match is None:
                builder.error("newline_in_java_args", self.log.get_java_arg(match.group(1)))
                builder.add(*self.log.java_arg_guide)
                found_crash_cause = True
            
            pattern = r" VM option '(.*)'"
            match = re.search(pattern, self.log._content)
            if not match is None:
                if "UseZGC" in match.group(1):
                    builder.error("java_8_zgc", self.log.major_java_version).add(self.log.java_update_guide)
                    if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                        builder.add("read_pls")
                else:
                    builder.error("wrong_java_arg", self.log.get_java_arg(match.group(1)))
                    builder.add(*self.log.java_arg_guide)
                found_crash_cause = True
        
        if (not found_crash_cause
            and not self.log.major_java_version is None
            and self.log.major_java_version < 17 
            and self.log.has_java_argument("UseZGC")
        ):
            builder.error("java_8_zgc", self.log.major_java_version).add(self.log.java_update_guide)
            if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                builder.add("read_pls")
            found_crash_cause = True
        
        if self.log.has_content("mcwrap.py"):
            if self.log.launcher in [None, Launcher.MULTIMC] or not self.log.has_content("mac-lwjgl-fix"):
                builder.error("m1_multimc_hack").add("mac_setup_guide")
        
        elif not found_crash_cause and any(self.log.has_pattern(using_32_bit_java) for using_32_bit_java in [
            r"is not matching your system architecture. You might want to ",
            r", using 32 \((.+)\) architecture, from"
        ]):
            if self.log.operating_system == OperatingSystem.MACOS and not self.log.is_prism:
                builder.error("arm_java_multimc").add("mac_setup_guide").add("prism_mmc_migrate")
                if self.log.has_content("Failed to locate library"): found_crash_cause = True
            else:
                builder.error("32_bit_java").add(self.log.java_update_guide)
                if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
                found_crash_cause = True
        
        elif (not found_crash_cause
            and is_mcsr_log
            and not self.log.major_java_version is None
            and self.log.major_java_version < 17
        ):
            if any(self.log.has_content(java_8_network) for java_8_network in [
                "sun.security.provider.certpath.SunCertPathBuilderException: unable to find valid certification path to requested target",
                "java.security.InvalidKeyException: Illegal key size or default parameters",
            ]):
                builder.error("java_8_network", self.log.major_java_version).add(self.log.java_update_guide)
                if self.log.is_multimc_or_fork and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
                if not self.log.stacktrace and not self.log.exitcode:
                    found_crash_cause = True
            elif self.log.has_pattern(r"no (?:awt|freetype|snappyjava) in java\.library\.path"):
                builder.error(
                    "need_new_java",
                    17,
                    f", but you're using `Java {self.log.major_java_version}`" if not self.log.major_java_version is None else "",
                ).add(self.log.java_update_guide)
                found_crash_cause = True
            else:
                builder.note("not_using_java_17", self.log.major_java_version).add(self.log.java_update_guide)
                if self.log.is_prism and self.log.operating_system != OperatingSystem.LINUX:
                    builder.add("read_pls")
        
        if (self.log.operating_system == OperatingSystem.MACOS
            and not self.log.is_intel_mac
            and self.log.is_multimc_or_fork
            and not self.log.has_content("32-bit architecture")
            and not self.log.has_pattern(r"aarch64\)? architecture")
        ):
            if self.log.launcher == Launcher.MULTIMC:
                if self.log.is_arm_mac:
                    builder.warning("mac_use_prism")
                else:
                    builder.note("mac_use_prism")
                builder.add(self.log.setup_guide).add("prism_mmc_migrate")
            elif self.log.is_prism and self.log.has_pattern(r"using 64 \((?:x86_64|amd64)\) architecture"):
                if self.log.is_arm_mac:
                    builder.warning("mac_use_arm_java")
                else:
                    builder.note("mac_use_arm_java")
                if not found_crash_cause: builder.add(self.log.java_update_guide).add("read_pls")
        
        if (self.log.is_arm_windows
            and self.log.is_multimc_or_fork
            and not self.log.has_content("32-bit architecture")
            and not self.log.has_pattern(r"aarch64\)? architecture")
        ):
            if self.log.launcher == Launcher.MULTIMC:
                builder.warning("snapdragon_use_prism")
                builder.add(self.log.setup_guide).add("prism_mmc_migrate")
            elif self.log.is_prism and self.log.has_pattern(r"using 64 \((?:x86_64|amd64)\) architecture"):
                builder.warning("snapdragon_use_arm_java")
                if not found_crash_cause: builder.add(self.log.java_update_guide).add("read_pls")
        
        if (not found_crash_cause
            and self.log.has_pattern(r"java\.lang\.IllegalArgumentException: (Unsupported )?Class file major version ")
        ):
            mod_loader = self.log.mod_loader.value if self.log.mod_loader is not None else "mod"
            builder.error("new_java_old_fabric_crash", mod_loader, mod_loader)
            if not self.log.major_java_version is None and self.log.major_java_version > 25:
                builder.add("too_new_java")
            else:
                builder.add(self.log.fabric_guide, "update")
            found_crash_cause = True
            
        elif any(self.log.has_content_in_stacktrace(crash) for crash in [
            "java.lang.ClassNotFoundException: can't find class com.llamalad7.mixinextras",
            "java.lang.ClassNotFoundException: com.llamalad7.mixinextras",
            "$zmm000$setspawnmod$failOnNonRandomSpawns",
        ]):
            builder.error("old_fabric_crash").add(self.log.fabric_guide, "update")
            found_crash_cause = True
        
        elif any(self.log.has_content(crash) for crash in [
            " or later of mod 'Fabric Loader' (fabricloader), but only the wrong version is present: ",
        ]):
            builder.error("old_fabric_crash").add(self.log.fabric_guide, "update")
            found_crash_cause = True
        
        elif not self.log.fabric_version is None:
            highest_srigt_ver = None
            for mod in self.log.mods:
                if "speedrunigt" in mod.lower():
                    match = re.compile(r"-(\d+(?:\.\d+)?)\+").search(mod)
                    if not match is None:
                        try: ver = version.parse(match.group(1))
                        except: continue
                        if highest_srigt_ver is None or ver > highest_srigt_ver:
                            highest_srigt_ver = ver
            if not highest_srigt_ver is None and highest_srigt_ver < version.parse("13.3") and self.log.fabric_version > version.parse("0.14.14"):
                builder.error("incompatible_srigt")
                found_crash_cause = True
            
            if self.log.fabric_version < version.parse("0.17.0"):
                builder.warning("relatively_old_fabric").add(self.log.fabric_guide, "update")
            elif self.log.fabric_version < version.parse("0.18.0"):
                builder.note("old_fabric").add(self.log.fabric_guide, "update")
        
        if (not found_crash_cause
            and all(mod.endswith(".mrpack") or mod.endswith(".mrpack.jar") for mod in self.log.mods)
            and self.log.has_content(".mrpack\n")
        ):
            builder.error("using_modpack_as_mod", self.log.launcher.value if self.log.launcher is not None else "your launcher")

        if len(self.log.mods) > 0 and self.log.mod_loader == ModLoader.VANILLA:
            if any(self.log.has_library(loader) for loader in ["forge", "fabric", "quilt"]):
                builder.error("broken_loader", self.log.edit_instance)
            else:
                builder.error("no_loader").add(self.log.fabric_guide, "install")
        
        if is_mcsr_log and not self.log.mod_loader in [None, ModLoader.FABRIC, ModLoader.VANILLA]:
            builder.error("using_other_loader_mcsr", self.log.mod_loader.value).add(self.log.fabric_guide, "install")
            found_crash_cause = True
        
        if not found_crash_cause:
            has_fabric_mod = any(self.log.has_mod(mcsr_mod) for mcsr_mod in self.mcsr_mods) or self.log.has_mod("fabric")
            has_forge_mod = self.log.has_mod("forge")
            
            if has_forge_mod and not has_fabric_mod:
                if self.log.mod_loader == ModLoader.FABRIC:
                    builder.error("rong_modloader", "Forge", "Fabric")
                    found_crash_cause = True
            elif has_fabric_mod and not has_forge_mod and self.log.mod_loader == ModLoader.FORGE:
                builder.error("rong_modloader", "Fabric", "Forge")
                found_crash_cause = True
        
        all_modloaders = [
            "fabric-loader",
            "forge",
            "quilt-loader",
        ]
        found_modloaders = [modloader for modloader in all_modloaders if self.log.has_library(modloader)]
        if len(found_modloaders) > 1:
            builder.error("multiple_modloaders", "`, `".join(found_modloaders), self.log.edit_instance)
            found_crash_cause = True

        if self.log.has_content("java.lang.OutOfMemoryError"):
            builder.error("too_little_ram_crash").add(*self.log.ram_guide)
            found_crash_cause = True
        elif not self.log.max_allocated is None:
            if not any(temp is None for temp in self.log.recommended_min_allocated):
                min_limit_0, min_limit_1, min_limit_2 = self.log.recommended_min_allocated
                if self.log.max_allocated < min_limit_1 and self.log.exitcode == -805306369 and self.log.stacktrace is None:
                    builder.note("too_little_ram_crash", experimental=True).add(*self.log.ram_guide)
                elif self.log.max_allocated < min_limit_2:
                    builder.warning("too_little_ram").add(*self.log.ram_guide)
                elif self.log.max_allocated < min_limit_1:
                    builder.note("too_little_ram").add(*self.log.ram_guide)
            
            if (is_mcsr_log
                and not any(temp is None for temp in self.log.recommended_max_allocated)
                and len(self.log.whatever_mods) > 0
            ):
                max_limit_0, max_limit_1, max_limit_2 = self.log.recommended_max_allocated
                if self.log.max_allocated > max_limit_0:
                    builder.warning("too_much_ram").add(*self.log.ram_guide)
                elif self.log.max_allocated > max_limit_1:
                    builder.note("too_much_ram").add(*self.log.ram_guide)

        if (self.log.has_content("There is not enough space on the disk")
            or self.log.has_content("No space left on device")
        ):
            if self.log.operating_system in [OperatingSystem.WINDOWS, None]:
                builder.error("out_of_disk_space_windows")
            else:
                builder.error("out_of_disk_space")
            found_crash_cause = True
        
        if not found_crash_cause and any(self.log.has_pattern(oom_on_pc) for oom_on_pc in [
            r"There is insufficient memory for the Java Runtime Environment to continue",
            r"GL_OUT_OF_MEMORY",
            r"memory allocation (.*) failed",
        ]):
            if all(not self.log.has_pattern(using_32_bit_java) for using_32_bit_java in [
                r"is not matching your system architecture. You might want to ",
                r", using 32 \((.+)\) architecture, from"
            ]):
                builder.error("out_of_memory_pc", experimental=True)
                if self.log.operating_system in [OperatingSystem.WINDOWS, None]:
                    builder.add("oompc_paging").add("oompc_idk")
                else:
                    builder.add("oompc_paging_nonwindows").add("oompc_idk")
            found_crash_cause = True

        if (not found_crash_cause
            and any(self.log.has_content(pc_oom) for pc_oom in [
                "Not enough RAM available to launch this instance",
                "The system is under high memory pressure",
            ])
        ):
            if not self.log.has_content("Main class:"):
                builder.error("out_of_memory_pc_warning")
                found_crash_cause = True
            else:
                builder.warning("out_of_memory_pc_warning")
        
        if (self.log.has_mod("phosphor")
            and (self.log.minecraft_version is None
                 or self.log.is_newer_than("1.14") )
        ):
            builder.note("starlight_better")
            metadata = self.get_mod_metadata("starlight")
            if not metadata is None:
                latest_version = self.get_latest_version(metadata)
                if not latest_version is None:
                    builder.add("mod_download", metadata["name"], latest_version["page"])
                
        if (not found_crash_cause
            and self.log.operating_system in [None, OperatingSystem.MACOS]
            and not self.log.is_newer_than("1.17")
            and self.log.has_content("Terminating app due to uncaught exception 'NSInternalInconsistencyException'")
        ):
            builder.error("mac_too_new_java")
            found_crash_cause = True
        
        if not self.log.is_newer_than("1.17") and self.log.has_content_in_stacktrace("Pixel format not accelerated"):
            builder.error("unsupported_intel_gpu")
            found_crash_cause = True
        
        if self.log.has_content_in_stacktrace("Tried to play a broken sound file from a SeedQueue customization pack"):
            if self.server_id == 1262887973154848828: builder.error("sq_empty_sound_file")
            else: builder.error("sq_empty_sound_file_invite")
            found_crash_cause = True
        
        if not found_crash_cause and self.log.has_content("Z garbage collector is not supported by Graal"):
            builder.error("zgc_graalvm_crash")
            found_crash_cause = True
        
        if not found_crash_cause and self.log.has_content("SoftMaxHeapSize must be less than or equal to the maximum heap size"):
            builder.error("wrong_java_arg", self.log.get_java_arg("-XX:SoftMaxHeapSize"))
            found_crash_cause = True
        
        if (is_mcsr_log
            and not self.log.java_arguments is None
            and (self.log.pc_ram is None or self.log.pc_ram > 5000)
            and not self.log.is_newer_than("1.20.5")
        ):
            temp = False
            if not self.log.has_java_argument("UseZGC"):
                if self.log.is_seedqueue_log and not self.log.has_mod("fsg-mod"):
                    builder.note("use_zgc")
                    temp = True
            else:
                if (not self.log.major_java_version is None
                    and self.log.major_java_version >= 23
                    and (self.log.major_java_version >= 24
                         or not self.log.has_java_argument("-XX:-ZGenerational"))
                ):
                    builder.warning("dont_use_java_23_plus").add(self.log.java_update_guide)
                if self.log.has_java_argument("-XX:+ZGenerational"):
                    builder.warning("use_zgenerational_is_bad")
                    temp = True
            if self.log.is_seedqueue_log and temp:
                if self.server_id == 83066801105145856:
                    builder.add("java_guide_javacord").add("javacord_slash_cmds")
                else:
                    builder.add("java_guide")
        
        if is_mcsr_log and not self.log.java_arguments is None:
            args = [
                "SoftMaxHeapSize",
                "ActiveProcessorCount",
                "ConcGCThreads",
            ]
            args = [self.log.get_java_arg(arg) for arg in args if self.log.has_java_argument(arg)]
            if len(args) > 0:
                builder.note(
                    "dont_use_java_arg",
                    "`, `".join(args),
                    "s" if len(args) > 1 else "",
                )
        
        if not found_crash_cause and self.log.has_content("Could not find or load main class"):
            pattern = r"Could not find or load main class (.*)\n"
            match = re.search(pattern, self.log._content)
            if not match is None:
                if match.group(1) == "":
                    builder.error("newline_in_java_args", " ")
                    builder.add(*self.log.java_arg_guide)
                else:
                    builder.error("wrong_java_arg", self.log.get_java_arg(match.group(1)))
                found_crash_cause = True

        if self.log.has_content("(missing)\n") and self.log.has_content("Launched instance in offline mode"):
            builder.error("online_launch_required", self.log.edit_instance)
            found_crash_cause = True
        
        elif self.log.has_content("Couldn't extract native jar"):
            builder.error("locked_libs")
            found_crash_cause = True
        
        if (self.log.mod_loader in [ModLoader.FORGE, None]
            and not is_mcsr_log
            and self.log.has_content("ClassLoaders$AppClassLoader cannot be cast to class java.net.URLClassLoader")
        ):
            builder.error("forge_too_new_java").add(self.log.java_update_guide)
            found_crash_cause = True
        
        # linux crashes start
        if (not found_crash_cause
            and self.log.operating_system in [None, OperatingSystem.LINUX]
        ):
            if (self.log.has_content("BadWindow (invalid Window parameter)")
                and not self.log.has_library("3.3.3/lwjgl")
                and not self.log.is_newer_than("1.21.5")
            ):
                builder.error("update_lwjgl")
                found_crash_cause = True
            
            elif (not self.log.has_env_var("__GL_THREADED_OPTIMIZATIONS")
                  and self.log.has_content("[libnvidia-glcore.so")
            ):
                builder.error("linux_nvidia_crash")
                found_crash_cause = True
        
            elif self.log.has_content("[libopenal.so"):
                builder.error("openal_crash")
                found_crash_cause = True
            
            elif self.log.has_content("at org.lwjgl.opengl.LinuxDisplay.getAvailableDisplayModes"):
                builder.error("missing_xrandr")
                found_crash_cause = True
            
            elif (is_mcsr_log
                  and self.log.has_pattern(r"^Prism Launcher version: .* \(flatpak\)")
            ):
                if self.log.has_pattern(r"The wrapper command .* couldn't be found."):
                    builder.error("flatpak_sandboxing")
                    found_crash_cause = True
                else:
                    builder.warning("dont_use_flatpak")
            
            elif self.log.has_content("The wrapper command \"waywall\" couldn't be found."):
                builder.error("waywall_not_on_path")
                found_crash_cause = True
            
            elif (not self.log.has_env_var("__GL_THREADED_OPTIMIZATIONS")
                  and self.log.has_content("GLFW error 65544: EGL: Failed to clear current context: An EGLDisplay argument does not name a valid EGL display connection")
            ):
                builder.error("linux_nvidia_crash")
                found_crash_cause = True
                
            if is_mcsr_log and self.log.has_library("3.2.2/lwjgl"):
                builder.note("update_lwjgl")
            
            if (self.log.is_waywall_log
                and self.log.java_arguments
                and not self.log.has_pattern(r"waywall.*--allow-mc-x11")
            ):
                if self.log.is_newer_than("26.3"):
                    if not self.log.has_env_var("SDL_VIDEO_DRIVER=wayland"):
                        builder.error("waywall_missing_glfw_super_latest")
                        found_crash_cause = True
                    if self.log.has_java_argument("-DMC_DEBUG_PREFER_WAYLAND"):
                        builder.error("waywall_missing_glfw_super_latest_java_arg")
                elif self.log.is_newer_than("26.1"):
                    if not self.log.has_java_argument("-DMC_DEBUG_PREFER_WAYLAND"):
                        builder.error("waywall_missing_glfw_latest")
                        found_crash_cause = True
                else:
                    if not self.log.has_java_argument("-Dorg.lwjgl.glfw.libname="):
                        builder.error("waywall_missing_glfw")
                        found_crash_cause = True
                
            pattern = r"\[ERR\] \[(waywall/config/.*?\.c):(\d+)\] ?(?:failed to start action:|failed to load config:)?\s?(?P<error>[\s\S]*?)(?:\n\[|$)"
            match = re.search(pattern, self.log._content)
            if not match is None:
                if self.log.lines > 25:
                    match = match.group("error").strip()
                    match = match.split("\nProcess")[0].strip()
                    match = match.replace("\n", "\\n")[:600]
                    builder.error("waywall_wrong_config", match)
                found_crash_cause = True
            
            if self.log.has_content_in_stacktrace("libsnappyjava.so: libc.musl-x86_64.so.1: cannot open shared object file: No such file or directory"):
                builder.error("linux_ranked_musl", experimental=True)
                found_crash_cause = True
            
            if self.log.has_content_in_stacktrace("libXtst.so.6: cannot open shared object file: No such file or directory"):
                builder.error("linux_nixos_fairplay", experimental=True)
                if self.log.is_ranked_log: builder.add("fairplay_ranked_useless")
                found_crash_cause = True
            
            if not found_crash_cause and self.log.has_content("amdgpu: The CS has cancelled because the context is lost. This context is innocent."):
                builder.error("linux_change_java", experimental=True)
                found_crash_cause = True
            
            if self.log.is_waywall_log and self.log.has_mod("sleepbackground"):
                builder.note("waywall_sleepbg")
            
            if self.log.has_env_var("GL_THREADED_OPTIMIZATIONS") and not self.log.has_env_var("__GL_THREADED_OPTIMIZATIONS"):
                builder.warning("linux_nvidia_crash_misspell")
        # linux crashes end

        if self.log.is_arm_windows:
            if is_mcsr_log and self.log.has_library("3.2.2/lwjgl"):
                builder.note("update_lwjgl")

        if is_mcsr_log and not self.log.is_newer_than("1.21.5"):
            if self.log.has_library("3.4.3/lwjgl"):
                builder.error("lwjgl_3_4_3")
                if self.log.has_content_in_stacktrace("glfw"): found_crash_cause = True
            elif self.log.has_library("3.4.1/lwjgl"):
                builder.error("lwjgl_3_4_1")
                if self.log.has_content_in_stacktrace("glfw"): found_crash_cause = True
            elif self.log.has_library("3.3.6/lwjgl"):
                builder.error("lwjgl_3_3_6")
                if self.log.has_content_in_stacktrace("glfw"): found_crash_cause = True
        
        if self.log.has_content_in_stacktrace("GL_FRAMEBUFFER_INCOMPLETE_ATTACHMENT"):
            if self.log.operating_system == OperatingSystem.MACOS:
                builder.error("gl_framebuffer_macos")
                if not self.log.has_mod("retino"): builder.add(*self.log.update_mods)
            else:
                temp = ""
                for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
                    if self.server_id == server_id and not bot_cid is None:
                        temp = f" in <#{bot_cid}>"
                        break
                builder.error("gl_framebuffer", self.cmd_prefix, self.cmd_prefix, temp,
                                experimental=(self.log.operating_system == OperatingSystem.LINUX))
            found_crash_cause = True
        
        if (not found_crash_cause
            and is_mcsr_log
            and (self.log.operating_system == OperatingSystem.MACOS
                 or self.log.has_mod("sodiummac"))
            and self.log.has_content_in_stacktrace("java.lang.IndexOutOfBoundsException")
        ):
            builder.error("macos_armorstand_crash")
            found_crash_cause = True

        if (not found_crash_cause
            and self.log.operating_system in [None, OperatingSystem.LINUX]
            and (self.log.has_content("org.lwjgl.LWJGLException: Could not choose GLX13 config")
                 or self.log.has_content("GLFW error 65545: GLX: Failed to find a suitable GLXFBConfig"))
        ):
            experimental = not self.log.has_pattern(r"^Prism Launcher version: .* \(flatpak\)")
            builder.error("outdated_nvidia_flatpak_driver", experimental=experimental)
            found_crash_cause = True
        
        if (not found_crash_cause
            and is_mcsr_log
            and self.log.operating_system in [None, OperatingSystem.LINUX]
            and self.log.has_pattern(r"^Prism Launcher version: .* \(snap\)")
        ):
            if self.log.has_pattern(r"The wrapper command .* couldn't be found."):
                builder.error("snap_sandboxing")
                found_crash_cause = True
            else:
                builder.warning("dont_use_snap")
        
        if (not found_crash_cause
            and self.log.mod_loader in [None, ModLoader.FORGE]
            and self.log.has_content_in_stacktrace("java.lang.NoSuchMethodError: sun.security.util.ManifestEntryVerifier.<init>(Ljava/util/jar/Manifest;)V")
        ):
            builder.error("forge_java_bug")
            found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.operating_system in [None, OperatingSystem.MACOS]
            and self.log.has_content_in_stacktrace("java.lang.IllegalStateException: GLFW error before init: [0x10008]Cocoa: Failed to find service port for display")
        ):
            builder.error("incompatible_forge_mac").add(*self.log.java_arg_guide)
            found_crash_cause = True

        if (not found_crash_cause
            and self.log.launcher in [Launcher.MCSRLAUNCHER, None]
            and self.log.is_newer_than("1.21.5")
            and self.log.has_content("java.lang.ClassNotFoundException: org.lwjgl.Version")
        ):
            builder.error("mcsrlauncher_lwjgl", experimental=not bool(self.log.launcher))
            found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.launcher in [None, Launcher.MULTIMC]
            and (self.log.is_newer_than("1.20") or not self.log.is_newer_than("1.1")) # so it works on snapshots too
            and self.log.has_content("[LWJGL] Failed to load a library. Possible solutions:")
        ):
            if self.log.launcher == Launcher.MULTIMC:
                builder.error("update_mmc")
                found_crash_cause = True
            else:
                builder.error("update_mmc", experimental=True)
        
        if not found_crash_cause and any(self.log.has_content(lwjgl_crash) for lwjgl_crash in [
            "[LWJGL] Platform/architecture mismatch detected for module: org.lwjgl",
            "Failed to locate library: lwjgl.dll",
        ]):
            builder.error("maybe_lwjgl_version_crash", self.log.edit_instance, experimental=True)
        
        if not found_crash_cause and not self.log.is_newer_than("1.13") and self.log.has_pattern(r"Switching to No Sound\s*[^\n]*\(Silent Mode\)"):
            builder.error("silent_mode", self.log.edit_instance, experimental=True)

        if not found_crash_cause:
            match = re.findall(r"requires (.*?) of (\w+),", self.log._lower_content)
            required_mods = set([required_mod[1] for required_mod in match])
            for mod_name in required_mods:
                if mod_name == "fabric":
                    if is_mcsr_log: builder.error("requires_fabric_api_mcsr")
                    else: builder.error("requires_fabric_api")
                else:
                    builder.error("requires_mod", mod_name)
                found_crash_cause = True
            if any(mcsr_mod.lower() in " ".join(required_mods) for mcsr_mod in self.mcsr_mods):
                builder.add(*self.log.update_mods)
            
            matches = re.findall(r"Mod '(.*?)' \([^)\n]+\).*? is incompatible with any version of mod '(.*?)'", self.log._content)
            incompatible_mods = set(matches)
            for mod1, mod2 in incompatible_mods:
                builder.error("incompatible_mod", mod1, mod2)
                found_crash_cause = True
        
        if not found_crash_cause and self.log.has_pattern(r"java\.io\.IOException: Directory \'(.+?)\' could not be created"):
            builder.error("try_admin_launch")
        
        if (not found_crash_cause
            and self.log.launcher == Launcher.JINGLE
            and self.log.has_pattern(r"java\.lang\.IllegalStateException: Failed to open process (\d+): 5")
        ):
            builder.error("run_jingle_as_admin", experimental=True)
            found_crash_cause = True
        
        if (self.log.launcher == Launcher.JINGLE
            and self.log.has_content("Likely running on Java 8 or lower")
        ):
            builder.error("jingle_java_8").add("java_update_guide_jingle")
            found_crash_cause = True
        
        for not_a_mod in self.not_mods:
            if self.log.has_mod(not_a_mod):
                builder.error("not_a_mod", not_a_mod)
                found_crash_cause = True
        
        if found_crash_cause: pass
        elif is_mcsr_log and self.log.has_content_in_stacktrace("java.lang.NoClassDefFoundError: me/jellysquid/mods/sodium/client/world/WorldRendererExtended"):
            builder.error("old_sodium_crash").add(*self.log.update_mods)
            found_crash_cause = True
        elif is_mcsr_log and self.log.has_content_in_stacktrace("java.lang.NullPointerException: Cannot invoke \"net.minecraft.class_2680.method_26213()\" because \"state\" is null"):
            builder.error("old_sodium_crash", experimental=True).add(*self.log.update_mods)
            found_crash_cause = True
        elif self.log.has_content_in_stacktrace("me.jellysquid.mods.sodium.client.SodiumClientMod.options"):
            if self.log.has_mod("sodiummac"):
                builder.error("sodiummac_crash").add(*self.log.update_mods)
                found_crash_cause = True
            elif not self.log.has_mod("speedrunapi"):
                builder.error("sodium_config_crash_old")
                found_crash_cause = True
        
        if not found_crash_cause and any(self.log.has_content(corrupted_instance) for corrupted_instance in [
            "mmc-pack.json is probably corrupted",   # multimc
            "Null jar is specified in the metadata", # prism 9.2-
            "mmc-pack.json as json: illegal value",  # prism 9.3+
        ]):
            builder.error("corrupted_instance")
            found_crash_cause = True
        
        if not found_crash_cause and self.log.has_content_in_stacktrace("Tried to stop SeedQueue off-thread!"):
            builder.error("weird_sq_crash", experimental=True)
            found_crash_cause = True
        
        pattern = r"Uncaught exception in thread \"Thread-\d+\"\njava\.util\.ConcurrentModificationException: null"
        if not found_crash_cause and "java.util.ConcurrentModificationException" in re.sub(pattern, "", self.log._content):
            if (self.log.is_newer_than("1.14") and not self.log.is_newer_than("1.17")
                and (self.log.major_java_version is None or self.log.major_java_version > 8)
                and not self.log.has_mod("voyager")
            ):
                builder.error("no_voyager_crash")
                found_crash_cause = True
            elif self.log.has_content("[SEVERE] [ForgeModLoader] Unable to launch") and not self.log.has_mod("legacyjavafixer"):
                builder.error("legacyjavafixer")
                found_crash_cause = True
        
        if not found_crash_cause and all(self.log.has_content_in_stacktrace(lithium_crash) for lithium_crash in [
            "java.lang.IllegalStateException: Adding Entity listener a second time",
            "me.jellysquid.mods.lithium.common.entity.tracker.nearby",
        ]):
            builder.error("lithium_crash")
            found_crash_cause = True
        
        if not found_crash_cause and any(self.log.has_content_in_stacktrace(f"at net.minecraft.class_{i}") for i in ["507", "513"]):
            if self.log.minecraft_version == "1.16.1":
                builder.error("recipe_book_crash")
                found_crash_cause = True
            else:
                builder.error("recipe_book_crash", experimental=True)
        
        if not found_crash_cause and is_mcsr_log and any(self.log.has_content_in_stacktrace(snowman_crash) for snowman_crash in [
            "Cannot invoke \"net.minecraft.class_1657.method_7325()\"",
            "Cannot invoke \"net.minecraft.class_4184.method_19326()\"",
        ]):
            builder.error("snowman_crash")
            found_crash_cause = True
        
        if is_mcsr_log and not found_crash_cause and self.log.has_content_in_stacktrace("because \"☃\" is null"):
            builder.error("snowman_crash", experimental=True)
        
        # first is supposedly biome id out of bounds crash
        if (not found_crash_cause
            and not self.log.is_newer_than("1.14")
            and any(self.log.has_content_in_stacktrace(legacy_crash_fix) for legacy_crash_fix in [
                "Cannot invoke \"net.minecraft.class_1170.method_3833()\" because the return value of \"net.minecraft.class_1170.method_6428(int)\" is null",
                "java.lang.RuntimeException: Already decorating",
                "TickNextTick list out of synch",
        ])):
            builder.error("legacy_crash_fix").add(*self.log.update_mods)
            found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.has_mod("sodium")
            and any(self.log.has_content(sodium_rtss_crash) for sodium_rtss_crash in [
                "RivaTuner Statistics Server (RTSS) is not compatible with Sodium",
                "READ ME! You appear to be using the RivaTuner Statistics Server (RTSS)!"
        ])):
            builder.error("sodium_rtss")
            found_crash_cause = True
        
        if (self.log.type == LogType.LAUNCHER_LOG
            and self.log.launcher in [None, Launcher.PRISM]
            and self.log.has_content("Checksum mismatch")
        ):
            builder.error("checksum_mismatch")
            found_crash_cause = True

        # toolscreen log start
        if self.log.type == LogType.TOOLSCREEN_LOG:
            programs = []
            temp = False
            for line in self.log._content.split("\n"):
                if not "[wglSwapBuffers] chain-detect" in line:
                    continue
                program = self.get_dll(line)
                if program: programs.append(program)
                if not programs and "(unknown module)" in line:
                    temp = True
            if not programs and temp:
                programs = ["(unknown)"]
            if programs:
                builder.error("ts_hook", "`, `".join(programs), experimental=True).add("ts_hook_examples")
                found_crash_cause = True

            if self.log.has_content("Mirror Capture Thread: Fence wait failed"):
                builder.error("ts_amd", experimental=True)
                found_crash_cause = True

            match = re.search(r"toolscreen version: ([\d.]+)\n", self.log._lower_content)
            if not match is None:
                extracted_version = match.group(1)
                try:
                    extracted_version = version.parse(extracted_version)
                    needed_version = version.parse("1.3.0")
                    if extracted_version < needed_version:
                        builder.error("old_ts_version")
                except version.InvalidVersion:
                    pass
        # toolscreen log end

        if self.log.has_content("[Updater] User declined update"):
            builder.warning("old_ts_version")

        if self.log.has_pattern(r"Running Pre-Launch command:.*toolscreen.*\n(?:The process failed to start|Process exited with code 1.)"):
            if self.log.has_content("toolscreen.exe"): temp = "exe"
            else: temp = "jar"
            builder.error("ts_deleted_av", temp, experimental=True)
            builder.add("ts_deleted_av_1").add("ts_deleted_av_2", temp).add("ts_deleted_av_3")
        
        for (filename, needed_ver, mod_name, update_link) in MINIMUM_MOD_VERSIONS:
            mod_ver = self.log.get_mod_version(filename)
            needed_ver = version.parse(needed_ver)
            if not mod_ver is None and mod_ver < needed_ver:
                builder.error("old_mod_version", mod_name, update_link)
                if self.log.is_prism:
                    builder.add("update_mods_prism").add("download_mods_prism_mcsr")
                if (self.log.type == LogType.FULL_LOG
                    or not self.log.is_multimc_or_fork
                ): found_crash_cause = True
        
        if self.log.has_mod("fsg-mod") and self.log.has_mod("beachfilter"):
            builder.error("incompatible_mod", "beachfilter", "fsg-mod")

        if (self.log.has_mod("peepopractice")
            and (self.log.has_mod("peepopractice-1")
              or self.log.has_mod("peepopractice-2.0")
              or self.log.has_mod("peepopractice-2.1"))
        ):
            builder.error("old_mod_version", "PeepoPractice", "https://github.com/faluhub/peepoPractice/releases/latest/")

        if (self.log.has_mod("areessgee")
            and (self.log.has_mod("areessgee-2.0")
              or self.log.has_mod("areessgee-2.1")
              or self.log.has_mod("areessgee-2.2")
              or self.log.has_mod("areessgee-2.3")) # its a good way to detect old versions
        ):
            builder.error("old_mod_version", "AreEssGee", "https://github.com/faluhub/AreEssGee/releases/latest/")
        
        if self.log.has_pattern(r"^Prism Launcher version: (?:[2-9]|1[0-0])"):
            if self.log.has_pattern(r"^Prism Launcher version: [2-7]"):
                builder.note("old_prism_version")
                if self.log.has_content("AppData/Roaming/PrismLauncher"): builder.add("update_prism_installer")
            else:
                builder.note("semi_old_prism_version")
            
        match = re.search(r"^MultiMC version: 0\.7\.0-(.{4})", self.log._content)
        if not match is None and self.log.operating_system == OperatingSystem.WINDOWS:
            if match.group(1) < "4277" or match.group(1) == "stab": # STABle
                builder.note("semi_old_mmc_version")
        
        if (self.log.mod_loader in [ModLoader.FORGE, None]
            and not found_crash_cause
            and not is_mcsr_log
            and any(self.log.has_content(delete_launcher_cache_crash) for delete_launcher_cache_crash in [
                "Caused by: java.lang.NoSuchMethodError: 'boolean net.minecraftforge.",
                "Unable to detect the forge installer!",
                "Reason:\nOne or more subtasks failed",
        ])):
            builder.error("delete_launcher_cache", experimental=True)
        
        elif not found_crash_cause and self.log.has_content("Failed to download the assets index"):
            builder.error("assets_index_fail", experimental=True)
        
        if any(self.log.has_content(srapi_2_crash) for srapi_2_crash in [
            "java.lang.ClassNotFoundException: org.mcsr.speedrunapi",
            "java.lang.ClassNotFoundException: com.redlimerl.speedrunigt",
        ]):
            builder.error("outdated_mods_crash").add(*self.log.update_mods)
            found_crash_cause = True
        
        if self.log.has_content("because the return value of \"com.redlimerl.speedrunigt.timer.InGameTimer.getInstance()\" is null"):
            builder.error("srigt_corrupted_folder", experimental=True)
            found_crash_cause = True
        
        if self.log.has_content("java.lang.ClassNotFoundException: me.contaria.speedrunapi.config"):
            builder.error("old_mod_crash", "SpeedrunAPI", "https://mc.sr/mods/")
            found_crash_cause = True

        if self.log.has_content("Remove the disallowed mods and restart Minecraft."):
            builder.error("read")
            found_crash_cause = True
        
        match = re.search(r"Incompatible mod set found! READ THE BELOW LINES!(.*?$)", self.log._content, re.DOTALL)
        if not match is None:
            found_crash_cause = True
            ranked_rong_files = []
            ranked_rong_mods = []
            ranked_rong_versions = []
            ranked_anticheat = match.group(1).strip().replace("\t","").split("\n[")[0]
            
            ranked_anticheat_split = ranked_anticheat.split("These Fabric Mods are whitelisted but different version! Make sure to update these!")
            if len(ranked_anticheat_split) > 1:
                ranked_anticheat, ranked_anticheat_split = ranked_anticheat_split[0], ranked_anticheat_split[1].split("\n")
                for mod in ranked_anticheat_split:
                    match = re.search(r"\[(.*?)\]", mod)
                    if match:
                        ranked_rong_versions.append(match.group(1))
                        found_crash_cause = True
            
            ranked_anticheat_split = ranked_anticheat.split("These Fabric Mods are whitelisted and you seem to be using the correct version but the files do not match. Try downloading these files again!")
            if len(ranked_anticheat_split) > 1:
                ranked_anticheat, ranked_anticheat_split = ranked_anticheat_split[0], ranked_anticheat_split[1].split("\n")
                for mod in ranked_anticheat_split:
                    match = re.search(r"\[(.*?)\]", mod)
                    if match:
                        ranked_rong_files.append(match.group(1))
                        found_crash_cause = True
            
            ranked_anticheat_split = ranked_anticheat.split("These Fabric Mods are not whitelisted! You should delete these from Minecraft.")
            if len(ranked_anticheat_split) > 1:
                ranked_anticheat, ranked_anticheat_split = ranked_anticheat_split[0], ranked_anticheat_split[1].split("\n")
                for mod in ranked_anticheat_split:
                    match = re.search(r"\[(.*?)\]", mod)
                    if match:
                        match = match.group(1)
                        if "easyinjectbundled" in match: match = "toolscreen"
                        ranked_rong_mods.append("Fabric API" if match == "fabric" else match)
                        found_crash_cause = True

            if len(ranked_rong_versions) > 5:
                builder.error("ranked_rong_versions", f"`{len(ranked_rong_versions)}` mods (`{ranked_rong_versions[0]}, {ranked_rong_versions[1]}, ...`) that are", "them").add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
            elif len(ranked_rong_versions) > 1:
                builder.error("ranked_rong_versions", f"`{len(ranked_rong_versions)}` mods (`{', '.join(ranked_rong_versions)}`) that are", "them").add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
            elif len(ranked_rong_versions) > 0:
                builder.error("ranked_rong_versions", f"a mod `{ranked_rong_versions[0]}` that is", "it").add(*self.log.update_mods).add(self.log.modcheck_v1_warning)

            if len(ranked_rong_files) > 5:
                builder.error("ranked_rong_files", f"`{len(ranked_rong_files)}` mods (`{ranked_rong_files[0]}, {ranked_rong_files[1]}, ...`) that seem", "them").add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
            elif len(ranked_rong_files) > 1:
                builder.error("ranked_rong_files", f"`{len(ranked_rong_files)}` mods (`{', '.join(ranked_rong_files)}`) that seem", "them").add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
            elif len(ranked_rong_files) > 0:
                builder.error("ranked_rong_files", f"a mod `{ranked_rong_files[0]}` that seems", "it").add(*self.log.update_mods).add(self.log.modcheck_v1_warning)

            if len(ranked_rong_mods) > 5:
                builder.error("ranked_rong_mods", f"`{len(ranked_rong_mods)}` mods (`{ranked_rong_mods[0]}, {ranked_rong_mods[1]}, ...`) that are", "them")
            elif len(ranked_rong_mods) > 1:
                builder.error("ranked_rong_mods", f"`{len(ranked_rong_mods)}` mods (`{', '.join(ranked_rong_mods)}`) that are", "them")
            elif len(ranked_rong_mods) > 0:
                builder.error("ranked_rong_mods", f"a mod `{ranked_rong_mods[0]}` that is", "it")

        if (not found_crash_cause
            and (self.log.is_ranked_log or len(self.log.whatever_mods) == 0)
            and self.log.has_pattern(r"Illegal launcher\(.*\) has detected!")
        ):
            pattern = r"Illegal launcher\((.*)\) has detected!"
            match = re.search(pattern, self.log._content)
            if not match is None:
                name = match.group(1)
                builder.error("ranked_illegal_launcher", name)
                found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.is_ranked_log
            and self.log.has_mod("atum")
            and self.log.has_content_in_stacktrace("Cannot invoke \"net.minecraft.class_1928$class_4315.method_20781()\" because the return value of \"net.minecraft.class_1928.method_20746(net.minecraft.class_1928$class_4313)\" is null")
        ):
            builder.error("ranked_atum_crash")
            found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.is_ranked_log
            and self.log.has_content("Update Status: FAILED_AUTH")
        ):
            if self.log.has_content("/storage/emulated/0/Android/"):
                builder.error("ranked_failed_auth_android")
                found_crash_cause = True
            elif (not self.log.major_java_version is None
                  and self.log.major_java_version < 17
            ):
                builder.error("ranked_failed_auth_java_8")
                found_crash_cause = True
            elif self.log.has_content("Hardware uuid is unknown"):
                builder.error("ranked_failed_auth_hwid", experimental=True)
            else:
                builder.error("ranked_failed_auth", experimental=True)

        if (not found_crash_cause
            and self.log.is_ranked_log
            and self.log.has_content("[STDERR]: 	at knot//com.mcsrranked.client.info.player.ReportSample.load")
            and (self.log.has_content("com.google.gson.JsonSyntaxException: Expected a com.google.gson.JsonArray but was com.google.gson.JsonPrimitive")
                 or self.log.has_content("java.lang.NullPointerException: Cannot invoke \"com.google.gson.JsonArray.iterator()\" because \"reports\" is null"))
        ):
            builder.error("corrupted_ranked_files")
            found_crash_cause = True

        if self.log.has_mod("optifine"):
            for incompatible_mod in ["Starlight"]:
                if self.log.has_mod(incompatible_mod):
                    builder.error("incompatible_mod", "Optifine", incompatible_mod)
                    found_crash_cause = True
            if self.log.has_mod("worldpreview") and self.log.is_newer_than("1.9"):
                builder.error("incompatible_mod", "Optifine", "WorldPreview")
                found_crash_cause = True
            if self.log.has_mod("z-buffer-fog") and self.log.is_newer_than("1.14"):
                builder.error("incompatible_mod", "Optifine", "z-buffer-fog")
                found_crash_cause = True
            if self.log.is_newer_than("1.15"):
                if is_mcsr_log:
                    builder.error("use_sodium_not_optifine_mcsr").add(*self.log.update_mods).add(self.log.modcheck_v1_warning)
                elif self.log.mod_loader == ModLoader.FORGE and not self.log.is_newer_than("1.21"):
                    builder.error("use_sodium_not_optifine", "Embeddium").add("optifine_alternatives")
                else:
                    builder.error("use_sodium_not_optifine", "Sodium").add("optifine_alternatives")
        
        if self.log.has_mod("PeepoPractice"):
            for incompatible_mod in ["WorldPreview", "Atum", "SeedQueue", "AreEssGee", "hermes"]:
                if self.log.has_mod(incompatible_mod):
                    builder.error("incompatible_mod", "PeepoPractice", incompatible_mod)
                    found_crash_cause = True
            if self.log.has_mod("fast-reset"):
                builder.error("incompatible_mod", "PeepoPractice", "fast-reset")
                if self.log.has_content_in_stacktrace("java.lang.StackOverflowError"):
                    found_crash_cause = True
        
        elif (not found_crash_cause
            and self.log.has_content_in_stacktrace("PeepoPractice")
            and self.log.has_content_in_stacktrace("fast-reset")
        ):
            builder.error("incompatible_mod", "PeepoPractice", "fast-reset")
            if self.log.has_content_in_stacktrace("java.lang.StackOverflowError"):
                found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.has_content_in_stacktrace("PeepoPractice")
            and self.log.has_content_in_stacktrace("lazystronghold")
        ):
            builder.error("incompatible_mod", "PeepoPractice", "LazyStronghold")
            found_crash_cause = True
        
        if self.log.has_mod("seedqueue"):
            for incompatible_mod in [
                "worldpreview-1.16.1-rev.988b7ab-dirty",
                "autoresetter-0.0.3",
            ]:
                if self.log.has_mod(incompatible_mod):
                    builder.error("incompatible_mod", "SeedQueue", incompatible_mod)
                    found_crash_cause = True
            if self.log.has_content("\"showDebugMenu\":true"):
                builder.note("sq_debug_menu_illegal")
        
        if self.log.has_mod("speedrunigt") and self.log.has_mod("stronghold-trainer"):
            builder.error("incompatible_mod", "SpeedRunIGT", "Stronghold Trainer")
            found_crash_cause = True
        
        if self.log.has_content_in_stacktrace("Cannot invoke \"net.fabricmc.fabric.api.renderer.v1.Renderer.meshBuilder()\""):
            builder.error("missing_dependency_2", "indium")
            found_crash_cause = True
        
        if self.log.has_mod("carpet"):
            for incompatible_mod in ["fast-reset"]:
                if self.log.has_mod(incompatible_mod):
                    builder.error("incompatible_mod", "carpet", incompatible_mod)
                    found_crash_cause = True
        
        if (not found_crash_cause
            and not self.log.is_multimc_or_fork
            and (self.log.exitcode or self.log.stacktrace)
            and any(self.log.has_content(weird_char) for weird_char in [
                "İ",
                "ı",
            ])
        ):
            experimental = not self.log.is_draftout_log
            builder.error(
                "turkish_crash",
                experimental=experimental,
            ).add(*self.log.java_arg_guide)
            if not experimental: found_crash_cause = True
        
        if self.log.has_mod("beachfilter"):
            builder.error("beachfilter_unsupported")
            if not found_crash_cause and self.log.has_content_in_stacktrace("atum"):
                found_crash_cause = True
        
        if (not found_crash_cause
            and not self.log.is_newer_than("1.14")
            and self.log.mod_loader == ModLoader.FABRIC
            and self.log.has_content("Mappings not present!")
        ):
            builder.error("legacy_fabric_modpack")
            found_crash_cause = True

        if (not self.log.loader_mc_version is None
            and not self.log.minecraft_version is None
            and self.log.minecraft_version != self.log.loader_mc_version
        ):
            builder.error(
                "minecraft_version_mismatch",
                "Forge" if self.log.mod_loader == ModLoader.FORGE else "Intermediary Mappings",
                self.log.edit_instance,
            )
            if not found_crash_cause and self.log.has_content("Mapping source name conflicts detected:"): found_crash_cause = True
        
        if (not found_crash_cause
            and self.log.mod_loader in [None, ModLoader.FABRIC]
            and self.log.has_content("ERROR]: Mixin apply for mod fabric-networking-api-v1 failed")
        ):
            builder.error("delete_dot_fabric", experimental=True)
        
        if found_crash_cause: system_libs = []
        else: system_libs = [lib for lib in ["GLFW", "OpenAL"] if self.log.has_content("Using system " + lib)]
        temp = None
        if len(system_libs) == 2: temp = f"{system_libs[0]} and {system_libs[1]} installations"
        elif len(system_libs) == 1: temp = f"{system_libs[0]} installation"
        if not temp is None:
            if self.log.has_content("Failed to locate library:"):
                if self.log.is_waywall_log and not "OpenAL" in system_libs:
                    builder.error("builtin_lib_crash_waywall", temp, experimental=True)
                else:
                    builder.error(
                        "builtin_lib_crash",
                        temp,
                        self.log.launcher.value if self.log.launcher is not None else "your launcher",
                        " > Tweaks" if self.log.is_prism else "",
                        "Tweaks" if self.log.is_prism else "Workarounds",
                    )
                    found_crash_cause = True
            elif any(self.log.has_content_in_stacktrace(lib) for lib in ["GLFW", "OpenAL"]):
                if self.log.is_waywall_log:
                    if not self.log.has_content_in_stacktrace("GLFW"):
                        pass
                    elif self.log.is_newer_than("26.3"):
                        builder.error("waywall_missing_glfw_super_latest")
                        found_crash_cause = True
                    elif self.log.is_newer_than("1.21.9"):
                        builder.error("waywall_dont_use_glfw_latest")
                        found_crash_cause = True
                    else:
                        pass
                else:
                    builder.error(
                        "builtin_lib_prob_crash",
                        temp,
                        self.log.launcher.value if self.log.launcher is not None else "your launcher",
                        " > Tweaks" if self.log.is_prism else "",
                        "Tweaks" if self.log.is_prism else "Workarounds",
                    )
        
        if not found_crash_cause:
            pattern = r"Error analyzing \[(.*?)\]: java\.util\.zip\.ZipException: "
            match = re.search(pattern, self.log._content)
            if not match is None:
                name = match.group(1).replace("\\", "/")
                builder.error("corrupted_file", name)
                if "/mods/mcsrranked-" in name:
                    builder.add("mod_download", "MCSR Ranked", "https://modrinth.com/mod/mcsr-ranked")
                    if self.log.is_prism:
                        builder.add("download_mods_prism").add("download_mods_prism_mcsr")
                found_crash_cause = True
        
        if self.log.has_mod("serversiderng"):
            builder.error("using_ssrng").add("modcheck_v1_warning")
        
        if not found_crash_cause and all(self.log.has_content(text) for text in [
            "net.minecraft.class_148: Feature placement",
            "java.lang.ArrayIndexOutOfBoundsException",
            "StarLightInterface",
        ]):
            builder.error("starlight_crash")
            found_crash_cause = True
        
        if not found_crash_cause and self.log.has_content_in_stacktrace("\"com.mojang.authlib.GameProfile.getId()\" is null"):
            if self.log.has_pattern(r"[\[\/]authlib-injector[\]\/]"):
                builder.error("authlib_injector_crash")
                found_crash_cause = True
            else:
                builder.error("authlib_injector_crash", experimental=True)
        
        elif self.log.has_pattern(r"[\[\/]authlib-injector[\]\/]"):
            builder.note("illegal_launcher")
        
        if not found_crash_cause:
            total = 0
            maxfps_0_indicators = [
                "########## GL ERROR ##########",
                "java.lang.ArithmeticException: / by zero",
                "at net.minecraft.class_3928.method_25394",
                " -805306369",
            ]

            for indicator in maxfps_0_indicators:
                if self.log.has_content(indicator): total += 1
            if total >= 2:
                builder.error("maxfps_0_crash")
                found_crash_cause = True

        if 25000 <= self.log.lines and self.log.lines <= 25002:
            builder.error("mclogs_cutoff")
        
        try:
            if (not found_crash_cause
                and self.log.type in [LogType.LATEST_LOG, None]
                and self.log._content.splitlines()[-1].startswith("[23:5")
            ):
                # for the first log part
                builder.error("midnight_bug", "Jingle" if self.log.launcher == Launcher.JINGLE else "Minecraft")
        except IndexError: pass
        
        if (not found_crash_cause
            and self.log.type in [LogType.LATEST_LOG, None]
            and self.log.has_pattern(r"^\[00:0")
            and not any(self.log.has_content(starting_mc) for starting_mc in [
                "Setting user:",
                "Loading Minecraft",
        ])):
            # for the second log part
            builder.error("midnight_bug", "Jingle" if self.log.launcher == Launcher.JINGLE else "Minecraft")

        if (self.log.type == LogType.FULL_LOG
            and random.random() < 1/3
            and self.log.has_pattern(r"\n\[04:")
        ):
            builder.info("sleep")

        if (self.log.mod_loader in [ModLoader.FORGE, None]
            and self.log.has_content("Missing or unsupported mandatory dependencies")
        ):
            builder.error("forge_missing_dependencies")
            found_crash_cause = True

        if not found_crash_cause:
            pattern = r"\[Integrated Watchdog/ERROR\]:? This crash report has been saved to: (.*\.txt)"
            match = re.search(pattern, self.log._content)
            if not match is None:
                builder.info("send_watchdog_report", match.group(1))
                found_crash_cause = True
        
        if any(self.log.has_content_in_stacktrace(outdated_sleepbg) for outdated_sleepbg in [
            "java.lang.NoSuchFieldError: freezePreview",
            "does not have member field 'boolean freezePreview'",
        ]):
            builder.error("old_mod_crash", "SleepBackground", "https://mc.sr/mods/")
            found_crash_cause = True

        if (self.log.operating_system in [None, OperatingSystem.MACOS]
            and self.log.has_content_in_stacktrace("due to errors, provided by 'mcsrfairplay'")
        ):
            builder.error("mod_crash_remove", "mcsrfairplay")
            found_crash_cause = True

        if not found_crash_cause and self.log.has_content_in_stacktrace("atum"):
            if self.log.has_mod("autoresetter"):
                builder.error("downgrade_atum", experimental=True)
                found_crash_cause = True
            elif self.log.has_mod("fsg-wrapper-mod"):
                builder.error("old_mod_crash", "fsg wrapper", "https://modrinth.com/mod/fsg-mod/versions/")
                found_crash_cause = True

        if not self.log.minecraft_folder is None:
            if "!\\" in self.log.minecraft_folder or "!/" in self.log.minecraft_folder:
                builder.error("exclamation_mark_in_path")
                found_crash_cause = True
            if not found_crash_cause and "OneDrive" in self.log.minecraft_folder:
                builder.note("onedrive")
            if "C:/Program Files" in self.log.minecraft_folder:
                builder.note("program_files")
            if "Rar$" in self.log.minecraft_folder:
                builder.error("need_to_extract_from_zip", self.log.launcher.value if not self.log.launcher is None else "the launcher")
            
            if (self.log.operating_system == OperatingSystem.WINDOWS
                and len(self.log.minecraft_folder) > 0
                and self.log.minecraft_folder[0].lower() != "c"
            ):
                builder.note("dont_hdd", self.log.minecraft_folder[0])

        if self.log.lines > 2000 and self.log.has_content("Not found category with ID \"practice_world\"!"):
            builder.error("srigt_log_spam")

        if (self.log.type in [None, LogType.LATEST_LOG, LogType.FULL_LOG]
            and not found_crash_cause
            and (self.log.stacktrace or self.log.exitcode)
            and self.log.has_content("\nHookApp::")
        ):
            builder.warning("medal", experimental=True)
        
        if (found_crash_cause
            or (not self.log.stacktrace is None and not self.log.stacktrace_num in [11, 12])
            or self.log.operating_system in [OperatingSystem.MACOS, OperatingSystem.LINUX]
        ):
            pass

        elif ((self.log.is_ranked_log or self.log.has_content("speedrunigt"))
            and (self.log.has_pattern(r"  \[(ig[0-9]+icd[0-9]+\.dll)[+ ](0x[0-9a-f]+)\]")
                 or self.log.has_content("[lwjgl_stb.dll"))
        ):
            builder.error("crash_caused_by", experimental=True).add("eav_crash_srigt")
            found_crash_cause = True
        
        elif (not self.log.is_newer_than("1.17")
            and self.log.has_pattern(r"  \[(ig[0-9]+icd[0-9]+\.dll)[+ ](0x[0-9a-f]+)\]")
        ):
            builder.error("unsupported_intel_gpu", experimental=True)
        
        elif ((self.log.major_java_version is None
               or self.log.major_java_version >= 25)
            and not self.log.has_java_argument("-XX:CompileCommand=exclude,io/netty/util/internal/ReferenceCountUpdater,retryRelease0")
            and self.log.has_pattern(r"  \[jvm\.dll[+ ]0x.+\]")
            and (self.log.has_pattern(r"  \[jvm\.dll[+ ]0x2cd888\]")
                 # prism microsoft java 25.0.1
                 or self.log.has_pattern(r"  \[jvm\.dll[+ ]0x2c6a18\]")
                 # - https://mclo.gs/YAQEgK6
                 #   C:/Program Files/Java/jdk-25.0.2/bin/javaw.exe
                 or self.log.has_pattern(r"  \[jvm\.dll[+ ]0x2c66e8\]"))
                 #   C:/Program Files/Eclipse Adoptium/jdk-25.0.3.9-hotspot/bin/javaw.exe
                 #   C:/Program Files/Java/jdk-25.0.3+9/bin/java.exe
                 # also 0x2cdd08 ?
                 # - https://mclo.gs/aJ9Eb3o
                 #   C:/Program Files/Microsoft/jdk-25.0.3.9-hotspot/bin/javaw.exe
        ):
            builder.error("crash_caused_by", experimental=True)
            if self.log.is_newer_than("1.20.5"):
                builder.add("eav_crash_java_25").add(*self.log.java_arg_guide)
            else:
                builder.add("eav_crash_java_25_2")
            found_crash_cause = True
        
        elif (len(self.log.whatever_mods) == 0 or self.log.has_mod("xaero")) and self.log.has_content("Field too big for insn"):
            wrong_mods = [mod for mod in self.log.whatever_mods if "xaero" in mod.lower()]
            if len(wrong_mods) == 1: wrong_mods == ["xaero"]
            builder.error("mods_crash", "`; `".join(wrong_mods))
            found_crash_cause = True
        
        elif (self.log.is_toolscreen_log
            and self.log.has_content("[Toolscreen] EXCEPTION FILTER TRIGGERED")
        ):
            builder.error("crash_caused_by").add("eav_crash_ts_hook").add("ts_hook_examples")
            found_crash_cause = True
        
        elif (self.log.has_content("A fatal error has been detected by the Java Runtime Environment")
            or self.log.has_content("EXCEPTION_ACCESS_VIOLATION")
        ):
            builder.error("bs_crash", experimental=True)
            
            if ((self.log.major_java_version is None
                 or self.log.major_java_version >= 25)
                and not self.log.has_java_argument("-XX:CompileCommand=exclude,io/netty/util/internal/ReferenceCountUpdater,retryRelease0")
                and self.log.has_content("  [jvm.dll")
            ):
                if self.log.is_newer_than("1.20.5"):
                    builder.add("eav_crash_java_25", bold=True)
                    builder.add(*self.log.java_arg_guide, bold=True)
                else:
                    builder.add("eav_crash_java_25_2")
            if self.log.has_pattern(r"  \[ntdll\.dll\+(0x[0-9a-f]+)\]"):
                builder.add("eav_crash_obs", bold=True)
                builder.add("eav_crash_obs_1", bold=True)
                builder.add("eav_crash_obs_2", bold=True)
                builder.add("eav_crash_obs_3", bold=True)
                builder.add("eav_crash_drivers")
            else:
                builder.add("eav_crash_obs")
                builder.add("eav_crash_obs_1")
                builder.add("eav_crash_obs_2")
                builder.add("eav_crash_obs_3")
                builder.add("eav_crash_drivers")
                if ((len(self.log.whatever_mods) == 0 or self.log.is_ranked_log or self.log.has_mod("speedrunigt"))
                    and self.log.operating_system != OperatingSystem.MACOS
                    and not self.log.has_content("  [jvm.dll")
                ): builder.add("eav_crash_srigt")
            if (is_mcsr_log and not self.log.major_java_version is None
                and self.log.major_java_version < 17): builder.add("eav_crash_java17")
            if self.log.is_toolscreen_log:
                builder.add("eav_crash_ts_hook").add("ts_hook_examples")
            if (is_mcsr_log
                and not self.log.is_toolscreen_log
                and self.log.operating_system in [None, OperatingSystem.WINDOWS]
            ):
                builder.add("eav_crash_jingle_java8")
            if self.log.lines < 500:
                if (self.log.has_mod("sodium")
                    and not self.log.has_mod("sodiummac")
                    and self.log.minecraft_version in ["1.16.1", None]
                ): builder.add(f"eav_crash_sodium")
                if self.log.mods is None or len(self.log.mods) > 0: builder.add(f"eav_crash_mods")
            builder.add("eav_crash_reboot").add("eav_crash_fullscreen")
            builder.add("eav_crash_hardware").add("eav_crash_disclaimer")
            found_crash_cause = True

        if not found_crash_cause and self.log.stacktrace is None and self.log.lines > 5:
            if self.log.exitcode == -1073741819:
                if (self.log.is_newer_than("26.3")
                    and not self.log.has_java_argument("-XX:StackShadowPages=32")
                ):
                    if self.log.java_arguments is None:
                        builder.error("stackshadowpages", experimental=True).add(*self.log.java_arg_guide)
                    else:
                        builder.error("stackshadowpages").add(*self.log.java_arg_guide)
                        found_crash_cause = True
                else:
                    builder.error("bs_crash", experimental=True)
                    builder.add("eav_crash_obs").add("eav_crash_obs_1").add("eav_crash_obs_2").add("eav_crash_obs_3")
                    if (is_mcsr_log and not self.log.major_java_version is None
                        and self.log.major_java_version < 17): builder.add("eav_crash_java17")
                    if self.log.is_toolscreen_log:
                        builder.add("eav_crash_ts_hook").add("ts_hook_examples")
                    if (is_mcsr_log
                        and not self.log.is_toolscreen_log
                        and self.log.operating_system in [None, OperatingSystem.WINDOWS]
                    ):
                        builder.add("eav_crash_jingle_java8")
                    if self.log.lines < 500:
                        if (self.log.has_mod("sodium")
                            and not self.log.has_mod("sodiummac")
                            and self.log.minecraft_version in ["1.16.1", None]
                        ): builder.add(f"eav_crash_sodium")
                        if self.log.mods is None or len(self.log.mods) > 0: builder.add(f"eav_crash_mods")
                    builder.add("eav_crash_reboot").add("eav_crash_fullscreen")
                    builder.add("eav_crash_drivers").add("eav_crash_hardware")
            elif self.log.exitcode == -1073740791:
                builder.error("bs_crash", experimental=True)
                builder.add("eav_crash_obs").add("eav_crash_obs_1").add("eav_crash_obs_2").add("eav_crash_obs_3")
                if (is_mcsr_log and not self.log.major_java_version is None
                    and self.log.major_java_version < 17): builder.add("eav_crash_java17")
                if self.log.is_toolscreen_log:
                    builder.add("eav_crash_ts_hook").add("ts_hook_examples")
                if (is_mcsr_log
                    and not self.log.is_toolscreen_log
                    and self.log.operating_system in [None, OperatingSystem.WINDOWS]
                ):
                    builder.add("eav_crash_jingle_java8")
                if (self.log.lines < 500
                    and (self.log.mods is None or len(self.log.mods) > 0)
                ): builder.add("eav_crash_mods")
                builder.add("eav_crash_reboot").add("eav_crash_fullscreen")
                builder.add("eav_crash_drivers").add("eav_crash_hardware")
            elif self.log.exitcode == -1073740771:
                builder.error("bs_crash", experimental=True)
                builder.add("eav_crash_obs").add("eav_crash_obs_1").add("eav_crash_obs_2").add("eav_crash_obs_3")
                if (is_mcsr_log and not self.log.major_java_version is None
                    and self.log.major_java_version < 17): builder.add("eav_crash_java17")
                if self.log.is_toolscreen_log:
                    builder.add("eav_crash_ts_hook").add("ts_hook_examples")
                if (is_mcsr_log
                    and not self.log.is_toolscreen_log
                    and self.log.operating_system in [None, OperatingSystem.WINDOWS]
                ):
                    builder.add("eav_crash_jingle_java8")
                if (self.log.lines < 500
                    and (self.log.mods is None or len(self.log.mods) > 0)
                ): builder.add("eav_crash_mods")
                builder.add("eav_crash_reboot").add("eav_crash_fullscreen")
                builder.add("eav_crash_drivers").add("eav_crash_hardware")
            elif self.log.exitcode == -1073741571:
                if self.log.is_toolscreen_log:
                    builder.error("exitcode", f"{self.log.exitcode}", experimental=True)
                    builder.add("eav_crash_ts_hook").add("ts_hook_examples")
            elif self.log.exitcode == -529697949:
                if self.log.is_toolscreen_log:
                    builder.error("exitcode", f"{self.log.exitcode}", experimental=True)
                    builder.add("eav_crash_ts_hook").add("ts_hook_examples")
            elif self.log.exitcode in [-805306369, 143]:
                builder.error("exitcode", f"{self.log.exitcode}", experimental=True)
                builder.add("eav_crash_kill")
            elif self.log.exitcode == -2147483645:
                if self.log.has_mod("mcsrfairplay"):
                    builder.error("mod_crash_disable", "mcsrfairplay")
                    found_crash_cause = True
            elif self.log.exitcode == 126:
                builder.error("exitcode", f"{self.log.exitcode}", experimental=True)
                builder.add("eav_crash_reboot")

        if self.log.stacktrace_hash == "0c02080a":
            builder.error("lwjgl_3_4_2_draftout", experimental=True)
            found_crash_cause = True
        if self.log.stacktrace_hash == "a06c687d":
            builder.error("downgrade_sodium_draftout")
            found_crash_cause = True
        if self.log.stacktrace_hash == "ac830fa6":
            builder.error("incompatible_mod", "MCSR Ranked", "replaymod")
            found_crash_cause = True
        
        if (not found_crash_cause
            and (self.log.is_multimc_or_fork or self.log.is_mcsrlauncher)
            and self.log.type in [LogType.CRASH_REPORT, LogType.LATEST_LOG, LogType.HS_ERR_PID_LOG, None]
            and not self.log.launcher is None
            and not self.link == "message"
            and not self.channel_id in BUG_REPORT_CHANNEL_IDS
        ):
            builder.error("send_full_log",
                          "?" if self.log.type is None else self.log.type.value,
                          self.log.launcher.value,
                          self.log.edit_instance)
        
        if (not found_crash_cause
            and self.is_discord
            and self.log.is_definitely_log
            and not self.log.leaked_session_id
            and any(self.link.endswith(file_extension) for file_extension in [".log", ".txt", ".tdump"])
        ):
            builder.info("upload_log_attachment")
            if not self.log.leaked_pc_username and self.log.lines > MAX_STARTING_LOG_LINES + MAX_ENDING_LOG_LINES:
                builder.add("upload_log_too_large", MAX_STARTING_LOG_LINES, MAX_ENDING_LOG_LINES)
        
        if (not found_crash_cause
            and self.is_discord
            and (is_mcsr_log or self.log.is_draftout_log)
            and not self.link == "message"
        ):
            for server_id, support_cid, bot_cid in SERVER_SUPPORT_BOT_CHANNEL_IDS:
                if self.server_id == server_id and self.channel_id == bot_cid and not support_cid is None:
                    builder.info("ask_in_support_channel", server_id, support_cid)
                    break
        
        if (not found_crash_cause
            and not self.log.type is None
        ):
            # trying to get crashing mods from stacktrace
            if any(self.log.has_content_in_stacktrace(corrupted_config) for corrupted_config in [
                "com.google.gson.stream.MalformedJsonException",
                "Cannot invoke \"com.google.gson.JsonObject.entrySet()\"",
                "class com.google.gson.JsonPrimitive",
                "com.electronwill.nightconfig.core.io.ParsingException",
            ]):
                corrupted_config = True
            else:
                corrupted_config = False
            
            if any(self.log.has_pattern_in_stacktrace(corrupted_config) for corrupted_config in [
                r"\.config[^A-Za-z]",
            ]) and not corrupted_config:
                corrupted_config = True
                experimental = True
            else:
                experimental = False
            
            wrong_mods = []
            for pattern in [
                r"ERROR]: Mixin apply for mod ([\w\-+]+) failed",
                r"from mod ([\w\-+]+) failed injection check",
                r"due to errors, provided by '([\w\-+]+)'"
            ]:
                match = re.search(pattern, self.log._content)
                if not match is None:
                    mod_name = match.group(1)
                    wrong_mod = [mod for mod in self.log.whatever_mods if mod_name.lower() in mod.lower()]
                    if len(wrong_mod) > 0: wrong_mods += wrong_mod
                    else: wrong_mods.append(mod_name)

            if not self.log.stacktrace is None:
                if len(self.log.whatever_mods) == 0:
                    for mod in self.mcsr_mods + self.general_mods:
                        if mod.replace("-", "").lower() in self.log.stacktrace and not mod in wrong_mods and not mod.lower() in wrong_mods:
                            wrong_mods.append(mod)
                else:
                    for mod in self.log.whatever_mods:
                        mod_name = mod.lower().replace(".jar", "")
                        if not self.log.minecraft_version is None: mod_name = mod_name.replace(self.log.minecraft_version, "")
                        for c in ["+", "_", "=", ",", " "]: mod_name = mod_name.replace(c, "-")
                        
                        mod_name_parts = mod_name.split("-")
                        mod_name = ""
                        for part in mod_name_parts:
                            part0 = part
                            for c in [
                                "fabric", "neoforge", "forge", "quilt",
                                "mod", "backport", "snapshot",
                                "build", "prism", "minecraft",
                                ".", "v", "mc",
                            ]:
                                part = part.replace(c, "")
                            for c in range(10): part = part.replace(str(c), "")
                            if part == "": break
                            elif len(part) > 1: mod_name += part0
                        
                        if mod_name == "create": continue
                        if len(mod_name) < 5 and mod_name != "atum": mod_name = f".{mod_name}"
                        if len(mod_name) > 2 and self.log.has_content_in_stacktrace(mod_name):
                            if not mod in wrong_mods: wrong_mods.append(mod)
            
            wrong_mods = list(set(wrong_mods))
            
            if not is_mcsr_log and any(mcsr_mod in " ".join(wrong_mods) for mcsr_mod in self.mcsr_mods):
                is_mcsr_log = True

            if corrupted_config and not experimental:
                if any("speedrunapi" in mod.lower() for mod in wrong_mods):
                    builder.error("mcsr_corrupted_mods_config")
                elif len(wrong_mods) > 1:
                    builder.error(
                        "corrupted_mods_config",
                        "`; `".join(wrong_mods[:12]),
                    )
                elif len(wrong_mods) > 0:
                    builder.error("corrupted_mod_config", wrong_mods[0])
                else:
                    builder.error("unknown_corrupted_mod_config", experimental=True)
                found_crash_cause = True
            elif (self.server_id != 1567936318644953279
                  and "tandem" in " ".join(wrong_mods)
            ):
                builder.error(
                    "tandem_mod_crash",
                    "s" if len(wrong_mods) > 1 else "",
                    "`; `".join(wrong_mods[:12]),
                    "" if len(wrong_mods) > 1 else "s",
                )
                found_crash_cause = True
            elif (not self.log.is_waywall_log
                  and self.server_id != 1056779246728658984
                  and "ranked" in " ".join(wrong_mods)
            ):
                builder.error(
                    "ranked_mod_crash",
                    "s" if len(wrong_mods) > 1 else "",
                    "`; `".join(wrong_mods[:12]),
                    "" if len(wrong_mods) > 1 else "s",
                )
                found_crash_cause = True
            elif ((self.log.stacktrace or self.log.exitcode)
                  and self.server_id != 83066801105145856
                  and self.server_id != 1095808506239651942
                  and self.log.is_waywall_log
                  and not self.log.is_tandem_log
            ):
                if len(wrong_mods) == 0: builder.error("linux_crash_not_mod")
                else: builder.error(
                    "linux_crash",
                    "s" if len(wrong_mods) > 1 else "",
                    "`; `".join(wrong_mods[:12]),
                    "" if len(wrong_mods) > 1 else "s",
                )
                found_crash_cause = True
            elif len(wrong_mods) == 1:
                if is_mcsr_log:
                    builder.error("mod_crash", wrong_mods[0])
                else:
                    builder.error("mod_crash_disable", wrong_mods[0])
                found_crash_cause = True
            elif len(wrong_mods) > 0 and len(wrong_mods) < 10:
                if is_mcsr_log:
                    builder.error("mods_crash", "`; `".join(wrong_mods))
                else:
                    builder.error("mods_crash_disable", "`; `".join(wrong_mods))
                found_crash_cause = True
            if corrupted_config and experimental:
                if any("speedrunapi" in mod for mod in wrong_mods):
                    builder.error("mcsr_corrupted_mods_config", experimental=experimental)
                elif len(wrong_mods) > 1:
                    builder.error(
                        "corrupted_mods_config",
                        "`; `".join(wrong_mods[:12]),
                        experimental=True,
                    )
                elif len(wrong_mods) > 0:
                    builder.error("corrupted_mod_config", wrong_mods[0], experimental=True)
                else:
                    builder.error("unknown_corrupted_mod_config", experimental=True)
                found_crash_cause = True
        
        if (not found_crash_cause
            and self.is_discord
            and self.first_message
            and self.log.is_definitely_log
            and self.link != "message"
            and self.message_content is not None
            and not self.log.stacktrace
            and not self.log.exitcode
            and not self.log.type in [
                LogType.CRASH_REPORT,
                LogType.HS_ERR_PID_LOG,
                LogType.THREAD_DUMP,
            ]
            and any(self.channel_id == t[1] for t in SERVER_SUPPORT_BOT_CHANNEL_IDS)
        ):
            content = re.sub(LINK_PATTERN, "", self.message_content)
            if not content.strip("<> \n\t"):
                builder.info("what_is_the_issue")
        
        if not found_crash_cause and self.is_discord and self.link == "message":
            try:
                if self.log.has_pattern(r"-\s*1"):
                    entity_culling_indicators = {
                        "entit": 2,
                        "F3": 1,
                        r"\be\b": 1,
                        "count": 1,
                        "entity culling": -100,
                        "[#]": -100,
                        "ender_dragon": -100,
                    }
                    total = 0
                    for pattern, value in entity_culling_indicators.items():
                        if self.log.has_pattern(pattern):
                            total += value
                    if total >= 2: builder.error("entity_culling")
                
                if len(self.log._content) < 120:
                    asking_for_help_indicators = {
                        "why": 10,
                        "how": 10,
                        "help": 10,
                        "anyone": 2,
                        "please": 2,
                        r"\?": 2,
                        "is there": 2,
                    }
                    asking_for_help_total = 0
                    for pattern, value in asking_for_help_indicators.items():
                        if self.log.has_pattern(pattern):
                            asking_for_help_total += value
                    
                    new_world_indicators = {
                        "new world": 10,
                        "new seed": 10,
                        r"gold.*boots": 10,
                        "start": 1,
                        "spawn": 1,
                        "seed": 1,
                        "new": 1,
                        r"\bworld": 1,
                        r"\breset": 1,
                    }
                    new_world_total = 0
                    for pattern, value in new_world_indicators.items():
                        if self.log.has_pattern(pattern):
                            new_world_total += value
                    
                    settings_indicators = {
                        r"\bsetting": 10,
                        r"\boption": 10,
                        "control": 10,
                        "keybind": 10,
                        r"\bsens": 2,
                        r"standard ?setting": -100,
                        "we're assuming": -100,
                    }
                    settings_total = 0
                    for pattern, value in settings_indicators.items():
                        if self.log.has_pattern(pattern):
                            settings_total += value
                    
                    if new_world_total >= 2 and settings_total >= 2 and asking_for_help_total >= 2:
                        builder.error("settings_reset")
                    
                    wall_indicators = {
                        "the wall": 10,
                        r"seed ?queue": 10,
                    }
                    wall_total = 0
                    for pattern, value in wall_indicators.items():
                        if self.log.has_pattern(pattern):
                            wall_total += value
                    
                    leave_indicators = {
                        "exit": 10,
                        "go back": 10,
                        "quit": 10,
                        "leave": 10,
                        "return to": 10,
                    }
                    leave_total = 0
                    for pattern, value in leave_indicators.items():
                        if self.log.has_pattern(pattern):
                            leave_total += value
                    
                    if asking_for_help_total >= 2 and leave_total >= 10 and wall_total >= 10:
                        builder.error("exit_wall")
                    
                    gamma_indicators = {
                        r"full ?bright": 50,
                        r"gamma ?5": 50,
                        "gamma": 5,
                        "500": 4,
                        "cave": 3,
                        "ocean": 3,
                        "see": 5,
                    }
                    gamma_total = 0
                    for pattern, value in gamma_indicators.items():
                        if self.log.has_pattern(pattern):
                            gamma_total += value
                    
                    if asking_for_help_total >= 2 and gamma_total >= 10:
                        if self.channel_id == 1495250366873206965: # draftoutcord
                            builder.error("gamma_draftout")
                        else:
                            builder.error("gamma")

                    # multiplicative
                    boateye_indicators = {
                        r"miss": 3,
                        r"100 ?(?:%|percent)": 3,
                        r"n[o'’‘]?t? ?work": 3,
                        r"wrong ?coo?rd": 6,
                        r"boat ?eye": 2,
                        r"nin(ja)? ?b?(rain)? ?bot|\bnbb\b": 2,
                    }
                    boateye_total = 1
                    for pattern, value in boateye_indicators.items():
                        if self.log.has_pattern(pattern):
                            boateye_total *= value
                    
                    if asking_for_help_total >= 2 and boateye_total % 6 == 0:
                        builder.error("boateye_help", self.cmd_prefix)   
                    
                    mcsr_indicators = {
                        r"the\s*m[cs]{2}r\s*mod(?!s)": 5,
                        r"m[cs]{2}r\s*settings": 1,
                        r"(?:play|updat)(?:ed?|ing)?\s*(?:a|the)?\s*m[cs]{2}r(?!.*rank)(?!\s*mods)": 2,
                        r"load(?:ed|ing)?\s*(?:into|up)?\s*a?\s*m[cs]{2}r(?!.*rank)(?!\s*mods)": 1,
                    }
                    mcsr_total = 0
                    for pattern, value in mcsr_indicators.items():
                        if self.log.has_pattern(pattern):
                            mcsr_total += value
                    if self.server_id == 1056779246728658984: # rankedcord
                        mcsr_total += 1
                    
                    if mcsr_total >= 2:
                        builder.error("mcsr_not_ranked")

                    replay_indicators = {
                        r"free\s*cam": 1,
                        r"replay": 5,
                        r"move": 1,
                    }
                    replay_total = 0
                    if self.server_id == 1056779246728658984:
                        for pattern, value in replay_indicators.items():
                            if self.log.has_pattern(pattern):
                                replay_total += value
                    
                    if asking_for_help_total >= 2 and replay_total >= 6:
                        builder.error("move_in_replay")
                
                if (not self.log.type in [LogType.FULL_LOG, LogType.LAUNCHER_LOG, LogType.THREAD_DUMP, LogType.TOOLSCREEN_LOG]
                    and self.log.has_pattern(r"Process (crashed|exited) with (exit)? ?code (-?\d+)")
                ):
                    builder.error("send_full_log_2", self.log.edit_instance)
                
                if self.log.has_content("Host api.paste.ee not found"):
                    builder.error("pasteee_down")
                
                pattern = r"https://minecraft\.fandom\.com/wiki/([A-Za-z0-9_]+)"
                for match in re.findall(pattern, self.log._content):
                    if match.endswith("_"): match = match[:-1] # if someone uses an _ to make it cursive idk
                    if "bartering" in match.lower(): continue
                    builder.note("fandom_wiki", match)
                
                if self.log.has_pattern(r"60 ?(percent|%) ?keyboard"):
                    builder.error("rebind_f3", self.cmd_prefix)

                if self.log.has_pattern(r"^/recommend_settings"):
                    builder.error("slash_recommend_settings")

                if self.log.has_content("19.0.1"):
                    builder.error("k4_setup_video_outdated")

                if (self.log.has_content("water")
                    and self.log.has_content("invisible")
                    and not self.log.has_content("multidraw")
                ):
                    builder.error("chunk_multidraw", experimental=True)
            
            except: pass
        
        return builder

    def seedqueue_settings(self) -> tuple[str, bool]:
        output = ""
        missing_mods = []
        notes = ["These settings are likely not optimal and are just rough suggestions."]

        if self.log.has_pattern(r"^__PINGU__DOWNLOAD_ERROR__(\d+|timeout)__"):
            # when updating it, also update upload_button.disabled in views.py
            match = re.search(r"^__PINGU__DOWNLOAD_ERROR__(\d+|timeout)__", self.log._content)
            if "mclo.gs" in self.link: website = "<https://pastee.dev/>"
            else: website = "<https://mclo.gs/>"
            if not match is None:
                output += f"""
❌ Failed to download the log (`{match.group(1)}`). Please try the following steps:

1. **Copy** your log using the `Copy` button.
2. Upload it to {website}, then provide the new link.
""".strip()
                if self.mode != "web": output += "\n" + """
3. Alternatively, paste the log directly into Discord as a message, then:
   - Right-click the message.
   - Select `Apps`.
   - Choose `Recommend Settings`.
""".strip()
                else: output += "\n" + """
3. Alternatively, paste the log directly into here.
""".strip()
                output += "\n" + """
_Note: Simply changing the link's domain won't work – you need to re-upload the log._
""".strip()
                if self.channel_id == 1271835972912545904: output += "\n_If you're still confused, you should ask in https://discord.com/channels/1262887973154848828/1262901524619595887._"
                return (output, True)
        
        if any(item is None for item in [self.log.processors, self.log.pc_ram]):
            if self.log.is_ranked_log:
                output = "❌ This command is for recommending settings for SeedQueue, but you sent an MCSR Ranked log, and Ranked is incompatible with SeedQueue and is illegal for regular speedruns. You should make separate instances for SeedQueue and for Ranked, and send the log from the SeedQueue instance without Ranked."
                if self.mode == "web": output = output.replace("command", "website")
            elif self.log.type in [LogType.FULL_LOG, LogType.LATEST_LOG]:
                if not self.log.has_mod("seedqueue"):
                    output = "❌ You sent a log, but it doesn't seem to be a SeedQueue log. Make sure you have the SeedQueue mod, re-launch your instance, and upload and send the log again."
                elif not self.log.mod_loader == ModLoader.FABRIC:
                    output = "❌ You sent a log, but you seem to be missing Fabric. Install Fabric (`/fabric`), re-launch your instance, and upload and send the log again."
                    if self.mode == "web": output = output.replace(" (`/fabric`)", "")
                elif self.log.exitcode:
                    if self.mode == "web":
                        output = "❌ Your game crashed. This website is for recommending settings and requires a log where the game launched, paste the log to https://maskers.xyz/log-analysis/ for potential solutions to the crash."
                    else:
                        output = "❌ Your game crashed. This command is for recommending settings and requires a log where the game launched, send the log as a regular message for potential solutions to the crash."
                elif self.log.has_content("SeedQueue failed to log System Information"):
                    output = "❌ SeedQueue failed to log your system information. Check the log for more info."
                else:
                    output = "❌ The log you sent doesn't seem to have the SeedQueue logging information. Make sure to wait until the game opens before uploading the log."
            elif not self.log.type is None:
                output = f"❌ You sent a {self.log.type.value}. Send the full Minecraft log instead"
                if self.mode == "web": output += ": https://i.imgur.com/qDJ6VuI.png"
                else: output += "[:](https://i.imgur.com/qDJ6VuI.png)"
            else:
                return ("", False)
            
            if self.channel_id == 1271835972912545904: output += "\n_If you're still confused, you should ask in https://discord.com/channels/1262887973154848828/1262901524619595887._"
            return (output, True)
        
        free_ram = self.log.pc_ram
        if self.log.operating_system == OperatingSystem.LINUX: free_ram -= 1500
        else: free_ram -= 3200
        free_ram -= 2000 # for other programs i.e. obs, very rough estimate

        max_queued = int((free_ram - 2000) // 250)
        if max_queued < 1: max_queued = 1
        if max_queued > 30: max_queued = 30

        max_generating_wall = self.log.processors
        if self.log.operating_system == OperatingSystem.LINUX: max_generating_wall -= 1
        else: max_generating_wall -= 2
        if max_generating_wall > 32:
            max_generating_wall = max_generating_wall * 0.6
        elif max_generating_wall > 8:
            max_generating_wall = 4 * (sqrt(max_generating_wall + 1) - 1)
        
        max_generating_wall = int(max_generating_wall)
        if max_generating_wall < 1: max_generating_wall = 1
        if max_generating_wall > max_queued: max_generating_wall = max_queued

        # cap max queued seeds based on max generating wall
        max_queued = min(
            max_queued,
            round(max(max_generating_wall * 2.4, 6)),
        )

        # discussion from seedqueue discord: https://discord.com/channels/1262887973154848828/1272158999298707488/1279137330690654290
        max_generating = int(self.log.processors // 5)
        if max_generating > max_queued: max_generating = max_queued

        max_allocated = 2000 + max_queued * 250
        max_allocated = int(round(max_allocated, -2))

        java_args = ""
        
        using_zgc = False
        if free_ram < 1800:
            notes.append("⚠️ You have very little RAM available on your PC. At least, try closing as many programs as possible.")
        elif self.log.major_java_version >= 17:
            java_args += " -XX:+UseZGC"
            if not self.log.major_java_version is None and self.log.major_java_version == 23:
                java_args += " -XX:-ZGenerational"
            using_zgc = True
        
        java_args += " -XX:+AlwaysPreTouch -Djdk.graal.TuneInlinerExploration=1 -XX:NmethodSweepActivity=1"
        
        java_args = java_args.strip()
        
        if using_zgc and not self.log.major_java_version is None and self.log.major_java_version < 17:
            note = f"⚠️ You're using `Java {self.log.major_java_version}`, which will crash with recommended Java arguments. It is recommended to use `Java 17-22` instead for better performance. See [**this guide**](<https://gist.github.com/maskersss/89428e4bb1cb64b4e7b9c6346dbf1732>) or `/graalvm` for a guide."
            if self.mode == "web": note = note.replace(" or `/graalvm`", "")
            notes.append(note)
        elif (using_zgc and not self.log.major_java_version is None and self.log.major_java_version >= 24
            or not using_zgc and not self.log.major_java_version is None and self.log.major_java_version < 17
        ):
            note = f"⚠️ You're using `Java {self.log.major_java_version}`, which was found to reduce performance. It is recommended to use `Java 17-22` instead for better performance. See [**this guide**](<https://gist.github.com/maskersss/89428e4bb1cb64b4e7b9c6346dbf1732>) or `/graalvm` for a guide."
            if self.log.major_java_version < 17:
                note += " After updating Java, you should get settings from a new log for better Java arguments."
            if self.mode == "web": note = note.replace(" or `/graalvm`", "")
            notes.append(note)
        elif self.log.has_pattern(r"Java path is:\n(?!.*graalvm).*"):
            notes.append("You are not using GraalVM. It's generally recommended, though not necessary. See [**here**](<https://gist.github.com/maskersss/5847d594fc6ce4feb66fbd2d3fda281d>) for more info.")
            
        if len(self.log.whatever_mods) > 0:
            for recommended_mod in self.log.recommended_mods:
                if not self.log.has_mod(recommended_mod):
                    metadata = self.get_mod_metadata(recommended_mod)
                    if metadata is None: continue
                    latest_version = self.get_latest_version(metadata)
                    if latest_version is None: continue
                    missing_mods.append(recommended_mod)
        if len(missing_mods) > 0:
            note = f"⚠️ You seem to be missing `{len(missing_mods)}` recommended mods (`{', '.join(missing_mods)}`). See `/mods` for more info."
            if self.mode == "web": note = note.replace("`/mods`", "[the MCSR Mods website](https://mc.sr/mods)")
            notes.append(note)
        
        ping = f" for <@{self.user_id}>" if self.user_id else ""
        output = f"## Recommended SeedQueue settings{ping}:\n"
        output += f"- **Max Queued Seeds:** {max_queued}\n"
        output += f"- **Max Generating Seeds:** {max_generating}\n"
        if free_ram >= 2000:
            output += "_You can try a higher value, and if you start consistently lagging after tabbing into a world, lower it back._\n"
        output += f"- **Max Generating Seeds (Wall):** {max_generating_wall}\n"
        output += f"## Recommended Edit{self.log.edit_instance} > Settings > Java:\n"
        output += f"**Max Memory {'Usage' if self.log.is_prism else 'Allocation'}:** {max_allocated} MB\n"
        output += f"_You might need slightly more or less depending on the category, i.e. less for SSG and more for AA._\n"
        output += f"### Java Arguments:\n"
        output += f"```\n{java_args}\n```\n"

        for note in notes:
            output += f"_{note}_\n"
        
        output = output.strip()

        return (output, True)
