import json
from functools import partial
from io import BytesIO, StringIO
from pathlib import Path
from typing import Annotated

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import Json

from services import DataFrameAnalyzer, DataFrameLoader, DataFramePreprocessor
from llm_service import LLMServiceError, get_response
from schemas import (AIPlan, AIPlanningRequest, AnalysisParams, AnalysisTask,
                     ExportFormat, ExportParams, LoadingParams, PreprocessingParams,
                     PreprocessingResponse, UploadResponse)
from storage import Storage

router = APIRouter()

MAX_FILE_SIZE_MB = 100                                  # Post-parse uploaded-file limit, not a whole-request limit
DATASET_TOKEN_HEADER = "X-Dataset-Token"               # Request header used to pass dataset access tokens
PDF_MEDIA_TYPE = "application/pdf"
EXPORT_FORMATS = {
    ExportFormat.CSV: ("text/csv", "csv", pd.DataFrame.to_csv),
    ExportFormat.TSV: ("text/tab-separated-values", "tsv", partial(pd.DataFrame.to_csv, sep="\t")),
    ExportFormat.JSON: ("application/json", "json", pd.DataFrame.to_json),
    ExportFormat.JSONL: (
        "application/x-ndjson", "jsonl",
        partial(pd.DataFrame.to_json, orient="records", lines=True, force_ascii=False),
    ),
    ExportFormat.NDJSON: (
        "application/x-ndjson", "ndjson",
        partial(pd.DataFrame.to_json, orient="records", lines=True, force_ascii=False),
    ),
    ExportFormat.EXCEL: (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx", pd.DataFrame.to_excel,
    ),
    ExportFormat.PICKLE: ("application/octet-stream", "pkl", pd.DataFrame.to_pickle),
}


def get_storage(request: Request) -> Storage:
    return request.app.state.storage


DatasetStorage = Annotated[Storage, Depends(get_storage)]
DatasetToken = Annotated[str, Header(alias=DATASET_TOKEN_HEADER, min_length=1)]


def check_upload(file: UploadFile) -> None:
    if not file.filename:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A file with a filename is required.")
    if file.size is not None and file.size > MAX_FILE_SIZE_MB * 1024 * 1024:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Uploaded file exceeds the configured limit.")


@router.post("/datasets", response_model=UploadResponse)
def upload_dataset(
    storage: DatasetStorage,
    file: Annotated[UploadFile, File(description="CSV, TSV, XLS/XLSX, JSON, JSONL/NDJSON, or SQLite")],
    options: Annotated[Json[LoadingParams] | None, Form(description="JSON-encoded loading options")] = None,
) -> UploadResponse:
    check_upload(file)
    data = DataFrameLoader(file, options or LoadingParams()).load_data()
    dataset_id, access_key = storage.save_dataset(data)
    return UploadResponse(
        message="File uploaded successfully!", dataset_id=dataset_id, access_key=access_key,
        metadata=DataFrameAnalyzer.get_metadata(data)
    )


@router.delete("/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(dataset_id: str, access_key: DatasetToken, storage: DatasetStorage) -> Response:
    storage.delete_dataset(dataset_id, access_key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/datasets/{dataset_id}/preprocess", response_model=PreprocessingResponse, response_model_exclude_none=True)
def preprocess_dataset(
    dataset_id: str, access_key: DatasetToken, storage: DatasetStorage, params: PreprocessingParams,
) -> PreprocessingResponse:
    data = storage.get_dataset(dataset_id, access_key)
    target_col = params.target_col
    if target_col is not None and target_col not in data.columns:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Target column '{target_col}' was not found.")
    for step in params.steps:
        if target_col is not None:
            if step.operation in {"drop_columns", "set_index", "select_columns", "scale_numeric"}:
                columns = step.columns
                if columns == "*":
                    selected_columns = list(data.columns)
                elif columns is None:
                    selected_columns = list(data.select_dtypes(include="number").columns)
                elif isinstance(columns, str):
                    selected_columns = [columns]
                else:
                    selected_columns = columns

                target_would_be_removed = (
                    step.operation in {"drop_columns", "set_index", "scale_numeric"}
                    and target_col in selected_columns
                )
                target_would_be_omitted = (
                    step.operation == "select_columns"
                    and target_col not in selected_columns
                )
                if target_would_be_removed or target_would_be_omitted:
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "The preprocessing plan cannot drop, index, or numerically scale the target column.",
                    )

        data = DataFramePreprocessor(data).preprocess(PreprocessingParams(steps=[step]))
        if target_col is not None and step.operation == "rename_columns":
            target_col = step.mapping.get(target_col, target_col)
        if target_col is not None and target_col not in data.columns:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "The preprocessing plan cannot drop, index, or numerically scale the target column.",
            )

    new_id, new_key = storage.save_dataset(data, access_key)
    return PreprocessingResponse(
        message="Dataset preprocessed successfully!", dataset_id=dataset_id,
        metadata=DataFrameAnalyzer.get_metadata(data),
        new_dataset_id=new_id,
        new_dataset_access_key=new_key,
        target_col=target_col,
    )


