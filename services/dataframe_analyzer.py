import json
import math
import sys
from dataclasses import dataclass
from typing import Callable

from matplotlib.axes import Axes
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.decomposition import PCA
from sklearn.feature_selection import mutual_info_classif

from errors import ColumnNotFound
from schemas import AnalysisParams, AnalysisTask, MetadataResponse
from .dataframe_report import DataFrameReport

PROFILE_ROW_LIMIT = 5
PROFILE_VALUE_LIMIT = 5
PROFILE_TEXT_LIMIT = 80
PROFILE_RARE_QUANTILE = 0.2
PROFILE_OUTLIER_THRESHOLD = 3.0


def _profile_text(value: str) -> str:
    if len(value) <= PROFILE_TEXT_LIMIT:
        return value
    return f"{value[:PROFILE_TEXT_LIMIT - 3]}..."


def _profile_value(value: object) -> object:
    if isinstance(value, np.generic):
        value = value.item()

    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        missing = False
    if isinstance(missing, (bool, np.bool_)) and missing:
        return None

    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        return "Infinity" if value > 0 else "-Infinity"
    if isinstance(value, str):
        return _profile_text(value)
    if isinstance(value, bytes):
        return _profile_text(value.decode("utf-8", errors="replace"))
    if hasattr(value, "isoformat"):
        return _profile_text(value.isoformat())
    return _profile_text(str(value))


def _profile_key(value: object) -> tuple[str, object]:
    if isinstance(value, np.generic):
        value = value.item()
    if _profile_is_missing(value):
        return "missing", ""
    try:
        hash(value)
        return "value", value
    except TypeError:
        try:
            key = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            key = repr(value)
    return type(value).__name__, key


def _profile_is_missing(value: object) -> bool:
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return isinstance(missing, (bool, np.bool_)) and bool(missing)


def _profile_category_counts(series: pd.Series) -> list[tuple[object, int]]:
    counts: dict[tuple[str, object], list[object]] = {}
    for value in series:
        if _profile_is_missing(value):
            continue
        key = _profile_key(value)
        if key not in counts:
            counts[key] = [value, 0]
        counts[key][1] += 1
    return [(value, int(count)) for value, count in counts.values()]


def _profile_numeric_metrics(series: pd.Series) -> dict[str, object]:
    values = series.dropna()
    numeric_values = pd.to_numeric(values, errors="coerce")
    numeric_array = numeric_values.to_numpy(dtype=float, na_value=np.nan)
    finite_mask = np.isfinite(numeric_array)
    finite_values = numeric_values.iloc[np.flatnonzero(finite_mask)]
    non_finite_count = len(values) - len(finite_values)

    if finite_values.empty:
        return {
            "min": None,
            "max": None,
            "mean": None,
            "median": None,
            "std": None,
            "outlier_count": 0,
            "non_finite_count": int(non_finite_count),
        }

    mean = finite_values.mean()
    std = finite_values.std(ddof=1)
    if pd.isna(std) or not np.isfinite(float(std)) or std == 0:
        outlier_count = 0
    else:
        outlier_count = int(
            (((finite_values - mean).abs() / std) > PROFILE_OUTLIER_THRESHOLD).sum()
        )

    def finite_stat(value: object) -> object:
        if pd.isna(value):
            return None
        if isinstance(value, (int, np.integer)):
            return int(value)
        value = float(value)
        return value if math.isfinite(value) else None

    return {
        "min": finite_stat(finite_values.min()),
        "max": finite_stat(finite_values.max()),
        "mean": finite_stat(mean),
        "median": finite_stat(finite_values.median()),
        "std": finite_stat(std),
        "outlier_count": outlier_count,
        "non_finite_count": int(non_finite_count),
    }


