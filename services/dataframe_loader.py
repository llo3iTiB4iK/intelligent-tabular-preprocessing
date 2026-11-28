import json
import os
import sqlite3
import tempfile
from io import BytesIO

from fastapi import UploadFile
import pandas as pd

from errors import EmptyDataset, ReadingError
from schemas import LoadingParams


class DataFrameLoader:

    def __init__(self, file: UploadFile, params: LoadingParams) -> None:
        self.file = file
        self.params = params

    def __error(self, desc: str) -> ReadingError:
        raise ReadingError(self.file.filename, desc)

    def _load_csv(self, default_separator: str = ",") -> pd.DataFrame:
        separator = self.params.separator if "separator" in self.params.model_fields_set else default_separator
        return pd.read_csv(self.file.file, sep=separator, thousands=self.params.thousands,
                           decimal=self.params.decimal)

    def _load_tsv(self) -> pd.DataFrame:
        return self._load_csv("\t")

    def _load_excel(self) -> pd.DataFrame:
        sheet_name = self.params.sheet_name
        xls = pd.ExcelFile(BytesIO(self.file.file.read()))
        available = xls.sheet_names
        if isinstance(sheet_name, str) and sheet_name not in available:
            raise self.__error(f"Sheet '{sheet_name}' not found in Excel file. Available sheets: {available}")

        return xls.parse(sheet_name=sheet_name, thousands=self.params.thousands, decimal=self.params.decimal)

    def _load_json(self) -> pd.DataFrame:
        return pd.read_json(self.file.file)

    def _load_json_lines(self) -> pd.DataFrame:
        records = []
        for line in self.file.file:
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict) or any(isinstance(value, (dict, list)) for value in record.values()):
                raise self.__error("JSON Lines requires one flat JSON object per line; nested objects and arrays "
                                   "are not supported.")
            records.append(record)
        return pd.DataFrame.from_records(records)

    def _load_sqlite(self) -> pd.DataFrame:
        table_name = self.params.table_name

        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as temp_file:
            temp_file.write(self.file.file.read())
            temp_file_path = temp_file.name

        cnx = sqlite3.connect(temp_file_path)
        try:
            cursor = cnx.execute("SELECT name FROM sqlite_master WHERE type='table';")
            available = [record[0] for record in cursor.fetchall()]
            if table_name not in available:
                raise self.__error(f"Table {table_name!r} not found in the SQLite file. "
                                   f"Available tables: {available}")

            identifier = '"' + table_name.replace('"', '""') + '"'
            return pd.read_sql(f"SELECT * FROM {identifier}", cnx)
        finally:
            cnx.close()
            os.remove(temp_file_path)

    def load_data(self) -> pd.DataFrame:
        LOADERS = {
            'csv': self._load_csv,
            'tsv': self._load_tsv,
            'xls': self._load_excel,
            'xlsx': self._load_excel,
            'json': self._load_json,
            'jsonl': self._load_json_lines,
            'ndjson': self._load_json_lines,
            'db': self._load_sqlite,
            'sqlite': self._load_sqlite,
            'sqlite3': self._load_sqlite
        }

        extension = self.file.filename.split('.')[-1].lower()

        if extension not in LOADERS:
            raise self.__error(f"Unsupported file extension '{extension}'. Supported types: {list(LOADERS.keys())}")

        try:
            data = LOADERS[extension]()
        except ReadingError:
            raise
        except Exception:
            raise self.__error("The data may be corrupted or incorrectly formatted. "
                               "Please check the file and try again later.")

        if data.empty:
            raise EmptyDataset(f"The uploaded file '{self.file.filename}' contains no data")

        return data
