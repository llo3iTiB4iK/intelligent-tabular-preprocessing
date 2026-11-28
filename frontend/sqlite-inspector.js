import initSqlJs from "sql.js";
import sqliteWasmUrl from "sql.js/dist/sql-wasm.wasm?url";
import { listSQLiteTables } from "./sqlite-tables.js";

let sqlModule;

export async function inspectSQLiteTables(file) {
  sqlModule ??= initSqlJs({ locateFile: () => sqliteWasmUrl });
  const SQL = await sqlModule;
  const database = new SQL.Database(new Uint8Array(await file.arrayBuffer()));
  try {
    return listSQLiteTables(database);
  } finally {
    database.close();
  }
}
