from typing import Annotated, Literal

from pydantic import (AfterValidator, BaseModel, ConfigDict, Field, StrictBool,
                      StrictFloat, StrictInt, StrictStr, field_validator, model_validator)
from sklearn.preprocessing import MaxAbsScaler, MinMaxScaler, RobustScaler, StandardScaler
from typing_extensions import Self


ColumnName = Annotated[StrictStr, Field(min_length=1)]


def distinct_columns(value: str | list[str]) -> str | list[str]:
    if isinstance(value, list) and len(value) != len(set(value)):
        raise ValueError("Column names must be distinct")
    return value


ColumnList = Annotated[
    ColumnName | Annotated[list[ColumnName], Field(min_length=1)],
    AfterValidator(distinct_columns)
]
PositivePosition = Annotated[StrictInt, Field(gt=0)]
PositiveThreshold = Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
FiniteNumber = Annotated[StrictFloat, Field(allow_inf_nan=False)]
FillScalar = StrictStr | StrictBool | StrictInt | Annotated[StrictFloat, Field(allow_inf_nan=False)]
CategoryValue = StrictStr | StrictBool | StrictInt | Annotated[StrictFloat, Field(allow_inf_nan=False)]


def distinct_category_levels(values: list[CategoryValue]) -> list[CategoryValue]:
    if len(values) != len(set(values)):
        raise ValueError("Category order entries must be distinct")
    return values


CategoryOrder = Annotated[
    list[CategoryValue],
    Field(min_length=1),
    AfterValidator(distinct_category_levels),
]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ColumnStep(Step):
    columns: ColumnList = Field(description="Current column name(s), or standalone '*' for all current columns.")


class LowercaseStep(ColumnStep):
    operation: Literal["lowercase"]


class RemovePunctuationStep(ColumnStep):
    operation: Literal["remove_punctuation"]


class RemoveDigitsStep(ColumnStep):
    operation: Literal["remove_digits"]


class StripTextStep(ColumnStep):
    operation: Literal["strip_text"]
    side: Literal["both", "left", "right"] = "both"
    characters: Annotated[StrictStr, Field(min_length=1)] | None = Field(
        None, description="Character set to strip, not a substring; null uses native whitespace rules.")


class SelectRowsStep(Step):
    operation: Literal["select_rows"]
    start: PositivePosition = Field(1, description="One-based position in the current table.")
    end: PositivePosition | None = Field(None, description="Inclusive end; null selects through the end.")
    step: PositivePosition = 1

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.end is not None and self.end < self.start:
            raise ValueError("end must be greater than or equal to start")
        return self


class SetIndexStep(ColumnStep):
    operation: Literal["set_index"]


class SelectColumnsStep(ColumnStep):
    operation: Literal["select_columns"]


class DropColumnsStep(ColumnStep):
    operation: Literal["drop_columns"]


class RenameColumnsStep(Step):
    operation: Literal["rename_columns"]
    mapping: Annotated[dict[ColumnName, ColumnName], Field(min_length=1)]


class SortRowsStep(Step):
    operation: Literal["sort_rows"]
    by: ColumnList
    ascending: StrictBool | Annotated[list[StrictBool], Field(min_length=1)] = True
    na_position: Literal["first", "last"] = "last"


class FillMissingStep(Step):
    operation: Literal["fill_missing"]
    value: FillScalar | Annotated[dict[ColumnName, FillScalar], Field(min_length=1)]


class FillMedianModeStep(Step):
    operation: Literal["fill_median_mode"]
    columns: ColumnList | None = None


class FillStatisticStep(ColumnStep):
    operation: Literal["fill_statistic"]
    strategy: Literal["mean", "median", "mode"] = "median"


class ForwardFillStep(Step):
    operation: Literal["forward_fill"]
    columns: ColumnList | None = None
    limit: PositivePosition | None = None


class BackwardFillStep(Step):
    operation: Literal["backward_fill"]
    columns: ColumnList | None = None
    limit: PositivePosition | None = None


