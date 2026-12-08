"""Esquemas Pydantic v2 para contratos públicos de la API."""

from app.schemas.auth import AuthenticatedUserResponse, LoginRequest, TokenResponse
from app.schemas.claim import (
    BudgetItemCreateRequest,
    ClaimAiAssessmentSummaryResponse,
    ClaimAiDetectionResponse,
    ClaimBudgetCreateRequest,
    ClaimBudgetItemResponse,
    ClaimBudgetResponse,
    ClaimCreateRequest,
    ClaimDetailResponse,
    ClaimListResponse,
    ClaimPhotoResponse,
    ClaimPolicyResponse,
    ClaimSettlementSummaryResponse,
    ClaimSummaryResponse,
    ClaimVehicleResponse,
    EvidenceUploadPackResponse,
    OnboardingPhotoResponse,
)

__all__ = [
    "AuthenticatedUserResponse",
    "BudgetItemCreateRequest",
    "ClaimAiAssessmentSummaryResponse",
    "ClaimAiDetectionResponse",
    "ClaimBudgetCreateRequest",
    "ClaimBudgetItemResponse",
    "ClaimBudgetResponse",
    "ClaimCreateRequest",
    "ClaimDetailResponse",
    "ClaimListResponse",
    "ClaimPhotoResponse",
    "ClaimPolicyResponse",
    "ClaimSettlementSummaryResponse",
    "ClaimSummaryResponse",
    "ClaimVehicleResponse",
    "EvidenceUploadPackResponse",
    "LoginRequest",
    "OnboardingPhotoResponse",
    "TokenResponse",
]
