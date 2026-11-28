from enum import Enum
from typing import Annotated, Literal, Optional

from pydantic import (BaseModel, ConfigDict, Field, PositiveInt,
                      StringConstraints, field_validator)

from preprocessing_steps import PreprocessingStep


class LoadingParams(BaseModel):
    separator: Optional[str] = Field(",", description="Delimiter override. When omitted: comma for CSV, tab for TSV.")
    thousands: Optional[str] = Field(None, min_length=1, max_length=1)
    decimal: Optional[str] = Field(".", min_length=1, max_length=1)
    sheet_name: Optional[str | int] = 0
    table_name: Optional[str] = None


class PreprocessingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[PreprocessingStep] = Field(
        description="Execute in supplied order; [] explicitly requests no preprocessing.",
        examples=[[
            {"operation": "fill_median_mode", "columns": ["age", "income"]},
            {"operation": "drop_missing", "subset": ["target"], "how": "any"},
            {"operation": "scale_numeric", "columns": ["age", "income"]},
        ], [
            {"operation": "strip_text", "columns": ["income"]},
            {"operation": "convert_numeric", "columns": ["income"], "errors": "coerce", "dtype": "Float64"},
            {"operation": "fill_median_mode"},
            {"operation": "convert_datetime", "columns": ["date"], "format": "%d/%m/%Y", "utc": True},
        ], [
            {"operation": "fill_statistic", "columns": ["income"], "strategy": "mean"},
            {"operation": "scale_numeric", "columns": ["income"], "method": "robust_scaling",
             "quantile_range": [10, 90], "unit_variance": True},
        ], [
            {"operation": "convert_category", "columns": ["segment"]},
            {"operation": "one_hot_encode", "columns": ["segment", "region"]},
        ], [
            {"operation": "ordinal_encode", "column": "satisfaction",
             "categories": ["low", "moderate", "high"]},
        ], [
            {"operation": "select_columns", "columns": ["feature", "target"]},
            {"operation": "rename_columns", "mapping": {"feature": "amount"}},
            {"operation": "sort_rows", "by": ["amount", "target"], "ascending": [True, False]},
            {"operation": "drop_columns", "columns": "target"},
        ]])


class PreprocessingParams(PreprocessingOptions):
    target_col: str | None = None


class AnalysisTask(str, Enum):
    REGRESSION = "regression"
    CLASSIFICATION = "classification"
    CLUSTERIZATION = "clusterization"


class PlanContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_task: AnalysisTask | None
    target_col: str | None = Field(
        description="Target column to track; ignored when the task is clusterization."
    )


class PlanDraft(PlanContext):
    steps: list[PreprocessingStep]


class AIConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[
        str,
        StringConstraints(min_length=1, max_length=32_000),
    ]


class AIPlanningRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=2000),
    ] = Field(
        description="Natural-language analytical purpose and preprocessing constraints."
    )
    history: list[AIConversationMessage] = Field(
        default_factory=list,
        description="Prior successful user/assistant turns; the current turn is added by the server.",
    )
    current_plan: PlanDraft = Field(
        description="Complete current editable plan context and enabled steps."
    )


class DocumentTheme(str, Enum):
    LIGHT = "light"
    DARK = "dark"


class AnalysisParams(BaseModel):
    analysis_task: Optional[AnalysisTask] = None
    target_col: Optional[str] = Field(
        None, description="Required for regression/classification reports; ignored for clustering."
    )
    include_basic_stats: bool = True
    include_visualizations: bool = True
    dpi: PositiveInt = 200
    theme: DocumentTheme = DocumentTheme.LIGHT
    show_time: bool = True


class ExportFormat(str, Enum):
    CSV = "csv"
    TSV = "tsv"
    JSON = "json"
    JSONL = "jsonl"
    NDJSON = "ndjson"
    EXCEL = "excel"
    PICKLE = "pickle"


class ExportParams(BaseModel):
    format: ExportFormat = Field(
        ExportFormat.CSV,
        description="CSV, TSV, JSON, JSONL/NDJSON, Excel, or pickle",
    )


class MetadataResponse(BaseModel):
    num_rows: int
    num_columns: int
    columns: dict[str, str]


class DatasetResponse(BaseModel):
    message: str
    dataset_id: str
    metadata: MetadataResponse


class UploadResponse(DatasetResponse):
    access_key: str


class PreprocessingResponse(DatasetResponse):
    new_dataset_id: str
    new_dataset_access_key: str
    target_col: str | None = None


class AIPlannedStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: PreprocessingStep
    explanation: str = Field(min_length=1, max_length=500)


class AIPlan(PlanContext):
    steps: list[AIPlannedStep]
