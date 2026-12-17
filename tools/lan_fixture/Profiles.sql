-- QA only. These four profiles are not part of the map or a balance proposal.
INSERT INTO CCB_StartProfiles(Scope, Subject, ReplaceTerrain) VALUES
('LEADER','LEADER_MANSA_MUSA',1),
('LEADER','LEADER_MER_MANNERHEIM',1),
('LEADER','LEADER_AMBIORIX',1),
('LEADER','LEADER_TRAJAN',1);
INSERT INTO CCB_StartConditions(Scope,Subject,RuleID,RuleType,Target,Radius,Minimum,Core) VALUES
('LEADER','LEADER_MANSA_MUSA','desert','TERRAIN','TERRAIN_DESERT',0,1,1),
('LEADER','LEADER_MER_MANNERHEIM','tundra','TERRAIN','TERRAIN_TUNDRA',0,1,1),
('LEADER','LEADER_MER_MANNERHEIM','deer','RESOURCE','RESOURCE_DEER',3,1,1),
('LEADER','LEADER_AMBIORIX','stone','RESOURCE','RESOURCE_STONE',3,1,1);
