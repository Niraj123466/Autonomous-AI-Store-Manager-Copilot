"""Root API router aggregating v1 endpoints."""

from fastapi import APIRouter

from app.api.v1.activities import router as activities_router
from app.api.v1.admin_users import router as admin_users_router
from app.api.v1.audit_logs import router as audit_logs_router
from app.api.v1.auth import router as auth_router
from app.api.v1.copilot import router as copilot_router
from app.api.v1.executions import router as executions_router
from app.api.v1.mcp import router as mcp_router
from app.api.v1.memory import router as memory_router
from app.api.v1.monitoring import router as monitoring_router
from app.api.v1.simulated.erp import router as sim_erp_router
from app.api.v1.simulated.hr import router as sim_hr_router
from app.api.v1.simulated.pos import router as sim_pos_router
from app.api.v1.simulated.simulation import router as sim_simulation_router
from app.api.v1.simulated.task_desk import router as sim_task_desk_router
from app.api.v1.simulated.wms import router as sim_wms_router
from app.api.v1.stores import router as stores_router
from app.api.v1.users import router as users_router
from app.api.v1.workflows import router as workflows_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(admin_users_router)
api_router.include_router(stores_router)
api_router.include_router(users_router)
api_router.include_router(audit_logs_router)
api_router.include_router(sim_pos_router)
api_router.include_router(sim_erp_router)
api_router.include_router(sim_wms_router)
api_router.include_router(sim_hr_router)
api_router.include_router(sim_task_desk_router)
api_router.include_router(sim_simulation_router)
api_router.include_router(mcp_router)
api_router.include_router(memory_router)
api_router.include_router(copilot_router)
api_router.include_router(monitoring_router)
api_router.include_router(executions_router)
api_router.include_router(workflows_router)
api_router.include_router(activities_router)