class DropMissingStep(Step):
    operation: Literal["drop_missing"]
    axis: Literal["rows", "columns"] = "rows"
    subset: ColumnList | None = None
    how: Literal["any", "all"] | None = None
    thresh: Annotated[StrictInt, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def validate_options(self) -> Self:
        if self.how is not None and self.thresh is not None:
            raise ValueError("how and thresh are mutually exclusive")
        if self.axis == "columns" and self.subset is not None:
            raise ValueError("subset is only supported on the rows axis")
        return self


class DropOutliersStep(Step):
    operation: Literal["drop_outliers"]
    columns: ColumnList | None = None
    threshold: PositiveThreshold = 3.0


class DropDuplicatesStep(Step):
    operation: Literal["drop_duplicates"]
    subset: ColumnList | None = None
    keep: Literal["first", "last", False] = "first"

    @field_validator("keep", mode="before")
    @classmethod
    def validate_keep(cls, value):
        if value is not False and not isinstance(value, str):
            raise ValueError("keep must be 'first', 'last', or false")
        return value


class ConvertDatetimeStep(ColumnStep):
    operation: Literal["convert_datetime"]
    format: Annotated[StrictStr, Field(min_length=1)] | None = Field(
        None, description="Whole-column pandas format/inference; mixed and ISO8601 tokens are deferred.")
    dayfirst: StrictBool = False
    utc: StrictBool = False
    errors: Literal["raise", "coerce"] = "raise"

    @field_validator("format")
    @classmethod
    def validate_format(cls, value):
        if value in ("mixed", "ISO8601"):
            raise ValueError("Special mixed/ISO8601 formats are not supported")
        return value


class ConvertNumericStep(ColumnStep):
    operation: Literal["convert_numeric"]
    errors: Literal["raise", "coerce"] = "raise"
    dtype: Literal["int64", "Int64", "float64", "Float64"] | None = Field(
        None, description="Optional explicit numeric dtype. Integer casts reject fractions, overflow and incompatible missing values.")


class ConvertCategoryStep(ColumnStep):
    operation: Literal["convert_category"]


class OneHotEncodeStep(ColumnStep):
    operation: Literal["one_hot_encode"]


class OrdinalEncodeStep(Step):
    operation: Literal["ordinal_encode"]
    column: ColumnName = Field(description="One categorical column with values in the supplied order.")
    categories: CategoryOrder = Field(
        description="Distinct, non-null category values in semantic rank order; missing values use code -1.")


class CombineRareCategoriesStep(Step):
    operation: Literal["combine_rare_categories"]
    columns: ColumnList | None = None
    threshold: Annotated[PositiveThreshold, Field(lt=1)] | None = None
    name: StrictStr = "Other"


SCALER_CLASSES = {
    "max_abs_scaling": MaxAbsScaler,
    "min_max_scaling": MinMaxScaler,
    "z_score": StandardScaler,
    "robust_scaling": RobustScaler,
}

SCALER_PARAMETERS = {
    "z_score": {"with_mean", "with_std"},
    "min_max_scaling": {"feature_range"},
    "max_abs_scaling": set(),
    "robust_scaling": {"with_centering", "with_scaling", "quantile_range", "unit_variance"},
}


class ScaleNumericStep(Step):
    operation: Literal["scale_numeric"]
    columns: ColumnList | None = None
    method: Literal["max_abs_scaling", "min_max_scaling", "z_score", "robust_scaling"] = "z_score"
    with_mean: StrictBool = Field(True, description="z_score only; other methods reject explicit settings.")
    with_std: StrictBool = Field(True, description="z_score only.")
    feature_range: tuple[FiniteNumber, FiniteNumber] = Field(
        (0.0, 1.0), description="min_max_scaling only; finite pair with low < high.")
    with_centering: StrictBool = Field(True, description="robust_scaling only.")
    with_scaling: StrictBool = Field(True, description="robust_scaling only.")
    quantile_range: tuple[FiniteNumber, FiniteNumber] = Field(
        (25.0, 75.0), description="robust_scaling only; 0 <= low < high <= 100.")
    unit_variance: StrictBool = Field(False, description="robust_scaling only.")

    @field_validator("method", mode="before")
    @classmethod
    def normalize_method(cls, value):
        return value.lower() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_settings(self) -> Self:
        settings = set().union(*SCALER_PARAMETERS.values())
        invalid = self.model_fields_set.intersection(settings) - SCALER_PARAMETERS[self.method]
        if invalid:
            raise ValueError(f"Settings do not apply to {self.method}: {', '.join(sorted(invalid))}")
        low, high = self.feature_range
        if low >= high:
            raise ValueError("feature_range must have low < high")
        low, high = self.quantile_range
        if not 0 <= low < high <= 100:
            raise ValueError("quantile_range must satisfy 0 <= low < high <= 100")
        return self

    @property
    def scaler(self):
        settings = {name: getattr(self, name) for name in SCALER_PARAMETERS[self.method]}
        return SCALER_CLASSES[self.method](**settings)


PreprocessingStep = Annotated[
    LowercaseStep | RemovePunctuationStep | RemoveDigitsStep | StripTextStep | SelectRowsStep |
    SetIndexStep | SelectColumnsStep | DropColumnsStep | RenameColumnsStep | SortRowsStep |
    FillMissingStep | FillMedianModeStep | FillStatisticStep | ForwardFillStep |
    BackwardFillStep | DropMissingStep | DropOutliersStep | DropDuplicatesStep |
    ConvertDatetimeStep | ConvertNumericStep | ConvertCategoryStep | OneHotEncodeStep |
    OrdinalEncodeStep | CombineRareCategoriesStep | ScaleNumericStep,
    Field(discriminator="operation")
]