@router.post(
    "/datasets/{dataset_id}/plan",
    response_model=AIPlan,
    response_model_exclude_unset=True,
)
async def plan_preprocessing(
    dataset_id: str,
    access_key: DatasetToken,
    storage: DatasetStorage,
    body: AIPlanningRequest,
) -> AIPlan:
    source = storage.get_dataset(dataset_id, access_key)
    current_target = body.current_plan.target_col
    if body.current_plan.analysis_task == AnalysisTask.CLUSTERIZATION:
        current_target = None
    if current_target is not None and current_target not in source.columns:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Target column '{current_target}' was not found.",
        )

    current_plan = body.current_plan.model_dump(mode="json", exclude_unset=True)
    current_plan["target_col"] = current_target
    context = {
        "request": body.request,
        "dataset_profile": DataFrameAnalyzer.get_dataset_profile(source),
        "current_plan": current_plan,
    }

    prompt = (Path(__file__).parent / "prompts" / "preprocessing.md").read_text(encoding="utf-8")
    messages = [message.model_dump() for message in body.history]
    messages.append({"role": "user", "content": json.dumps(context, ensure_ascii=False)})

    try:
        plan = await get_response(prompt, messages, response_schema=AIPlan)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"LLM configuration is invalid: {error}",
        ) from error
    except LLMServiceError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"LLM request failed: {error}") from error

    if plan.analysis_task == AnalysisTask.CLUSTERIZATION:
        plan.target_col = None
    elif plan.target_col is not None and plan.target_col not in source.columns:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"LLM selected target column '{plan.target_col}', which is not present in the source dataset.",
        )

    return plan


@router.get("/datasets/{dataset_id}/download", response_class=Response)
def download_dataset(
    dataset_id: str, access_key: DatasetToken, storage: DatasetStorage, params: Annotated[ExportParams, Query()],
) -> Response:
    data = storage.get_dataset(dataset_id, access_key)
    media_type, extension, write = EXPORT_FORMATS[params.format]
    with StringIO() if params.format in {
        ExportFormat.CSV, ExportFormat.TSV, ExportFormat.JSON, ExportFormat.JSONL, ExportFormat.NDJSON,
    } else BytesIO() as buffer:
        write(data, buffer)
        content = buffer.getvalue()
    return Response(content, media_type=media_type,
                    headers={"Content-Disposition": f"inline; filename={dataset_id}.{extension}",
                             "Cache-Control": "no-cache"})


@router.get(
    "/datasets/{dataset_id}/report", response_class=Response,
    responses={status.HTTP_200_OK: {"content": {PDF_MEDIA_TYPE: {}}}},
)
def report_dataset(
    dataset_id: str, access_key: DatasetToken, storage: DatasetStorage, params: Annotated[AnalysisParams, Query()],
) -> Response:
    data = storage.get_dataset(dataset_id, access_key)
    if params.analysis_task in (AnalysisTask.REGRESSION, AnalysisTask.CLASSIFICATION) and params.target_col is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "target_col is required for regression and classification reports.",
        )
    if params.analysis_task == AnalysisTask.CLUSTERIZATION:
        params = params.model_copy(update={"target_col": None})
    content = DataFrameAnalyzer(data).generate_report(params).to_bytes().getvalue()
    return Response(content, media_type=PDF_MEDIA_TYPE,
                    headers={"Content-Disposition": "inline; filename=report.pdf", "Cache-Control": "no-cache"})
