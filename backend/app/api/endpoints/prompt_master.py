"""Prompt master endpoints backed by local JSON prompt files."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import RequestContext, get_request_context
from app.schemas.document_management import (
    ApiResponse,
    PromptMasterDetail,
    PromptMasterSummary,
)
from app.services import prompt_master_store

router = APIRouter(prefix="/prompt-master", tags=["prompt-master"])

ContextDep = Annotated[RequestContext, Depends(get_request_context)]


@router.get("", response_model=ApiResponse[list[PromptMasterSummary]])
def list_prompt_master(
    ctx: ContextDep,
    latest_only: Annotated[bool, Query(alias="latestOnly")] = True,
):
    prompts = prompt_master_store.list_prompts(latest_only=latest_only)
    return {
        "success": True,
        "message": "Prompt master data retrieved successfully.",
        "data": prompts,
    }


@router.get("/all", response_model=ApiResponse[list[PromptMasterDetail]])
def list_all_prompt_versions(ctx: ContextDep):
    prompts = prompt_master_store.list_prompts(latest_only=False)
    return {
        "success": True,
        "message": "All prompt versions retrieved successfully.",
        "data": prompts,
    }


@router.get("/{prompt_id}", response_model=ApiResponse[PromptMasterDetail])
def get_prompt_master(prompt_id: str, ctx: ContextDep):
    prompt = prompt_master_store.get_prompt(prompt_id)
    if prompt is None:
        raise HTTPException(404, "Prompt not found.")
    return {
        "success": True,
        "message": "Prompt retrieved successfully.",
        "data": prompt_master_store.prompt_detail(prompt),
    }
