import string
import re
from datetime import date, timedelta
from decimal import Decimal
from numbers import Number, Rational, Real
from typing import Any, Callable, List

import numpy as np
import pandas as pd

from errors import EmptyDataset, ColumnNotFound, TransformationError
from preprocessing_steps import (BackwardFillStep, ColumnList, CombineRareCategoriesStep,
                                 ConvertCategoryStep, ConvertDatetimeStep, ConvertNumericStep, DropDuplicatesStep,
                                 DropColumnsStep, DropMissingStep, DropOutliersStep, FillMedianModeStep, FillMissingStep,
                                 FillStatisticStep, ForwardFillStep, LowercaseStep, OneHotEncodeStep, OrdinalEncodeStep,
                                 RemoveDigitsStep, RemovePunctuationStep, RenameColumnsStep, ScaleNumericStep,
                                 SelectColumnsStep, SelectRowsStep, SetIndexStep, SortRowsStep, StripTextStep)
from schemas import PreprocessingOptions


class DataFramePreprocessor:

    def __init__(self, data: pd.DataFrame) -> None:
        self.data = data

    def preprocess(self, params: PreprocessingOptions) -> pd.DataFrame:
        """
        Execute each selected occurrence in the supplied order.
        """
        actions = {
            "lowercase": self._lowercase_columns,
            "remove_punctuation": self._remove_punctuation,
            "remove_digits": self._remove_digits,
            "strip_text": self._strip_text,
            "select_rows": self._select_rows,
            "set_index": self._set_index,
            "select_columns": self._select_columns,
            "drop_columns": self._drop_columns,
            "rename_columns": self._rename_columns,
            "sort_rows": self._sort_rows,
            "fill_missing": self._fill_missing_values,
            "fill_median_mode": self._fill_missing_with_median_mode,
            "fill_statistic": self._fill_missing_with_statistic,
            "forward_fill": self._forward_fill,
            "backward_fill": self._backward_fill,
            "drop_missing": self._drop_na,
            "drop_outliers": self._drop_outliers,
            "drop_duplicates": self._drop_duplicates,
            "convert_datetime": self._convert_datetime,
            "convert_numeric": self._convert_numeric,
            "convert_category": self._convert_category,
            "one_hot_encode": self._one_hot_encode,
            "ordinal_encode": self._ordinal_encode,
            "combine_rare_categories": self._combine_rare,
            "scale_numeric": self._scale_numeric,
        }

        for step in params.steps:
            actions[step.operation](step)

        return self.data

    def _resolve_columns(self, cols: ColumnList) -> List[str]:
        if cols == "*":
            return list(self.data.columns)
        elif isinstance(cols, str):
            cols = [cols]

        missing = [c for c in cols if c not in self.data.columns]
        if missing:
            raise ColumnNotFound(missing, list(self.data.columns))

        return list(cols)

    def _ensure_not_empty(self, operation: str) -> None:
        if self.data.empty:
            raise EmptyDataset(f"{operation.title()} resulted in an empty dataset. Review respective request params.")

    # ========== String operations ==========
    def _lowercase_columns(self, params: LowercaseStep) -> None:
        self._apply_str_op(params.columns, lambda s: s.lower(), "Lowercasing")

    def _remove_punctuation(self, params: RemovePunctuationStep) -> None:
        self._apply_str_op(
            params.columns,
            lambda s: s.translate(str.maketrans('', '', string.punctuation)),
            "Punctuation Removal"
        )

    def _remove_digits(self, params: RemoveDigitsStep) -> None:
        self._apply_str_op(
            params.columns,
            lambda s: s.translate(str.maketrans('', '', string.digits)),
            "Digits Removal",
        )

    def _strip_text(self, params: StripTextStep) -> None:
        methods = {"both": "strip", "left": "lstrip", "right": "rstrip"}
        for col in self._resolve_columns(params.columns):
            column = self.data[col]
            try:
                categorical = isinstance(column.dtype, pd.CategoricalDtype)
                values = column.cat.categories if categorical else column.dropna()
                if not all(isinstance(value, str) for value in values):
                    raise TypeError
                if categorical:
                    levels = pd.Series(column.cat.categories, dtype=object)
                    mapped = (getattr(levels.str, methods[params.side])(params.characters)
                              if not levels.empty else levels)
                    categories = pd.Index(mapped).drop_duplicates()
                    # Remap codes so collisions consolidate at the first mapped level.
                    codes = categories.get_indexer(mapped)
                    new_codes = np.full(len(column), -1, dtype=np.int64)
                    present = column.cat.codes >= 0
                    new_codes[present] = codes[column.cat.codes[present]]
                    self.data[col] = pd.Categorical.from_codes(
                        new_codes, categories=categories, ordered=column.cat.ordered)
                else:
                    if column.dtype != object and not isinstance(column.dtype, pd.StringDtype):
                        raise TypeError
                    if column.notna().any():
                        self.data[col] = getattr(column.str, methods[params.side])(
                            params.characters).astype(column.dtype)
            except (TypeError, ValueError):
                raise TransformationError("Text stripping", col)

    def _apply_str_op(self, cols: ColumnList, func: Callable[[Any], Any], operation: str, el_wise: bool = True) -> None:
        columns = self._resolve_columns(cols)

        def elem_func(x: Any) -> Any:
            return func(x) if pd.notna(x) else x

        for col in columns:
            try:
                self.data[col] = self.data[col].apply(elem_func) if el_wise else func(self.data[col])
            except Exception:
                raise TransformationError(operation, col)

    # ========== Row/Index operations ==========
    def _select_rows(self, params: SelectRowsStep) -> None:
        start = params.start - 1
        stop = params.end
        step = params.step
        self.data = self.data.iloc[start:stop:step]
        self._ensure_not_empty("row selection")

    def _set_index(self, params: SetIndexStep) -> None:
        cols = self._resolve_columns(params.columns)
        self.data.set_index(cols, inplace=True)
        self._ensure_not_empty("index setting")

    # ========== Table structure operations ==========
    def _select_columns(self, params: SelectColumnsStep) -> None:
        columns = self._resolve_columns(params.columns)
        self.data = self.data.loc[:, columns]

    def _drop_columns(self, params: DropColumnsStep) -> None:
        columns = self._resolve_columns(params.columns)
        result = self.data.drop(columns=columns, errors="raise")
        if result.shape[1] == 0:
            raise EmptyDataset("Dropping columns resulted in an empty dataset. Review respective request params.")
        self.data = result

    def _rename_columns(self, params: RenameColumnsStep) -> None:
        self._resolve_columns(list(params.mapping))
        renamed = [params.mapping.get(column, column) for column in self.data.columns]
        seen = {}
        for source, destination in zip(self.data.columns, renamed):
            if destination in seen:
                previous_source = seen[destination]
                offender = (source if source in params.mapping else previous_source
                            if previous_source in params.mapping else source)
                raise TransformationError("Column renaming", offender)
            seen[destination] = source
        # Assign labels directly to preserve values, dtypes, index, and column order.
        self.data.columns = renamed

    def _sort_rows(self, params: SortRowsStep) -> None:
        columns = self._resolve_columns(params.by)
        if isinstance(params.ascending, list):
            if len(params.ascending) != len(columns):
                raise TransformationError("Row sorting", "*")
            directions = params.ascending
        else:
            directions = [params.ascending] * len(columns)

        # Stable least-significant-to-most-significant passes provide deterministic
        # stable lexicographic sorting for multiple keys.
        result = self.data
        for column, ascending in reversed(list(zip(columns, directions))):
            try:
                result = result.sort_values(
                    by=column, ascending=ascending, na_position=params.na_position, kind="mergesort")
            except (TypeError, ValueError, OverflowError):
                raise TransformationError("Row sorting", column)
        self.data = result

    # ========== Missing value operations ==========
    def _fill_missing_values(self, params: FillMissingStep) -> None:
        if isinstance(params.value, dict):
            self._resolve_columns(list(params.value))
        try:
            self.data.fillna(params.value, inplace=True)
        except Exception:
            raise TransformationError("Filling missing values", "*")

    def _fill_missing_with_median_mode(self, params: FillMedianModeStep) -> None:
        columns = list(self.data.columns) if params.columns is None else self._resolve_columns(params.columns)
        self._fill_statistic_columns(columns, None, "Median/mode filling")

    def _fill_missing_with_statistic(self, params: FillStatisticStep) -> None:
        columns = self._resolve_columns(params.columns)
        if params.strategy != "mode":
            for col in columns:
                dtype = self.data[col].dtype
                if (not pd.api.types.is_numeric_dtype(dtype)
                        or pd.api.types.is_complex_dtype(dtype)
                        or pd.api.types.is_timedelta64_dtype(dtype)):
                    raise TransformationError("Statistical filling", col)
        self._fill_statistic_columns(columns, params.strategy, "Statistical filling")

    def _fill_statistic_columns(self, columns: list[str], strategy: str | None, operation: str) -> None:
        filled = {}
        for col in columns:
            column = self.data[col]
            if column.isna().any():
                if column.isna().all():
                    raise TransformationError(operation, col)
                try:
                    method = strategy or ("median" if pd.api.types.is_numeric_dtype(column) else "mode")
                    if method == "mode":
                        modes = column.mode()
                        if modes.empty:
                            raise ValueError
                        value = modes.iloc[0]
                    else:
                        value = getattr(column, method)()
                    if not pd.api.types.is_scalar(value) or pd.isna(value):
                        raise ValueError
                    if isinstance(value, Decimal):
                        if not value.is_finite():
                            raise ValueError
                    elif (isinstance(value, Number) and not isinstance(value, Rational)
                          and not isinstance(value, (date, timedelta, np.datetime64, np.timedelta64))):
                        if not np.isfinite(value):
                            raise ValueError
                    if pd.api.types.is_bool_dtype(column) and value in (0, 1):
                        value = bool(value)
                    filled[col] = column.fillna(value)
                    if column.dtype == object:
                        filled[col] = filled[col].astype(object)
                    elif filled[col].dtype != column.dtype:
                        raise ValueError
                    if filled[col].isna().any():
                        raise ValueError
                except (TypeError, ValueError, OverflowError):
                    raise TransformationError(operation, col)
        for col, column in filled.items():
            self.data[col] = column

    def _propagate_missing(self, columns: ColumnList | None, limit: int | None, method: str,
                           operation: str) -> None:
        selected = list(self.data.columns) if columns is None else self._resolve_columns(columns)
        filled = {}
        for col in selected:
            try:
                filled[col] = getattr(self.data[col], method)(limit=limit)
            except (TypeError, ValueError, OverflowError):
                raise TransformationError(operation, col)
        for col, column in filled.items():
            self.data[col] = column

    def _forward_fill(self, params: ForwardFillStep) -> None:
        self._propagate_missing(params.columns, params.limit, "ffill", "Forward filling")

    def _backward_fill(self, params: BackwardFillStep) -> None:
        self._propagate_missing(params.columns, params.limit, "bfill", "Backward filling")

    def _drop_na(self, params: DropMissingStep) -> None:
        subset = None if params.subset is None else self._resolve_columns(params.subset)
        options = {"thresh": params.thresh} if params.thresh is not None else {"how": params.how or "any"}
        self.data.dropna(axis=params.axis, subset=subset, inplace=True, **options)
        self._ensure_not_empty("dropping missing values")

    # ========== Outliers & duplicates ==========
    def _numeric_columns(self, columns: ColumnList | None, operation: str) -> list[str]:
        if columns is None:
            return list(self.data.select_dtypes(include="number").columns)
        selected = self._resolve_columns(columns)
        for col in selected:
            dtype = self.data[col].dtype
            if (not pd.api.types.is_numeric_dtype(dtype)
                    or pd.api.types.is_bool_dtype(dtype)
                    or pd.api.types.is_complex_dtype(dtype)
                    or pd.api.types.is_timedelta64_dtype(dtype)):
                raise TransformationError(operation, col)
        return selected

    def _drop_outliers(self, params: DropOutliersStep) -> None:
        num = self.data[self._numeric_columns(params.columns, "Outlier removal")]
        try:
            z: pd.DataFrame = np.abs((num - num.mean()) / num.std())
        except (TypeError, ValueError, OverflowError):
            raise TransformationError("Outlier removal", "*")
        mask = (z > params.threshold).any(axis=1)
        self.data = self.data.loc[~mask]
        self._ensure_not_empty("dropping outliers")

    def _drop_duplicates(self, params: DropDuplicatesStep) -> None:
        subset = None if params.subset is None else self._resolve_columns(params.subset)
        self.data.drop_duplicates(subset=subset, keep=params.keep, inplace=True)
        self._ensure_not_empty("dropping duplicates")

    # ========== Type conversions ==========
    def _convert_datetime(self, params: ConvertDatetimeStep) -> None:
        for col in self._resolve_columns(params.columns):
            try:
                self.data[col] = pd.to_datetime(
                    self.data[col], format=params.format, dayfirst=params.dayfirst,
                    utc=params.utc, errors=params.errors)
            except (TypeError, ValueError, OverflowError, re.error):
                raise TransformationError("Datetime conversion", col)

    def _convert_numeric(self, params: ConvertNumericStep) -> None:
        for col in self._resolve_columns(params.columns):
            column = self.data[col]
            try:
                if (pd.api.types.is_bool_dtype(column.dtype)
                        or pd.api.types.is_complex_dtype(column.dtype)
                        or pd.api.types.is_datetime64_any_dtype(column.dtype)
                        or pd.api.types.is_timedelta64_dtype(column.dtype)):
                    raise TypeError
                if any(isinstance(value, (bool, np.bool_, date, timedelta, np.datetime64, np.timedelta64))
                       or not isinstance(value, (str, Real, Decimal))
                       for value in column.dropna()):
                    raise TypeError
                converted = pd.to_numeric(column, errors=params.errors)
                if params.dtype in ("int64", "Int64"):
                    if params.dtype == "int64" and converted.isna().any():
                        raise ValueError
                    bounds = np.iinfo(np.int64)
                    for value in converted.dropna():
                        # Python integer comparisons avoid rounded float bounds or uint wrap.
                        integer = int(value)
                        if value != integer or not bounds.min <= integer <= bounds.max:
                            raise ValueError
                if params.dtype is not None:
                    converted = converted.astype(params.dtype)
                self.data[col] = converted
            except (TypeError, ValueError, OverflowError):
                raise TransformationError("Numeric conversion", col)

    def _convert_category(self, params: ConvertCategoryStep) -> None:
        self._apply_str_op(params.columns, lambda col: col.astype('category'), "Category conversion", False)

    # ========== Category encoding ==========
    def _one_hot_encode(self, params: OneHotEncodeStep) -> None:
        self._encode_categorical_columns(
            self._resolve_columns(params.columns), "One-hot encoding")

    def _ordinal_encode(self, params: OrdinalEncodeStep) -> None:
        column = self._resolve_columns([params.column])[0]
        self._encode_categorical_columns(
            [column], "Ordinal encoding", {column: params.categories})

    def _encode_categorical_columns(
        self, columns: list[str], operation: str, ordinal_orders: dict[str, list] | None = None,
    ) -> None:
        """Prepare all feature columns before replacing any selected source column."""
        replacements: dict[str, list[pd.Series]] = {}
        original_names = set(self.data.columns)
        generated_names: set[str] = set()

        for col in columns:
            source = self.data[col]
            if not isinstance(source, pd.Series):
                raise TransformationError(operation, col)
            dtype = source.dtype
            if not (isinstance(dtype, pd.CategoricalDtype)
                    or pd.api.types.is_object_dtype(dtype)
                    or isinstance(dtype, pd.StringDtype)
                    or pd.api.types.is_bool_dtype(dtype)):
                raise TransformationError(operation, col)

            try:
                if not all(pd.api.types.is_scalar(value) for value in source.dropna()):
                    raise TypeError

                if ordinal_orders is None:
                    encoded = pd.get_dummies(
                        source, prefix=col, prefix_sep="__", dummy_na=False, dtype=np.uint8)
                    parts = [encoded.iloc[:, position].rename(name)
                             for position, name in enumerate(encoded.columns)]
                    if source.isna().any():
                        parts.append(source.isna().astype(np.uint8).rename(f"{col}__missing"))
                    encoded_names = [part.name for part in parts]
                    allowed_original = set()
                else:
                    levels = ordinal_orders[col]
                    lookup = {level: index for index, level in enumerate(levels)}
                    codes = np.empty(len(source), dtype=np.int64)
                    missing = np.zeros(len(source), dtype=np.uint8)
                    for index, value in enumerate(source.array):
                        if not pd.api.types.is_scalar(value):
                            raise TypeError
                        if pd.isna(value):
                            codes[index] = -1
                            missing[index] = 1
                        else:
                            codes[index] = lookup[value]
                    parts = [pd.Series(codes, index=source.index, name=col)]
                    if missing.any():
                        parts.append(pd.Series(missing, index=source.index, name=f"{col}__missing"))
                    encoded_names = [part.name for part in parts]
                    allowed_original = {col}

                if (len(encoded_names) != len(set(encoded_names))
                        or any(name in generated_names
                               or (name in original_names and name not in allowed_original)
                               for name in encoded_names)):
                    raise ValueError
                replacements[col] = parts
                generated_names.update(encoded_names)
            except (KeyError, TypeError, ValueError, OverflowError):
                raise TransformationError(operation, col)

        output: list[pd.Series] = []
        for position, name in enumerate(self.data.columns):
            if name in replacements:
                output.extend(replacements[name])
            else:
                output.append(self.data.iloc[:, position].rename(name))
        self.data = pd.concat(output, axis=1) if output else self.data.iloc[:, :0].copy()

    # ========== Category merging ==========
    def _combine_rare(self, params: CombineRareCategoriesStep) -> None:
        columns = (list(self.data.select_dtypes(include='category').columns) if params.columns is None
                   else self._resolve_columns(params.columns))
        for col in columns:
            if not isinstance(self.data[col].dtype, pd.CategoricalDtype):
                raise TransformationError("Rare-category merging", col)
        for col in columns:
            try:
                counts = self.data[col].value_counts(normalize=True)
                threshold = params.threshold or counts.quantile(0.2)
                rare_ = counts[counts <= threshold].index
                column = self.data[col]
                categories = pd.Index([params.name if level in rare_ else level
                                       for level in column.cat.categories]).drop_duplicates()
                values = column.astype(object).where(~column.isin(rare_), params.name)
                self.data[col] = pd.Categorical(values, categories=categories, ordered=column.cat.ordered)
            except (TypeError, ValueError):
                raise TransformationError("Rare-category merging", col)

    # ========== Scaling ==========
    def _scale_numeric(self, params: ScaleNumericStep) -> None:
        cols = self._numeric_columns(params.columns, "Scaling")
        if not cols:
            return
        for col in cols:
            try:
                if np.isinf(self.data[col]).any():
                    raise ValueError
            except (TypeError, ValueError):
                raise TransformationError("Scaling", col)
        try:
            original_missing = self.data[cols].isna().to_numpy()
            scaled = params.scaler.fit_transform(self.data[cols])
        except (TypeError, ValueError, OverflowError):
            raise TransformationError("Scaling", "*")
        if params.method == "robust_scaling" and params.unit_variance and params.with_scaling:
            invalid = ~np.isfinite(scaled) & ~original_missing
            for index, col in enumerate(cols):
                if invalid[:, index].any() and self.data[col].nunique(dropna=True) > 1:
                    raise TransformationError("Scaling", col)
        self.data[cols] = scaled