class DataFrameAnalyzer:

    @dataclass(frozen=True)
    class FeatureSelectionParams:
        metrics: pd.Series
        levels: dict[str, tuple[float, float]]
        name: str
        task: str
        plot_func: Callable[..., Axes]
        plot_feature_wise: bool = True

    def __init__(self, data: pd.DataFrame) -> None:
        self._data = data
        self._report = None
        self._include_visualizations = True

    def __validate_target(self, col: str) -> pd.Series:
        if col not in self._data:
            raise ColumnNotFound([col], list(self._data.columns))
        series = self._data[col]
        missing = series.isna().sum()
        if missing:
            pct = round(missing / len(series) * 100, 2)
            self._report.add_text(
                f"* Target column '{col}' has {missing} missing values ({pct}% of all):\n"
                f"    - if missing values share is not too significant - "
                f"consider removal or using median/mode/mean value for imputation.\n"
                f"    - else - consider special methods of imputation "
                f"(Forward Fill, Backward Fill, using exact value or based on other columns)."
            )
        else:
            self._report.add_text(f"* Target column '{col}' has no missing values.")
        return series

    def __feature_data(self, target: str | None) -> pd.DataFrame:
        if target is not None and target in self._data.columns:
            return self._data.drop(columns=[target])
        return self._data

    def __select_features(self, params: FeatureSelectionParams, target: str | None) -> None:
        self._report.add_heading("Feature Selection Recommendations:")
        significant_features = 0
        for label, (low, high) in params.levels.items():
            group = params.metrics[(params.metrics.abs() >= low) & (params.metrics.abs() < high)]
            if group.empty:
                self._report.add_text(f"* No {label} meaningful features found based on {params.name}.")
                continue
            significant_features += len(group)
            self._report.add_text(f"* {len(group)} {label} meaningful features were found. Consider using them in {params.task}:")
            # Visual summary
            if 3 <= len(group) <= 7 and self._include_visualizations:
                self._report.add_plot(
                    lambda ax: sns.heatmap(pd.DataFrame(group).T, annot=True, square=True, cbar=False,
                                          vmin=low, vmax=high, cmap='coolwarm', linewidth=.5, ax=ax),
                    title=params.name.title()
                )
            else:
                self._report.add_series(group)
            # Pairwise plots
            if self._include_visualizations:
                if params.plot_feature_wise:
                    plotters = [lambda ax, f=feat: params.plot_func(ax, f) for feat in group.index]
                    self._report.add_subplots(plotters, suptitle=f"Dependency between '{target}' and {label} meaningful features")
                else:
                    self._report.add_plot(lambda ax: params.plot_func(ax, group.index),
                                          title=f"{label.title()} meaningful features chart")
        # Note on rest
        rest = params.metrics[params.metrics.abs() < min(l[0] for l in params.levels.values())]
        if significant_features == 0:
            if target is None:
                self._report.add_text("* No meaningful clustering features were identified.")
            else:
                self._report.add_text(
                    f"* None of the features show significant relationship with target '{target}'.\n"
                    f"- You might want to collect more informative features, engineer new ones, or reassess data quality."
                )
        elif not rest.empty:
            self._report.add_text("* Remaining features have low relevance.")

    def __regression_recs(self, target: str) -> FeatureSelectionParams | None:
        y = self.__validate_target(target)
        if pd.api.types.is_numeric_dtype(y) and not pd.api.types.is_bool_dtype(y):
            self._report.add_text(f"* Target column '{target}' is numeric ({y.dtype}).")
        else:
            self._report.add_text(f"* Target column '{target}' is not numeric.\n"
                                  f"* No further reporting can be performed. Consider encoding or converting it.")
            return

        if self._include_visualizations:
            self._report.add_subplots([
                lambda ax: sns.boxplot(x=y, ax=ax, color=self._report.colors[0]),
                lambda ax: sns.histplot(y, kde=True, ax=ax, color=self._report.colors[0]).lines[0].set_color('crimson')
            ], suptitle=f"'{target}' values distribution")
        # Outliers
        q1, q3 = y.quantile([0.25, 0.75])
        iqr = q3 - q1
        out = ((y < q1 - 1.5 * iqr) | (y > q3 + 1.5 * iqr)).sum()
        if out:
            self._report.add_text(f"* {out} potential outliers detected in '{target}'.\n"
                                 f"* Consider handling them or leave these values as-is if they are important.\n")
        else:
            self._report.add_text("* No potential outliers were detected in target column, which is perfect for building a "
                                 "stable predictive model and indicates good data quality!\n")
        self._report.add_text(f"* If the distribution of '{target}' is not normal (look at the chart above), consider "
                             f"applying transformations such as log or Box-Cox to make the data more suitable for reporting.\n"
                             f"A transformation can sometimes help stabilize variance and improve the model's performance.")
        # Correlation

        def plot_corr(ax: Axes, feature: str) -> Axes:
            sns.regplot(x=y, y=self._data[feature], line_kws={"color": "orange"},
                        color=self._report.colors[0], ax=ax)

        return self.FeatureSelectionParams(
            metrics=self._data.corr(numeric_only=True)[target],
            levels={'highly': (0.7, 1.0), 'moderately': (0.5, 0.7), 'low': (0.3, 0.5)},
            name='correlation',
            task='regression',
            plot_func=plot_corr
        )

    def __classification_recs(self, target: str) -> FeatureSelectionParams | None:
        y = self.__validate_target(target)
        unique_count = y.nunique(dropna=True)
        is_low_cardinality = 2 <= unique_count <= 10
        if (
            pd.api.types.is_bool_dtype(y)
            or y.dtype == 'category'
            or (y.dtype == 'object' and unique_count <= 10)
            or (pd.api.types.is_numeric_dtype(y) and is_low_cardinality)
        ):
            self._report.add_text(f"* Target column '{target}' seems to be discrete ({y.dtype}).")
            y = y.astype('category')
        else:
            self._report.add_text(
                f"* Target column '{target}' has {unique_count} unique values and is not recognized as a "
                "discrete class target.\n"
                "- Classification analysis requires a boolean/category target or a numeric/text target "
                "with 2 to 10 unique values."
            )
            return

        if self._include_visualizations:
            self._report.add_plot(lambda ax: sns.countplot(x=y, hue=y, legend=False, ax=ax,
                                  palette=sns.color_palette(self._report.colors, n_colors=y.nunique())),
                                  title=f"'{target}' class distribution")
        # Class balance
        counts = y.value_counts(normalize=True)
        min_class, max_class = counts.min(), counts.max()
        if max_class / min_class > 3:
            self._report.add_text(
                f"* Target column is imbalanced:\n"
                f"    - the most frequent class appears {round(max_class / min_class, 2)}x more often than the least frequent.\n"
                f"    - consider using techniques like oversampling (SMOTE), undersampling, or class weighting in your model.")
        else:
            self._report.add_text("* Target column has a balanced distribution of classes.")
        # Rare categories
        rare_categories = counts[counts < 0.01]
        if not rare_categories.empty:
            self._report.add_text("* Some target classes are very rare (<1% of total data):")
            self._report.add_series(rare_categories)
            self._report.add_text("* Consider:\n"
                                 "    - grouping rare classes into an 'Other' category (if appropriate)\n"
                                 "    - collecting more data\n"
                                 "    - using stratified sampling during training.")
        # Mutual info

        def plot_mi(ax: Axes, feature: str) -> Axes:
            sns.boxplot(x=self._data[feature], y=y, hue=y, ax=ax, legend=False,
                        palette=sns.color_palette(self._report.colors, n_colors=y.nunique()))

        nums = self._data.select_dtypes('number')
        if nums.shape[1] == 0:
            return

        valid_idx = pd.concat([nums, y], axis=1).dropna().index

        return self.FeatureSelectionParams(
            metrics=pd.Series(mutual_info_classif(nums.loc[valid_idx], y.loc[valid_idx], random_state=42), index=nums.columns, name=target),
            levels={'highly': (0.1, 1.0), 'moderately': (0.05, 0.1), 'low': (0.01, 0.05)},
            name='mutual information',
            task='classification',
            plot_func=plot_mi
        )

    def __clustering_recs(self) -> FeatureSelectionParams | None:
        n = len(self._data)
        if n < 100:
            self._report.add_text(f"* Small data ({n} rows): clustering may be unreliable.")
        else:
            self._report.add_text(
                f"* Considering your dataset size ({len(self._data)} rows), expected number of clusters should not be"
                f" more than {n // 10}.\n    - Otherwise, clustering algorithms would have low performance.")
        feature_data = self._data
        nums = feature_data.select_dtypes('number').dropna()
        if nums.shape[1] > 3:
            self._report.add_text(
                f"\n* The dataset consists of {nums.shape[1]} numeric columns:\n    - To facilitate clustering "
                f"and improve visualization, dimensionality reduction techniques like PCA or t-SNE should be applied."
            )
        if nums.shape[1] == 0:
            return
        # Weighted PCA score
        pca = PCA(random_state=42)
        pca.fit_transform(nums)
        weighted_pca = abs(pca.components_).T.dot(pca.explained_variance_ratio_)
        imp = pd.Series(weighted_pca, index=nums.columns, name='weighted PCA score').sort_values(ascending=False)
        self._report.add_text(
            "\n* In the next section, looking at the feature distribution chart, consider preprocessing decisions:\n"
            "    1) whether scaling should be applied, as most clustering algorithms are distance-based;\n"
            "        - actually, scaling can result in a completely different set of important features.\n"
            "    2) whether outliers should be handled properly, as they can significantly impact the results;\n"
            "        - this operation can also significantly impact the feature importance.")
        return self.FeatureSelectionParams(
            metrics=imp,
            levels={'highly': (0.01 * imp.sum(), imp.sum() + sys.float_info.epsilon)},
            name='weighted PCA score',
            task='clustering',
            plot_func=lambda ax, features: sns.boxplot(feature_data[features], orient='h', ax=ax,
                palette=sns.color_palette(self._report.colors, n_colors=len(features))),
            plot_feature_wise=False
        )

    def __feature_engineering(self, target: str | None) -> None:
        self._report.add_heading("Feature Engineering Recommendations:")
        feature_data = self.__feature_data(target)
        dtypes = feature_data.dtypes
        recs_given = False

        strategies = {
            'bool': "Encode boolean features as 0/1 if needed:",
            'int': "Bin or treat small-cardinality integer features (having few unique values) as categorical:",
            'float': "Transform highly skewed (|skewness| > 1) float features (log, sqrt, Box-Cox):",
            'datetime64[ns]': "Extract useful date parts (year, month, day, weekday etc) from datetime features:",
            'category': "Encode category features using One-Hot, Target, Frequency or Ordinal Encoding methods."
                        "Group rare categories to avoid sparsity:",
            'object': "Convert string features to categorical ones, apply text transformations or drop:"
        }
        for dt, msg in strategies.items():
            cols = dtypes[dtypes == dt].index.tolist()
            if not cols:
                continue
            if dt == 'int':
                cols = [c for c in cols if (feature_data[c].nunique() <= 20)]
            if dt == 'float':
                cols = [c for c in cols if abs(feature_data[c].skew()) > 1]
            if cols:
                recs_given = True
                self._report.add_text(f"* {msg}")
                self._report.add_series(cols)

        if not recs_given:
            self._report.add_text("* All the features seem to be prepared for further analysis.")

    def _basic_stats(self) -> None:
        df = self._data
        self._report.add_heading("Overall dataset summary:")

        # Basic counts
        missing_cells = df.isna().sum().sum()
        counts = {
            'rows': len(df),
            'columns': len(df.columns),
            'numeric': df.select_dtypes('number').shape[1],
            'categorical': df.select_dtypes('category').shape[1],
            'boolean': df.select_dtypes('bool').shape[1],
            'datetime': df.select_dtypes('datetime').shape[1],
            'string': df.select_dtypes('object').shape[1],
            'duplicates': int(df.duplicated().sum()),
            'missing_pct': round(missing_cells / df.size * 100, 2) if df.size else 0,
        }
        summary = f"* Dataset contains {counts['rows']} rows, {counts['columns']} columns\n" \
                  f"({counts['numeric']} numeric, {counts['categorical']} categorical, {counts['boolean']} boolean, " \
                  f"{counts['datetime']} datetime, {counts['string']} string).\n" \
                  f"* Duplicated rows: {counts['duplicates']} " \
                  f"({counts['duplicates'] / len(df) * 100 if len(df) else 0:.2f}%).\n" \
                  f"* Missing values: {counts['missing_pct']}% ."
        self._report.add_text(summary)

        # Data types series
        self._report.add_series(self._data.dtypes, title="Column Types:")

        # Missing value plot
        if missing_cells > 0 and self._include_visualizations:
            missing_df = pd.DataFrame({
                'Missing': df.isna().sum(),
                'Non-missing': df.notna().sum()
            })
            self._report.add_plot(
                lambda ax: missing_df.plot(kind='barh', stacked=True, title="Missing values by column",
                                           xlabel="Count", ax=ax, color=self._report.colors[:2])
            )

        # Descriptive statistics
        numeric_columns = df.select_dtypes(include=['number', 'datetime'])
        if len(df) == 0 or len(df.columns) == 0:
            self._report.add_text("No values are available for descriptive statistics.")
            return
        if not numeric_columns.empty:
            self._report.add_dataframe(numeric_columns.describe(), title="Numeric and Datetime Stats:")
        category_columns = df.select_dtypes(include=['object', 'category', 'bool'])
        if not category_columns.empty:
            self._report.add_dataframe(category_columns.describe(), title="Non-numeric Stats:")

    def _task_based_recs(self, analysis_task: AnalysisTask, target_column: str | None) -> None:
        TASK_RECOMMENDERS: dict[str, Callable[..., None]] = {
            AnalysisTask.REGRESSION: self.__regression_recs,
            AnalysisTask.CLASSIFICATION: self.__classification_recs,
            AnalysisTask.CLUSTERIZATION: self.__clustering_recs
        }
        clustering = analysis_task == AnalysisTask.CLUSTERIZATION
        heading = f"{analysis_task.title()} Recommendations"
        if target_column is not None and not clustering:
            heading += f" for '{target_column}'"
        self._report.add_heading(heading)
        selection_params = TASK_RECOMMENDERS[analysis_task]() if clustering else TASK_RECOMMENDERS[analysis_task](target_column)
        if selection_params:
            self.__select_features(selection_params, target_column)
            self.__feature_engineering(target_column)
        self._report.add_text(f"\n|====<   {analysis_task.title()} preparation completed !   >====|", monospaced=True, style="B")

    def generate_report(self, params: AnalysisParams) -> DataFrameReport:
        self._report = DataFrameReport(dpi=params.dpi, theme=params.theme, show_time=params.show_time)
        self._include_visualizations = params.include_visualizations
        if params.include_basic_stats:
            self._basic_stats()
        if params.analysis_task is not None:
            self._task_based_recs(params.analysis_task, params.target_col)
        return self._report

    @staticmethod
    def get_metadata(data: pd.DataFrame) -> MetadataResponse:
        return MetadataResponse(
            num_rows=len(data),
            num_columns=len(data.columns),
            columns=data.dtypes.astype(str).to_dict()
        )

    @staticmethod
    def get_dataset_profile(data: pd.DataFrame) -> dict[str, object]:
        """Return a bounded, deterministic profile without changing the table."""
        row_count, column_count = data.shape
        try:
            duplicate_count = int(data.duplicated(keep="first").sum())
        except TypeError:
            seen_rows = set()
            duplicate_count = 0
            for row in data.itertuples(index=False, name=None):
                key = tuple(_profile_key(value) for value in row)
                if key in seen_rows:
                    duplicate_count += 1
                else:
                    seen_rows.add(key)

        row_preview = [
            [_profile_value(value) for value in row]
            for row in data.head(PROFILE_ROW_LIMIT).itertuples(index=False, name=None)
        ]
        columns = []

        for index, name in enumerate(data.columns):
            series = data.iloc[:, index]
            missing_count = int(series.isna().sum())
            values = series[~series.isna()]
            numeric = (
                pd.api.types.is_numeric_dtype(series.dtype)
                and not pd.api.types.is_bool_dtype(series.dtype)
                and not pd.api.types.is_complex_dtype(series.dtype)
            )
            categorical = not numeric and not pd.api.types.is_datetime64_any_dtype(series.dtype)

            if categorical:
                category_counts = _profile_category_counts(values)
                unique_count = len(category_counts)
                ordered_counts = sorted(
                    enumerate(category_counts),
                    key=lambda item: (-item[1][1], item[0]),
                )
                top_categories = [
                    {
                        "value": _profile_value(value),
                        "count": count,
                        "frequency": count / len(values),
                    }
                    for _, (value, count) in ordered_counts[:PROFILE_VALUE_LIMIT]
                ]

                frequencies = [count / len(values) for _, count in category_counts]
                rare_threshold = (
                    float(pd.Series(frequencies, dtype="float64").quantile(PROFILE_RARE_QUANTILE))
                    if frequencies else None
                )
                rare_categories = [
                    (position, value, count)
                    for position, (value, count) in enumerate(category_counts)
                    if count / len(values) <= rare_threshold
                ] if rare_threshold is not None else []
                rare_categories.sort(key=lambda item: (item[2] / len(values), item[0]))
                metrics = {
                    "missing_count": missing_count,
                    "missing_ratio": missing_count / row_count if row_count else 0.0,
                    "unique_count": unique_count,
                    "top_categories": top_categories,
                    "rare_category_threshold": rare_threshold,
                    "rare_category_count": len(rare_categories),
                    "rare_category_examples": [
                        {
                            "value": _profile_value(value),
                            "count": count,
                            "frequency": count / len(values),
                        }
                        for _, value, count in rare_categories[:PROFILE_VALUE_LIMIT]
                    ],
                }
                samples = [
                    _profile_value(value)
                    for value, _ in category_counts[:PROFILE_VALUE_LIMIT]
                ]
            else:
                unique_count = int(values.nunique(dropna=True))
                samples = []
                sample_keys = set()
                for value in values:
                    key = _profile_key(value)
                    if key not in sample_keys:
                        sample_keys.add(key)
                        samples.append(_profile_value(value))
                        if len(samples) == PROFILE_VALUE_LIMIT:
                            break
                metrics = {
                    "missing_count": missing_count,
                    "missing_ratio": missing_count / row_count if row_count else 0.0,
                    "unique_count": unique_count,
                }
                if numeric:
                    metrics.update(_profile_numeric_metrics(series))

            columns.append({
                "index": index,
                "name": str(name),
                "dtype": str(series.dtype),
                "M_j": metrics,
                "S_j": samples,
            })

        return {
            "G_D": {
                "n": row_count,
                "m": column_count,
                "n_dup": duplicate_count,
                "r_dup": duplicate_count / row_count if row_count else 0.0,
                "R_head": {
                    "columns": [str(name) for name in data.columns],
                    "rows": row_preview,
                },
            },
            "columns": columns,
        }
