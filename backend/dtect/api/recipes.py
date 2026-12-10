"""Revisioned transformer designs and editor helpers."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from dtect.api.deps import current_user, require_roles, superadmin_user
from dtect.api.settings import kiosk_exit_available, terminal_exit_available
from dtect.domain.recipe import SUPPLY_LEVELS, WIRE_COLORS, Recipe
from dtect.domain.routing import RoutingError
from dtect.domain.sequence import auto_assign_relays, build_steps, generate_rules, validate_recipe
from dtect.storage import workflow as store

router = APIRouter(prefix="/api", tags=["designs"])
editor = require_roles(*store.DESIGN_AUTHOR_ROLES)
designer = require_roles(*store.DESIGN_ROLES)
design_manager = require_roles("supervisor", "admin")


class Review(BaseModel):
    action: Literal["submit", "approve", "return"]
    comment: str = Field(default="", max_length=1000)


class DesignAvailability(BaseModel):
    enabled: bool


@router.get("/meta")
def meta():
    return {
        "wire_colors": WIRE_COLORS,
        "supply_levels": list(SUPPLY_LEVELS),
        "relay_groups": {"A1": [1, 16], "A2": [17, 32], "B": [37, 40],
                         "gates_a": [33, 34], "gates_b": [35, 36]},
        "kiosk_exit": kiosk_exit_available(),
        "terminal_exit": terminal_exit_available(),
    }


@router.get("/recipes")
def list_recipes(approved: bool = False, user=Depends(current_user)):
    output = []
    author = user["id"] if user["role"] == "supervisor" else None
    for row in store.designs(approved=approved or user["role"] not in store.DESIGN_ROLES, author=author):
        recipe = Recipe.model_validate_json(row["payload"])
        output.append({
            "transformer_id": recipe.transformer_id, "name": recipe.name,
            "supply_level": recipe.test.supply_level, "windings": len(recipe.windings),
            "steps": len(build_steps(recipe)), "modified": row["modified"],
            "revision": row["revision"], "status": row["status"], "author": row["author"],
            "disabled": bool(row["disabled"]),
            "reviewer": row["reviewer"], "comment": row["comment"],
            "problems": sum(issue.level == "error" for issue in validate_recipe(recipe)),
        })
    return output


@router.get("/recipes/{transformer_id}")
def get_recipe(transformer_id: str, revision: int | None = None, user=Depends(current_user)):
    author = user["id"] if user["role"] == "supervisor" else None
    row = store.design(transformer_id, revision=revision, approved=user["role"] not in store.DESIGN_ROLES,
                       author=author)
    if row is None:
        raise HTTPException(404, "Design revision not found")
    return Recipe.model_validate_json(row["payload"]).to_json()


@router.put("/recipes/{transformer_id}")
def save_recipe(transformer_id: str, recipe: Recipe, base: int | None = Query(default=None, ge=1),
                user=Depends(editor)):
    if recipe.transformer_id != transformer_id:
        raise HTTPException(400, "The ID in the address and design do not match")
    try:
        revision = store.save_design(recipe, user["id"], base, own_only=user["role"] == "supervisor")
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return {"recipe": recipe.to_json(), "revision": revision, "issues": validate_recipe(recipe)}


@router.put("/recipes/{transformer_id}/availability")
def availability(transformer_id: str, body: DesignAvailability, user=Depends(design_manager)):
    if not store.set_design_enabled(transformer_id, body.enabled, user["id"]):
        raise HTTPException(404, "Design not found")
    return {"ok": True}


@router.delete("/recipes/{transformer_id}")
def delete_recipe(transformer_id: str, user=Depends(superadmin_user)):
    if not store.delete_design(transformer_id, user["id"]):
        raise HTTPException(404, "Design not found")
    return {"ok": True}


@router.post("/recipes/{transformer_id}/{revision}/review")
def review(transformer_id: str, revision: int, body: Review, user=Depends(designer)):
    roles = store.DESIGN_AUTHOR_ROLES if body.action == "submit" else ("quality", *store.ADMIN_ROLES)
    if user["role"] not in roles:
        raise HTTPException(403, "Your role cannot perform this design transition")
    try:
        status = store.transition(transformer_id, revision, body.action, user["id"], body.comment,
                                  own_only=user["role"] == "supervisor")
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return {"status": status}


@router.post("/recipes-tools/check", dependencies=[Depends(designer)])
def check(recipe: Recipe):
    return {"issues": validate_recipe(recipe), "steps": build_steps(recipe)}


@router.post("/recipes-tools/auto-assign", dependencies=[Depends(editor)])
def auto_assign(recipe: Recipe):
    try:
        return auto_assign_relays(recipe).to_json()
    except RoutingError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/recipes-tools/generate-steps", dependencies=[Depends(editor)])
def generate_steps(recipe: Recipe):
    if recipe.energize_winding is None:
        raise HTTPException(400, "Choose the energized winding first")
    recipe.ratio_rules = generate_rules(recipe)
    return recipe.to_json()
