import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api import router
from errors import ServiceError
from storage import Storage


app = FastAPI(title="Automated Data Analysis API")
app.state.storage = Storage()
app.include_router(router)

frontend = Path(__file__).parent / "frontend"
app.mount("/assets", StaticFiles(directory=frontend), name="frontend-assets")


@app.get("/", include_in_schema=False)
def frontend_page():
    return FileResponse(frontend / "index.html")


@app.exception_handler(ServiceError)
def service_error(_request: Request, error: ServiceError):
    return JSONResponse(status_code=error.status_code, content={"detail": error.detail})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("APP_PORT", "5000")))
