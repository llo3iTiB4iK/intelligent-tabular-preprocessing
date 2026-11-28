export function listSQLiteTables(database) {
  const result = database.exec(
    "SELECT name FROM sqlite_master "
    + "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
    + "ORDER BY name COLLATE NOCASE"
  );
  return result[0]?.values.map(([name]) => name) ?? [];
}
