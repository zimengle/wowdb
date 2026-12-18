"""Canonical Wowhead 8-domain schema definitions (v2.0 enriched), SQLite DDL, indexes, and DB2 FileDataIDs."""

from typing import Dict, List, Tuple

ALL_SECTIONS: Tuple[str, ...] = (
    "items",
    "item_sets",
    "npcs",
    "game_objects",
    "quests",
    "areas",
    "spells",
    "factions",
)

SECTION_LABELS: Dict[str, str] = {
    "items": "物品 (Items)",
    "item_sets": "物品套装 (Item Sets)",
    "npcs": "NPCs (Creatures)",
    "game_objects": "道具 (GameObjects)",
    "quests": "任务 (Quests)",
    "areas": "地区 (Zones / Areas)",
    "spells": "法术与配方 (Spells & Recipes)",
    "factions": "声望 (Factions)",
}

# Exact column order: original PRD Section 4 columns first (100% backward-compatible),
# followed by enriched Wowhead / QuestieDB / DB2 relational columns.
TABLE_COLUMNS: Dict[str, List[str]] = {
    "items": [
        "item_id",
        "name",
        "quality",
        "item_level",
        "required_level",
        "class_id",
        "subclass_id",
        "inventory_type",
        "sell_price_copper",
        "buy_price_copper",
        "max_stack",
        "source",
        # Enriched columns
        "name_en",
        "description",
        "bonding",
        "item_delay_ms",
        "flags",
        "start_quest_id",
        "teaches_spell_id",
        "dropped_by_npcs_json",
        "dropped_by_objects_json",
        "contained_in_items_json",
        "sold_by_npcs_json",
        "reward_from_quests_json",
        "related_quests_json",
    ],
    "item_sets": [
        "set_id",
        "name",
        "item_ids_json",
        "bonus_spells_json",
        "source",
    ],
    "npcs": [
        "creature_id",
        "name",
        "subname",
        "creature_type",
        "classification",
        "min_level",
        "max_level",
        "faction_template_id",
        "source",
        # Enriched columns
        "name_en",
        "subname_en",
        "zone_id",
        "friendly_to_faction",
        "npc_flags",
        "spawns_json",
        "quest_starts_json",
        "quest_ends_json",
    ],
    "game_objects": [
        "object_id",
        "name",
        "object_type",
        "display_id",
        "source",
        # Enriched columns
        "name_en",
        "zone_id",
        "faction_id",
        "spawns_json",
        "quest_starts_json",
        "quest_ends_json",
    ],
    "quests": [
        "quest_id",
        "title",
        "min_level",
        "quest_level",
        "area_id",
        "reward_money_copper",
        "reward_items_json",
        "source",
        # Enriched quest chain, objectives, starters/finishers, XP & rep columns
        "title_en",
        "zone_or_sort",
        "required_races",
        "required_classes",
        "quest_flags",
        "special_flags",
        "reward_xp",
        "source_item_id",
        "objectives_text_json",
        "objectives_json",
        "started_by_json",
        "finished_by_json",
        "pre_quest_single_json",
        "pre_quest_group_json",
        "next_quest_id",
        "parent_quest_id",
        "child_quests_json",
        "exclusive_to_json",
        "breadcrumbs_json",
        "breadcrumb_for_quest_id",
        "reputation_reward_json",
        "required_skill_json",
        "required_min_rep_json",
    ],
    "areas": [
        "area_id",
        "name",
        "parent_area_id",
        "continent_id",
        "exploration_level",
        "faction_group",
        "source",
        # Enriched column
        "zone_name_en",
    ],
    "spells": [
        "spell_id",
        "name",
        "subtext",
        "profession_id",
        "crafted_item_id",
        "crafted_qty_min",
        "crafted_qty_max",
        "reagents_json",
        "source",
        # Enriched column
        "description",
    ],
    "factions": [
        "faction_id",
        "name",
        "description",
        "parent_faction_id",
        "can_interact",
        "source",
    ],
}

