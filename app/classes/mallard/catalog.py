"""Local, version-aware command catalogue for Mallard's web console.

The catalogue is static knowledge bundled with the application.  It is never
built by executing commands on the game server.  Dynamic argument values
(players) come from real Crafty ping data; unknown/plugin commands remain
freely typable and are reported as not indexed.
"""

from __future__ import annotations

import typing as t


def _arg(name: str, kind: str, **extra) -> dict:
    data = {"name": name, "kind": kind}
    data.update(extra)
    return data


def _cmd(name: str, syntax: str, summary: str, args: list[dict], source="vanilla", **extra) -> dict:
    data = {
        "name": name,
        "syntax": syntax,
        "summary": summary,
        "source": source,
        "args": args,
    }
    data.update(extra)
    return data


GAMEMODES = ["survival", "creative", "adventure", "spectator"]
DIFFICULTIES = ["peaceful", "easy", "normal", "hard"]
WEATHER = ["clear", "rain", "thunder"]
TIME_VALUES = ["set", "add", "query"]
TIME_TARGETS = ["day", "noon", "night", "midnight", "1000", "6000", "18000"]
ITEM_SAMPLES = [
    "minecraft:stone",
    "minecraft:dirt",
    "minecraft:oak_planks",
    "minecraft:glass",
    "minecraft:torch",
    "minecraft:iron_ingot",
    "minecraft:diamond",
    "minecraft:bread",
    "minecraft:emerald",
    "minecraft:oak_log",
    "minecraft:water_bucket",
    "minecraft:netherite_sword",
]
GAMERULES = [
    "announceAdvancements",
    "commandBlockOutput",
    "doDaylightCycle",
    "doEntityDrops",
    "doFireTick",
    "doImmediateRespawn",
    "doMobSpawning",
    "doNaturalRegeneration",
    "doPatrolSpawning",
    "doTileDrops",
    "doWeatherCycle",
    "drowningDamage",
    "fallDamage",
    "fireDamage",
    "forgiveDeadPlayers",
    "freezeDamage",
    "keepInventory",
    "locatorBar",
    "mobGriefing",
    "naturalRegeneration",
    "pvp",
    "randomTickSpeed",
    "reducedDebugInfo",
    "showDeathMessages",
    "spawnRadius",
    "spectatorsGenerateChunks",
]

