"""Validation, lookup and reference-data endpoints (M2 §7). No persistence."""
from fastapi import APIRouter, Depends

from app.dependencies import get_current_firm_id
from app.onboarding import reference_data as ref
from app.onboarding.lookup import get_lookup_provider
from app.onboarding.validators import normalize_id, validate_gstin, validate_pan
from app.schemas.onboarding import (
    ConstitutionOut,
    GstinValidateRequest,
    GstinValidateResponse,
    GstStateOut,
    LookupRequest,
    PanValidateRequest,
    PanValidateResponse,
)

# identity headers are required on every call (contract §6)
router = APIRouter(dependencies=[Depends(get_current_firm_id)])  # mounted at /onboarding
reference_router = APIRouter(dependencies=[Depends(get_current_firm_id)])  # mounted at /reference


def _problems(items):
    return [p.as_dict() for p in items]


@router.post("/pan/validate", response_model=PanValidateResponse)
async def validate_pan_endpoint(body: PanValidateRequest):
    res = validate_pan(body.pan, body.constitution)
    return PanValidateResponse(
        valid=res.valid, normalized=res.normalized, holder_type=res.derived.get("holder_type"),
        allowed_constitutions=res.derived.get("allowed_constitutions", []),
        errors=_problems(res.errors), warnings=_problems(res.warnings),
    )


@router.post("/gstin/validate", response_model=GstinValidateResponse)
async def validate_gstin_endpoint(body: GstinValidateRequest):
    res = validate_gstin(body.gstin, pan=body.pan)
    return GstinValidateResponse(
        valid=res.valid, normalized=res.normalized, state_code=res.derived.get("state_code"),
        state_name=res.derived.get("state_name"), pan_segment=res.derived.get("pan_segment"),
        errors=_problems(res.errors), warnings=_problems(res.warnings),
    )


@router.post("/lookup")
async def lookup(body: LookupRequest):
    provider = get_lookup_provider()
    if body.pan:
        return provider.lookup_by_pan(normalize_id(body.pan)).as_dict()
    return provider.lookup_by_gstin(normalize_id(body.gstin)).as_dict()


@reference_router.get("/constitutions", response_model=list[ConstitutionOut])
async def constitutions():
    return [
        ConstitutionOut(
            code=c.code, label=c.label, pan_chars=list(c.pan_chars),
            required_member_roles=dict(c.required_member_roles),
        )
        for c in ref.CONSTITUTIONS.values()
    ]


@reference_router.get("/gst-states", response_model=list[GstStateOut])
async def gst_states():
    return [GstStateOut(code=code, name=name, legacy=legacy) for code, (name, legacy) in ref.GST_STATES.items()]
