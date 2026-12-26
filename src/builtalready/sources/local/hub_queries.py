"""The SQL that reads the hub index (`hub_index` runs it and writes the tables)."""

COUNT = "SELECT count(*) FROM search WHERE search MATCH ?"
ROW_COUNT = (  # written at indexing (counting a cold file takes ~0.15 s); max rowid is no count
    "SELECT coalesce((SELECT value FROM progress WHERE key = 'row_count'), "
    "(SELECT count(*) FROM entry))"
)
# The FTS5 helper function (bm25) cannot be used in an aggregate: first the row scores (`e`; only
# row number and score: wide columns are read only for the chosen tools), then the aggregate. The
# section name weighs half: it is the same in every row of the section, not the tool's own word
SCORE = (
    "WITH e AS MATERIALIZED (SELECT rowid AS id, bm25(search, 1.0, 1.0, 0.5) AS p FROM search "
    "WHERE search MATCH ?) "
)
# The BEST row per tool (not the sum: a famous tool in many lists and a noisy list came first for
# every query; on the development set the short top 10 went from 10 to 16 of 20) * log stars * log
# independent hubs (`tool_rank.multiplier`, computed per row at indexing). With SQLite `min` the
# other columns also come from the chosen row. The order comes from the narrow table; name and
# description are read only for the first `?` tools (reading the wide row made it 3-10 times slower)
TOOLS = (
    ", y AS (SELECT r.tool, e.id, min(e.p) AS p, r.multiplier FROM e "
    "JOIN tool_rank r ON r.id = e.id GROUP BY r.tool ORDER BY min(e.p) * r.multiplier LIMIT ?) "
    "SELECT s.repo, s.name, s.url, s.description, s.stars, b.hub, b.path, h.license, y.p, "
    "a.hub_count FROM y JOIN entry s ON s.id = y.id JOIN section b ON b.id = s.section "
    "JOIN hub h ON h.name = b.hub JOIN tool a ON a.id = y.tool ORDER BY y.p * y.multiplier"
)
MAP = (  # per section: sum of the matching row scores / sqrt(section size) (a huge section does
    # not win); a section of a copy cluster counts once; only https and an address that starts
    # with the registered address of the hub; `min`: the group's address is the best row's
    "SELECT b.url, min(e.p) FROM e "
    "JOIN entry s ON s.id = e.id JOIN section b ON b.id = s.section JOIN hub h ON h.name = b.hub "
    "LEFT JOIN hub_cluster k ON k.hub = b.hub WHERE b.url LIKE 'https://%' "
    "AND substr(b.url, 1, length(h.url)) = h.url GROUP BY coalesce(k.cluster, b.hub), b.path "
    "ORDER BY sum(e.p) / sqrt((SELECT count(*) FROM entry t WHERE t.section = b.id)) LIMIT ?"
)
NEIGHBORS = (  # the other tools in the narrow sections of a tool, by independent sections shared
    "WITH b AS (SELECT DISTINCT section FROM entry_view WHERE key = ? AND url != section_url), "
    "u AS (SELECT s.* FROM entry_view s WHERE s.section IN b AND s.url != s.section_url), "
    "d AS (SELECT section FROM u GROUP BY section HAVING count(DISTINCT key) BETWEEN ? AND ?) "
    "SELECT min(u.repo), "
    "count(DISTINCT coalesce(k.cluster, u.hub) || char(31) || u.section_path) AS c FROM u "
    "LEFT JOIN hub_cluster k ON k.hub = u.hub WHERE u.section IN d AND u.key != ? "
    "GROUP BY u.key ORDER BY c DESC, u.key LIMIT ?"
)
LISTED_IN = "SELECT key, hub_count FROM tool WHERE key IN (SELECT value FROM json_each(?))"
COMBINED = (  # independent hub count of several names (a renamed repo), by the `tool` rule
    "SELECT count(DISTINCT CASE WHEN s.hub NOT IN (SELECT hub FROM junk_hub) "
    "THEN coalesce(k.cluster, s.hub) END) FROM entry_view s "
    "LEFT JOIN hub_cluster k ON k.hub = s.hub "
    "WHERE s.key IN (SELECT value FROM json_each(?)) AND s.url != s.section_url"
)
DESCRIPTIONS = (  # list descriptions of a tool (junk lists excluded), longest first
    "SELECT DISTINCT s.key, s.description FROM entry_view s WHERE s.key IN (SELECT value FROM "
    "json_each(?)) AND s.url != s.section_url AND s.hub NOT IN (SELECT hub FROM junk_hub) "
    "ORDER BY length(s.description) DESC"
)