VANILLA_COMMANDS: list[dict] = [
    _cmd("gamemode", "/gamemode <mode> [player]", "Set a player's game mode.", [
        _arg("mode", "enum", values=GAMEMODES, required=True),
        _arg("player", "players"),
    ]),
    _cmd("gamerule", "/gamerule <rule> [value]", "Read or set a game rule.", [
        _arg("rule", "gamerule", values=GAMERULES, required=True),
        _arg("value", "enum", values=["true", "false"]),
    ]),
    _cmd("give", "/give <targets> <item> [count]", "Give items to players.", [
        _arg("targets", "players", required=True),
        _arg("item", "enum", values=ITEM_SAMPLES, required=True),
        _arg("count", "number", values=["1", "16", "64"]),
    ]),
    _cmd("tp", "/tp <targets> <location|destination>", "Teleport entities.", [
        _arg("targets", "players", required=True),
        _arg("destination", "free", hint="x y z | player", required=True),
        _arg("rotation", "free", hint="yaw pitch"),
    ], aliases=["teleport"]),
    _cmd("whitelist", "/whitelist <add|remove|list|on|off|reload> [player]", "Manage the server whitelist.", [
        _arg("action", "literal", values=["add", "remove", "list", "on", "off", "reload"], required=True),
        _arg("player", "players", when="action:add,remove"),
    ]),
    _cmd("op", "/op <player>", "Grant operator level to a player.", [_arg("player", "players", required=True)]),
    _cmd("deop", "/deop <player>", "Revoke operator level from a player.", [_arg("player", "players", required=True)]),
    _cmd("kick", "/kick <player> [reason]", "Remove a player from the server.", [
        _arg("player", "players", required=True),
        _arg("reason", "free"),
    ]),
    _cmd("ban", "/ban <player> [reason]", "Add a player to the ban list.", [
        _arg("player", "players", required=True),
        _arg("reason", "free"),
    ]),
    _cmd("pardon", "/pardon <player>", "Remove a player from the ban list.", [_arg("player", "players", required=True)]),
    _cmd("banlist", "/banlist [ips|players]", "Show the ban list.", [_arg("type", "literal", values=["ips", "players"])]),
    _cmd("list", "/list [uuids]", "List online players.", [_arg("uuids", "literal", values=["uuids"])]),
    _cmd("say", "/say <message>", "Broadcast a message to all players.", [_arg("message", "free", required=True)]),
    _cmd("tell", "/tell <player> <message>", "Send a private message.", [
        _arg("player", "players", required=True),
        _arg("message", "free", required=True),
    ], aliases=["msg", "w"]),
    _cmd("stop", "/stop", "Gracefully stop the server.", []),
    _cmd("save-all", "/save-all [flush]", "Save the world to disk.", [_arg("mode", "literal", values=["flush"])]),
    _cmd("save-on", "/save-on", "Re-enable automatic world saving.", []),
    _cmd("save-off", "/save-off", "Temporarily disable automatic world saving.", []),
    _cmd("difficulty", "/difficulty <difficulty>", "Set the game difficulty.", [_arg("difficulty", "enum", values=DIFFICULTIES, required=True)]),
    _cmd("defaultgamemode", "/defaultgamemode <mode>", "Set the default game mode.", [_arg("mode", "enum", values=GAMEMODES, required=True)]),
    _cmd("time", "/time <set|add|query> <value>", "Change or query the world time.", [
        _arg("action", "literal", values=TIME_VALUES, required=True),
        _arg("value", "enum", values=TIME_TARGETS, when="action:set,add,query", required=True),
    ]),
    _cmd("weather", "/weather <clear|rain|thunder> [duration]", "Set the weather.", [
        _arg("type", "enum", values=WEATHER, required=True),
        _arg("duration", "number", values=["600", "1000"]),
    ]),
    _cmd("seed", "/seed", "Display the world seed.", []),
    _cmd("help", "/help [command]", "Show command help.", [_arg("command", "free")]),
    _cmd("effect", "/effect give|clear <targets> [effect]", "Add or remove status effects.", [
        _arg("action", "literal", values=["give", "clear"], required=True),
        _arg("targets", "players", required=True),
        _arg("effect", "free"),
    ]),
    _cmd("enchant", "/enchant <targets> <enchantment> [level]", "Enchant an item.", [
        _arg("targets", "players", required=True),
        _arg("enchantment", "free", required=True),
        _arg("level", "number", values=["1", "2", "3"]),
    ]),
    _cmd("xp", "/xp <amount> [player]", "Give experience points.", [
        _arg("amount", "number", values=["1", "10", "100"], required=True),
        _arg("player", "players"),
    ], aliases=["experience"]),
    _cmd("clear", "/clear [player] [item]", "Clear items from inventories.", [
        _arg("player", "players"),
        _arg("item", "enum", values=ITEM_SAMPLES),
    ]),
    _cmd("kill", "/kill [player]", "Kill a player.", [_arg("player", "players")]),
    _cmd("summon", "/summon <entity> [pos]", "Summon an entity.", [
        _arg("entity", "enum", values=["minecraft:zombie", "minecraft:skeleton", "minecraft:cow", "minecraft:armor_stand", "minecraft:lightning_bolt"], required=True),
        _arg("pos", "free"),
    ]),
    _cmd("setblock", "/setblock <pos> <block>", "Place a block.", [
        _arg("pos", "free", required=True),
        _arg("block", "enum", values=ITEM_SAMPLES, required=True),
    ]),
    _cmd("fill", "/fill <from> <to> <block>", "Fill a region with a block.", [
        _arg("from", "free", required=True), _arg("to", "free", required=True), _arg("block", "free", required=True),
    ]),
    _cmd("clone", "/clone <begin> <end> <destination>", "Clone a region.", [
        _arg("begin", "free", required=True), _arg("end", "free", required=True), _arg("destination", "free", required=True),
    ]),
    _cmd("execute", "/execute <subcommand>", "Run commands in a modified context.", [_arg("subcommand", "free", required=True)]),
    _cmd("function", "/function <name>", "Run a function.", [_arg("name", "free", required=True)]),
    _cmd("playsound", "/playsound <sound> <source> <targets>", "Play a sound.", [
        _arg("sound", "free", required=True), _arg("source", "enum", values=["master", "player", "block", "hostile", "neutral", "record", "weather"], required=True),
        _arg("targets", "players", required=True),
    ]),
    _cmd("title", "/title <targets> <title|subtitle|actionbar|clear|reset>", "Show a title on screen.", [
        _arg("targets", "players", required=True),
        _arg("part", "literal", values=["title", "subtitle", "actionbar", "clear", "reset"], required=True),
        _arg("text", "free"),
    ]),
    _cmd("bossbar", "/bossbar <add|set|get|remove|list>", "Manage boss bars.", [
        _arg("action", "literal", values=["add", "set", "get", "remove", "list"], required=True),
        _arg("rest", "free"),
    ]),
    _cmd("scoreboard", "/scoreboard <objectives|players>", "Manage scoreboard objectives.", [
        _arg("category", "literal", values=["objectives", "players"], required=True),
        _arg("rest", "free"),
    ]),
    _cmd("tag", "/tag <targets> <add|remove|list> [name]", "Manage entity tags.", [
        _arg("targets", "players", required=True),
        _arg("action", "literal", values=["add", "remove", "list"], required=True),
        _arg("name", "free"),
    ]),
    _cmd("worldborder", "/worldborder <set|add|center|damage|get|warning>", "Manage the world border.", [
        _arg("action", "literal", values=["set", "add", "center", "damage", "get", "warning"], required=True),
        _arg("rest", "free"),
    ]),
    _cmd("locate", "/locate <structure|biome|poi>", "Locate a structure or biome.", [
        _arg("feature", "literal", values=["structure", "biome", "poi"], required=True),
        _arg("id", "free"),
    ]),
    _cmd("spawnpoint", "/spawnpoint [player] [pos]", "Set a player's spawn point.", [
        _arg("player", "players"), _arg("pos", "free"),
    ]),
    _cmd("setworldspawn", "/setworldspawn [pos]", "Set the world spawn point.", [_arg("pos", "free")]),
    _cmd("spreadplayers", "/spreadplayers <center> <spread> <maxRange> <targets>", "Teleport players randomly.", [
        _arg("center", "free", required=True), _arg("spread", "free", required=True), _arg("maxRange", "free", required=True), _arg("targets", "players", required=True),
    ]),
    _cmd("advancement", "/advancement <grant|revoke> <targets> <advancement>", "Modify player advancements.", [
        _arg("action", "literal", values=["grant", "revoke"], required=True),
        _arg("targets", "players", required=True), _arg("advancement", "free", required=True),
    ]),
    _cmd("attribute", "/attribute <target> <attribute> <get|base|modifier>", "Manage entity attributes.", [
        _arg("target", "players", required=True), _arg("attribute", "free", required=True),
        _arg("action", "literal", values=["get", "base", "modifier"], required=True),
    ]),
    _cmd("item", "/item <replace|modify> <targets> <slot>", "Modify player inventories.", [
        _arg("action", "literal", values=["replace", "modify"], required=True),
        _arg("targets", "players", required=True), _arg("slot", "free", required=True),
    ]),
    _cmd("loot", "/loot give <targets> <source>", "Drop items using loot tables.", [
        _arg("action", "literal", values=["give", "insert", "spawn", "replace"], required=True),
        _arg("targets", "players"), _arg("source", "free"),
    ]),
    _cmd("particle", "/particle <name> <pos>", "Create particles.", [
        _arg("name", "free", required=True), _arg("pos", "free", required=True),
    ]),
    _cmd("recipe", "/recipe <give|take> <targets> <recipe>", "Unlock or lock recipes.", [
        _arg("action", "literal", values=["give", "take"], required=True),
        _arg("targets", "players", required=True), _arg("recipe", "free", required=True),
    ]),
    _cmd("reload", "/reload", "Reload data packs and server resources.", []),
    _cmd("tick", "/tick <status|rate|freeze|unfreeze>", "Control the server tick loop.", [
        _arg("action", "literal", values=["status", "rate", "freeze", "unfreeze", "query", "sprint"], required=True),
        _arg("value", "free"),
    ]),
    _cmd("forceload", "/forceload <add|remove|query>", "Force chunks to load.", [
        _arg("action", "literal", values=["add", "remove", "query"], required=True), _arg("pos", "free"),
    ]),
    _cmd("setidletimeout", "/setidletimeout <minutes>", "Kick idle players after a timeout.", [_arg("minutes", "number", values=["0", "30", "60"], required=True)]),
    _cmd("publish", "/publish [port]", "Open a single-player world to LAN.", [_arg("port", "number", values=["25565"])]),
    _cmd("spectate", "/spectate [target] [player]", "Make a player spectate an entity.", [
        _arg("target", "players"), _arg("player", "players"),
    ]),
    _cmd("stopsound", "/stopsound <targets> [source] [sound]", "Stop sounds for players.", [
        _arg("targets", "players", required=True), _arg("source", "free"), _arg("sound", "free"),
    ]),
    _cmd("trigger", "/trigger <objective> [add|set] [value]", "Change a scoreboard trigger.", [_arg("objective", "free", required=True)]),
    _cmd("data", "/data <get|merge|modify|remove> <target> <path>", "Read or modify block/entity data.", [
        _arg("action", "literal", values=["get", "merge", "modify", "remove"], required=True),
        _arg("target", "free", required=True), _arg("path", "free", required=True),
    ]),
    _cmd("damage", "/damage <target> <amount> [type]", "Apply damage to an entity.", [
        _arg("target", "players", required=True), _arg("amount", "number", values=["1", "5", "10"], required=True), _arg("type", "free"),
    ]),
    _cmd("random", "/random <value|roll|reset>", "Generate random values.", [_arg("action", "literal", values=["value", "roll", "reset"], required=True), _arg("rest", "free")]),
    _cmd("ride", "/ride <target> <mount|dismount>", "Control entity riding.", [
        _arg("target", "free", required=True), _arg("action", "literal", values=["mount", "dismount"], required=True),
    ]),
    _cmd("schedule", "/schedule <function|clear> <name> <time>", "Schedule functions.", [
        _arg("action", "literal", values=["function", "clear"], required=True), _arg("rest", "free"),
    ]),
    _cmd("return", "/return <value|fail|run>", "Return from a function.", [_arg("mode", "literal", values=["value", "fail", "run"], required=True), _arg("rest", "free")]),
    _cmd("place", "/place <feature|jigsaw|structure|template>", "Place a feature or structure.", [
        _arg("feature", "literal", values=["feature", "jigsaw", "structure", "template"], required=True), _arg("rest", "free"),
    ]),
    _cmd("jfr", "/jfr <start|stop|dump>", "Profile the server with JFR.", [
        _arg("action", "literal", values=["start", "stop", "dump"], required=True),
    ]),
    _cmd("debug", "/debug <start|stop|function>", "Debug profiling.", [_arg("action", "free", required=True)]),
]

