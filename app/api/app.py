"""Application factory. Local only: run with `uvicorn app.main:app --host 127.0.0.1`.
There is no login, so never expose this publicly."""
import os

from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.routes import router
from app.config import ROOT, get_config
from app.data.benchmarks import import_benchmark_dir
from app.data.errors import DataLoadError
from app.data.mapping import load_nifty500
from app.data.service import Fetchers
from app.llm.chat import RateLimiter
from app.llm.client import build_llm_from_env
from app.db.session import get_engine, init_db, make_session_factory


def create_app(database_url: str | None = None, fetchers: Fetchers | None = None,
               offline: bool | None = None, load_reference_data: bool = True,
               amfi_cache_file: str | None = None, llm="env") -> FastAPI:
    engine = get_engine(database_url)
    init_db(engine)
    app = FastAPI(title="Portfolio Intelligence Engine", version="0.1.0")
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.fetchers = fetchers or Fetchers()
    app.state.offline = (os.getenv("PORTFOLIO_OFFLINE") == "1") if offline is None else offline
    app.state.n500 = None
    rl = get_config()["llm"]["rate_limit"]
    app.state.limiter = RateLimiter(rl["max_calls"], rl["per_seconds"])
    app.state.llm = build_llm_from_env() if llm == "env" else llm     # None -> template answers only
    app.state.amfi_cache_file = amfi_cache_file   # None -> config path (data/cache/NAVAll.txt)
    if load_reference_data:
        md = get_config()["market_data"]
        n500_path = ROOT / md["nifty500_csv"]
        if n500_path.exists():
            try:
                app.state.n500 = load_nifty500(n500_path)
            except DataLoadError:
                pass   # sectors fall back to "Unclassified"
        with app.state.session_factory() as session:
            import_benchmark_dir(session, ROOT / md["benchmark_dir"])
    register_error_handlers(app)
    app.include_router(router)

    @app.get("/", include_in_schema=False)
    def root():
        return {"service": "Portfolio Intelligence Engine", "docs": "/docs", "api": "/v1"}
    return app
