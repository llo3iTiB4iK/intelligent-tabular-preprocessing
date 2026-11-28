from fastapi import status


class ServiceError(Exception):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT

    def __init__(self, detail: str | dict) -> None:
        self.detail = detail
        super().__init__(str(detail))


class ReadingError(ServiceError):

    def __init__(self, filename: str, message: str = "") -> None:
        super().__init__({"message": "An error occurred while reading provided data file",
                          "file": filename, "details": message})


class TransformationError(ServiceError):

    def __init__(self, operation: str, column: str) -> None:
        super().__init__({"message": "Failed to apply transformation to column",
                          "transformation": operation, "column": column})


class ColumnNotFound(ServiceError):

    def __init__(self, missing: list[str], available: list[str]) -> None:
        super().__init__({"message": "Requested columns are not present in the dataset",
                          "missing_columns": missing, "available_columns": available})


class EmptyDataset(ServiceError):
    pass


class DatasetNotFound(ServiceError):
    status_code = status.HTTP_404_NOT_FOUND
