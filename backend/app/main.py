# from app.api.ml_maneuver_ranker import router as ml_maneuver_ranker_router
from fastapi import FastAPI

from app.api.objects import router as objects_router
from app.api.conjunctions import router as conjunctions_router    
from app.api.maneuvers import router as maneuvers_router
from app.api.coordination import router as coordination_router

from app.api.coordination_analysis import router as coordination_analysis_router
from app.api.orbit_viewer import router as orbit_viewer_router

from app.api.demo_events import router as demo_events_router
from app.api.simulation_reruns import router as simulation_reruns_router

from app.api.traffic_overview import router as traffic_overview_router

from app.api.secondary_screening import router as secondary_screening_router

from app.api.adaptive_secondary_screening import router as adaptive_secondary_router
from app.api.multi_source_assessment import router as multi_source_router






app = FastAPI(
    title="ORBITGUARD API",
    version="0.1.0",
    description="Backend API for autonomous space traffic management."
)


app.include_router(objects_router)
app.include_router(conjunctions_router)
app.include_router(maneuvers_router)
app.include_router(coordination_router)

app.include_router(coordination_analysis_router)

app.include_router(orbit_viewer_router)

app.include_router(demo_events_router)
app.include_router(simulation_reruns_router)

app.include_router(traffic_overview_router)

app.include_router(secondary_screening_router)

app.include_router(adaptive_secondary_router)
app.include_router(multi_source_router)







@app.get("/")
def root():
    return {
        "system": "ORBITGUARD",
        "status": "online",
        "version": "0.1.0"
    }


@app.get("/health")
def health():
    return {
        "status": "healthy"
    }

# Step 43: cached real GP catalogue, separate from synthetic event analysis.
from app.api.real_gp_catalog import router as real_gp_router
app.include_router(real_gp_router)

from app.api.real_sgp4_screening import router as real_sgp4_router

app.include_router(real_sgp4_router)

# app.include_router(ml_maneuver_ranker_router)

# Checkpoint 5G: Research collision probability API.
from app.api.cdm_research import router as cdm_research_router
app.include_router(cdm_research_router)

# Research GP update-consistency monitoring, separate from risk decisions.
from app.api.gp_temporal_consistency import router as gp_temporal_consistency_router
app.include_router(gp_temporal_consistency_router)

# Covariance sensitivity research extension v1
from app.api.cdm_covariance_sensitivity import router as covariance_sensitivity_router
app.include_router(covariance_sensitivity_router)

# Synthetic multi-source decision-support research v1
from app.api.multi_source_decision_support import router as multi_source_decision_support_router
app.include_router(multi_source_decision_support_router)

# OrbitGuard synthetic automatic proposal API (read-only).
from app.api.automatic_maneuver_proposals import router as automatic_proposal_router
app.include_router(automatic_proposal_router)
