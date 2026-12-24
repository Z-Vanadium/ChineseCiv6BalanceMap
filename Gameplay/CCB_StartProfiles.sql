-- Public data interface. The map itself supplies no leader or civilization rows.
CREATE TABLE IF NOT EXISTS CCB_StartProfiles (
    Scope TEXT NOT NULL CHECK (Scope IN ('LEADER', 'CIVILIZATION')),
    Subject TEXT NOT NULL,
    ReplaceTerrain INTEGER NOT NULL DEFAULT 1 CHECK (ReplaceTerrain IN (0, 1)),
    PRIMARY KEY (Scope, Subject)
);

CREATE TABLE IF NOT EXISTS CCB_StartConditions (
    Scope TEXT NOT NULL,
    Subject TEXT NOT NULL,
    RuleID TEXT NOT NULL,
    RuleType TEXT NOT NULL CHECK (RuleType IN (
        'TERRAIN', 'FEATURE', 'COAST', 'RIVER', 'FRESH_WATER', 'CONTINENT_SPLIT', 'RESOURCE', 'ANY', 'AVOID', 'SPECIAL'
    )),
    Target TEXT NOT NULL DEFAULT '',
    Radius INTEGER NOT NULL DEFAULT 0 CHECK (Radius BETWEEN 0 AND 6),
    Minimum INTEGER NOT NULL DEFAULT 1 CHECK (Minimum > 0),
    Core INTEGER NOT NULL DEFAULT 1 CHECK (Core IN (0, 1)),
    RelaxAt INTEGER,
    RelaxRadius INTEGER,
    RelaxMinimum INTEGER,
    RelaxTarget TEXT,
    PRIMARY KEY (Scope, Subject, RuleID),
    FOREIGN KEY (Scope, Subject) REFERENCES CCB_StartProfiles (Scope, Subject) ON DELETE CASCADE,
    CHECK (RuleType NOT IN ('TERRAIN', 'FEATURE', 'RESOURCE', 'ANY', 'AVOID', 'SPECIAL') OR Target <> ''),
    CHECK (RuleType <> 'RESOURCE' OR Radius > 0),
    CHECK (RuleType <> 'CONTINENT_SPLIT' OR (Radius > 0 AND Minimum = 1)),
    CHECK (RelaxTarget IS NULL OR (RuleType IN ('TERRAIN', 'FEATURE') AND RelaxTarget <> '')),
    CHECK (
        (RelaxAt IS NULL AND RelaxRadius IS NULL AND RelaxMinimum IS NULL AND RelaxTarget IS NULL)
        OR (Core = 0 AND RelaxAt IS NOT NULL AND RelaxAt > 0
            AND RelaxRadius IS NOT NULL AND RelaxRadius BETWEEN Radius AND 6
            AND RelaxMinimum IS NOT NULL AND RelaxMinimum BETWEEN 0 AND Minimum)
    )
);
