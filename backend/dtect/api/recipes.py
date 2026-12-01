"""Recipe CRUD + editor helpers (check, auto-assign relays, generate steps)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from dtect.api.settings import kiosk_exit_available
from dtect.domain.recipe import SUPPLY_LEVELS, WIRE_COLORS, Recipe
from dtect.domain.routing import RoutingError
from dtect.domain.sequence import auto_assign_relays, build_steps, generate_rules, validate_recipe
from dtect.storage import recipes as store

router = APIRouter(prefix="/api", tags=["recipes"])


@router.get("/meta")
def meta():
    return {
        "wire_colors": WIRE_COLORS,
        "supply_levels": list(SUPPLY_LEVELS),
        "relay_groups": {"A1": [1, 16], "A2": [17, 32], "B": [37, 40],
                         "gates_a": [33, 34], "gates_b": [35, 36]},
        "kiosk_exit": kiosk_exit_available(),   # Pi kiosk: Service → Exit to terminal
    }


@router.get("/recipes")
def list_recipes():
    return store.list_recipes()


@router.get("/recipes/{transformer_id}")
def get_recipe(transformer_id: str):
    try:
        return store.load_recipe(transformer_id).to_json()
    except store.RecipeNotFound:
        raise HTTPException(404, f"Transformer '{transformer_id}' not found")


@router.put("/recipes/{transformer_id}")
def save_recipe(transformer_id: str, recipe: Recipe):
    if recipe.transformer_id != transformer_id:
        raise HTTPException(400, "The ID in the address and the recipe do not match")
    store.save_recipe(recipe)
    return {"recipe": recipe.to_json(), "issues": [i.model_dump() for i in validate_recipe(recipe)]}


@router.delete("/recipes/{transformer_id}")
def delete_recipe(transformer_id: str):
    try:
        store.delete_recipe(transformer_id)
    except store.RecipeNotFound:
        raise HTTPException(404, f"Transformer '{transformer_id}' not found")
    return {"ok": True}


@router.post("/recipes-tools/check")
def check(recipe: Recipe):
    return {"issues": [i.model_dump() for i in validate_recipe(recipe)],
            "steps": [s.model_dump() for s in build_steps(recipe)]}


@router.post("/recipes-tools/auto-assign")
def auto_assign(recipe: Recipe):
    try:
        return auto_assign_relays(recipe).to_json()
    except RoutingError as exc:
        raise HTTPException(400, str(exc))


@router.post("/recipes-tools/generate-steps")
def generate_steps(recipe: Recipe):
    if recipe.energize_winding is None:
        raise HTTPException(400, "Choose the energized winding first")
    recipe.ratio_rules = generate_rules(recipe)
    return recipe.to_json()
