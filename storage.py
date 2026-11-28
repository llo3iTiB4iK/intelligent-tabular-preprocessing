import re
import uuid
from pathlib import Path

import pandas as pd

from errors import DatasetNotFound

DATASET_STORAGE = Path(__file__).resolve().parent / "datasets"


class Storage:

    def _dataset_path(self, dataset_id: str, access_key: str) -> Path:
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", dataset_id)
                or "__" in dataset_id or dataset_id.endswith("_")
                or not re.fullmatch(r"[A-Za-z0-9_-]+", access_key)
                or len(dataset_id) + len(access_key) > 253):
            raise DatasetNotFound("Dataset not found or invalid access key.")
        # The first '__' must identify the separator, not part of the dataset ID.
        root = DATASET_STORAGE.resolve()
        path = root / f"{dataset_id}__{access_key}"
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root) or path.is_dir():
                raise DatasetNotFound("Dataset not found or invalid access key.")
        except (OSError, RuntimeError):
            raise DatasetNotFound("Dataset not found or invalid access key.") from None
        return path

    def get_dataset(self, dataset_id: str, access_key: str) -> pd.DataFrame:
        path = self._dataset_path(dataset_id, access_key)
        if not path.is_file():
            raise DatasetNotFound("Dataset not found or invalid access key.")
        return pd.read_pickle(path)

    def delete_dataset(self, dataset_id: str, access_key: str) -> None:
        path = self._dataset_path(dataset_id, access_key)
        if not path.is_file():
            raise DatasetNotFound("Dataset not found or invalid access key.")
        path.unlink()

    def save_dataset(self, data: pd.DataFrame, access_key: str | None = None) -> tuple[str, str]:
        dataset_id = str(uuid.uuid4())
        access_key = str(uuid.uuid4()) if access_key is None else access_key
        path = self._dataset_path(dataset_id, access_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        data.to_pickle(path)
        return dataset_id, access_key
