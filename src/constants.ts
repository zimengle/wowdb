import { ExportCounts, SectionDefinition, SectionKey } from './types';

export const DEFAULT_SELF_TEST_PATH = '/Applications/World of Warcraft/Data/data';

export const WOWHEAD_SECTIONS: SectionDefinition[] = [
  {
    key: 'items',
    label: '物品',
    englishLabel: 'Items',
    db2Hint: 'ItemSparse.db2 / Item.db2',
    tableName: 'items',
  },
  {
    key: 'item_sets',
    label: '物品套装',
    englishLabel: 'Item Sets',
    db2Hint: 'ItemSet.db2',
    tableName: 'item_sets',
  },
  {
    key: 'npcs',
    label: 'NPCs',
    englishLabel: 'Creatures',
    db2Hint: 'Creature.db2',
    tableName: 'npcs',
  },
  {
    key: 'game_objects',
    label: '道具',
    englishLabel: 'GameObjects',
    db2Hint: 'GameObjects.db2',
    tableName: 'game_objects',
  },
  {
    key: 'quests',
    label: '任务',
    englishLabel: 'Quests',
    db2Hint: 'QuestV2.db2',
    tableName: 'quests',
  },
  {
    key: 'areas',
    label: '地区',
    englishLabel: 'Zones / Areas',
    db2Hint: 'AreaTable.db2',
    tableName: 'areas',
  },
  {
    key: 'spells',
    label: '法术与配方',
    englishLabel: 'Spells & Recipes',
    db2Hint: 'SpellName / Effect / Reagents / SkillLineAbility',
    tableName: 'spells',
  },
  {
    key: 'factions',
    label: '声望',
    englishLabel: 'Factions',
    db2Hint: 'Faction.db2',
    tableName: 'factions',
  },
];

export const ALL_SECTION_KEYS: SectionKey[] = WOWHEAD_SECTIONS.map((s) => s.key);

export const EMPTY_COUNTS: ExportCounts = {
  items: 0,
  item_sets: 0,
  npcs: 0,
  game_objects: 0,
  quests: 0,
  areas: 0,
  spells: 0,
  factions: 0,
};