PRIMARY_KEY_COLUMN: Dict[str, str] = {
    "items": "item_id",
    "item_sets": "set_id",
    "npcs": "creature_id",
    "game_objects": "object_id",
    "quests": "quest_id",
    "areas": "area_id",
    "spells": "spell_id",
    "factions": "faction_id",
}

TEXT_COLUMNS = {
    "name",
    "name_en",
    "subname",
    "subname_en",
    "title",
    "title_en",
    "subtext",
    "description",
    "source",
    "friendly_to_faction",
    "zone_name_en",
}

JSON_OBJECT_COLUMNS = {
    "spawns_json",
    "objectives_json",
    "started_by_json",
    "finished_by_json",
    "required_skill_json",
    "required_min_rep_json",
}

# SQLite DDL matching PRD Section 4 + enriched v2.0 relational fields
SQLITE_TABLE_DDL: Dict[str, str] = {
    "items": """
        CREATE TABLE IF NOT EXISTS items (
            item_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            quality INTEGER NOT NULL DEFAULT 1,
            item_level INTEGER NOT NULL DEFAULT 0,
            required_level INTEGER NOT NULL DEFAULT 0,
            class_id INTEGER NOT NULL DEFAULT 0,
            subclass_id INTEGER NOT NULL DEFAULT 0,
            inventory_type INTEGER NOT NULL DEFAULT 0,
            sell_price_copper INTEGER NOT NULL DEFAULT 0,
            buy_price_copper INTEGER NOT NULL DEFAULT 0,
            max_stack INTEGER NOT NULL DEFAULT 1,
            source TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            bonding INTEGER NOT NULL DEFAULT 0,
            item_delay_ms INTEGER NOT NULL DEFAULT 0,
            flags INTEGER NOT NULL DEFAULT 0,
            start_quest_id INTEGER NOT NULL DEFAULT 0,
            teaches_spell_id INTEGER NOT NULL DEFAULT 0,
            dropped_by_npcs_json TEXT NOT NULL DEFAULT '[]',
            dropped_by_objects_json TEXT NOT NULL DEFAULT '[]',
            contained_in_items_json TEXT NOT NULL DEFAULT '[]',
            sold_by_npcs_json TEXT NOT NULL DEFAULT '[]',
            reward_from_quests_json TEXT NOT NULL DEFAULT '[]',
            related_quests_json TEXT NOT NULL DEFAULT '[]'
        )
    """,
    "item_sets": """
        CREATE TABLE IF NOT EXISTS item_sets (
            set_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            item_ids_json TEXT NOT NULL DEFAULT '[]',
            bonus_spells_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT ''
        )
    """,
    "npcs": """
        CREATE TABLE IF NOT EXISTS npcs (
            creature_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            subname TEXT NOT NULL DEFAULT '',
            creature_type INTEGER NOT NULL DEFAULT 0,
            classification INTEGER NOT NULL DEFAULT 0,
            min_level INTEGER NOT NULL DEFAULT 0,
            max_level INTEGER NOT NULL DEFAULT 0,
            faction_template_id INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            subname_en TEXT NOT NULL DEFAULT '',
            zone_id INTEGER NOT NULL DEFAULT 0,
            friendly_to_faction TEXT NOT NULL DEFAULT '',
            npc_flags INTEGER NOT NULL DEFAULT 0,
            spawns_json TEXT NOT NULL DEFAULT '{}',
            quest_starts_json TEXT NOT NULL DEFAULT '[]',
            quest_ends_json TEXT NOT NULL DEFAULT '[]'
        )
    """,
    "game_objects": """
        CREATE TABLE IF NOT EXISTS game_objects (
            object_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            object_type INTEGER NOT NULL DEFAULT 0,
            display_id INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            zone_id INTEGER NOT NULL DEFAULT 0,
            faction_id INTEGER NOT NULL DEFAULT 0,
            spawns_json TEXT NOT NULL DEFAULT '{}',
            quest_starts_json TEXT NOT NULL DEFAULT '[]',
            quest_ends_json TEXT NOT NULL DEFAULT '[]'
        )
    """,
    "areas": """
        CREATE TABLE IF NOT EXISTS areas (
            area_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            parent_area_id INTEGER NOT NULL DEFAULT 0,
            continent_id INTEGER NOT NULL DEFAULT 0,
            exploration_level INTEGER NOT NULL DEFAULT 0,
            faction_group INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT '',
            zone_name_en TEXT NOT NULL DEFAULT ''
        )
    """,
    "quests": """
        CREATE TABLE IF NOT EXISTS quests (
            quest_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            min_level INTEGER NOT NULL DEFAULT 0,
            quest_level INTEGER NOT NULL DEFAULT 0,
            area_id INTEGER NOT NULL DEFAULT 0,
            reward_money_copper INTEGER NOT NULL DEFAULT 0,
            reward_items_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT '',
            title_en TEXT NOT NULL DEFAULT '',
            zone_or_sort INTEGER NOT NULL DEFAULT 0,
            required_races INTEGER NOT NULL DEFAULT 0,
            required_classes INTEGER NOT NULL DEFAULT 0,
            quest_flags INTEGER NOT NULL DEFAULT 0,
            special_flags INTEGER NOT NULL DEFAULT 0,
            reward_xp INTEGER NOT NULL DEFAULT 0,
            source_item_id INTEGER NOT NULL DEFAULT 0,
            objectives_text_json TEXT NOT NULL DEFAULT '[]',
            objectives_json TEXT NOT NULL DEFAULT '{}',
            started_by_json TEXT NOT NULL DEFAULT '{}',
            finished_by_json TEXT NOT NULL DEFAULT '{}',
            pre_quest_single_json TEXT NOT NULL DEFAULT '[]',
            pre_quest_group_json TEXT NOT NULL DEFAULT '[]',
            next_quest_id INTEGER NOT NULL DEFAULT 0,
            parent_quest_id INTEGER NOT NULL DEFAULT 0,
            child_quests_json TEXT NOT NULL DEFAULT '[]',
            exclusive_to_json TEXT NOT NULL DEFAULT '[]',
            breadcrumbs_json TEXT NOT NULL DEFAULT '[]',
            breadcrumb_for_quest_id INTEGER NOT NULL DEFAULT 0,
            reputation_reward_json TEXT NOT NULL DEFAULT '[]',
            required_skill_json TEXT NOT NULL DEFAULT '{}',
            required_min_rep_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY (area_id) REFERENCES areas(area_id)
        )
    """,
    "spells": """
        CREATE TABLE IF NOT EXISTS spells (
            spell_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            subtext TEXT NOT NULL DEFAULT '',
            profession_id INTEGER NOT NULL DEFAULT 0,
            crafted_item_id INTEGER NOT NULL DEFAULT 0,
            crafted_qty_min INTEGER NOT NULL DEFAULT 0,
            crafted_qty_max INTEGER NOT NULL DEFAULT 0,
            reagents_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (crafted_item_id) REFERENCES items(item_id)
        )
    """,
    "factions": """
        CREATE TABLE IF NOT EXISTS factions (
            faction_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            parent_faction_id INTEGER NOT NULL DEFAULT 0,
            can_interact INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT ''
        )
    """,
}