PAPER_COMMANDS: list[dict] = [
    _cmd("plugins", "/plugins", "List installed Paper/Bukkit plugins.", [], source="paper", aliases=["pl"]),
    _cmd("version", "/version [plugin]", "Show CraftBukkit/Paper and plugin versions.", [_arg("plugin", "free")], source="paper"),
    _cmd("tps", "/tps", "Show server ticks-per-second averages.", [], source="paper"),
    _cmd("mspt", "/mspt", "Show server milliseconds-per-tick averages.", [], source="paper"),
    _cmd("paper", "/paper <version|reload|dump>", "Paper administration utility.", [
        _arg("action", "literal", values=["version", "reload", "dump"], required=True), _arg("rest", "free"),
    ], source="paper"),
    _cmd("restart", "/restart", "Restart the server.", [], source="paper"),
]


def build_catalog(version: str | None) -> dict:
    """Return the local catalogue applicable to the reported server version."""

    normalized = (version or "").strip()
    is_paper = "paper" in normalized.lower() or "bukkit" in normalized.lower()
    commands: t.List[dict] = [dict(c) for c in VANILLA_COMMANDS]
    if is_paper:
        commands.extend(dict(c) for c in PAPER_COMMANDS)
    # indexing aliases as top-level entries keeps the client matcher simple
    entries = list(commands)
    known = {c["name"] for c in entries}
    for command in commands:
        for alias in command.get("aliases", []):
            if alias in known:
                continue
            alias_entry = dict(command)
            alias_entry["name"] = alias
            alias_entry["alias_of"] = command["name"]
            entries.append(alias_entry)
            known.add(alias)
    return {
        "version": normalized or None,
        "assumed_version": not bool(normalized),
        "edition": "paper" if is_paper else "java",
        "commands": entries,
    }
