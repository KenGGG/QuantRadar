from fastapi import APIRouter
from ..api_models import StrategyInput


def build_router(store):
    router = APIRouter(prefix="/api/v2")
    @router.get("/strategies")
    def strategies(include_archived:bool=False):return store.strategies(include_archived)
    @router.post("/strategies")
    def create_strategy(body:StrategyInput):return store.save_strategy(body.name,body.source)
    @router.get("/strategies/{strategy_id}")
    def strategy(strategy_id:str):return store.strategy(strategy_id)
    @router.put("/strategies/{strategy_id}")
    def save(strategy_id:str,body:StrategyInput):return store.save_strategy(body.name,body.source,strategy_id)
    @router.delete("/strategies/{strategy_id}")
    def archive(strategy_id:str):return store.archive_strategy(strategy_id)
    @router.post("/strategies/{strategy_id}/restore")
    def restore(strategy_id:str):return store.archive_strategy(strategy_id,False)
    @router.post("/strategies/{strategy_id}/copy")
    def copy(strategy_id:str):
        old=store.strategy(strategy_id)
        return store.save_strategy(old["name"]+" copy",old["source"])
    @router.get("/strategies/{strategy_id}/revisions")
    def revisions(strategy_id:str):
        store.strategy(strategy_id)
        with store.connection() as db:return [dict(r) for r in db.execute("SELECT * FROM revisions WHERE strategy_id=? ORDER BY revision DESC",(strategy_id,))]
    @router.get("/revisions/{revision_id}")
    def revision(revision_id:str):return store.revision(revision_id)
    return router