# Recommended indexes for Web DB queries, quest-chain traversal & goblin arbitrage lookups
SQLITE_INDEX_DDL: Dict[str, List[str]] = {
    "items": [
        "CREATE INDEX IF NOT EXISTS idx_items_name ON items(name)",
        "CREATE INDEX IF NOT EXISTS idx_items_name_en ON items(name_en)",
        "CREATE INDEX IF NOT EXISTS idx_items_quality_ilvl ON items(quality, item_level)",
        "CREATE INDEX IF NOT EXISTS idx_items_class ON items(class_id, subclass_id)",
        "CREATE INDEX IF NOT EXISTS idx_items_sell_price ON items(sell_price_copper)",
        "CREATE INDEX IF NOT EXISTS idx_items_teaches_spell ON items(teaches_spell_id)",
        "CREATE INDEX IF NOT EXISTS idx_items_start_quest ON items(start_quest_id)",
    ],
    "item_sets": [
        "CREATE INDEX IF NOT EXISTS idx_item_sets_name ON item_sets(name)",
    ],
    "npcs": [
        "CREATE INDEX IF NOT EXISTS idx_npcs_name ON npcs(name)",
        "CREATE INDEX IF NOT EXISTS idx_npcs_name_en ON npcs(name_en)",
        "CREATE INDEX IF NOT EXISTS idx_npcs_type_class ON npcs(creature_type, classification)",
        "CREATE INDEX IF NOT EXISTS idx_npcs_faction ON npcs(faction_template_id)",
        "CREATE INDEX IF NOT EXISTS idx_npcs_zone ON npcs(zone_id)",
        "CREATE INDEX IF NOT EXISTS idx_npcs_friendly ON npcs(friendly_to_faction)",
    ],
    "game_objects": [
        "CREATE INDEX IF NOT EXISTS idx_game_objects_name ON game_objects(name)",
        "CREATE INDEX IF NOT EXISTS idx_game_objects_name_en ON game_objects(name_en)",
        "CREATE INDEX IF NOT EXISTS idx_game_objects_type ON game_objects(object_type)",
        "CREATE INDEX IF NOT EXISTS idx_game_objects_zone ON game_objects(zone_id)",
    ],
    "areas": [
        "CREATE INDEX IF NOT EXISTS idx_areas_name ON areas(name)",
        "CREATE INDEX IF NOT EXISTS idx_areas_parent ON areas(parent_area_id)",
        "CREATE INDEX IF NOT EXISTS idx_areas_continent ON areas(continent_id)",
    ],
    "quests": [
        "CREATE INDEX IF NOT EXISTS idx_quests_title ON quests(title)",
        "CREATE INDEX IF NOT EXISTS idx_quests_title_en ON quests(title_en)",
        "CREATE INDEX IF NOT EXISTS idx_quests_area_id ON quests(area_id)",
        "CREATE INDEX IF NOT EXISTS idx_quests_level ON quests(quest_level, min_level)",
        "CREATE INDEX IF NOT EXISTS idx_quests_next_quest ON quests(next_quest_id)",
        "CREATE INDEX IF NOT EXISTS idx_quests_parent_quest ON quests(parent_quest_id)",
    ],
    "spells": [
        "CREATE INDEX IF NOT EXISTS idx_spells_name ON spells(name)",
        "CREATE INDEX IF NOT EXISTS idx_spells_profession ON spells(profession_id)",
        "CREATE INDEX IF NOT EXISTS idx_spells_crafted_item ON spells(crafted_item_id)",
    ],
    "factions": [
        "CREATE INDEX IF NOT EXISTS idx_factions_name ON factions(name)",
        "CREATE INDEX IF NOT EXISTS idx_factions_parent ON factions(parent_faction_id)",
    ],
}

# Verified WoW CASC FileDataIDs for core DB2 tables
DB2_FILE_DATA_IDS: Dict[str, int] = {
    "Item.db2": 841626,
    "ItemSparse.db2": 1572924,
    "ItemSet.db2": 1343609,
    "Creature.db2": 1375803,
    "GameObjects.db2": 1353706,
    "QuestV2.db2": 1361032,
    "AreaTable.db2": 1353545,
    "SpellName.db2": 1990283,
    "SpellEffect.db2": 1140088,
    "SpellReagents.db2": 841946,
    "SkillLineAbility.db2": 1139939,
    "Faction.db2": 1361972,
    "Spell.db2": 1140089,
}

SECTION_DB2_FILES: Dict[str, List[str]] = {
    "items": ["ItemSparse.db2", "Item.db2"],
    "item_sets": ["ItemSet.db2"],
    "npcs": ["Creature.db2"],
    "game_objects": ["GameObjects.db2"],
    "quests": ["QuestV2.db2"],
    "areas": ["AreaTable.db2"],
    "spells": [
        "SpellName.db2",
        "SpellEffect.db2",
        "SpellReagents.db2",
        "SkillLineAbility.db2",
        "Spell.db2",
    ],
    "factions": ["Faction.db2"],
}
